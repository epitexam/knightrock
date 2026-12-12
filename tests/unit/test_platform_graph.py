"""The platform graph: merged surfaces, typed edges and a full route."""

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
    assert route[0].kind is Step.WALK
    assert route[0].x == 250.0


def test_a_target_across_a_gap_is_a_jump_from_the_edge() -> None:
    route = _graph().route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route[0].kind is Step.JUMP
    assert route[0].x == 300.0  # the right edge of the starting surface


def test_a_target_on_a_ledge_above_is_reachable_by_a_jump() -> None:
    route = _graph().route((50.0, 100.0), (140.0, 60.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route[0].kind is Step.JUMP


def test_a_target_below_is_a_drop_from_an_edge() -> None:
    route = _graph().route((250.0, 100.0), (50.0, 200.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert route[0].kind is Step.DROP
    assert route[0].x in (0.0, 300.0)


def test_a_route_can_chain_several_steps() -> None:
    route = _graph().route((250.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert len(route) >= 1
    assert all(step.landing_y >= 0.0 for step in route)


def test_a_solid_floor_only_drops_at_its_ends() -> None:
    graph = PlatformGraph.build([_solid(0.0, 100.0, 300.0), _solid(0.0, 200.0, 300.0)])
    origin = graph.surface_at(150.0, 100.0, 400.0)
    assert origin is not None
    edges = [edge for edge in graph._edges(origin, 0.0, 0.0, 400.0) if edge.kind is Step.DROP]
    assert {edge.x for edge in edges} == {0.0, 300.0}


def test_a_one_way_platform_can_be_dropped_through_anywhere() -> None:
    upper = SimpleNamespace(hitbox=pygame.FRect(0.0, 100.0, 300.0, 20.0), one_way=True)
    graph = PlatformGraph.build([upper, _solid(0.0, 200.0, 300.0)])
    origin = graph.surface_at(150.0, 100.0, 400.0)
    assert origin is not None
    edges = {edge.x for edge in graph._edges(origin, 0.0, 0.0, 400.0) if edge.kind is Step.DROP}
    assert len(edges) > 2


def test_an_island_out_of_jump_range_has_no_route() -> None:
    route = _graph().route((50.0, 100.0), (450.0, 100.0), 50.0, 80.0, 400.0)
    assert route is None


def test_the_same_question_always_gets_the_same_answer() -> None:
    graph = _graph()
    first = graph.route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    second = graph.route((50.0, 100.0), (450.0, 100.0), 150.0, 80.0, 400.0)
    assert first == second


def test_a_route_chains_a_jump_then_a_drop() -> None:
    graph = PlatformGraph.build(
        [
            _solid(0.0, 100.0, 300.0),
            _solid(400.0, 100.0, 100.0),
            _solid(500.0, 200.0, 100.0),  # only under the island's far edge
        ]
    )
    route = graph.route((50.0, 100.0), (510.0, 200.0), 150.0, 80.0, 400.0)
    assert route is not None
    assert [step.kind for step in route[:2]] == [Step.JUMP, Step.DROP]
