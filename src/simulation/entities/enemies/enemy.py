"""Enemy entities configured by data with AI state machines and combat capabilities."""

import math
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol

import pygame
from pygame.math import Vector2
from pygame.sprite import Group

from src.shared.contracts import AssetPort, NullAssetPort
from src.simulation.ai.decision_inputs import SquadView, decision_inputs, observe_squad
from src.simulation.ai.director import CombatDirector
from src.simulation.ai.move_selection import best_move
from src.simulation.ai.positioning import choose_engagement_point
from src.simulation.ai.roles import RoleCoordinator
from src.simulation.ai.tactics import can_execute, rank_actions, role_available, role_for
from src.simulation.ai.thinker import choose_ranked
from src.simulation.animation.animator import AnimationSpec, Animator
from src.simulation.boss.mind import BossMind
from src.simulation.boss.state import BossAction, BossContext, BossMindState
from src.simulation.combat.attack_state import AttackStateMachine
from src.simulation.combat.combat_component import CombatComponent
from src.simulation.combat.combatant_protocol import Combatant, DamageResult
from src.simulation.combat.frame_data import (
    Height,
    MoveId,
    PhaseDefinition,
    PhaseState,
    move_id,
)
from src.simulation.combat.knockback import KnockbackConfig
from src.simulation.combat.matchup import (
    MoveTiming,
    can_interrupt,
    remaining_startup,
    timing_of,
)
from src.simulation.combat.refusal import Refusal
from src.simulation.entities.enemies import snapshot as enemy_snapshot
from src.simulation.entities.enemies.reach import attack_extent
from src.simulation.entities.enemies.schema import BossConfig, EnemyConfig, EnemyMove
from src.simulation.entities.entity import (
    Entity,
    EntitySnapshot,
)
from src.simulation.entities.id_factory import IdFactory
from src.simulation.perception.alerts import AlertBoard
from src.simulation.perception.awareness import Phase
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.geometry import eye_point
from src.simulation.perception.model import PerceptionState, best_stimulus
from src.simulation.physics import apply_velocity_friction
from src.simulation.physics.platform_graph import PlatformGraph
from src.simulation.physics.spatial_hash import SpatialHash
from src.simulation.settings import AI, Bark, GuardReaction, Locomotion, Tuning
from src.simulation.settings import Animation as AnimationSettings
from src.simulation.settings import Clash as ClashSettings
from src.simulation.settings import Combat as CombatSettings
from src.simulation.settings import Guard as GuardSettings
from src.simulation.settings import Perception as PerceptionSettings
from src.simulation.states.chase_navigation import Navigator
from src.simulation.states.enemy_states import (
    EnemyAmbushState,
    EnemyAttackState,
    EnemyChargeState,
    EnemyChaseState,
    EnemyDizzyState,
    EnemyDoomedState,
    EnemyDownedState,
    EnemyFleeState,
    EnemyHurtState,
    EnemyIdleState,
    EnemyKnockbackState,
    EnemyPatrolState,
    EnemySearchState,
    EnemyStaggerState,
    EnemyState,
    EnemySuspiciousState,
    EnemyTurnState,
)
from src.simulation.states.ledge_state import LedgeState
from src.simulation.states.state_machine import StateMachine

#: The states an enemy is free in: it turns to face the player and holds its guard.
#: States in which the boss mind must not spend its action: it is reacting.
_REACTION_STATES = frozenset(
    {
        EnemyState.HURT,
        EnemyState.KNOCKBACK,
        EnemyState.STAGGER,
        EnemyState.DIZZY,
        EnemyState.DOWNED,
        EnemyState.DOOMED,
    }
)

_FREE_STATES = (
    EnemyState.IDLE,
    EnemyState.PATROL,
    EnemyState.CHASE,
    EnemyState.TURN,
    EnemyState.LEDGE,
    EnemyState.AMBUSH,
    # It is investigating, not committing: guard up, as a wary person would.
    EnemyState.SUSPICIOUS,
)


class PlayerReference(Protocol):
    """Protocol for player reference to enable proper typing.

    This protocol defines the minimal interface that a player reference
    must provide for enemy AI to function correctly.
    """

    hitbox: pygame.FRect
    facing_right: bool
    combat: CombatComponent


class Enemy(Entity):
    """Enemy entity configured by data instead of per-enemy boilerplate.

    This class provides a data-driven approach to enemy creation, where all
    enemy parameters are defined in EnemyConfig dataclasses. This eliminates
    the need for individual enemy subclasses that only differ in their
    configuration.

    Attributes
    ----------
    config : EnemyConfig
        Data class holding enemy parameters.
    player : PlayerReference | None
        Reference to the player entity for AI targeting.
    chase_speed : float
        Movement speed when chasing the player.
    patrol_speed : float
        Movement speed while patrolling (slow cruise).
    vision_range : float
        Distance at which the enemy can detect the player.
    attack_range : float
        Distance required to initiate an attack.
    attack_name : str | None
        Name of the attack definition loaded into the combat component.
    idle_duration : float
        Time spent in the idle state before patrolling.
    passive_friction : float
        Friction applied when the enemy has no AI.
    patrol_direction : int
        1 for right, -1 for left.
    patrol_timer : float
        Time elapsed in current patrol direction.
    patrol_interval : float
        Time before changing patrol direction.
    pushable : bool
        Whether the enemy can be pushed by attacks.
    super_armor : bool
        Whether the enemy has super armor (ignores stagger).
    """

    config: EnemyConfig
    player: PlayerReference | None
    enemy_type: str | None
    chase_speed: float
    patrol_speed: float
    vision_range: float
    role: str
    preferred_range: tuple[float, float] | None
    aggression: float
    retreat_health: float
    behavior_flags: frozenset[str]
    stealth_takedown: bool
    think_weights: Mapping[str, float]
    chains: tuple[tuple[str, ...], ...]
    boss_config: BossConfig | None
    boss_phase: int
    #: Whether the arena entrance beat has played for this boss. Snapshot: a
    #: rewind into the entrance must not replay it twice.
    boss_introduced: bool
    recent_moves: tuple[str, ...]
    boss_action: str
    boss_action_timer: float
    boss_resume: str
    support_boost_timer: float
    perception: PerceptionState
    #: Up is positive, in radians. The perception's own aim, not the body's.
    gaze_pitch: float
    # The decision layer's state: plain scalars so a rollback restores it.
    thought: str
    think_timer: float
    think_pending: str
    think_reaction: float
    think_commit: float
    #: Seconds left before a dismissed doubt may be raised again.
    dismissed_timer: float
    #: How confident the type is: up on landed blows, down on blocked ones.
    pressure: float
    #: Short memory of the player's recent attack heights, and of its own
    #: moves that were blocked or parried -- both keep the AI from being farmed.
    last_heights: tuple[str, ...]
    blocked_moves: tuple[str, ...]
    #: Where the engagement ring says to stand; inf until the first think.
    tactical_x: float
    #: Where the team believes the player is; shared and owned by the level's
    #: perception system, restored through its snapshot. None outside a level.
    belief_map: BeliefMap | None = None
    #: The encounter's heat, shared with the level's perception system.
    alert_board: AlertBoard | None = None
    #: Pacing of the fight, shared with the level; it only moves the attack cap.
    attack_director: CombatDirector | None = None
    #: Static terrain graph, shared with the level; derived, never snapshotted.
    platform_graph: PlatformGraph | None = None
    #: Hazard bodies, wired by the level, so a drop can be refused over spikes.
    hazard_sprites: Iterable[pygame.sprite.Sprite] = ()
    death_border_bottom: float = 0.0
    #: Hiding places of the level: the first thing a search should check.
    hide_zones: tuple[pygame.FRect, ...] = ()
    #: Level exits, wired by the level: where a watcher should stand.
    exit_points: tuple[tuple[float, float], ...] = ()
    #: What a boss phase calls to bring a reserve in; the level wires it.
    summon_reserve: Callable[[], None] | None = None
    #: Exclusive squad roles, shared with the level when one is present.
    role_coordinator: RoleCoordinator | None = None
    vision_fov_deg: float
    vision_close_radius: float
    vision_occluded: bool
    hearing_range: float
    senses: frozenset[str]
    suspicion_duration: float
    search_duration: float
    attack_range: float
    attack_name: MoveId | None
    moves: tuple[EnemyMove, ...]
    idle_duration: float
    passive_friction: float
    patrol_direction: int
    patrol_timer: float
    patrol_interval: float
    pushable: bool
    super_armor: bool
    can_jump: bool
    jump_height: float
    jump_cooldown: float
    leap_speed_mult: float

    def __init__(
        self,
        pos: Sequence[float] | Vector2,
        groups: Group[pygame.sprite.Sprite] | Sequence[Group[pygame.sprite.Sprite]],
        collision_sprites: Group[pygame.sprite.Sprite],
        player_reference: PlayerReference | None,
        config: EnemyConfig,
        rng: random.Random | None = None,
        enemy_type: str | None = None,
        spatial_hash: SpatialHash | None = None,
        id_factory: IdFactory | None = None,
        tuning: Tuning | None = None,
        asset_port: AssetPort | None = None,
    ) -> None:
        """Initialize an enemy from its configuration.

        Parameters
        ----------
        pos : Sequence[float] | Vector2
            Starting top-left position.
        groups : Group | Sequence[Group]
            Sprite group(s) to add this enemy to.
        collision_sprites : Group
            Group of sprites that block movement.
        player_reference : PlayerReference | None
            Reference to the player entity.
        config : EnemyConfig
            Data class holding enemy parameters.
        rng : random.Random | None
            Optional random number generator instance for deterministic behaviors.
        enemy_type : str | None
            Registry name of this enemy (e.g. ``"goblin"``), shown in the
            debug label card. ``None`` when built without the factory.
        spatial_hash : SpatialHash | None
            Shared collision grid covering ``collision_sprites``; see
            :class:`~src.simulation.entities.entity.Entity`.
        """
        max_health = config.max_health if config.max_health is not None else config.health

        super().__init__(
            pos=pos,
            size=config.size,
            color=config.color,
            groups=groups,
            collision_sprites=collision_sprites,
            hitbox_inflate=config.hitbox_inflate,
            hurtbox_inflate=config.hurtbox_inflate,
            hurtbox_zones=config.hurtbox_zones,
            health=config.health,
            max_health=max_health,
            faction="enemy",
            spawn_pos=pos,
            attacks=config.attacks if config.attacks else None,
            hurt_duration=CombatSettings.HURT_DURATION,
            rng=rng,
            spatial_hash=spatial_hash,
            id_factory=id_factory,
            tuning=tuning,
        )

        self.config = config
        self.navigation = Navigator()
        self.player = player_reference
        self.enemy_type = enemy_type
        self.chase_speed = config.chase_speed
        self.patrol_speed = (
            config.patrol_speed
            if config.patrol_speed is not None
            else config.chase_speed * Locomotion.ENEMY_PATROL_SPEED_MULT
        )
        self.vision_range = config.vision_range
        self.role = config.role
        self.preferred_range = (
            None
            if config.preferred_range is None
            else (float(config.preferred_range[0]), float(config.preferred_range[1]))
        )
        self.aggression = config.aggression
        self.retreat_health = config.retreat_health
        self.behavior_flags = config.behavior_flags
        self.stealth_takedown = config.stealth_takedown
        self.think_weights = dict(config.think_weights)
        self.chains = tuple(tuple(chain) for chain in config.chains)
        self.boss_config = config.boss
        #: The decision rules of a boss, or None. Config-derived and stateless:
        #: the state it reasons over lives in the entity's own scalars.
        self.boss_mind = BossMind(config.boss) if config.boss is not None else None
        self.boss_phase = 0
        self.boss_introduced = False
        self.boss_enraged = False
        self.summon_timer = 0.0
        self.recent_moves = ()
        self.boss_action = BossAction.ENGAGE.value
        self.boss_action_timer = 0.0
        self.boss_resume = ""
        #: Seconds left of a speed boost from a nearby support type.
        self.support_boost_timer = 0.0
        self.perception = PerceptionState()
        self.gaze_pitch = 0.0
        self.thought = ""
        self.think_timer = 0.0
        self.think_pending = ""
        self.think_reaction = 0.0
        self.think_commit = 0.0
        self.dismissed_timer = 0.0
        self.pressure = 0.5
        self.last_heights = ()
        self.blocked_moves = ()
        self.tactical_x = math.inf
        self.vision_fov_deg = config.vision_fov_deg
        self.vision_close_radius = config.vision_close_radius
        self.vision_occluded = config.vision_occluded
        self.hearing_range = config.hearing_range
        self.senses = config.senses
        self.suspicion_duration = config.suspicion_duration
        self.search_duration = config.search_duration
        self.attack_range = config.attack_range
        self.attack_name = move_id(config.attack_name) if config.attack_name else None
        if config.moves:
            self.moves = tuple(config.moves)
        elif config.attack_name:
            self.moves = (EnemyMove(config.attack_name, config.attack_range),)
        else:
            self.moves = ()
        self.idle_duration = config.idle_duration
        self.passive_friction = config.passive_friction
        self.weight = config.weight

        self.speed = self.patrol_speed
        self.floor_control = CombatSettings.ENEMY_FLOOR_CONTROL
        self.air_control = CombatSettings.ENEMY_AIR_CONTROL

        if config.reverse is None:
            self.patrol_direction = 1 if self.rng.random() > 0.5 else -1
        else:
            # Authored, so deterministic: a property written on every placement
            # is a statement about that placement, and a coin would answer it
            # with noise half the time.
            self.patrol_direction = -1 if config.reverse else 1
        self.patrol_timer = 0.0
        self.patrol_interval = config.patrol_interval

        self.pushable = config.pushable
        self.super_armor = config.super_armor
        self.otg_guard_duration = CombatSettings.ENEMY_OTG_INVULN_DURATION
        # An enemy with no AI has no state to be stunned or doomed in: it has
        # no gauge, and a blow that kills it kills it.
        self.stun_max = config.stun_max if config.has_ai else None
        self.stun_duration = config.stun_duration
        self.doomable = config.has_ai
        # The guard: held high or low while the enemy is not attacking, and
        # dropped for a while once broken.
        self.guards = config.guards and config.has_ai
        self.guard: Height | None = None
        self.guard_timer = 0.0
        self.guard_broken_timer = 0.0
        #: Reading of the player's incoming swing: which attack was read and
        #: how much reaction time is left before the guard answers.
        self.guard_read = ""
        self.guard_reaction_timer = 0.0
        self.guard_answered = False
        # Blockable blows taken in a row, and how long the count still holds.
        self.hit_streak = 0
        self.streak_timer = 0.0
        # Seconds left to strike back after a blocked blow, and whether the
        # attack running is that counter -- thrown behind the guard.
        self.counter_timer = 0.0
        self.countering = False

        self.can_jump = config.can_jump
        self.jump_height = config.jump_height
        self.jump_cooldown = config.jump_cooldown
        self.leap_speed_mult = config.leap_speed_mult

        # Pivot group, then sub-group. The group is the faction the enemy
        # already belongs to; a type inside that group names a sub-group in its
        # own config, which is how "all enemies take it, except the slimes" is
        # said: one line in ``settings.PROFILES`` and ``"turn_profile"`` in that
        # type's config. Leaving it None means the group, which for enemies is
        # off -- an enemy pivoting on the spot would advertise its own turn to
        # the player.
        self.turn_profile = config.turn_profile or "enemy"
        self.apply_turn_profile()

        if config.animations:
            specs = {
                name: AnimationSpec(name, directory, AnimationSettings.FRAME_DURATION, loop=True)
                for name, directory in config.animations.items()
            }
            self.animator = Animator(
                asset_port if asset_port is not None else NullAssetPort(),
                specs,
                default=next(iter(specs)),
            )

        if self.player is not None:
            self.facing_right = self.player.hitbox.centerx > self.hitbox.centerx
        else:
            self.facing_right = True

        if config.has_ai:
            self._setup_state_machine()

    def _setup_state_machine(self) -> None:
        """Create the shared melee enemy state machine."""
        self.state_machine = StateMachine(self)
        self.state_machine.add_state(EnemyState.IDLE, EnemyIdleState(self))
        self.state_machine.add_state(EnemyState.PATROL, EnemyPatrolState(self))
        self.state_machine.add_state(EnemyState.SUSPICIOUS, EnemySuspiciousState(self))
        self.state_machine.add_state(EnemyState.SEARCH, EnemySearchState(self))
        self.state_machine.add_state(EnemyState.AMBUSH, EnemyAmbushState(self))
        self.state_machine.add_state(EnemyState.FLEE, EnemyFleeState(self))
        self.state_machine.add_state(EnemyState.CHASE, EnemyChaseState(self))
        self.state_machine.add_state(EnemyState.TURN, EnemyTurnState(self))
        self.state_machine.add_state(EnemyState.ATTACK, EnemyAttackState(self))
        self.state_machine.add_state(EnemyState.CHARGE, EnemyChargeState(self))
        self.state_machine.add_state(EnemyState.HURT, EnemyHurtState(self))
        self.state_machine.add_state(EnemyState.KNOCKBACK, EnemyKnockbackState(self))
        self.state_machine.add_state(EnemyState.STAGGER, EnemyStaggerState(self))
        self.state_machine.add_state(EnemyState.DIZZY, EnemyDizzyState(self))
        self.state_machine.add_state(EnemyState.DOWNED, EnemyDownedState(self))
        self.state_machine.add_state(EnemyState.DOOMED, EnemyDoomedState(self))
        self.state_machine.add_state(
            EnemyState.LEDGE, LedgeState(self, exit_resolver=lambda: EnemyState.IDLE)
        )
        self.state_machine.set_initial_state(EnemyState.IDLE)
        self._setup_interrupts()

    def _setup_interrupts(self) -> None:
        """Register enemy-specific state machine interrupts."""
        super()._setup_interrupts()

    def face_player(self) -> None:
        """Orient the enemy toward the player if player exists."""
        if self.player is None or self.is_dead:
            return
        self.face_towards(self.player.hitbox.centerx)

    def turn_around(self) -> None:
        """Face away, keeping the patrol leg in sync with the new facing."""
        super().turn_around()
        self.patrol_direction *= -1

    def low_obstacle_ahead(self) -> bool:
        return self._environment.low_obstacle_ahead()

    def jump_apex(self) -> float:
        """Reachable height above the feet for the configured hop."""
        if not self.can_jump or self.jump_height <= 0.0 or self.normal_gravity <= 0.0:
            return 0.0
        return self.jump_height * self.jump_height / (2.0 * self.normal_gravity)

    def leap_air_time(self) -> float:
        """Flight seconds of the configured leap back to takeoff height."""
        if not self.can_jump or self.jump_height <= 0.0 or self.normal_gravity <= 0.0:
            return 0.0
        rise_time = self.jump_height / self.normal_gravity
        if self.fall_gravity <= 0.0:
            return rise_time
        return float(rise_time + (2.0 * self.jump_apex() / self.fall_gravity) ** 0.5)

    def jump_range(self) -> float:
        """Estimate sprint reach for the graph. The navigator tests the actual flight."""
        if not self.can_jump or self.jump_height <= 0.0 or self.normal_gravity <= 0.0:
            return 0.0
        return float(
            max(self.speed, self.chase_speed) * self.leap_speed_mult * self.leap_air_time()
        )

    def _animation_name(self) -> str | None:
        """Map the current EnemyState to the config-provided animation."""
        if not self.config.animations:
            return None
        name = str(self.state_machine.current_state_name)
        return name if name in self.config.animations else None

    def _pre_update(self, delta_time: float) -> None:
        """Update facing direction before combat updates."""
        self._tick_boss(delta_time)
        self.dismissed_timer = max(0.0, self.dismissed_timer - delta_time)
        self._update_gaze(delta_time)
        self._think(delta_time)
        self.support_boost_timer = max(0.0, self.support_boost_timer - delta_time)
        # A cone only means something if it points where the enemy is looking.
        # Turning toward the player on every free tick made a 360-degree
        # detector out of any cone; now the face follows certainty instead.
        if (
            self.config.has_ai
            and self.player is not None
            and self.perception.visible
            and self.perception.phase is Phase.ALERT
            and self.state_machine.current_state_name != EnemyState.LEDGE
            and self.state_machine.current_state_name in _FREE_STATES
        ):
            self.face_player()
        self._tick_guard(delta_time)
        self._tick_counter(delta_time)

    def _update_gaze(self, delta_time: float) -> None:
        """Turn the perception's aim toward what it is curious or sure about.

        Up is positive. With nothing to look at the gaze returns level, and it
        turns at a bounded rate, so a guard coming down from a ledge does not
        snap. The pitch is clamped: it looks up or down, it does not become a
        lighthouse.
        """
        perception = self.perception
        target: tuple[float, float] | None = None
        if perception.has_last_known:
            target = (perception.last_known_x, perception.last_known_y)
        else:
            stimulus = best_stimulus(perception.stimuli)
            if stimulus is not None:
                target = (stimulus.x, stimulus.y)
        desired = 0.0
        if target is not None:
            eye = eye_point(self.hitbox)
            horizontal = max(1.0, abs(target[0] - self.hitbox.centerx))
            desired = math.atan2(-(target[1] - eye[1]), horizontal)
            limit = math.radians(PerceptionSettings.GAZE_MAX_PITCH_DEG)
            desired = max(-limit, min(limit, desired))
        step = math.radians(PerceptionSettings.GAZE_TURN_RATE_DEG_PER_S) * delta_time
        self.gaze_pitch += max(-step, min(step, desired - self.gaze_pitch))

    def allies(self) -> Iterable[Enemy]:
        for other in self.roster:
            if (
                isinstance(other, Enemy)
                and other is not self
                and other.player is self.player
                and other.config.has_ai
                and not other.is_dead
            ):
                yield other

    def _think_inputs(self) -> dict[str, float]:
        return decision_inputs(self, observe_squad(self.hitbox.centerx, self.allies()))

    def _cancel_thought(self) -> None:
        self._release_roles_except(None)
        self.thought = self.think_pending = ""
        self.think_timer = self.think_commit = self.think_reaction = 0.0
        self.tactical_x = math.inf
        self.render_hints.ai_scores = ()

    def _think(self, delta_time: float) -> None:
        self.think_commit = max(0.0, self.think_commit - delta_time)
        if (
            not self.config.has_ai
            or self.is_dead
            or self.player is None
            or not self.perception.visible
        ):
            self._suspend_tactics()
            return
        if self.thought and not can_execute(self, self.thought):
            self.thought = ""
            self.think_commit = self.think_timer = 0.0
            self._release_roles_except(role_for(self.role, self.think_pending))
        if self.think_reaction > 0.0:
            self.think_reaction = max(0.0, self.think_reaction - delta_time)
            if self.think_reaction == 0.0 and self.think_pending:
                self._commit_thought()
            return
        self.think_timer -= delta_time
        if self.think_timer > 0.0:
            return
        self.think_timer = AI.THINK_INTERVAL_S
        squad = observe_squad(self.hitbox.centerx, self.allies())
        if self.think_commit <= 0.0:
            self._consider_actions(squad)
        self.tactical_x = self._engagement_point(squad)

    def _suspend_tactics(self) -> None:
        if not (self.thought or self.think_pending or math.isfinite(self.tactical_x)):
            return
        if self.player is None and self.think_commit and not self.think_pending:
            self._release_roles_except(None)
            return
        self._cancel_thought()

    def _commit_thought(self) -> None:
        action = self.think_pending
        role = role_for(self.role, action)
        if not can_execute(self, action) or (role and not self._claim_role(role)):
            self._cancel_thought()
            return
        if self.debug_probe is not None:
            self.debug_probe.events.append("commit " + action)
        self.thought = action
        self.think_pending = ""
        self.think_commit = AI.THINK_COMMIT_S

    def _consider_actions(self, squad: SquadView) -> None:
        scores = rank_actions(self, squad)
        self.render_hints.ai_scores = scores[:3]
        current = self.thought if any(name == self.thought for name, _ in scores) else ""
        choice = choose_ranked(scores, current, AI.THINK_HYSTERESIS)
        wanted = role_for(self.role, choice)
        if wanted is not None and not self._claim_role(wanted):
            self._cancel_thought()
            return
        self._release_roles_except(wanted)
        if choice == self.thought:
            return
        if not choice or role_for(self.role, self.thought) is not None:
            self.thought = ""
        if choice:
            self.think_pending = choice
            self.think_reaction = AI.THINK_REACTION_S
            said = {
                "flank": "bark.flank",
                "respect": "bark.respect",
                "punish": "bark.punish",
            }.get(choice)
            if said:
                self.render_hints.pop_bark(said, Bark.DURATION_S)

    def _claim_role(self, role: str) -> bool:
        if self.role_coordinator is None:
            return role_available(self, role)
        return self.role_coordinator.claim(role, self.id)

    def _release_role(self, role: str) -> None:
        """Give one role back when the thought leaves it."""
        coordinator = self.role_coordinator
        if coordinator is not None:
            coordinator.release_role(role, self.id)

    def _release_roles_except(self, wanted: str | None) -> None:
        """Drop every coordinated role the current thought does not use."""
        for role in ("flank", "blocker", "ranged"):
            if role != wanted:
                self._release_role(role)

    def _engagement_point(self, squad: SquadView) -> float:
        """The spot on the ring this fighter should head for."""
        player = self.player
        if player is None:
            return self.hitbox.centerx
        return choose_engagement_point(
            player.hitbox.centerx,
            self.hitbox.centerx,
            player.facing_right,
            squad.destinations,
            AI.ENGAGEMENT_OFFSET_PX,
            flank=(self.think_pending or self.thought) == "flank",
        )

    def boss_state(self) -> BossMindState:
        """The mind's state, rebuilt from the entity's own scalars."""
        return BossMindState(
            self.boss_phase,
            self.summon_timer,
            self.boss_enraged,
            self.boss_introduced,
            self.boss_action,
            self.boss_action_timer,
            self.boss_resume,
        )

    def boss_start_attack(self) -> None:
        """The body began a swing: the mind is attacking."""
        if self.boss_config is not None:
            self.boss_action = BossAction.ATTACK.value

    def boss_start_recover(self) -> None:
        """The swing ended: open for the phase's punish window."""
        mind = self.boss_mind
        if mind is None:
            return
        self.boss_action = BossAction.RECOVER.value
        self.boss_action_timer = mind.punish_window(self.boss_state())

    def boss_introduce(self) -> None:
        """Play the entrance beat once: invulnerable pause and a flash."""
        mind = self.boss_mind
        if mind is None or self.boss_introduced:
            return
        state, intent = mind.introduce(self.boss_state())
        self.boss_introduced = state.introduced
        self.boss_action = state.action
        self.boss_action_timer = state.timer
        self.vitals.invincibility_timer = max(
            self.vitals.invincibility_timer, intent.invulnerable_s
        )
        self.render_hints.flash_timer = max(self.render_hints.flash_timer, 0.3)
        if not self.is_dead:
            self.state_machine.change_state(EnemyState.IDLE, force=True)

    def _tick_boss(self, delta_time: float) -> None:
        """Ask the boss mind for this tick's phase, heat and summon.

        The mind owns the rules; the entity owns the state, as plain scalars
        the snapshot already carries. Nothing here branches on the boss type.
        """
        boss = self.boss_config
        if boss is None or self.max_health <= 0.0:
            return
        mind = self.boss_mind
        if mind is None or mind.config is not boss:
            # The config is the only thing the mind holds; keep them in step
            # when a test (or a reload) swaps it.
            mind = BossMind(boss)
            self.boss_mind = mind
        busy = self.state_machine.current_state_name in _REACTION_STATES
        state, intent = mind.tick(
            self.boss_state(), BossContext(self.health / self.max_health, busy), delta_time
        )
        self.boss_resume = state.resume
        self.summon_timer = state.summon_timer
        self.boss_enraged = state.enraged
        self.boss_action = state.action
        self.boss_action_timer = state.timer
        if intent.entered_phase:
            self.boss_phase = state.phase
            self.vitals.invincibility_timer = max(
                self.vitals.invincibility_timer, intent.invulnerable_s
            )
            self.boss_action = BossAction.ENGAGE.value
            self.boss_action_timer = 0.0
            # A white wash over the sprite is the phase announcement: the pause
            # is already there, and this is what makes it read as a change.
            self.render_hints.flash_timer = max(self.render_hints.flash_timer, 0.3)
            if not self.is_dead:
                self.state_machine.change_state(EnemyState.IDLE, force=True)
        elif intent.enraged_now:
            self.render_hints.flash_timer = max(self.render_hints.flash_timer, 0.3)
        if intent.summon and self.summon_reserve is not None:
            self.summon_reserve()

    def _handle_death(self) -> None:
        """Mark a boss as defeated for whatever reads it after the tick stops."""
        super()._handle_death()
        if self.boss_config is not None:
            self.boss_action = BossAction.DEFEATED.value
            self.render_hints.flash_timer = max(self.render_hints.flash_timer, 0.3)

    def receive_support(self, heal: float, boost_s: float) -> None:
        """Mend and urge on: what a nearby support type gives an ally."""
        if self.health < self.max_health:
            self.health = min(self.max_health, self.health + heal)
        self.support_boost_timer = max(self.support_boost_timer, boost_s)

    def nearest_ally(self) -> Enemy | None:
        """The closest living enemy sharing this player, or None."""
        x = self.hitbox.centerx
        return min(self.allies(), key=lambda ally: abs(ally.hitbox.centerx - x), default=None)

    @property
    def engagement_side(self) -> float:
        """Which side of the player this fighter takes: +1 or -1.

        Prefer the side with fewer engaged allies; on a tie prefer the side the
        player is not facing, and alternate by id so a pair does not both pick
        the same one. A rank rather than a reservation -- the roster and the ids
        are stable, so every enemy computes the same split with no shared state
        to snapshot.
        """
        player = self.player
        if player is None:
            return 1.0
        player_x = player.hitbox.centerx
        engaged = sorted(
            (
                other
                for other in self.roster
                if isinstance(other, Enemy)
                and other is not self
                and other.player is player
                and other.state_machine.current_state_name
                in (EnemyState.CHASE, EnemyState.ATTACK, EnemyState.CHARGE)
            ),
            key=lambda other: other.id,
        )
        left = sum(1 for other in engaged if other.hitbox.centerx < player_x)
        right = sum(1 for other in engaged if other.hitbox.centerx > player_x)
        if left != right:
            preferred = -1.0 if left < right else 1.0
        else:
            # Evenly split: the first one goes behind the player's facing.
            preferred = -1.0 if player.facing_right else 1.0
        rank = sum(1 for other in engaged if other.id < self.id)
        return preferred if rank % 2 == 0 else -preferred

    @property
    def zone_alert_mult(self) -> float:
        """How much the encounter's heat speeds a chase (1 when calm)."""
        board = self.alert_board
        if board is None:
            return 1.0
        return 1.0 + board.level * PerceptionSettings.ALERT_SPEED_BONUS

    @property
    def support_speed_mult(self) -> float:
        """How much a nearby support type is urging this fighter on."""
        return 1.15 if self.support_boost_timer > 0.0 else 1.0

    @property
    def boss_speed_mult(self) -> float:
        """How fast the current boss phase makes the fighter."""
        mind = self.boss_mind
        return 1.0 if mind is None else mind.speed_mult(self.boss_state())

    def remember_move(self, name: str) -> None:
        """Keep the last two attacks thrown, for the anti-repeat rule."""
        self.recent_moves = (self.recent_moves + (name,))[-2:]

    def _candidate_moves(self) -> list[EnemyMove]:
        """The moves this enemy may pick right now.

        A boss is limited to its phase's set; an ordinary enemy has all of its
        own. An empty phase set means the whole type, never nothing.
        """
        mind = self.boss_mind
        if mind is None:
            return list(self.moves)
        allowed = mind.moves(self.boss_state())
        chosen = [move for move in self.moves if not allowed or move.name in allowed]
        return chosen or list(self.moves)

    def interrupting_move(self, distance: float) -> str | None:
        """The fastest move that beats the player's current swing, if any.

        Reads the player's live attack definition -- public frame data -- and
        summarizes both sides to startup/active/reach. None when nothing is
        coming or nothing beats it; the caller then decides normally.
        """
        player = self.player
        if player is None or not player.combat.is_attacking:
            return None
        swing = player.combat.state.current_attack_def
        if swing is None:
            return None
        defender = timing_of(swing)
        # What matters is the wind-up still to come, not the whole startup: an
        # attack half-played is easier to interrupt than a fresh one.
        state = player.combat.state
        if state.sub_state is PhaseState.STARTUP:
            defender = MoveTiming(
                remaining_startup(swing, state.phase_index, state.frame_counter),
                defender.active,
                defender.reach,
            )
        best: tuple[float, str] | None = None
        for move in self.moves:
            attack = self.config.attacks.get(MoveId(move.name))
            if attack is None:
                continue
            attacker = timing_of(attack)
            if not can_interrupt(attacker, defender, distance, player.hitbox.width / 2.0):
                continue
            if best is None or (attacker.startup, move.name) < best:
                best = (attacker.startup, move.name)
        return None if best is None else best[1]

    def _plan_scored_move(self, candidates: Sequence[EnemyMove]) -> str | None:
        if not candidates:
            return None
        distance = self._target_distance() if self.player is not None else 0.0
        interrupt = self.interrupting_move(distance)
        self.render_hints.interrupt_move = interrupt or ""
        return best_move(candidates, distance, interrupt, self.recent_moves, self.blocked_moves)

    def _tick_guard(self, delta_time: float) -> None:
        """Hold a guard while free to, and switch its height now and then."""
        if not self.guards:
            return
        if self.guard_broken_timer > 0.0:
            self.guard_broken_timer = max(0.0, self.guard_broken_timer - delta_time)
            self.guard = None
            return
        if self.state_machine.current_state_name not in _FREE_STATES:
            self.guard = None
            return
        if self._read_incoming_attack(delta_time):
            return
        self.guard_timer -= delta_time
        if self.guard is None or self.guard_timer <= 0.0:
            # Nothing incoming: keep a guard up, but the height is a guess.
            self.guard = Height.HIGH if self.rng.random() < 0.5 else Height.LOW
            self.guard_timer = self.rng.uniform(GuardSettings.SWITCH_MIN, GuardSettings.SWITCH_MAX)

    def attack_track_target_x(self) -> float | None:
        """The player's centre, when it has crossed the body far enough to matter."""
        player = self.player
        if player is None:
            return None
        if abs(player.hitbox.centerx - self.hitbox.centerx) <= CombatSettings.TRACK_DEADBAND_PX:
            return None
        return player.hitbox.centerx

    def _incoming_phase(self) -> PhaseDefinition | None:
        """The player's current attack phase, if it is close and facing enough to read."""
        player = self.player
        if player is None or not player.combat.is_attacking:
            return None
        phase = player.combat.state.current_phase_def
        if phase is None:
            return None
        if abs(player.hitbox.centerx - self.hitbox.centerx) > GuardReaction.READ_RANGE_PX:
            return None
        if not self._faces(player.hitbox.centerx):
            return None
        return phase

    def _read_incoming_attack(self, delta_time: float) -> bool:
        """Raise the guard against a swing the player has already started.

        Reads the player's current phase -- its height is public frame data --
        after a reaction delay, and sometimes gets it wrong on purpose. Returns
        whether an incoming attack is being handled, so the random switch below
        only runs when nothing is coming.
        """
        player = self.player
        phase = self._incoming_phase()
        if player is None or phase is None:
            self.guard_read = ""
            self.guard_reaction_timer = 0.0
            self.guard_answered = False
            return False
        key = f"{player.combat.state.attack_name}:{player.combat.state.phase_index}"
        if key != self.guard_read:
            self.guard_read = key
            self.guard_reaction_timer = GuardReaction.REACTION_S
            self.guard_answered = False
            self.last_heights = (self.last_heights + (phase.hit.height.value,))[-4:]
            return True
        if self.guard_answered:
            return True  # one read, one answer: no re-rolling every tick
        self.guard_reaction_timer = max(0.0, self.guard_reaction_timer - delta_time)
        if self.guard_reaction_timer > 0.0:
            return True
        low = phase.hit.height is Height.LOW
        # A player who repeats one height is easier to read: the mistake chance
        # shrinks with how often that height was seen. Mixing heights restores it.
        # The last entry is this very read; the ones before it are history.
        prior = self.last_heights[:-1]
        mistake = GuardReaction.MISTAKE_CHANCE
        if prior:
            # Anticipate the *dominant* height, not just an exact repeat: a
            # player who mostly swings high is read well on a high swing, and
            # an unfamiliar switch is the one that still fools the guard.
            dominant = max(sorted(set(prior)), key=prior.count)
            share = prior.count(dominant) / len(prior)
            if phase.hit.height.value == dominant:
                mistake *= 1.0 - share
        if self.rng.random() < mistake:
            low = not low
        self.guard = Height.LOW if low else Height.HIGH
        self.guard_timer = GuardSettings.SWITCH_MAX
        self.guard_answered = True
        return True

    def on_hit_confirmed(
        self, target: Combatant, combo_advanced: bool, result: DamageResult
    ) -> None:
        """A landed blow makes this enemy bolder."""
        super().on_hit_confirmed(target, combo_advanced, result)
        self.pressure = min(1.0, self.pressure + 0.15)

    def on_deflected(self, source_center_x: float) -> None:
        """A blocked or parried blow makes it more careful."""
        super().on_deflected(source_center_x)
        self.pressure = max(0.0, self.pressure - 0.2)
        state = self.combat.state
        # A null combat state has no attack name; only a real machine does.
        name = state.attack_name if isinstance(state, AttackStateMachine) else None
        if name is not None:
            self.blocked_moves = (self.blocked_moves + (str(name),))[-2:]

    def receive_damage(
        self,
        amount: float,
        source_center_x: float | None = None,
        knockback: KnockbackConfig | None = None,
        interrupt: bool = True,
    ) -> DamageResult:
        """A blow from a flank the enemy never noticed is a stealth takedown.

        It is the same slash the player already has: approached unseen and
        thrown from behind, it kills. Nothing new to bind, and the corpse is the
        usual interest the rest of the squad finds.
        """
        if (
            self.stealth_takedown
            and self.config.has_ai
            and amount > 0.0
            and source_center_x is not None
            and self.perception.phase is not Phase.ALERT
            and not self._faces(source_center_x)
        ):
            # Ten times the remaining health: the intent is lethal, written as
            # a ratio so it does not become a magic number tied to HP scale.
            amount = max(amount, self.health * 10.0)
        return super().receive_damage(amount, source_center_x, knockback, interrupt)

    def guards_against(self, height: Height, unblockable: bool, source_center_x: float) -> bool:
        """Whether the guard stops a hit at ``height`` from that side.

        A low guard stops a low hit, a high guard everything else, and only
        from the front. An unblockable hit goes through and breaks the guard.

        With no guard at that height, a blockable blow from the front still
        counts: the ``Guard.BLOCK_AFTER_HITS``-th in a row is braced against
        -- the enemy shakes off the stagger, raises its guard at the blow's
        height and stops it -- so the same slash mashed is stopped mid-combo.
        A stopped blow is an opening: the enemy strikes back if it can.
        """
        if not self._faces(source_center_x):
            return False
        same_height = self.guard is not None and (height is Height.LOW) == (
            self.guard is Height.LOW
        )
        if unblockable:
            if same_height:
                self.guard = None
                self.guard_broken_timer = GuardSettings.BROKEN_TIME
            return False
        if same_height or self.counter_covered:
            self.counter_timer = GuardSettings.COUNTER_WINDOW
            return True
        if not self.guards or self.guard_broken_timer > 0.0:
            return False
        self.hit_streak += 1
        self.streak_timer = GuardSettings.STREAK_WINDOW
        if self.hit_streak < GuardSettings.BLOCK_AFTER_HITS:
            return False
        self._brace(height)
        return True

    def lose_lock(self) -> None:
        """A lost blade lock throws the enemy off balance and breaks its guard."""
        super().lose_lock()
        self.guard = None
        self.guard_broken_timer = ClashSettings.WIN_OPEN
        self.hit_streak = 0

    @property
    def counter_covered(self) -> bool:
        """Whether the counter in progress still shields the enemy: not in its recovery.

        The recovery of a counter is the opening the player punishes.
        """
        return self.countering and self.combat.state.sub_state is not PhaseState.RECOVERY

    def _brace(self, height: Height) -> None:
        """Shake off the stagger and raise the guard at ``height``, against the blow."""
        self.hit_streak = 0
        self.stagger_timer = 0.0
        self.combat.cancel_attack()
        self.combat.reset_hurt_state()
        self.state_machine.change_state(EnemyState.IDLE, force=True)
        self.guard = Height.LOW if height is Height.LOW else Height.HIGH
        self.guard_timer = GuardSettings.SWITCH_MAX
        self.counter_timer = GuardSettings.COUNTER_WINDOW

    def _tick_counter(self, delta_time: float) -> None:
        """Let the streak lapse, and strike back after a block if the player is in reach.

        The counter is thrown behind the guard: until its recovery, a blockable
        blow from the front is stopped, so mashing cannot interrupt it; its
        recovery is the opening.
        """
        if self.countering and self.state_machine.current_state_name != EnemyState.ATTACK:
            self.countering = False
        if self.streak_timer > 0.0:
            self.streak_timer = max(0.0, self.streak_timer - delta_time)
            if self.streak_timer == 0.0:
                self.hit_streak = 0
        if self.counter_timer <= 0.0:
            return
        self.counter_timer = max(0.0, self.counter_timer - delta_time)
        if self.state_machine.current_state_name not in _FREE_STATES:
            return
        move = self.plan_move()
        if move is None or not self.is_player_in_range(self.move_range(move)):
            return
        move = self.ready_move(move)
        if move is None or not self.attack_slot_free():
            return
        self.counter_timer = 0.0
        self.countering = True
        self.state_machine.change_state(EnemyState.ATTACK, move=move)

    def _faces(self, source_center_x: float) -> bool:
        return self.faces(source_center_x)

    def save_state(self) -> EntitySnapshot:
        return enemy_snapshot.capture(self, super().save_state())

    def load_state(self, snapshot: EntitySnapshot) -> None:
        super().load_state(snapshot)
        enemy_snapshot.restore(self, snapshot)

    def _on_reset(self) -> None:
        """Forget everything a previous life perceived."""
        super()._on_reset()
        self.navigation = Navigator()
        self.perception = PerceptionState()
        self.gaze_pitch = 0.0
        self._cancel_thought()
        self.dismissed_timer = 0.0
        self.pressure = 0.5
        self.last_heights = ()
        self.blocked_moves = ()
        self.boss_phase = 0
        self.boss_introduced = False
        self.boss_enraged = False
        self.summon_timer = 0.0
        self.recent_moves = ()
        self.boss_action_timer = 0.0
        self.support_boost_timer = 0.0

    def _update_state_machine(self, delta_time: float) -> None:
        """Update AI state machine or apply passive friction if AI is disabled."""
        if self.config.has_ai:
            if self.state_machine.current_state_name not in (
                EnemyState.CHASE,
                EnemyState.PATROL,
                EnemyState.SEARCH,
                EnemyState.SUSPICIOUS,
                EnemyState.FLEE,
            ):
                self.navigation.flight_ticks = 0
                self.navigation.elapse(delta_time)
            self.state_machine.update(delta_time)
        elif self.on_surface["floor"]:
            # No AI means no KnockbackState: passive friction is the only
            # thing stopping a launched dummy, so it must use the configured
            # rate directly (not scaled by dt a second time) and snap to
            # zero instead of sliding forever on an asymptote.
            apply_velocity_friction(self, self.passive_friction, delta_time)

    def move(self, delta_time: float, apply_gravity: bool = True) -> None:
        if (
            self.combat.is_attacking
            and self.state_machine.current_state_name == EnemyState.ATTACK
            and self.on_surface["floor"]
        ):
            self.move_axis = self._attack_axis()
            if self.move_axis and self.is_at_ledge():
                self.move_axis = 0.0
            self.velocity.x = self.move_axis * self.chase_speed * self.combat.movement_multiplier
        super().move(delta_time, apply_gravity)

    def _attack_axis(self) -> float:
        state = self.combat.state
        if not isinstance(state, AttackStateMachine) or not state.is_active or state.targets_hit:
            return 0.0
        phase = state.current_phase_def
        if phase is None or phase.launches:
            return 0.0
        facing = self.facing_right if state.effective_facing is None else state.effective_facing
        return 1.0 if facing else -1.0

    def _target_distance(self) -> float:
        if self.player is None:
            return math.inf
        return math.dist(self.hitbox.center, self.player.hitbox.center)

    def is_player_in_range(self, reach: float | None = None) -> bool:
        return self._target_distance() < (self.attack_range if reach is None else reach)

    def _available_moves(self, candidates: Sequence[EnemyMove]) -> list[EnemyMove]:
        distance = self._target_distance()
        return [
            move
            for move in candidates
            if distance < move.range
            and self.combat.attack_refusal(move_id(move.name)) is Refusal.NONE
        ]

    def ready_move(self, planned: str) -> str | None:
        if self.combat.attack_refusal(move_id(planned)) is Refusal.NONE:
            return planned
        return self._plan_scored_move(self._available_moves(self._candidate_moves()))

    def plan_chain(self, candidates: Sequence[EnemyMove]) -> str | None:
        if self.player is not None:
            if not self.perception.visible:
                return None
            candidates = self._available_moves(candidates)
        return self._plan_scored_move(candidates)

    def plan_move(self) -> str | None:
        """Pick the next attack to close in for, by scoring it against the fight.

        No randomness is drawn: the choice is a function of distance, the move
        table and the last two attacks, so it is learnable and the entity's
        random stream is left for the things that should be random.
        """
        if not self.moves:
            return None
        if len(self.moves) == 1:
            return self.moves[0].name
        return self._plan_scored_move(self._candidate_moves())

    def move_diagnostics(self, name: str | None) -> tuple[float, float, float, float]:
        """``(authored range, hitbox reach, target half-width, lunge)`` for one move.

        The authored range is the AI's engagement threshold; the reach is what
        the box really covers from the body centre; the target half-width is
        how much hurtbox the blow may cross; the lunge is how far the attack
        carries the body. A positive slack
        (``authored - (reach + target + lunge)``) means the move can whiff at the
        distance the AI happily commits from -- a diagnostic, not a rule.
        """
        authored = self.move_range(name)
        attack = None if name is None else self.config.attacks.get(MoveId(name))
        reach, lunge = (
            attack_extent(attack, self.chase_speed, self.hitbox.height)
            if attack is not None
            else (0.0, 0.0)
        )
        target_half = self.player.hitbox.width / 2.0 if self.player is not None else 0.0
        return authored, reach, target_half, lunge

    def move_report(self) -> tuple[str, ...]:
        """One line per move: authored range against what can be reached.

        A report, not a rule: it is meant to be read by a developer (or a debug
        panel) to spot a move that whiffs at the distance the AI commits from.
        """
        lines: list[str] = []
        for move in self.moves:
            authored, reach, target_half, lunge = self.move_diagnostics(move.name)
            lines.append(
                f"{move.name}: range={authored:.0f} reachable={reach + target_half + lunge:.0f}"
            )
        return tuple(lines)

    def move_range(self, name: str | None) -> float:
        """How close the player must be for the move called ``name``."""
        for move in self.moves:
            if move.name == name:
                return move.range
        return self.attack_range

    def attack_slot_free(self) -> bool:
        """Whether this enemy may strike now: room overall and for its role.

        Counted from the roster's states each time it is asked, so nothing is
        held between ticks and a rollback has nothing to restore. The global
        cap keeps the fight fair; the per-role cap keeps a squad readable --
        one tank or one artillery strikes at a time, rushers share.
        """
        limit = AI.ROLE_ATTACK_LIMITS.get(self.role, AI.MAX_ATTACKERS)
        cap = AI.MAX_ATTACKERS
        if self.attack_director is not None:
            cap = max(1, cap + self.attack_director.attacker_bonus)
        busy = 0
        same_role = 0
        for other in self.roster:
            if other is self or not isinstance(other, Enemy) or other.player is not self.player:
                continue
            if other.state_machine.current_state_name not in (EnemyState.ATTACK, EnemyState.CHARGE):
                continue
            busy += 1
            if other.role == self.role:
                same_role += 1
            if busy >= cap or same_role >= limit:
                return False
        return True
