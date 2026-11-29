"""Shared, bounded surface caches for the two menu views.

``MenuView`` and ``GridView`` used to carry the same single-entry panel cache
with two different field names and two invalidation paths. A panel surface is
a pure function of its size and grid unit, so the policy lives here once.
"""

from __future__ import annotations

from collections.abc import Callable

import pygame


class PanelSurfaceCache:
    """One cached surface, rebuilt only when its key changes."""

    def __init__(self, factory: Callable[[int, int, int], pygame.Surface]) -> None:
        self._factory = factory
        self.surface: pygame.Surface | None = None
        self.key: tuple[int, ...] = (0, 0, 0)

    def get(self, width: int, height: int, unit: int = 1) -> pygame.Surface:
        key = (width, height, unit)
        if self.surface is None or self.key != key:
            self.surface = self._factory(width, height, unit)
            self.key = key
        return self.surface

    def clear(self) -> None:
        self.surface = None
        self.key = (0, 0, 0)
