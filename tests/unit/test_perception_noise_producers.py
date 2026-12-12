"""Actions announce gameplay noises through the perception queue."""

from __future__ import annotations

from typing import Protocol

import pygame

from src.simulation.combat.refusal import Refusal
from src.simulation.data.provider import shipped_gameplay_data
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.enemies.factory import create_enemy
from src.simulation.perception.model import Noise


class Sink(Protocol):
    def emit(self, noise: Noise) -> None: ...


class RecordingSink:
    def __init__(self) -> None:
        self.noises: list[Noise] = []

    def emit(self, noise: Noise) -> None:
        self.noises.append(noise)


def _enemy(sink: Sink) -> Enemy:
    data = shipped_gameplay_data()
    enemy = create_enemy(
        "goblin",
        config=data.enemies["goblin"],
        pos=(100.0, 100.0),
        groups=pygame.sprite.Group(),
        collision_sprites=pygame.sprite.Group(),
        player_reference=None,
    )
    enemy.combat.noise_sink = sink
    enemy.on_surface["floor"] = True
    return enemy


def test_starting_an_attack_announces_a_noise_at_the_attacker() -> None:
    sink = RecordingSink()
    enemy = _enemy(sink)

    assert enemy.combat.start_attack("claw_swipe") is Refusal.NONE
    assert len(sink.noises) == 1
    noise = sink.noises[0]
    assert noise.kind == "attack"
    assert (noise.x, noise.y) == (enemy.hitbox.centerx, enemy.hitbox.centery)
    assert noise.loudness == 1.0


def test_walking_a_stride_announces_a_footstep() -> None:
    sink = RecordingSink()
    enemy = _enemy(sink)

    enemy.hitbox.centerx += 80.0
    enemy._announce_steps()  # noqa: SLF001 - the cadence hook under test

    assert len(sink.noises) == 1
    assert sink.noises[0].kind == "footstep"
    assert 0.0 < sink.noises[0].loudness <= 1.0


def test_a_faster_step_is_louder() -> None:
    slow_sink = RecordingSink()
    slow = _enemy(slow_sink)
    slow.velocity = pygame.math.Vector2(50.0, 0.0)
    slow.hitbox.centerx += 80.0
    slow._announce_steps()  # noqa: SLF001

    fast_sink = RecordingSink()
    fast = _enemy(fast_sink)
    fast.velocity = pygame.math.Vector2(500.0, 0.0)
    fast.hitbox.centerx += 80.0
    fast._announce_steps()  # noqa: SLF001

    assert fast_sink.noises[0].loudness > slow_sink.noises[0].loudness


def test_announce_is_silent_without_a_listener_and_speaks_with_one() -> None:
    enemy = _enemy(RecordingSink())
    enemy.combat.noise_sink = None
    enemy.announce(1.0, "dash")  # must not raise
    sink = RecordingSink()
    enemy.combat.noise_sink = sink
    enemy.announce(0.8, "dash", priority=1)
    assert sink.noises[0].kind == "dash"
    assert sink.noises[0].priority == 1


def test_standing_still_and_being_airborne_are_silent() -> None:
    sink = RecordingSink()
    enemy = _enemy(sink)
    enemy._announce_steps()  # noqa: SLF001
    assert sink.noises == []

    enemy.on_surface["floor"] = False
    enemy.hitbox.centerx += 80.0
    enemy._announce_steps()  # noqa: SLF001
    assert sink.noises == []


def test_a_refused_attack_stays_silent() -> None:
    sink = RecordingSink()
    enemy = _enemy(sink)
    enemy.combat.is_hurt = True

    assert enemy.combat.start_attack("claw_swipe") is not Refusal.NONE
    assert sink.noises == []


def test_a_crouching_step_is_quieter() -> None:
    from src.simulation.entities.entity import step_loudness

    assert step_loudness(300.0, crouching=True) < step_loudness(300.0, crouching=False)
    assert step_loudness(0.0, crouching=False) > 0.0
