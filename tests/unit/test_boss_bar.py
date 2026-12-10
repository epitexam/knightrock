"""The always-on boss banner: shown for a boss, absent for anything else."""

import os
from types import SimpleNamespace

import pygame
import pytest

from src.presentation.ui.world_overlay.bars import draw_boss_bar
from src.simulation.entities.enemies.schema import BossConfig, BossPhase

SIZE = (1024, 768)


@pytest.fixture(scope="module", autouse=True)
def _headless_display() -> None:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode(SIZE)


@pytest.fixture()
def surface() -> pygame.Surface:
    target = pygame.Surface(SIZE)
    target.fill((0, 0, 0))
    return target


def _boss(**overrides: object) -> SimpleNamespace:
    base = {
        "boss_config": BossConfig(
            phases=(
                BossPhase(health_threshold=1.0),
                BossPhase(health_threshold=0.5),
            )
        ),
        "health": 50.0,
        "max_health": 100.0,
        "is_dead": False,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_a_boss_gets_a_banner_at_the_top_of_the_screen(surface: pygame.Surface) -> None:
    rect = draw_boss_bar(surface, _boss())
    assert rect is not None
    assert rect.top == 16
    assert rect.centerx == surface.get_width() // 2
    assert surface.get_at((rect.centerx, rect.centery))[:3] != (0, 0, 0)


def test_a_half_dead_boss_leaves_half_the_bar_empty(surface: pygame.Surface) -> None:
    rect = draw_boss_bar(surface, _boss())
    assert rect is not None
    right_edge = rect.x + rect.width - 4
    assert surface.get_at((right_edge, rect.centery))[:3] == (35, 37, 40)


def test_an_ordinary_enemy_or_a_dead_boss_draws_no_banner(surface: pygame.Surface) -> None:
    assert draw_boss_bar(surface, SimpleNamespace(health=10.0, max_health=10.0)) is None
    assert draw_boss_bar(surface, _boss(is_dead=True)) is None
    assert draw_boss_bar(surface, _boss(max_health=0.0)) is None
