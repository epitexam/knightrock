"""Per-scene inspector state. All references to actors are short lived."""

from collections import deque
from textwrap import wrap
from typing import TYPE_CHECKING
from uuid import uuid4

import pygame

from src.application.debug.commands import binding
from src.application.debug.export import MAX_STEPS, Tape
from src.application.debug.history import History, coordinates
from src.application.debug.profiling import Profiler
from src.application.debug.scenarios import Scenario
from src.presentation.rendering.camera import Camera
from src.presentation.ui.debug.inspector import ACCENT, SECOND, Inspector
from src.presentation.ui.debug.timeline import inspect_rows, timeline_rows
from src.presentation.ui.world_overlay.navigation import draw_contacts, draw_navigation
from src.shared.debug_keys import INSPECT
from src.shared.debug_records import TickTimes
from src.shared.input_actions import InputAction
from src.simulation.data.provider import GameplayData
from src.simulation.entities.entity import Entity
from src.simulation.level.level import Level
from src.simulation.level.level_check import validate_level_data
from src.simulation.level.map_objects import playable_objects
from src.simulation.level.world_builder import OBJECT_FACTORIES

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext


def identity(actor: Entity) -> str:
    return f"{getattr(actor, 'enemy_type', 'player')} · {actor.id}"


def state(actor: Entity) -> str:
    return actor.state_machine.current_state_name or "-"


def map_report(level: Level, data: GameplayData) -> list[str]:
    problems = validate_level_data(
        level.level_data,
        frozenset(data.enemies),
        frozenset(name for name, profile in data.enemies.items() if profile.boss is not None),
        OBJECT_FACTORIES.names(),
    )
    return [
        "# Validation",
        *("! " + p for p in problems),
        f"{len(problems)} issues",
        "# Objects / world coordinates",
        *(f"{obj.name}   {obj.x:g}, {obj.y:g}" for _, obj in playable_objects(level.level_data)),
    ]


class DebugSession:
    def __init__(self) -> None:
        self.active = False
        self.selected = ""
        self.compare = ""
        self.focus = True
        self.page = "Info"
        self.view = Inspector()
        self.history = History()
        self.profiler: Profiler | None = None
        self.session_id = uuid4().hex
        self.tape = Tape()
        self.include_image = False
        self.last_export = ""
        self.scenario: Scenario | None = None
        self.draft = Scenario()
        self.map_rows: list[str] | None = None
        self.messages: deque[str] = deque(maxlen=8)
        self.last_error: str | None = None
        self.last_tick = -1
        self.states: dict[str, tuple[str, str, int]] = {}
        self.rects: dict[str, pygame.FRect] = {}
        self.actors: dict[str, str] = {}

    def report(self, game: SceneContext, message: str) -> None:
        self.messages.appendleft(message)
        game.notice(message, seconds=2.5)

    @property
    def measuring(self) -> Profiler | None:
        return self.profiler if self.active and self.profiler and not self.profiler.paused else None

    def advance(self, level: Level, dt: float) -> bool:
        profile = self.measuring
        if profile is None:
            return self._advance(level, dt)
        times = TickTimes()
        level.gameplay_loop.tick_times = times
        try:
            return self._advance(level, dt)
        finally:
            level.gameplay_loop.tick_times = None
            profile.tick(times)

    def _advance(self, level: Level, dt: float) -> bool:
        actor = next((a for a in level.groups.fighters if a.id == self.selected), None)
        if actor is None:
            level.update(dt)
            return False
        return self.history.update(level, actor, dt, self.compare)

    def after_tick(self, game: SceneContext, level: Level) -> None:
        error = getattr(getattr(level, "spawn_system", None), "last_error", None)
        if error and self.last_error != error:
            self.report(game, error)
        self.last_error = error
        if self.active:
            self.sync(level)

    def sync(self, level: Level) -> None:
        if level.tick < self.last_tick or level.resume_after_tick:
            self.states.clear()
        self.last_tick = level.tick
        self.actors = {a.id: identity(a) for a in level.groups.fighters}
        self.states = {key: item for key, item in self.states.items() if key in self.actors}
        for actor in level.groups.fighters:
            current = state(actor)
            last = self.states.get(actor.id)
            if last is None or current != last[1]:
                self.states[actor.id] = (last[1] if last else "-", current, level.tick)
        if not self.selected and self.actors:
            self.select(
                next((key for key in self.actors if key != level.player.id), level.player.id)
            )

    def select(self, key: str) -> None:
        if key != self.selected:
            self.history.clear()
            self.selected = key
            if self.compare == key:
                self.compare = ""
            self.view.scroll = 0

    def cycle(self, by: int) -> None:
        ids = list(self.actors)
        if ids:
            index = ids.index(self.selected) if self.selected in ids else -1
            self.select(ids[(index + by) % len(ids)])

    def note_edge(self, event: pygame.event.Event, game: SceneContext) -> None:
        if not self.active or getattr(game, "settings", None) is None:
            return
        bindings = game.settings.bindings.gameplay
        if event.type == pygame.KEYDOWN:
            for action, key in bindings.keyboard.items():
                if key == event.key:
                    self.history.edges.append(f"Key down {action.value}")
        elif event.type == pygame.JOYBUTTONDOWN:
            for action, button in bindings.gamepad_buttons.items():
                if button == event.button:
                    self.history.edges.append(f"Pad down {action.value}")

    def event(self, event: pygame.event.Event, level: Level) -> str | None:
        if event.type == pygame.KEYDOWN and event.key == INSPECT:
            self.active = not self.active
            self.view.bounds.size = (0, 0)
            if self.active:
                self.sync(level)
            return ""
        if not self.active:
            return None
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_PAGEUP, pygame.K_PAGEDOWN):
            self.view.move(4 if event.key == pygame.K_PAGEDOWN else -4)
            return ""
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            return self.view.hit(event.pos)
        return None

    def pick(self, point: tuple[int, int]) -> None:
        matches = [key for key, rect in self.rects.items() if rect.collidepoint(point)]
        if matches:
            index = matches.index(self.selected) + 1 if self.selected in matches else 0
            self.select(matches[index % len(matches)])

    def action(self, command: str) -> None:
        self.history.action(command)
        if command in ("prev", "next"):
            self.cycle(1 if command == "next" else -1)
        elif command == "pin":
            self.compare = "" if self.compare else self.selected
            if self.compare:
                self.cycle(1)
        elif command == "focus":
            self.focus = not self.focus
        elif command in ("profile", "profile/reset"):
            if self.profiler and command == "profile":
                self.profiler.paused = not self.profiler.paused
            else:
                self.profiler = Profiler()
        elif command == "close":
            self.active = False
        elif command.startswith("pick/"):
            self.select(command[5:])
            self.page = "Info"
        elif command.startswith("page/"):
            self.page = command[5:]
            self.view.scroll = 0

    def prepare(self, game: SceneContext, level: Level) -> None:
        ui = game.ui
        if ui is None:
            return
        ui.world_ui.lab_player = level.player.id if self.scenario else ""
        ui.world_ui.focus_ids = (
            frozenset(filter(None, (self.selected, self.compare)))
            if self.active and self.focus
            else frozenset()
        )
        if getattr(game, "settings", None) is not None:
            ui.throw_key = binding(game, InputAction.THROW)

    def _highlight(self, game: SceneContext, level: Level) -> None:
        self.rects.clear()
        if not isinstance(level.camera, Camera) or game.ui is None:
            return
        for actor in level.groups.fighters:
            project = getattr(level.renderer, "shown_hitbox", None)
            rect = level.camera.apply(actor.hitbox) if project is None else project(actor)
            self.rects[actor.id] = rect
            if actor.id in (self.selected, self.compare):
                color = ACCENT if actor.id == self.selected else SECOND
                pygame.draw.rect(
                    game.ui.renderer.surface, color, rect.inflate(6, 6), 2, border_radius=4
                )

    def _summary(self, level: Level, actor: Entity) -> list[str]:
        previous, current, start = self.states[actor.id]
        phase = getattr(actor.combat.state, "sub_state", None)
        target = actor.render_hints.search_goal
        if target is None and getattr(getattr(actor, "perception", None), "visible", False):
            target = actor.render_hints.sight_point
        return [
            f"# {identity(actor)}",
            f"{previous} > {current}   {level.tick - start} ticks",
            f"Phase {getattr(phase, 'value', '-')}   target {coordinates(target)}",
            f"HP {actor.health:g}/{actor.max_health:g}   {'right' if actor.facing_right else 'left'}",
            f"POS  {actor.hitbox.centerx:.1f}   {actor.hitbox.centery:.1f}",
            f"VEL  {actor.velocity.x:.1f}   {actor.velocity.y:.1f}",
            "Contact  "
            + (
                ", ".join(
                    side
                    for side in ("floor", "left", "right", "ceiling")
                    if actor.on_surface.get(side, False)
                )
                or "air"
            ),
        ]

    def rows(self, level: Level) -> list[str]:
        rows = []
        for key in (self.selected, self.compare):
            if key:
                actor = next((a for a in level.groups.fighters if a.id == key), None)
                rows.extend(self._summary(level, actor) if actor else [f"! {key} left the level"])
        rows.extend(
            ["# Commands", f"F8 loop   {level.spawn_system.attack_replay or 'off'}", *self.messages]
        )
        return rows

    def _laboratory(
        self, game: SceneContext, level: Level, tools: list[list[tuple[str, str]]]
    ) -> list[str]:
        if self.scenario is None:
            if self.map_rows is None:
                self.map_rows = map_report(level, game.gameplay_data)
            return self.map_rows
        draft = self.draft
        data = game.gameplay_data
        tools.extend(
            [
                [("lab/layout", draft.layout), ("lab/profile", draft.profile)],
                [
                    ("lab/distance", f"{draft.distance}px"),
                    ("lab/count", f"x{draft.count}"),
                    ("lab/reverse", "left" if draft.reverse else "right"),
                ],
                [("lab/seed", f"Seed {draft.seed}"), ("lab/move", "Next move")],
                [("lab/load", "Apply"), ("lab/reset", "Reset"), ("lab/menu", "Menu")],
            ]
        )
        moves = data.enemies[draft.profile].moves
        return [
            "# Lab   click values to cycle",
            f"Running   {self.scenario.profile} / {self.scenario.layout}",
            "Pending changes" if draft != self.scenario else "Settings applied",
            f"Distance   {draft.spacing(data):g}px",
            f"Enemy count   {len(draft.positions(data)) - 1}",
            f"Range test   {moves[draft.move].name if moves else '-'}",
            "F6   run / pause    F7   step",
            "Reset   restart active scene",
        ]

    def draw(self, game: SceneContext, level: Level) -> None:
        if not self.active or game.ui is None:
            return
        self.sync(level)
        self._highlight(game, level)
        tools = [
            [
                ("prev", "<"),
                ("next", ">"),
                ("pin", "Unpin" if self.compare else "Pin"),
                ("focus", "Solo" if self.focus else "All"),
                ("close", "X"),
            ],
            [("page/" + p, p) for p in ("Info", "List", "AI", "Nav", "Time")],
            [
                ("page/" + p, p)
                for p in ("Fight", "Body", "Lab" if self.scenario else "Map", "File", "Perf")
            ],
        ]
        rows = self.rows(level)
        title = f"{self.page}    {self.actors.get(self.selected, '-')}"
        if self.page in ("AI", "Nav", "Time", "Fight", "Body"):
            title, rows = self._timeline(game.ui.renderer.surface, level, tools, title)
        if self.page in ("Map", "Lab"):
            rows = self._laboratory(game, level, tools)
        if self.page == "Perf":
            tools.append(
                [("profile", "Pause" if self.measuring else "Start"), ("profile/reset", "Restart")]
            )
            rows = [
                f"Actors {len(self.actors)} · history {len(self.history.records)} / 300",
                f"Discarded {self.history.dropped}",
            ]
            rows.extend(
                self.profiler.rows()
                if self.profiler
                else ["Start to collect timings", "Closing Tab pauses measurement"]
            )
        if self.page == "File":
            tools.append(
                [("export", "Export"), ("picture", "PNG on" if self.include_image else "PNG off")]
            )
            rows = [
                "# Local incident",
                f"History  {len(self.history.records)} ticks",
                f"Discarded  {self.history.dropped}",
            ]
            if self.scenario:
                rows.append(f"Recorded  {len(self.tape.steps)} / {MAX_STEPS}")
                if self.tape.incomplete:
                    rows.append("! " + self.tape.incomplete)
            rows.append(
                "Replay from start" if self.tape.playable(self, level) else "Diagnostic report only"
            )
            rows.extend(wrap(self.last_export, 34))
        if self.page == "List":
            rows = ["# Select an actor"]
            ids = list(self.actors)
            index = ids.index(self.selected) if self.selected in ids else 0
            for key in (ids[index:] + ids[:index])[:5]:
                tools.append([("pick/" + key, self.actors[key])])
        self.view.draw(
            game.ui.renderer,
            game.shown_area,
            title,
            rows,
            tools,
        )

    def _timeline(
        self, surface: pygame.Surface, level: Level, tools: list[list[tuple[str, str]]], title: str
    ) -> tuple[str, list[str]]:
        history = self.history
        tools.append(
            [
                ("trigger", history.triggers[history.trigger]),
                ("arm", "Armed" if history.armed else "Arm"),
                ("paths", "Paths +" if history.paths else "Paths -"),
            ]
        )
        tools.append(
            [
                ("back_event", "<<"),
                ("back", "-1"),
                ("live", "Live"),
                ("forward", "+1"),
                ("forward_event", ">>"),
            ]
        )
        current = history.current()
        rows = ["Waiting for a tick · F7 to step"]
        if current:
            title += f"   T{current.tick}" + (" · past" if history.index is not None else "")
            rows = (
                timeline_rows(history.records, current, history.dropped)
                if self.page == "Time"
                else inspect_rows(current, self.page)
            )
            if history.paths and isinstance(level.camera, Camera):
                if self.page in ("Fight", "Body"):
                    draw_contacts(surface, level.camera, current, tuple(history.records))
                else:
                    draw_navigation(surface, level.camera, current)
        return title, rows
