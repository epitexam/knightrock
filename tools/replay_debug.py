"""Verify a laboratory incident from its start in a fresh, display-free session."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pygame

from src.application.debug.export import (
    BENCH_KEYS,
    MAX_STEPS,
    VERSION,
    content_hash,
    fingerprint,
    initial_actors,
)
from src.application.debug.scenarios import LabControls, Scenario, build_scenario
from src.shared.input_actions import InputAction
from src.shared.input_state import InputState
from src.simulation.combat.frame_data import MoveId
from src.simulation.data.provider import shipped_gameplay_data
from src.simulation.level.systems.spawn_system import DEBUG_ATTACKS
from src.simulation.settings import Debug, Simulation


def _scenario(raw: object) -> Scenario:
    if not isinstance(raw, dict) or set(raw) != set(Scenario.__dataclass_fields__):
        raise ValueError("Missing scenario fields")
    if not all(type(value) is type(getattr(Scenario(), key)) for key, value in raw.items()):
        raise ValueError("Invalid scenario fields")
    return Scenario(**raw)


def _controls(raw: object, controls: LabControls) -> MoveId | None:
    if not isinstance(raw, dict):
        raise ValueError("Incomplete input row")
    axis = raw.get("axis")
    keys = raw.get("keys")
    actions = raw.get("held")
    loop = raw.get("loop")
    if (
        not isinstance(axis, (float, int))
        or not isinstance(actions, list)
        or not isinstance(keys, list)
    ):
        raise ValueError("Invalid input data")
    if any(k not in BENCH_KEYS for k in keys) or (
        loop is not None and loop not in DEBUG_ATTACKS.values()
    ):
        raise ValueError("Unknown debug command")
    controls.input = InputState(axis, frozenset(InputAction(a) for a in actions))
    controls.keys = tuple(i in keys for i in range(max(BENCH_KEYS) + 1))
    return MoveId(loop) if loop is not None else None


def _view_size(raw: object) -> tuple[int, int]:
    if not isinstance(raw, list) or len(raw) != 2 or not all(type(v) is int and v > 0 for v in raw):
        raise ValueError("Invalid simulation view")
    return raw[0], raw[1]


def verify(path: Path) -> int:
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Incident exceeds 64 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError("Unsupported incident version")
    if data.get("kind") != "replay":
        raise ValueError("Report only · no complete recording")
    if data.get("rate") != Simulation.TICK_RATE or data.get("content") != content_hash():
        raise ValueError("Content or tick rate mismatch")
    steps = data.get("steps")
    if (
        not isinstance(steps, list)
        or not 0 < len(steps) <= MAX_STEPS
        or len(steps) != data.get("ticks")
    ):
        raise ValueError("Incomplete recording")
    controls = LabControls()
    level = build_scenario(
        _scenario(data.get("scenario")),
        shipped_gameplay_data(),
        controls,
        pygame.Surface((1152, 648)),
    )
    level.gameplay_loop.view_size = _view_size(data.get("view_size"))
    if initial_actors(level) != data.get("initial"):
        raise ValueError("Divergence before tick 0 · actor order or seed mismatch")
    for tick, row in enumerate(steps):
        level.spawn_system.attack_replay = _controls(row, controls)
        level.update(Simulation.TIMESTEP)
        if fingerprint(level) != row.get("digest"):
            raise ValueError(f"First divergence at tick {tick}")
    return len(steps)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("incident", type=Path)
    args = parser.parse_args()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((1, 1))
    Debug.set_enabled(True)
    try:
        count = verify(args.incident)
    except (
        ValueError,
        OSError,
        TypeError,
        OverflowError,
        RecursionError,
        RuntimeError,
        pygame.error,
    ) as exc:
        print(f"Replay failed · {exc}")
        return 1
    print(f"Verified {count} ticks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
