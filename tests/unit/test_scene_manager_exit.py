"""An empty scene stack reports a fact; it does not stop the application."""

from types import SimpleNamespace

import pygame

from src.application.scene import Scene
from src.application.scene_manager import SceneManager
from src.shared.events import AppExitRequested, EventBus


class _GameStub:
    def __init__(self) -> None:
        self.events = EventBus()
        self.input_router = SimpleNamespace(reset=lambda: None)
        self.running = True
        self.ui_scale = 1.0


class _Scene(Scene):
    def update(self, delta_time: float) -> None:
        pass

    def draw(self, surface: pygame.Surface) -> None:
        pass


class _ResumingScene(_Scene):
    def __init__(self, game: _GameStub, log: list[str], name: str) -> None:
        super().__init__(game)  # type: ignore[arg-type]
        self.log = log
        self.name = name

    def resume(self) -> None:
        self.log.append(self.name)


def test_pop_resumes_the_scene_that_becomes_visible_again() -> None:
    game = _GameStub()
    manager = SceneManager(game)  # type: ignore[arg-type]
    log: list[str] = []
    below = _ResumingScene(game, log, "below")
    manager.switch(below)  # type: ignore[arg-type]
    manager.push(_ResumingScene(game, log, "above"))  # type: ignore[arg-type]

    manager.pop()

    assert log == ["below"]


def test_pop_emits_the_exit_request_without_touching_running() -> None:
    game = _GameStub()
    manager = SceneManager(game)  # type: ignore[arg-type]
    manager.switch(_Scene(game))  # type: ignore[arg-type]
    seen: list[AppExitRequested] = []
    game.events.subscribe(AppExitRequested, seen.append)

    manager.pop()

    assert manager.current is None
    assert game.running is True
    assert len(seen) == 1
