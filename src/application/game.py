import logging
import traceback
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import pygame
from pygame.joystick import JoystickType

from src.application.fatal_screen import show_fatal_error
from src.application.runtime_clock import FrameClock, PygameFrameClock
from src.application.runtime_config import RuntimeConfig
from src.application.save_game import SaveGame
from src.application.scene_manager import SceneManager
from src.application.scenes.fatal_error_scene import FatalErrorScene
from src.application.scenes.menu_scene import MenuScene
from src.application.screen import Screen
from src.application.settings_store import (
    MAX_FRAME_LIMIT,
    SettingsStore,
    UserSettings,
)
from src.platform.assets import shared_library
from src.platform.audio import AudioBus
from src.platform.input.event_router import EventRouter
from src.platform.input.input_bindings import InputBindings
from src.platform.input.input_manager import InputManager
from src.platform.input.input_provider import LocalInputProvider
from src.platform.resource_coordinator import ResourceCoordinator
from src.presentation import fx
from src.presentation.display import letterbox
from src.presentation.display.framing import DEFAULT_FRAMING
from src.presentation.display.letterbox import FitPolicy, density_for
from src.presentation.display.monitors import Monitor, Topology
from src.presentation.display.presentation import Presentation
from src.presentation.display.stage import Stage
from src.presentation.display.window_watch import DisplayChange, WindowWatch
from src.presentation.rendering.renderer import clear_shear_cache
from src.presentation.ui.ui_manager import UIManager
from src.shared.events import AppExitRequested, EventBus, LevelCompleted, LevelStarted, PlayerDied
from src.simulation.data.provider import GameplayData, load_gameplay_data
from src.simulation.level.level_manager import LEVEL_PATHS, LevelManager
from src.simulation.settings import Display, Simulation, Tuning

logger = logging.getLogger(__name__)

#: Ceiling a vsync frame may reach, as a runaway backstop only: a working vsync
#: paces below it. Never under ``MAX_FRAME_LIMIT``, so with vsync on the frame
#: limit is ignored (the menu says so) rather than becoming a second pacer.
DISPLAY_SAFETY_CEILING_FPS = max(Display.FPS * 4, MAX_FRAME_LIMIT)


class Game:
    """Application runtime: display, input, and the scene stack.

    The loop owns no gameplay state: :class:`SceneManager` holds the
    Menu/Play/Pause/GameOver scenes, and the loop feeds it fixed ticks, draws
    the stack into the render target and presents it once. Gameplay systems
    notify the app layer (UI, save, audio) through the synchronous
    :class:`EventBus`; subscribers must never mutate the simulation.
    """

    def __init__(
        self,
        save_path: Path | None = None,
        bindings_path: Path | None = None,
        frame_clock: FrameClock | None = None,
        config: RuntimeConfig | None = None,
    ) -> None:
        self.config = config if config is not None else RuntimeConfig.from_environment()
        #: The window, the picture drawn into it and the screens around it.
        self.screen = Screen()
        self.settings_store = SettingsStore(
            bindings_path if bindings_path is not None else self.config.settings_path
        )
        self.settings = self.settings_store.load()
        self.input_bindings = self.settings.bindings
        self.input_provider = LocalInputProvider(self.input_bindings)
        # The clock owns frame pacing, and the router's held-repeat cadence is
        # driven from the same elapsed time. Before this, repeats used a second
        # wall clock and their cadence followed the render rate.
        self.clock: FrameClock = frame_clock if frame_clock is not None else PygameFrameClock()
        self._elapsed = 0.0
        self.input_router = EventRouter(
            self.input_bindings,
            clock=lambda: self._elapsed,
            joystick_reader=lambda: self.joysticks,
            devices=self.input_provider.devices,
        )
        self.input_manager = InputManager(self.input_provider)
        # Gameplay data driven by JSON: attack sets, enemy
        # configs, player config and level registry. Falls back to the
        # historical in-code values when the JSON assets are absent.
        self.gameplay_data: GameplayData = load_gameplay_data()
        self.tuning = Tuning()
        # Owned here rather than fetched from a module-level singleton, so the
        # scene stack, the input dispatcher and every later audio subscriber
        # share one bus that a test can replace. Constructed before the mixer
        # exists: it stays silent until ``_initialize`` starts it.
        self.audio = AudioBus()
        self.level_manager = LevelManager(
            self.gameplay_data.levels if self.gameplay_data.levels else LEVEL_PATHS
        )
        # Every surface derived from the display format is invalidated through
        # one owner, including the renderer's shear cache the old path missed.
        self.resources = ResourceCoordinator(
            shared_library().clear,
            self.level_manager.invalidate,
            fx=fx.clear_frame_cache,
            renderer=clear_shear_cache,
            baked=lambda: self.scene_manager.invalidate_baked_layers(),
        )
        self._save_path = save_path if save_path is not None else self.config.save_path
        self.save_game = SaveGame.load(self._save_path)
        self.events = EventBus()
        # The one line in the application layer that knows the audio system
        # exists. It subscribes to the facts it answers, so the screens and the
        # dispatcher never name it.
        self.audio.attach(self.events)
        self._subscribe_notifications()
        self.scene_manager = SceneManager(self)
        #: The interface drawn over the world, built on the first level.
        #: See :meth:`world_overlay`.
        self.ui: UIManager | None = None
        self.running = True
        self._accumulator = 0.0
        self._settings_dirty = False
        #: A transient message for the player, with the seconds left on it.
        #: Empty when there is nothing to say. The only user-visible feedback
        #: the loop owns, which is why there is exactly one.
        self._notice: tuple[str, ...] = ()
        self._notice_ttl = 0.0
        #: The one-shot fatal screen: a second crash while it is up must not
        #: install another one and recurse into the handler.
        self._fatal_screen_shown = False
        #: Set by a terminal action on the fatal screen; ``None`` means the
        #: session ended normally and the process exits with 0.
        self._fatal_exit_code: int | None = None

    def quit(self) -> None:
        """Ask the loop to stop; scenes do not write ``running`` themselves."""
        self.running = False

    @property
    def joysticks(self) -> dict[int, JoystickType]:
        """A view of the pads owned by the input provider's device registry."""
        return self.input_provider.devices.as_dict()

    @joysticks.setter
    def joysticks(self, devices: dict[int, JoystickType]) -> None:
        self.input_provider.devices.replace(devices)

    def _subscribe_notifications(self) -> None:
        """Log the gameplay notifications (hook point for UI/audio/save)."""
        self.events.subscribe(LevelStarted, self._on_level_started)
        self.events.subscribe(PlayerDied, self._on_player_died)
        self.events.subscribe(LevelCompleted, self._on_level_completed)
        self.events.subscribe(AppExitRequested, self._on_app_exit_requested)

    def _on_app_exit_requested(self, event: AppExitRequested) -> None:
        """An empty scene stack is a request, not a command to the scene manager."""
        del event
        self.quit()

    @staticmethod
    def _on_level_started(event: LevelStarted) -> None:
        logger.info("Level %s started", event.level_id)

    def _on_player_died(self, event: PlayerDied) -> None:
        logger.info("Player died (death #%s)", event.deaths + 1)

    def _on_level_completed(self, event: LevelCompleted) -> None:
        """Persist progression: unlock the TMX-declared level (F8.1)."""
        logger.info("Level %s completed", event.level_id)
        self.save_game.last_level_id = event.level_id
        if event.unlock_level_id is not None and self.save_game.unlock(event.unlock_level_id):
            logger.info("Level %s unlocked", event.unlock_level_id)
        try:
            self.save_game.save(self._save_path)
        except OSError:
            logger.exception("Unable to persist the save at %s", self._save_path)

    def bootstrap(self) -> None:
        """Bring the runtime up: display, input-ready clock and the menu scene.

        Public so tests and the manual acceptance run share the real boot path
        instead of reimplementing part of it.
        """
        self.config.apply_sdl_hints()
        pygame.init()
        pygame.joystick.init()
        # After pygame.init(), and never fatal: a machine with no sound card
        # must still reach the menu.
        self.audio.initialize()

        self.initialize_display()
        pygame.display.set_caption(Display.TITLE)

        self._accumulator = 0.0
        # Level loading took an arbitrary amount of wall time; the first frame
        # must not bill all of it to the simulation. The clock measures the gap
        # since its own previous tick, so one tick here moves the baseline to
        # now and the next one bills a single frame.
        self.clock.tick(0)
        self.scene_manager.switch(MenuScene(self))

    def _initialize(self) -> None:
        """Backward-compatible alias for :meth:`bootstrap`."""
        self.bootstrap()

    # The display, as the scenes and the tests read it. Owned by ``screen``.

    @property
    def stage(self) -> Stage | None:
        return self.screen.stage

    @stage.setter
    def stage(self, value: Stage | None) -> None:
        self.screen.stage = value

    @property
    def presentation(self) -> Presentation | None:
        return self.screen.presentation

    @presentation.setter
    def presentation(self, value: Presentation | None) -> None:
        self.screen.presentation = value

    @property
    def window(self) -> WindowWatch:
        return self.screen.window

    @property
    def surface(self) -> pygame.Surface | None:
        """The window's surface, for window-level work only; scenes draw into
        ``presentation.surface``."""
        return None if self.stage is None else self.stage.surface

    @property
    def ui_scale(self) -> float:
        """The scale the interface is laid out at: the player's preference times the
        target's density, so the layout is written once in 1152x648 units.
        """
        if self.presentation is None:
            return self.settings.ui_scale
        return self.settings.ui_scale * self.presentation.density

    @property
    def shown_area(self) -> pygame.Rect | None:
        """The part of the target the window shows, in target pixels.

        All of it under bars or whole pixels; the centre under the zoom fit,
        which crops the picture to fill the window. ``None`` before a display.
        """
        if self.presentation is None:
            return None
        return pygame.Rect(self.presentation.picture.source)

    @property
    def render_target(self) -> pygame.Surface:
        """The surface every scene draws into."""
        return self.screen.target

    def _draw_target(self) -> pygame.Surface:
        """Deprecated alias for :attr:`render_target`."""
        return self.render_target

    def world_overlay(self, target: pygame.Surface) -> UIManager:
        """The interface drawn over the world, built once and kept.

        Owned here rather than by the renderer, for two reasons. The layering
        one: the application layer is where ``core`` and ``ui`` meet, and
        ``core`` importing ``ui`` is the dependency
        :mod:`src.presentation.rendering.overlay` exists to remove. The practical one:
        a level transition used to build a second interface and throw the
        first one away, which threw away every font it had cached, and font
        scanning is what those caches are for.

        The density is read with the same rule the camera uses -- the target's
        own, via ``density_for`` -- rather than measured a second way here.
        """
        if self.ui is None:
            self.ui = UIManager(
                target,
                density_for(target.get_size(), DEFAULT_FRAMING),
                # The panel scale is a constructor argument, not a call after:
                # this is the first time the overlay exists, so anything applied
                # earlier found nothing to apply itself to. That is why a saved
                # preference used to come back as the right number in the menu
                # and the wrong size on screen.
                self.settings.panel_scale,
            )
        return self.ui

    def _forget_the_window_preference(self) -> None:
        """The player resized the window: their size wins over the stored one.

        The stored size goes back to ``None`` -- "follow the window" -- rather
        than to the measured size, so the file records that the player stopped
        choosing a size, not how big their panel was that day.
        """
        if self.settings.window_size is None:
            return
        logger.info("The window was resized; the stored window size no longer applies")
        self.settings = self.settings.with_video(window_size=None)
        self._persist_settings()

    def _asked_window_size(self) -> tuple[int, int] | None:
        return self.screen.asked_size(self.settings)

    def topology(self, *, refresh: bool = False) -> Topology:
        """The machine's displays, cached between polls."""
        return self.screen.topology(refresh=refresh)

    def monitor(self) -> Monitor:
        """The screen the game is built on: the window's, else the primary (Rule W)."""
        return self.screen.monitor()

    def effective_fit(self) -> FitPolicy:
        """The fit in force, as the presentation draws it and the menu reports it.

        Not ``settings.fit`` alone: see :func:`src.presentation.display.letterbox.effective_fit`.
        """
        return letterbox.effective_fit(self.settings.fit, self.settings.pixel_perfect)

    def initialize_display(self) -> None:
        """Build the window and the presentation, once.

        Public because the headless fixtures need the same construction the loop
        does, rather than half of it.
        """
        self.screen.open(
            self.screen.spec(self.settings),
            self.effective_fit(),
            self.settings.last_window_screen,
            self.settings.render_scale,
        )
        # Presentation clamps a scale that would leave the interface unreadable
        # on this window (e.g. a 0.5 preference saved on a 4K desk, reopened on
        # a small laptop). Adopt its decision as the setting so the file, the
        # Video row and the picture all agree from the first frame.
        assert self.presentation is not None
        if self.presentation.render_scale != self.settings.render_scale:
            logger.warning(
                "Render scale %s was reduced to %s for this window",
                self.settings.render_scale,
                self.presentation.render_scale,
            )
            self.settings = replace(self.settings, render_scale=self.presentation.render_scale)

    def _retarget(self) -> bool:
        """Refit the picture after the window changed size; follow it if the target is new.

        Returns whether the cascade already ran, so a caller changing several
        settings at once can avoid following the target a second time.
        """
        changed = self.screen.refit()
        if changed:
            self._follow_the_target()
        return changed

    def _rebuild_display(self) -> None:
        """Recreate the window for the settings, then follow the new target."""
        self.screen.rebuild(self.screen.spec(self.settings))
        self._follow_the_target()

    def _set_fullscreen(self, on: bool) -> None:
        """Cover the screen or leave it, then follow the new target."""
        self.screen.set_fullscreen(on)
        self._follow_the_target(invalidate=False)

    def _follow_the_target(self, *, invalidate: bool = True) -> None:
        """The one cascade for "the render target is a different surface now".

        A new window format leaves every converted surface stale, so the asset
        caches go (not on a fullscreen toggle, which keeps the format); then the
        scenes are pointed at the new target and the interface rescaled.
        """
        if invalidate:
            self._invalidate_assets()
        self.scene_manager.set_surface(self.screen.target)
        self.scene_manager.set_ui_scale(self.ui_scale)

    def toggle_fullscreen(self) -> None:
        """Alt+Enter, and the Video screen's row."""
        self.apply_settings(self.settings.with_video(fullscreen=not self.settings.fullscreen))

    def window_monitor(self) -> Monitor | None:
        """The screen the window is on, or ``None`` when nobody can say."""
        return self.screen.window_monitor()

    def _check_render_scale(self, settings: UserSettings) -> None:
        """Refuse a scale that would leave the interface unreadable."""
        if self.stage is None or self.presentation is None:
            return
        wanted_window = settings.window_size or self.presentation.window_size
        if not self.presentation.can_use_render_scale(settings.render_scale, wanted_window):
            raise pygame.error(
                "That render scale is too small for this window: the interface "
                "would not be readable."
            )

    def _apply_display_changes(self, previous: UserSettings, settings: UserSettings) -> bool:
        """Apply the window/fullscreen/fit part of a change; was the target followed?"""
        if self._window_signature(previous) != self._window_signature(settings):
            self._rebuild_display()
            return True
        if previous.fullscreen != settings.fullscreen:
            self._set_fullscreen(settings.fullscreen)
            return True
        if previous.pixel_perfect != settings.pixel_perfect or previous.fit != settings.fit:
            return self._retarget()
        return False

    def apply_settings(self, settings: UserSettings) -> None:
        """Apply new settings, doing only what the change touches.

        Size, vsync and fullscreen change the window; the fit changes the target; a
        frame limit touches neither; the interface scale follows. The file is
        written last and the in-memory state rolled back on failure, so a refused
        ``set_mode`` never leaves a file describing a window that does not exist.
        """
        self._check_render_scale(settings)
        previous = self.settings
        self.settings = settings
        self.input_bindings = settings.bindings
        self.input_router.set_bindings(self.input_bindings)
        self.input_provider.set_bindings(self.input_bindings)
        self._apply_panel_scale(settings)
        if self.stage is None or self.presentation is None:
            # Nothing to change the window, so there is nothing to fail first:
            # the write is the whole application.
            self._persist_settings()
            return
        # Before anything else, and unconditionally: the letterbox belongs to
        # the presentation, and a rebuild reads it. Setting it only on the branch
        # that does not touch the window is how the two drift apart -- a display
        # change and a sharpness change applied together left the presentation
        # snapping to whole pixels with the setting saying otherwise, which the
        # acceptance run caught and nothing else did.
        previous_fit = self.presentation.fit
        previous_scale = self.presentation.render_scale
        self.presentation.fit = self.effective_fit()
        scale_target_changed = False
        try:
            # The scale is not part of the if/elif chain below: a single call can
            # change it together with the fit (the Video screen's reset does),
            # and an `elif` would silently leave the picture scaled while the
            # settings -- and the label on the row -- said otherwise. Applying
            # it first also means a rebuild or a retarget fits the new target.
            if previous.render_scale != settings.render_scale:
                scale_target_changed = self.presentation.set_render_scale(settings.render_scale)
                if not scale_target_changed:
                    raise pygame.error("The render scale could not be applied")
            followed = self._apply_display_changes(previous, settings)
            if scale_target_changed and not followed:
                self._follow_the_target()
            self.scene_manager.set_ui_scale(self.ui_scale)
        except Exception:
            self.settings = previous
            self._apply_panel_scale(previous)
            self.presentation.fit = previous_fit
            self.presentation.set_render_scale(previous_scale)
            # The fit and the scale have to be rolled back in the picture as
            # well as in the settings: restoring the fields alone leaves the
            # target fitted for the settings we just refused.
            if self.screen.is_open and self.screen.refit():
                self._follow_the_target()
            self.input_bindings = previous.bindings
            self.input_router.set_bindings(previous.bindings)
            self.input_provider.set_bindings(previous.bindings)
            raise
        self._persist_settings()

    def _apply_panel_scale(self, settings: UserSettings) -> None:
        """Hand the debug-panel scale to the overlay, if one has been built.

        Before the ``stage`` guard, because the overlay exists independently of
        it and can already be holding fonts sized for the old scale. And guarded
        on ``self.ui`` rather than calling :meth:`world_overlay`, which *builds*
        the overlay: applying a preference must not be the thing that brings the
        whole debug UI into existence.

        Not in :meth:`_window_signature` on purpose. A window change rebuilds the
        display, and the rebuild re-derives the screen scale from the new density
        -- so putting it there would rebuild the window on every step of the
        ladder, for a setting that has nothing to do with the window.
        """
        if self.ui is not None:
            self.ui.set_panel_scale(settings.panel_scale)

    def _invalidate_assets(self) -> None:
        """Drop every surface derived from the old display format, in one place."""
        self.resources.invalidate_display_format()

    @staticmethod
    def _window_signature(settings: UserSettings) -> tuple[object, ...]:
        """The settings that require a new ``pygame.display.set_mode`` call.

        A chosen window size and a vsync flag, and nothing else. Pixel-perfect art
        changes the target without the window moving, the frame limit touches
        neither, and the interface scale is a multiplier on a density the window
        already decided.
        """
        return (
            settings.vsync,
            settings.window_size,
        )

    def _persist_settings(self) -> None:
        """Queue the settings for a write, coalesced to one per frame.

        The write is a small file replaced atomically, and it used to block the
        frame on every keypress in the Video menu and on every captured key
        during rebinding. Marking the state dirty and flushing it from the loop
        keeps a burst of changes down to a single write.
        """
        self._settings_dirty = True

    def render_alpha(self) -> float:
        """How far the presentation sits into the pending simulation tick.

        The loop accumulates real time and drains it in fixed steps, so after
        the last tick a fraction of a step is always left over. The renderer
        uses that fraction to offset each sprite *backwards* from the last
        completed tick towards the previous one (``1 - alpha``), which is what
        removes the judder of a fixed-step sim on a variable-rate display.
        There is no "next tick" position to interpolate towards yet.

        While a scene is holding the world still, the answer is 1 and not a
        fraction. The leftover in the accumulator keeps being fed real time and
        drained by ticks that do nothing, so the fraction wanders -- and with
        no tick running there is nothing to close the gap the camera is
        interpolating across, so every wandering fraction is drawn as motion.
        The game visibly trembles behind the pause menu. 1 says the picture is
        exactly where the simulation is, which is both true and still.
        """
        if self.scene_manager.halts_simulation:
            return 1.0
        return self._accumulator / Simulation.TIMESTEP

    def _remember_the_window(self) -> None:
        """On the way out, note the window's size and screen for the next launch.

        The size only with none chosen: a chosen size is what the next launch
        opens at anyway. The screen by its name, and only when the platform
        gives one -- an unknown screen leaves the last known one in the file.
        Written once, at the end, so a session of resizes is one write.
        """
        if self.presentation is None:
            return
        changes: dict[str, object] = {}
        size = self._asked_window_size() if self.settings.window_size is None else None
        if size is not None and size != self.settings.last_window_size:
            changes["last_window_size"] = size
        screen = self.screen.screen_name()
        if screen is not None and screen != self.settings.last_window_screen:
            changes["last_window_screen"] = screen
        if changes:
            self.settings = self.settings.with_video(**changes)
            self._persist_settings()

    def flush_settings(self) -> None:
        """Write the pending settings immediately, if any."""
        if not self._settings_dirty:
            return
        self._settings_dirty = False
        try:
            self.settings_store.save(self.settings)
        except OSError:
            logger.exception("Unable to persist the settings")

    def apply_bindings(self, bindings: InputBindings) -> None:
        """Update the bindings without rebuilding the window (in-game rebinding).

        ``apply_settings`` rebuilds the window (a new size, a vsync flag), which
        is unacceptable on every key capture in the controls screen. This
        persists the bindings and re-arms the router and provider only.
        """
        self.settings = self.settings.with_bindings(bindings)
        self.input_bindings = self.settings.bindings
        self.input_router.set_bindings(self.input_bindings)
        self.input_provider.set_bindings(self.input_bindings)
        self._persist_settings()

    def _poll_displays(self, frame_delta: float) -> None:
        """Notice a screen arriving or leaving, and cope with it.

        Losing the screen the window is on can leave a black screen with a
        running game behind it on some drivers, so the window is rebuilt on the
        primary and the player is told.
        """
        change = self.screen.poll(frame_delta)
        if change is DisplayChange.WINDOW_SCREEN_GONE:
            logger.info("The window's display is gone; moving the window to the primary")
            self.notice("That screen is no longer connected.", "The game moved to the main one.")
            self._rebuild_display()
        elif change is DisplayChange.SCREEN_COUNT_CHANGED:
            self.notice(
                f"{len(self.topology().monitors)} screen(s) connected.",
                "The window stays where it is.",
            )

    def run(self) -> None:
        """Initialize and run the game, always releasing Pygame resources."""
        try:
            self.bootstrap()
            self._run_loop()
        except Exception as error:
            if not self._enter_fatal_screen(error):
                # No display/UI yet: the menu screen cannot be built, so use
                # the asset-free screen and wait for the player's choice.
                self._handle_fatal_error(error)
                choice = show_fatal_error(error)
                if choice == "retry":
                    try:
                        self.bootstrap()
                        self.running = True
                        self._accumulator = 0.0
                        self._run_loop()
                    except Exception as retry_error:  # noqa: BLE001
                        logger.critical(
                            "Fatal error; the game cannot continue", exc_info=retry_error
                        )
                        choice = show_fatal_error(retry_error)
                    else:
                        self._fatal_exit_code = 0
                raise SystemExit(self._fatal_exit_code or 1) from error
            # The loop unwinds from an arbitrary frame. Clear its debts before
            # asking the error screen to drive frames of its own.
            self.running = True
            self._accumulator = 0.0
            self.scene_manager.clear_transition()
            self._run_loop()
            if self._fatal_exit_code is not None:
                raise SystemExit(self._fatal_exit_code) from error
        finally:
            self.shutdown()

    def _enter_fatal_screen(self, error: Exception) -> bool:
        """Install the interactive traceback screen; ``False`` means use the static one.

        The log stays the artifact: it is written with the traceback before any
        UI is touched. Nothing here may raise, and a second crash while the
        screen is already up goes straight to the static fallback.
        """
        if self._fatal_screen_shown or self.presentation is None:
            return False
        self._fatal_screen_shown = True
        logger.critical("Fatal error; the game cannot continue", exc_info=error)

        def quit_from_error() -> None:
            self._fatal_exit_code = 1
            self.running = False

        def menu_from_error() -> None:
            try:
                self.scene_manager.switch(MenuScene(self))
            except Exception:  # noqa: BLE001 - the crashed state may be broken
                logger.exception("Could not return to the main menu after a fatal error")
                self.notice("Could not open the main menu.", "The error screen stays up.")
                return
            self._fatal_exit_code = None
            # A recovered session is a fresh session: a later crash may use
            # the interactive screen again.
            self._fatal_screen_shown = False
            self.running = True
            self._accumulator = 0.0
            self.scene_manager.clear_transition()

        try:
            text = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            # The menu does not build the world overlay; a crash before the
            # first level would otherwise have no panel chain to draw with.
            if self.ui is None:
                self.world_overlay(self.presentation.surface)
            # The event that caused the crash is still queued. Without clearing
            # it, its repeat can press the default "quit" row a frame later and
            # close the very screen meant to explain the failure.
            pygame.event.clear()
            # Replace the crashed stack instead of painting the error page on
            # top of it: a scene that broke mid-update must not be asked to
            # draw again as the backdrop of its own error screen.
            self.scene_manager.switch(
                FatalErrorScene(
                    self,
                    text,
                    on_quit=quit_from_error,
                    on_menu=menu_from_error,
                    grace=0.35,
                )
            )
            self.scene_manager.clear_transition()
            self.scene_manager.draw(self.presentation.surface)
            self.presentation.present()
        except Exception:  # noqa: BLE001 - this is the last line of defence
            logger.exception("Could not show the interactive fatal error screen")
            return False
        return True

    def shutdown(self) -> None:
        """Persist what changed and release Pygame, whether or not the loop ran."""
        self._remember_the_window()
        self.flush_settings()
        pygame.quit()

    def _frame_delta(self) -> float:
        """Seconds elapsed since the previous frame, for the fixed-step accumulator.

        With vsync off, the clock is the pacer: it sleeps to hold 60fps.

        With vsync on, the present already blocks until the vertical blank, so
        sleeping to a 60fps target here as well paces the loop twice. The two
        waiters do not add up cleanly -- a frame lands just past the blank, the
        present then waits for the *next* one, and the frame after finds its
        sleep already elapsed -- so the cadence alternates between on time and
        one refresh late. That reads as a small stutter every other frame
        rather than as a steady 30fps.

        The clock is still ticked, against a runaway ceiling far above any
        real refresh rate rather than against 60. A present takes 16.7ms at
        60Hz and 4.2ms at 240Hz, so that target never bites and the present
        stays the only pacer; a display that ignores the vsync flag gets held
        to the ceiling instead of running flat out. Ticking the clock is also
        what feeds its FPS meter, which reads 0.0 for a loop that never ticks
        it -- and a manual ``pygame.time.wait`` would not do, since a wait
        lands outside the window the clock measures and the meter would miss
        it entirely.
        """
        if not self.settings.vsync:
            return self.clock.tick(self._frame_target())
        return self.clock.tick(max(DISPLAY_SAFETY_CEILING_FPS, self._frame_target()))

    def _frame_target(self) -> int:
        """The rate the clock paces to when vsync is not doing it.

        ``0`` is pygame's "no limit", which is what an uncapped setting means.
        Named *target* rather than FPS on purpose: with vsync on, the present
        decides the rate and this number is ignored, so calling it FPS would
        promise something the game does not deliver.
        """
        return 0 if self.settings.frame_limit is None else self.settings.frame_limit

    def _run_loop(self) -> None:
        while self.running:
            self.step()

    def step(self) -> None:
        """One frame: events, fixed ticks, one draw, one present.

        Split out of the loop so a single frame can be driven from outside --
        the manual acceptance run does, to hold a display state on screen while
        it is looked at.
        """
        frame_started = perf_counter()
        frame_delta = self._frame_delta()
        clamped_delta = min(frame_delta, Simulation.MAX_FRAME_TIME)
        # One monotonic time base for the whole frame: input repeats read it
        # through the router, the simulation reads it through the accumulator.
        self._elapsed += clamped_delta
        self._accumulator += clamped_delta

        # The window before the input: a click is converted through the picture
        # that is in force now and hit-tested against the rectangles the last draw
        # produced, so if the window moved between the two the two disagree --
        # measured, 244px off on the last row of the video menu after a snap, and
        # the click landed on a neighbour or on nothing. Laying the stack out
        # first is what makes them one geometry again.
        if self._follow_the_window():
            self.scene_manager.draw(self._draw_target())

        self._handle_events()
        self._poll_displays(frame_delta)
        self.scene_manager.poll_held_repeats()
        self.flush_settings()

        self._run_ticks()

        self.scene_manager.draw(self._draw_target())

        self._present()

        if self._notice_ttl > 0.0:
            self._notice_ttl = max(0.0, self._notice_ttl - _elapsed_ms(frame_started) / 1000.0)
            if self._notice_ttl == 0.0:
                self._notice = ()

    def _follow_the_window(self) -> bool:
        """Refit the picture when the window changed size since the last frame.

        Returns whether it did: a frame in which the window moved has to lay the
        scenes out before reading the input, or a click is hit-tested against
        rectangles from a geometry that no longer exists.
        """
        resize = self.screen.resized()
        if resize is None:
            return False
        logger.info("The window is now %sx%s", *resize.size)
        if resize.by_player:
            self._forget_the_window_preference()
        self._retarget()
        return True

    def _run_ticks(self) -> None:
        """Drain the accumulator, but never more than a frame's worth of ticks.

        The accumulator already refuses to believe a frame longer than
        ``MAX_FRAME_TIME``, which stops one hitch from being replayed forever.
        It does not stop a *sustained* overload from queueing ticks faster than
        they can be run: with 20 owed and 6 affordable, the debt grows and every
        frame after the hitch spends its whole budget trying to catch up, so the
        game never recovers.

        Dropping the surplus is the decision every engine makes here, and the
        fixed timestep is what makes it cheap: the ticks that get dropped were
        never going to be seen. Catching up on a machine that cannot render
        fast enough to show them only makes the next frame later.
        """
        affordable = min(
            int(self._accumulator / Simulation.TIMESTEP), Simulation.MAX_TICKS_PER_FRAME
        )
        if affordable >= Simulation.MAX_TICKS_PER_FRAME:
            # The surplus is time the player has already lost; carrying it
            # forward is what turns one hitch into a stall.
            self._accumulator = 0.0
        for _ in range(affordable):
            self.scene_manager.update(Simulation.TIMESTEP)
            self._accumulator -= Simulation.TIMESTEP
        # The subtraction above leaves a residue around -1e-17, and a negative
        # accumulator makes ``render_alpha`` negative for one frame.
        self._accumulator = max(0.0, self._accumulator)

    def notice(self, *lines: str, seconds: float = 4.0) -> None:
        """Say something on screen for a few seconds, replacing what was there.

        For the keys that cannot act. A key that does nothing and says nothing
        is indistinguishable from a key that is broken, and that ambiguity is
        exactly what made the debug overlay's death look like a wiring problem
        instead of a culling one.
        """
        self._notice = tuple(lines)
        self._notice_ttl = max(0.0, seconds)

    @property
    def notice_lines(self) -> tuple[str, ...]:
        """The live notice, ticked down by the frame loop."""
        return self._notice

    def _present(self) -> None:
        """Put the finished frame on the screen."""
        self.screen.present()

    def _handle_events(self) -> None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
                return

            # Latched before any filtering: the provider reads a per-poll
            # keyboard snapshot, so a tap shorter than a frame would otherwise
            # be over before the simulation ever looks at it.
            self.input_provider.note_event(event)

            if self._is_fullscreen_key(event):
                self.toggle_fullscreen()
                continue

            if self._is_window_business(event):
                continue

            if event.type == pygame.JOYDEVICEADDED:
                first = self.input_provider.devices.active() is None
                joy = pygame.joystick.Joystick(event.device_index)
                logger.info("Connected controller : %s", joy.get_name())
                self.input_provider.devices.connect(joy)
                self.input_router.notify_joystick_connected(joy.get_instance_id(), joy)
                if first:
                    self.input_provider.connect_joystick(joy)

            elif (
                event.type == pygame.JOYDEVICEREMOVED
                and self.input_provider.devices.get(event.instance_id) is not None
            ):
                disconnected_joy = self.input_provider.devices.get(event.instance_id)
                assert disconnected_joy is not None
                logger.info("Controller disconnected : %s", disconnected_joy.get_name())
                self.input_provider.devices.disconnect(event.instance_id)
                self.input_provider.disconnect_joystick(event.instance_id)
                self.input_router.notify_joystick_removed(event.instance_id)
                self.input_provider.reassign_joystick(self.joysticks)

            elif not self._is_a_real_pointer_move(event):
                continue

            self.scene_manager.handle_event(self._to_target_coordinates(event))

    #: The events a change of window size can arrive as, listed so they are kept
    #: out of the scenes rather than acted on. Which one is delivered depends on
    #: the platform and the gesture -- measured, a snap sends only
    #: ``WINDOWSIZECHANGED`` on this machine while a maximise sends all three --
    #: so this is a list of "not input", not a list of "handle it here". The
    #: reaction is :meth:`_follow_the_window`, which reads the window instead.
    _WINDOW_SIZE_EVENTS = frozenset(
        {pygame.VIDEORESIZE, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED}
    )

    def _is_window_business(self, event: pygame.event.Event) -> bool:
        """Whether an event is about the window itself and stops here.

        A size change is not scene input, and not the trigger either: the
        reaction to a resize is read off the window every frame by
        :meth:`_follow_the_window`, because which of these events a resize
        arrives as is the platform's business, not the game's.
        """
        if event.type in self._WINDOW_SIZE_EVENTS:
            return True
        if event.type in self._AWAY_EVENTS:
            # The game's own doing: rebuilding the window or toggling fullscreen
            # can take the focus away and hand it straight back, and that must
            # not read as the player leaving. Otherwise a scene decides.
            return self.screen.window.settling
        if event.type == pygame.WINDOWDISPLAYCHANGED:
            self.screen.window.moved_to_display(int(event.display_index))
            return True
        return False

    #: The window lost the keyboard or was minimised. A scene decides what that
    #: means; here they are only held back while the window is settling.
    _AWAY_EVENTS = frozenset({pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED})

    @staticmethod
    def _is_fullscreen_key(event: pygame.event.Event) -> bool:
        """Alt+Enter: the desktop's own fullscreen shortcut. F11 is the debug layout's."""
        return (
            event.type == pygame.KEYDOWN
            and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
            and bool(getattr(event, "mod", 0) & pygame.KMOD_ALT)
        )

    @staticmethod
    def _is_a_real_pointer_move(event: pygame.event.Event) -> bool:
        """Whether this is the pointer moving, or the platform re-reporting it.

        A window rebuilt -- which is what every display setting does -- makes SDL
        emit a ``MOUSEMOTION`` with ``rel == (0, 0)``: the pointer did not move,
        the window under it did. That is not a gesture, and routing it as one
        moved the keyboard's selection: measured, the focus sat on "Display mode",
        the player changed the display mode, and the focus came back as
        "Back" -- because the menu takes its selection from the row under the
        pointer, and the pointer was somewhere over the panel. The next press
        closed the menu, or on a neighbouring row reset their video settings.

        A real move always carries a delta, which is the only thing that
        distinguishes the two here: there is no "moved to" event, and comparing
        positions would say a pointer that did move and returned is idle.
        """
        if event.type != pygame.MOUSEMOTION:
            return True
        return tuple(getattr(event, "rel", (0, 0))) != (0, 0)

    def _to_target_coordinates(self, event: pygame.event.Event) -> pygame.event.Event | None:
        """A pointer event in render-target coordinates; ``None`` for a press on a bar."""
        return self.screen.to_target(event)

    def _handle_fatal_error(self, error: Exception) -> None:
        """Log the failure with its traceback, then try to show it.

        Three things were wrong with this and each had a consequence.

        It logged ``f"FATAL ERROR: {error}"`` at ``error`` level, which is the
        exception's *message*: a crash with an empty message logged an empty
        line, and the frame that raised it was not recorded anywhere. It is
        ``logger.critical`` with the traceback now, and that log is the artifact
        worth having -- the screen below is a courtesy.

        It drew on ``self.surface``, the window, bypassing the render target
        and the presentation. So the message appeared at 1:1 on the window
        whatever the letterbox and the density were, and the next
        ``present()`` -- had there been one -- would have overwritten it. It
        paints the target and presents it like any other frame, and falls back
        to the window only when there is no presentation yet, which is the
        case where the crash happened before the display was up.

        And it built its own ``SysFont("Arial")``, outside the chain that
        scales and caches every other glyph in the game, so the one message
        that matters most was the one drawn at the wrong size on a machine with
        no Arial. The panel chain is used instead, and if even that fails --
        a font cache that cannot allocate, a display that has gone away -- the
        failure is logged and swallowed. Raising out of the handler would
        replace a reportable crash with an unreportable one.
        """
        logger.critical("Fatal error; the game cannot continue", exc_info=error)
        try:
            self._paint_fatal_error(error)
        except Exception:  # noqa: BLE001 - this is the last line of defence
            logger.exception("Could not paint the fatal error screen")

    def _paint_fatal_error(self, error: Exception) -> None:
        """Put the failure on screen, on whichever surface is still alive."""
        # An exception with an empty str() would otherwise paint a blank panel.
        message = f"{type(error).__name__}: {error}".strip(": ")
        if self.presentation is not None:
            target = self.presentation.surface
            self._paint_error_panel(target, message)
            self.presentation.present()
            return
        # Crashed before the display came up: the window is all there is.
        surface = self.surface
        if surface is not None:
            surface.fill((0, 0, 0))
            text = pygame.font.Font(None, 24).render(message, True, (255, 0, 0))
            surface.blit(text, (10, 10))
            pygame.display.update()

    def _paint_error_panel(self, target: pygame.Surface, message: str) -> None:
        """Paint the message with the game's own panel chain."""
        target.fill((12, 8, 10))
        if self.ui is None:
            font = pygame.font.Font(None, 24)
            target.blit(font.render(message, True, (255, 0, 0)), (10, 10))
            return
        self.ui.renderer.draw_panel(10, 10, [message], title="FATAL ERROR")


def _elapsed_ms(started: float) -> float:
    """Milliseconds since ``started``, from a :func:`time.perf_counter` reading."""
    return (perf_counter() - started) * 1000.0
