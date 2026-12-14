"""Gameplay scene: one level, its deaths, its transitions."""

from __future__ import annotations

import logging
from time import perf_counter_ns
from typing import TYPE_CHECKING

import pygame

from src.application.debug.commands import export_selected
from src.application.debug.export import export_message, initial_actors
from src.application.debug.scenarios import LAB_ID, LabControls, Scenario, build_scenario
from src.application.debug.session import DebugSession
from src.application.level_factory import build_level
from src.application.scene import Scene
from src.platform.input.event_router import InputDevice, RoutedInput
from src.presentation.rendering.camera import Camera
from src.presentation.ui.menu_model import MenuAction
from src.presentation.ui.ui_manager import UIManager
from src.shared.colors import Colors
from src.shared.debug_keys import LAYERS as _OVERLAY_TOGGLES
from src.shared.input_actions import InputAction
from src.simulation.level.level import Level
from src.simulation.settings import Debug, Gameplay

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext


#: Debug-only freeze key (F6): holds the simulation still so floating
#: label cards can be read, while rendering keeps running.
#: The window lost the keyboard, or was put away: the player is not looking.
_AWAY_EVENTS = frozenset({pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED})

_FREEZE_KEY = pygame.K_F6

#: Debug-only single-step key (F7): while frozen, advance exactly one tick
#: so sweep ghosts and attack phases stay readable at full speed otherwise.
_STEP_KEY = pygame.K_F7

#: Debug-only attack-replay key (F8): loops the last (or first) showcase
#: attack while the player is idle, for overlay/timeline inspection.
_REPLAY_KEY = pygame.K_F8
_EXPORT_KEY = pygame.K_F9
_PANEL_FOCUS_KEY = pygame.K_F10
_PANEL_LAYOUT_KEY = pygame.K_F11

#: Mouse events the debug panels may consume (``×`` clicks and drag & drop);
#: anything else reaches the level untouched.
_PANEL_MOUSE_EVENTS = (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION)


class GameplayScene(Scene):
    """Run a ``Level`` and trigger the end transitions.

    Transitions:
    - exit flag reached → next level (or menu if last level);
    - ``Gameplay.MAX_DEATHS`` deaths → Game Over scene;
    - ESC → pause (the scene is frozen on the stack).
    - F6 (debug only) → freeze the simulation in place to inspect the
      debug label cards; rendering keeps running.
    - F7 (debug only, while frozen) → advance exactly one simulation tick.
    - F8 (debug only) → toggle looping the last showcase attack.

    Mouse events are offered to the debug panels first (debug only): a click
    on their ``×`` hides that panel and a drag moves it, until F5 resets the
    whole set.
    """

    opaque = True
    is_backdrop = True

    def __init__(self, game: SceneContext, level_id: int = 0, level: Level | None = None) -> None:
        """``level`` allows injecting a Level in tests (no TMX)."""
        super().__init__(game)
        self.debug = DebugSession()
        self.lab_controls: LabControls | None = None
        self.level_id = level_id
        self.level: Level | None = level
        self.frozen = False
        self._step_pending = False
        self._trace_pending = False
        #: One message per session: a hint that repeats every frame is a
        #: permanent overlay, which is the thing it was warning against.
        self._dead_key_notice_shown = False

    def enter(self) -> None:
        if self.level is None:
            if self.level_id == LAB_ID and Debug.is_enabled():
                self.load_scenario(Scenario())
            else:
                self._load_level()

    def load_scenario(self, scenario: Scenario) -> None:
        if not Debug.is_enabled() or self.level_id != LAB_ID:
            raise RuntimeError("Only available in the debug lab")
        target = self.game.render_target
        controls = LabControls(self.game.input_manager)
        controls.keyboard = pygame.key.get_pressed
        ui = self.game.world_overlay(target)
        level = build_scenario(scenario, self.game.gameplay_data, controls, target, ui)
        self.debug = DebugSession()
        self.debug.active = True
        self.debug.page = "Lab"
        self.debug.scenario = scenario
        self.debug.tape.initial = initial_actors(level)
        self.debug.draft = scenario
        self.debug.sync(level)
        self.lab_controls = controls
        self.level = level
        self.frozen = True
        self._step_pending = self._trace_pending = False

    def _load_level(self) -> None:
        # The level draws into the render target, never into the window: the
        # target has a fixed size whatever the player's video settings say.
        target = self.game.render_target
        level_data = self.game.level_manager.get(self.level_id)
        camera = Camera.for_target(target)
        overlay = self.game.world_overlay(target)
        self.level = build_level(
            target,
            level_data,
            self.game.input_manager,
            level_id=self.level_id,
            events=self.game.events,
            gameplay_data=self.game.gameplay_data,
            overlay=overlay,
            asset_port=self.game.assets,
            camera=camera,
            tuning=self.game.tuning,
            held_keys=pygame.key.get_pressed,
        )

    def update(self, delta_time: float) -> None:
        if self.level is None:
            raise RuntimeError("GameplayScene has no level loaded")
        if self.frozen and Debug.is_enabled():
            if not self._step_pending:
                return  # debug freeze: the frame still renders, the sim holds still
            self._step_pending = False
        if self.debug.active and Debug.is_enabled():
            if self.debug.advance(self.level, delta_time):
                self.frozen = True
                self.debug.page = "Time"
                self.debug.view.scroll = 0
        else:
            self.level.update(delta_time)
        self._trace_pending = True
        if Debug.is_enabled():
            self.debug.after_tick(self.game, self.level)

        if self.lab_controls is not None:
            self.debug.tape.record(self.level, self.lab_controls, delta_time)
            return
        if self.level.exit_reached:
            self._advance_level()
        elif self.level.deaths >= Gameplay.MAX_DEATHS:
            self.game.scene_manager.navigator.push_game_over(self.level_id)

    def finish_frame(self) -> None:
        self.debug.history.frame += 1
        if self._trace_pending and self.level is not None:
            self.level.gameplay_loop.flush_combat_trace()
            self._trace_pending = False

    def _advance_level(self) -> None:
        next_id = self.game.level_manager.next_id(self.level_id)
        if next_id is None:
            self.game.scene_manager.navigator.switch_to_victory(self.level_id)
        else:
            self.game.scene_manager.navigator.switch_to_gameplay(next_id)

    def handle_event(self, event: pygame.event.Event) -> None:
        if Debug.is_enabled() and self.level is not None:
            self.debug.note_edge(event, self.game)
            action = self.debug.event(event, self.level)
            if action is not None:
                self._inspect(action)
                return
        if self._route_to_panels(event):
            return
        if (
            self.debug.active
            and event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and Debug.is_enabled()
        ):
            self.debug.pick(event.pos)
            return
        if event.type in _AWAY_EVENTS:
            self._pause_while_away()
            return
        if event.type == pygame.KEYDOWN and self.level is not None:
            self._handle_gameplay_key(event.key)

    def _inspect(self, action: str) -> None:
        if action.startswith("lab/") and self.lab_controls is not None:
            key = action[4:]
            if key == "load":
                self.load_scenario(self.debug.draft)
            elif key == "reset" and self.debug.scenario:
                self.load_scenario(self.debug.scenario)
            elif key == "menu":
                self.game.navigator.switch_to_menu()
            else:
                self.debug.draft = self.debug.draft.change(key, self.game.gameplay_data)
            return
        if action == "export" and self.level is not None:
            image = self.game.render_target if self.debug.include_image else None
            profiler = self.debug.measuring
            start = perf_counter_ns() if profiler else 0
            self.debug.last_export = export_message(self.debug, self.level, image)
            if profiler:
                profiler.elapsed("Export", start)
            self.debug.report(self.game, self.debug.last_export)
            return
        if action == "picture":
            self.debug.include_image = not self.debug.include_image
            return
        self.debug.action(action)
        if self.debug.history.index is not None:
            self.frozen = True
            self._step_pending = False

    def _pause_while_away(self) -> None:
        """The player left the window: stop the level on the pause page.

        A level that keeps running behind another window is one the player comes
        back to dead. Not in debug mode, where looking away -- at a log, at an
        editor -- is half of what the session is, and coming back to a pause
        page every time would be the tool getting in the way.
        """
        if self.level is None or Debug.is_enabled():
            return
        self._pause()

    def _pause(self) -> None:
        self.game.scene_manager.navigator.push_pause(self.level_id)

    def handle_routed(self, routed_input: RoutedInput) -> str | None:
        if self._pauses(routed_input):
            self._pause()
            return MenuAction.BACK
        # Everything else the router sends here is None, and that is the whole
        # point: the menu keys are the player keys (the arrows, Space, Escape
        # and Q are bound on both sides), so this screen holds an arrow without
        # being heard once per menu auto-repeat. The silence is its report, not
        # a mute it had to ask for.
        return None

    @staticmethod
    def _pauses(routed_input: RoutedInput) -> bool:
        """Start on a pad; Escape or a right click otherwise.

        Not the pad's Back button: B is an attack in the game, and pausing on it
        stopped the game on the first light attack.
        """
        if routed_input.action is InputAction.UI_PAUSE:
            return True
        return (
            routed_input.action is InputAction.UI_BACK
            and routed_input.device is not InputDevice.GAMEPAD
        )

    def set_surface(self, surface: pygame.Surface) -> None:
        """Adopt a new render target, after the render scale changed.

        The window never comes through here: a resize leaves the target
        untouched, which is the whole reason the target exists.
        """
        if self.level is not None:
            # Validate the target before committing any of it. ``set_target``
            # below re-reads the density and raises on a target whose axes
            # disagree; assigning the surface first would leave the level and
            # renderer pointing at a surface the camera still refuses.
            Camera.for_target(surface)
            self.level.surface = surface
            self.level.renderer.set_surface(surface)
            # The camera has just re-read the density, so the baked planes have
            # to be repainted at that density before the next frame draws them.
            self.level.rebuild_baked_layers()

    def invalidate_baked_layers(self) -> None:
        if self.level is not None:
            self.level.invalidate_baked_layers()

    def set_ui_scale(self, scale: float) -> None:
        ui = self._ui
        if ui is not None:
            ui.set_ui_scale(scale)

    @property
    def _ui(self) -> UIManager | None:
        """The interface over the world, when this runtime has one.

        The application layer is where ``core`` and ``ui`` meet, so this is
        the one place allowed to name :class:`UIManager` concretely -- the
        renderer and the level go through the ``WorldOverlay`` port instead.
        ``None`` until the first level built it (``Game.world_overlay``).
        """
        return self.game.ui

    def _handle_panel_tools_key(self, key: int) -> bool:
        if self.level is None:
            return False
        if key == _EXPORT_KEY:
            self.debug.report(self.game, export_selected(self.game, self.level))
            return True
        if key == _PANEL_FOCUS_KEY:
            ui = self._ui
            if ui is not None:
                ui.cycle_compact_panel()
            return True
        if key == _PANEL_LAYOUT_KEY:
            ui = self.game.ui
            if ui is not None:
                ui.compact_panels = not ui.compact_panels
                logger.info("Debug panels: %s layout", "compact" if ui.compact_panels else "full")
            return True
        return False

    def _handle_gameplay_key(self, key: int) -> None:
        if self.level is None:
            return
        if not Debug.is_enabled():
            self._explain_dead_key(key)
            return
        if key == _FREEZE_KEY:
            self.debug.history.index = None
            self.frozen = not self.frozen
            self._step_pending = False
            return
        if key == _STEP_KEY and self.frozen:
            self._step_pending = True
            return
        if key == _REPLAY_KEY:
            replay = self.level.spawn_system.toggle_attack_replay()
            self.debug.report(self.game, f"F8 · Loop {replay or 'off'}")
            return
        if self._handle_panel_tools_key(key):
            return
        toggle = _OVERLAY_TOGGLES.get(key)
        ui = self._ui
        if toggle is not None and ui is not None:
            ui.world_ui.toggle(toggle)
            if toggle == "panels":
                ui.reset_debug_panels()

    #: What each function key is for, for the one message that names them all.
    _KEY_PURPOSE = {
        _FREEZE_KEY: "hold the simulation still",
        _STEP_KEY: "advance one tick while frozen",
        _REPLAY_KEY: "loop an attack",
        _EXPORT_KEY: "export an attack",
        _PANEL_FOCUS_KEY: "cycle the debug panels",
        _PANEL_LAYOUT_KEY: "panel layout",
    }

    def _explain_dead_key(self, key: int) -> None:
        """Say, once, that the debug keys need the flag.

        Every F-key in this class is debug-only, and without ``--debug`` they
        were *silent*: no overlay, no log, no hint. A key that does nothing and
        says nothing cannot be told from a key that is broken, and the honest
        answer here was to name the flag rather than to make the whole overlay
        unconditional -- which would put a frame counter's worth of panels in
        front of a player who asked for none.
        """
        if not (key in _OVERLAY_TOGGLES or key in self._KEY_PURPOSE):
            return
        if self._dead_key_notice_shown:
            return
        self._dead_key_notice_shown = True
        purpose = self._KEY_PURPOSE.get(key, "toggle the overlay")
        self.game.notice(
            f"F-keys are debug-only -- {purpose}",
            "Start with:  python main.py --debug",
        )

    def _route_to_panels(self, event: pygame.event.Event) -> bool:
        """Let the debug panels swallow a mouse event (``×``, drag & drop).

        Only while the panels are actually painted: their registered rects
        outlive the frame that drew them, so routing clicks while the layer
        is off would let an invisible panel eat gameplay input. Non-mouse
        events return at once, before the level is even touched.
        """
        if event.type not in _PANEL_MOUSE_EVENTS:
            return False
        if self.level is None or not Debug.is_enabled():
            return False
        # Duck-typed levels (tests) may not carry a renderer at all.
        ui = self._ui
        if ui is None or not ui.world_ui.layers.get("panels", True):
            return False
        return bool(ui.handle_panel_event(event))

    def draw(self, surface: pygame.Surface) -> None:
        if self.level is None:
            raise RuntimeError("GameplayScene has no level loaded")
        profiler = self.debug.measuring if Debug.is_enabled() else None
        start = perf_counter_ns() if profiler else 0
        clock = self.game.clock
        fps = clock.get_fps() if clock else 0.0
        frame_time = clock.get_time() if clock else 0.0
        alpha = self.game.render_alpha()
        if Debug.is_enabled():
            self.debug.prepare(self.game, self.level)
        self.level.draw(
            fps,
            scene_host=self.game,
            frame_time=frame_time,
            alpha=alpha,
        )
        # Always-on player gauges (UI-7): drawn last so the HUD stays on top of
        # the world and of the debug panels, and never hidden by F5. Nothing is
        # declared about them any more: the next frame erases the whole target,
        # so a shrinking bar or an expiring combo cannot leave a stripe behind.
        ui = self._ui
        if ui is None:
            return
        # Inside the part of the target the window shows: under the zoom fit
        # the rest is cropped off, and the gauges anchored to its corners with it.
        with ui.drawing_within(self.game.shown_area):
            ui.draw_hud(self.level.player)
            notice = self.game.notice_lines
            if notice:
                ui.hud.draw_notice(notice)
            if self.frozen:
                self._draw_frozen_tag()
        if Debug.is_enabled():
            if profiler:
                profiler.draw(start, getattr(self.level.renderer, "frame_debug_ms", {}))
                start = perf_counter_ns()
            self.debug.draw(self.game, self.level)
            if profiler:
                profiler.elapsed("Inspector", start)

    def _draw_frozen_tag(self) -> None:
        """Paint a red FROZEN marker, top-center, while the sim is held."""
        assert self.level is not None  # draw() already guarantees a level
        ui = self._ui
        if ui is None:
            return
        surface = ui.renderer.surface
        tag = ui.renderer.render_text("FROZEN", ui.renderer.title_font, Colors.red)
        center = surface.get_width() // 2
        phase = getattr(getattr(self.level.player, "render_hints", None), "alert_phase", None)
        if phase and phase != "infiltration":
            banner_width = ui.renderer.title_font.size(phase.upper())[0]
            center -= (banner_width + tag.get_width()) // 2 + 12
        box = tag.get_rect(midtop=(center, 10))
        pygame.draw.rect(surface, (13, 21, 34), box.inflate(10, 6), border_radius=3)
        surface.blit(tag, box)
