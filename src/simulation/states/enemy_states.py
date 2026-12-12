"""State machine states for enemies (AI)."""

import math
from enum import StrEnum
from typing import TYPE_CHECKING, cast

import pygame

from src.shared.state_names import StateName
from src.simulation.boss.state import BossAction
from src.simulation.combat.attack_state import AttackStateMachine
from src.simulation.combat.frame_data import move_id
from src.simulation.perception.alerts import AlertPhase
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import best_stimulus
from src.simulation.physics.platform_graph import RouteStep, Step
from src.simulation.physics.spatial_hash import collider_box
from src.simulation.settings import AI, Bark, CombatBrain, EnemyJump
from src.simulation.settings import Combat as CombatSettings
from src.simulation.settings import Perception as PerceptionSettings
from src.simulation.states.reaction_states import (
    HurtState,
    KnockbackState,
    StaggerState,
    apply_reaction_drag,
)
from src.simulation.states.state_machine import State, number_arg
from src.simulation.states.turn_state import TurnState, request_turn

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


class EnemyState(StrEnum):
    """Enemy-facing subset, with every value taken from the canonical enum."""

    IDLE = StateName.IDLE.value
    PATROL = StateName.PATROL.value
    CHASE = StateName.CHASE.value
    TURN = StateName.TURN.value
    SUSPICIOUS = StateName.SUSPICIOUS.value
    SEARCH = StateName.SEARCH.value
    AMBUSH = StateName.AMBUSH.value
    FLEE = StateName.FLEE.value
    ATTACK = StateName.ATTACK.value
    CHARGE = StateName.CHARGE.value
    HURT = StateName.HURT.value
    KNOCKBACK = StateName.KNOCKBACK.value
    STAGGER = StateName.STAGGER.value
    DIZZY = StateName.DIZZY.value
    DOWNED = StateName.DOWNED.value
    DOOMED = StateName.DOOMED.value
    LEDGE = StateName.LEDGE.value


def _alerted(entity: Enemy) -> bool:
    """Whether the enemy is certain enough of a live target to chase it."""
    return entity.perception.visible and entity.perception.phase is Phase.ALERT


def _suspecting(entity: Enemy) -> bool:
    """Whether something was seen or heard without being confirmed yet."""
    return entity.perception.phase is Phase.SUSPICIOUS


def _may_suspect(entity: Enemy) -> bool:
    """Whether a doubt may be *raised* now: suspicious, and not just dismissed.

    Without the cooldown, leaving SUSPICIOUS for PATROL re-entered it on the very
    next tick, because the caution floor keeps the phase suspicious for a while.
    """
    return _suspecting(entity) and entity.dismissed_timer <= 0.0


def _searchers(entity: Enemy) -> int:
    """How many other fighters are already walking the search."""
    return sum(
        1
        for other in entity.roster
        if other is not entity and other.state_machine.current_state_name == EnemyState.SEARCH
    )


def _can_search(entity: Enemy) -> bool:
    """Whether a search is worth starting: a lead, and room in the squad.

    A lead is a remembered player position or any perceived stimulus -- a
    corpse is worth walking to even though the player was never seen.
    """
    perception = entity.perception
    has_lead = (
        perception.has_last_known
        or best_stimulus(perception.stimuli, PerceptionSettings.INVESTIGABLE_STIMULI) is not None
    )
    return has_lead and _searchers(entity) < AI.MAX_SEARCHERS


class EnemyTurnState(TurnState["Enemy"]):
    """An enemy's pivot: the shared hold with an enemy's way back.

    Registered like every other enemy state, so the pivot is *available* to
    every fighter; whether an enemy takes it is ``turn_enabled`` on the entity,
    and that is off by default. Availability and activation are separate
    questions and this answers only the first.

    Two of the three answers the shared body asks are the default ones, which
    is the interesting part:

    * it does not need the ``facing_locked`` tag to hold the mirror, because
      unlike the player an enemy writes its facing from inside its own state.
      In ``EnemyTurnState`` that code is not running, so nothing writes the
      facing and it stays put.
    * it has no air states at all -- there is no ``fall`` to be sent to -- so
      losing the floor simply resumes, exactly as if the hold had run out.

    The third answer is the only one that is really the enemy's: it goes back
    to chasing or patrolling depending on the player, which is a decision about
    the world and not about speed.
    """

    def resume_state(self) -> str:
        """Back to what the enemy was doing, which depends on the player.

        Re-derived rather than restored: the hold is six frames and the player
        can cross the whole arena in that time, so resuming into a chase that is
        no longer a chase would be worse than asking.
        """
        if _alerted(self.entity):
            return EnemyState.CHASE
        if _can_search(self.entity):
            return EnemyState.SEARCH
        return EnemyState.PATROL


class EnemyIdleState(State["Enemy"]):
    snapshot_fields = ("timer",)

    """Idle state: the enemy stands still for a short duration."""

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        """Enter the state and initialize the idle timer."""
        self.timer = self.entity.idle_duration
        if self.entity.boss_config is not None and self.entity.boss_action in (
            BossAction.INTRO.value,
            BossAction.RECOVER.value,
        ):
            # The mind owns this pause: hold at least as long as it asks,
            # without consuming its timer.
            self.timer = max(self.timer, self.entity.boss_action_timer)

    def update(self, delta_time: float) -> str | None:
        """Update the state and transition to patrol or chase."""
        self.timer -= delta_time
        if self.timer <= 0:
            if self.entity.boss_config is not None and self.entity.boss_action in (
                BossAction.INTRO.value,
                BossAction.RECOVER.value,
            ):
                return None  # the mind has not finished this action
            if _alerted(self.entity):
                return EnemyState.CHASE
            if _may_suspect(self.entity):
                return EnemyState.SUSPICIOUS
            if _can_search(self.entity):
                return EnemyState.SEARCH
            if "ambush" in self.entity.behavior_flags:
                return EnemyState.AMBUSH
            return EnemyState.PATROL
        return None


class EnemyPatrolState(State["Enemy"]):
    snapshot_fields = ("patrol_timer", "direction")

    """Patrol state: the enemy moves back and forth in a single direction."""

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        """Enter the state and initialize patrol direction, timer, speed."""
        self.patrol_timer = self.entity.patrol_interval
        self.direction = self.entity.patrol_direction
        self.entity.speed = self.entity.patrol_speed

    def update(self, delta_time: float) -> str | None:
        """Update the state, move the enemy, and check for player detection."""
        # The axis leads: the ledge probe reads it, so it is set before
        # probing (facing may lag a turn behind and must not steer this).
        self.entity.move_axis = self.direction
        if self.entity.is_at_ledge():
            return EnemyState.LEDGE
        # A patrol reversal -- the enemy reaching the end of its beat -- is the
        # one enemy pivot that reads well: the fighter is already turning, and
        # nothing about it announces the change. Asked here because this is
        # where the axis is chosen, and the pivot has to be considered before
        # the facing is written.
        if request_turn(self.entity):
            return None
        self.entity.apply_horizontal_movement(delta_time)

        if _alerted(self.entity):
            return EnemyState.CHASE
        if _may_suspect(self.entity):
            return EnemyState.SUSPICIOUS

        self.patrol_timer -= delta_time
        if self.patrol_timer <= 0:
            self.direction *= -1
            self.patrol_timer = self.entity.patrol_interval
            self.entity.facing_right = self.direction > 0
        return None

    def exit(self, next_state: str | None = None) -> None:
        """Exit the state and reset movement axis."""
        self.entity.move_axis = 0.0


class EnemyChaseState(State["Enemy"]):
    snapshot_fields = (
        "jump_cooldown_timer",
        "leap_glide_timer",
        "planned_move",
        "support_timer",
        "ledge_wait_timer",
        "route_kind",
        "route_x",
        "route_y",
        "route_timer",
        "route_known",
    )

    """Chase state: the enemy moves towards the player."""

    def __init__(self, entity: Enemy, tags: list[str] | None = None):
        """Initialize the chase with a ready jump cooldown."""
        super().__init__(entity, tags or [])
        # Rollback-safe by construction: plain scalars, auto-captured in
        # StateMachineSnapshot.state_attrs like every other state scalar.
        self.jump_cooldown_timer = 0.0
        self.leap_glide_timer = 0.0
        self.support_timer = 0.0
        self.ledge_wait_timer = 0.0
        # The graph's first step, cached as plain scalars.
        self.route_kind = ""
        self.route_x = 0.0
        self.route_y = 0.0
        self.route_timer = 0.0
        self.route_known = False
        # The attack this chase closes in for, chosen on entry.
        self.planned_move = ""

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        """Enter the state, face the player, pick up chase speed and choose the attack."""
        self.entity.face_player()
        self.entity.render_hints.pop_bark("bark.alert", Bark.DURATION_S)
        # Aggression scales the approach speed only: the attack data, and so
        # the telegraph, is never a function of it.
        self.entity.speed = (
            self.entity.chase_speed
            * (0.6 + 0.4 * self.entity.aggression)
            * self.entity.boss_speed_mult
            * self.entity.support_speed_mult
            * self.entity.zone_alert_mult
        )
        self.leap_glide_timer = 0.0
        # The route cache is from the last chase, a different position: drop it.
        self.route_timer = 0.0
        self.route_known = False
        self.planned_move = self.entity.plan_move() or ""

    def update(self, delta_time: float) -> str | tuple[str, dict[str, object]] | None:
        """Close in for the chosen attack and throw it once in range and a slot is free.

        In range with every slot taken, the enemy holds where it is, facing
        the player, and throws the attack the moment another enemy is done.
        """
        if self.entity.player is None:
            return EnemyState.IDLE
        if self._should_flee():
            return EnemyState.FLEE
        self._support_step(delta_time)
        reach = self.entity.move_range(self.planned_move or None)
        # Respecting the player's swing means not walking into it, so the wait
        # branch and the attack branch are both closed while it backs off.
        respecting = self.entity.thought == "respect"
        if not respecting and self._wait_for_slot(reach, delta_time):
            return None

        if not self._steer():
            return None

        jumped = self._try_jump(delta_time)
        at_ledge = self.entity.is_at_ledge()
        leapt = False
        if not jumped and at_ledge:
            leapt = self._try_gap_jump() or self._try_risky_jump()
            jumped = leapt or self._try_drop()
        if not jumped and at_ledge:
            return self._at_unreachable_ledge(delta_time, reach)

        if not leapt and not self._glide_step(delta_time):
            self.entity.apply_horizontal_movement(delta_time)

        if not respecting and self.entity.is_player_in_range(reach):
            return EnemyState.ATTACK, {"move": self.planned_move}
        if not self.entity.perception.visible:
            return EnemyState.SEARCH
        return None

    def _wait_for_slot(self, reach: float, delta_time: float) -> bool:
        """Hold at striking distance until an attack slot frees.

        Not a freeze: the fighter steps in and out with its guard up, which is
        what a person waiting their turn looks like.
        """
        entity = self.entity
        player = entity.player
        if player is None or not entity.is_player_in_range(reach) or entity.attack_slot_free():
            return False
        offset = player.hitbox.centerx - entity.hitbox.centerx
        toward = 1.0 if offset > 0.0 else -1.0
        if abs(offset) < AI.QUEUE_DISTANCE_PX:
            # Give the front line room: back off to the queue ring. Stopping at
            # a ledge is the point -- waiting must never walk off a cliff.
            entity.move_axis = -toward
            if entity.is_at_ledge():
                entity.move_axis = 0.0
        else:
            entity.move_axis = 0.0
        entity.face_player()
        entity.apply_horizontal_movement(delta_time)
        return True

    def _steer(self) -> bool:
        """Pick this tick's horizontal axis; False when a pivot took the tick.

        A type with a preferred band gives ground inside it -- still facing the
        player -- while a rusher always closes in. The pivot is asked before
        the facing is written, so the same tick cannot undo it.
        """
        entity = self.entity
        player = entity.player
        if player is None:
            return True
        player_x = player.hitbox.centerx
        offset = player_x - entity.hitbox.centerx
        toward = 1.0 if offset > 0.0 else -1.0
        if self._special_steer(toward):
            return True
        band = entity.preferred_range
        backing = (
            band is not None and abs(offset) < band[0] and entity.role not in ("rusher", "swarm")
        )
        if backing:
            entity.move_axis = -toward
            entity.facing_right = toward > 0.0
            return True
        # The decision layer may say to keep the footing instead of closing in,
        # or to take the other side and flank. Everything else is a plain approach.
        if entity.thought == "hold":
            entity.move_axis = 0.0
            entity.facing_right = toward > 0.0
            return True
        # The ring decides where to stand; flanking mirrors it to the far side.
        # Before the first think there is no ring point, so the side is a seed.
        desired = entity.tactical_x
        if not math.isfinite(desired):
            desired = player_x + entity.engagement_side * AI.ENGAGEMENT_OFFSET_PX
        elif entity.thought == "flank":
            desired = 2.0 * player_x - desired
        to_desired = desired - entity.hitbox.centerx
        if abs(to_desired) < AI.CHASE_STOP_DISTANCE_PX:
            entity.move_axis = 0.0
            entity.facing_right = toward > 0.0
            return True
        entity.move_axis = 1.0 if to_desired > 0.0 else -1.0
        if request_turn(entity):
            return False
        entity.facing_right = toward > 0.0
        return True

    def _at_unreachable_ledge(
        self, delta_time: float, reach: float
    ) -> str | tuple[str, dict[str, object]] | None:
        """At a ledge with no leap or drop to take: wait, strike, or turn.

        The old answer was always to turn around, which walked away from a
        player standing on the other side of a gap the enemy cannot cross.
        Waiting at the edge keeps the pressure on and never walks into the void;
        turning is only right when the target really is behind.
        """
        entity = self.entity
        player = entity.player
        if player is not None and entity.is_player_in_range(reach):
            return EnemyState.ATTACK, {"move": self.planned_move}
        if player is not None and self._player_ahead(player.hitbox.centerx):
            step = self._cached_step(delta_time)
            if step is None and self.entity.platform_graph is not None:
                # The platform graph already knows there is no way there from
                # this edge: turning is not panic, it is the only move.
                return EnemyState.LEDGE
            if step is not None and self._follow_step(step, delta_time):
                return None
            # Hold the edge long enough to be read as intent, not forever: the
            # wait expires into the old turn, which is the only way to try
            # another route without executing the whole graph.
            if self.ledge_wait_timer <= 0.0:
                self.ledge_wait_timer = AI.LEDGE_WAIT_S
            self.ledge_wait_timer -= delta_time
            if self.ledge_wait_timer > 0.0:
                entity.move_axis = 0.0
                entity.face_player()
                entity.apply_horizontal_movement(delta_time)
                return None
        return EnemyState.LEDGE

    def _cached_step(self, delta_time: float) -> RouteStep | None:
        """The graph's first step, refreshed a few times a second.

        A route query is a breadth-first search over every surface; running it
        every tick at every ledge is wasteful when the answer barely moves.
        The cache holds only the first step, as plain scalars, so it snapshots.
        """
        self.route_timer = max(0.0, self.route_timer - delta_time)
        if self.route_timer <= 0.0:
            route = self._route_to_player()
            self.route_timer = AI.ROUTE_REFRESH_S
            self.route_known = True
            if route is None:
                self.route_kind = ""
                self.route_x = 0.0
                self.route_y = 0.0
            else:
                first = route[0]
                self.route_kind = first.kind.value
                self.route_x = first.x
                self.route_y = first.landing_y
        if not self.route_known or not self.route_kind:
            return None
        return RouteStep(Step(self.route_kind), self.route_x, self.route_y)

    def _follow_step(self, step: RouteStep, delta_time: float) -> bool:
        """Take the graph's first step: walk to it, then leap or drop.

        The graph already planned the whole route; the local solver only has
        to execute one edge. A jump waits until it is lined up with the takeoff
        point; a jump or a drop is only taken when the landing below is clear.
        """
        direction = 1.0 if step.x >= self.entity.hitbox.centerx else -1.0
        aligned = abs(step.x - self.entity.hitbox.centerx) <= AI.CHASE_STOP_DISTANCE_PX
        if step.kind is Step.JUMP and aligned:
            if not self._landing_is_safe(step.x, step.landing_y):
                return False
            self.entity.move_axis = direction
            context = self._leap_context()
            if context is not None:
                self._leap(self.entity, direction)
                return True
        if step.kind is Step.DROP and not self._landing_is_safe(step.x, step.landing_y):
            return False
        self.entity.move_axis = direction
        self.entity.facing_right = direction > 0.0
        self.entity.apply_horizontal_movement(delta_time)
        return True

    def _landing_is_safe(self, x: float, landing_y: float | None = None) -> bool:
        """Whether the move at ``x`` avoids a hazard on the way to its landing.

        A chute onto spikes is not a route, it is a death. With a landing height
        the band is exactly the travel; without one it is the whole drop reach.
        The hazard bodies are wired in by the level; an empty set means
        "nothing known to avoid".
        """
        feet = self.entity.hitbox.bottom
        if landing_y is None:
            top, bottom = feet, feet + AI.MAX_LEDGE_DROP_PX
        else:
            # A margin past the landing: a floor spike whose top is exactly the
            # landing surface would otherwise be touched only edge to edge.
            top, bottom = min(feet, landing_y), max(feet, landing_y) + 8.0
        probe = pygame.FRect(x - 10.0, top, 20.0, max(1.0, bottom - top))
        for hazard in self.entity.hazard_sprites:
            box = collider_box(hazard)
            if box is not None and probe.colliderect(box):
                return False
        return True

    def _route_to_player(self) -> tuple[RouteStep, ...] | None:
        """The platform graph's route from here to the player, if any.

        No graph -- a stub, a bare arena -- means "unknown", answered as no
        route so the old wait-and-turn behaviour is unchanged.
        """
        graph = self.entity.platform_graph
        player = self.entity.player
        if graph is None or player is None:
            return None
        return graph.route(
            (self.entity.hitbox.centerx, self.entity.hitbox.bottom),
            (player.hitbox.centerx, player.hitbox.bottom),
            self.entity.jump_range(),
            self.entity.jump_apex(),
            AI.MAX_LEDGE_DROP_PX,
        )

    def _player_ahead(self, player_x: float) -> bool:
        """Whether the target is on the side this enemy is heading to."""
        offset = player_x - self.entity.hitbox.centerx
        heading = self.entity.move_axis
        if heading == 0.0:
            heading = 1.0 if self.entity.facing_right else -1.0
        return offset * heading >= 0.0

    def _special_steer(self, toward: float) -> bool:
        """Thought-driven steering -- hop, respect, regroup -- or False.

        Kept out of ``_steer`` so the ordinary approach stays one readable
        branch chain and the complexity stays under the limit.
        """
        entity = self.entity
        if entity.thought == "hop" and entity.can_jump and entity.on_surface.get("floor", False):
            # A low sweep is answered by leaving the ground.
            entity.velocity.y = -entity.jump_height
            entity.move_axis = 0.0
            return True
        if entity.thought == "respect":
            # Give the swing room, still watching it.
            entity.move_axis = -toward
            entity.facing_right = toward > 0.0
            return True
        return entity.thought == "regroup" and self._steer_to_ally()

    def _steer_to_ally(self) -> bool:
        """Walk toward the nearest ally; False when there is none."""
        entity = self.entity
        ally = entity.nearest_ally()
        if ally is None:
            return False
        direction = 1.0 if ally.hitbox.centerx > entity.hitbox.centerx else -1.0
        entity.move_axis = direction
        entity.facing_right = direction > 0.0
        return True

    def _should_flee(self) -> bool:
        """Whether this type runs from a fight it is losing."""
        entity = self.entity
        return (
            "flee" in entity.behavior_flags
            and entity.retreat_health > 0.0
            and entity.max_health > 0.0
            and entity.health / entity.max_health < entity.retreat_health
        )

    def _support_step(self, delta_time: float) -> None:
        """A support type mends nearby allies once a second instead of pressing.

        The heal is the reason it becomes the priority target: killing it first
        is the answer to a squad that keeps getting back up. It only ever
        touches its own faction, never the player.
        """
        entity = self.entity
        if entity.role != "support" or "support" not in entity.behavior_flags:
            return
        self.support_timer -= delta_time
        if self.support_timer > 0.0:
            return
        self.support_timer = 1.0
        for other in entity.roster:
            if other is entity or other.is_dead or other.faction != entity.faction:
                continue
            if abs(other.hitbox.centerx - entity.hitbox.centerx) > AI.SUPPORT_RADIUS_PX:
                continue
            # The ally decides what support means for it: an enemy mends and
            # speeds up, anything else ignores it. The support type needs no
            # knowledge of the receiver's type.
            other.receive_support(AI.SUPPORT_HEAL_PER_S, AI.SUPPORT_BOOST_S)

    def _glide_step(self, delta_time: float) -> bool:
        """Ballistic leap flight: no air steering while the timer runs.

        The leap's sprint speed is only honest if nothing drags it back
        to cruise mid-flight, so steering pauses until touchdown (contacts
        clear the timer) or the computed air time expires.
        """
        if self.leap_glide_timer <= 0.0:
            return False
        if self.entity.on_surface.get("floor", False):
            self.leap_glide_timer = 0.0
            return False
        self.leap_glide_timer = max(0.0, self.leap_glide_timer - delta_time)
        return True

    def _try_jump(self, delta_time: float) -> bool:
        """Hop at a wall or up toward the player (jump-capable types only).

        A plain grounded impulse — no buffer, no coyote, no double jump:
        the full ``JumpEntity`` protocol stays a player privilege. Jumpers
        even clear gaps this way: a hop starts before the ledge guard runs,
        so airborne ledge checks stay quiet.
        """
        self.jump_cooldown_timer = max(0.0, self.jump_cooldown_timer - delta_time)
        entity = self.entity
        if (
            not entity.can_jump
            or entity.jump_height <= 0.0
            or not entity.on_surface.get("floor", False)
            or self.jump_cooldown_timer > 0.0
        ):
            return False
        wall_ahead = (entity.move_axis > 0.0 and entity.on_surface.get("right", False)) or (
            entity.move_axis < 0.0 and entity.on_surface.get("left", False)
        )
        player = entity.player
        player_above = (
            player is not None
            and player.hitbox.bottom < entity.hitbox.top - EnemyJump.PLAYER_ABOVE_MARGIN_PX
            and abs(player.hitbox.centerx - entity.hitbox.centerx) < EnemyJump.SEEK_RANGE_PX
        )
        if not (wall_ahead or player_above):
            return False
        entity.velocity.y = -entity.jump_height
        self.jump_cooldown_timer = entity.jump_cooldown
        return True

    def _try_gap_jump(self) -> bool:
        """Leap the void when the player waits on a reachable far side.

        Only at a ledge, only level with the player (chasing someone down
        a pit is suicide — the ledge guard turns instead), and only when a
        landing sits inside the physics-derived hop range. The horizontal
        chase axis already points across, so the flight carries over.
        """
        context = self._leap_context()
        player = self.entity.player
        if context is None or player is None:
            return False
        entity, direction, hop_range = context
        ahead = (player.hitbox.centerx - entity.hitbox.centerx) * direction
        if ahead <= 0.0 or ahead > self._sight_range(entity):
            return False
        if abs(player.hitbox.bottom - entity.hitbox.bottom) > EnemyJump.GAP_LEVEL_PX:
            return False
        safe_range = hop_range * EnemyJump.RANGE_SAFETY
        landing = entity.find_landing_ahead(
            safe_range,
            entity.jump_apex() * EnemyJump.RISE_SAFETY,
            EnemyJump.MAX_LANDING_DROP_PX,
        )
        if landing is None or landing[0] > safe_range:
            return False
        self._leap(entity, direction)
        return True

    def _leap_context(self) -> tuple[Enemy, float, float] | None:
        """Shared preconditions for void leaps: jumper, ready, grounded.

        Returns (entity, direction, hop_range) or None. The cooldown was
        already ticked by ``_try_jump`` this tick; every leap below honors
        it without re-ticking.
        """
        entity = self.entity
        if (
            not entity.can_jump
            or entity.jump_height <= 0.0
            or self.jump_cooldown_timer > 0.0
            or entity.move_axis == 0.0
            or not entity.on_surface.get("floor", False)
        ):
            return None
        direction = 1.0 if entity.move_axis > 0.0 else -1.0
        return entity, direction, entity.jump_range()

    @staticmethod
    def _sight_range(entity: Enemy) -> float:
        """How far ahead the leap cares about the player: vision, else SEEK."""
        return entity.vision_range or EnemyJump.SEEK_RANGE_PX

    def _leap(self, entity: Enemy, direction: float) -> None:
        """Fire the leap: vertical impulse plus a sprint boost forward.

        The boost is what carries running jumps past a standing hop's
        range — ``jump_range`` already counts it, and the glide timer
        below keeps air steering from dragging it back to cruise, so the
        brain only attempts leaps the legs can actually finish.
        """
        entity.velocity.y = -entity.jump_height
        entity.velocity.x = direction * entity.speed * entity.leap_speed_mult
        self.jump_cooldown_timer = entity.jump_cooldown
        self.leap_glide_timer = float(entity.leap_air_time())

    def _try_risky_jump(self) -> bool:
        """Leap a slightly-too-wide or slightly-too-deep gap anyway.

        The safe jump above already declined: the landing sits past the
        margined range (but inside the raw physics range) or drops deeper
        than ``MAX_LANDING_DROP_PX`` (but above ``RISK_DROP_PX``). Genuine
        gamble — drag or a short takeoff can still eat it — so it only
        fires with the player committed ahead, never blindly.
        """
        context = self._leap_context()
        player = self.entity.player
        if context is None or player is None:
            return False
        entity, direction, hop_range = context
        ahead = (player.hitbox.centerx - entity.hitbox.centerx) * direction
        if ahead <= 0.0 or ahead > self._sight_range(entity):
            return False
        depth = player.hitbox.bottom - entity.hitbox.bottom
        if depth < -entity.jump_apex() or depth > EnemyJump.RISK_DROP_PX:
            return False
        landing = entity.find_landing_ahead(
            hop_range,
            entity.jump_apex(),
            EnemyJump.RISK_DROP_PX,
        )
        if landing is None or landing[0] > hop_range:
            return False
        self._leap(entity, direction)
        return True

    def _try_drop(self) -> bool:
        """Walk off after a player below when a floor catches the fall.

        No impulse, no cooldown: the chase simply keeps walking and gravity
        does the rest. A bottomless probe (no landing within ``DROP_SEEK``)
        declines — that way lies the death border, and the ledge guard
        turns instead.
        """
        entity = self.entity
        player = entity.player
        if (
            player is None
            or not entity.can_jump
            or entity.move_axis == 0.0
            or not entity.on_surface.get("floor", False)
        ):
            return False
        direction = 1.0 if entity.move_axis > 0.0 else -1.0
        ahead = (player.hitbox.centerx - entity.hitbox.centerx) * direction
        if ahead <= 0.0 or ahead > self._sight_range(entity):
            return False
        depth = player.hitbox.bottom - entity.hitbox.bottom
        if depth <= 0.0 or depth > EnemyJump.DROP_SEEK_PX:
            return False
        return (
            entity.find_landing_ahead(EnemyJump.SEEK_RANGE_PX, 0.0, EnemyJump.DROP_SEEK_PX)
            is not None
        )


class EnemySuspiciousState(State["Enemy"]):
    """Something was glimpsed or heard: investigate it, then decide.

    Not a frozen hold: the guard keeps its guard up, re-aims if the source
    moves, steps a little toward it, and scans once it is there. A source that
    keeps moving buys more time; one that goes quiet lets the doubt expire.
    No attack is thrown here -- the beat is what gives the player a chance to
    retreat before certainty reaches ALERT.
    """

    snapshot_fields = (
        "timer",
        "target_x",
        "target_y",
        "approached_px",
        "scan_timer",
        "renewed",
    )

    def __init__(self, entity: Enemy) -> None:
        """Declare every snapshot field up front.

        The rollback walker compares what exists: a field created only in
        ``enter`` is absent from a snapshot taken before the first entry, and a
        restore then leaves the scrambled value behind. Declaring them here
        makes the state's shape constant.
        """
        super().__init__(entity)
        self.timer = 0.0
        self.target_x = 0.0
        self.target_y = 0.0
        self.approached_px = 0.0
        self.scan_timer = 0.0
        self.renewed = False

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        entity = self.entity
        self.timer = entity.suspicion_duration
        self.approached_px = 0.0
        self.scan_timer = 0.0
        self.renewed = False
        self.target_x, self.target_y = self._source()
        entity.render_hints.pop_bark("bark.suspicious", Bark.DURATION_S)
        entity.move_axis = 0.0
        entity.speed = entity.patrol_speed

    def _source(self) -> tuple[float, float]:
        """What to investigate: the remembered player, else the best stimulus."""
        perception = self.entity.perception
        if perception.has_last_known:
            return perception.last_known_x, perception.last_known_y
        stimulus = best_stimulus(perception.stimuli)
        if stimulus is None:
            return self.entity.hitbox.centerx, self.entity.hitbox.centery
        return stimulus.x, stimulus.y

    def _refresh(self) -> None:
        """Re-aim at a moved source, and let it buy a little more time."""
        source = self._source()
        if abs(source[0] - self.target_x) + abs(source[1] - self.target_y) <= 2.0:
            return
        self.target_x, self.target_y = source
        self.renewed = True
        self.scan_timer = 0.0

    def _step(self, delta_time: float) -> None:
        """Walk a few steps toward the source, never off an edge."""
        entity = self.entity
        offset = self.target_x - entity.hitbox.centerx
        if (
            abs(offset) <= AI.CHASE_STOP_DISTANCE_PX
            or self.approached_px >= PerceptionSettings.SUSPICION_APPROACH_PX
        ):
            entity.move_axis = 0.0
            self._scan(delta_time)
            return
        before = entity.hitbox.centerx
        entity.move_axis = 1.0 if offset > 0.0 else -1.0
        if entity.is_at_ledge():
            entity.move_axis = 0.0
            return
        entity.apply_horizontal_movement(delta_time)
        self.approached_px += abs(entity.hitbox.centerx - before)

    def _scan(self, delta_time: float) -> None:
        """Look either side of the source, slowly enough to read as looking."""
        self.scan_timer += delta_time
        period = max(1e-6, PerceptionSettings.SUSPICION_SCAN_S)
        side = -1.0 if int(self.scan_timer / period) % 2 else 1.0
        self.entity.face_towards(self.target_x + side * PerceptionSettings.SUSPICION_SCAN_RANGE_PX)

    def update(self, delta_time: float) -> str | None:
        entity = self.entity
        if _alerted(entity):
            return EnemyState.CHASE
        perception = entity.perception
        if not _suspecting(entity) and not perception.has_last_known and not perception.stimuli:
            return EnemyState.PATROL
        self._refresh()
        entity.face_towards(self.target_x)
        if self.renewed:
            self.timer = min(
                self.timer + PerceptionSettings.SUSPICION_RENEW_BONUS_S,
                entity.suspicion_duration * 2.0,
            )
            self.renewed = False
        self._step(delta_time)
        self.timer -= delta_time
        if self.timer <= 0.0:
            # A shout pulls nearby allies in, but a sound can never confirm a
            # target: their awareness is capped short of ALERT by perception.
            entity.announce(0.8, "suspicious_call", priority=1)
            return EnemyState.SEARCH if _can_search(entity) else EnemyState.PATROL
        return None

    def exit(self, next_state: str | None = None) -> None:
        self.entity.move_axis = 0.0
        if next_state == EnemyState.PATROL:
            # Do not re-enter on the same fading doubt the instant we leave it.
            self.entity.dismissed_timer = PerceptionSettings.SUSPICION_DISMISS_S


class EnemySearchState(State["Enemy"]):
    """Sweep the last place the target was seen, then give up.

    One point is not a search: the guard walks to the remembered position, then
    to a few deterministic offsets around it, so a player who slipped one step
    to the side is still found. The point index is in ``snapshot_fields`` so a
    rewind resumes the same sweep.
    """

    snapshot_fields = (
        "timer",
        "direction",
        "point_index",
        "stalled",
        "search_target_x",
        "phase_at_enter",
    )

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        entity = self.entity
        self.phase_at_enter = self._phase_name()
        # A hunted player gets a long, aggressive search; once the zone falls to
        # caution, the squad gives up sooner and goes back to patrolling.
        self.timer = entity.search_duration * self._phase_factor(self.phase_at_enter)
        self.direction = float(entity.patrol_direction)
        # Staggered start: the guards already searching have claimed the first
        # points around the remembered spot, so this one takes the next.
        self.point_index = _searchers(entity)
        self.search_target_x = self._pick_point()
        # Two searchers are enough. A third would converge on the same spot and
        # leave the rest of the level unwatched; it stays on patrol instead --
        # unless it is the one watching an exit, or the zone is in full evasion.
        self.stalled = (
            self.point_index >= AI.MAX_SEARCHERS
            and self.phase_at_enter != AlertPhase.EVASION.value
            and self._watcher_x() is None
        )
        entity.speed = entity.patrol_speed

    def _phase(self) -> AlertPhase | None:
        """The encounter phase, when the level gave this enemy a board."""
        board = self.entity.alert_board
        return None if board is None else board.phase

    def _phase_name(self) -> str:
        """The phase as a plain string, snapshot-friendly."""
        phase = self._phase()
        return "" if phase is None else phase.value

    @staticmethod
    def _phase_factor(phase: str) -> float:
        """How long a search lasts in that phase: longer hunted, shorter wary."""
        if phase == AlertPhase.EVASION.value:
            return 1.5
        if phase == AlertPhase.CAUTION.value:
            return 0.5
        return 1.0

    def _ordered_searchers(self) -> list[Enemy]:
        """Every searcher, including this one, by id: the squad's stable order."""
        return sorted(
            (
                cast("Enemy", other)
                for other in self.entity.roster
                if other.state_machine.current_state_name == EnemyState.SEARCH
            ),
            key=lambda other: other.id,
        )

    def _watcher_x(self) -> float | None:
        """The exit this searcher guards, if it is the squad's watcher.

        The last ranked searcher watches an exit once the squad has two, so one
        keeps sweeping while another holds the way out. Rank, not reservation,
        as everywhere else: nothing shared to snapshot.
        """
        exits = self.entity.exit_points
        ordered = self._ordered_searchers()
        if not exits or len(ordered) < 2 or ordered[-1] is not self.entity:
            return None
        nearest = min(exits, key=lambda point: abs(point[0] - self.entity.hitbox.centerx))[0]
        anchor = self._anchor_x()
        if anchor is not None and abs(nearest - anchor) > PerceptionSettings.SEARCH_RADIUS_PX:
            # Too far to be part of this search: better to sweep than to
            # abandon the area and cross the whole level.
            return None
        return nearest

    def _stalled_now(self) -> bool:
        """Whether this searcher should give up now (a hunt keeps everyone)."""
        if self._phase() is AlertPhase.EVASION:
            return False
        if self._watcher_x() is not None:
            return False  # holding an exit is a job, not a surplus searcher
        return self.point_index >= AI.MAX_SEARCHERS

    def _pick_point(self) -> float | None:
        """The next place to check: likeliest belief, then a hiding spot.

        Reachability is asked of the platform graph, so a searcher never heads
        for a cell it cannot get to. Every chosen cell is marked as searched in
        the shared belief, which is what turns a squad's orbit into a sweep.
        """
        watched = self._watcher_x()
        if watched is not None:
            return watched
        belief = self.entity.belief_map
        if belief is not None:
            for key in belief.top_cells(8):
                x, y = belief.center_of(key)
                if self._reachable(x, y):
                    belief.mark_searched(key)
                    return x
        anchor = self._anchor_x()
        if anchor is not None:
            for zone in self.entity.hide_zones:
                if abs(zone.centerx - anchor) > PerceptionSettings.SEARCH_RADIUS_PX:
                    continue
                if not self._reachable(zone.centerx, zone.centery):
                    continue
                if belief is not None:
                    belief.mark_searched_at(zone.centerx, zone.centery)
                return zone.centerx
        return None

    def _reachable(self, x: float, y: float) -> bool:
        """Whether the terrain graph connects this searcher to (x, y)."""
        graph = self.entity.platform_graph
        if graph is None:
            return True
        route = graph.route(
            (self.entity.hitbox.centerx, self.entity.hitbox.bottom),
            (x, y),
            self.entity.jump_range(),
            self.entity.jump_apex(),
            AI.MAX_LEDGE_DROP_PX,
        )
        return route is not None

    def _slot(self) -> int | None:
        """This searcher's place among the squad, or None when it is alone.

        A rank rather than a reservation: the roster and the ids are stable, so
        two searchers compute different slots every tick without any shared
        state to snapshot. It is not a full claim system -- a searcher that
        leaves frees its slot for the next rank -- but it stops the whole squad
        from converging on one point.
        """
        searchers = [
            other
            for other in self.entity.roster
            if other.state_machine.current_state_name == EnemyState.SEARCH
        ]
        if len(searchers) <= 1:
            return None
        ordered = sorted(searchers, key=lambda other: other.id)
        return next((index for index, other in enumerate(ordered) if other is self.entity), 0)

    def _anchor_x(self) -> float | None:
        """What the sweep is centred on: the remembered player, else a stimulus.

        A corpse or a shout is a lead even when the player was never seen, and
        it is investigated without pretending it was the player's position.
        """
        perception = self.entity.perception
        if perception.has_last_known:
            return perception.last_known_x
        stimulus = best_stimulus(perception.stimuli, PerceptionSettings.INVESTIGABLE_STIMULI)
        return None if stimulus is None else stimulus.x

    def _target_x(self) -> float:
        direction = self.entity.perception.last_known_dir
        offsets = PerceptionSettings.SEARCH_OFFSETS_PX
        if direction < 0.0:
            offsets = (offsets[0], -offsets[1], -offsets[2])
        slot = self._slot()
        index = self.point_index if slot is None else slot
        anchor = self._anchor_x() or 0.0
        return anchor + offsets[index % len(offsets)]

    def update(self, delta_time: float) -> str | None:
        entity = self.entity
        if _alerted(entity):
            return EnemyState.CHASE
        current_phase = self._phase_name()
        if current_phase != self.phase_at_enter:
            # The zone changed rung mid-search: keep the elapsed proportion by
            # rescaling what is left to the new phase's pace.
            old = self._phase_factor(self.phase_at_enter)
            self.timer *= self._phase_factor(current_phase) / old
            self.phase_at_enter = current_phase
        self.stalled = self._stalled_now()
        # A watcher has a job even without a lead to sweep from.
        if self.stalled or (self._anchor_x() is None and self._watcher_x() is None):
            return EnemyState.PATROL
        self.timer -= delta_time
        if self.timer <= 0.0:
            return EnemyState.PATROL
        target_x = self.search_target_x
        if target_x is None:
            # The belief was refused (nothing reachable) or is empty: fall back
            # to the plain sweep around the anchor instead of chasing it anyway.
            target_x = self._target_x()
        offset = target_x - entity.hitbox.centerx
        if abs(offset) <= AI.CHASE_STOP_DISTANCE_PX:
            entity.move_axis = 0.0
            watched = self._watcher_x()
            if watched is not None:
                # A watcher holds its post and looks either side of it.
                side = (
                    PerceptionSettings.SUSPICION_SCAN_RANGE_PX
                    if self.point_index % 2
                    else -PerceptionSettings.SUSPICION_SCAN_RANGE_PX
                )
                entity.face_towards(watched + side)
            else:
                entity.face_towards(target_x)
            # Reached this point: look around from the next one.
            self.point_index += 1
            self.search_target_x = self._pick_point()
            return None
        self.direction = 1.0 if offset > 0.0 else -1.0
        entity.move_axis = self.direction
        # Reversing at a ledge keeps the search on its side of the gap: chasing
        # a remembered position into the void is not a search, it is a fall.
        if entity.is_at_ledge():
            self.direction *= -1.0
            entity.move_axis = self.direction
        entity.facing_right = self.direction > 0.0
        entity.apply_horizontal_movement(delta_time)
        return None

    def exit(self, next_state: str | None = None) -> None:
        self.entity.move_axis = 0.0


class EnemyAmbushState(State["Enemy"]):
    """Lie in wait, then commit the moment the player is close enough.

    No chase and no patrol while waiting: the point of an ambusher is that it is
    where you did not look. It still gives up after a while so a level cannot
    stall on one enemy that never got triggered.
    """

    snapshot_fields = ("timer",)

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        self.timer = AI.AMBUSH_DURATION_S
        self.entity.move_axis = 0.0
        self.entity.speed = self.entity.patrol_speed

    def update(self, delta_time: float) -> str | None:
        entity = self.entity
        if _alerted(entity):
            return EnemyState.CHASE
        if _suspecting(entity):
            return EnemyState.SUSPICIOUS
        player = entity.player
        if player is not None:
            offset = player.hitbox.centerx - entity.hitbox.centerx
            # Facing away is the best moment to strike, and the one a waiting
            # enemy can read without a full concealment system: a player looking
            # the other way is a player not looking here.
            facing_away = (player.facing_right and offset > 0.0) or (
                not player.facing_right and offset < 0.0
            )
            if abs(offset) <= AI.AMBUSH_RANGE_PX and (
                facing_away or abs(offset) <= AI.AMBUSH_RANGE_PX * 0.5
            ):
                return EnemyState.CHASE
        self.timer -= delta_time
        if self.timer <= 0.0:
            return EnemyState.PATROL
        return None


class EnemyFleeState(State["Enemy"]):
    """Run from the player for a short while once badly hurt, then re-engage."""

    snapshot_fields = ("timer", "direction")

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        self.timer = AI.FLEE_DURATION_S
        player = self.entity.player
        self.direction = (
            1.0 if player is None or player.hitbox.centerx > self.entity.hitbox.centerx else -1.0
        )
        self.entity.speed = self.entity.chase_speed

    def update(self, delta_time: float) -> str | None:
        entity = self.entity
        self.timer -= delta_time
        if self.timer <= 0.0:
            return EnemyState.IDLE
        player = entity.player
        if player is not None:
            self.direction = 1.0 if player.hitbox.centerx > entity.hitbox.centerx else -1.0
            self.direction *= -1.0
            entity.facing_right = self.direction > 0.0
        # A cornered enemy stops at the edge: running into the void is not
        # fleeing, and the player would just get the kill for free.
        if entity.is_at_ledge():
            entity.move_axis = 0.0
            return None
        entity.move_axis = self.direction
        entity.apply_horizontal_movement(delta_time)
        return None

    def exit(self, next_state: str | None = None) -> None:
        self.entity.move_axis = 0.0


class EnemyAttackState(State["Enemy"]):
    """Attack state: the enemy performs its attack, and chains what connects."""

    snapshot_fields = ("chain_left",)

    def __init__(self, entity: Enemy, tags: list[str] | None = None):
        """Initialize the EnemyAttackState instance."""
        super().__init__(entity, tags or ["attack", "busy"])
        self.chain_left = 0

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        """Enter the state, face the player, and start the chosen attack.

        ``move`` is the chase's choice; without one, the type's ``attack_name``.
        """
        self.chain_left = CombatBrain.MAX_CHAIN
        self.entity.face_player()
        name = str(kwargs["move"]) if "move" in kwargs else self.entity.attack_name
        if name is not None and self.entity.combat.start_attack(move_id(name)):
            self.entity.remember_move(name)
            self.entity.boss_start_attack()

    def _try_chain(self) -> None:
        """Follow a connecting attack with another the frame data allows.

        The combat layer already knows when a link is open (recovery, or active
        after a hit); the AI only has to ask. Bounded by ``chain_left`` so a
        forgiving cancel window cannot become an infinite string.
        """
        if self.chain_left <= 0:
            return
        combat = self.entity.combat
        state = combat.state
        if not isinstance(state, AttackStateMachine):
            return  # a null combat has nothing to chain
        current = state.attack_name
        # An authored string wins when the frame data allows its next link.
        # The position is read from the current move, so a chain of three or
        # more is followed link by link without any extra state.
        for chain in self.entity.chains:
            if current is None or current not in chain:
                continue
            position = chain.index(current)
            if position + 1 >= len(chain) or not state.can_cancel_into(
                move_id(chain[position + 1])
            ):
                return
            if combat.start_attack(move_id(chain[position + 1])):
                self.entity.remember_move(chain[position + 1])
                self.chain_left -= 1
            return
        candidates = [
            move
            for move in self.entity.moves
            if move.name != current and state.can_cancel_into(move_id(move.name))
        ]
        if not candidates:
            return
        name = self.entity.plan_chain(candidates)
        if name is not None and combat.start_attack(move_id(name)):
            self.entity.remember_move(name)
            self.chain_left -= 1

    def update(self, delta_time: float) -> str | None:
        """Update the state and return to idle when the attack finishes.

        A boss leaves a punish window behind: the recovery is the player's
        reward for reading the pattern, and it is data, not a lucky pause.
        """
        if not self.entity.combat.is_attacking:
            if self.entity.boss_config is not None:
                # The mind owns the policy and the timer; the body reports.
                self.entity.boss_start_recover()
            return EnemyState.IDLE
        self._try_chain()
        return None


class EnemyChargeState(State["Enemy"]):
    """Charge state: the enemy is charging an attack."""

    def __init__(self, entity: Enemy, tags: list[str] | None = None):
        """Initialize the EnemyChargeState instance."""
        super().__init__(entity, tags or ["charge", "busy"])

    def update(self, delta_time: float) -> str | None:
        """Update the state and transition to attack when charge is released."""
        if not self.entity.combat.charging.is_charging:
            if self.entity.combat.is_attacking:
                return EnemyState.ATTACK
            else:
                return EnemyState.IDLE
        return None


class EnemyHurtState(HurtState["Enemy"]):
    """Hurt reaction: return to idle when the hurt timer clears.

    Shares the generic :class:`HurtState` logic, the slide of the push
    included; the push itself was applied by ``ReactionComponent``.
    """

    def __init__(self, entity: Enemy):
        super().__init__(entity, exit_resolver=lambda: EnemyState.IDLE, tags=[])

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        """A blow is a stimulus: go straight to alert, toward where it came from.

        The hurter is not passed down here, so the direction is read from the
        push the reaction applied -- the enemy was thrown *away* from the blow,
        so the attacker is on the other side. This is a heuristic, and it is
        honest about being one: it aims a search, it does not reveal a position.
        """
        super().enter(previous, **kwargs)
        self.entity.render_hints.pop_bark("bark.hurt", Bark.DURATION_S)
        # A hurt ally is a sound the squad reacts to: not a shared position,
        # just a reason to look toward where the shout came from.
        self.entity.announce(1.0, "ally_hurt", priority=2)
        perception = self.entity.perception
        perception.awareness = 1.0
        perception.phase = Phase.ALERT
        perception.caution_timer = PerceptionSettings.CAUTION_DURATION_S
        source_x = self.entity.last_hit_from_x
        if source_x != 0.0:
            # Exact: the target was told where the blow came from when it was
            # applied, so the search heads at the attacker, not at a guess.
            perception.last_known_x = source_x
            perception.last_known_dir = 1.0 if source_x >= self.entity.hitbox.centerx else -1.0
        else:
            # Fallback for damage without a source: the push went away from the
            # blow, so the attacker is on the other side.
            push = self.entity.velocity
            if push.x == 0.0:
                return
            away = 1.0 if push.x > 0.0 else -1.0
            perception.last_known_x = self.entity.hitbox.centerx - away * 120.0
            perception.last_known_dir = -away
        perception.last_known_y = self.entity.hitbox.centery
        perception.has_last_known = True
        perception.memory_confidence = 1.0


class EnemyKnockbackState(KnockbackState["Enemy"]):
    """Knockback reaction: return to hurt/idle when the enemy stops sliding."""

    def __init__(self, entity: Enemy):
        super().__init__(
            entity,
            exit_resolver=self._resolve_exit,
            tags=["knockback", "busy"],
            on_enter=self._clear_steering,
        )

    def _clear_steering(self, **kwargs: object) -> None:
        """Drop the stale chase axis so corpses don't steer their own flight."""
        self.entity.move_axis = 0.0

    def _resolve_exit(self) -> str:
        """A launch ends on the ground: the enemy lies there before it gets up."""
        return EnemyState.DOWNED


class EnemyStaggerState(StaggerState["Enemy"]):
    """Stagger reaction: return to idle when the stagger timer clears."""

    def __init__(self, entity: Enemy):
        super().__init__(entity, exit_resolver=lambda: EnemyState.IDLE, tags=[])


class EnemyDownedState(State["Enemy"]):
    """Knocked off its feet: lying on the ground, open to the stab, until it gets up."""

    def __init__(self, entity: Enemy):
        super().__init__(entity, tags=["downed", "busy"])

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        self.entity.move_axis = 0.0
        self.entity.combat.reset_hurt_state()
        self.entity.stagger_timer = CombatSettings.DOWNED_DURATION

    def update(self, delta_time: float) -> str | None:
        apply_reaction_drag(self.entity, delta_time)
        if self.entity.stagger_timer <= 0:
            return EnemyState.IDLE
        return None


class EnemyDoomedState(State["Enemy"]):
    """Brought to nothing: frozen, waiting for the death blow, and dead without it."""

    def __init__(self, entity: Enemy):
        super().__init__(entity, tags=["doomed", "busy"])

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        self.entity.move_axis = 0.0
        self.entity.stagger_timer = number_arg(kwargs, "duration", 0.0)

    def update(self, delta_time: float) -> str | None:
        apply_reaction_drag(self.entity, delta_time)
        if self.entity.stagger_timer <= 0:
            self.entity.health = 0.0
        return None


class EnemyDizzyState(State["Enemy"]):
    """Stunned by a full stun gauge: helpless, and open to a throw, until the timer clears."""

    def __init__(self, entity: Enemy):
        super().__init__(entity, tags=["dizzy", "busy"])

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        self.entity.move_axis = 0.0
        duration = number_arg(kwargs, "duration", 0.0)
        if duration > 0:
            self.entity.stagger_timer = duration

    def update(self, delta_time: float) -> str | None:
        apply_reaction_drag(self.entity, delta_time)
        if self.entity.stagger_timer <= 0:
            return EnemyState.IDLE
        return None
