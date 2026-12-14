"""Target-space interaction and drawing for the optional inspector."""

from collections.abc import Sequence

import pygame

from src.presentation.ui.panel_renderer import PanelRenderer

type Control = tuple[str, str]
type Toolbar = Sequence[Sequence[Control]]
INK = (229, 236, 245)
MUTED = (156, 176, 208)
ACCENT = (90, 231, 201)
SECOND = (255, 194, 99)


class Inspector:
    def __init__(self) -> None:
        self.bounds = pygame.Rect(0, 0, 0, 0)
        self.controls: dict[str, pygame.Rect] = {}
        self.scroll = 0
        self.limit = 0

    def hit(self, point: tuple[int, int]) -> str | None:
        if not self.bounds.collidepoint(point):
            return None
        return next(
            (action for action, rect in self.controls.items() if rect.collidepoint(point)), ""
        )

    def move(self, by: int) -> None:
        self.scroll = max(0, min(self.limit, self.scroll + by))

    @staticmethod
    def _text(
        renderer: PanelRenderer,
        rect: pygame.Rect,
        text: str,
        color: tuple[int, int, int],
        center: bool = False,
    ) -> None:
        font = renderer.debug_font
        if font.size(text)[0] > rect.width - 6:
            while text and font.size(text + "..")[0] > rect.width - 6:
                text = text[:-1]
            text += ".."
        label = renderer.render_text(text, font, color)
        pos = label.get_rect(centery=rect.centery)
        if center:
            pos.centerx = rect.centerx
        else:
            pos.left = rect.left + 3
        renderer.surface.blit(label, pos)

    def draw(
        self,
        renderer: PanelRenderer,
        area: pygame.Rect | None,
        title: str,
        rows: Sequence[str],
        tools: Toolbar,
    ) -> None:
        surface = renderer.surface
        shown = surface.get_rect() if area is None else area.clip(surface.get_rect())
        h = max(15, renderer.debug_font.get_linesize() + 5)
        width = min(
            shown.w - 16,
            max(
                min(330, shown.w // 2),
                renderer.debug_font.size("Perception / investigation    1000.0 px")[0] + 24,
            ),
        )
        self.bounds = pygame.Rect(shown.right - width - 8, shown.top + 8, width, shown.h - 16)
        self.controls.clear()
        if width < 80 or self.bounds.h < (len(tools) + 2) * h:
            self.bounds.size = (0, 0)
            return
        box = self.bounds
        pygame.draw.rect(surface, (13, 21, 34), box, border_radius=7)
        pygame.draw.rect(surface, (69, 101, 125), box, 1, border_radius=7)
        line = pygame.Rect(box.x + 6, box.y + 5, width - 12, h)
        self._text(renderer, line, title, ACCENT)
        for group in tools:
            line.y += h + 2
            span = line.w // len(group)
            for i, (command, text) in enumerate(group):
                rect = pygame.Rect(line.x + i * span, line.y, span - 2, h)
                self.controls[command] = rect
                pygame.draw.rect(surface, (34, 52, 73), rect, border_radius=3)
                self._text(renderer, rect, text, INK, True)
        line.y += h + 5
        visible = max(0, (box.bottom - 5 - line.y) // h - 1)
        self.limit = max(0, len(rows) - visible)
        self.move(0)
        for text in rows[self.scroll : self.scroll + visible]:
            color = SECOND if text.startswith("!") else ACCENT if text.startswith("#") else INK
            self._text(renderer, line, text, color)
            line.y += h
        footer = (
            f"{self.scroll + 1}-{min(len(rows), self.scroll + visible)}/{len(rows)}   PgUp/Dn"
            if self.limit
            else "Click actor  /  Tab closes"
        )
        self._text(renderer, line, footer, MUTED)
