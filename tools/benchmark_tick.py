"""A/B benchmark for the fixed tick with eight enemies.

Usage::

    python tools/benchmark_tick.py BASELINE_ROOT VARIANT_ROOT [--rounds 9]

Each measurement runs in a fresh subprocess with `PYTHONPATH` pointing at one
tree, in alternating order. A child emits its median and a checksum; any
checksum mismatch aborts the run. The decision rule is the one used by the
other A/Bs in this repository: adopt only if the median gain exceeds 5 %.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path
from typing import cast

CHILD = r"""
import json, os, random, statistics, sys, time
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import pygame
pygame.display.init(); pygame.font.init(); pygame.display.set_mode((1152, 648))

from src.application.coordination.display import DisplayCoordinator  # noqa: F401
from src.presentation.rendering.adapter import build_presentation_renderer
from src.simulation.level.level import install_default_renderer
from src.simulation.level.systems.feedback_system import install_default_fx
from src.presentation.fx.adapter import PresentationFx
install_default_renderer(build_presentation_renderer)
install_default_fx(PresentationFx)

from tests.headless.arena import arena, foe, settle, DT

SEED = 20261130
level, pad, player = arena()
for index in range(8):
    enemy = foe(level, "goblin", 1000.0 + (index % 4) * 20.0)
    enemy.rng = random.Random(SEED + index)
    enemy.patrol_direction = 1 if index % 2 else -1
settle(level, 60)
for _ in range(10):
    level.update(DT)

samples = []
for _batch in range(5):
    started = time.perf_counter()
    for _tick in range(100):
        level.update(DT)
    samples.append((time.perf_counter() - started) / 100 * 1000)

def quantized(value):
    return round(float(value) * 100)

digest = tuple(
    (quantized(box.x), quantized(box.y), quantized(v.x), quantized(v.y),
     quantized(getattr(fighter, "health", 0.0)), int(getattr(fighter, "is_dead", False)))
    for fighter in level.groups.fighters
    for box in (fighter.hitbox,)
    for v in (fighter.velocity,)
)
print(json.dumps({
    "median_ms": statistics.median(samples),
    "samples": samples,
    "digest": digest,
    "python": sys.version.split()[0],
}))
"""


def measure(root: Path) -> dict[str, object]:
    env = dict(os.environ)
    # The audit environment has no installed pygame: keep the cached wheel
    # directories on the child path, then put the measured tree first.
    cache = Path.home() / ".cache" / "uv" / "archive-v0"
    caches = (
        sorted(str(path) for path in cache.glob("*") if path.is_dir()) if cache.is_dir() else []
    )
    env["PYTHONPATH"] = os.pathsep.join([str(root), *caches])
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    result = subprocess.run(
        [sys.executable, "-c", CHILD],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"child failed in {root}:\n{result.stderr[-2000:]}")
    return cast("dict[str, object]", json.loads(result.stdout.strip().splitlines()[-1]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("variant", type=Path)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()

    baseline: list[float] = []
    variant: list[float] = []
    reference = None
    for round_index in range(args.rounds):
        order = (
            (args.baseline, args.variant) if round_index % 2 == 0 else (args.variant, args.baseline)
        )
        for root in order:
            result = measure(root)
            digest = result["digest"]
            if reference is None:
                reference = digest
            elif digest != reference:
                raise SystemExit(f"checksum mismatch in {root} at round {round_index}")
            (baseline if root == args.baseline else variant).append(float(str(result["median_ms"])))
        print(
            f"round {round_index + 1}/{args.rounds}: "
            f"baseline={baseline[-1]:.4f} variant={variant[-1]:.4f} ms/tick",
            file=sys.stderr,
        )

    base = statistics.median(baseline)
    cand = statistics.median(variant)
    gain = (base - cand) / base * 100
    print(
        json.dumps(
            {
                "rounds": args.rounds,
                "baseline_median_ms": round(base, 4),
                "variant_median_ms": round(cand, 4),
                "gain_percent": round(gain, 2),
                "adopt": gain > 5.0,
                "digest": reference,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
