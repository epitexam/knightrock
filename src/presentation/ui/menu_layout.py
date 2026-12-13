# mypy: disable-error-code=attr-defined
"""Layout/measurement helpers for menu views.

Extracted from ``menu_view.py`` as a mixin: menu behaviour stays in ``MenuView``,
the pixel-level work lives here. The public API is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pygame

from src.presentation.ui.menu_model import MenuItem, MenuModel
from src.presentation.ui.metrics import Metrics
from src.presentation.ui.pixel import line_step
from src.presentation.ui.styles import SELECTION_BG, SELECTION_FLASH, TEXT_MUTED

DESCRIPTION_LINES = 2
DESCRIPTION_MIN_WIDTH = 480
DESIGN_ITEM = 16
DESIGN_SMALL = 12


def _decorated(item: MenuItem, selected: bool) -> str:
    """A row's value with what pressing it does: ``›`` opens, ``◀ ▶`` changes.

    The arrows are drawn on the selected row only, and spaces stand in for them
    elsewhere, so the column keeps its width as the selection moves.
    """
    if item.kind in ("list", "page"):
        return f"{item.value} ›" if item.value else "›"
    if item.kind == "toggle":
        return f"◀ {item.value} ▶" if selected else f"  {item.value}  "
    return item.value


@dataclass(frozen=True)
class PlacedRow:
    """One row as laid out: its rect, its text, and its bar colour if selected."""

    rect: pygame.Rect
    label: pygame.Surface
    value: pygame.Surface | None
    bar: tuple[int, int, int] | None


@dataclass(frozen=True)
class MenuLayout:
    """Everything :meth:`MenuView.paint` blits, already placed.

    Text pieces are ``(surface, topleft)`` pairs.
    """

    panel: pygame.Rect
    frame: pygame.Surface
    title: tuple[pygame.Surface, tuple[int, int]]
    rows: list[PlacedRow]
    bar_inflate: int
    rail: pygame.Rect | None
    thumb: pygame.Rect | None
    description: tuple[pygame.Surface, tuple[int, int]] | None
    footers: list[tuple[pygame.Surface, tuple[int, int]]] = field(default_factory=list)


@dataclass(frozen=True)
class _Bands:
    """The vertical budget of one layout: row height, shown rows, footer bands."""

    item_height: int
    first: int
    visible: int
    footer_step: int
    description_height: int


@dataclass(frozen=True)
class _Content:
    """The rendered text of one layout and the panel width that holds it."""

    title: pygame.Surface
    labels: list[pygame.Surface]
    values: list[pygame.Surface | None]
    description: pygame.Surface | None
    footers: list[pygame.Surface]
    panel_width: int


class MenuLayoutPainter:
    # Assigned by the painter and read back on the next draw.
    _metrics: Metrics
    _width_key: tuple[tuple[str, ...], str, tuple[int, int], float] | None
    _sticky_width: int
    _text_cache_key: tuple[tuple[str, ...], tuple[str, ...], int, float, str, int] | None

    def _bands(
        self,
        surface: pygame.Surface,
        model: MenuModel,
        footers: tuple[str, ...],
        has_notes: bool,
        scroll: int,
        scrollable: bool,
    ) -> _Bands:
        """The vertical budget: how tall a row is and which rows are shown.

        Measured against the whole window, not from ``top`` down: a panel too
        tall for ``top`` is pulled up towards the margin.
        """
        title_font, item_font, footer_font = self._fonts_for(self._scale)
        metrics = self._metrics
        row_count = len(model.items)
        footer_step = line_step(footer_font) + metrics.gap // 2
        # Always two lines when there is a note, whatever its length, so the
        # panel's height does not follow the note from row to row.
        description_height = (
            line_step(footer_font) * DESCRIPTION_LINES + metrics.gap // 2 if has_notes else 0
        )
        row_budget = (
            max(metrics.px(120), surface.get_height() - metrics.margin * 2)
            - metrics.panel_padding * 2
            - title_font.get_linesize()
            - metrics.panel_title_gap
            - description_height
            - footer_step * len(footers)
        )
        item_height = max(
            item_font.get_linesize(),
            min(metrics.panel_row, row_budget // max(1, row_count)),
        )
        visible = row_count
        if scrollable:
            visible = max(1, min(row_count, row_budget // max(1, item_height)))
        first = max(0, min(scroll, row_count - visible)) if scrollable else 0
        return _Bands(item_height, first, visible, footer_step, description_height)

    def _content(
        self,
        surface: pygame.Surface,
        title: str,
        title_color: tuple[int, int, int],
        model: MenuModel,
        bands: _Bands,
        highlighted: int,
        highlight_color: tuple[int, int, int],
        footers: tuple[str, ...],
        description: str,
        notes: tuple[str, ...],
    ) -> _Content:
        """Every piece of text, rendered once, and the panel width that holds it.

        The content decides the width and the window caps it; a row still too
        wide is cut, value first.
        """
        title_font, item_font, footer_font = self._fonts_for(self._scale)
        metrics = self._metrics
        padding = metrics.panel_padding
        labels = [item.label for item in model.items]
        values = [
            _decorated(item, index == model.current_index) for index, item in enumerate(model.items)
        ]
        shown = range(bands.first, bands.first + bands.visible)
        cache_key = (
            tuple(labels[bands.first : bands.first + bands.visible]),
            tuple(values[bands.first : bands.first + bands.visible]),
            model.current_index,
            self._scale,
            description,
            bands.first,
        )
        # The text cache keys on font, text, colour and width, so a selection
        # change naturally re-renders only the rows whose colour changed.
        # Clearing it here used to rebuild every label on one arrow press.
        self._text_cache_key = cache_key
        title_surface = self._render_cached(title_font, title, title_color)
        label_surfaces = [
            self._render_cached(
                item_font, labels[index], self._color(index, model, highlighted, highlight_color)
            )
            for index in shown
        ]
        value_surfaces: list[pygame.Surface | None] = [
            self._render_cached(
                item_font,
                values[index],
                self._value_color(index, model, highlighted, highlight_color),
            )
            if values[index]
            else None
            for index in shown
        ]
        window_text_width = surface.get_width() - metrics.margin * 2 - padding * 2
        footer_surfaces = [
            self._fit_text(footer_font, text, TEXT_MUTED, window_text_width) for text in footers
        ]
        label_width = max(
            [rendered.get_width() for rendered in label_surfaces] + [title_surface.get_width()]
        )
        value_width = max(
            (rendered.get_width() for rendered in value_surfaces if rendered), default=0
        )
        rows_width = label_width + (metrics.value_gap + value_width if value_width else 0)
        # One width for every note of the page, wide enough for the longest to
        # fit on its lines, so the panel does not change width with the focus.
        note_width = 0
        if notes:
            note_width = min(
                window_text_width,
                max(
                    rows_width,
                    metrics.px(DESCRIPTION_MIN_WIDTH),
                    max(footer_font.size(note)[0] for note in notes) // DESCRIPTION_LINES
                    + footer_font.size("M" * 6)[0],
                ),
            )
        description_surface = (
            self._wrap_text(footer_font, description, TEXT_MUTED, note_width or window_text_width)
            if description
            else None
        )
        self._description_width = description_surface.get_width() if description_surface else 0
        footer_width = max((footer.get_width() for footer in footer_surfaces), default=0)
        content_width = max(rows_width, note_width, self._description_width, footer_width)
        panel_width = self._panel_width(content_width + padding * 2, model, title, surface)
        self._cut_rows_to_fit(
            label_surfaces,
            value_surfaces,
            labels,
            values,
            bands.first,
            panel_width - padding * 2,
            item_font,
            model,
            highlighted,
            highlight_color,
        )
        return _Content(
            title_surface,
            label_surfaces,
            value_surfaces,
            description_surface,
            footer_surfaces,
            panel_width,
        )

    def _place(
        self,
        surface: pygame.Surface,
        top: int,
        model: MenuModel,
        bands: _Bands,
        content: _Content,
        highlighted: int,
    ) -> MenuLayout:
        """Position the panel and every piece in it, and publish the hit-test rects."""
        _, item_font, footer_font = self._fonts_for(self._scale)
        metrics = self._metrics
        padding, title_gap = metrics.panel_padding, metrics.panel_title_gap
        title_surface, panel_width = content.title, content.panel_width
        footer_height = bands.footer_step * len(content.footers)
        panel_height = (
            padding * 2
            + title_surface.get_height()
            + title_gap
            + bands.item_height * bands.visible
            + bands.description_height
            + footer_height
        )
        panel = pygame.Rect(
            (surface.get_width() - panel_width) // 2,
            min(top, max(metrics.margin, surface.get_height() - panel_height - metrics.margin)),
            panel_width,
            panel_height,
        )
        item_top = panel.y + padding + title_surface.get_height() + title_gap
        self._item_rects = [pygame.Rect(0, 0, 0, 0) for _ in model.items]
        rows: list[PlacedRow] = []
        for offset in range(bands.visible):
            index = bands.first + offset
            rect = pygame.Rect(
                panel.x + padding,
                item_top + offset * bands.item_height,
                panel_width - padding * 2,
                bands.item_height,
            )
            self._item_rects[index] = rect
            bar = None
            if index == model.current_index:
                # One mark for "a press acts here", whichever device moved it;
                # the flash after a change is the same bar, lit.
                bar = SELECTION_FLASH if index == highlighted else SELECTION_BG
            rows.append(PlacedRow(rect, content.labels[offset], content.values[offset], bar))
        self._scroll_rail, self._scroll_thumb = self._rail_geometry(
            panel.right - padding,
            padding,
            item_top,
            bands.item_height * bands.visible,
            bands.first,
            bands.visible,
            len(model.items),
        )
        footer_y = panel.bottom - padding - footer_height
        # A help line's leading goes above it, between it and the rows, rather
        # than below it, where the padding already is.
        footer_leading = bands.footer_step - footer_font.get_linesize()
        placed_description = None
        if content.description is not None:
            placed_description = (
                content.description,
                (
                    panel.x + (panel_width - content.description.get_width()) // 2,
                    footer_y - bands.description_height + footer_leading + metrics.gap // 4,
                ),
            )
        placed_footers = [
            (
                footer,
                (
                    panel.x + (panel_width - footer.get_width()) // 2,
                    footer_y + footer_leading + n * bands.footer_step,
                ),
            )
            for n, footer in enumerate(content.footers)
        ]
        return MenuLayout(
            panel=panel,
            frame=self._panel_for(panel_width, panel_height, max(1, item_font.get_height() // 8)),
            title=(
                title_surface,
                (panel.x + (panel_width - title_surface.get_width()) // 2, panel.y + padding),
            ),
            rows=rows,
            bar_inflate=padding // 2,
            rail=self._scroll_rail,
            thumb=self._scroll_thumb,
            description=placed_description,
            footers=placed_footers,
        )

    def _panel_width(
        self, natural: int, model: MenuModel, title: str, surface: pygame.Surface
    ) -> int:
        """The panel's width: its content's, floored, sticky, and capped by the window.

        Sticky while the same rows are on the same target: a value that changes
        length (VSync, Frame limit) must not make the panel breathe and slide the
        rows out from under the pointer.
        """
        metrics = self._metrics
        natural = max(natural, metrics.panel_min_width)
        key = (tuple(item.action for item in model.items), title, surface.get_size(), self._scale)
        if key == self._width_key:
            natural = max(natural, self._sticky_width)
        self._width_key = key
        self._sticky_width = natural
        return min(natural, max(1, surface.get_width() - metrics.margin * 2))

    def _cut_rows_to_fit(
        self,
        label_surfaces: list[pygame.Surface],
        value_surfaces: list[pygame.Surface | None],
        labels: list[str],
        values: list[str],
        first: int,
        inner_width: int,
        item_font: pygame.font.Font,
        model: MenuModel,
        highlighted: int,
        highlight_color: tuple[int, int, int],
    ) -> None:
        """Cut, value first, every row too wide for the panel, in place.

        Rather than painting its label and its value over each other.
        """
        gap = self._metrics.value_gap
        for offset, label_surface in enumerate(label_surfaces):
            index = first + offset
            value_surface = value_surfaces[offset]
            value_w = value_surface.get_width() + gap if value_surface else 0
            if label_surface.get_width() + value_w <= inner_width:
                continue
            if value_surface is not None:
                room = max(inner_width // 3, inner_width - label_surface.get_width() - gap)
                value_surface = self._fit_text(
                    item_font,
                    values[index],
                    self._value_color(index, model, highlighted, highlight_color),
                    room,
                )
                value_surfaces[offset] = value_surface
                value_w = value_surface.get_width() + gap
            label_surfaces[offset] = self._fit_text(
                item_font,
                labels[index],
                self._color(index, model, highlighted, highlight_color),
                max(1, inner_width - value_w),
            )

    def _rail_geometry(
        self,
        gutter_left: int,
        gutter_width: int,
        rows_top: int,
        rows_height: int,
        first: int,
        visible: int,
        total: int,
    ) -> tuple[pygame.Rect | None, pygame.Rect | None]:
        """The scroll rail and its thumb, or ``(None, None)`` when the list fits.

        The rail sits in the right padding gutter, which no label or value
        reaches. The thumb's height is the visible fraction of the list and its
        place the scrolled-to fraction. Nothing is shown for a list that fits:
        a rail beside a complete list is a lie about it.
        """
        if total <= visible or rows_height <= 0:
            return None, None
        metrics = self._metrics
        width = max(2, metrics.px(4))
        rail = pygame.Rect(gutter_left + (gutter_width - width) // 2, rows_top, width, rows_height)
        # Floored, so a nearly whole list still shows a thumb and not a line.
        thumb_height = max(max(1, metrics.px(12)), round(rail.height * visible / total))
        travel = max(0, rail.height - thumb_height)
        thumb_y = rail.top + round(travel * first / max(1, total - visible))
        return rail, pygame.Rect(rail.x, thumb_y, rail.width, thumb_height)
