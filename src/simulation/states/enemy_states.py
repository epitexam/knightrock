"""State machine states for enemies (AI)."""

from enum import StrEnum
from typing import TYPE_CHECKING, cast

from src.shared.state_names import StateName
from src.simulation.boss.state import BossAction
from src.simulation.combat.attack_state import AttackStateMachine
from src.simulation.combat.frame_data import move_id
from src.simulation.perception.alerts import AlertPhase
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import best_stimulus
from src.simulation.physics.platform_graph import Step
from src.simulation.settings import AI, Bark, CombatBrain
from src.simulation.settings import Combat as CombatSettings
from src.simulation.settings import Perception as PerceptionSettings
from src.simulation.states.chase_navigation import Travel, approach_offset, route_to, stop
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
        entity = self.entity
        if entity.navigation.tick(entity, delta_time):
            return None
        entity.move_axis = self.direction
        travel = entity.navigation.steer(entity)
        if travel == Travel.BLOCKED:
            stop(entity)
            entity.patrol_direction = self.direction
            return EnemyState.LEDGE
        if travel == Travel.WAIT:
            stop(entity)
            return None
        if travel == Travel.CROSSING:
            return None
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
        "planned_move",
        "plan_timer",
        "support_timer",
        "ledge_wait_timer",
    )

    def __init__(self, entity: Enemy, tags: list[str] | None = None) -> None:
        super().__init__(entity, tags or [])
        self.support_timer = 0.0
        self.ledge_wait_timer = 0.0
        self.planned_move = ""
        self.plan_timer = 0.0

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
        self.ledge_wait_timer = 0.0
        self.entity.navigation.route_timer = 0.0
        self.planned_move = self.entity.plan_move() or ""
        self.plan_timer = AI.THINK_INTERVAL_S

    def _planned_reach(self, delta_time: float) -> float:
        reach = self.entity.move_range(self.planned_move or None)
        self.plan_timer -= delta_time
        if self.plan_timer <= 0.0:
            self.plan_timer = AI.THINK_INTERVAL_S
            if not self.entity.is_player_in_range(reach):
                self.planned_move = self.entity.plan_move() or ""
                reach = self.entity.move_range(self.planned_move or None)
        return reach

    def update(self, delta_time: float) -> str | tuple[str, dict[str, object]] | None:
        """Close in for the chosen attack and throw it once in range and a slot is free.

        In range with every slot taken, the enemy holds where it is, facing
        the player, and throws the attack the moment another enemy is done.
        """
        if self.entity.player is None:
            return EnemyState.IDLE
        if self._should_flee():
            return EnemyState.FLEE
        if not self.entity.perception.visible:
            return EnemyState.SEARCH
        if self.entity.navigation.tick(self.entity, delta_time):
            return None
        self._support_step(delta_time)
        reach = self._planned_reach(delta_time)
        # Respecting the player's swing means not walking into it, so the wait
        # branch and the attack branch are both closed while it backs off.
        respecting = self.entity.thought == "respect"
        if not respecting and self._wait_for_slot(reach, delta_time):
            return None

        if not self._steer(reach):
            return None

        return self._advance(delta_time, reach, self.entity.player.hitbox.midbottom)

    def _advance(
        self, delta_time: float, reach: float, goal: tuple[float, float]
    ) -> str | tuple[str, dict[str, object]] | None:
        entity = self.entity
        if entity.navigation.flight_ticks:
            return None
        ahead = self._player_ahead(goal[0])
        if entity.is_at_ledge() and (not ahead or entity.is_player_in_range(reach)):
            return self._at_unreachable_ledge(delta_time, reach)
        travel = entity.navigation.steer(entity, goal if ahead else None)
        if travel == Travel.BLOCKED:
            return self._at_unreachable_ledge(delta_time, reach)
        if travel == Travel.WAIT:
            stop(entity)
            return None
        self.ledge_wait_timer = 0.0
        if travel == Travel.CROSSING:
            return None
        entity.navigation.turned = 0.0
        entity.apply_horizontal_movement(delta_time)

        if entity.thought != "respect" and entity.is_player_in_range(reach):
            return self._attack_if_ready()
        return None

    def _attack_if_ready(self) -> tuple[str, dict[str, object]] | None:
        move = self.entity.ready_move(self.planned_move)
        return (EnemyState.ATTACK, {"move": move}) if move else None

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

    def _steer(self, reach: float) -> bool:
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
            band is not None
            and entity.role not in ("rusher", "swarm")
            and abs(offset) < min(band[0], reach - AI.CHASE_STOP_DISTANCE_PX)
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
        # Before the first think there is no ring point, so the side is a seed.
        to_desired = approach_offset(entity, player_x)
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
        entity = self.entity
        direction = entity.move_axis
        stop(entity)
        if entity.thought == "respect":
            return None
        if entity.player is not None and entity.is_player_in_range(reach):
            return self._attack_if_ready()
        if entity.navigation.turned == direction:
            return None
        if entity.platform_graph is None:
            self.ledge_wait_timer += delta_time
            if self.ledge_wait_timer < AI.LEDGE_WAIT_S:
                return None
        entity.navigation.turned = direction
        entity.patrol_direction = 1 if direction > 0 else -1
        return EnemyState.LEDGE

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
        if entity.thought == "hop" and entity.navigation.hop(entity):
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
        "last_x",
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
        self.last_x = entity.hitbox.centerx
        self.scan_timer = 0.0
        self.renewed = False

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        entity = self.entity
        self.timer = entity.suspicion_duration
        self.approached_px = 0.0
        self.last_x = entity.hitbox.centerx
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
        entity = self.entity
        self.approached_px += abs(entity.hitbox.centerx - self.last_x)
        self.last_x = entity.hitbox.centerx
        if entity.navigation.tick(entity, delta_time):
            return
        offset = self.target_x - entity.hitbox.centerx
        remaining = PerceptionSettings.SUSPICION_APPROACH_PX - self.approached_px
        if abs(offset) <= AI.CHASE_STOP_DISTANCE_PX or remaining <= 0.0:
            stop(entity)
            self._scan(delta_time)
            return
        entity.move_axis = 1.0 if offset > 0.0 else -1.0
        travel = entity.navigation.steer(entity, (self.target_x, self.target_y), limit=remaining)
        if travel == Travel.WALK:
            entity.apply_horizontal_movement(delta_time)
            if delta_time > 0 and abs(entity.velocity.x) * delta_time > remaining:
                entity.velocity.x = entity.move_axis * remaining / delta_time
        elif travel != Travel.CROSSING:
            stop(entity)
            self._scan(delta_time)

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
    """Sweep from a fixed clue until the encounter's search budget runs out."""

    snapshot_fields = (
        "timer",
        "direction",
        "point_index",
        "stalled",
        "search_target_x",
        "search_target_y",
        "phase_at_enter",
        "anchor_x",
        "anchor_y",
        "sweep_sign",
        "hide_cursor",
        "watching",
        "fallback_x",
        "sweep_distance",
    )

    def enter(self, previous: str | None = None, **kwargs: object) -> None:
        entity = self.entity
        entity.speed = entity.patrol_speed
        entity.navigation.route_timer = 0.0
        self.phase_at_enter = self._phase_name()
        self.timer = entity.search_duration * self._phase_factor(self.phase_at_enter)
        self.direction = float(entity.patrol_direction)
        perception = entity.perception
        self.anchor_x: float | None = None
        self.anchor_y = entity.hitbox.centery
        if perception.has_last_known:
            self.anchor_x, self.anchor_y = perception.last_known_x, perception.last_known_y
        elif stimulus := best_stimulus(perception.stimuli, PerceptionSettings.INVESTIGABLE_STIMULI):
            self.anchor_x, self.anchor_y = stimulus.x, stimulus.y
        self.sweep_sign = -1.0 if perception.last_known_dir < 0 else 1.0
        self.point_index = 0
        self.hide_cursor = 0
        self.sweep_distance = 0.0
        self.fallback_x: float | None = None
        self.watching = False
        self.stalled = self._stalled_now()
        self._pick_point()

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

    def _watcher(self) -> tuple[float, float] | None:
        exits = self.entity.exit_points
        if not exits:
            return None
        ordered = self._ordered_searchers()
        if len(ordered) < 2 or ordered[-1] is not self.entity:
            return None
        nearest = min(exits, key=lambda point: abs(point[0] - self.entity.hitbox.centerx))
        return nearest if self._in_radius(nearest[0]) else None

    def _in_radius(self, x: float) -> bool:
        return (
            self.anchor_x is None or abs(x - self.anchor_x) <= PerceptionSettings.SEARCH_RADIUS_PX
        )

    def _slot(self) -> int | None:
        ordered = self._ordered_searchers()
        if len(ordered) <= 1:
            return None
        return next((i for i, other in enumerate(ordered) if other is self.entity), len(ordered))

    def _stalled_now(self) -> bool:
        if self._phase() is AlertPhase.EVASION or self._watcher() is not None:
            return False
        return (self._slot() or 0) >= AI.MAX_SEARCHERS

    def _available(self, x: float, y: float) -> bool:
        if not self._in_radius(x):
            return False
        for other in self._ordered_searchers():
            if other is self.entity:
                continue
            state = getattr(other.state_machine, "current_state", None)
            if (
                isinstance(state, EnemySearchState)
                and state.search_target_x == x
                and state.search_target_y == y
            ):
                return False
        return self.entity.platform_graph is None or route_to(self.entity, (x, y)) is not None

    def _pick_point(self) -> None:
        self._choose_destination()
        self.entity.render_hints.search_goal = (self._target_x(), self.search_target_y)

    def _choose_destination(self) -> None:
        self.search_target_x: float | None = None
        self.search_target_y = self.anchor_y
        self.fallback_x = None
        watched = self._watcher()
        self.watching = watched is not None
        if watched is not None:
            self.search_target_x, self.search_target_y = watched
            return
        belief = self.entity.belief_map
        if belief is not None and self.point_index < 2:
            for key in belief.top_cells(8):
                x, y = belief.center_of(key)
                if self._available(x, y):
                    self.search_target_x, self.search_target_y = x, y
                    return
        zones = self.entity.hide_zones
        while self.hide_cursor < len(zones):
            zone = zones[self.hide_cursor]
            self.hide_cursor += 1
            if self._available(zone.centerx, zone.centery):
                self.search_target_x, self.search_target_y = zone.center
                return

    def _target_x(self) -> float:
        if self.search_target_x is not None:
            return self.search_target_x
        if self.fallback_x is not None:
            return self.fallback_x
        anchor = self.anchor_x or 0.0
        slot = self._slot() or 0
        distance = min(
            PerceptionSettings.SEARCH_RADIUS_PX,
            self.sweep_distance + slot * PerceptionSettings.SEARCH_STRIDE_PX,
        )
        return anchor + (1 if slot % 2 == 0 else -1) * self.sweep_sign * distance

    def _at_destination(self, target_x: float) -> bool:
        entity = self.entity
        if not entity.on_surface["floor"]:
            return False
        if entity.platform_graph is None:
            return True
        route = route_to(entity, (target_x, self.search_target_y))
        return route is None or route[0].kind == Step.WALK

    def _arrive(self, target_x: float) -> None:
        entity = self.entity
        stop(entity)
        self.point_index += 1
        if self.watching and self._watcher() is not None:
            side = 1.0 if self.point_index % 2 == 0 else -1.0
            entity.face_towards(target_x + side * PerceptionSettings.SUSPICION_SCAN_RANGE_PX)
            return
        entity.face_towards(target_x)
        if self.search_target_x is not None and entity.belief_map is not None and not self.watching:
            entity.belief_map.mark_searched_at(target_x, self.search_target_y)
            probe = getattr(entity, "debug_probe", None)
            if probe is not None:
                probe.events.append(f"Visited {target_x:.1f}, {self.search_target_y:.1f}")
        if self.search_target_x is None:
            if abs(target_x - (self.anchor_x or 0.0)) >= PerceptionSettings.SEARCH_RADIUS_PX:
                self.sweep_sign *= -1
                self.sweep_distance = 0.0
            else:
                self.sweep_distance += PerceptionSettings.SEARCH_STRIDE_PX
        self._pick_point()

    def _divert(self) -> None:
        entity = self.entity
        stop(entity)
        self.watching = False
        self.search_target_x = None
        self.search_target_y = entity.hitbox.centery
        self.sweep_sign = -self.direction
        self.point_index += 1
        self.sweep_distance = PerceptionSettings.SEARCH_STRIDE_PX
        anchor = self.anchor_x or 0.0
        radius = PerceptionSettings.SEARCH_RADIUS_PX
        back = entity.hitbox.centerx + self.sweep_sign * self.sweep_distance
        self.fallback_x = max(anchor - radius, min(anchor + radius, back))
        entity.render_hints.search_goal = (self.fallback_x, self.search_target_y)

    def update(self, delta_time: float) -> str | None:
        entity = self.entity
        if _alerted(entity):
            return EnemyState.CHASE
        current_phase = self._phase_name()
        if current_phase != self.phase_at_enter:
            self.timer *= self._phase_factor(current_phase) / self._phase_factor(
                self.phase_at_enter
            )
            self.phase_at_enter = current_phase
        self.timer -= delta_time
        if entity.navigation.tick(entity, delta_time):
            return None
        self.stalled = self._stalled_now()
        if self.stalled or self.timer <= 0.0 or (self.anchor_x is None and not self.watching):
            return EnemyState.PATROL
        target_x = self._target_x()
        goal = (target_x, self.search_target_y)
        entity.render_hints.search_goal = goal
        offset = target_x - entity.hitbox.centerx
        if abs(offset) <= AI.CHASE_STOP_DISTANCE_PX and self._at_destination(target_x):
            self._arrive(target_x)
            return None
        self.direction = 1.0 if offset > 0.0 else -1.0
        entity.move_axis = self.direction
        limit = PerceptionSettings.SEARCH_RADIUS_PX + self.direction * (
            (self.anchor_x if self.anchor_x is not None else target_x) - entity.hitbox.centerx
        )
        travel = entity.navigation.steer(entity, goal, limit=limit)
        if travel == Travel.BLOCKED:
            self._divert()
        elif travel == Travel.WAIT:
            stop(entity)
        elif travel == Travel.WALK:
            entity.facing_right = entity.move_axis > 0
            entity.apply_horizontal_movement(delta_time)
        return None

    def exit(self, next_state: str | None = None) -> None:
        self.entity.move_axis = 0.0
        self.entity.render_hints.search_goal = None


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
        if entity.navigation.tick(entity, delta_time):
            return None
        if self.timer <= 0.0:
            return EnemyState.IDLE
        player = entity.player
        if player is not None:
            self.direction = 1.0 if player.hitbox.centerx > entity.hitbox.centerx else -1.0
            self.direction *= -1.0
            entity.facing_right = self.direction > 0.0
        entity.move_axis = self.direction
        travel = entity.navigation.steer(entity)
        if travel == Travel.WALK:
            entity.apply_horizontal_movement(delta_time)
        elif travel != Travel.CROSSING:
            stop(entity)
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
