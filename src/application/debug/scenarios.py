"""Reproducible, in-memory levels assembled through the gameplay factory."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import pygame

from src.application.level_factory import build_level
from src.platform.assets import AssetLibrary
from src.platform.input.input_manager import InputManager
from src.platform.input.input_provider import InputProvider
from src.shared.contracts import InputPort
from src.shared.input_state import InputState
from src.shared.paths import resource_path
from src.simulation.data.provider import GameplayData
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.level.level import Level
from src.simulation.level.level_data import (
    LevelConfig,
    LevelData,
    ObjectData,
    ObjectLayerData,
    TileLayerData,
)
from src.simulation.level.world_builder import FLOOR_SPIKES_ART
from src.simulation.settings import World
from src.simulation.states.enemy_states import EnemyState

LAB_ID = -1
LAYOUTS = ("flat", "wall", "gap", "spikes", "ceiling", "search", "pair", "range")
DISTANCES = (48, 64, 100, 160, 240, 320, 480, 640)
COUNTS = (1, 2, 3, 8, 24)
TILE = World.TILE_SIZE
FLOOR = TILE * 7
CENTER = TILE * 8.5


class LabAssets(AssetLibrary):
    def frames(self, relative_directory: str | Path) -> list[pygame.Surface]:
        if str(relative_directory) != FLOOR_SPIKES_ART:
            return super().frames(relative_directory)
        spikes = pygame.Surface((64, 22), pygame.SRCALPHA)
        for x in range(0, 64, 16):
            pygame.draw.polygon(spikes, (244, 97, 96), [(x, 21), (x + 8, 0), (x + 15, 21)])
        return [spikes]


class LabControls(InputProvider):
    def __init__(self, source: InputPort | None = None) -> None:
        self.source = source
        self.input = InputState()
        self.keys: Sequence[bool] = ()
        self.keyboard: Callable[[], Sequence[bool]] | None = None

    def poll(self) -> InputState:
        if self.source is not None:
            self.source.update()
            self.input = self.source.snapshot()[0]
        return self.input

    def held(self) -> Sequence[bool]:
        if self.keyboard is not None:
            self.keys = self.keyboard()
        return self.keys


def _object(name: str, x: float, y: float, w: int = 0, h: int = 0, **props: object) -> ObjectData:
    return ObjectData(name, x, y, w, h, None, None, None, props)


def _tile(w: int, h: int) -> pygame.Surface:
    surface = pygame.Surface((w, h))
    surface.fill((42, 58, 77))
    pygame.draw.line(surface, (139, 184, 199), (0, 0), (w, 0), 3)
    for x in range(0, w, 32):
        pygame.draw.line(surface, (61, 81, 104), (x, 4), (x, 11))
    return surface


def _terrain(layout: str) -> list[tuple[int, int, pygame.Surface]]:
    if layout in ("gap", "spikes", "ceiling"):
        tiles = [(0, 7, _tile(TILE * 8, 192)), (9, 7, _tile(TILE * 9, 192))]
    else:
        tiles = [(0, 7, _tile(TILE * 18, 192))]
    if layout == "ceiling":
        tiles.append((6, 5, _tile(TILE * 5, 48)))
    if layout == "wall":
        tiles.append((8, 6, _tile(TILE, TILE)))
    return tiles


@dataclass(frozen=True, slots=True)
class Scenario:
    profile: str = "goblin"
    layout: str = "flat"
    distance: int = 240
    count: int = 1
    reverse: bool = False
    seed: int = 67
    move: int = 0

    def validate(self, data: GameplayData) -> None:
        if self.profile not in data.enemies or self.layout not in LAYOUTS:
            raise ValueError("Unknown enemy or layout")
        if self.count not in COUNTS or self.distance not in DISTANCES:
            raise ValueError("Unknown count or distance")
        if not 0 <= self.move < max(1, len(data.enemies[self.profile].moves)):
            raise ValueError("Unknown move")

    def change(self, key: str, data: GameplayData) -> Scenario:
        if key == "profile":
            names = tuple(data.enemies)
            return replace(
                self, profile=names[(names.index(self.profile) + 1) % len(names)], move=0
            )
        if key == "layout":
            return replace(self, layout=LAYOUTS[(LAYOUTS.index(self.layout) + 1) % len(LAYOUTS)])
        if key == "count":
            return replace(self, count=COUNTS[(COUNTS.index(self.count) + 1) % len(COUNTS)])
        if key == "distance":
            return replace(
                self, distance=DISTANCES[(DISTANCES.index(self.distance) + 1) % len(DISTANCES)]
            )
        if key == "seed":
            return replace(self, seed=self.seed + 1)
        if key == "move":
            return replace(
                self, move=(self.move + 1) % max(1, len(data.enemies[self.profile].moves))
            )
        if key == "reverse":
            return replace(self, reverse=not self.reverse)
        return self

    def spacing(self, data: GameplayData) -> float:
        if self.layout == "range":
            moves = data.enemies[self.profile].moves
            if moves:
                return moves[self.move].range
        if self.layout in ("wall", "gap", "spikes", "ceiling"):
            return max(160, self.distance)
        return self.distance

    def positions(self, data: GameplayData) -> tuple[float, ...]:
        side = -1 if self.reverse else 1
        spacing = self.spacing(data)
        count = max(self.count, {"search": 3, "pair": 2}.get(self.layout, 1))
        anchor = CENTER - side * spacing / 2
        stride = min(52.0, (min(anchor, 18 * TILE - anchor) - 44) / max(1, count - 1))
        return (CENTER + side * spacing / 2, *(anchor - side * i * stride for i in range(count)))

    def geometry(self, data: GameplayData) -> LevelData:
        self.validate(data)
        player, *guards = self.positions(data)
        objects = [_object("player", player - data.player.size[0] / 2, FLOOR - data.player.size[1])]
        size = data.enemies[self.profile].size
        objects.extend(
            _object(self.profile, x - size[0] / 2, FLOOR - size[1], reverse=self.reverse)
            for x in guards
        )
        if self.layout == "spikes":
            objects.append(
                _object("floor_spike", TILE * (7 if self.reverse else 9), FLOOR - 22, 64, 22)
            )
        if self.layout == "search":
            objects.extend(_object("hide_zone", x, FLOOR - 80, 95, 80) for x in (185, 490, 810))
        return LevelData(
            18,
            11,
            TILE,
            {"Terrain": TileLayerData("Terrain", _terrain(self.layout))},
            {"Actors": ObjectLayerData("Actors", objects)},
            LevelConfig(death_border_bottom=620),
        )


def build_scenario(
    spec: Scenario,
    data: GameplayData,
    controls: LabControls,
    surface: pygame.Surface,
    overlay: object | None = None,
) -> Level:
    level = build_level(
        surface,
        spec.geometry(data),
        InputManager(controls),
        gameplay_data=data,
        overlay=overlay,
        level_id=LAB_ID,
        held_keys=controls.held,
        replay_seed=spec.seed,
        asset_port=LabAssets(),
    )
    no_art = not Path(resource_path("assets/graphics")).is_dir()
    for fighter, x in zip(level.groups.fighters, spec.positions(data), strict=True):
        if no_art:
            fighter.animator = None
        fighter.hitbox.midbottom = (x, FLOOR)
        fighter.old_hitbox = fighter.hitbox.copy()
        fighter.velocity.update(0, 0)
        fighter.on_surface["floor"] = True
        fighter.sync_rects()
        if isinstance(fighter, Enemy):
            fighter.facing_right = not spec.reverse
            fighter.patrol_direction = -1 if spec.reverse else 1
            if spec.layout == "search" and fighter.config.has_ai:
                fighter.perception.has_last_known = True
                fighter.perception.last_known_x = CENTER
                fighter.perception.last_known_y = FLOOR - 24
                fighter.state_machine.change_state(EnemyState.SEARCH, force=True)
        else:
            fighter.facing_right = spec.reverse
    return level
