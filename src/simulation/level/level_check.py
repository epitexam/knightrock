"""What a Tiled level must contain to be readable by the game.

The object layer is a vocabulary shared by Tiled and the world builder, and a
misspelling on either side is silent: the object is placed, the art is drawn,
and nothing in the game can be damaged or hidden by it. This module checks the
vocabulary, the mandatory spawns and the zones that only make sense with
something inside them.

It works on :class:`LevelData`, not on files, so it is tested without Tiled
assets and called by ``tools/check_levels.py`` on the real maps.
"""

from __future__ import annotations

from src.simulation.level.level_data import LevelData, ObjectData
from src.simulation.level.map_objects import playable_objects
from src.simulation.level.properties import LevelPropertyError, flag

#: Objects the level itself reads as geometry or settings, with no sprite.
RESERVED_OBJECTS = frozenset({"player", "flag", "Data", "hide_zone", "boss_zone"})


def validate_level_data(
    level_data: LevelData,
    enemy_names: frozenset[str],
    boss_names: frozenset[str],
    factory_names: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Every problem found in one level, as human-readable lines.

    ``enemy_names`` and ``boss_names`` come from the gameplay data, so a type
    added to ``enemies.json`` is accepted here the day it is placed.
    """
    problems: list[str] = []
    objects = []
    for layer, obj in playable_objects(level_data):
        where = f"{layer}: {obj.name!r} at ({obj.x:g}, {obj.y:g})"
        try:
            reserve = flag(obj.properties, "reserve", False, where=where)
        except LevelPropertyError as error:
            problems.append(str(error))
            continue
        if reserve and obj.name not in enemy_names:
            problems.append(f"{where} is not a known reserve enemy")
            continue
        objects.append(obj)
    names = [obj.name for obj in objects]

    for required in ("player", "flag"):
        count = names.count(required)
        if count != 1:
            problems.append(f"expected exactly one {required!r} object, found {count}")

    known_flat = RESERVED_OBJECTS | enemy_names | factory_names
    for obj in objects:
        if obj.gid is not None:
            continue  # a tile object: decorative or a placed sprite
        if obj.name not in known_flat:
            problems.append(
                f"object {obj.name!r} at ({obj.x:g}, {obj.y:g}) has no image and no "
                "factory: nothing in the game will read it"
            )
        if obj.name in ("hide_zone", "boss_zone") and (obj.width <= 0 or obj.height <= 0):
            problems.append(f"{obj.name!r} at ({obj.x:g}, {obj.y:g}) has no area")

    problems.extend(_check_boss_zones(objects, boss_names))
    return tuple(problems)


def _check_boss_zones(objects: list[ObjectData], boss_names: frozenset[str]) -> list[str]:
    """A boss arena with no boss in it would lock the exit forever."""
    problems: list[str] = []
    bosses = [obj for obj in objects if obj.name in boss_names]
    for zone in (obj for obj in objects if obj.name == "boss_zone"):
        box = (zone.x, zone.y, zone.width, zone.height)
        inside = any(
            box[0] <= boss.x <= box[0] + box[2] and box[1] <= boss.y <= box[1] + box[3]
            for boss in bosses
        )
        if not inside:
            problems.append(
                f"boss_zone at ({zone.x:g}, {zone.y:g}) contains no boss: "
                "the arena would never open"
            )
    return problems
