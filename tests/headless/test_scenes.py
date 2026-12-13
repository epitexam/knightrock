"""Application scene machine tests (audit F8.1, Phase 2 #4)."""

import json
from pathlib import Path

import pygame
import pytest

from src.application.level_factory import build_level
from src.application.save_game import SaveGame
from src.application.scene import Scene
from src.application.scene_manager import SceneManager
from src.application.scenes.controls_category_scene import ControlsCategoryScene
from src.application.scenes.controls_scene import ControlsScene
from src.application.scenes.gameover_scene import GameOverScene
from src.application.scenes.gameplay_scene import GameplayScene
from src.application.scenes.level_select_scene import LevelSelectScene
from src.application.scenes.menu_scene import MenuScene
from src.application.scenes.options_scene import OptionsScene
from src.application.scenes.pause_scene import PauseScene
from src.application.scenes.victory_scene import VictoryScene
from src.presentation.display.viewport import Viewport
from src.shared.input_actions import InputAction
from src.simulation.level.level import Level
from src.simulation.settings import Debug, Gameplay
from tests.headless.conftest import make_programmatic_level_data, make_viewport


class RecordingScene(Scene):
    """Fake scene tracing its lifecycle."""

    def __init__(self, game, name: str):
        super().__init__(game)
        self.name = name
        self.events: list[str] = []
        self.drawn = False

    def enter(self) -> None:
        self.events.append(f"enter:{self.name}")

    def exit(self) -> None:
        self.events.append(f"exit:{self.name}")

    def update(self, delta_time: float) -> None:
        self.events.append(f"update:{self.name}")

    def draw(self, surface: pygame.Surface) -> None:
        self.drawn = True


@pytest.fixture(autouse=True)
def _debug_on() -> None:
    """The level list is a debug-only entry now; these flows exercise it."""
    Debug.set_enabled(True)
    yield
    Debug.set_enabled(None)


@pytest.fixture()
def debug_off() -> None:
    """A test that is about the shipped progression, not the debug tools."""
    Debug.set_enabled(False)
    yield
    Debug.set_enabled(True)


@pytest.fixture(autouse=True)
def _programmatic_levels(monkeypatch) -> None:
    """These scene tests exercise navigation, not TMX loading."""
    from src.simulation.level.level_manager import LevelManager

    monkeypatch.setattr(
        LevelManager,
        "get",
        lambda self, _level_id: make_programmatic_level_data(),
    )


@pytest.fixture()
def manager(game_runtime) -> SceneManager:
    return game_runtime.scene_manager


def test_switch_replaces_the_whole_stack(manager: SceneManager):
    first = RecordingScene(manager.game, "first")
    second = RecordingScene(manager.game, "second")

    manager.switch(first)
    manager.switch(second)

    assert manager.current is second
    assert first.events == ["enter:first", "exit:first"]
    assert second.events == ["enter:second"]


def test_push_freezes_the_scene_below_and_pop_resumes_it(manager: SceneManager):
    gameplay = RecordingScene(manager.game, "gameplay")
    pause = RecordingScene(manager.game, "pause")
    manager.switch(gameplay)
    manager.push(pause)

    manager.update(1 / 60)
    assert gameplay.events == ["enter:gameplay"]  # frozen: no update
    assert pause.events[-1] == "update:pause"

    manager.pop()
    assert manager.current is gameplay
    manager.update(1 / 60)
    assert "update:gameplay" in gameplay.events


def test_draw_draws_all_scenes_when_stacked(manager: SceneManager):
    gameplay = RecordingScene(manager.game, "gameplay")
    pause = RecordingScene(manager.game, "pause")
    manager.switch(gameplay)
    manager.push(pause)

    manager.draw(pygame.display.get_surface())
    assert gameplay.drawn and pause.drawn


def test_popping_the_last_scene_stops_the_game(manager: SceneManager):
    manager.switch(RecordingScene(manager.game, "only"))

    manager.pop()

    assert manager.current is None
    assert manager.game.running is False


def test_menu_switches_to_gameplay_on_confirm(manager: SceneManager):
    manager.switch(MenuScene(manager.game))

    event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
    manager.handle_event(event)

    assert isinstance(manager.current, GameplayScene)


def test_menu_escape_stops_the_game(manager: SceneManager):
    manager.switch(MenuScene(manager.game))

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert manager.game.running is True

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert manager.game.running is False


def test_menu_quit_confirmation_defaults_to_no(manager: SceneManager):
    """Un menu principal: ni Échap ni la ligne Quit ne coupent plus net."""
    menu = MenuScene(manager.game)
    manager.switch(menu)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert menu.confirming is True
    assert manager.game.running is True
    assert menu.confirm_model.current_item.action == "no"

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert menu.confirming is False
    assert manager.game.running is True


def test_menu_quit_confirmation_cancels_on_back(manager: SceneManager):
    menu = MenuScene(manager.game)
    manager.switch(menu)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

    assert menu.confirming is False
    assert manager.game.running is True


def test_menu_quit_confirmation_is_armed_by_the_quit_row(manager: SceneManager):
    menu = MenuScene(manager.game)
    manager.switch(menu)
    menu.draw(pygame.display.get_surface())
    target = menu.view.item_rects[-1].center

    manager.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=target))

    assert menu.confirming is True
    assert manager.game.running is True


def test_menu_navigation_supports_keyboard_and_gamepad(manager: SceneManager):
    manager.switch(MenuScene(manager.game))

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=0))

    assert manager.game.running is True


def test_menu_navigation_supports_pointer(manager: SceneManager):
    menu = MenuScene(manager.game)
    manager.switch(menu)
    menu.draw(pygame.display.get_surface())
    target = menu.view.item_rects[3].center

    manager.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=target))

    assert manager.game.running is True


def test_options_opens_from_menu_and_pause(manager: SceneManager):
    """§9 : les Options restent atteignables depuis le menu et depuis la pause."""
    menu = MenuScene(manager.game)
    manager.switch(menu)
    for _ in range(len(menu.model.items)):
        if menu.model.current_item is not None and menu.model.current_item.action == "options":
            break
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, OptionsScene)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

    assert isinstance(manager.current, MenuScene)

    manager.switch(GameplayScene(manager.game, level=_make_level(manager.game)))
    manager.push(PauseScene(manager.game, level_id=0))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, OptionsScene)


def test_the_hat_and_the_stick_agree_on_which_way_is_up(manager: SceneManager):
    """The D-pad and the stick must not disagree about up.

    A hat is a direction and an axis is a measurement, and SDL disagrees about
    the vertical between them: pygame reports ``(0, 1)`` as **up** -- that is
    ``SDL_HAT_UP`` -- while a stick pushed up reads *negative*. So the two
    directions arrive with opposite signs, and a router that treats them alike
    moves the menu up on the D-pad and down on the stick.

    It did, and it had been the other way round before that. Both states passed
    this suite, because the test fired the hat and the stick one after the other
    and compared only where the selection landed: a pair of consistent
    inversions ends in the expected place. So the comparison is kept -- it is
    the property that matters -- but the convention is pinned explicitly by
    ``test_the_menu_and_the_game_read_one_hat_the_same_way``, which asks two
    readers of the same hat for the same direction.
    """

    def selection_after(event: pygame.event.Event) -> str:
        menu = MenuScene(manager.game)
        manager.switch(menu)
        assert menu.model.current_item is not None
        start = menu.model.current_item.action
        manager.handle_event(event)
        assert menu.model.current_item is not None
        return f"{start}->{menu.model.current_item.action}"

    up = pygame.event.Event(pygame.JOYHATMOTION, instance_id=0, hat=0, value=(0, 1))
    stick_up = pygame.event.Event(pygame.JOYAXISMOTION, instance_id=0, axis=1, value=-0.8)
    down = pygame.event.Event(pygame.JOYHATMOTION, instance_id=0, hat=0, value=(0, -1))
    stick_down = pygame.event.Event(pygame.JOYAXISMOTION, instance_id=0, axis=1, value=0.8)

    assert selection_after(up) == selection_after(stick_up)
    assert selection_after(down) == selection_after(stick_down)
    assert selection_after(up) != selection_after(down), "up and down moved the same way"


def test_the_dpad_needs_only_a_partial_push(manager: SceneManager):
    """A stick does not have to be pushed a third of the way to move a menu.

    The trigger threshold was 0.5 and then 0.4, so a partial push did nothing:
    the menu stayed where it was while the player pushed, then moved all at
    once, which reads as lag rather than as a stick that has to be pushed hard.
    A thumb's flick lands around 0.2, so the threshold now answers to that.
    """
    menu = MenuScene(manager.game)
    manager.switch(menu)
    before = menu.model.current_index

    manager.handle_event(pygame.event.Event(pygame.JOYAXISMOTION, instance_id=0, axis=1, value=0.3))

    assert menu.model.current_index != before


def test_menu_navigation_supports_stick_and_hat(manager: SceneManager):
    """Batch 2: the d-pad then the stick move the selection, A confirms."""
    menu = MenuScene(manager.game)
    manager.switch(menu)
    start = menu.model.current_index

    # One D-pad press, one stick press: two rows down from where we were. The
    # hat carries ``+1`` for up and the stick ``-1``, so both are the same
    # physical push down the menu.
    manager.handle_event(
        pygame.event.Event(pygame.JOYHATMOTION, instance_id=0, hat=0, value=(0, -1))
    )
    manager.handle_event(pygame.event.Event(pygame.JOYAXISMOTION, instance_id=0, axis=1, value=0.8))

    assert menu.model.current_index == start + 2

    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=0))

    assert isinstance(manager.current, OptionsScene)


def test_the_level_select_entry_is_debug_only(manager: SceneManager):
    """A player mid-progress is not handed every map on disk."""
    Debug.set_enabled(False)
    try:
        menu = MenuScene(manager.game)
        assert all(item.action != "levels" for item in menu.model.items)
        victory = VictoryScene(manager.game, level_id=0)
        assert all(item.action != "levels" for item in victory.model.items)
    finally:
        Debug.set_enabled(True)


def test_level_select_opens_from_menu_and_returns(manager: SceneManager):
    manager.switch(MenuScene(manager.game))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, LevelSelectScene)
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert isinstance(manager.current, MenuScene)


def test_menus_go_back_with_gamepad_b(manager: SceneManager):
    """Bouton B (manette) : retour des menus, comme ESC."""
    manager.switch(MenuScene(manager.game))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert isinstance(manager.current, LevelSelectScene)

    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=1))

    assert isinstance(manager.current, MenuScene)


def test_menus_go_back_with_secondary_mouse_click(manager: SceneManager):
    """Clic droit : retour des menus, comme ESC."""
    manager.switch(MenuScene(manager.game))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert isinstance(manager.current, LevelSelectScene)

    manager.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(4, 4)))

    assert isinstance(manager.current, MenuScene)


def test_game_over_returns_to_menu_with_gamepad_b(manager: SceneManager):
    manager.switch(GameOverScene(manager.game, level_id=0))

    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=1))

    assert isinstance(manager.current, MenuScene)


def test_pause_resumes_with_gamepad_b(manager: SceneManager):
    """Bouton B : ferme la pause et relance la partie, comme ESC."""
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)
    manager.push(PauseScene(manager.game, level_id=0))

    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=1))

    assert manager.current is gameplay


def test_victory_returns_to_menu_with_secondary_mouse_click(manager: SceneManager):
    manager.switch(VictoryScene(manager.game, level_id=1))

    manager.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(4, 4)))

    assert isinstance(manager.current, MenuScene)


def test_victory_can_open_level_select(manager: SceneManager):
    manager.switch(VictoryScene(manager.game, level_id=0))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, LevelSelectScene)


def _make_level(game_runtime) -> Level:
    return build_level(
        make_viewport().surface,
        make_programmatic_level_data(),
        game_runtime.input_manager,
    )


def test_the_camera_viewport_ignores_the_window(manager: SceneManager):
    """The bug this rework exists for, stated as a test.

    The camera used to be built from the window's pixel size, so the slice of
    world the player saw was decided by a video setting: at a large enough
    resolution a whole level fitted on screen. The viewport is now the framing,
    and the only thing that moves it is the window -- which changes how large the
    world is *drawn*, at whatever density the window implies, and never how much
    of it is shown.
    """
    from src.presentation.display.framing import DEFAULT_FRAMING
    from src.presentation.display.letterbox import picture

    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    for window in ((640, 360), (1280, 720), (1920, 1080), (2560, 1440), (1000, 1000)):
        size = picture(window, DEFAULT_FRAMING).dest.size
        surface = Viewport(DEFAULT_FRAMING, size).surface
        gameplay.set_surface(surface)

        assert gameplay.level is not None
        camera = gameplay.level.camera
        assert (camera.viewport_width, camera.viewport_height) == DEFAULT_FRAMING.size
        assert camera.density == pytest.approx(size[0] / DEFAULT_FRAMING.width)
        # And the framing still covers the target, to within the pixel that
        # rounding a letterbox and rounding a sprite size cannot both avoid.
        # The rule rounds a sprite's size *up* so neighbours overlap rather than
        # gap, which can overshoot the target by one row -- clipped away.
        camera.begin_frame(1.0)
        covered = camera.apply_snapped(
            pygame.FRect(0.0, 0.0, DEFAULT_FRAMING.width, DEFAULT_FRAMING.height)
        )
        assert abs(covered.width - surface.get_width()) <= 1
        assert abs(covered.height - surface.get_height()) <= 1


def test_a_surface_that_is_not_the_framing_is_refused(manager: SceneManager) -> None:
    """The window is not a target, and a target is not an arbitrary surface.

    A target whose two axes imply different densities is not the framing drawn at
    some density, so it is refused rather than half-honoured -- and the camera
    is left exactly as it was, rather than moved to a density nobody asked for.
    The window itself is not refused because it *is* one: ``set_surface`` is
    handed the window's letterbox rectangle, which is the whole design.
    """
    from src.presentation.display.framing import DEFAULT_FRAMING

    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)
    assert gameplay.level is not None
    before = (gameplay.level.camera.viewport_width, gameplay.level.camera.viewport_height)
    before_surface = gameplay.level.surface
    before_renderer_surface = gameplay.level.renderer.surface

    with pytest.raises(ValueError):
        gameplay.set_surface(pygame.Surface((1280, 700)))

    assert gameplay.level.surface is before_surface
    assert gameplay.level.renderer.surface is before_renderer_surface
    assert (gameplay.level.camera.viewport_width, gameplay.level.camera.viewport_height) == (before)
    assert before == DEFAULT_FRAMING.size


def test_gameplay_escape_pushes_pause(manager: SceneManager):
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

    assert isinstance(manager.current, PauseScene)
    manager.pop()
    assert manager.current is gameplay


def test_pause_confirm_resumes_gameplay(manager: SceneManager):
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)
    manager.push(PauseScene(manager.game, level_id=0))

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert manager.current is gameplay


def test_gameplay_death_limit_pushes_game_over(manager: SceneManager):
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    gameplay.level.deaths = Gameplay.MAX_DEATHS
    gameplay.update(1 / 60)

    assert isinstance(manager.current, GameOverScene)


@pytest.mark.parametrize("ticks", [0, 1, 6])
def test_the_gameplay_scene_flushes_the_combat_trace(
    manager: SceneManager, monkeypatch, ticks
) -> None:
    """The dump is buffered in the tick and written once per frame."""
    from unittest.mock import Mock

    scene = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(scene)
    flush = Mock()
    monkeypatch.setattr(scene.level.gameplay_loop, "flush_combat_trace", flush)

    monkeypatch.setattr(manager.game, "_frame_delta", lambda: ticks / 60)
    manager.game.step()

    assert scene.level.tick == ticks
    if ticks:
        flush.assert_called_once()
    else:
        flush.assert_not_called()


def test_last_contacts_survive_a_scene_change(manager: SceneManager, monkeypatch, tmp_path):
    from tests.unit.test_combat_trace import _candidate

    scene = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(scene)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(manager.game, "_frame_delta", lambda: 6 / 60)
    trace = scene.level.contact_system.trace
    trace.enabled = True
    trace.record(_candidate(tick=42))
    scene.level.deaths = Gameplay.MAX_DEATHS
    manager.game.step()

    assert isinstance(manager.current, GameOverScene)
    rows = (tmp_path / "logs/combat_trace.jsonl").read_text().splitlines()
    assert [json.loads(row)["tick"] for row in rows] == [42]
    assert len(trace) == 0


def test_gameplay_completed_without_next_level_shows_victory(manager: SceneManager, monkeypatch):
    # The registry may hold more levels (debug discovers them); this is about
    # the last one, so "no next level" is pinned rather than left to the disk.
    from src.simulation.level.level_manager import LevelManager

    monkeypatch.setattr(LevelManager, "next_id", lambda self, level_id: None)
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    gameplay.level.exit_reached = True
    gameplay.update(1 / 60)

    assert isinstance(manager.current, VictoryScene)


def test_game_over_retry_restarts_the_level(manager: SceneManager):
    game_over = GameOverScene(manager.game, level_id=0)
    manager.switch(game_over)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, GameplayScene)
    assert manager.current.level_id == 0


def test_level_completed_event_unlocks_and_persists_progression(game_runtime, debug_off):
    """LevelCompleted → unlock level_unlock + JSON write (Phase 2 #6)."""
    from src.shared.events import LevelCompleted

    game_runtime.events.emit(LevelCompleted(level_id=0, unlock_level_id=1))

    save = game_runtime.save_game
    assert save.is_unlocked(1)
    assert save.last_level_id == 0
    assert game_runtime._save_path.exists()  # noqa: SLF001 - internal store check
    assert SaveGame.load(game_runtime._save_path) == save  # noqa: SLF001


def test_completed_level_without_unlock_value_still_persists_last_level(game_runtime):
    from src.shared.events import LevelCompleted

    game_runtime.events.emit(LevelCompleted(level_id=0))

    assert game_runtime.save_game.last_level_id == 0
    assert game_runtime.save_game.unlocked_levels == [0]


def test_menu_offers_continue_when_progress_exists(game_runtime, debug_off):
    from src.application.scenes.gameplay_scene import GameplayScene
    from src.shared.events import LevelCompleted

    game_runtime.events.emit(LevelCompleted(level_id=0, unlock_level_id=1))
    game_runtime.scene_manager.switch(MenuScene(game_runtime))
    menu = game_runtime.scene_manager.current

    assert "continue" in menu.options[0]
    # Without debug there is no level list row, so four lines, not five.
    assert len(menu.options) == 4

    routed = game_runtime.input_router.route(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_n))
    assert routed is not None
    menu.handle_routed(routed)

    assert isinstance(game_runtime.scene_manager.current, GameplayScene)
    assert game_runtime.scene_manager.current.level_id == 0


def test_menu_continue_starts_at_last_level(game_runtime, monkeypatch, debug_off):
    from src.application.scenes.gameplay_scene import GameplayScene
    from src.shared.events import LevelCompleted
    from tests.headless.conftest import make_programmatic_level_data

    # Level 1 has no TMX yet: stub the manager loading.
    monkeypatch.setattr(
        game_runtime.level_manager, "get", lambda _level_id: make_programmatic_level_data()
    )
    game_runtime.events.emit(LevelCompleted(level_id=0, unlock_level_id=1))
    game_runtime.save_game.last_level_id = 1
    game_runtime.scene_manager.switch(MenuScene(game_runtime))

    menu = game_runtime.scene_manager.current
    routed = game_runtime.input_router.route(
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
    )
    assert routed is not None
    menu.handle_routed(routed)

    assert isinstance(game_runtime.scene_manager.current, GameplayScene)
    assert game_runtime.scene_manager.current.level_id == 1


def test_controls_screen_rebinds_and_persists(manager: SceneManager, tmp_path: Path) -> None:
    """UI-5: Options -> Controls captures a key and writes settings.json."""
    game = manager.game
    options = OptionsScene(game)
    manager.switch(options)
    for _ in range(len(options.model.items)):
        current = options.model.current_item
        if current is not None and current.action == "controls":
            break
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    controls = manager.current
    assert isinstance(controls, ControlsCategoryScene)
    assert [item.action for item in controls.model.items] == ["menu", "gameplay", "back"]

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    menu_controls = manager.current
    assert isinstance(menu_controls, ControlsScene)
    assert menu_controls.section == ControlsScene.MENU_SECTION

    manager.pop()
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    gameplay_controls = manager.current
    assert isinstance(gameplay_controls, ControlsScene)
    assert gameplay_controls.section == ControlsScene.GAMEPLAY_SECTION

    manager.pop()
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    menu_controls = manager.current
    assert isinstance(menu_controls, ControlsScene)
    assert menu_controls.section == ControlsScene.MENU_SECTION

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert menu_controls.capturing

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x))

    assert game.settings.bindings.menu.keyboard[InputAction.UI_DOWN] == pygame.K_x
    # The press that ends the capture was routed (X = ui_down): neutralised.
    assert menu_controls.model.current_index == 1
    # Writes are batched per frame: the loop drains them, and this test drives
    # le SceneManager sans boucle, il demande donc le flush explicitement.
    game.flush_settings()
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["bindings"]["menu"]["keyboard"]["ui_down"] == pygame.K_x

    # Le routeur applique le nouveau binding pour la suite du parcours.
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x))
    assert menu_controls.model.current_index == 2


def test_options_controls_is_a_category_with_two_submenus(manager: SceneManager) -> None:
    options = OptionsScene(manager.game)
    manager.switch(options)
    for _ in range(len(options.model.items)):
        current = options.model.current_item
        if current is not None and current.action == "controls":
            break
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    category = manager.current
    assert isinstance(category, ControlsCategoryScene)
    assert [item.action for item in category.model.items] == ["menu", "gameplay", "back"]

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert isinstance(manager.current, ControlsScene)
    assert manager.current.section == ControlsScene.MENU_SECTION


def test_controls_capture_cancels_with_escape_before_leaving(manager: SceneManager) -> None:
    """ESC cancels the capture; a second ESC leaves the screen."""
    game = manager.game
    menu = MenuScene(game)
    manager.switch(menu)
    controls = ControlsScene(game, ControlsScene.MENU_SECTION)
    manager.push(controls)

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert controls.capturing

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert not controls.capturing
    assert manager.current is controls

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert manager.current is menu


def test_the_cancel_button_leaves_a_capture_instead_of_binding(manager: SceneManager) -> None:
    """A pad must be able to back out of a rebind.

    It could not: every button was treated as a binding, so pressing anything
    assigned it and the "press a key" prompt stayed up. No button got you out,
    which reads as a frozen screen rather than a wrong one, and the only escape
    was the keyboard.

    The cancel button is exempt while it *is* the cancel button -- the same
    trade ESC makes on the keyboard -- and becomes bindable again once cancel is
    moved elsewhere, which the second half checks. Nothing is lost for good.
    """
    game = manager.game
    controls = ControlsScene(game, ControlsScene.GAMEPLAY_SECTION)
    manager.switch(controls)
    jump = next(i for i, spec in enumerate(controls.specs) if spec.action is InputAction.JUMP)
    for _ in range(jump):
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert controls.capturing

    cancel = game.settings.bindings.menu.gamepad_buttons[InputAction.UI_BACK]
    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=cancel))

    assert not controls.capturing, "the cancel button bound a key instead of leaving"
    assert manager.current is controls, "cancelling must not also pop the screen"
    assert game.settings.bindings.gameplay.gamepad_buttons[InputAction.JUMP] != cancel


def test_escape_leaves_a_capture_on_either_column(manager: SceneManager) -> None:
    """ESC used to work only while capturing a *key*.

    Armed on a pad cell it fell through and did nothing, so the keyboard had the
    same dead end the pad had, just from the other device.
    """
    game = manager.game
    controls = ControlsScene(game, ControlsScene.GAMEPLAY_SECTION)
    manager.switch(controls)
    jump = next(i for i, spec in enumerate(controls.specs) if spec.action is InputAction.JUMP)
    for _ in range(jump):
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    # Arm the *pad* cell, which is the column that used to have no way out.
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert controls.capturing, "the pad cell should be armed"

    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))

    assert not controls.capturing
    assert manager.current is controls


def test_controls_rebinds_a_pad_button(manager: SceneManager) -> None:
    """Un bouton manette reste assignable."""
    game = manager.game
    controls = ControlsScene(game, ControlsScene.GAMEPLAY_SECTION)
    manager.switch(controls)
    jump = next(i for i, spec in enumerate(controls.specs) if spec.action is InputAction.JUMP)
    for _ in range(jump):
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert controls.capturing

    manager.handle_event(pygame.event.Event(pygame.JOYBUTTONDOWN, button=7))

    assert game.settings.bindings.gameplay.gamepad_buttons[InputAction.JUMP] == 7


def test_all_menu_screens_draw_without_dedicated_display(manager: SceneManager) -> None:
    """Section 9: every fullscreen scene draws (replaces the menu_panel tests)."""
    game = manager.game
    scenes: list[Scene] = [
        MenuScene(game),
        LevelSelectScene(game),
        OptionsScene(game),
        ControlsCategoryScene(manager.game),
        ControlsScene(game, ControlsScene.MENU_SECTION),
        ControlsScene(game, ControlsScene.GAMEPLAY_SECTION),
        PauseScene(game, level_id=0),
        GameOverScene(game, level_id=0),
        VictoryScene(game, level_id=0),
    ]

    for scene in scenes:
        manager.switch(scene)
        assert manager.draw(pygame.display.get_surface()) is None


def _level_select(manager: SceneManager) -> LevelSelectScene:
    """The level select, reached the way the menu reaches it."""
    manager.switch(MenuScene(manager.game))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
    assert isinstance(manager.current, LevelSelectScene)
    return manager.current


def test_the_level_select_offers_a_back_row(manager: SceneManager):
    """A row, not only a key.

    ESC, the gamepad B button and the right mouse button all left this screen,
    and a pointer had nothing to click. Every other menu offers the row *and*
    the keys, and a screen that can only be left with a keyboard is a screen a
    controller or a mouse cannot leave.
    """
    scene = _level_select(manager)

    assert [item.action for item in scene.model.items][-1] == "back"
    assert scene.model.items[-1].label == "Back"
    assert scene.model.items[-1].enabled


def test_the_back_row_leaves_the_level_select_with_the_keyboard(manager: SceneManager):
    scene = _level_select(manager)

    for _ in scene.model.items:
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, MenuScene)


def test_the_back_row_leaves_the_level_select_with_the_pointer(manager: SceneManager):
    """The click lands on the rectangle the view drew, not on an assumed row.

    The point of a row is that it is somewhere you can see, so the test uses the
    rectangle the panel published -- the same one a player's cursor is over.
    """
    from src.platform.input.event_router import InputDevice, RoutedInput

    scene = _level_select(manager)
    scene.draw(pygame.display.get_surface())
    rect = scene.view.item_rects[-1]

    action = scene.handle_routed(
        RoutedInput(InputAction.UI_POINTER_DOWN, InputDevice.MOUSE, position=rect.center)
    )

    assert action is not None and action.value == "back"
    assert isinstance(manager.current, MenuScene)


def test_a_locked_level_still_leaves_the_back_row_reachable(manager: SceneManager):
    """The row is not swallowed by a disabled neighbour.

    A disabled level is skipped by the selection, which is right, and the row
    after the list has to survive that: otherwise the only way out is a key the
    screen does not advertise.
    """
    scene = _level_select(manager)
    locked = [index for index, item in enumerate(scene.model.items) if not item.enabled]

    for _ in range(len(scene.model.items) + len(locked)):
        manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    manager.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

    assert isinstance(manager.current, MenuScene)


# -- the target/scale hooks are part of the contract ---------------------------
#
# The scene stack used to find `set_surface` and `set_ui_scale` with `getattr`
# and call them if they turned out to be callable. A scene that forgot one was
# then skipped in silence: no error, no log, just a window resize that left
# part of the interface drawn for the old target. Both hooks are now no-op
# methods on `Scene`, and a view is either present or None -- never discovered.


class _RecordingView:
    """A view that records what the stack asked of it."""

    def __init__(self) -> None:
        self.surfaces: list[pygame.Surface] = []
        self.scales: list[float] = []

    def set_surface(self, surface: pygame.Surface) -> None:
        self.surfaces.append(surface)

    def set_scale(self, scale: float) -> None:
        self.scales.append(scale)


class _ViewedScene(RecordingScene):
    """A scene that has a view, like every menu screen."""

    def __init__(self, game, name: str):
        super().__init__(game, name)
        self.view = _RecordingView()
        self.surfaces: list[pygame.Surface] = []
        self.scales: list[float] = []

    def set_surface(self, surface: pygame.Surface) -> None:
        self.surfaces.append(surface)

    def set_ui_scale(self, scale: float) -> None:
        self.scales.append(scale)


def test_a_resize_reaches_the_scene_and_its_view(manager: SceneManager):
    scene = _ViewedScene(manager.game, "viewed")
    manager.switch(scene)
    target = pygame.Surface((800, 450))
    # `switch` already pushed the current scale through; start from there.
    scene.surfaces.clear()
    scene.view.surfaces.clear()
    scene.view.scales.clear()

    manager.set_surface(target)

    assert scene.surfaces == [target]
    assert scene.view.surfaces == [target]
    # The resize path re-scales the view too, not only on a scale change.
    assert scene.view.scales == [manager.game.ui_scale]


def test_a_scale_change_reaches_the_scene_and_its_view(manager: SceneManager):
    scene = _ViewedScene(manager.game, "viewed")
    manager.switch(scene)

    manager.set_ui_scale(1.5)

    assert 1.5 in scene.scales
    assert 1.5 in scene.view.scales


def test_a_resize_reaches_every_scene_on_the_stack_not_just_the_top(
    manager: SceneManager,
):
    """A pause overlay sits above a frozen gameplay scene; a resize has to
    reach both or the frozen frame keeps the old geometry."""
    below = _ViewedScene(manager.game, "below")
    above = _ViewedScene(manager.game, "above")
    manager.switch(below)
    manager.push(above)
    target = pygame.Surface((640, 360))

    manager.set_surface(target)

    assert below.surfaces == [target]
    assert above.surfaces == [target]


def test_a_scene_without_a_view_is_handled_not_skipped(manager: SceneManager):
    """The gameplay scene has no view at all. It must still get its own hook.

    Under the old `getattr(scene, "view", None)` spelling this worked by
    accident, because the attribute was missing and the default was None --
    but the same default is what hid a view that failed to arrive.
    """
    plain = RecordingScene(manager.game, "plain")
    manager.switch(plain)
    target = pygame.Surface((320, 180))

    manager.set_surface(target)
    manager.set_ui_scale(2.0)

    assert plain.view is None, "the base class says so, rather than raising"
    assert plain.drawn is False


def test_the_base_scene_declares_the_hooks_so_nothing_has_to_discover_them():
    assert hasattr(Scene, "set_surface")
    assert hasattr(Scene, "set_ui_scale")
    assert hasattr(Scene, "enter")
    assert hasattr(Scene, "exit")


def test_every_shipped_view_satisfies_the_scale_protocol() -> None:
    """The three views are unrelated classes; the protocol is what binds them.

    Checked structurally at import time of the test rather than trusted,
    because a view that grew a new signature would otherwise be discovered by
    the scene stack skipping it.
    """
    from src.presentation.ui.controls_view import ControlsView
    from src.presentation.ui.grid_view import GridView
    from src.presentation.ui.menu_view import MenuView
    from src.presentation.ui.scale import ScaledView

    for view_type in (MenuView, ControlsView, GridView):
        assert isinstance(view_type.set_surface, type(MenuView.set_surface))
        assert isinstance(view_type.set_scale, type(MenuView.set_scale))
        # The protocol's members really exist on each view, not just the two
        # hooks the loop above compares against MenuView.
        for member in ScaledView.__protocol_attrs__:
            assert hasattr(view_type, member), f"{view_type.__name__}.{member}"


# -- leaving the window -------------------------------------------------------


@pytest.mark.parametrize("away", [pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED])
def test_leaving_the_window_pauses_the_level(manager: SceneManager, monkeypatch, away: int):
    """A level left running behind another window is one the player returns to dead."""
    from src.simulation.settings import Debug

    monkeypatch.setattr(Debug, "is_enabled", staticmethod(lambda: False))
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    manager.handle_event(pygame.event.Event(away))

    assert isinstance(manager.current, PauseScene)


def test_leaving_the_window_twice_stacks_one_pause(manager: SceneManager, monkeypatch):
    """Minimising sends both events; the second reaches the pause page, not the level."""
    from src.simulation.settings import Debug

    monkeypatch.setattr(Debug, "is_enabled", staticmethod(lambda: False))
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    manager.handle_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))
    manager.handle_event(pygame.event.Event(pygame.WINDOWMINIMIZED))
    manager.pop()

    assert manager.current is gameplay


def test_leaving_the_window_in_debug_mode_changes_nothing(manager: SceneManager, monkeypatch):
    """Looking away at a log is half of a debug session."""
    from src.simulation.settings import Debug

    monkeypatch.setattr(Debug, "is_enabled", staticmethod(lambda: True))
    gameplay = GameplayScene(manager.game, level=_make_level(manager.game))
    manager.switch(gameplay)

    manager.handle_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))

    assert manager.current is gameplay


def test_leaving_the_window_on_a_menu_changes_nothing(manager: SceneManager):
    manager.switch(MenuScene(manager.game))
    menu = manager.current

    manager.handle_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))

    assert manager.current is menu
