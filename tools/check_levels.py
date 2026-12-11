"""Check the Tiled levels against the object vocabulary the game reads.

Usage::

    uv run python tools/check_levels.py                 # assets/data/levels/*.tmx
    uv run python tools/check_levels.py path/to/a.tmx

Exits 1 when any level has a problem. Needs no window: it parses the maps
headless, exactly as the game loads them.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402 - the driver must be chosen before pygame initializes

from src.simulation.data.provider import shipped_gameplay_data  # noqa: E402
from src.simulation.level.level_check import validate_level_data  # noqa: E402
from src.simulation.level.level_data import LevelData  # noqa: E402
from src.simulation.level.tmx_adapter import TmxAdapter  # noqa: E402
from src.simulation.level.world_builder import OBJECT_FACTORIES  # noqa: E402

DEFAULT_DIR = Path("assets/data/levels")


def main(argv: list[str] | None = None) -> int:
    """Validate every given map, or the shipped directory, and report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args(argv)
    paths = args.paths or sorted(DEFAULT_DIR.glob("*.tmx"))
    if not paths:
        print(f"no .tmx under {DEFAULT_DIR}", file=sys.stderr)
        return 1

    pygame.init()
    pygame.display.set_mode((320, 240))
    gameplay = shipped_gameplay_data()
    enemy_names = frozenset(gameplay.enemies)
    boss_names = frozenset(
        name for name, config in gameplay.enemies.items() if config.boss is not None
    )
    factory_names = frozenset(
        name
        for name in ("helicopter", "boat", "saw", "spike", "floor_spike", "flag")
        if OBJECT_FACTORIES.has(name)
    )

    failures = 0
    for path in paths:
        level_data = LevelData.from_tmx(TmxAdapter.load(path))
        problems = validate_level_data(level_data, enemy_names, boss_names, factory_names)
        if problems:
            failures += 1
            print(f"{path}:")
            for problem in problems:
                print(f"  - {problem}")
        else:
            print(f"{path}: ok")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
