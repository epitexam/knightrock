"""The F12 layer paints what the AI knows, and nothing when it is off."""

import os
from types import SimpleNamespace

import pygame
import pytest

from src.presentation.display.framing import Framing
from src.presentation.rendering.camera import Camera
from src.presentation.ui.panel_renderer import PanelRenderer
from src.presentation.ui.world_ui import WorldUI
from src.shared.render_hints import RenderHints
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import PerceptionState
from tests.unit.helpers import lit_pixels, overlay_entity

SIZE = (1024, 768)


@pytest.fixture(scope="module", autouse=True)
def _headless_display() -> None:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode(SIZE)


@pytest.fixture()
def world_ui() -> WorldUI:
    surface = pygame.display.get_surface()
    assert surface is not None
    surface.fill((0, 0, 0))
    ui = WorldUI(PanelRenderer(surface))
    for layer in ui.layers:
        ui.layers[layer] = False
    return ui


@pytest.fixture()
def camera() -> Camera:
    return Camera(Framing(float(SIZE[0]), float(SIZE[1])))


def _enemy() -> SimpleNamespace:
    return overlay_entity(
        perception=PerceptionState(
            visible=True,
            awareness=0.8,
            phase=Phase.SUSPICIOUS,
            has_last_known=True,
            last_known_x=220.0,
            last_known_y=120.0,
        ),
        vision_range=300.0,
        vision_fov_deg=110.0,
        vision_occluded=True,
        facing_right=True,
    )


@pytest.mark.parametrize(
    ("awareness", "expected"),
    [
        (0.0, ""),
        (0.35, "?"),
        (0.62, "??"),
        (0.85, "???"),
        (1.0, "!"),
    ],
)
def test_the_mark_rises_by_tier(awareness: float, expected: str) -> None:
    from src.simulation.perception.awareness import AwarenessConfig
    from src.simulation.perception.model import mark_tier

    assert mark_tier(awareness, AwarenessConfig()) == expected


def _band_above_bar(world_ui: WorldUI, enemy: SimpleNamespace) -> pygame.Rect:
    from src.presentation.ui.world_overlay.bars import health_bar_rect

    bar = health_bar_rect(
        world_ui.surface, enemy, Camera(Framing(float(SIZE[0]), float(SIZE[1]))).apply(enemy.hitbox)
    )
    assert bar is not None
    # Wider than the bar: a fanned multi-mark spreads past the bar's width.
    return pygame.Rect(bar.centerx - 48, max(0, bar.top - 48), 96, 48)


def _band_is_lit(world_ui: WorldUI, band: pygame.Rect) -> bool:
    return any(
        world_ui.surface.get_at((x, y))[:3] != (0, 0, 0)
        for x in range(band.left, band.right)
        for y in range(band.top, band.bottom)
    )


def test_a_fresh_mark_pops_on_the_always_on_pass(world_ui: WorldUI, camera: Camera) -> None:
    enemy = overlay_entity(
        perception=PerceptionState(phase=Phase.ALERT, awareness=1.0, visible=True),
        render_hints=RenderHints(perception_mark="!!", perception_mark_timer=0.5),
    )
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_health_bars([enemy], camera)
    assert _band_is_lit(world_ui, _band_above_bar(world_ui, enemy))


def test_a_calm_enemy_or_an_expired_mark_gets_nothing(world_ui: WorldUI, camera: Camera) -> None:
    calm = overlay_entity(perception=PerceptionState())
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_health_bars([calm], camera)
    assert not _band_is_lit(world_ui, _band_above_bar(world_ui, calm))

    expired = overlay_entity(
        perception=PerceptionState(phase=Phase.SUSPICIOUS),
        render_hints=RenderHints(perception_mark="?", perception_mark_timer=0.0),
    )
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_health_bars([expired], camera)
    assert not _band_is_lit(world_ui, _band_above_bar(world_ui, expired))


def test_the_glyph_cache_follows_the_font_size(world_ui: WorldUI) -> None:
    """A resize rebuilds the font larger; the cache must not serve the old size."""
    from src.presentation.ui.fonts import menu_font
    from src.shared.colors import Colors

    small = world_ui._perception._glyph_surface("!", menu_font(8), Colors.debug_awareness)
    large = world_ui._perception._glyph_surface("!", menu_font(16), Colors.debug_awareness)
    assert large.get_width() > small.get_width()
    assert large.get_height() > small.get_height()


def test_the_mark_bounces_up_and_down_on_its_way_up() -> None:
    from src.presentation.ui.world_overlay.perception import _mark_rise

    assert _mark_rise(0.0) == pytest.approx(0.0)
    assert _mark_rise(1.0) == pytest.approx(1.0)
    # A dip after the first bounce is exactly the back-and-forth the eye reads.
    assert _mark_rise(0.1) > _mark_rise(0.3)


def test_a_fresh_sound_draws_a_ring_and_an_old_one_does_not(
    world_ui: WorldUI, camera: Camera
) -> None:
    from src.simulation.perception.model import Stimulus

    fresh = overlay_entity(
        perception=PerceptionState(stimuli=(Stimulus("footstep", 120.0, 120.0, age=0.1),))
    )
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_sound_rings([fresh], camera)
    assert lit_pixels(world_ui.surface) > 0

    stale = overlay_entity(
        perception=PerceptionState(stimuli=(Stimulus("footstep", 120.0, 120.0, age=2.0),))
    )
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_sound_rings([stale], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_two_guards_hearing_one_sound_draw_one_ring(world_ui: WorldUI, camera: Camera) -> None:
    from src.simulation.perception.model import Stimulus

    stimulus = Stimulus("attack", 120.0, 120.0, priority=2, age=0.1)
    first = overlay_entity(perception=PerceptionState(stimuli=(stimulus,)))
    second = overlay_entity(perception=PerceptionState(stimuli=(stimulus,)))
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_sound_rings([first], camera)
    one = lit_pixels(world_ui.surface)
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_sound_rings([first, second], camera)
    assert lit_pixels(world_ui.surface) == one


def test_the_cone_fan_has_no_angular_gap_larger_than_its_step() -> None:
    import math

    from src.presentation.ui.world_overlay.perception import CONE_MAX_STEP_RAD, _cone_angles

    eye = (100.0, 100.0)
    facing = 0.0
    half = math.radians(60.0)
    walls = [pygame.FRect(300.0, 50.0, 20.0, 120.0)]
    angles = _cone_angles(eye, facing, half, 400.0, walls)
    deltas = sorted((angle - facing + math.pi) % (2.0 * math.pi) - math.pi for angle in angles)
    gaps = [right - left for left, right in zip(deltas, deltas[1:], strict=False)]
    assert max(gaps) <= CONE_MAX_STEP_RAD + 1e-6


def _attacking_enemy(*, unblockable: bool = False, sub: str = "startup") -> SimpleNamespace:
    return overlay_entity(
        combat=SimpleNamespace(
            state=SimpleNamespace(
                attack_name="claw_swipe",
                sub_state=SimpleNamespace(value=sub),
                current_phase_def=SimpleNamespace(hit=SimpleNamespace(unblockable=unblockable)),
            )
        )
    )


def test_an_attacking_enemy_gets_a_phase_band(world_ui: WorldUI, camera: Camera) -> None:
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_combat_tells([_attacking_enemy()], camera)
    assert lit_pixels(world_ui.surface) > 0


def test_an_unblockable_attack_gets_a_red_fang(world_ui: WorldUI, camera: Camera) -> None:
    from src.shared.colors import Colors

    enemy = _attacking_enemy(unblockable=True)
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_combat_tells([enemy], camera)
    screen = camera.apply(enemy.hitbox)
    red = Colors.debug_awareness
    assert any(
        world_ui.surface.get_at((x, y))[:3] == red
        for x in range(int(screen.left), int(screen.right))
        for y in range(int(screen.top) - 10, int(screen.top))
    )


def test_the_band_colour_follows_the_phase(world_ui: WorldUI, camera: Camera) -> None:
    from src.shared.colors import Colors

    for sub, color in (("startup", Colors.debug_lkp), ("active", Colors.debug_awareness)):
        enemy = _attacking_enemy(sub=sub)
        world_ui.surface.fill((0, 0, 0))
        world_ui._perception.draw_combat_tells([enemy], camera)
        screen = camera.apply(enemy.hitbox)
        found = any(
            world_ui.surface.get_at((x, y))[:3] == color
            for x in range(int(screen.left), int(screen.right))
            for y in range(int(screen.top) - 6, int(screen.top) - 2)
        )
        assert found, sub


def test_the_player_gets_no_combat_band(world_ui: WorldUI, camera: Camera) -> None:
    enemy = _attacking_enemy()
    enemy.faction = "player"
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_combat_tells([enemy], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_no_band_without_an_attack(world_ui: WorldUI, camera: Camera) -> None:
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_combat_tells([overlay_entity()], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_a_bark_is_drawn_while_its_timer_runs(world_ui: WorldUI, camera: Camera) -> None:
    speaker = overlay_entity(render_hints=RenderHints(bark_key="bark.flank", bark_timer=0.5))
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_barks([speaker], camera)
    assert lit_pixels(world_ui.surface) > 0

    silent = overlay_entity(render_hints=RenderHints(bark_key="bark.flank", bark_timer=0.0))
    world_ui.surface.fill((0, 0, 0))
    world_ui._perception.draw_barks([silent], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_a_multi_mark_fans_wider_than_a_single_one(world_ui: WorldUI, camera: Camera) -> None:
    def lit(mark: str) -> int:
        enemy = overlay_entity(
            render_hints=RenderHints(perception_mark=mark, perception_mark_timer=0.5)
        )
        world_ui.surface.fill((0, 0, 0))
        world_ui.draw_health_bars([enemy], camera)
        band = _band_above_bar(world_ui, enemy)
        return sum(
            1
            for x in range(band.left, band.right)
            for y in range(band.top, band.bottom)
            if world_ui.surface.get_at((x, y))[:3] != (0, 0, 0)
        )

    assert lit("!!!") > lit("!")


def test_search_debug_draws_the_belief_and_the_target(world_ui: WorldUI, camera: Camera) -> None:
    from src.simulation.perception.belief_map import BeliefMap

    belief = BeliefMap(cell_size=64.0)
    belief.seed(120.0, 120.0)
    enemy = overlay_entity(
        belief_map=belief,
        state_machine=SimpleNamespace(
            current_state_name="search",
            states={"search": SimpleNamespace(search_target_x=120.0)},
        ),
    )
    world_ui.layers["perception"] = True
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_debug_overlays([enemy], camera)
    assert lit_pixels(world_ui.surface) > 0


def test_search_debug_is_empty_without_belief_or_target(world_ui: WorldUI, camera: Camera) -> None:
    world_ui.layers["perception"] = True
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_debug_overlays([overlay_entity()], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_perception_layer_off_draws_nothing(world_ui: WorldUI, camera: Camera) -> None:
    world_ui.draw_debug_overlays([_enemy()], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_perception_layer_draws_cone_markers_and_certainty(
    world_ui: WorldUI, camera: Camera
) -> None:
    world_ui.layers["perception"] = True
    wall = SimpleNamespace(rect=pygame.FRect(160.0, 90.0, 20.0, 80.0))
    world_ui.draw_debug_overlays([_enemy(), wall], camera)
    assert lit_pixels(world_ui.surface) > 0


def test_an_enemy_with_no_vision_draws_no_cone(world_ui: WorldUI, camera: Camera) -> None:
    world_ui.layers["perception"] = True
    enemy = overlay_entity(perception=PerceptionState(), vision_range=0.0)
    world_ui.draw_debug_overlays([enemy], camera)
    assert lit_pixels(world_ui.surface) == 0


def test_a_checked_cell_is_drawn_grey(world_ui: WorldUI, camera: Camera) -> None:
    from src.shared.colors import Colors
    from src.simulation.perception.belief_map import BeliefMap

    belief = BeliefMap(cell_size=64.0)
    belief.seed(120.0, 120.0)
    belief.mark_searched_at(120.0, 120.0)
    world_ui.layers["perception"] = True
    world_ui.surface.fill((0, 0, 0))
    world_ui.draw_debug_overlays([overlay_entity(belief_map=belief)], camera)
    center_x, center_y = belief.center_of((1, 1))
    rect = camera.apply(pygame.FRect(center_x - 32.0, center_y - 32.0, 64.0, 64.0))
    assert world_ui.surface.get_at((round(rect.left), round(rect.centery)))[:3] == Colors.grey


def test_every_bark_key_has_words() -> None:
    from src.presentation.ui.text import t

    keys = (
        "bark.alert",
        "bark.suspicious",
        "bark.flank",
        "bark.respect",
        "bark.punish",
        "bark.hurt",
    )
    for key in keys:
        assert t(key) != key, key
