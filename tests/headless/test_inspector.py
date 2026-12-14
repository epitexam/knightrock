from types import SimpleNamespace
from unittest.mock import Mock

import pygame
import pytest

from src.application.scenes.gameplay_scene import GameplayScene
from src.platform.input.input_bindings import GameplayBindings, InputBindings
from src.presentation.ui.ui_manager import UIManager
from src.shared.input_actions import InputAction
from tests.fakes import game_shape
from tests.headless.arena import DATA, DT, arena, foe


def press(scene, key):
    scene.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key))


def click(scene, cmd):
    scene.debug.draw(scene.game, scene.level)
    scene.handle_event(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=scene.debug.view.controls[cmd].center
        )
    )


@pytest.fixture
def inspected(monkeypatch):
    pygame.init()
    pygame.display.set_mode((1152, 648))
    monkeypatch.setenv("DEBUG", "1")
    level, _, _ = arena()
    foe(level, "goblin", 200)
    game = game_shape(notice=Mock(), gameplay_data=DATA, ui=UIManager(level.surface))
    scene = GameplayScene(game, level=level)
    press(scene, pygame.K_TAB)
    return scene


def test_inspector_list_selection_and_filter(inspected):
    s = inspected
    d = s.debug
    assert d.active
    first = d.selected
    click(s, "pin")
    assert d.compare == first and d.selected == s.level.player.id
    click(s, "page/List")
    click(s, "pick/" + first)
    assert d.selected == first and not d.compare
    d.prepare(s.game, s.level)
    assert s.game.ui.world_ui.focus_ids == {first}
    click(s, "focus")
    d.prepare(s.game, s.level)
    assert not s.game.ui.world_ui.focus_ids
    click(s, "close")
    assert not d.active


def test_overlap_removal_and_selection(inspected):
    s = inspected
    d = s.debug
    other = foe(s.level, "shell", 200)
    other.hitbox.center = s.level.groups.fighters[1].hitbox.center
    s.game.shown_area = pygame.Rect(50, 20, 900, 570)
    d.draw(s.game, s.level)
    assert s.game.shown_area.contains(d.view.bounds)
    s.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=d.rects[other.id].center)
    )
    assert d.selected == other.id
    s.level.groups.fighters.remove(other)
    d.draw(s.game, s.level)
    assert "left the level" in d.rows(s.level)[0]
    click(s, "next")
    assert d.selected != other.id


def test_export_feedback_and_rebinding(inspected, tmp_path, monkeypatch):
    s = inspected
    monkeypatch.setenv("KNIGHTROCK_EXPORT_DIR", str(tmp_path))
    press(s, pygame.K_F9)
    assert "Select" in s.debug.messages[0]
    press(s, pygame.K_F8)
    press(s, pygame.K_F9)
    assert str(tmp_path) in s.debug.messages[0]
    assert list(tmp_path.glob("*.json"))
    monkeypatch.setenv("KNIGHTROCK_EXPORT_DIR", str(next(tmp_path.glob("*.json"))))
    press(s, pygame.K_F9)
    assert "failed" in s.debug.messages[0]
    bindings = GameplayBindings(keyboard={InputAction.THROW: pygame.K_m})
    s.game.settings = SimpleNamespace(bindings=InputBindings(gameplay=bindings))
    s.debug.prepare(s.game, s.level)
    assert s.game.ui.throw_key == "M"


def test_inspector_is_opt_in(monkeypatch, inspected):
    s = inspected
    press(s, pygame.K_TAB)
    monkeypatch.setenv("DEBUG", "0")
    press(s, pygame.K_TAB)
    assert not s.debug.active
    s.update(DT)


def test_messages_are_bounded_and_errors_do_not_repeat(inspected):
    s = inspected
    for i in range(10):
        s.debug.report(s.game, str(i))
    assert len(s.debug.messages) == 8
    s.level.spawn_system.last_error = "bad stance"
    s.update(DT)
    s.update(DT)
    assert s.debug.messages.count("bad stance") == 1
