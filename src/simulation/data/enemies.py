"""Typed JSON loader for enemy configs.

``enemies.json`` maps enemy type names to :class:`EnemyConfig` values::

    {"version": 1, "enemies": {"goblin": {"size": [36, 48], ...}}}

Each entry references its moves via ``attacks``: either the name of an
attack set already loaded from ``attacks.json`` ("goblin") or a private
inline attack table (the pattern ``dummy`` uses).  Animations are plain
``{state: sprite_sheet_directory}`` maps, mirroring the
``EnemyConfig.animations`` field added in Phase 2 #1.
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

from src.shared.paths import confined_resource_path
from src.simulation.combat.frame_data import AttackDefinition, MoveId
from src.simulation.data.attacks import read_attack_definition
from src.simulation.data.errors import (
    GameplayDataError,
    JsonValue,
    pair_of_floats,
    read_bool,
    read_json_object,
    read_number,
    read_optional_string,
    read_string,
    read_string_mapping,
    read_strings,
    reject_unknown,
    triple_of_ints,
)
from src.simulation.data.errors import (
    required_field as _required,
)
from src.simulation.entities.enemies.schema import (
    BossConfig,
    BossPhase,
    EnemyConfig,
    EnemyMove,
)
from src.simulation.entities.hurtbox_zones import hurtbox_zones_to_dict, read_hurtbox_zones
from src.simulation.settings import AI, Simulation

ENEMIES_FILENAME = "enemies.json"
ENEMIES_VERSION = 1


def _read_stun_max(raw: JsonValue, where: str) -> float:
    """The size of the stun gauge: above zero, or a blow of any weight would fill it."""
    stun_max = read_number(raw, f"{where}.stun_max")
    if not stun_max > 0.0:
        raise GameplayDataError(f"{where}: 'stun_max' must be above 0, got {raw!r}")
    return stun_max


def _read_weight(raw: JsonValue, where: str) -> float:
    """A knockback divisor: a number above zero (zero would launch to infinity)."""
    weight = read_number(raw, f"{where}.weight")
    if not weight > 0.0:
        raise GameplayDataError(f"{where}: 'weight' must be above 0, got {raw!r}")
    return weight


def _read_animations(raw: JsonValue, where: str) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: animations must be an object")
    for state, directory in raw.items():
        if not isinstance(directory, str):
            raise GameplayDataError(f"{where}.{state}: directory must be a string")
        try:
            confined_resource_path(directory)
        except ValueError as exc:
            raise GameplayDataError(
                f"{where}.{state}: directory must be relative to the project root"
            ) from exc
    return read_string_mapping(raw, where)


def _read_fov(raw: JsonValue, where: str) -> float:
    """A total cone opening: 0 sees nothing, 360 sees every direction."""
    value = read_number(raw, where)
    if not 0.0 <= value <= 360.0:
        raise GameplayDataError(f"{where}: 'fov' must be between 0 and 360, got {raw!r}")
    return value


def _read_nonnegative(raw: JsonValue, where: str) -> float:
    """A reach or duration: negative values have no meaning in the model."""
    value = read_number(raw, where)
    if value < 0.0:
        raise GameplayDataError(f"{where}: must not be negative, got {raw!r}")
    return value


def _read_role(raw: JsonValue, where: str) -> str:
    """A combat role from the one vocabulary in settings."""
    role = read_string(raw, where)
    if role not in AI.ROLES:
        raise GameplayDataError(f"{where}: unknown role {role!r}; expected one of {AI.ROLES}")
    return role


def _read_preferred_range(raw: JsonValue, where: str) -> tuple[float, float] | None:
    """The distance band a type holds, or None to simply close in."""
    if raw is None:
        return None
    low, high = pair_of_floats(raw, where)
    if low < 0.0 or high < low:
        raise GameplayDataError(f"{where}: expected 0 <= min <= max, got {raw!r}")
    return low, high


def _read_senses(raw: JsonValue, where: str) -> frozenset[str]:
    """Which senses a type has; absent keeps the two historical ones."""
    from src.simulation.perception.signal import Modality

    if raw is None:
        return frozenset({"sight", "hearing"})
    names = read_strings(raw, where)
    known = {modality.value for modality in Modality}
    unknown = sorted(set(names) - known)
    if unknown:
        raise GameplayDataError(f"{where}: unknown senses {unknown}; expected {sorted(known)}")
    return frozenset(names)


def _read_think_weights(raw: JsonValue, where: str) -> dict[str, float]:
    """Per-input multipliers for the decision layer; absent means all ones."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: think_weights must be an object")
    weights: dict[str, float] = {}
    for key, value in raw.items():
        weight = read_number(value, f"{where}.{key}")
        if weight < 0.0:
            raise GameplayDataError(f"{where}.{key}: a weight must not be negative")
        weights[str(key)] = weight
    return weights


def _read_chains(
    raw: JsonValue, where: str, attacks: dict[MoveId, AttackDefinition]
) -> tuple[tuple[str, ...], ...]:
    """Authored attack strings: at least two known moves each."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise GameplayDataError(f"{where}: 'chains' must be a list")
    chains: list[tuple[str, ...]] = []
    for index, entry in enumerate(raw):
        at = f"{where}[{index}]"
        names = read_strings(entry, at)
        if len(names) < 2:
            raise GameplayDataError(f"{at}: a chain needs at least two moves")
        if len(set(names)) != len(names):
            raise GameplayDataError(f"{at}: a chain may not repeat a move")
        for name in names:
            if name not in attacks:
                raise GameplayDataError(f"{at}: {name!r} is not one of this enemy's attacks")
        chains.append(tuple(names))
    return tuple(chains)


def _read_behavior_flags(raw: JsonValue, where: str) -> frozenset[str]:
    """The optional behaviours a type turns on, each from the known set."""
    if raw is None:
        return frozenset()
    flags = read_strings(raw, where)
    unknown = sorted(set(flags) - set(AI.BEHAVIOR_FLAGS))
    if unknown:
        raise GameplayDataError(
            f"{where}: unknown behaviors {unknown}; expected {AI.BEHAVIOR_FLAGS}"
        )
    return frozenset(flags)


def _read_boss(
    raw: JsonValue, where: str, attacks: dict[MoveId, AttackDefinition]
) -> BossConfig | None:
    """Parse an optional boss block: ordered phases, readable attacks only."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: 'boss' must be an object")
    reject_unknown(
        raw,
        frozenset(
            {"phases", "transition_invuln_s", "enrage_at", "enrage_speed_mult", "summon_interval_s"}
        ),
        where,
    )
    phases_raw = _required(raw, "phases", where)
    if not isinstance(phases_raw, list) or not phases_raw:
        raise GameplayDataError(f"{where}.phases: must be a non-empty list")
    phases: list[BossPhase] = []
    for index, entry in enumerate(phases_raw):
        at = f"{where}.phases[{index}]"
        phases.append(_read_boss_phase(entry, at, attacks))
        if index and phases[index].health_threshold >= phases[index - 1].health_threshold:
            raise GameplayDataError(
                f"{at}: phases must have strictly decreasing health_threshold "
                "(first phase at full health, last at the lowest)"
            )
    enrage_at = _read_nonnegative(raw.get("enrage_at", 0.0), f"{where}.enrage_at")
    if enrage_at > 1.0:
        raise GameplayDataError(f"{where}.enrage_at: must be a fraction in [0, 1]")
    enrage_speed = _read_nonnegative(
        raw.get("enrage_speed_mult", 1.25), f"{where}.enrage_speed_mult"
    )
    if enrage_speed <= 0.0:
        raise GameplayDataError(f"{where}.enrage_speed_mult: must be above 0")
    summon_interval = _read_nonnegative(
        raw.get("summon_interval_s", 8.0), f"{where}.summon_interval_s"
    )
    if summon_interval <= 0.0:
        raise GameplayDataError(f"{where}.summon_interval_s: must be above 0")
    return BossConfig(
        phases=tuple(phases),
        transition_invuln_s=_read_nonnegative(
            raw.get("transition_invuln_s", 1.0), f"{where}.transition_invuln_s"
        ),
        enrage_at=enrage_at,
        enrage_speed_mult=enrage_speed,
        summon_interval_s=summon_interval,
    )


def _read_boss_phase(
    entry: JsonValue, at: str, attacks: dict[MoveId, AttackDefinition]
) -> BossPhase:
    if not isinstance(entry, dict):
        raise GameplayDataError(f"{at}: a phase must be an object")
    reject_unknown(
        entry,
        frozenset(
            {
                "health_threshold",
                "moves",
                "speed_mult",
                "telegraph_min_s",
                "punish_window_s",
                "summons",
            }
        ),
        at,
    )
    threshold = read_number(_required(entry, "health_threshold", at), f"{at}.health_threshold")
    if not 0.0 < threshold <= 1.0:
        raise GameplayDataError(f"{at}: 'health_threshold' must be in (0, 1], got {threshold}")
    moves = read_strings(entry.get("moves", []), f"{at}.moves")
    telegraph = _read_nonnegative(entry.get("telegraph_min_s", 0.4), f"{at}.telegraph_min_s")
    for name in moves:
        if name not in attacks:
            raise GameplayDataError(f"{at}: {name!r} is not one of this enemy's attacks")
        shortest = (
            min((phase.startup_frames for phase in attacks[MoveId(name)].phases), default=0)
            / Simulation.TICK_RATE
        )
        if shortest < telegraph:
            raise GameplayDataError(
                f"{at}: {name!r} winds up in {shortest:.3f}s, under the "
                f"{telegraph:.3f}s telegraph minimum"
            )
    return BossPhase(
        health_threshold=threshold,
        moves=moves,
        speed_mult=_read_nonnegative(entry.get("speed_mult", 1.0), f"{at}.speed_mult"),
        telegraph_min_s=telegraph,
        punish_window_s=_read_nonnegative(
            entry.get("punish_window_s", 2.0), f"{at}.punish_window_s"
        ),
        summons=read_bool(entry.get("summons", False), f"{at}.summons"),
    )


def _read_moves(
    raw: JsonValue, where: str, attacks: dict[MoveId, AttackDefinition]
) -> tuple[EnemyMove, ...]:
    """The moves list: each names one of the type's attacks, a range and a weight."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise GameplayDataError(f"{where}: 'moves' must be a list")
    moves: list[EnemyMove] = []
    for index, entry in enumerate(raw):
        at = f"{where}.moves[{index}]"
        if not isinstance(entry, dict):
            raise GameplayDataError(f"{at}: a move must be an object")
        reject_unknown(entry, frozenset({"name", "range", "weight"}), at)
        name = _required(entry, "name", at)
        if name not in attacks:
            raise GameplayDataError(f"{at}: {name!r} is not one of this enemy's attacks")
        try:
            move = EnemyMove(
                name=str(name),
                range=read_number(_required(entry, "range", at), f"{at}.range"),
                weight=read_number(entry.get("weight", 1.0), f"{at}.weight"),
            )
        except (TypeError, ValueError) as exc:
            raise GameplayDataError(f"{at}: invalid move value: {exc}") from exc
        if not (move.range > 0.0 and move.weight > 0.0):
            raise GameplayDataError(f"{at}: 'range' and 'weight' must be above 0")
        moves.append(move)
    return tuple(moves)


def read_enemy_config(
    raw: JsonValue,
    where: str,
    attack_sets: dict[str, dict[MoveId, AttackDefinition]],
) -> EnemyConfig:
    """Parse one enemy block into :class:`EnemyConfig`."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: enemy must be an object, got {raw!r}")
    reject_unknown(raw, frozenset(field.name for field in fields(EnemyConfig)), where)
    raw_attacks = _required(raw, "attacks", where)
    attacks: dict[MoveId, AttackDefinition]
    if isinstance(raw_attacks, str):
        if raw_attacks not in attack_sets:
            raise GameplayDataError(f"{where}: unknown attack set {raw_attacks!r}")
        attacks = dict(attack_sets[MoveId(raw_attacks)])
    elif isinstance(raw_attacks, dict):
        attacks = {
            MoveId(name): read_attack_definition(definition, f"{where}.attacks.{name}")
            for name, definition in raw_attacks.items()
        }
    else:
        raise GameplayDataError(f"{where}: 'attacks' must be a set name or an object")
    try:
        return EnemyConfig(
            size=pair_of_floats(_required(raw, "size", where), f"{where}.size"),
            color=triple_of_ints(_required(raw, "color", where), f"{where}.color"),
            health=read_number(_required(raw, "health", where), f"{where}.health"),
            attacks=attacks,
            attack_name=read_optional_string(raw.get("attack_name"), f"{where}.attack_name"),
            moves=_read_moves(raw.get("moves"), where, attacks),
            max_health=(
                read_number(raw["max_health"], f"{where}.max_health")
                if raw.get("max_health") is not None
                else None
            ),
            hitbox_inflate=pair_of_floats(
                raw.get("hitbox_inflate", [0.0, 0.0]), f"{where}.hitbox_inflate"
            ),
            hurtbox_inflate=pair_of_floats(
                raw.get("hurtbox_inflate", [0.0, 0.0]), f"{where}.hurtbox_inflate"
            ),
            # P2: absent field keeps the legacy fallback on ``hurtbox_inflate``.
            hurtbox_zones=read_hurtbox_zones(raw.get("hurtbox_zones"), f"{where}.hurtbox_zones"),
            chase_speed=read_number(raw.get("chase_speed", 120.0), f"{where}.chase_speed"),
            patrol_speed=(
                read_number(raw["patrol_speed"], f"{where}.patrol_speed")
                if raw.get("patrol_speed") is not None
                else None
            ),
            vision_range=_read_nonnegative(raw.get("vision_range", 300.0), f"{where}.vision_range"),
            vision_fov_deg=_read_fov(raw.get("vision_fov_deg", 110.0), f"{where}.vision_fov_deg"),
            vision_close_radius=_read_nonnegative(
                raw.get("vision_close_radius", 40.0), f"{where}.vision_close_radius"
            ),
            vision_occluded=read_bool(raw.get("vision_occluded", True), f"{where}.vision_occluded"),
            hearing_range=_read_nonnegative(
                raw.get("hearing_range", 0.0), f"{where}.hearing_range"
            ),
            senses=_read_senses(raw.get("senses"), f"{where}.senses"),
            suspicion_duration=_read_nonnegative(
                raw.get("suspicion_duration", 1.5), f"{where}.suspicion_duration"
            ),
            search_duration=_read_nonnegative(
                raw.get("search_duration", 3.0), f"{where}.search_duration"
            ),
            attack_range=read_number(raw.get("attack_range", 60.0), f"{where}.attack_range"),
            role=_read_role(raw.get("role", "rusher"), f"{where}.role"),
            preferred_range=_read_preferred_range(
                raw.get("preferred_range"), f"{where}.preferred_range"
            ),
            aggression=_read_nonnegative(raw.get("aggression", 1.0), f"{where}.aggression"),
            retreat_health=_read_nonnegative(
                raw.get("retreat_health", 0.0), f"{where}.retreat_health"
            ),
            behavior_flags=_read_behavior_flags(
                raw.get("behavior_flags"), f"{where}.behavior_flags"
            ),
            boss=_read_boss(raw.get("boss"), f"{where}.boss", attacks),
            stealth_takedown=read_bool(
                raw.get("stealth_takedown", True), f"{where}.stealth_takedown"
            ),
            think_weights=_read_think_weights(raw.get("think_weights"), f"{where}.think_weights"),
            chains=_read_chains(raw.get("chains"), f"{where}.chains", attacks),
            patrol_interval=read_number(
                raw.get("patrol_interval", 2.0), f"{where}.patrol_interval"
            ),
            idle_duration=read_number(raw.get("idle_duration", 0.5), f"{where}.idle_duration"),
            has_ai=read_bool(raw.get("has_ai", True), f"{where}.has_ai"),
            pushable=read_bool(raw.get("pushable", True), f"{where}.pushable"),
            super_armor=read_bool(raw.get("super_armor", False), f"{where}.super_armor"),
            passive_friction=read_number(
                raw.get("passive_friction", 10.0), f"{where}.passive_friction"
            ),
            weight=_read_weight(raw.get("weight", 1.0), where),
            can_jump=read_bool(raw.get("can_jump", False), f"{where}.can_jump"),
            jump_height=read_number(raw.get("jump_height", 500.0), f"{where}.jump_height"),
            jump_cooldown=read_number(raw.get("jump_cooldown", 1.0), f"{where}.jump_cooldown"),
            leap_speed_mult=read_number(
                raw.get("leap_speed_mult", 1.0), f"{where}.leap_speed_mult"
            ),
            stun_max=(
                _read_stun_max(raw["stun_max"], where) if raw.get("stun_max") is not None else None
            ),
            stun_duration=read_number(raw.get("stun_duration", 0.0), f"{where}.stun_duration"),
            guards=read_bool(raw.get("guards", False), f"{where}.guards"),
            # None is not a JSON value: the key is simply absent when the type
            # authors no direction. Present and false are different -- the first
            # keeps the historical coin toss, the second pins the heading.
            reverse=(
                read_bool(raw["reverse"], f"{where}.reverse")
                if raw.get("reverse") is not None
                else None
            ),
            # Pivot sub-group name. Left as-is rather than validated against
            # ``settings.PROFILES``: an unknown name resolves to the shipped
            # defaults, and a level that names a group nobody defined should
            # get a fighter that moves rather than one that refuses to spawn.
            turn_profile=read_optional_string(raw.get("turn_profile"), f"{where}.turn_profile"),
            animations=_read_animations(raw.get("animations"), f"{where}.animations"),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid enemy value: {exc}") from exc


def read_enemies_file(
    path: str | Path,
    attack_sets: dict[str, dict[MoveId, AttackDefinition]],
) -> dict[str, EnemyConfig]:
    """Load every enemy type from an ``enemies.json`` file."""
    raw = read_json_object(path, ENEMIES_VERSION)
    reject_unknown(raw, frozenset({"version", "enemies"}), str(path))
    raw_enemies = _required(raw, "enemies", str(path))
    if not isinstance(raw_enemies, dict):
        raise GameplayDataError(f"{path}: 'enemies' must be an object")
    return {
        name: read_enemy_config(definition, f"{path}#{name}", attack_sets)
        for name, definition in raw_enemies.items()
    }


def boss_config_to_dict(config: BossConfig) -> dict[str, object]:
    """Serialize a boss block back to its JSON shape."""
    return {
        "phases": [
            {
                "health_threshold": phase.health_threshold,
                "moves": list(phase.moves),
                "speed_mult": phase.speed_mult,
                "telegraph_min_s": phase.telegraph_min_s,
                "punish_window_s": phase.punish_window_s,
                "summons": phase.summons,
            }
            for phase in config.phases
        ],
        "transition_invuln_s": config.transition_invuln_s,
        "enrage_at": config.enrage_at,
        "enrage_speed_mult": config.enrage_speed_mult,
        "summon_interval_s": config.summon_interval_s,
    }


def enemy_config_to_dict(config: EnemyConfig) -> dict[str, object]:
    """Serialize an :class:`EnemyConfig` back to its JSON shape.

    Attacks are serialized inline (never as a set name) so the file is
    self-contained for designer edits; set references stay a load-time
    convenience.  ``attack_set`` is recovered on demand by comparing
    identity with the known sets.
    """
    from src.simulation.data.attacks import attack_definition_to_dict

    return {
        "size": list(config.size),
        "color": list(config.color),
        "health": config.health,
        "attacks": {
            name: attack_definition_to_dict(attack) for name, attack in config.attacks.items()
        },
        "attack_name": config.attack_name,
        **(
            {
                "moves": [
                    {"name": move.name, "range": move.range, "weight": move.weight}
                    for move in config.moves
                ]
            }
            if config.moves
            else {}
        ),
        "max_health": config.max_health,
        "hitbox_inflate": list(config.hitbox_inflate),
        "hurtbox_inflate": list(config.hurtbox_inflate),
        # P2 multi-hurtbox: key omitted for legacy configs (JSON shape kept).
        **(
            {"hurtbox_zones": hurtbox_zones_to_dict(config.hurtbox_zones)}
            if config.hurtbox_zones is not None
            else {}
        ),
        "chase_speed": config.chase_speed,
        **({"patrol_speed": config.patrol_speed} if config.patrol_speed is not None else {}),
        "role": config.role,
        **(
            {"preferred_range": list(config.preferred_range)}
            if config.preferred_range is not None
            else {}
        ),
        "aggression": config.aggression,
        "retreat_health": config.retreat_health,
        "behavior_flags": sorted(config.behavior_flags),
        "stealth_takedown": config.stealth_takedown,
        **({"think_weights": dict(config.think_weights)} if config.think_weights else {}),
        **({"chains": [list(chain) for chain in config.chains]} if config.chains else {}),
        **({"boss": boss_config_to_dict(config.boss)} if config.boss is not None else {}),
        "vision_range": config.vision_range,
        "vision_fov_deg": config.vision_fov_deg,
        "vision_close_radius": config.vision_close_radius,
        "vision_occluded": config.vision_occluded,
        "hearing_range": config.hearing_range,
        "senses": sorted(config.senses),
        "suspicion_duration": config.suspicion_duration,
        "search_duration": config.search_duration,
        "attack_range": config.attack_range,
        "patrol_interval": config.patrol_interval,
        "idle_duration": config.idle_duration,
        "has_ai": config.has_ai,
        "pushable": config.pushable,
        "super_armor": config.super_armor,
        "passive_friction": config.passive_friction,
        "weight": config.weight,
        "can_jump": config.can_jump,
        "jump_height": config.jump_height,
        "jump_cooldown": config.jump_cooldown,
        "leap_speed_mult": config.leap_speed_mult,
        "stun_max": config.stun_max,
        "stun_duration": config.stun_duration,
        "guards": config.guards,
        **({"turn_profile": config.turn_profile} if config.turn_profile is not None else {}),
        **({"reverse": config.reverse} if config.reverse is not None else {}),
        "animations": dict(config.animations),
    }
