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
