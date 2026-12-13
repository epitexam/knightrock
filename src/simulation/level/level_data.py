"""
Data structures for parsed TMX level data.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

import pygame
from pytmx import TiledMap, TiledObject, TiledObjectGroup, TiledTileLayer

from src.simulation.level.tmx_adapter import TmxAdapter
from src.simulation.settings import World

logger = logging.getLogger(__name__)

#: The object layer that carries a level's settings rather than its world. It
#: is hidden in Tiled as a matter of course, so it is read either way.
DATA_LAYER_NAME = "Data"


class LevelDataError(ValueError):
    """A map cannot be read as the level this game plays.

    A ``ValueError`` because it is a bad value in a file the game was handed,
    and because ``LevelManager`` re-raises pytmx's own failures under a
    ``ValueError`` for the same reason: the fatal screen already reports those.
    """


@dataclass
class TileLayerData:
    """Represents a single tile layer with its tiles."""

    name: str
    tiles: list[tuple[int, int, pygame.Surface]]


@dataclass
class ObjectData:
    """Represents a single object from an object layer.

    ``gid`` is the tile id the TMX object refers to, remapped by pytmx from
    the tileset's own numbering into global ids -- a ``gid="229"`` in the file
    arrives here as 92. It is carried through and not read: image objects are
    loaded by path, and nothing in the world builder resolves tiles by gid. It
    stays so the field is here when something does.
    """

    name: str
    x: float
    y: float
    width: float
    height: float
    gid: int | None
    image: pygame.Surface | None
    points: list[tuple[float, float]] | None
    properties: dict[str, object]
    flip_x: bool = False
    flip_y: bool = False
    """The tile object was mirrored in Tiled. PyTMX records the flags but hands
    back the tile's image unflipped, so the builder applies them itself."""


@dataclass
class ObjectLayerData:
    """Represents an object layer containing multiple objects."""

    name: str
    objects: list[ObjectData]


@dataclass
class LevelConfig:
    """Configuration metadata extracted from the special 'Data' layer.

    The three limits are parsed from the TMX properties the level files
    actually carry (every one of them sets all three) and are not read yet:
    they are shaped for level bounds -- a kill plane at the bottom, a ceiling
    at the top, a horizon for the background -- which has no consumer yet.
    Their siblings are all read, which is what makes the absence visible:
    ``bg`` by the renderer, ``death_border_bottom`` by the respawn system,
    ``level_unlock`` by the notification system. The data stays because the
    data is deliberate; a dead field and an abandoned design look identical
    from here, and only the level files can tell them apart.
    """

    bg: str = ""
    top_limit: float = 0.0
    bottom_limit: float = 0.0
    horizon_line: float = 0.0
    death_border_bottom: float = 0.0
    level_unlock: int = 0


@dataclass
class LevelData:
    """
    Complete parsed representation of a TMX level.

    Contains tile layers, object layers, and configuration metadata.
    """

    width: int
    height: int
    tile_size: int
    tile_layers: dict[str, TileLayerData] = field(default_factory=dict)
    object_layers: dict[str, ObjectLayerData] = field(default_factory=dict)
    config: LevelConfig = field(default_factory=LevelConfig)

    @property
    def pixel_width(self) -> float:
        """Total width of the level in pixels."""
        return self.width * self.tile_size

    @property
    def pixel_height(self) -> float:
        """Total height of the level in pixels."""
        return self.height * self.tile_size

    @classmethod
    def from_tmx(cls, tmx_map: TiledMap) -> LevelData:
        """
        Build a LevelData instance from a pytmx TiledMap.

        A layer the designer hid in Tiled is skipped, with one exception: the
        ``Data`` layer is the level's settings carrier and is routinely hidden
        to keep it out of the editor, so it is read either way. Dropping the
        config along with the visibility flag would silently take the level's
        kill plane and its unlock with it.

        Args:
            tmx_map: The loaded TMX map object.

        Returns:
            A fully populated LevelData object.
        """
        tile_layers: dict[str, TileLayerData] = {}
        object_layers: dict[str, ObjectLayerData] = {}
        config = LevelConfig()
        adapter = tmx_map if isinstance(tmx_map, TmxAdapter) else TmxAdapter(tmx_map)

        for name, kind, layer in adapter.layers():
            if not getattr(layer, "visible", True) and name != DATA_LAYER_NAME:
                logger.warning(
                    "'%s' is hidden in Tiled, so it is not built: it is neither "
                    "drawn nor collided with",
                    name,
                )
                continue
            if kind == "tile":
                tile_layer = cast(TiledTileLayer, layer)
                tile_layers[name] = TileLayerData(name=name, tiles=list(tile_layer.tiles()))
            elif kind == "object":
                object_group = cast(TiledObjectGroup, layer)
                objects = [_object_from_tmx(obj, adapter) for obj in object_group]
                object_layers[name] = ObjectLayerData(name=name, objects=objects)
                if name == DATA_LAYER_NAME and objects:
                    config = _config_from_properties(objects[0].properties)

        try:
            adapter.validate(World.TILE_SIZE)
        except ValueError as error:
            raise LevelDataError(str(error)) from error
        tile_size = adapter.tile_width

        return cls(
            width=adapter.width,
            height=adapter.height,
            tile_size=tile_size,
            tile_layers=tile_layers,
            object_layers=object_layers,
            config=config,
        )


def _gid_flips(tmx_map: TiledMap, gid: int | None) -> tuple[bool, bool]:
    """Compatibility alias; PyTMX's private gid access lives in :class:`TmxAdapter`."""
    return TmxAdapter(tmx_map).flips(gid)


def _object_from_tmx(obj: TiledObject, adapter: TmxAdapter | None = None) -> ObjectData:
    """Convert a pytmx object to our ObjectData structure."""
    raw_points = getattr(obj, "points", None)
    points = [(float(px), float(py)) for px, py in raw_points] if raw_points else None
    flip_x, flip_y = (
        adapter.flips(getattr(obj, "gid", None)) if adapter is not None else (False, False)
    )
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


def _config_from_properties(props: Mapping[str, object]) -> LevelConfig:
    """Extract LevelConfig from the properties of the first Data object."""
    # pytmx reads an empty ``<property value=""/>`` as None, so a designer who
    # clears the background gets ``str(None)`` -- the literal string "None" --
    # rather than the "" the field is documented to default to. Preserving the
    # sentinel here is what lets the renderer tell "no background" apart from
    # a colour somebody typed.
    bg = props.get("bg", "")
    from src.simulation.level.properties import number

    where = "the Data object"
    return LevelConfig(
        bg="" if bg is None else str(bg),
        top_limit=number(props, "top_limit", 0.0, where=where),
        bottom_limit=number(props, "bottom_limit", 0.0, where=where),
        horizon_line=number(props, "horizon_line", 0.0, where=where),
        death_border_bottom=number(props, "death_border_bottom", 0.0, where=where),
        level_unlock=int(number(props, "level_unlock", 0.0, where=where)),
    )
