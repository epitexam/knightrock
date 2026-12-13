"""Behavioral tests for simulation suspension and player configuration."""

from types import SimpleNamespace
from unittest.mock import Mock

import pygame
import pytest

from src.presentation.fx.adapter import PresentationFx
from src.shared.render_hints import RenderHints
from src.simulation.ai.roles import RoleCoordinator
from src.simulation.combat.combat_component import NullCombatComponent
from src.simulation.entities.player_config import PlayerConfig
from src.simulation.entities.player_controllers import DashController
from src.simulation.level.level import Level
from src.simulation.level.level_data import LevelConfig, LevelData
from src.simulation.level.systems.feedback_system import FeedbackSystem
from src.simulation.level.systems.gameplay_loop import CombatLoop, GameplayLoop
from src.simulation.level.systems.hazard_system import HazardSystem
from src.simulation.level.systems.physics_system import PhysicsSystem
from src.simulation.level.systems.platform_system import PlatformSystem
from src.simulation.level.systems.progression_system import ProgressionSystem
from src.simulation.level.systems.respawn_system import PlayerRespawnSystem
from src.simulation.physics.movement import resolve_jump
from src.simulation.settings import Physics
from src.simulation.states.player_states import GUARD_MOVE_MULT, PlayerDashState, PlayerGuardState


class TrackingGroup(list):
    """Small group double that records update calls while remaining iterable."""

    def __init__(self, *sprites):
        super().__init__(sprites)
        self.update = Mock()

    def add(self, *sprites):
        self.extend(sprites)


def test_hit_stop_suspends_the_tick_that_expires_it() -> None:
    loop = CombatLoop()
    loop.combat_system.hit_stop_timer = 0.01

    effective_delta = loop.begin_tick(0.02)

    assert effective_delta == 0.0
    assert loop.combat_system.hit_stop_timer == 0.0
    assert loop.begin_tick(0.02) == pytest.approx(0.02)


def wire_world_systems(level: Level, groups, player) -> None:
    """Attach the world stages to a ``__new__``-built level (no ``__init__``).

    ``Level`` owns the systems and re-exposes their state, while the gameplay
    loop owns the order in which they run (audit F1.2/F1.6) — both references
    are wired here, with spies where the test asserts "never called".
    """
    level.spatial_hash = SimpleNamespace(update_all=Mock())  # type: ignore[assignment]
    # A ``__new__`` level has no renderer; DEBUG=1 makes Level.update update the
    # metrics overlay, so the double needs that dependency too.
    level.renderer = SimpleNamespace(overlay=Mock(), update_metrics=Mock())  # type: ignore[assignment]
    level_data = LevelData(
        width=20,
        height=10,
        tile_size=64,
        object_layers={},
        config=LevelConfig(death_border_bottom=0.0),
    )
    level.respawn_system = PlayerRespawnSystem(player, level_data)  # type: ignore[assignment]
    level.progression_system = ProgressionSystem(groups.exit_sprites)  # type: ignore[assignment]
    level.contact_damage_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.hazard_damage_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.spawn_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.camera_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.notification_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.tick_system = SimpleNamespace(process=Mock())  # type: ignore[assignment]
    level.rollback = Mock()  # type: ignore[assignment]
    level.gameplay_loop = GameplayLoop(  # type: ignore[assignment]
        platform_system=PlatformSystem(groups, level.spatial_hash),
        physics_system=PhysicsSystem(groups),
        hazard_system=HazardSystem(groups),
        contact_damage_system=level.contact_damage_system,
        hazard_damage_system=level.hazard_damage_system,
        respawn_system=level.respawn_system,
        progression_system=level.progression_system,
        spawn_system=level.spawn_system,
        camera_system=level.camera_system,
        notification_system=level.notification_system,
        tick_system=level.tick_system,
        projectile_system=SimpleNamespace(  # type: ignore[arg-type]
            process=Mock(), guard_events=[], impact_events=[]
        ),
        feedback_system=FeedbackSystem(groups, PresentationFx()),
    )
    level.gameplay_loop.combat_system.hit_stop_timer = 0.1
    # ``process`` now reports the entities it displaced, which the loop iterates
    # to re-sync their attack boxes. A bare Mock is not iterable, and a tick with
    # nobody overlapping is the common case this test is about.
    level.gameplay_loop.separation_system.process = Mock(return_value=[])
    level.gameplay_loop.combat_system.process_attacks = Mock()


def test_level_hit_stop_freezes_simulation_side_effects(monkeypatch) -> None:
    """A suspended tick runs no stage of the pipeline (audit F1.6).

    The level is built through ``__new__`` on purpose: the test injects world
    doubles and spies on every stage instead of loading a TMX level.
    """
    player = SimpleNamespace(
        crouching=False,
        throw_requested=False,
        throw_cooldown=0.0,
        is_dead=False,
        hitbox=pygame.FRect(0, 0, 48, 56),
        respawn=Mock(),
        die=Mock(),
        render_hints=RenderHints(),
        update=Mock(),
    )
    dead_enemy = SimpleNamespace(
        corpse_timer=0.0,
        is_dead=True,
        kill=Mock(),
        hitbox=pygame.FRect(200, 0, 48, 56),
        render_hints=RenderHints(),
        update=Mock(),
    )
    groups = SimpleNamespace(
        fighters=(),
        moving_platforms=TrackingGroup(),
        hazard_sprites=TrackingGroup(),
        collision_sprites=TrackingGroup(),
        entity_sprites=TrackingGroup(player, dead_enemy),
        fx_sprites=TrackingGroup(),
        combat_sprites=TrackingGroup(),
        exit_sprites=TrackingGroup(),
        movement_table=None,
        combat_table=None,
    )

    level = Level.__new__(Level)
    level.role_coordinator = RoleCoordinator()
    level.input_manager = Mock()
    level.player = player  # type: ignore[assignment]
    level.groups = groups  # type: ignore[assignment]
    level.tick = 0
    level.rollback_enabled = False
    level.events = None  # type: ignore[assignment]
    wire_world_systems(level, groups, player)

    level.respawn_timer = 0.75
    level.deaths = 0
    level.exit_reached = False

    exit_check = Mock(return_value=[object()])
    monkeypatch.setattr(pygame.sprite, "spritecollide", exit_check)

    level.update(0.016)

    level.spawn_system.process.assert_not_called()  # type: ignore[attr-defined]
    level.camera_system.process.assert_called_once_with(  # type: ignore[attr-defined]
        0.016, player, None
    )
    level.notification_system.process.assert_called_once()  # type: ignore[attr-defined]
    level.tick_system.process.assert_called_once_with(level, level.rollback)  # type: ignore[attr-defined]
    groups.moving_platforms.update.assert_not_called()
    groups.hazard_sprites.update.assert_not_called()
    player.update.assert_not_called()
    dead_enemy.update.assert_not_called()
    groups.fx_sprites.update.assert_not_called()
    level.spatial_hash.update_all.assert_not_called()  # type: ignore[attr-defined]
    level.gameplay_loop.separation_system.process.assert_not_called()
    level.gameplay_loop.combat_system.process_attacks.assert_not_called()
    level.contact_damage_system.process.assert_not_called()  # type: ignore[attr-defined]
    level.hazard_damage_system.process.assert_not_called()  # type: ignore[attr-defined]
    dead_enemy.kill.assert_not_called()
    player.respawn.assert_not_called()
    player.die.assert_not_called()
    exit_check.assert_not_called()
    assert level.respawn_timer == pytest.approx(0.75)
    assert level.exit_reached is False


def test_level_runs_every_pipeline_stage_when_the_tick_is_live(monkeypatch) -> None:
    """Once hit-stop expires the facade runs the whole pipeline (audit F1.6).

    Mirror of the frozen-tick test: same spies, no hit-stop, so every stage
    of ``GameplayLoop.update`` must have run exactly once.
    """
    player = SimpleNamespace(
        crouching=False,
        throw_requested=False,
        throw_cooldown=0.0,
        is_dead=False,
        hitbox=pygame.FRect(0, 0, 48, 56),
        on_surface={"floor": False, "left": False, "right": False},
        dash_started_this_frame=False,
        render_hints=RenderHints(),
        dash=None,
        velocity=pygame.math.Vector2(),
        state_machine=SimpleNamespace(current_state_name=None),
        respawn=Mock(),
        die=Mock(),
        faction="player",
        world_time_scale=1.0,
        update=Mock(),
        combat=NullCombatComponent(),
    )
    dead_enemy = SimpleNamespace(
        corpse_timer=0.0,
        is_dead=True,
        hitbox=pygame.FRect(200, 0, 48, 56),
        on_surface={"floor": False, "left": False, "right": False},
        kill=Mock(),
        image=pygame.Surface((48, 56)),
        rect=pygame.FRect(200, 0, 48, 56),
        facing_right=True,
        render_hints=RenderHints(),
        dash=None,
        velocity=pygame.math.Vector2(),
        state_machine=SimpleNamespace(current_state_name=None),
        faction="enemy",
        combat=NullCombatComponent(),
        update=Mock(),
    )
    groups = SimpleNamespace(
        fighters=(),
        moving_platforms=TrackingGroup(),
        hazard_sprites=TrackingGroup(),
        collision_sprites=TrackingGroup(),
        entity_sprites=TrackingGroup(player, dead_enemy),
        fx_sprites=TrackingGroup(),
        combat_sprites=TrackingGroup(),
        exit_sprites=TrackingGroup(),
        movement_table=None,
        combat_table=None,
    )
    level = Level.__new__(Level)
    level.role_coordinator = RoleCoordinator()
    level.input_manager = Mock()
    level.player = player  # type: ignore[assignment]
    level.groups = groups  # type: ignore[assignment]
    level.tick = 0
    level.rollback_enabled = False
    level.events = None  # type: ignore[assignment]
    wire_world_systems(level, groups, player)
    # No hit-stop: the tick is live.
    level.gameplay_loop.combat_system.hit_stop_timer = 0.0
    level.respawn_timer = 0.0
    level.deaths = 0
    level.exit_reached = False

    exit_check = Mock(return_value=[object()])
    monkeypatch.setattr(pygame.sprite, "spritecollide", exit_check)

    level.update(0.016)

    level.input_manager.update.assert_called_once()  # a live tick reads the input
    groups.moving_platforms.update.assert_called_once_with(pytest.approx(0.016))
    groups.hazard_sprites.update.assert_called_once_with(pytest.approx(0.016))
    player.update.assert_called_once_with(pytest.approx(0.016))
    dead_enemy.update.assert_called_once_with(pytest.approx(0.016))
    groups.fx_sprites.update.assert_called_once_with(pytest.approx(0.016))
    level.spatial_hash.update_all.assert_called_once()  # type: ignore[attr-defined]
    level.gameplay_loop.separation_system.process.assert_called_once()
    level.gameplay_loop.combat_system.process_attacks.assert_called_once()
    level.contact_damage_system.process.assert_called_once()  # type: ignore[attr-defined]
    level.hazard_damage_system.process.assert_called_once()  # type: ignore[attr-defined]
    # The corpse starts its linger, the living player was spared and the exit probe ran.
    dead_enemy.kill.assert_not_called()
    assert dead_enemy.corpse_timer > 0.0
    player.die.assert_not_called()
    player.respawn.assert_not_called()
    exit_check.assert_called_once()
    assert level.exit_reached is True
    level.spawn_system.process.assert_called_once()  # type: ignore[attr-defined]
    level.camera_system.process.assert_called_once_with(  # type: ignore[attr-defined]
        0.016, player, None
    )
    level.notification_system.process.assert_called_once()  # type: ignore[attr-defined]
    level.tick_system.process.assert_called_once_with(level, level.rollback)  # type: ignore[attr-defined]


def test_wall_jump_uses_entity_configuration() -> None:
    jump = SimpleNamespace(
        jump_buffer_timer=0.2,
        coyote_timer=0.0,
        jump_height=500.0,
        wall_jump_height=612.0,
        wall_jump_push_multiplier=1.75,
        wall_jump_lock_timer=0.0,
        wall_jump_lock_duration=0.27,
        wall_jump_min_lock=0.09,
        wall_jumps_left=2,
        midair_jumps_left=1,
    )
    entity = SimpleNamespace(
        velocity=pygame.Vector2(),
        speed=320.0,
        on_surface={"floor": False, "left": True, "right": False},
        jump=jump,
    )

    resolve_jump(entity)  # type: ignore[arg-type]

    assert entity.velocity.y == pytest.approx(-612.0)
    assert entity.velocity.x == pytest.approx(560.0)
    assert jump.wall_jump_lock_timer == pytest.approx(0.27)
    assert jump.wall_jumps_left == 1
    assert jump.jump_buffer_timer == 0.0


def _guarding_entity(**changes: object) -> SimpleNamespace:
    entity = SimpleNamespace(
        move_axis=1.0,
        guard_held=True,
        down_held=False,
        velocity=pygame.Vector2(),
        speed=350.0,
        floor_control=25.0,
        air_control=12.0,
        on_surface={"floor": True, "left": False, "right": False},
        combat=SimpleNamespace(movement_multiplier=1.0),
        handle_jump=lambda: None,
        apply_horizontal_movement=lambda dt: setattr(entity, "saw_axis", entity.move_axis),
        left_held=False,
        right_held=True,
        state_machine=SimpleNamespace(current_state_name="guard"),
    )
    for name, value in changes.items():
        setattr(entity, name, value)
    return entity


def test_the_guard_moves_slowly_and_drops_with_the_button() -> None:
    entity = _guarding_entity()
    state = PlayerGuardState(entity)

    assert state.update(1 / 60) is None
    assert entity.saw_axis == pytest.approx(GUARD_MOVE_MULT)
    assert entity.move_axis == pytest.approx(1.0)

    entity.guard_held = False
    assert state.update(1 / 60) == "walk_slow"


def test_down_added_to_the_guard_leaves_it_for_the_recharge() -> None:
    entity = _guarding_entity(down_held=True)

    assert PlayerGuardState(entity).update(1 / 60) is not None


def test_dash_uses_exposed_recharge_and_gravity_configuration() -> None:
    entity = SimpleNamespace(
        dash=DashController(
            PlayerConfig(
                dash_speed=1200.0,
                dash_duration=0.5,
                dash_recharge_time=0.85,
                dash_gravity_mult=0.4,
            ),
            original_hitbox_width=50.0,
        ),
        facing_right=True,
        left_held=False,
        right_held=False,
        move_axis=0.0,
        velocity=pygame.Vector2(),
        hitbox=pygame.FRect(0, 0, 50, 60),
        normal_gravity=2000.0,
        on_surface={"floor": False, "left": False, "right": False},
        open_dodge_window=lambda: None,
        announce=lambda *args, **kwargs: None,
    )
    entity.dash.charges = 2
    state = PlayerDashState(entity)

    state.enter()
    next_state = state.update(0.1)

    assert entity.dash.charges == 1
    assert entity.dash.recharge_timer == pytest.approx(0.85)
    assert entity.dash.duration_timer == pytest.approx(0.4)
    assert entity.hitbox.width == pytest.approx(30.0)
    assert entity.velocity.y == pytest.approx(80.0)
    assert next_state is None


def test_player_config_defaults_follow_central_settings() -> None:
    config = PlayerConfig()

    assert config.speed == Physics.PLAYER_SPEED
    assert config.dash_recharge_time == Physics.DASH_RECHARGE_TIME
    assert config.dash_gravity_mult == Physics.DASH_GRAVITY_MULT
