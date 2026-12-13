"""Small window-state helpers that keep ``Game``'s property block compact."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from src.application.settings_store import UserSettings
from src.presentation.display.presentation import Presentation

if TYPE_CHECKING:
    pass


def scale(settings: UserSettings, presentation: Presentation | None) -> float:
    if presentation is None:
        return float(settings.ui_scale)
    return float(settings.ui_scale * presentation.density)


def shown_area(presentation: Presentation | None) -> pygame.Rect | None:
    if presentation is None:
        return None
    return pygame.Rect(presentation.picture.source)
