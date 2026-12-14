"""Per-scene inspector state. All references to actors are short lived."""

from collections import deque
from typing import TYPE_CHECKING

import pygame

from src.application.debug.commands import binding
from src.application.debug.history import History
from src.presentation.rendering.camera import Camera
from src.presentation.ui.debug.inspector import ACCENT, SECOND, Inspector
from src.presentation.ui.debug.timeline import inspect_rows, timeline_rows
from src.presentation.ui.world_overlay.navigation import draw_contacts, draw_navigation
from src.shared.debug_keys import INSPECT
from src.shared.input_actions import InputAction
from src.simulation.entities.entity import Entity
from src.simulation.level.level import Level

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext


def identity(actor: Entity) -> str:
    return f"{getattr(actor, 'enemy_type', 'player')} · {actor.id}"


def state(actor: Entity) -> str:
    return actor.state_machine.current_state_name or "-"


class DebugSession:
    def __init__(self) -> None:
        self.active = False
        self.selected = ""
        self.compare = ""
        self.focus = True
        self.page = "Info"
        self.view = Inspector()
        self.history = History()
        self.messages: deque[str] = deque(maxlen=8)
        self.last_error: str | None = None
        self.states: dict[str, tuple[str, str, int]] = {}
        self.rects: dict[str, pygame.FRect] = {}
        self.actors: dict[str, str] = {}

    def report(self, game: SceneContext, message: str) -> None:
        self.messages.appendleft(message)
        game.notice(message, seconds=2.5)

    def advance(self, level: Level, dt: float) -> bool:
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
        return [
            f"# {identity(actor)}",
            f"{previous} > {current}   {level.tick - start} ticks",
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
            [("page/" + p, p) for p in ("Fight", "Body")],
        ]
        rows = self.rows(level)
        title = f"{self.page}    {self.actors.get(self.selected, '-')}"
        if self.page in ("AI", "Nav", "Time", "Fight", "Body"):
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
                        draw_contacts(
                            game.ui.renderer.surface, level.camera, current, tuple(history.records)
                        )
                    else:
                        draw_navigation(game.ui.renderer.surface, level.camera, current)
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
