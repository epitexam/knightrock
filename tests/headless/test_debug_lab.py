from dataclasses import replace

import pygame
import pytest

from src.application.debug.scenarios import LAB_ID, LAYOUTS, LabControls, Scenario, build_scenario
from src.application.scenes.gameplay_scene import GameplayScene
from src.application.scenes.menu_scene import MenuScene
from src.simulation.settings import Debug
from tests.headless.arena import DATA, DT
from tests.headless.test_inspector import click, press


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", tuple(DATA.enemies))
def test_laboratory_uses_real_profiles(layout, name):
    s = Scenario(name, layout)
    level = build_scenario(s, DATA, LabControls(), pygame.Surface((1152, 648)))
    actor = level.groups.fighters[1]
    assert actor.enemy_type == name
    assert abs(level.player.hitbox.centerx - actor.hitbox.centerx) == pytest.approx(s.spacing(DATA))
    if name != "dummy":
        assert actor.platform_graph is level.platform_graph
    for _ in range(12):
        level.update(DT)
    assert level.tick == 12 and not level.exit_reached
    assert bool(level.groups.hazard_sprites) == (layout == "spikes")


def test_lab_rebuilds_in_both_directions_and_can_add_profile():
    data = replace(DATA, enemies={**DATA.enemies, "visitor": DATA.enemies["goblin"]})
    spec = Scenario("seer", "wall").change("profile", data)
    assert spec.profile == "visitor"
    for reverse in (True, False):
        s = replace(spec, reverse=reverse)
        a = build_scenario(s, data, LabControls(), pygame.Surface((1152, 648)))
        b = build_scenario(s, data, LabControls(), pygame.Surface((1152, 648)))
        assert a.groups.fighters[1].facing_right != reverse
        for _ in range(50):
            a.update(DT)
            b.update(DT)
            assert [e.hitbox for e in a.groups.fighters] == [e.hitbox for e in b.groups.fighters]


def test_lab_menu_and_controls(game_runtime, monkeypatch):
    game = game_runtime
    save = (game.save_game.last_level_id, set(game.save_game.unlocked_levels))
    menu = MenuScene(game)
    game.scene_manager.switch(menu)
    monkeypatch.setattr(Debug, "_override", False)
    press(menu, pygame.K_TAB)
    assert game.scene_manager.current is menu
    monkeypatch.setattr(Debug, "_override", True)
    press(menu, pygame.K_TAB)
    s = game.scene_manager.current
    assert isinstance(s, GameplayScene) and s.level_id == LAB_ID and s.frozen
    active = s.level
    s.draw(game.render_target)
    for command in ("layout", "profile", "distance", "reverse", "count", "seed", "move"):
        click(s, "lab/" + command)
    assert s.level is active
    click(s, "lab/load")
    assert s.level is not active and s.debug.scenario.profile == "slime"
    press(s, pygame.K_F7)
    s.update(DT)
    assert s.level.tick == 1
    click(s, "lab/reset")
    assert s.level.tick == 0 and s.frozen
    click(s, "lab/menu")
    assert isinstance(game.scene_manager.current, MenuScene)
    assert (game.save_game.last_level_id, set(game.save_game.unlocked_levels)) == save


def test_real_lab_refusal_is_inspectable(game_runtime, monkeypatch):
    monkeypatch.setattr(Debug, "_override", True)
    s = GameplayScene(game_runtime, LAB_ID)
    s.load_scenario(Scenario(layout="spikes"))
    s.debug.history.armed = True
    press(s, pygame.K_F6)
    for _ in range(180):
        s.update(DT)
    record = s.debug.history.current()
    assert s.frozen and "Jump refused" in record.events
    assert all(t.result != "accepted" for t in record.attempts)
    assert s.level.tick == record.tick + 1
    s.debug.page = "Nav"
    s.draw(game_runtime.render_target)
