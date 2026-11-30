"""Sampling half of the strike-trail renderer, extracted from ``strike_trails.py``."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable

import pygame

from src.presentation.rendering.strike_look import (
    CHARGED,
    CHARGED_BODY,
    CHARGED_FULL,
    DASH_LINGER,
    DEATH,
    RUSH_COLOR,
    SHOT_TTL,
    SPEED_LINE_COLOR,
    WARN_FRAMES,
    look_for,
)
from src.presentation.rendering.strike_state import (
    _WARN_HEIGHT,
    MIN_STEP,
    _Charge,
    _charge_family,
    _Dash,
    _Impact,
    _impact_ttl,
    _Sample,
    _segment,
    _Shot,
    _Trail,
    _Warning,
)
from src.simulation.combat.combat_component import CombatComponent, NullCombatComponent
from src.simulation.combat.frame_data import PhaseState
from src.simulation.combat.shapes import ShapeKind, ShapePose
from src.simulation.entities.entity import Entity
from src.simulation.entities.projectile import Projectile
from src.simulation.states import state_names

Point = tuple[float, float]
Screen = Callable[[Point], Point]


class StrikeSampler:
    def __init__(self) -> None:
        self._trails: dict[tuple[int, int, int, int], _Trail] = {}
        self._charges: dict[int, _Charge] = {}
        self._warnings: list[_Warning] = []
        self._shots: dict[int, _Shot] = {}
        self._impacts: list[_Impact] = []
        self._dashes: dict[int, _Dash] = {}
        self._rushing: dict[int, float] = {}
        """The fighters in a dark step, and how much of it is left (seconds)."""
        self._rush_tints: dict[tuple[tuple[int, int], int], pygame.Surface] = {}
        """Rush tints, bounded: a 0.2s fade uses ~12 of the 56 possible alphas."""
        self._clock = 0.0

    def __len__(self) -> int:
        return len(self._trails)

    # -- sampling ---------------------------------------------------------------

    @staticmethod
    def _retain_keys[V](mapping: dict[int, V], live: set[int]) -> None:
        for key in tuple(mapping):
            if key not in live:
                del mapping[key]

    @staticmethod
    def _retain_values[K, V](mapping: dict[K, V], keep: Callable[[V], bool]) -> None:
        for key in tuple(mapping):
            if not keep(mapping[key]):
                del mapping[key]

    def update(
        self, fighters: Iterable[Entity], dt: float, shots: Iterable[Projectile] = ()
    ) -> None:
        """Age every sample, then sample the fighters and the shots in flight."""
        self._clock += dt
        for impact in self._impacts:
            impact.age += dt
        self._impacts = [i for i in self._impacts if i.age < _impact_ttl(i)]
        for trail in self._trails.values():
            trail.live = None
            for sample in trail.samples:
                sample.age += dt
            trail.samples = [s for s in trail.samples if s.age < trail.look.ttl]
        self._warnings.clear()
        for dash in self._dashes.values():
            dash.age += dt
        self._retain_values(self._dashes, lambda dash: dash.age < DASH_LINGER)
        rushing: dict[int, float] = {}
        charging: set[int] = set()
        for fighter in fighters:
            self._sample(fighter)
            self._sample_dash(fighter, dt)
            self._sample_rush(fighter, rushing)
            if self._sample_charge(fighter, dt):
                charging.add(id(fighter))
            self._sample_warning(fighter)
        self._retain_keys(self._charges, charging)
        self._rushing = rushing
        self._retain_values(
            self._trails, lambda trail: bool(trail.samples) or trail.live is not None
        )
        self._sample_shots(shots, dt)

    def _sample(self, fighter: Entity) -> None:
        combat = fighter.combat
        if isinstance(combat, NullCombatComponent) or fighter.is_dead:
            return
        state = combat.state
        if not state.is_active:
            self._late_impacts(fighter, combat)
            return
        shapes = combat.attack_shapes
        phase = combat.current_phase
        if not shapes or phase is None or phase.launches:
            return
        enemy = fighter.faction != "player"
        move = str(state.attack_name or "")
        for index, shape in enumerate(shapes):
            key = (id(fighter), int(combat.attacks_started), int(state.phase_index), index)
            trail = self._trails.get(key)
            if trail is None:
                look = look_for(enemy, move, shape, phase.hit.unblockable)
                charge = float(combat.charge_multiplier)
                trail = _Trail(look, strength=min(1.0, 0.55 + 0.45 * (charge - 1.0)))
                if look is not CHARGED:
                    trail.strength = 1.0
                self._trails[key] = trail
            trail.live = shape
            hits = len(state.targets_hit)
            if hits > trail.hits:
                self._impact(trail, shape)
            trail.hits = hits
            inner, outer = _segment(shape)
            radius = shape.size[1] / 2.0
            if shape.kind is ShapeKind.CIRCLE:
                inner = outer = shape.position
                radius = shape.size[0] / 2.0
            last = trail.samples[-1] if trail.samples else None
            if (
                last is not None
                and math.dist(last.outer, outer) < MIN_STEP
                and math.dist(last.inner, inner) < MIN_STEP
                and abs(last.radius - radius) < MIN_STEP
            ):
                continue
            trail.samples.append(_Sample(inner, outer, radius))
            del trail.samples[: -trail.look.samples]

    def _late_impacts(self, fighter: Entity, combat: CombatComponent) -> None:
        """A hit counted after the last live frame -- a two-frame jab -- still leaves its mark."""
        state = combat.state
        if not state.is_attacking:
            return
        hits = len(state.targets_hit)
        prefix = (id(fighter), int(combat.attacks_started), int(state.phase_index))
        for key, trail in self._trails.items():
            if key[:3] != prefix or hits <= trail.hits or not trail.samples:
                continue
            last = trail.samples[-1]
            angle = math.degrees(
                math.atan2(last.outer[1] - last.inner[1], last.outer[0] - last.inner[0])
            )
            self._impact(trail, ShapePose(ShapeKind.CAPSULE, (0.0, 0.0), last.outer, angle))
            trail.hits = hits

    def _impact(self, trail: _Trail, shape: ShapePose) -> None:
        """A blow landed: mark it at the tip, the way its family hits."""
        look = trail.look
        point = shape.position if shape.kind is ShapeKind.CIRCLE else _segment(shape)[1]
        size = 1.0
        if look in (CHARGED, CHARGED_FULL, CHARGED_BODY, DEATH):
            size = 1.6
        self._impacts.append(_Impact(point, shape.angle, look.impact, look.edge, size))
        del self._impacts[:-12]

    def _sample_charge(self, fighter: Entity, dt: float) -> bool:
        combat = fighter.combat
        combat = fighter.combat
        if isinstance(combat, NullCombatComponent):
            return False
        charging = combat.charging
        if charging is None or not charging.is_charging or fighter.is_dead:
            return False
        side = 1.0 if fighter.facing_right else -1.0
        hand = (fighter.hitbox.centerx + 14.0 * side, fighter.hitbox.centery + 6.0)
        ratio = float(charging.ratio)
        charge = self._charges.get(id(fighter))
        if charge is None:
            charge = _Charge(hand, ratio, _charge_family(charging.attack_name))
            self._charges[id(fighter)] = charge
        charge.hand, charge.ratio = hand, ratio
        charge.full_for = charge.full_for + dt if ratio >= 1.0 else 0.0
        return True

    def _sample_dash(self, fighter: Entity, dt: float) -> None:
        if fighter.faction != "player":
            return
        machine = fighter.state_machine
        if machine is None or machine.current_state_name != state_names.DASH:
            return
        velocity = fighter.velocity
        speed = 0.0 if velocity is None else float(velocity.x)
        if abs(speed) < 1.0:
            return
        direction = 1.0 if speed > 0.0 else -1.0
        back_x = fighter.hitbox.centerx - direction * fighter.hitbox.width / 2.0
        back = (back_x, fighter.hitbox.centery)
        record = self._dashes.get(id(fighter))
        # New only if it was not dashing on the last update: a live dash has
        # aged by exactly this update's dt when it is sampled again.
        if record is None or record.age > dt + 1e-9:
            # A dash begins: the air it leaves claps shut behind it.
            angle = 0.0 if direction > 0.0 else 180.0
            self._impacts.append(_Impact(back, angle, "whoosh", SPEED_LINE_COLOR, 1.0))
        self._dashes[id(fighter)] = _Dash(back, direction, abs(speed))

    def _sample_rush(self, fighter: Entity, rushing: dict[int, float]) -> None:
        """A dark step: a ring the moment it starts, and the world tinted while it lasts."""
        left = float(fighter.rush_timer)
        if left <= 0.0:
            return
        if id(fighter) not in self._rushing:
            center = (fighter.hitbox.centerx, fighter.hitbox.centery)
            self._impacts.append(_Impact(center, 0.0, "rush", RUSH_COLOR, 1.0))
        rushing[id(fighter)] = left

    def _sample_warning(self, fighter: Entity) -> None:
        if fighter.faction == "player" or fighter.is_dead:
            return
        combat = fighter.combat
        if combat is None:
            return
        combat = fighter.combat
        if isinstance(combat, NullCombatComponent):
            return
        state = combat.state
        phase = state.current_phase_def
        if phase is None or state.sub_state is not PhaseState.STARTUP:
            return
        left = phase.startup_frames - state.frame_counter
        if left > WARN_FRAMES:
            return
        side = 1.0 if fighter.facing_right else -1.0
        y = fighter.hitbox.centery + _WARN_HEIGHT.get(phase.hit.height, 0.0)
        x = fighter.hitbox.centerx + side * (fighter.hitbox.width / 2.0 + 6.0)
        self._warnings.append(
            _Warning((x, y), side, 1.0 - left / WARN_FRAMES, phase.hit.unblockable)
        )

    def _sample_shots(self, shots: Iterable[Projectile], dt: float) -> None:
        alive: set[int] = set()
        for shot in shots:
            if not shot.active:
                continue
            key = id(shot)
            alive.add(key)
            record = self._shots.get(key)
            look = str(shot.config.look)
            if record is None or record.look != look or not record.live:
                record = _Shot(look)
                self._shots[key] = record
            head = (shot.hitbox.centerx, shot.hitbox.centery)
            speed = math.hypot(shot.velocity.x, shot.velocity.y) or 1.0
            record.head = head
            record.heading = (shot.velocity.x / speed, shot.velocity.y / speed)
            record.size = tuple(shot.config.size)  # type: ignore[assignment]
            record.live = True
            record.trail = [(p, age + dt) for p, age in record.trail if age + dt < SHOT_TTL]
            record.trail.append((head, 0.0))
        for key, record in list(self._shots.items()):
            if key in alive:
                continue
            record.live = False
            record.trail = [(p, age + dt) for p, age in record.trail if age + dt < SHOT_TTL]
            if not record.trail:
                del self._shots[key]

    # -- drawing ------------------------------------------------------------------
