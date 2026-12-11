"""Debug discovery of the Tiled maps on disk."""

from pathlib import Path

from src.simulation.level.level_manager import LevelManager


def _maps(directory: Path, *names: str) -> None:
    for name in names:
        (directory / name).write_text("<map/>", encoding="utf-8")


def test_discovery_appends_ids_after_the_highest_registered(tmp_path: Path) -> None:
    _maps(tmp_path, "b.tmx", "a.tmx")
    manager = LevelManager({0: "assets/data/levels/1.tmx"})

    manager.register_discovered_levels(tmp_path)

    assert manager.level_paths[0] == "assets/data/levels/1.tmx"  # official id kept
    assert [Path(manager.level_paths[i]).name for i in (1, 2)] == ["a.tmx", "b.tmx"]


def test_discovery_is_idempotent_and_ignores_registered_maps(tmp_path: Path) -> None:
    _maps(tmp_path, "a.tmx")
    manager = LevelManager({})
    manager.register_discovered_levels(tmp_path)
    first = dict(manager.level_paths)

    manager.register_discovered_levels(tmp_path)

    assert manager.level_paths == first


def test_the_local_test_levels_are_discovered() -> None:
    import pytest

    from src.shared.paths import PROJECT_ROOT

    root = PROJECT_ROOT / "assets" / "data" / "levels"
    if not root.is_dir():
        pytest.skip("assets/ is git-ignored and absent")
    manager = LevelManager({0: "assets/data/levels/1.tmx"})
    manager.register_discovered_levels()
    names = {Path(path).name for path in manager.level_paths.values()}
    assert {"boss.tmx", "boss_arena.tmx", "gauntlet.tmx", "stealth.tmx"} <= names


def test_a_missing_directory_registers_nothing(tmp_path: Path) -> None:
    manager = LevelManager({0: "assets/data/levels/1.tmx"})
    manager.register_discovered_levels(tmp_path / "absent")
    assert manager.level_paths == {0: "assets/data/levels/1.tmx"}
