"""PyTMX's private gid structures are read in exactly one place."""

from types import SimpleNamespace

import pytest

from src.simulation.level.tmx_adapter import TmxAdapter


def _map(tiledgidmap: dict, gidmap: dict) -> SimpleNamespace:
    return SimpleNamespace(tiledgidmap=tiledgidmap, gidmap=gidmap)


def test_a_mirrored_tile_object_gets_its_flags() -> None:
    flags = SimpleNamespace(flipped_horizontally=True, flipped_vertically=False)
    adapter = TmxAdapter(_map({229: 92}, {92: [(229, flags)]}))

    assert adapter.flips(229) == (True, False)


def test_an_unmirrored_gid_and_a_missing_gid_are_both_false() -> None:
    adapter = TmxAdapter(_map({}, {}))

    assert adapter.flips(None) == (False, False)
    assert adapter.flips(0) == (False, False)
    assert adapter.flips(999) == (False, False)


def test_a_map_without_private_attributes_is_rejected() -> None:
    """A PyTMX upgrade that drops the internals must fail at the seam, not silently."""
    adapter = TmxAdapter(SimpleNamespace())

    with pytest.raises(ValueError, match="gid map is unavailable"):
        adapter.flips(42)


def test_a_map_with_bad_geometry_is_rejected() -> None:
    adapter = TmxAdapter(SimpleNamespace(width=0, height=10, tilewidth=64, tileheight=32))

    with pytest.raises(ValueError, match="too large|invalid|tiles"):
        adapter.validate(64)


def test_a_valid_map_geometry_is_accepted() -> None:
    adapter = TmxAdapter(SimpleNamespace(width=40, height=30, tilewidth=64, tileheight=64))

    adapter.validate(64)


def test_external_tileset_flips_and_hidden_layers(tmp_path):
    import pygame

    from src.simulation.level.level_data import LevelData

    pygame.init()
    pygame.display.set_mode((320, 240))
    image = pygame.Surface((64, 64))
    image.fill("red")
    image.fill("blue", (0, 0, 32, 64))
    pygame.image.save(image, tmp_path / "tile.png")
    (tmp_path / "tiles.tsx").write_text(
        '<tileset name="tiles" tilewidth="64" tileheight="64" tilecount="1" columns="1">'
        '<image source="tile.png" width="64" height="64"/></tileset>'
    )
    path = tmp_path / "scene.tmx"
    path.write_text(
        '<map version="1.10" orientation="orthogonal" width="1" height="1" tilewidth="64" tileheight="64">'
        '<tileset firstgid="1" source="tiles.tsx"/>'
        '<layer name="Terrain" width="1" height="1"><data encoding="csv">2147483649</data></layer>'
        '<objectgroup name="Data" visible="0"><object id="1" x="0" y="0">'
        '<properties><property name="level_unlock" type="int" value="4"/></properties></object></objectgroup>'
        '<objectgroup name="Hidden" visible="0"><object id="2" name="player" x="0" y="0"/></objectgroup></map>'
    )
    data = LevelData.from_tmx(TmxAdapter.load(path))
    assert data.config.level_unlock == 4
    assert "Hidden" not in data.object_layers
    tile = data.tile_layers["Terrain"].tiles[0][2]
    assert tile.get_at((0, 0)) == pygame.Color("red")
    assert tile.get_at((63, 0)) == pygame.Color("blue")


def test_geometry_is_checked_before_iterating_layers():
    from src.simulation.level.level_data import LevelData, LevelDataError

    with pytest.raises(LevelDataError, match="too large"):
        LevelData.from_tmx(SimpleNamespace(width=2000, height=2000, tilewidth=64))
