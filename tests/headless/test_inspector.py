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


@pytest.mark.parametrize("index", range(4))
def test_projections_explain_the_control_without_changing_it(index):
    from hashlib import sha256

    from src.shared.debug_records import TickProbe
    from tests.headless.test_debug_diagnostics import CROSSINGS
    from tests.headless.test_enemy_navigation import EnemyState, _run, _traveller

    options, digest = CROSSINGS[index]
    guard = _traveller(EnemyState.CHASE, **options)
    guard.debug_probe = TickProbe(guard.id)
    path = _run(guard, 35)
    trials = guard.debug_probe.attempts
    expected = [
        ["excessive drop"] * 4,
        ["danger"] * 4,
        ["no support", "excessive drop", "no support", "no support"],
        ["accepted"],
    ]
    assert [t.result for t in trials] == expected[index]
    assert trials[0].steps == [68, 50, 15, 52][index]
    assert sha256(repr(path + _run(guard, 85)).encode()).hexdigest() == digest


def test_pausing_on_ledge_and_browsing_does_not_change_live_world(inspected):
    from unittest.mock import patch

    from tests.headless.test_enemy_navigation import EnemyState, _traveller

    s = inspected
    g = _traveller(EnemyState.CHASE, gap=40, hazard=(240, 380, 160, 28))
    d = s.debug
    d.select(g.id)
    h = d.history
    h.armed = True
    with (
        patch.object(s.level.groups, "fighters", [g]),
        patch.object(s.level, "update", side_effect=g.update) as update,
    ):
        for _ in range(40):
            s.update(DT)
            if not s.frozen:
                s.level.tick += 1
        assert s.frozen and update.call_count == 35 and not h.armed
        assert "Jump refused" in h.current().events
        assert h.current().attempts[-1].result == "danger"
        assert g.debug_probe is None
        before = (g.hitbox.copy(), g.rng.getstate())
        click(s, "page/Nav")
        click(s, "back")
        assert h.current().tick == 33
        click(s, "forward_event")
        click(s, "paths")
        click(s, "live")
        assert h.current().tick == 34
        assert (g.hitbox, g.rng.getstate()) == before


def test_bounded_history_and_sequence_after_restore(inspected):
    s = inspected
    h = s.debug.history
    for _ in range(310):
        s.update(DT)
    assert h.dropped == 10 and len(h.records) == 300
    seq = h.sequence
    s.level.tick = 14
    s.update(DT)
    assert h.sequence == seq + 1 and len(h.records) == 1
    assert h.current().tick == 14


def test_observation_preserves_squad_and_rng(monkeypatch):
    from src.application.debug.history import History
    from src.simulation.level.level import Level
    from tests.headless.test_squad_replay import squad_run

    expected = squad_run()
    h = History()
    original = Level.update

    def inspect(level, dt):
        with patch.object(Level, "update", original):
            h.update(level, level.groups.fighters[-1], dt)

    from unittest.mock import patch

    monkeypatch.setattr(Level, "update", inspect)
    assert squad_run() == expected
    assert any("Scores" in row for record in h.records for row in record.ai)


def test_navigation_capability_and_triggers(inspected):
    from dataclasses import replace

    from src.application.debug.history import navigation_rows
    from src.shared.debug_records import TickProbe

    s = inspected
    shell = foe(s.level, "shell", 500)
    assert any("False" in row for row in navigation_rows(shell, TickProbe(shell.id)))
    s.update(DT)
    h = s.debug.history
    r = h.current()
    h.append(replace(r, visible=True, role="flank", state="ledge"), "chase")
    h.append(replace(r, visible=False, role="-", state="ledge"), "chase")
    assert {"Repeat ledge", "Lost sight", "Role change"}.issubset(h.current().events)
    for i in range(60):
        h.append(replace(r, tick=i + 1, goal=(3000.0, 400.0)), r.state)
    assert "Stuck" in h.current().events


def test_selected_contact_reports_real_outcomes():
    from src.shared.debug_records import TickProbe
    from src.simulation.level.systems.combat_system import CombatSystem
    from tests.unit.helpers import entity_at, make_attack, make_phase

    attacker = entity_at(10.0, faction="A", definition=make_attack(make_phase(size=(30.0, 30.0))))
    target = entity_at(20.0, faction="B")
    immune = entity_at(21.0, faction="B")
    immune.invincibility_timer = 1.0
    missed = entity_at(120.0, faction="B")
    probe = TickProbe(attacker.id)
    system = CombatSystem()
    system.contact_system.debug_probe = probe
    attacker.combat.capture_attack_origin()
    assert attacker.combat.start_attack("test")
    attacker.combat.update(DT)
    attacker.combat.sync_attack_box()
    system.process_attacks([attacker, target, immune, missed])
    assert [(p.target, p.outcome, p.delta_hp) for p in probe.pairs] == [
        (target.id, "hit", -10),
        (immune.id, "invincible", 0),
        (missed.id, "no overlap", 0),
    ]
    assert probe.pairs[0].swept
    probe.other_id = immune.id
    assert probe.watches(attacker.id, immune.id)
    assert not probe.watches(attacker.id, target.id)


def test_attack_timeline_and_physics(inspected):
    from unittest.mock import patch

    from src.shared.input_state import InputState

    s = inspected
    level = s.level
    s.debug.select(level.player.id)
    for _ in range(60):
        s.update(DT)
    h = s.debug.history
    level.gameplay_loop.combat_system.hit_stop_timer = DT * 0.9
    s.game.settings = SimpleNamespace(bindings=InputBindings())
    press(s, pygame.K_a)
    s.update(DT)
    assert h.current().hit_stop
    assert "Key down attack1" in h.current().events
    assert not any(t.startswith("Consumed") for t in h.current().events)
    with patch.object(
        level.input_manager._provider,
        "poll",
        return_value=InputState(held_actions=frozenset({InputAction.ATTACK_1})),
    ):
        s.update(DT)
    record = h.current()
    assert "Consumed attack1" in record.events
    assert record.attack
    assert record.physics
    click(s, "page/Fight")
    click(s, "page/Body")
    s.debug.draw(s.game, level)


def test_air_showcase_refusal_freezes_at_the_decision(inspected):
    from unittest.mock import patch

    s = inspected
    h = s.debug.history
    s.debug.select(s.level.player.id)
    for _ in range(60):
        s.update(DT)
    h.trigger = h.triggers.index("Refusal")
    h.armed = True
    with patch.object(
        s.level.gameplay_loop, "_held_keys", return_value=[k == pygame.K_9 for k in range(256)]
    ):
        s.update(DT)
    assert s.frozen
    assert "air_slash · stance" in h.current().events
