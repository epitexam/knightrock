"""Unified offensive-contact pipeline.

Every offensive producer (melee, projectiles, hazards, contact damage)
emits :class:`OffensiveBox` records; this system runs the shared pipeline:

1. broadphase: ``EntityGrid.near`` over the emitted geometry (exhaustive
   over the target sequence when no grid is given);
2. narrowphase: swept attack/contact geometry vs swept target geometry
   for melee, projectiles and moving hazards, with the legacy discrete
   contact-damage path retained;
3. resolve: ``HitResolver`` for melee and projectile boxes, direct
   ``receive_damage`` for hazard/contact boxes (legacy semantics: no
   attacker ``CombatPort``, configurable ``interrupt``, no global hit-stop).

Producers keep their own bookkeeping (contact memory, single-hit release,
guard-event drain) through ``record_contact`` and the returned
:class:`ContactOutcome`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import cast

import pygame

from src.shared.debug_records import Pair, TickProbe
from src.simulation.combat.combatant_protocol import AttackerPort, Combatant, DamageResult
from src.simulation.combat.frame_data import HitProperties
from src.simulation.combat.hit_resolver import HitResolver
from src.simulation.combat.shapes import (
    ShapeKind,
    SweptShape,
    shape_aabb_intersects,
    swept_intersects_aabb,
)
from src.simulation.level.systems.combat_trace import CombatTrace, HitCandidate
from src.simulation.physics.entity_grid import EntityGrid
from src.simulation.physics.spatial_hash import SpatialHashMember
from src.simulation.settings import Combat as CombatSettings
from src.simulation.settings import Finisher as FinisherSettings
from src.simulation.settings import Guard as GuardSettings
from src.simulation.settings import Rush as RushSettings

__all__ = [
    "CombatMetrics",
    "ContactOutcome",
    "ContactSystem",
    "GuardEvent",
    "ImpactEvent",
    "OffensiveBox",
    "ZoneContact",
]


@dataclass
class OffensiveBox:
    """One offensive contact emitted by a producer.

    ``box`` is the discrete current geometry; ``swept`` is the whole-tick
    geometry used for broadphase/narrowphase. Projectiles and moving hazards
    populate it from their previous/current rectangles. ``record_contact`` is
    called with the *target* once a hit landed, so a producer can remember it
    (and release itself).

    **Mutable, and split by lifetime.** The geometry is per-tick and is
    rewritten in place by a producer that keeps the box across ticks (the
    hazard and contact-damage systems, whose producers are static); ``hit`` and
    the per-producer fields are per-producer and are written once. It used to
    be frozen, which was never enforced by anything -- no caller hashes a box
    or puts one in a set -- and only made the construction expensive, since a
    frozen dataclass assigns each field through ``object.__setattr__``.
    Producers that build a fresh box every tick (melee, projectiles) are
    unaffected; they just do not get to skip the work.
    """

    box: pygame.FRect
    swept: tuple[pygame.FRect, ...]
    hit: HitProperties
    faction: str | None
    owner_id: str
    can_contact: Callable[[str], bool]
    swept_shapes: tuple[SweptShape, ...] = ()
    kind: str = "melee"
    attacker: AttackerPort | Combatant | None = None
    charge_mult: float = 1.0
    interrupt: bool = True
    stop_after_first: bool = False
    accept: Callable[[Combatant], bool] | None = None
    record_contact: Callable[[Combatant], None] | None = None

    @property
    def debug_source(self) -> str:
        if self.kind == "projectile":
            return getattr(self.attacker, "shooter_id", None) or self.owner_id
        return self.owner_id


@dataclass
class CombatMetrics:
    """Per-tick counters exposed to tests and debug tooling."""

    pairs_tested: int = 0
    overlaps: int = 0
    contacts: int = 0


@dataclass(frozen=True)
class GuardEvent:
    """Render-only outcome of an exchange, drained once per tick by the game loop.

    ``kind`` is ``"guard"`` (a guard stopped the hit), ``"stun"`` (the
    target's stun gauge filled), ``"doom"`` (the target waits for the death
    blow), ``"dodge"`` (a dark step) or ``"clash"`` (two attacks cancelled).
    """

    kind: str
    target: Combatant
    point: tuple[float, float] | None = None
    """Where the guard was struck, so the FX spawn at the contact and not at
    the middle of the defender. None when the outcome has no single contact
    point, as a clash between two attackers does not."""


@dataclass(frozen=True)
class ImpactEvent:
    """Render-only record of a hit that took health off its target.

    What the shake of a hit is drawn from: how hard it was, and whether it
    killed.
    """

    strength: float
    """The hit's knockback magnitude, charge included, in px/s."""
    killed: bool = False
    executed: bool = False
    """The hit killed a stunned target outright."""


def _contact_point(box: OffensiveBox, target: Combatant) -> tuple[float, float] | None:
    """The middle of the overlap between an attack box and its target.

    Falls back to the target's own centre when the two do not overlap in
    their stored rectangles, which a swept or moving attack can produce.
    """
    hitbox = target.hitbox
    overlap = box.box.clip(hitbox)
    if overlap.width <= 0.0 or overlap.height <= 0.0:
        return (hitbox.centerx, hitbox.centery)
    return (overlap.centerx, overlap.centery)


@dataclass
class ContactOutcome:
    """Aggregated result of one :meth:`ContactSystem.resolve` pass."""

    metrics: CombatMetrics = field(default_factory=CombatMetrics)
    guard_events: list[GuardEvent] = field(default_factory=list)
    impact: float = 0.0
    hit_stop: float = 0.0
    impact_events: list[ImpactEvent] = field(default_factory=list)


@dataclass(frozen=True)
class ZoneContact:
    """One landed contact with the hurt zone that absorbed it."""

    owner_id: str
    target_id: str
    zone_index: int
    zone_mult: float
    kind: str = "melee"


def _hit_stop(hit: HitProperties, magnitude: float) -> float:
    """How long a landed melee hit freezes the world, in seconds.

    The hit's own ``hit_stop`` when the data gives one; otherwise a base plus
    a share of the damage and of the knockback, so a jab barely stops the
    world and a launcher holds it.
    """
    if hit.hit_stop is not None:
        return hit.hit_stop
    return (
        CombatSettings.HITSTOP_BASE
        + hit.damage * CombatSettings.HITSTOP_DAMAGE_FACTOR
        + magnitude * CombatSettings.HITSTOP_KNOCKBACK_FACTOR
    )


def _zone_vulnerable(zone_tags: tuple[str, ...], hit_tags: tuple[str, ...]) -> bool:
    """Whether a zone is hittable by a hit carrying ``hit_tags``.

    Zone tags are invulnerability categories; matching hit categories make
    that zone invulnerable.
    """
    if not zone_tags or not hit_tags:
        return True
    return not set(zone_tags).intersection(hit_tags)


def _target_swept_zones(target: Combatant) -> tuple[pygame.FRect, ...]:
    """Per-zone swept rectangles; the discrete hurtbox when there are none."""
    return target.swept_hurtboxes() or (target.hurtbox,)


def _zone_mults(target: Combatant) -> tuple[float, ...]:
    """Per-zone damage multipliers."""
    return target.hurtbox_mult


def _zone_tags(target: Combatant) -> tuple[tuple[str, ...], ...]:
    """Per-zone reserved invulnerability tags."""
    return target.hurtbox_tags


def _is_valid_target(box: OffensiveBox, target: Combatant) -> bool:
    """Target eligibility: not the owner, alive, enemy faction, contact."""
    if target.is_dead:
        return False
    if target.id == box.owner_id:
        return False
    if box.faction is not None and target.faction == box.faction:
        return False
    return bool(box.can_contact(target.id))


def _eligible(box: OffensiveBox, target: Combatant) -> bool:
    """Broadphase + producer filter (``accept``) applied before narrowphase."""
    if not _is_valid_target(box, target):
        return False
    return box.accept is None or bool(box.accept(target))


class _TargetGeometry:
    """A target's swept geometry, once per box *kind*, for one resolve call.

    Which rectangle a target is tested against is a function of the producer
    and the target and of nothing else: a projectile's box is tested against
    the swept hurtbox, a hazard's against the swept pushbox, and everything
    else against the plain hitbox. So on the shipped level, where thirty-five
    hazard boxes are resolved against one entity, the target's swept pushbox
    was being rebuilt thirty-five times a tick for a value that can have
    changed at most once -- measured at 0.85 us a call, 25 us a tick, and
    thrown away every time.

    A buffer rather than a plain ``dict`` so the whole cache is one attribute
    read in the hot path, and reset at the top of every :meth:`resolve` for
    the same reason ``_candidates_buffer`` is: it cannot outlive the call that
    filled it, so an ``id()`` in it cannot be recycled onto another object.

    Flushed the moment a contact lands, which is the only thing in the resolve
    loop that can touch the target. Nothing here writes a target's geometry
    today -- knockback goes to ``velocity`` and the movement system spends that
    on the next tick -- so the flush is belt and braces for a producer that
    grows a side effect later, and it costs a ``dict.clear()`` on the rare
    frames where something is actually hit.
    """

    __slots__ = ("_boxes",)

    def __init__(self) -> None:
        self._boxes: dict[tuple[str, int], pygame.FRect] = {}

    def reset(self) -> None:
        self._boxes.clear()

    def for_box(self, box: OffensiveBox, target: Combatant) -> pygame.FRect:
        """The rectangle this box's kind tests ``target`` against."""
        key = (box.kind, id(target))
        cached = self._boxes.get(key)
        if cached is None:
            cached = _swept_target_box(box, target)
            self._boxes[key] = cached
        return cached


def _swept_target_box(box: OffensiveBox, target: Combatant) -> pygame.FRect:
    """The rectangle a box of this kind tests the target against.

    A projectile meets the swept hurtbox, a hazard the swept pushbox, anything
    else the plain pushbox.
    """
    if box.kind == "projectile":
        return target.swept_hurtbox()
    if box.kind == "hazard":
        return target.swept_pushbox()
    return target.hitbox


def _shape_swept_intersects(shape: SweptShape, target: pygame.FRect) -> bool:
    if shape.current.kind is ShapeKind.AABB:
        return False
    if shape.previous is None:
        return shape_aabb_intersects(shape.current, target)
    return swept_intersects_aabb(shape.previous, shape.current, target)


def _generic_hit(box: OffensiveBox, target_box: pygame.FRect) -> bool:
    """Whether a projectile, hazard or body box touches ``target_box``.

    A box with a round (or otherwise non-rectangular) shape is judged on that
    shape alone, as melee already is: its rectangle is only the shape's bounding
    box, and testing it too made a saw hurt from the empty corners of its frame.
    """
    advanced = [shape for shape in box.swept_shapes if shape.current.kind is not ShapeKind.AABB]
    if advanced:
        return any(_shape_swept_intersects(shape, target_box) for shape in advanced)
    return any(swept.colliderect(target_box) for swept in box.swept)


def _first_vulnerable_zone(
    target: Combatant,
    swept_boxes: tuple[pygame.FRect, ...],
    hit_tags: tuple[str, ...] = (),
    swept_shapes: tuple[SweptShape, ...] = (),
    rejected: list[int] | None = None,
) -> tuple[int, float] | None:
    """First vulnerable zone touched by any swept attack box.

    Zones are tested in order; the first vulnerable zone overlapping a swept
    box wins.
    """
    zones = _target_swept_zones(target)
    mults = _zone_mults(target)
    tags = _zone_tags(target)
    has_advanced = any(shape.current.kind is not ShapeKind.AABB for shape in swept_shapes)
    has_aabb = any(shape.current.kind is ShapeKind.AABB for shape in swept_shapes)
    for index, zone in enumerate(zones):
        advanced_hit = any(_shape_swept_intersects(shape, zone) for shape in swept_shapes)
        if not advanced_hit:
            if has_advanced and not has_aabb:
                continue
            if not any(box.colliderect(zone) for box in swept_boxes):
                continue
        zone_tags = tags[index] if index < len(tags) else ()
        if not _zone_vulnerable(zone_tags, hit_tags):
            if rejected is not None:
                rejected.append(index)
            continue
        return index, mults[index] if index < len(mults) else 1.0
    return None


class ContactSystem:
    """Shared broadphase, narrowphase and resolve for offensive producers.

    ``metrics`` reflects the last :meth:`resolve` call (fed back to the
    producer via :class:`ContactOutcome`); ``tick_metrics`` accumulates
    across every producer of the current tick and is what the debug panel
    reads. Call :meth:`begin_tick` once per simulation tick to reset the
    accumulator when a single instance is shared by all four producers.
    """

    def __init__(self) -> None:
        self.metrics: CombatMetrics = CombatMetrics()
        self.tick_metrics: CombatMetrics = CombatMetrics()
        self.impact: float = 0.0
        self.hit_stop: float = 0.0
        self.guard_events: list[GuardEvent] = []
        self.impact_events: list[ImpactEvent] = []
        #: Contacts landed this resolve, with their absorbing zone.
        self.debug_probe: TickProbe | None = None
        self.zone_contacts: list[ZoneContact] = []
        #: Optional Axe G dump; enabled only under DEBUG + DEBUG_COMBAT_DUMP.
        self.trace = CombatTrace(enabled=CombatTrace.is_enabled())
        self._nearby: list[SpatialHashMember] = []
        self._candidates_buffer: list[Combatant] = []
        self._target_geometry = _TargetGeometry()
        self._seen: set[int] = set()
        #: Same-tick reuse of the target tuple and index map. Ghosts are still
        #: recomputed per resolve: a fighter may start dodging mid-tick.
        self._resolve_targets_source: Iterable[Combatant] | None = None
        self._resolve_target_list: tuple[Combatant, ...] = ()
        self._resolve_order: dict[int, int] = {}

    def begin_tick(self) -> None:
        """Reset the per-tick metric accumulator (shared-instance wiring)."""
        self.tick_metrics = CombatMetrics()
        self.zone_contacts = []
        self._resolve_targets_source = None
        self.trace.begin_tick()

    def resolve(
        self,
        boxes: Iterable[OffensiveBox],
        targets: Iterable[Combatant],
        entity_grid: EntityGrid | None = None,
    ) -> ContactOutcome:
        """Run broadphase, narrowphase and resolve for every box.

        Boxes are processed in producer order and targets keep the order of
        the passed sequence (broadphase results are re-sorted to match), so
        hit resolution stays deterministic with and without a grid.
        """
        self.metrics = CombatMetrics()
        self.impact = 0.0
        self.hit_stop = 0.0
        self.guard_events = []
        self.impact_events = []
        # zone_contacts accumulates across producers of the same tick
        # (cleared only by begin_tick), mirroring tick_metrics.
        self._target_geometry.reset()
        if targets is not self._resolve_targets_source:
            self._resolve_targets_source = targets
            self._resolve_target_list = tuple(targets)
            self._resolve_order = {
                id(target): index for index, target in enumerate(self._resolve_target_list)
            }
        target_list = self._resolve_target_list
        order = self._resolve_order
        ghosts = tuple(target for target in target_list if target.dodge_ghost is not None)

        for box in boxes:
            if ghosts and box.attacker is not None:
                self._resolve_ghosts(box, ghosts)
            for target in self._candidates(box, target_list, order, entity_grid):
                if not self._pair(box, target):
                    continue
                if box.stop_after_first:
                    break

        self.tick_metrics.pairs_tested += self.metrics.pairs_tested
        self.tick_metrics.overlaps += self.metrics.overlaps
        self.tick_metrics.contacts += self.metrics.contacts
        return ContactOutcome(
            metrics=self.metrics,
            guard_events=self.guard_events,
            impact=self.impact,
            hit_stop=self.hit_stop,
            impact_events=self.impact_events,
        )

    def _pair(self, box: OffensiveBox, target: Combatant) -> bool:
        probe = self.debug_probe
        watching = probe is not None and probe.watches(box.debug_source, target.id)
        health = target.health if watching else 0.0
        self.metrics.pairs_tested += 1
        zone = None
        previous = len(self.zone_contacts)
        if box.kind == "melee":
            rejected: list[int] | None = [] if watching else None
            contact = _first_vulnerable_zone(
                target, box.swept, box.hit.tags, box.swept_shapes, rejected
            )
            if contact is None:
                if watching:
                    self._observe(
                        box,
                        target,
                        None,
                        rejected[0] if rejected else None,
                        health,
                        "zone protected" if rejected else "no overlap",
                    )
                return False
            self.metrics.overlaps += 1
            self._target_geometry.reset()
            zone = contact[0]
            result = self._resolve_melee(box, target, *contact)
        else:
            target_box = self._target_geometry.for_box(box, target)
            if not _generic_hit(box, target_box):
                if watching:
                    self._observe(box, target, None, None, health, "no overlap")
                return False
            self.metrics.overlaps += 1
            self._target_geometry.reset()
            result = self._resolve_generic(box, target)
        if watching:
            self._observe(box, target, result, zone, health, "refused")
        if self.trace.enabled and len(self.zone_contacts) > previous:
            self._trace(box, result)
        return True

    def _observe(
        self,
        box: OffensiveBox,
        target: Combatant,
        result: DamageResult | None,
        zone: int | None,
        health: float,
        status: str,
    ) -> None:
        probe = self.debug_probe
        if probe is None:
            return
        if result is not None:
            if result.guarded:
                status = "guard"
            elif result.evaded:
                status = "evaded"
            elif result.applied:
                status = "hit"
            else:
                status = result.refusal_code or "refused"
        if len(probe.pairs) >= 16:
            probe.missed += 1
            return
        area = target.hitbox
        probe.pairs.append(
            Pair(
                box.debug_source,
                target.id,
                box.kind,
                status,
                zone,
                target.health - health,
                tuple((b.x, b.y, b.w, b.h) for b in box.swept[:8]),
                (area.x, area.y, area.w, area.h),
            )
        )

    def _trace(self, box: OffensiveBox, result: DamageResult | None) -> None:
        last = self.zone_contacts[-1]
        self.trace.record(
            HitCandidate(
                tick=self.trace.tick,
                level_tick=self.trace.level_tick,
                kind=last.kind,
                owner_id=last.owner_id,
                target_id=last.target_id,
                box_count=len(box.swept),
                zone_index=last.zone_index,
                zone_mult=last.zone_mult,
                pairs_tested=self.metrics.pairs_tested,
                overlaps=self.metrics.overlaps,
                contacts=self.metrics.contacts,
                guarded=bool(result and result.guarded),
                damage=box.hit.damage,
                shape_kind=next(
                    (
                        shape.current.kind.value
                        for shape in box.swept_shapes
                        if shape.current.kind is not ShapeKind.AABB
                    ),
                    "aabb",
                ),
            )
        )

    def _resolve_ghosts(self, box: OffensiveBox, ghosts: tuple[Combatant, ...]) -> None:
        """An attack that reaches the place a dodge just left is a perfect dodge.

        The dodger is long gone from its ghost, so the broadphase would not
        offer it to the box: the ghosts are tested apart, against every box
        thrown by a fighter. Hazards and body contact have no attacker and
        make no perfect dodge.
        """
        for target in ghosts:
            ghost = target.dodge_ghost
            if ghost is None or not _is_valid_target(box, target):
                continue
            if any(swept.colliderect(ghost) for swept in box.swept) and target.on_hit_evaded():
                self._record_perfect_dodge(target)

    def _candidates(
        self,
        box: OffensiveBox,
        targets: tuple[Combatant, ...],
        order: dict[int, int],
        entity_grid: EntityGrid | None,
    ) -> list[Combatant]:
        """Broadphase with caller-owned buffers and stable target order.

        A grid that decided it was not worth indexing is treated as no grid at
        all, not as a grid that returns everything. The two are not the same
        cost: the unfiltered path skips the candidate sort, which at a small
        roster is the most expensive thing left in here.
        """
        if entity_grid is None or not entity_grid.indexed:
            self._candidates_buffer.clear()
            self._candidates_buffer.extend(target for target in targets if _eligible(box, target))
            return self._candidates_buffer
        self._nearby.clear()
        self._seen.clear()
        for swept in box.swept:
            entity_grid.append_near(swept, self._nearby, self._seen)
        self._nearby.sort(key=lambda member: order.get(id(member), len(order)))
        self._candidates_buffer.clear()
        self._candidates_buffer.extend(
            target
            for member in self._nearby
            if id(member) in order and _eligible(box, target := cast(Combatant, member))
        )
        return self._candidates_buffer

    def _resolve_melee(
        self, box: OffensiveBox, target: Combatant, zone_index: int, zone_mult: float
    ) -> DamageResult | None:
        """Melee hit: shared resolver, per-zone damage, global hit-stop."""
        # Decide and apply as two explicit stages: a caller that needs the
        # outcome before the world reacts reads `DamageOutcome` directly.
        attacker = box.attacker
        if attacker is None:
            return None
        outcome = HitResolver.decide(
            attacker=cast(AttackerPort, attacker),
            target=target,
            hit=box.hit,
            charge_multiplier=box.charge_mult,
            zone_mult=zone_mult,
        )
        result = HitResolver.apply(outcome)
        if result.evaded:
            self._record_perfect_dodge(target)
        if not (result.applied or result.guarded):
            return result
        if box.record_contact is not None:
            box.record_contact(target)
        self.metrics.contacts += 1
        self.zone_contacts.append(
            ZoneContact(
                owner_id=box.owner_id,
                target_id=target.id,
                zone_index=zone_index,
                zone_mult=zone_mult,
                kind=box.kind,
            )
        )
        if result.guarded:
            self.guard_events.append(GuardEvent("guard", target, _contact_point(box, target)))
            self.hit_stop = max(self.hit_stop, GuardSettings.GUARD_HITSTOP)
            if box.attacker is not None:
                cast(Combatant, box.attacker).on_deflected(target.hitbox.centerx)
            return result
        magnitude = pygame.math.Vector2(box.hit.knockback.power).length() * box.charge_mult
        self.impact = max(self.impact, magnitude)
        self.hit_stop = max(self.hit_stop, self._freeze(box.hit, magnitude, result))
        if result.applied:
            self._record_impact(target, magnitude, result)

        return result

    def _resolve_generic(self, box: OffensiveBox, target: Combatant) -> DamageResult:
        """Projectile/hazard/contact hit, keeping their legacy semantics.

        A projectile box resolves through ``HitResolver`` (shared armor,
        stagger and finisher rules) but never drives global hit-stop or
        camera impact, exactly like the pre-P4 projectile path. Hazard and
        contact boxes carry no attacking ``CombatPort``: they apply their
        configured damage and knockback directly.
        """
        if box.attacker is not None:
            result = HitResolver.resolve(
                attacker=cast(AttackerPort, box.attacker), target=target, hit=box.hit
            )
            if result.evaded:
                self._record_perfect_dodge(target)
            if not (result.applied or result.guarded):
                return result
            if result.guarded:
                self.guard_events.append(GuardEvent("guard", target, _contact_point(box, target)))
            if result.applied:
                magnitude = pygame.math.Vector2(box.hit.knockback.power).length()
                self._record_impact(target, magnitude, result)
        else:
            result = target.receive_damage(
                amount=box.hit.damage,
                source_center_x=box.box.centerx,
                knockback=box.hit.knockback,
                interrupt=box.interrupt,
            )
        self.metrics.contacts += 1
        self.zone_contacts.append(
            ZoneContact(
                owner_id=box.owner_id,
                target_id=target.id,
                zone_index=0,
                zone_mult=1.0,
                kind=box.kind,
            )
        )
        if box.record_contact is not None:
            box.record_contact(target)
        return result

    @staticmethod
    def _freeze(hit: HitProperties, magnitude: float, result: DamageResult) -> float:
        """How long the hit stops the world: its own weight, or what it did if longer."""
        if result.doomed:
            return FinisherSettings.DOOM_HITSTOP
        duration = _hit_stop(hit, magnitude)
        if result.killed:
            duration = max(duration, CombatSettings.KILL_HITSTOP)
        if result.executed:
            duration = max(duration, CombatSettings.EXECUTION_HITSTOP)
        return duration

    def _record_impact(self, target: Combatant, strength: float, result: DamageResult) -> None:
        """Note how hard a hit landed, for the shake, and the stun or the doom it caused."""
        self.impact_events.append(ImpactEvent(strength, result.killed, result.executed))
        if result.stunned:
            self.guard_events.append(GuardEvent("stun", target))
        if result.doomed:
            self.guard_events.append(GuardEvent("doom", target))

    def _record_perfect_dodge(self, target: Combatant) -> None:
        """A hit was dodged at the last moment: a short stop marks it."""
        self.hit_stop = max(self.hit_stop, RushSettings.HITSTOP)
        self.guard_events.append(GuardEvent("dodge", target))
