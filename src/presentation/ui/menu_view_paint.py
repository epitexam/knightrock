# mypy: disable-error-code=attr-defined
"""Text and painting helpers for menu views.

Extracted from ``menu_view.py`` as a mixin: menu behaviour stays in ``MenuView``,
the pixel-level work lives here. The public API is unchanged.
"""

from __future__ import annotations

from typing import Any, cast

import pygame

from src.presentation.ui.fonts import menu_font, menu_font_size
from src.presentation.ui.menu_layout import MenuLayout
from src.presentation.ui.menu_model import MenuModel
from src.presentation.ui.pixel import line_step
from src.presentation.ui.scale import FONT_CACHE_ENTRIES, checked_ui_scale
from src.presentation.ui.shared_cache import PanelSurfaceCache
from src.presentation.ui.styles import (
    GOLD,
    PANEL_BORDER,
    SELECTION_TEXT,
    TEXT_MUTED,
    TEXT_TITLE,
    TEXT_WARN,
)
from src.presentation.ui.text_cache import TextCache, fit_prefix

DESIGN_TITLE = 32
DESCRIPTION_LINES = 2
DESIGN_ITEM = 16
DESIGN_SMALL = 12


class MenuTextPainter:
    # Shared with MenuLayoutPainter: both mixins touch these, and mypy compares
    # their inferred types, so one explicit annotation keeps them in agreement.
    _text_cache_key: tuple[tuple[str, ...], tuple[str, ...], int, Any, str, int] | None
    _scroll_rail: pygame.Rect | None
    _scroll_thumb: pygame.Rect | None
    _item_rects: list[pygame.Rect]
    _fonts: dict[tuple[int, int, int], tuple[pygame.font.Font, ...]]
    _panel_surface: PanelSurfaceCache
    _text_cache: TextCache

    @staticmethod
    def paint(surface: pygame.Surface, placed: MenuLayout) -> None:
        """Blit a layout. Every decision was made by :meth:`layout`."""
        surface.blit(placed.frame, placed.panel.topleft)
        surface.blit(*placed.title)
        for row in placed.rows:
            if row.bar is not None:
                surface.fill(row.bar, row.rect.inflate(placed.bar_inflate, 0))
            surface.blit(row.label, (row.rect.x, row.rect.centery - row.label.get_height() // 2))
            if row.value is not None:
                # Right-aligned, so the values make a column.
                surface.blit(
                    row.value,
                    (
                        row.rect.right - row.value.get_width(),
                        row.rect.centery - row.value.get_height() // 2,
                    ),
                )
        if placed.rail is not None and placed.thumb is not None:
            pygame.draw.rect(surface, PANEL_BORDER, placed.rail, border_radius=2)
            pygame.draw.rect(surface, TEXT_MUTED, placed.thumb, border_radius=2)
        if placed.description is not None:
            surface.blit(*placed.description)
        for footer in placed.footers:
            surface.blit(*footer)

    def _value_color(
        self,
        index: int,
        model: MenuModel,
        highlighted: int = -1,
        highlight_color: tuple[int, int, int] = GOLD,
    ) -> tuple[int, int, int]:
        """The value column, dimmer than the label.

        The label is the row's identity and the value is its state, and the eye
        should land on the former while scanning a menu and on the latter while
        changing one.
        """
        if not model.items[index].enabled:
            return TEXT_MUTED
        if index == model.current_index:
            return SELECTION_TEXT
        if index == highlighted:
            return highlight_color
        return TEXT_MUTED

    def _color(
        self,
        index: int,
        model: MenuModel,
        highlighted: int = -1,
        highlight_color: tuple[int, int, int] = GOLD,
    ) -> tuple[int, int, int]:
        item = model.items[index]
        if item.kind == "header":
            return TEXT_WARN
        if not item.enabled:
            return TEXT_MUTED
        if index == model.current_index:
            return SELECTION_TEXT
        if index == highlighted:
            return highlight_color
        return TEXT_TITLE

    def _render_cached(
        self, font: pygame.font.Font, text: str, color: tuple[int, int, int]
    ) -> pygame.Surface:
        return cast(pygame.Surface, self._text_cache.render(font, text, color))

    def _wrap_text(
        self,
        font: pygame.font.Font,
        text: str,
        color: tuple[int, int, int],
        max_width: int,
    ) -> pygame.Surface:
        """``text`` on up to :data:`DESCRIPTION_LINES` lines, the last one cut if it must."""
        words = text.split()
        lines: list[str] = []
        while words and len(lines) < DESCRIPTION_LINES - 1:
            line = words.pop(0)
            while words and font.size(f"{line} {words[0]}")[0] <= max_width:
                line = f"{line} {words.pop(0)}"
            lines.append(line)
        if words:
            lines.append(" ".join(words))
        rendered = [self._fit_text(font, line, color, max_width) for line in lines]
        if len(rendered) == 1:
            return rendered[0]
        width = max(painted.get_width() for painted in rendered)
        step = line_step(font)
        block = pygame.Surface((width, step * len(rendered)), pygame.SRCALPHA)
        for row, painted in enumerate(rendered):
            block.blit(painted, ((width - painted.get_width()) // 2, row * step))
        return block

    def _fit_text(
        self,
        font: pygame.font.Font,
        text: str,
        color: tuple[int, int, int],
        max_width: int,
    ) -> pygame.Surface:
        """Render ``text`` no wider than ``max_width``, cut with an ellipsis.

        The ellipsis is inside the measurement, so the result never overhangs.
        Cached on the text drawn.
        """
        surface = self._render_cached(font, text, color)
        if surface.get_width() <= max_width:
            return surface
        return self._render_cached(font, fit_prefix(font, text, max_width), color)

    def _fonts_for(self, scale: float) -> tuple[pygame.font.Font, ...]:
        """Title, item and footer fonts for a scale, built once per scale.

        Building a font rasterises its metrics, so all three live in the same
        cache entry: a call site that builds its own is a per-frame font build,
        which is what this cache exists to prevent.
        """
        # Keyed on the pixel sizes, not on the scale: a drag of the window
        # produces a new scale every frame, and a dict keyed on those grows by
        # three font objects per frame of the drag and never gives them back.
        # The sizes are quantised, so a drag that does not move a font size by a
        # whole pixel reuses the fonts it already has.
        key = (
            menu_font_size(DESIGN_TITLE, scale),
            menu_font_size(DESIGN_ITEM, scale),
            menu_font_size(DESIGN_SMALL, scale),
        )
        cached = self._fonts.get(key)
        if cached is None:
            cached = (menu_font(key[0]), menu_font(key[1]), menu_font(key[2]))
            if len(self._fonts) >= FONT_CACHE_ENTRIES:
                # A drag through a hundred densities is not a thing to keep.
                self._fonts.clear()
            self._fonts[key] = cached
        return cached

    def _panel_for(self, width: int, height: int, unit: int = 1) -> pygame.Surface:
        """The panel, painted once per size: a pixel-art frame on the font's grid.

        ``unit`` is one pixel of the font's grid, so the frame's lines are as
        thick as a stroke of a letter: corners cut by one unit, a dark outline,
        and a light rim just inside it. Reused until the size changes.
        """
        return self._panel_surface.get(width, height, unit)

    @staticmethod
    def _valid_scale(scale: float) -> float:
        return checked_ui_scale(scale)

    def reset_cache(self) -> None:
        """Drop the cached fonts and surfaces (display changed)."""
        self._fonts.clear()
        self._panel_surface.clear()
        self._text_cache.clear()
        self._text_cache_key = None
        # The rects from the last draw describe rows that are gone: a click
        # queued behind a window rebuild must hit nothing rather than the wrong
        # row (it was measured 244px off once).
        self._scroll_rail = None
        self._scroll_thumb = None
        self._item_rects = []
