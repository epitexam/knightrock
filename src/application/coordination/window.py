"""Small window-state helpers that keep ``Game``'s property block compact."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pygame

if TYPE_CHECKING:
    from src.application.game import Game


def scale(settings: Any, presentation: Any) -> float:
    if presentation is None:
        return float(settings.ui_scale)
    return float(settings.ui_scale * presentation.density)


def shown_area(presentation: Any) -> pygame.Rect | None:
    if presentation is None:
        return None
    return pygame.Rect(presentation.picture.source)


def set_presentation(game: Game, value: Any) -> None:
    game.screen.presentation = value
