"""The last screen: a scrollable traceback and two ways out.

The fatal log is the artifact a player can send; this screen is the courtesy on
top of it. It is a real scene, so it gets the same render target, event routing
and scaling as every menu, but it never touches the crashed world underneath.

The traceback is rendered as one surface with pygame-ce's ``wraplength`` (which
also honours the newlines ``traceback.format_exception`` writes). Scrolling is
a pixel window into that surface, independent of the menu model: only the two
buttons below are menu rows.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pygame

from src.application.error_report import ErrorReport
from src.application.scene import Scene
from src.platform.input.event_router import RoutedInput
from src.presentation.ui.fonts import menu_font, menu_font_size
from src.presentation.ui.menu_model import MenuAction, MenuItem, MenuModel
from src.presentation.ui.menu_view import DESIGN_ITEM, DESIGN_SMALL, DESIGN_TITLE, MenuView
from src.presentation.ui.pixel import line_step
from src.presentation.ui.styles import PANEL_BG, TEXT_CRIT, TEXT_MUTED
from src.presentation.ui.text import t
from src.shared.colors import Colors
from src.shared.input_actions import InputAction

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext

#: Gap between the box's edges and its contents, in target pixels.
GAP = 8


def _fit_line(text: str, font: pygame.font.Font, width: int) -> str:
    """Ellipsize a single header line so it never runs outside the panel."""
    if font.size(text)[0] <= width:
        return text
    while text and font.size(text + "…")[0] > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap_lines(text: str, font: pygame.font.Font, width: int, limit: int = 2) -> list[str]:
    """Greedy word wrap, capped at ``limit`` lines with an ellipsis on the last."""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if font.size(candidate)[0] <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = word
        else:
            current = word
        if len(lines) == limit:
            break
    if current and len(lines) < limit:
        lines.append(current)
    if len(lines) == limit and len(" ".join(lines)) < len(text):
        last = lines[-1]
        while last and font.size(last + "…")[0] > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines[:limit] or [""]


class FatalErrorScene(Scene):
    """A standalone error scene; ``on_quit``/``on_menu`` are terminal actions."""

    opaque = True
    covers_panels_below = True
    halts_simulation = True

    def __init__(
        self,
        game: SceneContext,
        text: str,
        *,
        on_quit: Callable[[], None],
        on_menu: Callable[[], None],
        grace: float = 0.0,
    ) -> None:
        super().__init__(game)
        self.report = ErrorReport.from_text(text)
        self.text = self.report.traceback.expandtabs(4)
        self.notice = ""
        self._on_quit = on_quit
        self._on_menu = on_menu
        # The key that caused the crash may still be repeating when the screen
        # opens. Ignore a brief moment of input so it cannot press "quit" for us.
        self._grace = grace
        # The safe choices come first and the destructive one last: a stray
        # Enter during the grace period must never close the game.
        self.model = MenuModel(
            (
                MenuItem("copy", t("row.copy_report")),
                MenuItem("menu", t("row.back_to_main_menu")),
                MenuItem("quit", t("row.quit_game")),
            )
        )
        self.view: MenuView = MenuView(game.ui_scale)
        self._scroll = 0
        self._trace: pygame.Surface | None = None
        self._trace_key: tuple[int, int] | None = None
        self._area: pygame.Rect | None = None
        self._rail: pygame.Rect | None = None
        self._action_band: pygame.Rect | None = None

    # ----------------------------------------------------------- scaling

    def set_ui_scale(self, scale: float) -> None:
        self.view.set_scale(scale)
        self._trace = None

    def set_surface(self, surface: pygame.Surface) -> None:
        self.view.set_surface(surface)
        self._trace = None

    def _font(self) -> pygame.font.Font:
        return menu_font(menu_font_size(DESIGN_ITEM, self.game.ui_scale))

    # ----------------------------------------------------------- routing

    def handle_routed(self, routed: RoutedInput) -> str | None:
        if self._grace > 0.0:
            return None
        if routed.variant == "device_removed":
            return None
        if routed.action in (InputAction.UI_BACK, InputAction.UI_CANCEL):
            self._on_quit()
            return MenuAction.BACK

        if routed.action in (
            InputAction.UI_SCROLL,
            InputAction.UI_SCROLL_UP,
            InputAction.UI_UP,
            InputAction.UI_DOWN,
            InputAction.UI_PAGE_UP,
            InputAction.UI_PAGE_DOWN,
        ):
            return self._scroll_by(routed)

        if (
            routed.action is InputAction.UI_POINTER_DOWN
            and routed.position is not None
            and self._rail is not None
            and self._rail.collidepoint(routed.position)
        ):
            page = max(1, self._area.height if self._area else 1)
            direction = -1 if routed.position[1] < self._rail.centery else 1
            self._scroll = max(0, self._scroll + direction * page)
            return MenuAction.MOVE_UP if direction < 0 else MenuAction.MOVE_DOWN

        action, _ = self.model.handle_routed(
            routed.action, routed.position, self.view.item_rects, routed.variant
        )
        if action == "copy":
            self.notice = self.copy_report()
        elif action == "quit":
            self._on_quit()
        elif action == "menu":
            self._on_menu()
        return action

    def copy_report(self) -> str:
        """Copy the error report; overridable by tests to avoid real clipboard I/O."""
        return self.report.copy()

    def _scroll_by(self, routed: RoutedInput) -> str:
        step = line_step(self._font())
        if routed.action is InputAction.UI_SCROLL:
            step *= max(1, int(routed.value or 1))
        elif routed.action in (InputAction.UI_SCROLL_UP, InputAction.UI_PAGE_UP, InputAction.UI_UP):
            step = -step
        elif routed.action is InputAction.UI_PAGE_DOWN:
            step *= max(1, self._area.height // step if self._area else 1)
        up = step < 0
        self._scroll = max(0, self._scroll + step)
        return MenuAction.MOVE_UP if up else MenuAction.MOVE_DOWN

    # ------------------------------------------------------------- draw

    def update(self, delta_time: float) -> None:
        self._grace = max(0.0, self._grace - delta_time)

    def draw(self, surface: pygame.Surface) -> None:
        surface.fill(Colors.dark_grey)
        self.view.set_scale(self.game.ui_scale)

        margin = max(4, round(min(surface.get_size()) * 0.02))
        width = max(1, min(surface.get_width() - margin * 2, round(surface.get_width() * 0.86)))
        height = max(1, min(surface.get_height() - margin * 2, round(surface.get_height() * 0.82)))
        box = pygame.Rect(
            (surface.get_width() - width) // 2,
            (surface.get_height() - height) // 2,
            width,
            height,
        )
        pygame.draw.rect(surface, PANEL_BG, box)
        pygame.draw.rect(surface, TEXT_CRIT, box, width=2)

        # Header: title, one-line summary, one-line hints, optional copy notice.
        title_font = menu_font(menu_font_size(DESIGN_TITLE / 2, self.game.ui_scale))
        small = menu_font(menu_font_size(DESIGN_SMALL, self.game.ui_scale))
        title = title_font.render(t("title.fatal_error"), False, TEXT_CRIT)
        x = box.x + margin
        y = box.y + margin
        surface.blit(title, (x, y))
        y += title.get_height() + 2
        text_width_header = box.width - margin * 2
        summary_lines = _wrap_lines(self.report.summary, small, text_width_header, 2)
        hint_lines = _wrap_lines(
            self.report.hints[0] if self.report.hints else "", small, text_width_header, 2
        )
        for text, color in (
            *((line, TEXT_CRIT) for line in summary_lines),
            *((line, TEXT_MUTED) for line in hint_lines),
            *(((self.notice, Colors.gold),) if self.notice else ()),
        ):
            surface.blit(small.render(text, False, color), (x, y))
            y += small.get_linesize()
        pygame.draw.line(surface, Colors.panel_border, (x, y + 2), (box.right - margin, y + 2))

        # Action bar: a full-width band at the bottom; the menu view draws the
        # three rows inside it and owns the hit rectangles.
        action_height = max(margin + 120, round(surface.get_height() * 0.30))
        band = pygame.Rect(box.x + 2, box.bottom - action_height, box.width - 4, action_height - 2)
        self._action_band = band
        pygame.draw.rect(surface, (24, 26, 32), band)
        pygame.draw.line(surface, Colors.panel_border, (band.x, band.y), (band.right, band.y))
        # Three equal columns fill the band; the selected one is gold. The hit
        # rects are published through the view so pointer routing stays exact.
        font = menu_font(menu_font_size(DESIGN_ITEM, self.game.ui_scale))
        pad, gap = 8, 6
        button_h = min(48, band.height - 2 * pad)
        button_y = band.y + (band.height - button_h) // 2
        button_w = max(1, (band.width - 2 * pad - 2 * gap) // 3)
        rects: list[pygame.Rect] = []
        selected = self.model.current_index
        for index, item in enumerate(self.model.items):
            rect = pygame.Rect(
                band.x + pad + index * (button_w + gap), button_y, button_w, button_h
            )
            rects.append(rect)
            active = index == selected
            pygame.draw.rect(surface, (48, 40, 16) if active else (30, 32, 38), rect)
            pygame.draw.rect(surface, Colors.gold if active else Colors.panel_border, rect, 2)
            label = font.render(item.label, False, Colors.gold if active else TEXT_MUTED)
            surface.blit(label, label.get_rect(center=rect.center))
        self.view._item_rects = rects  # noqa: SLF001 - hit rects for routed pointers

        # The trace gets everything between the labelled header and the band.
        line = line_step(self._font())
        label = small.render("TRACEBACK", False, Colors.panel_border)
        surface.blit(label, (x, y + 2))
        y += label.get_height() + 2
        text_width = max(1, box.width - margin * 2 - 12)
        area = pygame.Rect(
            x,
            y + GAP,
            text_width,
            max(line, band.y - GAP - y - GAP),
        )
        self._area = area
        pygame.draw.rect(surface, (28, 14, 18), area)
        pygame.draw.rect(surface, TEXT_CRIT, area, width=1)

        trace = self._traceback_surface(text_width - 8)
        maximum = max(0, trace.get_height() - area.height)
        self._scroll = min(self._scroll, maximum)
        visible = min(area.height, trace.get_height() - self._scroll)
        if visible > 0:
            source = pygame.Rect(0, self._scroll, text_width - 8, visible)
            surface.blit(trace, (area.x + 4, area.y + 4), source)

        self._rail = None
        if maximum:
            rail = pygame.Rect(area.right - 4, area.y, 4, area.height)
            thumb_h = max(4, round(area.height * area.height / trace.get_height()))
            thumb_y = rail.y + round((rail.height - thumb_h) * self._scroll / maximum)
            pygame.draw.rect(surface, Colors.dark_red, rail)
            pygame.draw.rect(surface, TEXT_CRIT, pygame.Rect(rail.x, thumb_y, rail.width, thumb_h))
            self._rail = rail

    def _traceback_surface(self, width: int) -> pygame.Surface:
        """Render the whole traceback once per size/scale; scroll blits a slice."""
        font = self._font()
        key = (font.get_height(), max(1, width))
        if self._trace is None or self._trace_key != key:
            self._trace = font.render(
                self.text,
                False,
                TEXT_MUTED,
                wraplength=max(1, width),
            )
            self._trace_key = key
            self._scroll = 0
        return self._trace
