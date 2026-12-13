"""The Tiled-object vocabulary check: what makes a level unreadable."""

from src.simulation.level.level_check import validate_level_data
from src.simulation.level.level_data import LevelData, ObjectData, ObjectLayerData

ENEMIES = frozenset({"goblin", "warden"})
BOSSES = frozenset({"warden"})


def _object(
    name: str,
    x: float = 0.0,
    y: float = 0.0,
    width: float = 0.0,
    height: float = 0.0,
    gid: int | None = None,
) -> ObjectData:
    return ObjectData(
        name=name,
        x=x,
        y=y,
        width=width,
        height=height,
        gid=gid,
        image=None,
        points=None,
        properties={},
    )


def _level(*objects: ObjectData) -> LevelData:
    return LevelData(
        width=10,
        height=10,
        tile_size=64,
        object_layers={"Objects": ObjectLayerData(name="Objects", objects=list(objects))},
    )


def _arena_level() -> LevelData:
    return _level(
        _object("player"),
        _object("flag"),
        _object("hide_zone", width=64.0, height=64.0),
        _object("boss_zone", x=100.0, y=0.0, width=400.0, height=400.0),
        _object("warden", x=200.0, y=100.0),
    )


def test_a_well_formed_level_has_no_problems() -> None:
    assert validate_level_data(_arena_level(), ENEMIES, BOSSES) == ()


def test_a_missing_player_is_reported() -> None:
    level = _level(_object("flag"))
    problems = validate_level_data(level, ENEMIES, BOSSES)
    assert any("'player'" in problem for problem in problems)


def test_an_object_with_no_image_and_no_factory_is_reported() -> None:
    level = _level(_object("player"), _object("flag"), _object("gras_zone", width=10, height=10))
    problems = validate_level_data(level, ENEMIES, BOSSES)
    assert any("gras_zone" in problem for problem in problems)


def test_a_decorative_object_with_a_tile_is_allowed() -> None:
    level = _level(_object("player"), _object("flag"), _object("candle", gid=236))
    assert validate_level_data(level, ENEMIES, BOSSES) == ()


def test_a_boss_zone_with_no_boss_inside_is_reported() -> None:
    level = _level(
        _object("player"),
        _object("flag"),
        _object("boss_zone", x=0.0, y=0.0, width=100.0, height=100.0),
        _object("warden", x=900.0, y=900.0),
    )
    problems = validate_level_data(level, ENEMIES, BOSSES)
    assert any("contains no boss" in problem for problem in problems)


def test_a_zone_without_area_is_reported() -> None:
    level = _level(
        _object("player"),
        _object("flag"),
        _object("hide_zone"),
        _object("boss_zone", width=100.0, height=100.0),
        _object("warden", x=10.0, y=10.0),
    )
    problems = validate_level_data(level, ENEMIES, BOSSES)
    assert any("has no area" in problem for problem in problems)


def test_data_layer_cannot_supply_a_start_or_exit():
    level = _level()
    level.object_layers["Data"] = ObjectLayerData("Data", [_object("player"), _object("flag")])
    problems = validate_level_data(level, ENEMIES, BOSSES)
    assert len(problems) == 2
    assert all("found 0" in p for p in problems)


def test_duplicate_player_and_unknown_tile_reserve_have_diagnostics():
    reserve = _object("stranger", 12, 34, gid=9)
    reserve.properties["reserve"] = True
    level = _level(_object("player"), _object("flag"), _object("player"), reserve)
    errors = validate_level_data(level, ENEMIES, BOSSES)
    assert any("player" in p and "found 2" in p for p in errors)
    assert any("Objects" in p and "stranger" in p and "(12, 34)" in p for p in errors)
