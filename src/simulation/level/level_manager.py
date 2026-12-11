"""Manages level loading and caching with automatic progression."""

import logging
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from pathlib import Path

from src.shared.paths import PROJECT_ROOT, confined_resource_path
from src.simulation.level.level_data import LevelData, LevelDataError
from src.simulation.level.properties import LevelPropertyError
from src.simulation.level.tmx_adapter import TmxAdapter

logger = logging.getLogger(__name__)


def _resolve_level_path(path: str) -> str:
    """Resolve a registered level path, confining data-supplied relative paths.

    An absolute path is supplied by programmatic callers (tests, benchmarks and
    tools build temporary maps in ``tmp_path``); it is already trusted and is
    left unchanged. A relative path may come from ``levels.json``, so it goes
    through the symlink-aware trust boundary instead of the permissive
    resolver. Both forms produce the same string for the shipped levels.
    """
    candidate = Path(path)
    if candidate.is_absolute():
        return str(candidate.resolve())
    return confined_resource_path(path)


LEVEL_PATHS: dict[int, str] = {
    0: "assets/data/levels/0.tmx",
    1: "assets/data/levels/1.tmx",
    2: "assets/data/levels/2.tmx",
    3: "assets/data/levels/3.tmx",
    4: "assets/data/levels/4.tmx",
    5: "assets/data/levels/5.tmx",
    6: "assets/data/levels/6.tmx",
}

#: Where the Tiled maps live, relative to the project root. The debug build
#: registers every map found there; a normal build only knows levels.json.
LEVELS_DIR = "assets/data/levels"
"""Level registry: map ``id -> TMX path``.

Replaces imperative ``level_manager.register(0, ...)`` calls: a new level is
declared here (and its ``level_unlock`` progression in the TMX *Data* layer
properties), without touching game code.
"""


class UnknownLevelError(LookupError):
    """A level id was requested that is not in the registry.

    A ``LookupError`` rather than a bare ``KeyError`` because the two failures
    a caller can hit here are not interchangeable: a registered id whose file
    is missing is a broken installation (``FileNotFoundError``), whereas an
    unregistered id is a bad reference -- typically a save file written by a
    build that shipped a level this one no longer has. The message names the
    known ids, because the id that failed is not the interesting part.
    """

    def __init__(self, level_id: int, known_ids: list[int]) -> None:
        self.level_id = level_id
        self.known_ids = tuple(known_ids)
        known = ", ".join(str(known_id) for known_id in self.known_ids) or "none"
        super().__init__(
            f"Unknown level id {level_id!r}; registered levels: {known}. "
            "A save file written by a build that shipped more levels than this "
            "one references an id that no longer exists."
        )


class LevelLoadError(ValueError):
    """The level file is there, but it cannot be turned into a level.

    pytmx signals a truncated map with a ``ParseError`` and a missing tileset
    with a bare ``Exception``, neither of which says anything about which map
    was being read. ``LevelManager`` is the one place that knows, so this is
    where the path and the original cause are attached. A ``ValueError`` so
    that a caller which already handled a bad value keeps handling it.
    """


class LevelManager:
    """
    Loads and caches level data from disk.

    Levels are registered by numeric ID and loaded on demand.
    Provides a mechanism to advance to the next level in registration order.
    """

    def __init__(self, level_paths: Mapping[int, str] | None = None):
        self.level_paths: dict[int, str] = dict(level_paths) if level_paths else {}
        self._cache: dict[int, LevelData] = {}

    def register(self, level_id: int, path: str) -> None:
        """
        Register a level file with a unique ID.

        Args:
            level_id: Numeric identifier for the level.
            path: File system path to the .tmx file.

        Raises:
            ValueError: A relative path escapes the application root.
        """
        _resolve_level_path(path)  # validate at the trust boundary
        self.level_paths[level_id] = path

    def register_discovered_levels(self, directory: str | Path = LEVELS_DIR) -> None:
        """Register every ``.tmx`` in ``directory`` that is not registered yet.

        Ids start after the highest registered one, so ``levels.json`` keeps
        owning the official ids and a discovered map never shadows one. A
        missing directory registers nothing -- in CI the assets are absent and
        this is a no-op, not a failure. Only the debug build calls it, so the
        shipped progression is untouched.
        """
        root = Path(directory)
        if not root.is_absolute():
            root = PROJECT_ROOT / root
        if not root.is_dir():
            return
        next_id = max(self.level_paths, default=-1) + 1
        known = set(self.level_paths.values())
        for path in sorted(root.glob("*.tmx"), key=lambda tmx: tmx.name):
            try:
                relative = path.relative_to(PROJECT_ROOT).as_posix()
            except ValueError:  # outside the project: keep it as given
                relative = path.as_posix()
            if relative in known:
                continue
            self.level_paths[next_id] = relative
            known.add(relative)
            next_id += 1

    def invalidate(self) -> None:
        """Drop every cached level, so the next :meth:`get` re-reads it.

        PyTMX converts each tile against the display format that was current at
        load time. A display change makes those surfaces stale, and the cache
        would keep handing them back for the rest of the session.
        """
        self._cache.clear()

    def get(self, level_id: int) -> LevelData:
        """
        Retrieve parsed level data, loading it if not yet cached.

        Args:
            level_id: The numeric ID of the level.

        Returns:
            The parsed LevelData object.

        Raises:
            UnknownLevelError: ``level_id`` is not in the registry.
            FileNotFoundError: The level is registered but its file is missing.
            LevelLoadError: The file is there but cannot be turned into a level.
        """
        if level_id not in self._cache:
            if level_id not in self.level_paths:
                raise UnknownLevelError(level_id, sorted(self.level_paths))
            absolute_path = _resolve_level_path(self.level_paths[level_id])
            if not Path(absolute_path).exists():
                raise FileNotFoundError(
                    f"Level file not found: {absolute_path}. "
                    "The 'assets/' directory is required at runtime and must "
                    "be present (clone the repository with assets, or restore "
                    "the missing file)."
                )
            try:
                level_data = LevelData.from_tmx(TmxAdapter.load(absolute_path))
            except LevelDataError, LevelPropertyError:
                raise
            except ET.ParseError as error:
                raise LevelLoadError(f"{absolute_path} cannot be loaded: {error}") from error
            except Exception as error:  # noqa: BLE001 - pytmx raises a bare type
                # pytmx signals a missing tileset with a plain Exception, so
                # this branch cannot be removed. Log the traceback: an adapter
                # bug landing here must be visible as one, not silently filed
                # as "a bad map file".
                logger.error("Unable to load level %s", absolute_path, exc_info=error)
                raise LevelLoadError(f"{absolute_path} cannot be loaded: {error}") from error
            self._cache[level_id] = level_data
        return self._cache[level_id]

    def next_id(self, level_id: int) -> int | None:
        """
        Return the next registered level ID in ascending order.

        Args:
            level_id: The current level ID.

        Returns:
            The next ID if it exists, otherwise None.
        """
        ordered_ids = sorted(self.level_paths.keys())
        if level_id not in ordered_ids:
            return None
        index = ordered_ids.index(level_id)
        if index + 1 < len(ordered_ids):
            return ordered_ids[index + 1]
        return None
