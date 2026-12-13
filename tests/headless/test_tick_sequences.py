"""Behaviour over several ticks: what happens *before* a contact matters too.

The single-tick tests of contact damage, hazards and input all start with the
two objects already touching, or the button already pressed on a running
tick. These start from the moment before, which is where the three defects of
the 2026-11-12 audit (C1, C2, C5) lived:

* a press made during hit-stop was dropped;
* a contact cooldown was armed by a pair that never touched, so the first real
  contact could go unpunished for up to 12 (bodies) or 24 (hazards) ticks;
* the reset key teleported the player home at full health outside debug mode.
"""

from __future__ import annotations

from types import SimpleNamespace

import pygame
import pytest

from src.application.level_factory import build_level
from src.application.scenes.gameplay_scene import GameplayScene
from src.platform.input.input_manager import InputManager
from src.platform.input.input_provider import InputProvider
from src.shared.input_actions import InputAction
from src.shared.input_state import InputState
from src.simulation.level.level import Level
from src.simulation.level.systems.contact_damage import ContactDamageSystem
from src.simulation.level.systems.hazard_damage import HazardDamageSystem
from src.simulation.settings import Combat as CombatSettings
from tests.headless.conftest import make_programmatic_level_data, make_viewport
from tests.unit.helpers import make_entity
from tests.unit.test_hazard_damage import FakeHazard

DT = 1 / 60


# -- hit-stop and input -----------------------------------------------------------


class _ClockedPad(InputProvider):
    """A pad played against the clock, the way a real one is.

    ``ScriptedInputProvider`` hands out one state per *poll*, which is only the
    same as one per tick while every tick polls. The level skips its poll on
    the ticks hit-stop freezes, so this pad is driven by the test's tick
    counter instead, and it latches a press made between two polls exactly as
    ``LocalInputProvider.note_event`` does for the real keyboard and pad.
    """

    def __init__(self, action: InputAction, pressed_on: set[int]) -> None:
        self.action = action
        self.pressed_on = pressed_on
        self.tick = 0
        self._last_poll = -1

    def poll(self) -> InputState:
        held = self.tick in self.pressed_on
        tapped = any(t in self.pressed_on for t in range(self._last_poll + 1, self.tick))
        self._last_poll = self.tick
        return InputState(held_actions=frozenset({self.action}) if held or tapped else frozenset())


def _scene(provider: InputProvider) -> tuple[GameplayScene, Level]:
    """A gameplay scene over a real level, fed ``provider``.

    The animator is dropped so the player can tick without the art in
    ``assets/``; nothing here is about what the player looks like.
    """
    manager = InputManager(provider)
    level = build_level(make_viewport().surface, make_programmatic_level_data(), manager)
    level.player.animator = None
    game = SimpleNamespace(scene_manager=None, level_manager=None)
    return GameplayScene(game, level=level), level  # type: ignore[arg-type]


def _run(
    action: InputAction, press: set[int], freeze: range = range(0), total: int = 24
) -> int | None:
    """Tick a level frozen by hit-stop over ``freeze``; on which tick did ``action`` act?"""
    pad = _ClockedPad(action, press)
    scene, level = _scene(pad)
    player = level.player
    for tick in range(total):
        pad.tick = tick
        if freeze and tick == freeze.start:
            # Exactly len(freeze) ticks of hit-stop, the way a landed hit sets it.
            level.gameplay_loop.combat_system.hit_stop_timer = len(freeze) * DT - 1e-6
        scene.update(DT)
        if action is InputAction.ATTACK_1 and player.combat.is_attacking:
            return tick
        if action is InputAction.DASH and player.is_dashing:
            return tick
    return None


@pytest.mark.parametrize("action", [InputAction.ATTACK_1, InputAction.DASH])
def test_a_press_outside_hit_stop_acts_on_its_tick(action: InputAction) -> None:
    assert _run(action, press={10, 11}) == 10


@pytest.mark.parametrize("action", [InputAction.ATTACK_1, InputAction.DASH])
def test_a_tap_during_hit_stop_acts_on_the_first_tick_after_it(action: InputAction) -> None:
    """Pressed and released inside the freeze: played as soon as the world moves."""
    assert _run(action, press={10, 11}, freeze=range(9, 13)) == 13


def test_a_press_held_through_hit_stop_acts_on_the_first_tick_after_it() -> None:
    """Pressed during the freeze and still held when it ends."""
    assert _run(InputAction.ATTACK_1, press=set(range(10, 20)), freeze=range(9, 12)) == 12


# -- contact damage between bodies ----------------------------------------------------


def _bodies(gap: float, speed: float = 500.0):
    runner = make_entity(pos=(0.0, 0.0), faction="player")
    standing = make_entity(pos=(40.0 + gap, 0.0), faction="enemy")
    runner.velocity.x = speed
    return runner, standing


def test_bodies_already_touching_deal_damage_on_the_first_tick() -> None:
    runner, standing = _bodies(gap=-20.0)

    ContactDamageSystem().process(pygame.sprite.Group(runner.presentation, standing.presentation))

    assert standing.health == standing.max_health - CombatSettings.CONTACT_DAMAGE_AMOUNT


def test_bodies_that_meet_deal_damage_on_the_tick_they_touch() -> None:
    runner, standing = _bodies(gap=150.0)
    system = ContactDamageSystem()
    system.process(
        pygame.sprite.Group(runner.presentation, standing.presentation)
    )  # apart: nothing
    assert standing.health == standing.max_health

    standing.hitbox.x = runner.hitbox.right - 20.0
    standing.sync_rects()
    system.process(pygame.sprite.Group(runner.presentation, standing.presentation))

    assert standing.health == standing.max_health - CombatSettings.CONTACT_DAMAGE_AMOUNT


def test_a_slow_touch_arms_no_cooldown() -> None:
    """Below the momentum threshold nothing happens, so nothing is owed a wait."""
    runner, standing = _bodies(gap=-20.0, speed=10.0)
    system = ContactDamageSystem()

    system.process(pygame.sprite.Group(runner.presentation, standing.presentation))

    assert not system._cooldowns


# -- hazards --------------------------------------------------------------------


def test_stepping_on_a_spike_hurts_on_the_first_tick_on_it() -> None:
    walker = make_entity(pos=(0.0, 0.0), faction="player")
    spike = FakeHazard(pygame.FRect(400.0, 0.0, 40.0, 40.0))
    system = HazardDamageSystem()
    system.process([walker], [spike])  # far from it
    assert walker.health == walker.max_health

    walker.hitbox.x = 400.0
    walker.sync_rects()
    system.process([walker], [spike])

    assert walker.health < walker.max_health


def test_a_spike_does_not_hurt_twice_within_its_cooldown() -> None:
    walker = make_entity(pos=(400.0, 0.0), faction="player")
    spike = FakeHazard(pygame.FRect(400.0, 0.0, 40.0, 40.0), damage=10.0)
    system = HazardDamageSystem()

    for _ in range(HazardDamageSystem.CONTACT_COOLDOWN_TICKS):
        system.process([walker], [spike])

    assert walker.health == walker.max_health - 10.0


# -- the reset key --------------------------------------------------------------


def test_the_reset_key_does_nothing_outside_debug_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEBUG", raising=False)
    pad = _ClockedPad(InputAction.RESET, {3})
    scene, level = _scene(pad)
    player = level.player
    player.health = 10.0
    for tick in range(6):
        pad.tick = tick
        scene.update(DT)

    assert player.health == 10.0


def test_the_reset_key_still_works_in_debug_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEBUG", "1")
    pad = _ClockedPad(InputAction.RESET, {3})
    scene, level = _scene(pad)
    player = level.player
    player.health = 10.0
    for tick in range(6):
        pad.tick = tick
        scene.update(DT)

    assert player.health == player.max_health
