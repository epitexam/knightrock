"""The F12 layer paints what the AI knows, and nothing when it is off."""

import os
from types import SimpleNamespace

import pygame
import pytest

from src.presentation.display.framing import Framing
from src.presentation.rendering.camera import Camera
from src.presentation.ui.panel_renderer import PanelRenderer
from src.presentation.ui.world_ui import WorldUI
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
