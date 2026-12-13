"""The one place allowed to touch PyTMX.

PyTMX's private gid bookkeeping and its concrete layer classes are version
sensitive: keeping them behind this typed adapter means an upgrade breaks one
contract instead of silently stopping mirrored tile objects from being mirrored
or a layer from being recognised. Everything the simulation receives from here
is plain data.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import cast

from pytmx import TiledMap, TiledObject, TiledObjectGroup, TiledTileLayer

from src.simulation.level.level_data import (
    DATA_LAYER_NAME,
    ObjectData,
    ObjectLayerData,
    TileLayerData,
)

logger = logging.getLogger(__name__)


class TmxAdapter:
    """Typed view over a loaded PyTMX map, owning its version-sensitive bits."""

    def __init__(self, tmx_map: TiledMap) -> None:
        self._map = tmx_map

    @classmethod
    def load(cls, path: str | Path) -> TmxAdapter:
        """Load a TMX file through PyTMX's pygame loader."""
        from pytmx.util_pygame import load_pygame

        return cls(load_pygame(str(path)))

    @property
    def map(self) -> TiledMap:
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

    def layers(self) -> Iterator[tuple[str, str, object]]:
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

    def read_layers(self) -> Iterator[TileLayerData | ObjectLayerData]:
        for name, kind, layer in self.layers():
            if not getattr(layer, "visible", True) and name != DATA_LAYER_NAME:
                logger.warning(
                    "'%s' is hidden in Tiled, so it is not built: it is neither drawn nor collided with",
                    name,
                )
                continue
            if kind == "tile":
                yield TileLayerData(name=name, tiles=list(cast(TiledTileLayer, layer).tiles()))
            elif kind == "object":
                objects = [_object_from_tmx(obj, self) for obj in cast(TiledObjectGroup, layer)]
                yield ObjectLayerData(name=name, objects=objects)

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


def _object_from_tmx(obj: TiledObject, adapter: TmxAdapter) -> ObjectData:
    """Convert a pytmx object to our ObjectData structure."""
    raw_points = getattr(obj, "points", None)
    points = [(float(px), float(py)) for px, py in raw_points] if raw_points else None
    flip_x, flip_y = adapter.flips(getattr(obj, "gid", None))
    return ObjectData(
        name=obj.name or "",
        x=obj.x,
        y=obj.y,
        width=obj.width or 0.0,
        height=obj.height or 0.0,
        gid=getattr(obj, "gid", None),
        image=getattr(obj, "image", None),
        points=points,
        properties=dict(obj.properties or {}),
        flip_x=flip_x,
        flip_y=flip_y,
    )
