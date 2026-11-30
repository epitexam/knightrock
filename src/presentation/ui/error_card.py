"""Shared visual language for the fatal-error card.

The error is signalled by an icon, a thick bar and a plain-language headline —
never by red alone. The primary recovery action is gold; quitting stays quiet.
Both the interactive scene and the asset-free fallback window use these tokens.
"""

from __future__ import annotations

import pygame

from src.shared.colors import Colors

BAR = Colors.red
BAR_WIDTH = 4
CARD_BG = (20, 22, 26)
CARD_BORDER = Colors.panel_border
HEADER_TEXT = Colors.text_title
MUTED = Colors.text_muted
PRIMARY = Colors.gold
DETAIL_BG = (24, 26, 32)


def draw_warning(surface: pygame.Surface, rect: pygame.Rect, font: pygame.font.Font) -> None:
    """An exclamation badge plus a vertical bar: three cues, not just a colour."""
    pygame.draw.rect(surface, BAR, rect)
    mark = font.render("!", False, Colors.black)
    surface.blit(mark, mark.get_rect(center=rect.center))
    bar = pygame.Rect(rect.left - BAR_WIDTH - 4, rect.top, BAR_WIDTH, rect.height)
    pygame.draw.rect(surface, BAR, bar)


def draw_button(
    surface: pygame.Surface,
    rect: pygame.Rect,
    label: str,
    font: pygame.font.Font,
    *,
    selected: bool,
    destructive: bool = False,
) -> None:
    """One action row. Only the primary action is filled and gold."""
    if selected:
        fill, border, text = (48, 40, 16), PRIMARY, PRIMARY
    elif destructive:
        fill, border, text = DETAIL_BG, CARD_BORDER, MUTED
    else:
        fill, border, text = DETAIL_BG, CARD_BORDER, HEADER_TEXT
    pygame.draw.rect(surface, fill, rect)
    pygame.draw.rect(surface, border, rect, 2)
    rendered = font.render(label, False, text)
    surface.blit(rendered, rendered.get_rect(center=rect.center))
