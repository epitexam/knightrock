"""Cone and occlusion primitives: pure geometry, no world, no randomness."""

import math

import pygame
import pytest

from src.simulation.perception.geometry import (
    distance_falloff,
    eye_point,
    in_cone,
    line_is_clear,
    ray_hit_distance,
    sample_points,
    segment_first_hit,
)


def test_a_target_in_front_and_in_range_is_seen() -> None:
    assert in_cone((0.0, 0.0), (1.0, 0.0), (100.0, 10.0), 200.0, math.radians(60)) is True


def test_a_target_behind_is_not_seen() -> None:
    assert in_cone((0.0, 0.0), (1.0, 0.0), (-50.0, 0.0), 200.0, math.radians(60)) is False


def test_a_target_past_the_range_is_not_seen() -> None:
    assert in_cone((0.0, 0.0), (1.0, 0.0), (201.0, 0.0), 200.0, math.radians(60)) is False


def test_the_close_radius_is_felt_whatever_the_way_the_enemy_faces() -> None:
    assert in_cone((0.0, 0.0), (1.0, 0.0), (-30.0, 0.0), 200.0, math.radians(60), 40.0) is True


def test_a_zero_range_sees_nothing_and_a_full_angle_sees_everything() -> None:
    assert in_cone((0.0, 0.0), (1.0, 0.0), (1.0, 0.0), 0.0, math.pi) is False
    assert in_cone((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), 10.0, math.pi) is True


def test_a_zero_facing_cannot_look_and_a_target_at_the_eye_is_seen() -> None:
    assert in_cone((0.0, 0.0), (0.0, 0.0), (10.0, 0.0), 100.0, math.radians(60)) is False
    assert in_cone((0.0, 0.0), (0.0, 0.0), (0.0, 0.0), 100.0, math.radians(60)) is True


def test_attention_falls_linearly_from_full_to_the_edge_factor() -> None:
    assert distance_falloff(0.0, 100.0, 0.4) == 1.0
    assert distance_falloff(50.0, 100.0, 0.4) == pytest.approx(0.7)
    assert distance_falloff(100.0, 100.0, 0.4) == pytest.approx(0.4)
    # Past the edge it never grows again, and a zero range sees nothing.
    assert distance_falloff(200.0, 100.0, 0.4) == pytest.approx(0.4)
    assert distance_falloff(10.0, 0.0, 0.4) == 0.0


def test_the_box_index_returns_only_the_walls_a_segment_crosses() -> None:
    from src.simulation.perception.geometry import BoxIndex

    far = [pygame.FRect(float(i * 16), 400.0, 16.0, 40.0) for i in range(400)]
    near = [pygame.FRect(100.0, -10.0, 10.0, 40.0)]
    index = BoxIndex([*far, *near])
    found = index.near((0.0, 0.0), (200.0, 0.0))
    assert near[0] in found
    assert len(found) < 40  # not the whole level's walls
    assert index.near((0.0, 0.0), (200.0, 0.0)) == found


def test_the_coffin_is_a_cone_near_then_narrows_far_away() -> None:
    from src.simulation.perception.geometry import coffin_half_angle

    half = math.radians(55)
    assert coffin_half_angle(10.0, 300.0, half, 0.5, 0.6) == half
    assert coffin_half_angle(150.0, 300.0, half, 0.5, 0.6) == half
    far = coffin_half_angle(300.0, 300.0, half, 0.5, 0.6)
    assert 0.0 < far < half
    middle = coffin_half_angle(225.0, 300.0, half, 0.5, 0.6)
    assert far < middle < half
    # A very wide sense keeps its opening: its edge is not the problem.
    wide = math.radians(100)
    assert coffin_half_angle(300.0, 300.0, wide, 0.5, 0.6) == wide


def test_the_eye_is_high_on_the_body_and_the_samples_are_head_and_torso() -> None:
    box = pygame.FRect(0.0, 0.0, 40.0, 100.0)
    assert eye_point(box) == (20.0, 20.0)
    chest, belly, head, feet, middle = sample_points(box)
    assert chest == pytest.approx((20.0, 40.0))
    assert belly == pytest.approx((20.0, 65.0))
    assert head == pytest.approx((20.0, 20.0))
    assert feet == pytest.approx((20.0, 85.0))
    assert middle == pytest.approx((20.0, 50.0))


def test_the_box_index_never_misses_a_crossed_box() -> None:
    """The property the old sampled walk broke: a thin wall must not leak."""
    import random

    from src.simulation.perception.geometry import BoxIndex

    rng = random.Random(11)
    for _ in range(600):
        boxes = [
            pygame.FRect(
                rng.uniform(-200, 200),
                rng.uniform(-200, 200),
                rng.uniform(2, 24),
                rng.uniform(2, 24),
            )
            for _ in range(12)
        ]
        start = (rng.uniform(-250, 250), rng.uniform(-250, 250))
        end = (rng.uniform(-250, 250), rng.uniform(-250, 250))
        nearby = BoxIndex(boxes, cell_size=64.0).near(start, end)
        crossed = [box for box in boxes if segment_first_hit(start, end, [box]) is not None]
        assert all(box in nearby for box in crossed)


def test_the_cone_has_no_angular_hole() -> None:
    """Every direction inside the cone at a distance is seen, without gaps."""
    from src.simulation.perception.geometry import coffin_half_angle

    half = math.radians(55.0)
    reach = 360.0
    for distance in (20.0, 60.0, 120.0, 220.0, 320.0, 359.0):
        effective = coffin_half_angle(distance, reach, half, 0.5, 0.6)
        for step in range(-120, 121):
            angle = math.radians(step * 0.5)
            if abs(abs(angle) - effective) < 1e-6:
                continue  # exactly on the boundary: floating point may differ
            point = (distance * math.cos(angle), distance * math.sin(angle))
            assert in_cone((0.0, 0.0), (1.0, 0.0), point, reach, effective, 0.0) == (
                abs(angle) <= effective
            )


def test_the_contact_bubble_edge_is_not_ragged() -> None:
    """At exactly the radius every direction is inside, not every other one."""
    for step in range(0, 360, 5):
        angle = math.radians(step)
        point = (40.0 * math.cos(angle), 40.0 * math.sin(angle))
        assert in_cone((0.0, 0.0), (1.0, 0.0), point, 200.0, math.radians(10), 40.0) is True


def test_a_wall_between_the_two_points_blocks_the_line() -> None:
    wall = pygame.FRect(100.0, -10.0, 10.0, 40.0)
    assert line_is_clear((0.0, 0.0), (200.0, 0.0), [wall]) is False


def test_a_wall_past_the_target_or_behind_the_eye_does_not_block() -> None:
    ahead = pygame.FRect(300.0, -10.0, 10.0, 40.0)
    behind = pygame.FRect(-50.0, -10.0, 10.0, 40.0)
    assert line_is_clear((0.0, 0.0), (200.0, 0.0), [ahead, behind]) is True


def test_a_wall_containing_the_eye_blocks() -> None:
    wall = pygame.FRect(-10.0, -10.0, 20.0, 20.0)
    assert line_is_clear((0.0, 0.0), (200.0, 0.0), [wall]) is False


def test_a_grazing_corner_still_counts_as_a_hit() -> None:
    wall = pygame.FRect(100.0, 0.0, 10.0, 10.0)
    assert line_is_clear((0.0, 0.0), (200.0, 0.0), [wall]) is False


def test_the_first_hit_fraction_is_the_nearest_wall() -> None:
    near = pygame.FRect(50.0, -10.0, 10.0, 40.0)
    far = pygame.FRect(150.0, -10.0, 10.0, 40.0)
    assert segment_first_hit((0.0, 0.0), (200.0, 0.0), [far, near]) == 0.25


def test_a_ray_reports_the_distance_to_the_first_wall_or_the_full_reach() -> None:
    wall = pygame.FRect(50.0, -10.0, 10.0, 40.0)
    assert ray_hit_distance((0.0, 0.0), (1.0, 0.0), 200.0, [wall]) == 50.0
    assert ray_hit_distance((0.0, 0.0), (1.0, 0.0), 200.0, []) == 200.0
    assert ray_hit_distance((0.0, 0.0), (1.0, 0.0), 0.0, [wall]) == 0.0


def test_a_ducking_target_is_sampled_lower() -> None:
    box = pygame.FRect(0.0, 0.0, 40.0, 100.0)
    standing = sample_points(box)
    ducking = sample_points(box, low_stance=True)
    assert ducking[0][1] > standing[0][1]
    assert ducking[3] == standing[3]  # the feet do not move
