from collections.abc import Callable, Sequence

import pygame

from src.platform.assets import AssetLibrary
from src.presentation.fx.adapter import PresentationFx
from src.presentation.rendering.adapter import build_presentation_renderer
from src.presentation.rendering.camera import Camera
from src.shared.contracts import AssetPort, InputPort
from src.shared.events import EventBus
from src.simulation.data.provider import GameplayData
from src.simulation.level.level import Level
from src.simulation.level.level_data import LevelData
from src.simulation.settings import Tuning


def build_level(
    surface: pygame.Surface,
    level_data: LevelData,
    input_manager: InputPort,
    *,
    level_id: int = 0,
    events: EventBus | None = None,
    rollback_enabled: bool = False,
    gameplay_data: GameplayData | None = None,
    overlay: object | None = None,
    camera: Camera | None = None,
    asset_port: AssetPort | None = None,
    tuning: Tuning | None = None,
    held_keys: Callable[[], Sequence[bool]] | None = None,
    replay_seed: int | None = None,
) -> Level:
    renderer = build_presentation_renderer(surface, level_data.config, overlay, camera)
    return Level(
        surface,
        level_data,
        input_manager,
        level_id=level_id,
        events=events,
        rollback_enabled=rollback_enabled,
        gameplay_data=gameplay_data,
        renderer=renderer,
        camera=camera,
        asset_port=asset_port if asset_port is not None else AssetLibrary(),
        tuning=tuning,
        fx_port=PresentationFx(),
        held_keys=held_keys,
        replay_seed=replay_seed,
    )
