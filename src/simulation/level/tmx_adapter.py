"""The one place allowed to touch PyTMX.

PyTMX's private gid bookkeeping and its concrete layer classes are version
sensitive: keeping them behind this typed adapter means an upgrade breaks one
contract instead of silently stopping mirrored tile objects from being mirrored
or a layer from being recognised. Everything the simulation receives from here
is plain data.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pytmx import TiledObjectGroup, TiledTileLayer


class TmxAdapter:
    """Typed view over a loaded PyTMX map, owning its version-sensitive bits."""

    def __init__(self, tmx_map: Any) -> None:
        self._map = tmx_map

    @classmethod
    def load(cls, path: str | Path) -> TmxAdapter:
        """Load a TMX file through PyTMX's pygame loader."""
        from pytmx.util_pygame import load_pygame

        return cls(load_pygame(str(path)))

    @property
    def map(self) -> Any:
        """The raw map, for the few simulation readers that still need it."""
        return self._map

    @property
    def width(self) -> int:
        return int(self._map.width)

    @property
    def height(self) -> int:
        return int(self._map.height)

    @property
    def tile_width(self) -> int:
        return int(self._map.tilewidth)

    @property
    def tile_height(self) -> int:
        # Tiled maps are square in this game; a partial test stub may carry
        # only ``tilewidth``, so fall back to it rather than raising AttributeError.
        return int(getattr(self._map, "tileheight", self.tile_width))

    def validate(self, expected_tile_size: int, max_tiles: int = 1_000_000) -> None:
        """Reject a map whose geometry the world builder cannot honour.

        A non-square or unexpected tile size would be multiplied by the world's
        tile size in the builder; unbounded dimensions would let a hostile map
        allocate without limit. Both are configuration errors, not gameplay.
        """
        if self.tile_width != expected_tile_size or self.tile_height != expected_tile_size:
            raise ValueError(
                f"map tiles are {self.tile_width}x{self.tile_height}px, the world is "
                f"built on {expected_tile_size}px"
            )
        if self.width <= 0 or self.height <= 0 or self.width * self.height > max_tiles:
            raise ValueError(f"map dimensions {self.width}x{self.height} are invalid or too large")

    def layers(self) -> Iterator[tuple[str, str, Any]]:
        """Yield ``(name, kind, layer)`` in Tiled order; ``kind`` is tile/object/other."""
        names: set[str] = set()
        for layer in self._map.layers:
            name = getattr(layer, "name", "")
            if name in names:
                raise ValueError(f"duplicate Tiled layer name {name!r}")
            names.add(name)
            if isinstance(layer, TiledTileLayer):
                kind = "tile"
            elif isinstance(layer, TiledObjectGroup):
                kind = "object"
            else:
                kind = "other"
            yield name, kind, layer

    def flips(self, gid: int | None) -> tuple[bool, bool]:
        """The (horizontal, vertical) mirror flags of a tile object's gid."""
        if not gid:
            return False, False
        tiledgidmap = getattr(self._map, "tiledgidmap", None)
        gidmap = getattr(self._map, "gidmap", None)
        if tiledgidmap is None or gidmap is None:
            raise ValueError("PyTMX gid map is unavailable; the PyTMX version is unsupported")
        tile = tiledgidmap.get(gid)
        for internal, flags in gidmap.get(tile, ()):
            if internal == gid:
                return bool(flags.flipped_horizontally), bool(flags.flipped_vertically)
        return False, False
