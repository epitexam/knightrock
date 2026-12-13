"""Typed JSON loader for attack frame data.

``attacks.json`` groups attacks in named sets so each consumer only sees
its own moves::

    {"version": 1, "sets": {"player": {"light_attack": {...}, ...}, ...}}

Every structural field of ``AttackDefinition`` / ``PhaseDefinition`` /
``HitProperties`` is required in JSON except trailing documented tuning
defaults (``mode``, ``stagger``, flags, multipliers...), which are read from
the dataclass itself rather than restated here.  Unknown keys always raise, at
every level: a typo must fail loudly, never silently use a default.  An attack
set may carry ``"_comment"``-style keys, which are dropped.

Phases accept two hitbox dialects. The original spelling puts one primary box on
the phase (``hitbox_size`` / ``hitbox_offset``, plus ``hitbox_shape`` and
friends); the current one puts every box in a ``hitboxes`` list, each carrying
its own shape, angle, easing and anchor. Mixing the two is refused, and the
refusal names the offending keys rather than just saying they conflict.

The inverse round-trip writer lives in :mod:`src.simulation.data.attack_writer` and is
re-exported here so existing callers keep their import path.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import MISSING, fields
from enum import StrEnum
from pathlib import Path
from typing import Literal, cast

from src.shared.damage_types import DamageType
from src.simulation.combat.frame_data import (
    AttackButton,
    AttackDefinition,
    Clash,
    Height,
    HitboxKeyframe,
    HitboxSpec,
    HitProperties,
    MoveId,
    PhaseDefinition,
    Stance,
)
from src.simulation.combat.knockback import KnockbackConfig
from src.simulation.combat.shapes import AnchorKind, EasingKind, ShapeKind
from src.simulation.data.attack_writer import (
    ATTACKS_VERSION as ATTACKS_VERSION,
)
from src.simulation.data.attack_writer import (
    attack_definition_to_dict as attack_definition_to_dict,
)
from src.simulation.data.attack_writer import (
    attack_definition_to_v2_dict as attack_definition_to_v2_dict,
)
from src.simulation.data.attack_writer import (
    attacks_document as attacks_document,
)
from src.simulation.data.attack_writer import (
    write_attacks_file as write_attacks_file,
)
from src.simulation.data.errors import (
    GameplayDataError,
    JsonValue,
    read_bool,
    read_int,
    read_json_object,
    read_number,
    read_string,
    read_strings,
    reject_unknown,
)
from src.simulation.data.errors import (
    required_field as _required,
)

ATTACKS_FILENAME = "attacks.json"
SUPPORTED_ATTACK_VERSIONS = (1, 2)

_DAMAGE_TYPES: dict[str, DamageType] = {member.value: member for member in DamageType}
_KNOCKBACK_MODES = ("from_attacker", "fixed")
_SHAPE_KINDS = {member.value: member for member in ShapeKind}
_EASING_KINDS = {member.value: member for member in EasingKind}
_ANCHOR_KINDS = {member.value: member for member in AnchorKind}
_STANCES: dict[str, Stance] = {member.value: member for member in Stance}


def _defaults(cls: type) -> dict[str, JsonValue]:
    """The dataclass's own defaults, keyed by field name.

    Read from ``dataclasses.fields`` rather than restated as literals beside
    each reader. A hand-copied default is a second place to forget when a field
    is added, and it fails silently: the loader would keep using a value the
    dataclass no longer has, and the two would disagree with nothing to say so.

    This is *values* only. Field names come from :func:`_field_names`, because
    a field with no default is still a key the reader accepts -- requiring it in
    JSON is enforced by ``_required``, and refusing it is enforced by
    ``_reject_unknown``.
    """
    return {field.name: field.default for field in fields(cls) if field.default is not MISSING}


def _field_names(cls: type) -> frozenset[str]:
    """Every field name of ``cls``, defaulted or not."""
    return frozenset(field.name for field in fields(cls))


_HIT_DEFAULTS = _defaults(HitProperties)
_HITBOX_DEFAULTS = _defaults(HitboxSpec)
_KEYFRAME_DEFAULTS = _defaults(HitboxKeyframe)
_PHASE_DEFAULTS = _defaults(PhaseDefinition)
_ATTACK_DEFAULTS = _defaults(AttackDefinition)
_KNOCKBACK_DEFAULTS = _defaults(KnockbackConfig)

#: Accepted spelling of ``anchor`` from before the field was renamed. Still
#: read, so a file written against the old name keeps working; still listed as
#: allowed, so the alias is a documented spelling rather than a typo that only
#: happens to work.
_LEGACY_ANCHOR_KEY = "follow"

#: The pre-``hitboxes`` per-phase hitbox spelling. Still read, so a file
#: authored against the v1 shape keeps loading; kept as a named set because
#: :func:`_read_phase` uses it twice -- once to accept those keys, once to
#: refuse them next to a ``hitboxes`` list -- and the second use has to name
#: every key that ``hitboxes`` subsumes, which the v1 list omitted.
_LEGACY_HITBOX_FIELDS = frozenset(
    {
        "hitbox_size",
        "hitbox_offset",
        "hitbox_keyframes",
        "extra_hitboxes",
        "hitbox_shape",
        "hitbox_angle",
        "hitbox_easing",
        "hitbox_anchor",
        "hitbox_anchor_offset",
    }
)

#: JSON keys a phase may carry. ``boxes`` is the in-memory source of truth and
#: is deliberately NOT a JSON key: the file spells it ``hitboxes`` (v2) or as
#: the legacy flat fields (v1), both converted by :func:`_read_phase`.
_PHASE_JSON_FIELDS = (
    (_field_names(PhaseDefinition) - {"boxes"}) | {"hitboxes"} | _LEGACY_HITBOX_FIELDS
)


def _pair_of_floats(value: JsonValue, where: str) -> tuple[float, float]:
    """Parse a JSON ``[x, y]`` pair into a float tuple."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise GameplayDataError(f"{where}: expected a [x, y] pair, got {value!r}")
    try:
        return (read_number(value[0], where), read_number(value[1], where))
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: non-numeric pair entry: {value!r}") from exc


def _read_knockback(raw: JsonValue, where: str) -> KnockbackConfig:
    """Parse a knockback block (power pair + mode)."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: knockback must be an object, got {raw!r}")
    reject_unknown(raw, _field_names(KnockbackConfig), where)
    power = _pair_of_floats(_required(raw, "power", where), f"{where}.power")
    mode = raw.get("mode", _KNOCKBACK_DEFAULTS["mode"])
    if mode not in _KNOCKBACK_MODES:
        raise GameplayDataError(f"{where}.mode: unknown mode {mode!r}")
    return KnockbackConfig(power=power, mode=cast('Literal["from_attacker", "fixed"]', mode))


def _read_tags(raw: JsonValue, where: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or any(not isinstance(tag, str) or not tag for tag in raw):
        raise GameplayDataError(f"{where}: 'tags' must be a list of non-empty strings")
    return read_strings(raw, where)


def _named[NamedT: StrEnum](
    kind: type[NamedT], raw: dict[str, JsonValue], key: str, where: str
) -> NamedT:
    """The member of ``kind`` a hit block names under ``key``, or its default."""
    value = raw.get(key, _HIT_DEFAULTS[key])
    try:
        return kind(read_string(value, where))
    except ValueError:
        names = ", ".join(repr(member.value) for member in kind)
        raise GameplayDataError(f"{where}.{key}: {value!r} is not one of {names}") from None


def _read_hit(raw: JsonValue, where: str) -> HitProperties:
    """Parse a hit block into :class:`HitProperties`."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: hit must be an object, got {raw!r}")
    reject_unknown(raw, _field_names(HitProperties) | {"knockback"}, where)
    damage_type = _required(raw, "damage_type", where)
    if damage_type not in _DAMAGE_TYPES:
        raise GameplayDataError(f"{where}.damage_type: unknown type {damage_type!r}")
    try:
        return HitProperties(
            damage=read_number(_required(raw, "damage", where), f"{where}.damage"),
            knockback=_read_knockback(raw.get("knockback", {}), f"{where}.knockback"),
            damage_type=_DAMAGE_TYPES[damage_type],
            stagger=read_number(raw.get("stagger", _HIT_DEFAULTS["stagger"]), f"{where}.stagger"),
            super_armor_break=read_bool(
                raw.get("super_armor_break", _HIT_DEFAULTS["super_armor_break"]),
                f"{where}.super_armor_break",
            ),
            is_finisher=read_bool(
                raw.get("is_finisher", _HIT_DEFAULTS["is_finisher"]), f"{where}.is_finisher"
            ),
            juggle_gravity_mult=read_number(
                raw.get("juggle_gravity_mult", _HIT_DEFAULTS["juggle_gravity_mult"]),
                f"{where}.juggle_gravity_mult",
            ),
            otg_allowed=read_bool(
                raw.get("otg_allowed", _HIT_DEFAULTS["otg_allowed"]), f"{where}.otg_allowed"
            ),
            unblockable=read_bool(
                raw.get("unblockable", _HIT_DEFAULTS["unblockable"]), f"{where}.unblockable"
            ),
            priority=read_int(raw.get("priority", _HIT_DEFAULTS["priority"]), f"{where}.priority"),
            clash=_named(Clash, raw, "clash", where),
            height=_named(Height, raw, "height", where),
            tags=_read_tags(raw.get("tags"), f"{where}.tags"),
            flinch=read_bool(raw.get("flinch", _HIT_DEFAULTS["flinch"]), f"{where}.flinch"),
            hit_stop=(
                read_number(raw["hit_stop"], f"{where}.hit_stop")
                if raw.get("hit_stop") is not None
                else None
            ),
            stun=read_number(raw.get("stun", _HIT_DEFAULTS["stun"]), f"{where}.stun"),
            execute=read_bool(raw.get("execute", _HIT_DEFAULTS["execute"]), f"{where}.execute"),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid hit value: {exc}") from exc


def _enum_value(
    values: Mapping[str, object], raw: JsonValue, where: str, default: object
) -> object:
    if raw is None:
        return default
    name = read_string(raw, where)
    if name not in values:
        raise GameplayDataError(f"{where}: unknown value {raw!r}")
    return values[name]


def _read_hitbox_spec(raw: JsonValue, where: str) -> HitboxSpec:
    """Parse one hitbox specification, including advanced shape fields."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: hitbox must be an object, got {raw!r}")
    reject_unknown(raw, _field_names(HitboxSpec) | {_LEGACY_ANCHOR_KEY}, where)
    try:
        return HitboxSpec(
            size=_pair_of_floats(_required(raw, "size", where), f"{where}.size"),
            offset=_pair_of_floats(_required(raw, "offset", where), f"{where}.offset"),
            keyframes=_read_hitbox_keyframes(raw.get("keyframes"), f"{where}.keyframes"),
            shape=cast(
                "ShapeKind",
                _enum_value(
                    _SHAPE_KINDS,
                    raw.get("shape"),
                    f"{where}.shape",
                    _HITBOX_DEFAULTS["shape"],
                ),
            ),
            angle=read_number(raw.get("angle", _HITBOX_DEFAULTS["angle"]), f"{where}.angle"),
            easing=cast(
                "EasingKind",
                _enum_value(
                    _EASING_KINDS,
                    raw.get("easing"),
                    f"{where}.easing",
                    _HITBOX_DEFAULTS["easing"],
                ),
            ),
            anchor=cast(
                "AnchorKind",
                _enum_value(
                    _ANCHOR_KINDS,
                    raw.get("anchor", raw.get(_LEGACY_ANCHOR_KEY)),
                    f"{where}.anchor",
                    _HITBOX_DEFAULTS["anchor"],
                ),
            ),
            anchor_offset=_pair_of_floats(
                raw.get("anchor_offset", _HITBOX_DEFAULTS["anchor_offset"]),
                f"{where}.anchor_offset",
            ),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid hitbox: {exc}") from exc


def _read_extra_hitboxes(raw: JsonValue, where: str) -> tuple[HitboxSpec, ...]:
    """Parse the optional ``extra_hitboxes`` list (empty when absent)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise GameplayDataError(f"{where}: 'extra_hitboxes' must be a list")
    return tuple(_read_hitbox_spec(entry, f"{where}[{index}]") for index, entry in enumerate(raw))


def _read_hitbox_keyframe(raw: JsonValue, where: str) -> HitboxKeyframe:
    """Parse one ``{"frame": N, "size": [...], "offset": [...]}`` sample."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: hitbox keyframe must be an object, got {raw!r}")
    reject_unknown(raw, _field_names(HitboxKeyframe), where)
    try:
        return HitboxKeyframe(
            frame=read_int(_required(raw, "frame", where), f"{where}.frame"),
            size=_pair_of_floats(_required(raw, "size", where), f"{where}.size"),
            offset=_pair_of_floats(_required(raw, "offset", where), f"{where}.offset"),
            angle=read_number(raw.get("angle", _KEYFRAME_DEFAULTS["angle"]), f"{where}.angle"),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid hitbox keyframe: {exc}") from exc


def _read_hitbox_keyframes(raw: JsonValue, where: str) -> tuple[HitboxKeyframe, ...]:
    """Parse the optional ``hitbox_keyframes`` list (empty when absent)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise GameplayDataError(f"{where}: 'hitbox_keyframes' must be a list")
    return tuple(
        _read_hitbox_keyframe(entry, f"{where}[{index}]") for index, entry in enumerate(raw)
    )


def _read_hitboxes(raw: JsonValue, where: str) -> tuple[HitboxSpec, ...]:
    if not isinstance(raw, list) or not raw:
        raise GameplayDataError(f"{where}: 'hitboxes' must be a non-empty list")
    return tuple(_read_hitbox_spec(entry, f"{where}[{index}]") for index, entry in enumerate(raw))


def _read_phase(raw: JsonValue, where: str) -> PhaseDefinition:
    """Parse one phase block into :class:`PhaseDefinition`."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: phase must be an object, got {raw!r}")
    hitboxes = raw.get("hitboxes")
    # The v2 ``hitboxes`` list already carries shape, angle, easing and anchor
    # per box, so mixing any of them alongside it is ambiguous rather than
    # merely redundant -- and the original guard-fou listed only the geometry
    # keys, silently dropping those four beside a ``hitboxes`` list.
    legacy_fields = frozenset(_LEGACY_HITBOX_FIELDS)
    reject_unknown(raw, _PHASE_JSON_FIELDS, where)
    if hitboxes is not None and legacy_fields.intersection(raw):
        raise GameplayDataError(
            f"{where}: 'hitboxes' cannot be combined with legacy hitbox fields "
            f"({', '.join(sorted(legacy_fields.intersection(raw)))})"
        )
    try:
        boxes: tuple[HitboxSpec, ...]
        if hitboxes is None:
            primary = HitboxSpec(
                size=_pair_of_floats(_required(raw, "hitbox_size", where), f"{where}.hitbox_size"),
                offset=_pair_of_floats(
                    _required(raw, "hitbox_offset", where), f"{where}.hitbox_offset"
                ),
                keyframes=_read_hitbox_keyframes(
                    raw.get("hitbox_keyframes"), f"{where}.hitbox_keyframes"
                ),
                shape=cast(
                    "ShapeKind",
                    _enum_value(
                        _SHAPE_KINDS,
                        raw.get("hitbox_shape"),
                        f"{where}.hitbox_shape",
                        _HITBOX_DEFAULTS["shape"],
                    ),
                ),
                angle=read_number(
                    raw.get("hitbox_angle", _HITBOX_DEFAULTS["angle"]),
                    f"{where}.hitbox_angle",
                ),
                easing=cast(
                    "EasingKind",
                    _enum_value(
                        _EASING_KINDS,
                        raw.get("hitbox_easing"),
                        f"{where}.hitbox_easing",
                        _HITBOX_DEFAULTS["easing"],
                    ),
                ),
                anchor=cast(
                    "AnchorKind",
                    _enum_value(
                        _ANCHOR_KINDS,
                        raw.get("hitbox_anchor"),
                        f"{where}.hitbox_anchor",
                        _HITBOX_DEFAULTS["anchor"],
                    ),
                ),
                anchor_offset=_pair_of_floats(
                    raw.get("hitbox_anchor_offset", _HITBOX_DEFAULTS["anchor_offset"]),
                    f"{where}.hitbox_anchor_offset",
                ),
            )
            extras = _read_extra_hitboxes(raw.get("extra_hitboxes"), f"{where}.extra_hitboxes")
            boxes = (primary, *extras)
        else:
            boxes = _read_hitboxes(hitboxes, f"{where}.hitboxes")
        return PhaseDefinition(
            startup_frames=read_int(
                _required(raw, "startup_frames", where), f"{where}.startup_frames"
            ),
            active_frames=read_int(
                _required(raw, "active_frames", where), f"{where}.active_frames"
            ),
            recovery_frames=read_int(
                _required(raw, "recovery_frames", where), f"{where}.recovery_frames"
            ),
            boxes=boxes,
            hit=_read_hit(_required(raw, "hit", where), f"{where}.hit"),
            reset_targets=read_bool(
                raw.get("reset_targets", _PHASE_DEFAULTS["reset_targets"]), f"{where}.reset_targets"
            ),
            cancel_into=tuple(
                MoveId(name)
                for name in read_strings(
                    raw.get("cancel_into", _PHASE_DEFAULTS["cancel_into"]),
                    f"{where}.cancel_into",
                )
            ),
            cancel_on_hit=read_bool(
                raw.get("cancel_on_hit", _PHASE_DEFAULTS["cancel_on_hit"]), f"{where}.cancel_on_hit"
            ),
            launches=_read_launch(raw.get("launches"), f"{where}.launches"),
            auto_into=_read_auto_into(raw.get("auto_into"), where),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid phase value: {exc}") from exc


def _read_auto_into(raw: JsonValue, where: str) -> MoveId | None:
    """An automatic continuation is a move name, or ``None``."""
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw:
        raise GameplayDataError(f"{where}.auto_into: expected a move name")
    return MoveId(raw)


def _read_launch(raw: JsonValue, where: str) -> str | None:
    """A shot name from ``src/simulation/entities/shots.py``, or ``None``."""
    if raw is None:
        return None
    from src.simulation.entities.shots import SHOTS

    if raw not in SHOTS:
        raise GameplayDataError(f"{where}: unknown shot {raw!r} (expected one of {sorted(SHOTS)})")
    return str(raw)


def _read_stances(raw: JsonValue, where: str) -> tuple[Stance, ...]:
    """Parse the ``stances`` whitelist, defaulting to ground only.

    A single string is accepted for the common one-stance case, since
    ``"stances": "air"`` is what a designer writes for a single-entry move and
    forcing them into a list of one is friction with no payoff.
    """
    if raw is None:
        return cast("tuple[Stance, ...]", _ATTACK_DEFAULTS["stances"])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise GameplayDataError(
            f"{where}.stances: expected a stance name or a non-empty list of them, got {raw!r}"
        )
    stances: list[Stance] = []
    for value in raw:
        if value not in _STANCES:
            raise GameplayDataError(
                f"{where}.stances: unknown stance {value!r} (expected one of {', '.join(_STANCES)})"
            )
        stances.append(_STANCES[value])
    return tuple(stances)


def read_attack_definition(raw: JsonValue, where: str) -> AttackDefinition:
    """Parse one attack block into :class:`AttackDefinition`."""
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}: attack must be an object, got {raw!r}")
    reject_unknown(raw, _field_names(AttackDefinition), where)
    raw_phases = _required(raw, "phases", where)
    if not isinstance(raw_phases, list) or not raw_phases:
        raise GameplayDataError(f"{where}: 'phases' must be a non-empty list")
    try:
        return AttackDefinition(
            phases=tuple(
                _read_phase(phase, f"{where}.phases[{index}]")
                for index, phase in enumerate(raw_phases)
            ),
            cooldown=read_number(_required(raw, "cooldown", where), f"{where}.cooldown"),
            stances=_read_stances(raw.get("stances"), where),
            animation=str(raw.get("animation", _ATTACK_DEFAULTS["animation"])),
            vertical_lunge=read_number(
                raw.get("vertical_lunge", _ATTACK_DEFAULTS["vertical_lunge"]),
                f"{where}.vertical_lunge",
            ),
            lock_direction=read_bool(
                raw.get("lock_direction", _ATTACK_DEFAULTS["lock_direction"]),
                f"{where}.lock_direction",
            ),
            combo_reset=read_bool(
                raw.get("combo_reset", _ATTACK_DEFAULTS["combo_reset"]), f"{where}.combo_reset"
            ),
            chargeable=read_bool(
                raw.get("chargeable", _ATTACK_DEFAULTS["chargeable"]), f"{where}.chargeable"
            ),
            max_charge_time=read_number(
                raw.get("max_charge_time", _ATTACK_DEFAULTS["max_charge_time"]),
                f"{where}.max_charge_time",
            ),
            charge_move_multiplier=read_number(
                raw.get("charge_move_multiplier", _ATTACK_DEFAULTS["charge_move_multiplier"]),
                f"{where}.charge_move_multiplier",
            ),
            uninterruptible=read_bool(
                raw.get("uninterruptible", _ATTACK_DEFAULTS["uninterruptible"]),
                f"{where}.uninterruptible",
            ),
            invincible=read_bool(
                raw.get("invincible", _ATTACK_DEFAULTS["invincible"]), f"{where}.invincible"
            ),
            lunge_speed_multiplier=read_number(
                raw.get("lunge_speed_multiplier", _ATTACK_DEFAULTS["lunge_speed_multiplier"]),
                f"{where}.lunge_speed_multiplier",
            ),
            attack_move_multiplier=read_number(
                raw.get("attack_move_multiplier", _ATTACK_DEFAULTS["attack_move_multiplier"]),
                f"{where}.attack_move_multiplier",
            ),
            follow_ups=_read_follow_ups(raw.get("follow_ups"), where),
        )
    except (TypeError, ValueError) as exc:
        raise GameplayDataError(f"{where}: invalid attack value: {exc}") from exc


def _read_follow_ups(raw: JsonValue, where: str) -> tuple[tuple[AttackButton, MoveId], ...]:
    """Parse ``{"slash_high": "high_2", "beat_low": "kick_1"}`` into press/move pairs."""
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise GameplayDataError(f"{where}.follow_ups: expected an object, got {raw!r}")
    pairs: list[tuple[AttackButton, MoveId]] = []
    for button, move in raw.items():
        try:
            pressed = AttackButton(button)
        except ValueError:
            names = ", ".join(repr(member.value) for member in AttackButton)
            raise GameplayDataError(
                f"{where}.follow_ups: {button!r} is not one of {names}"
            ) from None
        if not isinstance(move, str) or not move:
            raise GameplayDataError(f"{where}.follow_ups.{button}: expected a move name")
        pairs.append((pressed, MoveId(move)))
    return tuple(pairs)


def read_attacks_file(path: str | Path) -> dict[str, dict[MoveId, AttackDefinition]]:
    """Load every named attack set from an ``attacks.json`` file."""
    raw = read_json_object(path, SUPPORTED_ATTACK_VERSIONS)
    reject_unknown(raw, frozenset({"version", "sets"}), str(path))
    raw_sets = _required(raw, "sets", str(path))
    if not isinstance(raw_sets, dict):
        raise GameplayDataError(f"{path}: 'sets' must be an object")
    sets: dict[str, dict[MoveId, AttackDefinition]] = {}
    for set_name, raw_attacks in raw_sets.items():
        if not isinstance(raw_attacks, dict):
            raise GameplayDataError(f"{path}#{set_name}: attack set must be an object")
        # Comment keys, at either level: JSON has no comments, so an
        # underscore prefix is the conventional way to park one in a data file.
        # They are inert, so they are dropped rather than read as an attack --
        # refusing them would push designers to strip their own annotations
        # before committing, and a data file nobody dares annotate is one
        # nobody tunes.
        if set_name.startswith("_"):
            continue
        raw_attacks = {
            name: value for name, value in raw_attacks.items() if not name.startswith("_")
        }
        if not raw_attacks:
            raise GameplayDataError(f"{path}#{set_name}: attack set must name at least one attack")
        sets[set_name] = {
            MoveId(name): read_attack_definition(definition, f"{path}#{set_name}.{name}")
            for name, definition in raw_attacks.items()
        }
    return sets
