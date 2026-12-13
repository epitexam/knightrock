from functools import lru_cache

from src.simulation.combat.frame_data import (
    AttackDefinition,
    HitboxSpec,
    interpolate_shape_keyframes,
)
from src.simulation.combat.shapes import ShapePose, broadphase_aabb
from src.simulation.entities.shots import SHOTS, ShotSpec
from src.simulation.settings import Simulation


def _forward_edge(box: HitboxSpec, frame: int) -> float:
    (size, offset), angle = interpolate_shape_keyframes(
        box.keyframes, (box.size, box.offset), frame, box.easing
    )
    pose = ShapePose(box.shape, size, offset, angle if box.keyframes else box.angle)
    return box.anchor_offset[0] + broadphase_aabb(pose).right


def _flight(shot: ShotSpec, height: float) -> float:
    dt = Simulation.TICK_DURATION
    x, y = shot.muzzle
    vy = shot.rise
    remaining = shot.config.lifetime
    half_width, half_height = (value / 2 for value in shot.config.size)
    while remaining > dt:
        vy += shot.config.gravity * dt
        y += vy * dt
        if y + half_height >= height / 2:
            break
        x += shot.speed * dt
        remaining -= dt
    return x + half_width


@lru_cache(maxsize=128)
def attack_extent(
    attack: AttackDefinition, chase_speed: float, height: float
) -> tuple[float, float]:
    step = chase_speed * attack.attack_move_multiplier * Simulation.TICK_DURATION
    travel = 0.0
    best_edge = best_travel = 0.0
    for phase in attack.phases:
        if phase.launches:
            edge = _flight(SHOTS[phase.launches], height)
            if edge + travel > best_edge + best_travel:
                best_edge, best_travel = edge, travel
            continue
        for frame in range(phase.startup_frames, phase.startup_frames + phase.active_frames):
            travel += step
            edge = max(_forward_edge(box, frame) for box in phase.boxes)
            if edge + travel > best_edge + best_travel:
                best_edge, best_travel = edge, travel
    return best_edge, best_travel
