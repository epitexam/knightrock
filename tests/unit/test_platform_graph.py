"""The platform graph: merged surfaces and the first step of a route."""

from types import SimpleNamespace

import pygame

from src.simulation.physics.platform_graph import PlatformGraph, Step


def _solid(x: float, y: float, width: float, height: float = 20.0) -> SimpleNamespace:
    return SimpleNamespace(hitbox=pygame.FRect(x, y, width, height))


def _graph() -> PlatformGraph:
    return PlatformGraph.build(
        [
            _solid(0.0, 100.0, 200.0),  # floor, two contiguous tiles
            _solid(200.0, 100.0, 100.0),
            _solid(120.0, 60.0, 40.0),  # ledge above the floor
            _solid(400.0, 100.0, 100.0),  # island across a 100 px gap
            _solid(0.0, 200.0, 200.0),  # basement below the floor
        ]
    )


def test_contiguous_tops_merge_into_one_surface() -> None:
    surfaces = _graph().surfaces
    assert (100.0, 0.0, 300.0) in [(s.y, s.left, s.right) for s in surfaces]
    assert (100.0, 400.0, 500.0) in [(s.y, s.left, s.right) for s in surfaces]


def test_surface_at_finds_what_is_underfoot() -> None:
    graph = _graph()
    index = graph.surface_at(50.0, 100.0, 400.0)
    assert index is not None
    assert graph.surfaces[index].left == 0.0
    assert graph.surface_at(350.0, 100.0, 400.0) is None  # over the gap
    assert graph.surface_at(50.0, 180.0, 400.0) is not None  # airborne above the basement


def test_a_target_on_the_same_surface_is_a_walk() -> None:
    route = _graph().route((50.0, 100.0), (250.0, 100.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route.kind is Step.WALK
    assert route.x == 250.0


def test_a_target_across_a_gap_is_a_jump_from_the_edge() -> None:
    route = _graph().route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route.kind is Step.JUMP
    assert route.x in (0.0, 300.0)  # an edge of the starting surface


def test_a_target_on_a_ledge_above_is_reachable_by_a_jump() -> None:
    route = _graph().route((50.0, 100.0), (140.0, 60.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route.kind is Step.JUMP


def test_a_target_below_is_a_drop() -> None:
    route = _graph().route((250.0, 100.0), (50.0, 200.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route.kind is Step.DROP


def test_an_island_out_of_jump_range_has_no_route() -> None:
    route = _graph().route((50.0, 100.0), (450.0, 100.0), 50.0, 80.0, 400.0)
    assert route is None


def test_the_same_question_always_gets_the_same_answer() -> None:
    graph = _graph()
    first = graph.route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    second = graph.route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    assert first == second
