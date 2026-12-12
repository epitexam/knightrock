from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from src.simulation.combat.frame_data import AttackDefinition, MoveId
from src.simulation.entities.hurtbox_zones import HurtboxZoneDef


@dataclass(frozen=True)
class EnemyMove:
    """One attack an enemy may choose, and how close it must be to throw it.

    ``range`` is the distance between the two fighters' centres under which
    the move is thrown; ``weight`` is how often it is picked against the
    type's other moves.
    """

    name: str
    range: float
    weight: float = 1.0


@dataclass(frozen=True)
class BossPhase:
    """One phase of a boss fight: the moves it may use and how it changes.

    ``health_threshold`` is a fraction of maximum health: the phase is entered
    when health drops to it or below, the last matching phase winning, so a
    single blow that skips two thresholds still passes through both in order.
    """

    health_threshold: float
    #: Attack names this phase may choose; empty means every move of the type.
    moves: tuple[str, ...] = ()
    speed_mult: float = 1.0
    #: Shortest wind-up a move of this phase must have, in seconds. Enforced at
    #: load: an unreadable attack is a data error, not a surprise in play.
    telegraph_min_s: float = 0.4
    #: Seconds the boss stands open after one of its attacks finishes.
    punish_window_s: float = 2.0
    #: Whether this phase calls in reserve guards.
    summons: bool = False


@dataclass(frozen=True)
class BossConfig:
    """A boss is an enemy with phases layered over the shared brain."""

    phases: tuple[BossPhase, ...]
    #: Seconds of invulnerability while a phase change is announced.
    transition_invuln_s: float = 1.0
    #: Health fraction at or below which the boss enrages; 0 never does.
    enrage_at: float = 0.0
    #: Extra movement speed while enraged.
    enrage_speed_mult: float = 1.25
    #: Seconds between summons in a summoning phase.
    summon_interval_s: float = 8.0


@dataclass(frozen=True)
class EnemyConfig:
    """Reusable data needed to create an enemy type."""

    size: Sequence[float]
    color: Sequence[int]
    health: float
    attacks: Mapping[MoveId, AttackDefinition]
    attack_name: str | None = None
    # The attacks the AI chooses between. Empty means the one ``attack_name``
    # thrown at ``attack_range``, which is what a type with a single move says.
    moves: Sequence[EnemyMove] = ()
    max_health: float | None = None
    hitbox_inflate: Sequence[float] = (0.0, 0.0)
    hurtbox_inflate: Sequence[float] = (0.0, 0.0)
    # P2 multi-hurtbox: None = legacy fallback on ``hurtbox_inflate``.
    hurtbox_zones: Sequence[HurtboxZoneDef] | None = None
    chase_speed: float = 120.0
    # Patrol cruise; None derives Locomotion.ENEMY_PATROL_SPEED_MULT * chase_speed.
    patrol_speed: float | None = None
    vision_range: float = 300.0
    #: Total opening of the vision cone, in degrees. 360 sees every direction.
    vision_fov_deg: float = 110.0
    #: 360-degree bubble inside which a target is felt regardless of facing.
    vision_close_radius: float = 40.0
    #: Whether level geometry blocks the sight segment.
    vision_occluded: bool = True
    #: Hearing reach for a noise of loudness 1; 0 is deaf.
    hearing_range: float = 0.0
    #: Which senses the type has, by modality name (``sight``, ``hearing``...).
    #: A range says how far a sense reaches; this says whether it exists at all,
    #: so a blind dog or a deaf sentry is one row, not a new class.
    senses: frozenset[str] = frozenset({"sight", "hearing"})
    #: Seconds spent turning toward an unconfirmed stimulus.
    suspicion_duration: float = 1.5
    #: Seconds spent searching the last known position before giving up.
    search_duration: float = 3.0
    attack_range: float = 60.0
    #: Combat role, one of ``settings.AI.ROLES``: what the type does in a fight
    #: and which attack slot it competes for.
    role: str = "rusher"
    #: Distance band [min, max] the type tries to hold. None means "close in".
    #: A skirmisher or artillery backs off inside the band; a rusher ignores it.
    preferred_range: Sequence[float] | None = None
    #: 0..1: how hard it presses. Scales the chase speed, never the attack data.
    aggression: float = 1.0
    #: Fraction of max health under which it flees; 0 never flees.
    retreat_health: float = 0.0
    #: Optional behaviours the type turns on: "ambush", "flee", "support".
    behavior_flags: frozenset[str] = frozenset()
    #: Phases of a boss fight, or None for an ordinary enemy.
    boss: BossConfig | None = None
    #: Whether an unnoticed blow from behind is lethal. A big armored type can
    #: refuse it, which turns the takedown into a puzzle rather than a rule.
    stealth_takedown: bool = True
    #: Authored attack strings, e.g. ``[("claw_swipe", "claw_reach")]``. The
    #: attack state follows one when its frame data allows the link, before
    #: falling back to the generic scored choice.
    chains: tuple[tuple[str, ...], ...] = ()
    #: Multipliers on the decision layer's inputs, by input name: a rusher
    #: shrugs off the player's swing (low ``player_attacking``), a skirmisher
    #: respects it more. This is how each type thinks differently without code.
    think_weights: Mapping[str, float] = field(default_factory=dict)
    patrol_interval: float = 2.0
    idle_duration: float = 0.5
    has_ai: bool = True
    pushable: bool = True
    super_armor: bool = False
    passive_friction: float = 10.0
    # Divides every knockback this type takes: 1.0 is the goblin, above it a
    # hit moves the enemy less and launches it later, below it more and sooner.
    weight: float = 1.0
    # Per-type jump kit: only types with can_jump hop, and only while
    # chasing (wall ahead, player above). 0.0 height never jumps.
    can_jump: bool = False
    jump_height: float = 500.0
    jump_cooldown: float = 1.0
    # Sprint multiplier applied to the horizontal flight of gap leaps
    # (1.0 = no boost): this is what turns hops into real running jumps.
    leap_speed_mult: float = 1.0
    # State name (lowercase EnemyState key) -> sprite-sheet directory of
    # numbered PNG frames, e.g. {"idle": "assets/graphics/enemies/shell/idle"}.
    # States without an entry keep the last shown animation.
    animations: Mapping[str, str] = field(default_factory=dict)
    # The size of the stun gauge: heavy blows and parried attacks fill it, and
    # a full one stuns the enemy for ``stun_duration`` seconds, during which
    # it can be executed. None is never stunned (the dummy).
    stun_max: float | None = None
    stun_duration: float = 0.0
    # Whether the enemy holds a guard, high or low, while it is not attacking:
    # a slash at the guarded height is stopped, a punch, a kick or a charged
    # slash breaks the guard.
    guards: bool = False
    # Authored initial patrol direction, off the TMX object's ``reverse``
    # property. ``None`` leaves the historical coin toss, so a type that authors
    # no direction behaves exactly as it always did; ``False`` pins the heading
    # forward and ``True`` the other way. The three states matter: a property
    # written on every placement is a statement about that placement, and
    # folding "false" into "absent" would answer half of them with noise.
    reverse: bool | None = None
    # Pivot sub-group: the name of a profile in ``settings.PROFILES`` to layer
    # onto the "enemy" group, e.g. "enemy_goblin".  None means the group as it
    # is, which for enemies is off -- so this is what turns the pivot on for one
    # enemy type and not another, which is the whole of that decision.
    turn_profile: str | None = None
