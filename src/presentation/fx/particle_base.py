"""The common particle lifecycle, extracted from ``particles.py``.

``FxParticle`` owns only motion, discrete fade and the sprite bookkeeping. Its
subclasses decide what to paint; the spawners decide when a family may exist.
"""

from __future__ import annotations

from typing import ClassVar

import pygame
from pygame.math import Vector2

from src.presentation.fx.draw import ALPHA_STEPS, life_alpha


class FxParticle(pygame.sprite.Sprite):
    """One particle: a surface built once, then movement and a stepped fade."""

    gravity: ClassVar[float] = 0.0
    drag: ClassVar[float] = 0.0
    fade_in: ClassVar[float] = 0.0
    alpha_steps: ClassVar[int] = ALPHA_STEPS
    alpha_ceiling: ClassVar[int] = 255
    behind: ClassVar[bool] = False
    family: ClassVar[str]

    def __init__(self, pos: tuple[float, float] | Vector2, ttl: float) -> None:
        super().__init__()
        self.pos = Vector2(pos)
        self.velocity = Vector2(0.0, 0.0)
        self.ttl = float(ttl)
        self.max_ttl = float(ttl) if ttl > 0.0 else 1.0
        self.image: pygame.Surface = self._paint()
        self.rect: pygame.FRect = self.image.get_frect(center=self.pos)

    @property
    def life(self) -> float:
        """The share of the span elapsed, from 0 to 1."""
        return 1.0 - self.ttl / self.max_ttl

    def _paint(self) -> pygame.Surface:
        raise NotImplementedError

    def _integrate(self, delta_time: float) -> None:
        if self.drag > 0.0:
            self.velocity.x *= max(0.0, 1.0 - self.drag * delta_time)
        if self.gravity != 0.0:
            self.velocity.y += self.gravity * delta_time
        self.pos += self.velocity * delta_time

    def _fade(self) -> None:
        self.image.set_alpha(
            min(self.alpha_ceiling, life_alpha(self.life, self.fade_in, self.alpha_steps))
        )

    def update(self, delta_time: float) -> None:
        self.ttl -= delta_time
        if self.ttl <= 0.0:
            self.kill()
            return
        self._integrate(delta_time)
        self._fade()
        self.rect = self.image.get_frect(center=self.pos)
