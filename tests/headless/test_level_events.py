"""Level → app event integration tests (Phase 2 #5)."""

import pytest

from src.application.level_factory import build_level
from src.platform.input.input_manager import InputManager
from src.shared.events import EventBus, LevelCompleted, LevelStarted, PlayerDied
from src.simulation.level.level import Level
from tests.headless.conftest import make_programmatic_level_data, make_viewport


def build_level_with_bus(events: EventBus | None) -> Level:
    """Build a programmatic Level with the given bus."""
    return build_level(
        make_viewport().surface,
        make_programmatic_level_data(),
        InputManager(),
        level_id=7,
        events=events,
    )


def test_level_emits_started_on_build() -> None:
    events = EventBus()
    received: list[LevelStarted] = []
    events.subscribe(LevelStarted, received.append)

    build_level_with_bus(events)

    assert [e.level_id for e in received] == [7]


def test_level_emits_player_died_once_per_death() -> None:
    level = build_level_with_bus(EventBus())
    received: list[PlayerDied] = []

    level.events.subscribe(PlayerDied, received.append)
    level.player.die()
    level.update(1 / 60)
    level.update(1 / 60)
    level.player.respawn()
    level.update(1 / 60)
    level.player.die()
    level.update(1 / 60)

    assert len(received) == 2
    assert received[0].entity_id == level.player.id


def test_level_emits_level_completed_once() -> None:
    level = build_level_with_bus(EventBus())
    received: list[LevelCompleted] = []

    level.events.subscribe(LevelCompleted, received.append)
    level.exit_reached = True
    level.update(1 / 60)
    level.update(1 / 60)

    assert len(received) == 1
    assert received[0].level_id == 7


def test_level_without_bus_does_not_fail() -> None:
    level = build_level_with_bus(None)
    level.player.die()
    level.update(1 / 60)

    assert level.player.is_dead


@pytest.fixture(autouse=True)
def _programmatic_levels_for_scene_tests(monkeypatch) -> None:
    """These tests exercise orchestration, not the git-ignored TMX files."""
    from src.simulation.level.level_manager import LevelManager
    from tests.headless.conftest import make_programmatic_level_data

    monkeypatch.setattr(LevelManager, "get", lambda self, _level_id: make_programmatic_level_data())
