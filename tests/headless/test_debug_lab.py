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


@pytest.fixture
def bench(game_runtime, monkeypatch):
    monkeypatch.setattr(Debug, "_override", True)
    scene = GameplayScene(game_runtime, LAB_ID)
    scene.load_scenario(Scenario("dummy", distance=100))
    scene.lab_controls.source = scene.lab_controls.keyboard = None
    scene.debug.select(scene.level.player.id)
    scene.frozen = False
    return scene


def test_loop_during_jump_reports_posture_then_resumes(bench):
    from src.shared.input_actions import InputAction
    from src.shared.input_state import InputState

    bench.lab_controls.input = InputState(held_actions=frozenset({InputAction.JUMP}))
    bench.update(DT)
    bench.lab_controls.input = InputState()
    press(bench, pygame.K_F8)
    bench.update(DT)
    assert "needs a different posture" in bench.debug.last_error
    assert "Refusal" in bench.debug.history.current().events
    for _ in range(120):
        bench.update(DT)
    assert bench.level.player.combat.attacks_started and not bench.debug.last_error


@pytest.mark.parametrize("observer", ("player", "pair", "target"))
def test_projectile_contact_uses_the_shooter_in_the_inspector(bench, observer):
    player, target = bench.level.groups.fighters
    if observer != "player":
        bench.debug.select(target.id)
    if observer == "pair":
        bench.debug.compare = player.id
    before = target.health
    bench.lab_controls.keys = tuple(i == pygame.K_v for i in range(256))
    for _ in range(15):
        bench.update(DT)
        bench.lab_controls.keys = ()
        if target.health < before:
            break
    assert before - target.health == 10
    record = bench.debug.history.current()
    assert "Hit" in record.events
    assert [
        (p.source, p.target, p.delta_hp)
        for p in record.pairs
        if p.kind == "projectile" and p.outcome == "hit"
    ] == [(player.id, target.id, -10)]


def test_recycled_shots_get_distinct_tracks_and_rewind_restores_source(bench):
    level = bench.level
    shot = level.spawn_system.fire_test_projectile(level.player)
    bench.update(DT)
    first = bench.debug.history.current().shots[0][0]
    snapshot = level.save_state()
    for _ in range(15):
        bench.update(DT)
    new = level.projectile_system.spawn(shot.config, (100, 140), (100, 0), "enemy")
    assert new is shot
    bench.update(DT)
    assert first != bench.debug.history.current().shots[0][0]
    assert new.shooter_id is None
    level.load_state(snapshot)
    assert shot.shooter_id == level.player.id
    bench.update(DT)
    assert bench.debug.history.current().shots[0][0] == first


def test_search_records_visit_before_the_next_destination(bench):
    bench.load_scenario(Scenario(layout="search", distance=640))
    guard = bench.level.groups.fighters[1]
    x, y = guard.render_hints.search_goal
    bench.frozen = False
    bench.update(DT)
    record = bench.debug.history.current()
    assert f"Visited {x:.1f}, {y:.1f}" in record.events
    assert record.goal != (x, y)
    assert any(r.startswith("Cell ") for r in record.navigation)
    assert any("target" in r for r in bench.debug.rows(bench.level))
    bench.update(DT)
    assert not any(e.startswith("Visited") for e in bench.debug.history.current().events)


def test_rewind_to_latest_snapshot_starts_a_new_sequence(bench):
    level = bench.level
    level.rollback_enabled = True
    for _ in range(3):
        bench.update(DT)
    history = bench.debug.history
    seq = history.sequence
    assert history.current().tick == 2
    assert level.rollback.rollback_to(level, 2)
    bench.update(DT)
    assert history.current().tick == 3
    assert history.sequence == seq + 1 and len(history.records) == 1
