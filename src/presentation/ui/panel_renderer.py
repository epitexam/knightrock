import warnings
from collections import OrderedDict

import pygame

from src.presentation.ui.fonts import menu_font, menu_font_size
from src.presentation.ui.panel_layout import (
    PANEL_CLOSE_BOX,
    PANEL_CLOSE_INSET,
    PANEL_MARGIN,
    PanelInteraction,
    PanelLayout,
    PanelLayoutError,
    _checked_panel_scale,
    _close_glyph,
    close_box_rect,
)
from src.presentation.ui.pixel import font_unit, pixel_frame
from src.presentation.ui.scale import screen_scale, world_scale
from src.presentation.ui.styles import (
    PANEL_BG,
    PANEL_BORDER,
    SELECTION_BG,
    SELECTION_TEXT,
    TEXT_MUTED,
    TEXT_WARN,
)
from src.presentation.ui.text_cache import TextCache
from src.simulation.settings import Debug

#: A panel title's colour: the menus' section headings.
PANEL_TITLE_COLOR = TEXT_WARN

#: Close button geometry (px): box side, inset from the panel corner, and the
#: air kept left of the box so the ``×`` never sits on the title or first line.
PANEL_CLOSE_GAP = 6

#: Margin (px) kept between the panels and the display border: shared by the
#: column flow and by the clamping of a manually dropped panel.

#: Design-size padding inside a panel and the gap under its title. They are
#: scaled by the panel renderer's screen scale, because a panel whose text is
#: drawn twice as large and whose padding is not has its first line sitting on
#: its own border.
PANEL_PADDING = 12
PANEL_TITLE_GAP = 8


_compact_panels = True


def compact_panels() -> bool:
    """Whether the panels use the compact layout."""
    return _compact_panels


def set_compact_panels(compact: bool) -> None:
    """Choose the panel layout. A developer setting, not a size heuristic."""
    global _compact_panels
    _compact_panels = compact


class PanelRenderer:
    """Render debug panels and cache fonts.

    Two scales, and the difference matters. The **world** scale -- the target's
    pixel density -- governs what annotates the world: the label cards pinned
    above a sprite, the panel widths a hitbox outline has to sit inside. The
    **screen** scale governs the panels themselves, and is capped
    (:func:`src.presentation.ui.scale.screen_scale`) because a panel is furniture: at 4K,
    scaling it by the density would spend a quarter of the display saying the
    same thing three times larger.

    Both are read from the render target, never configured, so a window resize
    or a whole-pixel change re-derives them with everything else. The numbers in
    :class:`src.simulation.settings.Debug` are *design* pixels -- the ones that were
    right when a world unit was one target pixel -- and they are scaled from
    here.
    """

    def __init__(
        self,
        surface: pygame.Surface,
        *,
        density: float = 1.0,
        panel_scale: float = 1.0,
        text_cache_capacity: int = 1024,
    ) -> None:
        self.surface = surface
        if text_cache_capacity < 0:
            raise ValueError("text_cache_capacity must be non-negative")
        self.text_cache_capacity = text_cache_capacity

        self._world_scale = world_scale(density)
        #: The window's own density, kept so :meth:`set_surface` can re-derive the
        #: screen scale from it *and* re-apply the preference, rather than
        #: recomputing one number and silently dropping the other.
        self._density = density
        #: The player's panel-scale preference, kept apart from the density for
        #: the same reason: the two are multiplied together and must be separable.
        self._panel_scale = _checked_panel_scale(panel_scale)
        self._screen_scale = screen_scale(density) * self._panel_scale
        self._build_fonts()

        self._text_cache = TextCache(text_cache_capacity)
        self._background_cache: OrderedDict[
            tuple[int, int, tuple[int, int, int, int]], pygame.Surface
        ] = OrderedDict()
        #: Panel ids closed this frame set (draw_panel leaves them out).
        self.interaction = PanelInteraction(self._screen_scale)
        #: A help line drawn under a panel's rows, by panel id: how to get
        #: around the panels, on the one being looked at, as the menus do.
        self.footers: dict[str, str] = {}

    @property
    def line_height(self) -> int:
        """A panel row: the pixel font's line, and the leading it lacks."""
        size = self.debug_font.get_linesize()
        return size + max(3, size // 4)

    def _px(self, value: float) -> int:
        """A panel dimension written for the design size, in whole target pixels."""
        return max(1, round(value * self._screen_scale))

    def _border(self) -> int:
        """The panel outline, at least one pixel however small the window."""
        return self._px(1)

    @property
    def screen_scale(self) -> float:
        """Scale of the panels and their hit boxes: the display's, capped, times the
        player's preference.

        A multiplier rather than a replacement, so shrinking the panels does not
        also flatten the density behaviour: a 4K window still gets panels larger
        than the design size, just smaller by the chosen factor.
        """
        return self._screen_scale

    @property
    def panel_scale(self) -> float:
        """The player's preference on its own, as it was asked for.

        The resolved :attr:`screen_scale` is this times the window's density, and
        the two are not interchangeable: 0.5 on a 1440p window resolves to
        something well under 0.5, so a panel reporting ``panel_scale == 1.0``
        while drawing at half size is correct, not a bug.
        """
        return self._panel_scale

    def set_panel_scale(self, scale: float) -> None:
        """Apply the player's panel-scale preference, live.

        Everything screen-space follows this one number -- the three panel fonts,
        the padding and gaps through :meth:`_px`, the close-button box, and
        ``interaction.scale`` for its hit box -- so the change is one number plus
        the rebuild that number implies. The fonts are not optional: they are
        sized *from* the scale, so keeping them would draw 24px text inside a box
        measured for 10px.

        The text cache has to go with them. It keys on ``(text, id(font),
        color)``, and CPython reuses an ``id`` after a collection, so a stale
        surface can be served for a font that no longer exists.

        Refuses a non-positive scale rather than clamping it: below 1 the panels
        stop being readable and the correct answer at that point is the compact
        layout, which drops rows rather than shrinking them.
        """
        self._panel_scale = _checked_panel_scale(scale)
        self._apply_screen_scale(screen_scale(self._density) * self._panel_scale)

    def _apply_screen_scale(self, screen: float) -> None:
        """Rebuild everything that follows from the screen scale, if it moved.

        The fonts, both caches and the interaction's copy of the scale are all
        derived, so they all have to move together -- :meth:`_build_fonts` sizes
        from the scale, the caches are keyed on the fonts they were rendered with,
        and ``interaction.scale`` is what makes the close box's hit area the size
        of the box that was drawn.
        """
        if screen == self._screen_scale:
            return
        self._screen_scale = screen
        self._build_fonts()
        self.clear_text_cache()
        self._background_cache.clear()
        self.interaction.scale = screen
        self.interaction.clamp_positions((self.surface.get_width(), self.surface.get_height()))

    @property
    def world_scale(self) -> float:
        """Scale of the overlays that annotate the world: strokes and label cards."""
        return self._world_scale

    def _build_fonts(self) -> None:
        """(Re)build the five fonts the debug layer paints with.

        Two families, so the two scales have to be applied to the right ones: the
        world cards scale with the world, the panels with the screen.
        """
        # The menu font, on its 8-pixel grid, as in the menus.
        self.debug_font = menu_font(menu_font_size(Debug.FONT_SIZE, self._screen_scale))
        self.title_font = menu_font(menu_font_size(Debug.TITLE_FONT_SIZE, self._screen_scale))
        self.label_font = menu_font(menu_font_size(Debug.LABEL_FONT_SIZE, self._screen_scale))
        # World-space entity cards: small, so a card does not cover its sprite.
        self.world_title_font = menu_font(
            menu_font_size(Debug.WORLD_TITLE_FONT_SIZE, self._world_scale)
        )
        self.world_label_font = menu_font(
            menu_font_size(Debug.WORLD_LABEL_FONT_SIZE, self._world_scale)
        )
        # The intent marks are read at a glance during a fight, so they get
        # their own, larger size rather than sharing a card's tiny label font.
        self.world_mark_font = menu_font(
            menu_font_size(Debug.WORLD_MARK_FONT_SIZE, self._world_scale)
        )

    def set_surface(self, surface: pygame.Surface, density: float = 1.0) -> None:
        """Adopt a new render target, and re-derive the scales from it.

        ``density`` is the target's pixel density, read off the camera by the
        renderer. A window change and a whole-pixel change both land here, and
        both change the answer, so neither can be applied anywhere else without
        a second copy of this arithmetic to drift from it.

        The panel-scale preference is re-applied rather than recomputed away. The
        screen scale used to be assigned from the density here, against a guard
        comparing it with the current value -- and once the current value was
        density * preference, that comparison could not tell whether the density
        had changed or the product had, so a window resize after the player had
        chosen a scale put the panels back with nothing to show for it.
        """
        self.surface = surface
        self._density = density
        self._apply_screen_scale(screen_scale(density) * self._panel_scale)
        world = world_scale(density)
        if world != self._world_scale:
            self._world_scale = world
            self._build_fonts()
        # Cleared unconditionally: a new surface invalidates every surface the
        # cache holds even when the scale did not move.
        self.clear_text_cache()
        self.interaction.clamp_positions((surface.get_width(), surface.get_height()))

    @property
    def text_cache_stats(self) -> dict[str, int]:
        return {
            "hits": self._text_cache.hits,
            "misses": self._text_cache.misses,
            "entries": len(self._text_cache),
        }

    def clear_text_cache(self) -> None:
        self._text_cache.clear()

    def render_text(
        self, text: str, font: pygame.font.Font, color: tuple[int, int, int]
    ) -> pygame.Surface:
        return self._text_cache.render(font, text, color)

    def measure_panel(
        self,
        lines: list[str],
        title: str | None = None,
        title_font: pygame.font.Font | None = None,
        line_height: int | None = None,
        padding: int | None = None,
        title_gap: int | None = None,
        reserve_close: bool = False,
        footer: str | None = None,
    ) -> tuple[int, int]:
        """Measure a panel without drawing it (layout pass before ``draw``).

        ``reserve_close`` widens the panel just enough for the ``×`` button
        plus the gap kept left of it, so the header text never runs under
        the glyph: every caller that places a *closable* panel (an
        interactive debug panel) measures with it, and :meth:`draw_panel`
        then draws exactly the size that was reserved.
        """
        title_font = title_font or self.title_font
        line_height = line_height if line_height is not None else self.line_height
        padding = self._px(PANEL_PADDING) if padding is None else padding
        title_gap = self._px(PANEL_TITLE_GAP) if title_gap is None else title_gap

        max_w = 0
        for line in lines:
            max_w = max(max_w, self.render_text(line, self.debug_font, TEXT_MUTED).get_width())
        title_w = 0
        title_block_h = 0
        if title:
            title_surf = self.render_text(title, title_font, PANEL_TITLE_COLOR)
            title_w = title_surf.get_width()
            max_w = max(max_w, title_w)
            title_block_h = title_surf.get_height() + title_gap + 1 + title_gap

        panel_w = max_w + padding * 2
        if reserve_close:
            header_w = title_w or max_w  # untitled: also clear of the first line
            panel_w = max(
                panel_w,
                header_w
                + self._px(PANEL_CLOSE_GAP)
                + max(6, round(PANEL_CLOSE_BOX * self._screen_scale))
                + self._px(PANEL_CLOSE_INSET)
                + padding,
            )
        panel_h = title_block_h + len(lines) * line_height + padding * 2
        if footer:
            footer_w = self.render_text(footer, self.debug_font, TEXT_MUTED).get_width()
            panel_w = max(panel_w, footer_w + padding * 2)
            panel_h += title_gap + 1 + line_height
        return panel_w, panel_h

    def _clamp_panel(self, x: int, y: int, w: int, h: int) -> tuple[int, int]:
        """Keep a manually placed panel fully inside the display (margin aside)."""
        screen = self.surface.get_rect()
        margin = self._px(PANEL_MARGIN)
        return (
            max(margin, min(x, max(margin, screen.width - margin - w))),
            max(margin, min(y, max(margin, screen.height - margin - h))),
        )

    def _place_panel(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        layout: PanelLayout | None,
        panel_id: str | None,
    ) -> tuple[int, int] | None:
        override = self.interaction.position_for(panel_id) if panel_id is not None else None
        try:
            if panel_id is not None and override is not None and layout is not None:
                x, y = layout.place_at(override[0], override[1], w, h)
                self.interaction.set_position(panel_id, (x, y))
            elif panel_id is not None and override is not None:
                x, y = self._clamp_panel(override[0], override[1], w, h)
                self.interaction.set_position(panel_id, (x, y))
            elif layout is not None:
                x, y = layout.place(w, h)
        except PanelLayoutError as error:
            if panel_id is not None:
                self.interaction.positions.pop(panel_id, None)
                if self.interaction.drag_id == panel_id:
                    self.interaction.cancel_drag()
            warnings.warn(str(error), RuntimeWarning, stacklevel=2)
            return None
        return x, y

    def _panel_surface(
        self, width: int, height: int, color: tuple[int, int, int, int]
    ) -> pygame.Surface:
        key = (width, height, color)
        cached = self._background_cache.get(key)
        if cached is not None:
            self._background_cache.move_to_end(key)
            return cached
        surface = pixel_frame(width, height, font_unit(self.debug_font), color)
        self._background_cache[key] = surface
        if len(self._background_cache) > 16:
            self._background_cache.popitem(last=False)
        return surface

    def draw_panel(
        self,
        x: int,
        y: int,
        lines: list[str],
        color: tuple[int, int, int, int] = PANEL_BG,
        text_color: tuple[int, int, int] = TEXT_MUTED,
        title: str | None = None,
        line_colors: dict[int, tuple[int, int, int]] | None = None,
        title_font: pygame.font.Font | None = None,
        line_height: int | None = None,
        padding: int | None = None,
        title_gap: int | None = None,
        layout: PanelLayout | None = None,
        panel_id: str | None = None,
    ) -> int:
        """Draw a semi-transparent debug panel with optional title and colored lines.

        The ``title_font`` / ``line_height`` / ``padding`` / ``title_gap``
        parameters let menu scenes breathe: the debug overlays keep the
        compact defaults while full-screen menus use larger spacing and a
        dedicated title font. ``line_height`` defaults to the font's own
        line advance so rows never overlap. With ``layout``, the ``x``/``y``
        hint is ignored: the panel is measured, placed by the column flow,
        and drawn there.

        ``panel_id`` makes the panel interactive: it gains a ``×`` in its
        top-right corner, is skipped entirely while closed, follows the spot
        stored by a drag & drop, and registers its rect so the next frame can
        hit test it. A dragged panel is placed at its drop position — clamped
        inside the display — and the column flow packs the remaining panels
        around it, so responsiveness survives a drop.
        """
        if padding is None:
            padding = self._px(PANEL_PADDING)
        if title_gap is None:
            title_gap = self._px(PANEL_TITLE_GAP)
        if panel_id is not None and self.interaction.is_closed(panel_id):
            return 0
        footer = self.footers.get(panel_id) if panel_id is not None else None

        line_colors = line_colors or {}
        title_font = title_font or self.title_font
        line_height = line_height if line_height is not None else self.line_height

        panel_w, panel_h = self.measure_panel(
            lines,
            title=title,
            title_font=title_font,
            line_height=line_height,
            padding=padding,
            title_gap=title_gap,
            reserve_close=panel_id is not None,
            footer=footer,
        )

        position = self._place_panel(x, y, panel_w, panel_h, layout, panel_id)
        if position is None:
            return 0
        x, y = position

        rendered_lines = [
            self.render_text(line, self.debug_font, line_colors.get(i, text_color))
            for i, line in enumerate(lines)
        ]
        title_surf = self.render_text(title, title_font, PANEL_TITLE_COLOR) if title else None

        bg = self._panel_surface(panel_w, panel_h, color)
        self.surface.blit(bg, (x, y))

        content_y = y + padding
        if title_surf:
            self.surface.blit(title_surf, (x + padding, content_y))
            content_y += title_surf.get_height() + title_gap
            self.surface.fill(
                PANEL_BORDER,
                pygame.Rect(x + padding, content_y, panel_w - padding * 2, 1),
            )
            content_y += title_gap + 1

        for i, surf in enumerate(rendered_lines):
            self.surface.blit(surf, (x + padding, content_y + i * line_height))

        if footer:
            rule_y = content_y + len(rendered_lines) * line_height + title_gap // 2
            self.surface.fill(
                PANEL_BORDER, pygame.Rect(x + padding, rule_y, panel_w - padding * 2, 1)
            )
            self.surface.blit(
                self.render_text(footer, self.debug_font, TEXT_MUTED),
                (x + padding, rule_y + 1 + title_gap // 2),
            )

        if panel_id is not None:
            self.draw_close_button(x, y, panel_w, panel_id)
            self.interaction.register(panel_id, pygame.Rect(x, y, panel_w, panel_h))

        return panel_h + padding

    def draw_close_button(
        self, x: int, y: int, panel_w: int, panel_id: str | None = None
    ) -> pygame.Rect:
        """Draw the ``×`` in a panel's top-right corner; returns its hit box.

        The glyph highlights while the cursor hovers the box registered on
        the previous frame — the one the player can actually see, and the
        very same rect a click is tested against.
        """
        rect = close_box_rect(x + panel_w, y, self._screen_scale)
        hover_rect = self.interaction.close_rect(panel_id) if panel_id is not None else None
        pointer = self.interaction.pointer
        hovered = bool(hover_rect and pointer is not None and hover_rect.collidepoint(pointer))

        # The menus' one mark for "a press acts here": the gold bar.
        if hovered:
            self.surface.fill(SELECTION_BG, rect)
        else:
            pygame.draw.rect(self.surface, PANEL_BORDER, rect, width=self._border())
        color = SELECTION_TEXT if hovered else TEXT_MUTED
        first, second, stroke = _close_glyph(rect)
        pygame.draw.line(self.surface, color, first, second, stroke)
        pygame.draw.line(self.surface, color, (second[0], first[1]), (first[0], second[1]), stroke)
        return rect

    def get_panel_width(self, lines: list[str]) -> int:
        """Compute panel width for positioning (e.g., performance panel on the right)."""
        max_w = max(
            self.render_text(line, self.debug_font, TEXT_MUTED).get_width() for line in lines
        )
        return max_w + 24
