"""Freeze selected observations at the end of each fixed tick."""

import math
from collections import deque
from dataclasses import replace

from src.application.debug.combat import combat_record
from src.shared.debug_records import Point, TickProbe, TickRecord
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.entity import Entity
from src.simulation.level.level import Level
from src.simulation.states.enemy_states import EnemySearchState
from src.simulation.states.ledge_state import LedgeState


def coordinates(point: Point | None) -> str:
    return "-" if point is None else f"{point[0]:.1f}, {point[1]:.1f}"


def role(enemy: Enemy) -> str:
    board = enemy.role_coordinator
    return next(
        (r for r in ("flank", "blocker", "ranged") if board and board.holder(r) == enemy.id), "-"
    )


def perception_rows(enemy: Enemy, probe: TickProbe) -> tuple[str, ...]:
    p = enemy.perception
    memory = (p.last_known_x, p.last_known_y) if p.has_last_known else None
    hints = enemy.render_hints
    stimuli = [f"{s.modality.value} · {s.kind} {s.strength:.2f}" for s in p.stimuli[:4]]
    scores = probe.scores or hints.ai_scores
    return (
        f"# {p.phase.value}   {p.awareness:.2f}   {'visible' if p.visible else 'unseen'}",
        f"Eye    {coordinates(hints.sight_origin)}",
        f"{'Blocked' if hints.perception_blocked else 'Sample'}   {coordinates(hints.sight_point)}",
        f"Last   {coordinates(memory)}   {p.since_seen:.2f}s",
        *stimuli,
        f"# Squad   {enemy.role} / {role(enemy)}",
        f"Pending   {enemy.think_pending or '-'}   {enemy.think_reaction:.2f}s",
        f"Choice    {enemy.thought or '-'}   {enemy.think_commit:.2f}s",
        f"Executed  {enemy.state_machine.current_state_name}   {getattr(enemy.combat.state, 'attack_name', None) or '-'}",
        "# Scores" if probe.scores else "# Latest scores",
        *(f"{name}   {score:.3f}" for name, score in scores),
        *probe.options,
    )


def navigation_rows(enemy: Enemy, probe: TickProbe) -> tuple[str, ...]:
    nav = enemy.navigation
    step = nav.first
    rows = [
        f"# {probe.travel or '-'}   {enemy.state_machine.current_state_name}",
        f"Can jump  {enemy.can_jump}   reach {enemy.jump_range():.0f}px",
        f"Cooldown {nav.cooldown:.2f}s   retry {nav.retry:.2f}s",
        f"Goal   {coordinates(probe.goal or enemy.render_hints.search_goal)}",
        f"Feet   {coordinates(enemy.hitbox.midbottom)}",
        f"Support   {'floor' if enemy.on_surface['floor'] else 'air'}   flight {nav.flight_ticks}",
    ]
    if math.isfinite(enemy.tactical_x):
        rows.append(f"Tactical X   {enemy.tactical_x:.1f}")
    if step is not None:
        rows.append(f"Route   {step.kind.name} at {step.x:.1f} -> y {step.landing_y:.1f}")
    state = getattr(enemy.state_machine, "current_state", None)
    if isinstance(state, EnemySearchState):
        rows.extend(
            [
                f"Search center {state.anchor_x} / {state.anchor_y:.1f}",
                f"Time {state.timer:.2f}s   point {state.point_index}",
                f"Reserved {coordinates((state.search_target_x, state.search_target_y))}"
                if state.search_target_x is not None
                else "Sweep",
            ]
        )
        if enemy.belief_map is not None:
            belief = enemy.belief_map
            rows.append(f"Checked cells   {len(belief.searched)}")
            for key, age in sorted(belief.searched.items(), key=lambda item: item[1])[:4]:
                rows.append(f"Cell {coordinates(belief.center_of(key))}   {age:.1f}s")
    if isinstance(state, LedgeState):
        rows.append(f"Ledge hold   {state.hold_timer:.2f}s")
    for ally in enemy.allies():
        if ally.render_hints.search_goal is not None:
            rows.append(f"{ally.id} reserved {coordinates(ally.render_hints.search_goal)}")
        if len(rows) >= 24:
            break
    return tuple(rows)


def observe(
    actor: Entity, probe: TickProbe, tick: int, sequence: int, frame: int, hit_stop: bool
) -> TickRecord:
    enemy = actor if isinstance(actor, Enemy) else None
    tactical = enemy.tactical_x if enemy and math.isfinite(enemy.tactical_x) else None
    return TickRecord(
        tick,
        sequence,
        frame,
        actor.id,
        actor.hitbox.midbottom,
        actor.state_machine.current_state_name or "-",
        actor.on_surface["floor"],
        enemy.perception.visible if enemy else False,
        role(enemy) if enemy else "-",
        probe.goal or actor.render_hints.search_goal,
        tactical,
        tuple(probe.attempts),
        tuple(probe.events),
        perception_rows(enemy, probe) if enemy else (),
        navigation_rows(enemy, probe) if enemy else (),
        hit_stop,
    )


class History:
    triggers = (
        "Jump refused",
        "Ledge",
        "Repeat ledge",
        "Lost sight",
        "Role change",
        "Stuck",
        "Hit",
        "Refusal",
        "Interrupted",
        "guard",
        "evaded",
    )

    def __init__(self) -> None:
        self.records: deque[TickRecord] = deque(maxlen=300)
        self.sequence = 0
        self.dropped = 0
        self.index: int | None = None
        self.edges: deque[str] = deque(maxlen=12)
        self.frame = 0
        self.trigger = 0
        self.armed = False
        self.paths = True
        self.still = 0
        self.last_ledge: int | None = None

    def clear(self) -> None:
        self.records.clear()
        self.index = None
        self.last_ledge = None
        self.still = self.dropped = 0
        self.sequence += 1

    def action(self, command: str) -> None:
        if command == "trigger":
            self.trigger = (self.trigger + 1) % len(self.triggers)
            self.armed = False
        elif command == "arm":
            self.armed = not self.armed
        elif command == "paths":
            self.paths = not self.paths
        elif command.startswith("back") or command.startswith("forward"):
            self.browse(-1 if command.startswith("back") else 1, command.endswith("_event"))
        elif command == "live":
            self.index = None

    def current(self) -> TickRecord | None:
        if not self.records:
            return None
        return self.records[-1 if self.index is None else self.index]

    def browse(self, by: int, events: bool = False) -> None:
        if not self.records:
            return
        i = len(self.records) - 1 if self.index is None else self.index
        while 0 <= i + by < len(self.records):
            i += by
            if not events or self.records[i].events:
                break
        self.index = i

    def update(self, level: Level, actor: Entity, dt: float, other_id: str = "") -> bool:
        probe = TickProbe(actor.id, other_id)
        probe.events.extend(self.edges)
        self.edges.clear()
        before = actor.hitbox.midbottom
        health = actor.health
        tick = level.tick + int(level.resume_after_tick)
        if self.records and (
            level.resume_after_tick
            or self.records[-1].tick + 1 != tick
            or self.records[-1].actor_id != actor.id
        ):
            self.clear()
        stop = level.gameplay_loop.combat_system.in_hit_stop
        previous = actor.state_machine.current_state_name or "-"
        actor.debug_probe = probe
        contacts = level.gameplay_loop.contact_system
        contacts.debug_probe = probe
        try:
            level.update(dt)
        finally:
            actor.debug_probe = None
            contacts.debug_probe = None
        record = observe(actor, probe, tick, self.sequence, self.frame, stop)
        return self.append(combat_record(record, actor, level, probe, before, health), previous)

    def append(self, r: TickRecord, previous: str | None) -> bool:
        events = list(r.events)
        if previous != r.state:
            events.append(f"{previous} > {r.state}")
            if r.state == "ledge":
                events.append("Ledge")
                if self.last_ledge is not None and r.tick - self.last_ledge <= 120:
                    events.append("Repeat ledge")
                self.last_ledge = r.tick
        if r.attempts:
            events.append(
                "Launch" if any(t.result == "accepted" for t in r.attempts) else "Jump refused"
            )
        if self.records:
            self._changes(self.records[-1], r, events)
        if len(self.records) == self.records.maxlen:
            self.dropped += 1
        self.records.append(replace(r, events=tuple(events)))
        self.index = None
        if self.armed and self.triggers[self.trigger] in events:
            self.armed = False
            return True
        return False

    def _changes(self, old: TickRecord, r: TickRecord, events: list[str]) -> None:
        if (
            old.attack
            and r.attack != old.attack
            and r.state in ("hurt", "dead", "stunned", "death", "knockback")
        ):
            events.append("Interrupted")
        if old.visible and not r.visible:
            events.append("Lost sight")
        if old.role != r.role:
            events.append("Role change")
        if not old.grounded and r.grounded:
            events.append("Landed " + coordinates(r.position))
        if not r.hit_stop:
            stalled = (
                r.goal is not None
                and math.dist(r.position, r.goal) > 8
                and math.dist(old.position, r.position) < 0.1
            )
            self.still = self.still + 1 if stalled else 0
            if self.still == 60:
                events.append("Stuck")
