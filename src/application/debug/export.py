"""Local incident reports. Only laboratory runs recorded from tick zero are playable."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pygame

from src.shared.paths import PROJECT_ROOT, resource_path
from src.simulation.level.systems.spawn_system import (
    DEBUG_ATTACKS,
    DEBUG_JUGGLE_KEY,
    DEBUG_SHOTS,
    DEBUG_SPAWNS,
)
from src.simulation.settings import Simulation

if TYPE_CHECKING:
    from src.application.debug.scenarios import LabControls
    from src.application.debug.session import DebugSession
    from src.simulation.entities.entity import Entity
    from src.simulation.level.level import Level

VERSION = 1
MAX_STEPS = 7200
BENCH_KEYS = (*DEBUG_ATTACKS, *DEBUG_SPAWNS, *DEBUG_SHOTS, DEBUG_JUGGLE_KEY)


def revision() -> str | None:
    try:
        root = PROJECT_ROOT / ".git"
        ref = (root / "HEAD").read_text().strip()
        if ref.startswith("ref: refs/heads/"):
            ref = (root / ref[5:]).read_text().strip()
        return ref if len(ref) == 40 and all(c in "0123456789abcdef" for c in ref) else None
    except OSError:
        return None


def content_hash() -> str:
    digest = hashlib.sha256()
    for path in sorted(Path(resource_path("data/gameplay")).glob("*.json")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def fighter_state(actor: Entity) -> tuple[object, ...]:
    perception = getattr(actor, "perception", None)
    state = actor.combat.state
    return (
        actor.id,
        getattr(actor, "enemy_type", "player"),
        actor.hitbox.center,
        tuple(actor.velocity),
        actor.facing_right,
        actor.health,
        actor.state_machine.current_state_name,
        getattr(state, "attack_name", None),
        getattr(state, "frame_counter", 0),
        getattr(state, "phase_index", 0),
        getattr(state, "sub_state", None),
        getattr(actor, "thought", ""),
        getattr(actor, "think_pending", ""),
        getattr(actor, "navigation", None),
        getattr(perception, "visible", None),
        getattr(perception, "awareness", None),
        getattr(perception, "last_known_x", None),
        getattr(perception, "last_known_y", None),
    )


def initial_actors(level: Level) -> list[dict[str, str | None]]:
    return [
        {
            "id": a.id,
            "profile": getattr(a, "enemy_type", "player"),
            "seed": level.id_factory.seed_for(a.id),
            "rng": hashlib.sha256(repr(a.rng.getstate()).encode()).hexdigest(),
        }
        for a in level.groups.fighters
    ]


def fingerprint(level: Level) -> str:
    state = (
        level.tick,
        level.deaths,
        level.id_factory.save_state(),
        level.gameplay_loop.view_size,
        level.gameplay_loop.combat_system.hit_stop_timer,
        tuple(fighter_state(a) for a in level.groups.fighters),
        tuple(
            (
                level.projectile_system.handle_for(s),
                s.shooter_id,
                s.hitbox.center,
                tuple(s.velocity),
            )
            for s in level.groups.projectile_sprites
        ),
        tuple(sorted(level.role_coordinator.holders.items())),
    )
    return hashlib.sha256(repr(state).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Step:
    axis: float
    held: tuple[str, ...]
    keys: tuple[int, ...]
    loop: str | None
    digest: str


@dataclass(slots=True)
class Tape:
    steps: list[Step] = field(default_factory=list)
    incomplete: str = ""
    initial: list[dict[str, str | None]] = field(default_factory=list)

    def playable(self, debug: DebugSession, level: Level) -> bool:
        return bool(
            debug.scenario
            and self.initial
            and not self.incomplete
            and self.steps
            and len(self.steps) == level.tick
        )

    def record(self, level: Level, controls: LabControls, dt: float) -> None:
        if self.incomplete:
            return
        if len(self.steps) >= MAX_STEPS:
            self.incomplete = "Recording limit reached"
        elif level.tick != len(self.steps) + 1 or dt != Simulation.TIMESTEP:
            self.incomplete = "Discontinuous ticks"
        else:
            state = level.input_manager.snapshot()[0]
            keys = tuple(k for k in BENCH_KEYS if k < len(controls.keys) and controls.keys[k])
            self.steps.append(
                Step(
                    state.move_axis,
                    tuple(sorted(a.value for a in state.held_actions)),
                    keys,
                    level.spawn_system.attack_replay,
                    fingerprint(level),
                )
            )


def report(debug: DebugSession, level: Level, error: str | None = None) -> dict[str, object]:
    tape = debug.tape
    playable = tape.playable(debug, level) and error is None
    return {
        "version": VERSION,
        "content": content_hash(),
        "revision": revision(),
        "pygame": pygame.version.ver,
        "kind": "replay" if playable else "report",
        "error_type": error,
        "session": debug.session_id,
        "level": level.level_id,
        "ticks": level.tick,
        "rate": Simulation.TICK_RATE,
        "view_size": level.gameplay_loop.view_size,
        "scenario": asdict(debug.scenario) if debug.scenario else None,
        "initial": tape.initial,
        "timings_ms": debug.profiler.summary() if debug.profiler else {},
        "selected": debug.selected,
        "compare": debug.compare,
        "discarded": debug.history.dropped,
        "incomplete": tape.incomplete,
        "history": [asdict(r) for r in debug.history.records],
        "steps": [asdict(step) for step in tape.steps] if playable else [],
    }


def save_incident(
    debug: DebugSession, level: Level, image: pygame.Surface | None = None, error: str | None = None
) -> Path:
    root = Path(os.environ.get("KNIGHTROCK_EXPORT_DIR", Path.home() / ".knightrock" / "exports"))
    payload = report(debug, level, error)
    blob = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    folder = root / ("incident-" + uuid4().hex[:12])
    folder.mkdir(parents=True)
    if image is not None:
        pygame.image.save(image, folder / "frame.png")
    path = folder / "report.json"
    path.write_text(blob, encoding="utf-8")
    return path


def export_message(
    debug: DebugSession, level: Level, image: pygame.Surface | None = None, error: str | None = None
) -> str:
    try:
        path = save_incident(debug, level, image, error)
    except (OSError, ValueError, TypeError, pygame.error) as exc:
        return f"Export failed · {exc}"
    return f"Saved {path}"
