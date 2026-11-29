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
