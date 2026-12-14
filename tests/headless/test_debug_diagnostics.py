from hashlib import sha256
from unittest.mock import patch

import pygame
import pytest

from src.presentation.display.framing import Framing
from src.presentation.rendering.camera import Camera
from src.presentation.ui.panel_renderer import PanelRenderer
from src.presentation.ui.world_ui import WorldUI
from src.simulation.level.systems.combat_system import CombatSystem
from src.simulation.perception.geometry import eye_point
from src.simulation.sprites import Sprite
from tests.headless.arena import DT, arena
from tests.headless.test_enemy_navigation import EnemyState, _run, _traveller
from tests.unit.helpers import entity_at, make_attack, make_phase

STOPPED = "c9b5e246221a4d916dd40002ad5f5cdb278ad27b6b34629741e96aae2139da7d"
CROSSED = "bc2096f3f57b380b921843e1711721a9070b5b7921ab1569dfd69ece53770b70"
CROSSINGS = [
    ({"gap": 240, "target": 500}, STOPPED),
    ({"gap": 40, "hazard": (240, 380, 160, 28)}, STOPPED),
    ({"gap": 40, "ceiling": True}, STOPPED),
    ({"gap": 40}, CROSSED),
]


@pytest.mark.parametrize(("options", "digest"), CROSSINGS)
def test_traversal_control(options, digest):
    guard = _traveller(EnemyState.CHASE, **options)
    assert sha256(repr(_run(guard, 120)).encode()).hexdigest() == digest


@pytest.fixture
def view():
    pygame.init()
    surface = pygame.Surface((1152, 648))
    guard = _traveller(EnemyState.SEARCH, start=300, target=300)
    camera = Camera(Framing(1152.0, 648.0))
    return WorldUI(PanelRenderer(surface))._perception, camera, guard


@pytest.mark.xfail(strict=True, reason="D1 sight origin")
def test_cone_starts_at_eye(view):
    layer, camera, guard = view
    with patch.object(layer, "_cone") as cone:
        layer.draw([guard], camera)
        assert cone.call_args.args[2] == eye_point(guard.hitbox)


@pytest.mark.xfail(strict=True, reason="D2 search marker")
def test_search_marker_tracks_sweep_and_disappears(view):
    layer, camera, guard = view
    guard.update(DT)
    with patch("pygame.draw.line", wraps=pygame.draw.line) as line:
        layer.draw_search_debug([guard], camera)
        assert line.call_count
        assert line.call_args.args[2][0] == pytest.approx(428, abs=1)
        guard.hide_zones = (pygame.FRect(400, 330, 40, 40),)
        guard.state_machine.change_state(EnemyState.IDLE, force=True)
        guard.state_machine.change_state(EnemyState.SEARCH, force=True)
        guard.update(DT)
        line.reset_mock()
        layer.draw_search_debug([guard], camera)
        assert line.call_count
        guard.state_machine.change_state(EnemyState.PATROL, force=True)
        line.reset_mock()
        layer.draw_search_debug([guard], camera)
        assert not line.call_count


@pytest.mark.xfail(strict=True, reason="D3 stale cone")
def test_cone_follows_changed_geometry(view):
    layer, camera, guard = view
    wall = Sprite((365, 0), surf=pygame.Surface((12, 640)), groups=())

    def farthest():
        with patch("pygame.draw.line", wraps=pygame.draw.line) as line:
            layer.draw([guard, wall], camera)
            return max(call.args[3][0] for call in line.call_args_list)

    assert farthest() == pytest.approx(365, abs=1)
    wall.rect.x = 405
    assert farthest() == pytest.approx(405, abs=1)


@pytest.mark.xfail(strict=True, reason="D4 duplicate trace")
def test_contact_rejection_never_duplicates_the_previous_hit():
    for reverse in (True, False):
        attacker = entity_at(
            10.0, faction="A", definition=make_attack(make_phase(size=(30.0, 30.0)))
        )
        target = entity_at(20.0, faction="B")
        immune = entity_at(21.0, faction="B")
        immune.invincibility_timer = 1.0
        hp = target.health, immune.health
        attacker.combat.capture_attack_origin()
        assert attacker.combat.start_attack("test")
        attacker.combat.update(DT)
        attacker.combat.sync_attack_box()
        system = CombatSystem()
        contacts = system.contact_system
        contacts.trace.enabled = True
        contacts.begin_tick()
        system.process_attacks(
            [attacker, immune, target] if reverse else [attacker, target, immune]
        )
        assert (hp[0] - target.health, hp[1] - immune.health) == (10.0, 0.0)
        assert [row.target_id for row in contacts.trace._buffer] == [target.id]


@pytest.mark.xfail(strict=True, reason="D5 clock correspondence")
def test_trace_keeps_contact_sequence_and_world_tick():
    level, _, _ = arena()
    loop = level.gameplay_loop
    loop.contact_system.trace.enabled = True
    level.update(DT)
    loop.combat_system.hit_stop_timer = DT * 2.5
    for _ in range(5):
        level.update(DT)
    trace = loop.contact_system.trace
    assert trace.tick == 3
    assert getattr(trace, "level_tick", None) == level.tick - 1 == 5
