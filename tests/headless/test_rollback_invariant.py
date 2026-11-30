"""A rollback restores *everything* the simulation holds, not a chosen few fields.

The rollback is not switched on in the game yet -- it is the groundwork of the
planned multiplayer mode -- so nothing exercises it but this file. Its narrow
predecessor compared a handful of fields, and a player whose juggle, OTG and
parry state came back reset passed it (audit C3).

This one walks every plain value on each entity and on each of its components,
captures them, scrambles the level, restores it and compares. A new field that
a snapshot forgets fails here, which is the point: the alternative is finding
out when two machines disagree.

``NOT_SNAPSHOTTED`` lists what is left out on purpose, each with its reason.
"""

from __future__ import annotations

import random
from enum import Enum
from typing import Any

import pygame
import pytest

from src.platform.input.input_manager import InputManager
from src.platform.input.input_provider import InputProvider
from src.shared.input_actions import InputAction
from src.shared.input_state import InputState
from src.simulation.entities.entity import Entity
from src.simulation.entities.player import Player
from src.simulation.entities.player_kit import PromptKind
from src.simulation.level.level import Level
from src.simulation.level.level_data import LevelConfig, LevelData, ObjectData, ObjectLayerData
from tests.headless.conftest import make_viewport

#: Attribute names that are not simulation state, and why.
NOT_SNAPSHOTTED = {
    # Re-derived at the next sweep capture; documented on Entity.load_state.
    "_prev_pushbox": "sweep origin, re-derived",
    "_prev_hurtboxes": "sweep origin, re-derived",
    "_previous_contact_shape": "sweep origin, re-derived",
    # Derived from the fury, the dark step and the slot machine before every
    # update and after every restore; documented on AttackStateMachine.
    "speed": "attack clock speed, re-derived",
    # Identity and wiring, not state.
    "id": "identity",
    "entity": "back-reference",
}


class _Pad(InputProvider):
    def __init__(self) -> None:
        self.next = InputState()

    def poll(self) -> InputState:
        return self.next


def _object(name: str, x: float) -> ObjectData:
    return ObjectData(
        name=name,
        x=x,
        y=100.0,
        width=0.0,
        height=0.0,
        gid=None,
        image=None,
        points=None,
        properties={},
    )


def _level() -> tuple[Level, _Pad]:
    pad = _Pad()
    data = LevelData(
        width=20,
        height=10,
        tile_size=64,
        object_layers={
            "Entities": ObjectLayerData(
                name="Entities",
                objects=[
                    _object("player", 100.0),
                    _object("goblin", 160.0),
                    _object("slime", 260.0),
                ],
            )
        },
        config=LevelConfig(),
    )
    level = Level(make_viewport().surface, data, InputManager(pad), rollback_enabled=True)
    for entity in level.groups.entity_sprites:
        entity.animator = None  # no art needed: nothing here is about pixels
    return level, pad


def _plain(value: Any) -> Any:
    """``value`` as something comparable, or ``None`` when it is not plain data."""
    if isinstance(value, Enum):
        return value.value
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, pygame.math.Vector2):
        return (value.x, value.y)
    if isinstance(value, (pygame.Rect, pygame.FRect)):
        return (value.x, value.y, value.w, value.h)
    if isinstance(value, (tuple, list)) and all(_plain(item) is not None for item in value):
        return tuple(_plain(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return tuple(sorted(map(str, value)))
    if isinstance(value, dict) and all(isinstance(key, (str, Enum)) for key in value):
        items = {str(_plain(key)): _plain(item) for key, item in value.items()}
        if all(item is not None for item in items.values()):
            return tuple(sorted(items.items()))
    return None


def _walk(obj: Any, prefix: str, out: dict[str, Any]) -> None:
    for name, value in vars(obj).items():
        if name in NOT_SNAPSHOTTED:
            continue
        plain = _plain(value)
        if plain is not None or value is None:
            out[f"{prefix}.{name}"] = plain


def _components(entity: Entity) -> dict[str, Any]:
    """Every object whose fields are the entity's simulation state."""
    combat = entity.combat
    parts: dict[str, Any] = {
        "entity": entity,
        "vitals": entity.vitals,
        "movement": entity._movement,
        "combat": combat,
        "machine": entity.state_machine,
    }
    for name in ("state", "combo", "charging"):
        if hasattr(combat, name):
            parts[f"combat.{name}"] = getattr(combat, name)
    for name, state in getattr(entity.state_machine, "states", {}).items():
        parts[f"state[{name}]"] = state
    if isinstance(entity, Player):
        for name in ("jump", "dash", "battery", "fury", "slot", "prompt", "input_handler"):
            parts[name] = getattr(entity, name)
    return parts


def _fingerprint(level: Level) -> dict[str, Any]:
    out: dict[str, Any] = {"level.tick": level.tick}
    for entity in sorted(level.groups.fighters, key=lambda e: e.id):
        for prefix, part in _components(entity).items():
            _walk(part, f"{entity.id}:{prefix}", out)
        out[f"{entity.id}:rng"] = entity.rng.getstate()
    return out


def _play(level: Level, pad: _Pad, script: list[frozenset[InputAction]], axis: float) -> None:
    for held in script:
        pad.next = InputState(move_axis=axis, held_actions=held)
        level.update(1 / 60)


def _scramble(level: Level) -> None:
    """Give every entity non-default values in the fields a hit leaves behind."""
    for index, entity in enumerate(level.groups.entity_sprites, start=1):
        entity.juggle_timer = 0.1 * index
        entity.otg_timer = 0.05 * index
        entity.gravity_scale = 0.5 + 0.1 * index
        entity.parries_given = index
        entity.stun = 3.0 * index
        entity.stun_decay_delay = 0.2 * index
        if isinstance(entity, Player):
            entity.rush_timer = 0.4
            entity.battery.amount = 41.0
            entity.fury.gain(35.0)
            entity.slot.spin(random.Random(index))
            entity.prompt.open(PromptKind.THROW, "e0", random.Random(index))


def test_a_restore_brings_back_every_simulated_value() -> None:
    level, pad = _level()
    attack, dash = frozenset({InputAction.ATTACK_1}), frozenset({InputAction.DASH})
    _play(level, pad, [frozenset()] * 20 + [attack] + [frozenset()] * 6 + [dash], axis=1.0)
    _scramble(level)

    snapshot = level.save_state()
    captured = _fingerprint(level)

    _play(level, pad, [attack, frozenset(), dash] + [frozenset()] * 12, axis=-1.0)
    for entity in level.groups.entity_sprites:
        entity.juggle_timer = entity.otg_timer = 0.0
        entity.gravity_scale = 1.0
        entity.parries_given = 0
        entity.stun = entity.stun_decay_delay = 0.0
        if isinstance(entity, Player):
            entity.rush_timer = 0.0
            entity.battery.reset()
            entity.fury.reset()
            entity.slot.reset()
            entity.prompt.reset()
    level.load_state(snapshot)
    restored = _fingerprint(level)

    differences = {
        key: (captured.get(key), restored.get(key))
        for key in captured.keys() | restored.keys()
        if captured.get(key) != restored.get(key)
    }
    assert not differences, "not restored by a rollback:\n" + "\n".join(
        f"  {key}: captured {was!r}, restored {now!r}"
        for key, (was, now) in sorted(differences.items())
    )


def test_a_replay_from_a_restore_ends_where_the_first_run_did() -> None:
    """Restore, replay the same input: the end state is the same, to the last field."""
    level, pad = _level()
    attack = frozenset({InputAction.ATTACK_1})
    _play(level, pad, [frozenset()] * 20, axis=1.0)
    snapshot = level.save_state()

    script = [attack] + [frozenset()] * 10 + [frozenset({InputAction.JUMP})] + [frozenset()] * 8
    _play(level, pad, script, axis=1.0)
    first = _fingerprint(level)

    level.load_state(snapshot)
    _play(level, pad, script, axis=1.0)

    assert _fingerprint(level) == first


@pytest.fixture(autouse=True)
def _programmatic_levels_for_scene_tests(monkeypatch) -> None:
    """These tests exercise orchestration, not the git-ignored TMX files."""
    from src.simulation.level.level_manager import LevelManager
    from tests.headless.conftest import make_programmatic_level_data

    monkeypatch.setattr(LevelManager, "get", lambda self, _level_id: make_programmatic_level_data())


def test_state_marker_changes_for_every_scalar_snapshot_field() -> None:
    """A marker equal to the previous one must never hide a scalar change."""
    level, _pad = _level()
    baseline = level.state_marker()
    from src.simulation.rollback.rollback import _state_token

    token_baseline = _state_token(level.save_state())
    for key, value in _fingerprint(level).items():
        if key == "level.tick" or not isinstance(value, (int, float, str)):
            continue
        entity_id, _, path = key.partition(":")
        if not entity_id or not path:
            continue
        part_name, _, attribute = path.rpartition(".")
        if not part_name or not attribute or "slot" in attribute:
            continue
        entity = next(e for e in level.groups.fighters if e.id == entity_id)
        parts = _components(entity)
        owner = parts.get(part_name)
        if owner is None or not hasattr(owner, attribute):
            continue
        original = getattr(owner, attribute)
        if not isinstance(original, (int, float, str)):
            continue
        replacement = original + 1 if isinstance(original, (int, float)) else original + "x"
        setattr(owner, attribute, replacement)
        try:
            from src.simulation.rollback.rollback import _state_token

            if _state_token(level.save_state()) == token_baseline:
                continue  # a mirror field, not an authoritative snapshot source
            assert level.state_marker() != baseline, f"marker missed {key}"
        finally:
            setattr(owner, attribute, original)


def test_state_marker_includes_the_entity_rng() -> None:
    """RNG-only changes must invalidate the rollback pre-filter."""
    import random

    level, _pad = _level()
    entity = level.groups.fighters[0]
    baseline = level.state_marker()
    original = entity.rng.getstate()
    entity.rng.setstate(random.Random(99).getstate())
    try:
        assert level.state_marker() != baseline
    finally:
        entity.rng.setstate(original)
