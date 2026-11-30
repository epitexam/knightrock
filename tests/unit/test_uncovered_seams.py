"""Direct contract tests for seams previously covered only indirectly.

``runtime_selection``, ``Registry`` and ``TickSystem`` are small but they
gate compatibility, dispatch and rollback ordering; a regression in any of
them used to be visible only through a much larger scenario.
"""

from types import SimpleNamespace

import pytest

from src.application.runtime_selection import LEGACY, NEW, game_class
from src.simulation.level.level_registry import Registry
from src.simulation.level.systems.tick_system import TickSystem


class _Game:
    pass


def test_both_architectures_resolve_to_the_same_composition_root() -> None:
    assert game_class(_Game, LEGACY) is _Game
    assert game_class(_Game, NEW) is _Game


def test_runtime_selection_uses_the_injected_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNIGHTROCK_ARCH", LEGACY)

    assert game_class(_Game) is _Game


def test_runtime_selection_rejects_an_unknown_architecture() -> None:
    with pytest.raises(ValueError, match="unknown KNIGHTROCK_ARCH"):
        game_class(_Game, "experimental")


def test_registry_dispatches_a_registered_handler_and_returns_its_value() -> None:
    registry: Registry[int] = Registry("shape")

    @registry.register("square")
    def square(side: int) -> int:
        return side * side

    assert registry.has("square")
    assert registry.dispatch("square", 4) == 16


def test_registry_keeps_the_decorated_function_usable() -> None:
    registry: Registry[int] = Registry("shape")

    @registry.register("double")
    def double(value: int) -> int:
        return value * 2

    assert double(3) == 6


def test_registry_ignores_unknown_names(caplog: pytest.LogCaptureFixture) -> None:
    registry: Registry[int] = Registry("shape")

    assert registry.dispatch("missing") is None
    assert "shape: no handler for 'missing'" in caplog.text


class _Level:
    def __init__(self, enabled: bool) -> None:
        self.tick = 10
        self.rollback_enabled = enabled

    def save_state(self) -> object:
        return SimpleNamespace(tick=self.tick, deaths=self.tick)


class _Rollback:
    def __init__(self) -> None:
        self.recorded: list[object] = []

    def record(self, level: _Level) -> None:
        self.recorded.append(level.save_state())


def test_tick_system_records_before_advancing_the_counter() -> None:
    level = _Level(enabled=True)
    rollback = _Rollback()

    TickSystem().process(level, rollback)  # type: ignore[arg-type]

    assert rollback.recorded[0].tick == 10  # type: ignore[union-attr]
    assert level.tick == 11


def test_tick_system_still_advances_when_rollback_is_disabled() -> None:
    level = _Level(enabled=False)
    rollback = _Rollback()

    TickSystem().process(level, rollback)  # type: ignore[arg-type]

    assert rollback.recorded == []
    assert level.tick == 11


class _SnapshotLevel:
    def __init__(self, tick: int) -> None:
        self.tick = tick

    def save_state(self) -> object:
        return SimpleNamespace(tick=self.tick, deaths=self.tick)


def test_rollback_system_keeps_a_bounded_ring_and_drops_the_future() -> None:
    from src.simulation.rollback.rollback import RollbackSystem

    system = RollbackSystem(capacity=3)
    for tick in range(5):
        system.record(_SnapshotLevel(tick))  # type: ignore[arg-type]

    assert len(system) == 3
    assert system.oldest_tick == 2
    assert system.latest_tick == 4
    assert system.can_rollback_to(3)
    assert not system.can_rollback_to(1)
    restored: list[object] = []
    level = SimpleNamespace(load_state=restored.append)
    assert system.rollback_to(level, 3)  # type: ignore[arg-type]
    assert len(restored) == 1
    assert system.latest_tick == 3
