"""Resolve a movement intent against terrain without reading the player's position."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum, auto
from time import perf_counter_ns
from typing import TYPE_CHECKING

from src.shared.debug_records import Projection
from src.simulation.physics.platform_graph import RouteStep, Step
from src.simulation.physics.trajectory import Landing, danger_zones, predict_landing
from src.simulation.settings import AI, EnemyJump, Ledge

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


class Travel(Enum):
    WALK = auto()
    CROSSING = auto()
    WAIT = auto()
    BLOCKED = auto()


def route_to(enemy: Enemy, goal: tuple[float, float]) -> tuple[RouteStep, ...] | None:
    if enemy.platform_graph is None:
        return None
    return enemy.platform_graph.route(
        enemy.hitbox.midbottom, goal, enemy.jump_range(), enemy.jump_apex(), EnemyJump.DROP_SEEK_PX
    )


def stop(enemy: Enemy) -> None:
    enemy.move_axis = 0.0
    if enemy.on_surface.get("floor", False):
        enemy.velocity.x = 0.0


def _wall(enemy: Enemy) -> bool:
    side = "right" if enemy.move_axis > 0 else "left"
    return enemy.on_surface.get(side, False) or enemy.low_obstacle_ahead()


@dataclass(slots=True)
class Navigator:
    cooldown: float = 0.0
    flight_ticks: int = 0
    flight_speed: float = 0.0
    airborne: bool = False
    retry: float = 0.0
    refused: float = 0.0
    turned: float = 0.0
    route_timer: float = 0.0
    goal: tuple[float, float] | None = None
    first: RouteStep | None = None

    def elapse(self, dt: float) -> None:
        self.cooldown = max(0.0, self.cooldown - dt)
        self.retry = max(0.0, self.retry - dt)
        self.route_timer = max(0.0, self.route_timer - dt)

    def tick(self, enemy: Enemy, dt: float) -> bool:
        self.elapse(dt)
        if self.flight_ticks <= 0:
            return False
        grounded = enemy.on_surface["floor"] and enemy.velocity.y >= 0.0
        self.flight_ticks -= 1
        if self.flight_ticks == 0 or (self.airborne and grounded):
            self.flight_ticks = 0
            self.route_timer = 0.0
            if grounded:
                stop(enemy)
            return False
        self.airborne |= not grounded
        enemy.velocity.x = self.flight_speed
        return True

    def _route(self, enemy: Enemy, goal: tuple[float, float]) -> RouteStep | None:
        if (
            self.route_timer <= 0
            or self.goal is None
            or math.dist(self.goal, goal) > enemy.hitbox.width
        ):
            route = route_to(enemy, goal)
            self.first = route[0] if route else None
            self.goal = goal
            self.route_timer = AI.ROUTE_REFRESH_S
        return self.first

    def _launch(
        self,
        enemy: Enemy,
        vx: float,
        vy: float,
        limit: float,
        step: RouteStep | None = None,
    ) -> bool:
        probe = getattr(enemy, "debug_probe", None)
        timer = getattr(enemy, "tick_times", None)
        if timer is not None:
            timer.attempts += 1
        trial = Projection([enemy.hitbox.midbottom]) if probe is not None else None
        landing = predict_landing(
            enemy, vx, vy, danger_zones(enemy.hazard_sprites), enemy.death_border_bottom, trial
        )
        reason = self._rejection(enemy, landing, vx, limit, step) if landing else "unreachable"
        if probe is not None and trial is not None:
            probe.finish(trial, vx, vy, (reason or "accepted") if landing else trial.result)
        if landing is None or reason:
            return False
        enemy.velocity.update(vx, vy)
        self.flight_speed = vx
        self.flight_ticks = landing.ticks
        self.airborne = False
        self.refused = self.turned = 0.0
        self.retry = 0.0
        if vy < 0:
            self.cooldown = enemy.jump_cooldown
        return True

    @staticmethod
    def _rejection(
        enemy: Enemy, landing: Landing, vx: float, limit: float, step: RouteStep | None
    ) -> str:
        dx = landing.x - enemy.hitbox.centerx
        if abs(dx) > limit:
            return "outside search limit"
        if vx and dx * enemy.move_axis < enemy.hitbox.width * 0.5:
            return "insufficient travel"
        if step and step.landing_x is not None:
            if abs(landing.y - step.landing_y) > 2.0:
                return "wrong height"
            if (landing.x - step.landing_x) * enemy.move_axis < -AI.CHASE_STOP_DISTANCE_PX:
                return "short of platform"
        return ""

    def hop(self, enemy: Enemy) -> bool:
        if (
            not enemy.can_jump
            or not enemy.on_surface["floor"]
            or self.cooldown > 0
            or self.retry > 0
        ):
            return False
        if self._launch(enemy, 0.0, -enemy.jump_height, 1.0):
            return True
        self.retry = AI.ROUTE_REFRESH_S
        return False

    def _cross(self, enemy: Enemy, step: RouteStep | None, lower: bool, limit: float) -> Travel:
        direction = enemy.move_axis
        if direction == self.refused and self.retry > 0.0:
            return Travel.BLOCKED
        if lower and self._launch(enemy, direction * enemy.speed, 0.0, limit, step):
            return Travel.CROSSING
        if enemy.can_jump and enemy.jump_height > 0.0:
            if self.cooldown > 0.0:
                return Travel.WAIT
            speed = max(enemy.speed, enemy.chase_speed) * enemy.leap_speed_mult
            for scale in (1.0, 0.75, 0.5, 0.25):
                if self._launch(enemy, direction * speed * scale, -enemy.jump_height, limit, step):
                    return Travel.CROSSING
        self.retry = AI.ROUTE_REFRESH_S
        self.refused = direction
        return Travel.BLOCKED

    def _align(self, enemy: Enemy, step: RouteStep, limit: float) -> Travel | None:
        offset = step.x - enemy.hitbox.centerx
        vertical = (
            step.kind == Step.JUMP
            and step.landing_x == step.x
            and step.landing_y < enemy.hitbox.bottom
        )
        tolerance = AI.CHASE_STOP_DISTANCE_PX + (0.0 if vertical else enemy.hitbox.width * 0.5)
        if abs(offset) > tolerance:
            enemy.move_axis = 1.0 if offset > 0 else -1.0
            if enemy.is_at_ledge():
                return Travel.BLOCKED
            if _wall(enemy) or self._danger_ahead(enemy):
                return self._cross(enemy, None, False, limit)
            return Travel.WALK
        if vertical:
            if self.cooldown > 0.0:
                return Travel.WAIT
            if self.retry > 0.0:
                return Travel.BLOCKED
            if enemy.can_jump and self._launch(enemy, 0.0, -enemy.jump_height, 1.0, step):
                return Travel.CROSSING
            self.retry = AI.ROUTE_REFRESH_S
            return Travel.BLOCKED
        if step.landing_x is not None:
            enemy.move_axis = 1.0 if step.landing_x >= enemy.hitbox.centerx else -1.0
        return None

    def _danger_ahead(self, enemy: Enemy) -> bool:
        if not enemy.hazard_sprites:
            return False
        probe = enemy.hitbox.move(enemy.move_axis * Ledge.PROBE_AHEAD_PX, 0)
        return probe.collidelist(danger_zones(enemy.hazard_sprites)) >= 0

    def steer(
        self, enemy: Enemy, goal: tuple[float, float] | None = None, *, limit: float = math.inf
    ) -> Travel:
        timer = getattr(enemy, "tick_times", None)
        start = perf_counter_ns() if timer else 0
        outcome = self._steer(enemy, goal, limit=limit)
        if timer:
            timer.navigation_ns += perf_counter_ns() - start
        probe = getattr(enemy, "debug_probe", None)
        if probe is not None:
            probe.goal = goal
            probe.travel = outcome.name
            if outcome == Travel.WAIT:
                probe.travel += " · cooldown"
            if outcome == Travel.BLOCKED and not enemy.can_jump:
                probe.travel += " · cannot jump"
        return outcome

    def _steer(
        self,
        enemy: Enemy,
        goal: tuple[float, float] | None = None,
        *,
        limit: float = math.inf,
    ) -> Travel:
        if not enemy.move_axis or not enemy.on_surface["floor"]:
            return Travel.WALK
        edge = enemy.is_at_ledge()
        wall = _wall(enemy) or self._danger_ahead(enemy)
        above = goal is not None and goal[1] < enemy.hitbox.top - EnemyJump.PLAYER_ABOVE_MARGIN_PX
        lower = goal is not None and goal[1] > enemy.hitbox.bottom + AI.CHASE_STOP_DISTANCE_PX
        step = None
        if goal is not None and (edge or wall or above or lower or self.first is not None):
            step = self._route(enemy, goal)
            if step and step.kind != Step.WALK:
                aligned = self._align(enemy, step, limit)
                if aligned is not None:
                    return aligned
                edge = enemy.is_at_ledge()
                wall = _wall(enemy) or self._danger_ahead(enemy)
                lower = step.kind == Step.DROP
            else:
                step = None
        if (
            not edge
            and not wall
            and (
                not above
                or goal is None
                or abs(goal[0] - enemy.hitbox.centerx) > EnemyJump.SEEK_RANGE_PX
            )
        ):
            self.refused = 0.0
            return Travel.WALK
        outcome = self._cross(enemy, step, lower and edge, limit)
        if outcome != Travel.CROSSING and not edge and not wall:
            return Travel.WALK
        return outcome


def approach_offset(entity: Enemy, player_x: float) -> float:
    desired = entity.tactical_x
    if not math.isfinite(desired):
        desired = player_x + entity.engagement_side * AI.ENGAGEMENT_OFFSET_PX
    return desired - entity.hitbox.centerx
