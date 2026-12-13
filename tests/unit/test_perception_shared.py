"""The two shared perception pieces: sound pathing and the team belief map."""

import math
from types import SimpleNamespace

import pygame
import pytest

from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.geometry import BoxIndex
from src.simulation.perception.sound_path import path_length
from src.simulation.settings import Perception as PerceptionSettings


def test_a_clear_path_is_the_straight_line() -> None:
    length = path_length((0.0, 0.0), (160.0, 0.0), [], 16.0)
    assert length is not None
    assert length == pytest.approx(160.0, rel=0.1)


def test_a_wall_forced_detour_is_longer_than_the_line() -> None:
    wall = pygame.FRect(70.0, -10.0, 20.0, 20.0)
    direct = path_length((0.0, 0.0), (160.0, 0.0), [], 16.0)
    detour = path_length((0.0, 0.0), (160.0, 0.0), [wall], 16.0)
    assert direct is not None and detour is not None
    assert detour > direct


def test_a_sealed_box_lets_no_sound_out() -> None:
    walls = [
        pygame.FRect(-10.0, -10.0, 120.0, 10.0),
        pygame.FRect(-10.0, 100.0, 120.0, 10.0),
        pygame.FRect(-10.0, -10.0, 10.0, 120.0),
        pygame.FRect(100.0, -10.0, 10.0, 120.0),
    ]
    assert path_length((40.0, 40.0), (300.0, 40.0), walls, 10.0) is None


def test_a_grid_too_large_for_the_budget_is_declined() -> None:
    assert path_length((0.0, 0.0), (5000.0, 5000.0), [], 8.0, max_cells=64) is None
    assert path_length((0.0, 0.0), (10.0, 10.0), [], 0.0) is None


def test_an_interest_ages_expires_and_is_bounded() -> None:
    from src.simulation.perception.interests import InterestBoard
    from src.simulation.settings import Perception as PerceptionSettings

    board = InterestBoard(limit=2)
    board.emit("corpse", 10.0, 20.0, lifetime=1.0)
    board.emit("corpse", 30.0, 20.0, lifetime=1.0)
    board.emit("slam", 50.0, 20.0, priority=3, lifetime=1.0)
    assert len(board.interests) == 2  # bounded, the priority one survives
    assert board.interests[0].kind == "slam"
    board.age(0.5)
    assert board.interests[0].age == pytest.approx(0.5)
    board.age(1.0)
    assert board.is_empty()
    assert PerceptionSettings.INTEREST_MAX >= 2


def test_the_interest_board_round_trips_through_plain_state() -> None:
    from src.simulation.perception.interests import InterestBoard

    board = InterestBoard()
    board.emit("corpse", 10.0, 20.0)
    board.age(0.5)
    saved = board.save_state()
    restored = InterestBoard()
    restored.load_state(saved)
    assert restored.interests == board.interests
    assert repr(restored.save_state()) == repr(saved)
    restored.load_state("bad")
    assert restored.is_empty()


def test_a_dying_enemy_leaves_a_corpse_interest() -> None:
    from src.simulation.level.systems.gameplay_loop import CombatLoop
    from src.simulation.perception.interests import InterestBoard

    board = InterestBoard()
    loop = CombatLoop()
    loop.interest_sink = board
    dead = SimpleNamespace(
        is_dead=True,
        corpse_timer=0.0,
        hitbox=pygame.FRect(10.0, 10.0, 20.0, 20.0),
        kill=lambda: None,
    )
    loop.remove_dead_entities([dead], player=None, delta_time=0.1)
    assert board.interests[0].kind == "corpse"
    assert (board.interests[0].x, board.interests[0].y) == (20.0, 20.0)


def test_the_stealth_read_prioritizes_the_worst_guard() -> None:
    from src.simulation.level.systems.gameplay_loop import stealth_state_of
    from src.simulation.perception.awareness import Phase

    assert stealth_state_of([], 0.0) == "exposed"
    assert stealth_state_of([], 0.5) == "hidden"
    assert stealth_state_of([Phase.UNAWARE, Phase.SUSPICIOUS], 0.0) == "suspicious"
    assert stealth_state_of([Phase.SUSPICIOUS, Phase.ALERT], 1.0) == "spotted"


def test_hide_zones_are_read_from_the_object_layer() -> None:
    from src.simulation.level.level import hide_zones_from
    from src.simulation.level.level_data import LevelData, ObjectData, ObjectLayerData

    zone = ObjectData(
        name="hide_zone",
        x=10.0,
        y=20.0,
        width=64.0,
        height=32.0,
        gid=None,
        image=None,
        points=None,
        properties={},
    )
    stray = ObjectData(
        name="statue",
        x=0.0,
        y=0.0,
        width=10.0,
        height=10.0,
        gid=None,
        image=None,
        points=None,
        properties={},
    )
    data = LevelData(
        width=1,
        height=1,
        tile_size=64,
        object_layers={"Objects": ObjectLayerData(name="Objects", objects=[zone, stray])},
    )
    assert hide_zones_from(data) == (pygame.FRect(10.0, 20.0, 64.0, 32.0),)


def test_concealment_is_the_covered_share_of_the_body() -> None:
    from src.simulation.level.systems.gameplay_loop import concealment_of

    body = pygame.FRect(0.0, 0.0, 40.0, 40.0)
    assert concealment_of(body, ()) == 0.0
    assert concealment_of(body, (pygame.FRect(0.0, 0.0, 40.0, 40.0),)) == 1.0
    half = concealment_of(body, (pygame.FRect(0.0, 0.0, 40.0, 20.0),))
    assert half == pytest.approx(0.5)
    # Overlapping zones never add up past full cover.
    two = concealment_of(
        body,
        (pygame.FRect(0.0, 0.0, 40.0, 30.0), pygame.FRect(0.0, 10.0, 40.0, 30.0)),
    )
    assert two == 1.0
    assert concealment_of(pygame.FRect(0.0, 0.0, 0.0, 0.0), ()) == 0.0


def test_signals_age_expire_and_filter_by_modality() -> None:
    from src.simulation.perception.signal import Modality, Signal, SignalBoard
    from src.simulation.settings import Perception as PerceptionSettings

    board = SignalBoard(limit=2)
    board.emit(Signal(Modality.HEARING, "footstep", 1.0, 2.0, 0.5))
    board.emit(Signal(Modality.INTEREST, "corpse", 3.0, 4.0, 0.6, priority=2))
    board.emit(Signal(Modality.HEARING, "attack", 5.0, 6.0, 1.0, priority=3))

    assert len(board.signals) == 2  # bounded, the priority signals survive
    assert [s.kind for s in board.of(Modality.HEARING)] == ["attack"]
    board.age(0.5)
    assert board.signals[0].age == pytest.approx(0.5)
    board.age(PerceptionSettings.STIMULUS_LIFETIME_S + 1.0)
    assert board.is_empty()


def test_the_signal_board_drains_and_round_trips() -> None:
    from src.simulation.perception.signal import Modality, Signal, SignalBoard

    board = SignalBoard()
    board.emit(Signal(Modality.SMELL, "trail", 1.5, 2.5, 0.7, 1, 42))
    saved = board.save_state()
    drained = board.take(Modality.SMELL)
    assert len(drained) == 1 and board.is_empty()
    from src.simulation.settings import Perception as PerceptionSettings

    assert repr(saved) == repr(
        (
            (
                Modality.SMELL.value,
                "trail",
                1.5,
                2.5,
                0.7,
                1,
                42,
                0.0,
                PerceptionSettings.STIMULUS_LIFETIME_S,
            ),
        )
    )
    restored = SignalBoard()
    restored.load_state(saved)
    assert restored.signals == list(drained)
    restored.load_state("bad")
    assert restored.is_empty()


def test_a_searched_cell_is_skipped_then_forgotten() -> None:
    from src.simulation.perception.belief_map import BeliefMap
    from src.simulation.settings import Perception as PerceptionSettings

    belief = BeliefMap(cell_size=32.0)
    belief.seed(16.0, 16.0)
    belief.seed(400.0, 16.0)
    assert belief.best_point(0.0, 0.0) == (16.0, 16.0)

    belief.mark_searched_at(16.0, 16.0)
    assert belief.best_point(0.0, 0.0) == (400.0, 16.0)
    assert belief.top_cells()[0] == (12, 0)

    restored = BeliefMap(cell_size=32.0)
    restored.load_state(belief.save_state())
    assert restored.searched == belief.searched

    # Seeing the player there again makes it worth checking again...
    belief.seed(16.0, 16.0)
    assert (0, 0) not in belief.searched
    # ...and a check that is never refreshed fades from memory.
    belief.mark_searched_at(16.0, 16.0)
    belief.advance(PerceptionSettings.SEARCHED_MEMORY_S + 1.0)
    assert belief.searched == {}


def test_the_world_blackboard_round_trips_its_four_boards() -> None:
    from src.simulation.perception.blackboard import WorldBlackboard
    from src.simulation.perception.signal import Modality, Signal

    board = WorldBlackboard()
    board.signals.emit(Signal(Modality.HEARING, "footstep", 1.0, 2.0, 0.5))
    board.belief.seed(10.0, 20.0)
    board.interests.emit("corpse", 5.0, 6.0)
    board.alert.advance(0.1, any_alerted=True)

    saved = board.save_state()
    restored = WorldBlackboard()
    restored.load_state(saved)

    assert restored.signals.signals == board.signals.signals
    assert restored.belief.cells == board.belief.cells
    assert restored.interests.interests == board.interests.interests
    assert restored.alert.phase is board.alert.phase

    before = restored.save_state()
    restored.load_state("bad")
    assert restored.save_state() == before


def test_the_zone_alert_rises_fast_falls_slow_and_round_trips() -> None:
    from src.simulation.perception.alerts import AlertBoard, AlertPhase
    from src.simulation.settings import Perception as PerceptionSettings

    board = AlertBoard()
    assert board.level == 0.0
    for _ in range(100):
        board.advance(0.1, any_alerted=True)
    assert board.level == 1.0  # capped
    assert board.phase is AlertPhase.ALERT

    board.advance(1.0, any_alerted=False)
    assert board.level == pytest.approx(1.0 - PerceptionSettings.ALERT_DECAY_PER_S)

    saved = board.save_state()
    restored = AlertBoard()
    restored.load_state(saved)
    assert (restored.phase, restored.timer) == (board.phase, board.timer)
    assert restored.level == board.level

    restored.load_state(0.5)
    assert restored.level == 0.5
    restored.load_state("bad")
    assert restored.level == 0.0


def test_the_alert_ladder_descends_one_rung_at_a_time() -> None:
    from src.simulation.perception.alerts import AlertBoard, AlertPhase
    from src.simulation.settings import Perception as PerceptionSettings

    board = AlertBoard()
    board.advance(0.1, any_alerted=True)
    assert board.phase is AlertPhase.ALERT

    # Stay hidden: alert must run its full hold before evasion starts.
    board.advance(PerceptionSettings.ALERT_HOLD_S - 0.1, any_alerted=False)
    assert board.phase is AlertPhase.ALERT
    board.advance(0.2, any_alerted=False)
    assert board.phase is AlertPhase.EVASION
    board.advance(PerceptionSettings.EVASION_S + 0.1, any_alerted=False)
    assert board.phase is AlertPhase.CAUTION
    board.advance(PerceptionSettings.CAUTION_S + 0.1, any_alerted=False)
    assert board.phase is AlertPhase.INFILTRATION

    # A new sighting jumps the ladder back to the top.
    board.advance(0.1, any_alerted=True)
    assert board.phase is AlertPhase.ALERT


def test_one_radio_call_per_escalation() -> None:
    from src.simulation.perception.alerts import AlertBoard

    board = AlertBoard()
    board.advance(0.1, any_alerted=True)
    assert board.radio_calls == 1
    assert board.take_radio() is True
    assert board.take_radio() is False

    board.advance(0.1, any_alerted=True)  # still alert: no new call
    assert board.radio_calls == 0

    board.advance(100.0, any_alerted=False)  # down the ladder
    board.advance(0.1, any_alerted=True)  # a new escalation
    assert board.radio_calls == 1


def test_a_corpse_lingers_then_is_reaped() -> None:
    from src.simulation.level.systems.gameplay_loop import CombatLoop
    from src.simulation.settings import Corpse

    killed: list[bool] = []
    dead = SimpleNamespace(
        is_dead=True,
        corpse_timer=0.0,
        hitbox=pygame.FRect(0.0, 0.0, 20.0, 20.0),
        kill=lambda: killed.append(True),
    )
    loop = CombatLoop()
    loop.remove_dead_entities([dead], player=None, delta_time=0.1)
    assert killed == []
    assert dead.corpse_timer == Corpse.LINGER_S

    for _ in range(int(Corpse.LINGER_S / 0.1) + 1):
        loop.remove_dead_entities([dead], player=None, delta_time=0.1)
    assert killed == [True]


def test_the_belief_seeds_spreads_and_picks_its_likeliest_cell() -> None:
    belief = BeliefMap(cell_size=32.0)
    belief.seed(16.0, 16.0)
    assert belief.best_point(0.0, 0.0) == (16.0, 16.0)
    belief.diffuse(0.25)
    belief.diffuse(0.25)
    assert len(belief.cells) > 1
    assert belief.best_point(0.0, 0.0) is not None


def test_the_belief_forgets_what_a_guard_can_see() -> None:
    belief = BeliefMap(cell_size=32.0)
    belief.seed(16.0, 16.0)
    belief.seed(400.0, 16.0)
    seen = belief.visible_from((16.0, 16.0), (1.0, 0.0), math.pi / 2.0, 500.0, BoxIndex([]))
    belief.wipe(seen)
    assert belief.cells == {}


def test_a_wall_hides_a_cell_from_a_guard() -> None:
    belief = BeliefMap(cell_size=32.0)
    belief.seed(400.0, 16.0)
    wall = pygame.FRect(200.0, -50.0, 20.0, 130.0)
    seen = belief.visible_from((16.0, 16.0), (1.0, 0.0), math.pi / 2.0, 500.0, BoxIndex([wall]))
    assert seen == []


def test_diffusion_is_batched_and_keeps_most_of_its_mass() -> None:
    belief = BeliefMap(cell_size=32.0)
    belief.seed(16.0, 16.0)
    for _ in range(30):
        belief.advance(1 / 60)
    # Batched, the spread survives the minimum-value prune; per tick it did not.
    assert len(belief.cells) > 1
    assert sum(belief.cells.values()) == pytest.approx(1.0, rel=0.3)
    # Nothing happens before the interval has accumulated.
    fresh = BeliefMap(cell_size=32.0)
    fresh.seed(16.0, 16.0)
    fresh.advance(0.01)
    assert fresh.cells == {(0, 0): 1.0}


def test_the_belief_state_round_trips_and_is_bounded() -> None:
    belief = BeliefMap(cell_size=32.0)
    belief.seed(16.0, 16.0)
    belief.seed(48.0, 48.0)
    saved = belief.save_state()
    restored = BeliefMap(cell_size=32.0)
    restored.load_state(saved)
    assert restored.cells == belief.cells
    assert repr(restored.save_state()) == repr(saved)

    for step in range(PerceptionSettings.BELIEF_MAX_CELLS + 50):
        belief.seed(float(step * 32), 0.0)
    assert len(belief.cells) <= PerceptionSettings.BELIEF_MAX_CELLS

    restored.load_state("not a tuple")
    assert restored.cells == {}


def test_taking_hearing_leaves_interests() -> None:
    from src.simulation.perception.signal import Modality, Signal, SignalBoard

    board = SignalBoard()
    board.emit(Signal(Modality.INTEREST, "corpse", 1.0, 2.0, 0.6))
    board.emit(Signal(Modality.HEARING, "footstep", 3.0, 4.0, 0.5))

    hearing = board.take(Modality.HEARING)
    assert [signal.kind for signal in hearing] == ["footstep"]
    assert [signal.kind for signal in board.signals] == ["corpse"]

    interest = board.take(Modality.INTEREST)
    assert [signal.kind for signal in interest] == ["corpse"]
    assert board.signals == []


def test_the_interest_cap_holds_on_a_shared_board() -> None:
    from src.simulation.perception.interests import InterestBoard
    from src.simulation.perception.signal import Modality, Signal, SignalBoard

    shared = SignalBoard(limit=64)
    shared.emit(Signal(Modality.HEARING, "footstep", 0.0, 0.0, 0.5))
    board = InterestBoard(shared, limit=2)
    for index in range(4):
        board.emit("corpse", float(index * 10), 0.0, priority=index)

    assert len(board.interests) == 2
    assert {item.priority for item in board.interests} == {2, 3}
    # Evicting interests never touches the sounds sharing the board.
    assert [s.kind for s in shared.take(Modality.HEARING)] == ["footstep"]


def test_equal_priority_and_age_evict_the_first_interest_but_keep_the_noise():
    from src.simulation.perception.interests import InterestBoard
    from src.simulation.perception.signal import Modality, Signal, SignalBoard

    signals = SignalBoard(limit=8)
    board = InterestBoard(signals, limit=2)
    signals.emit(Signal(Modality.HEARING, "footstep", 0.0, 0.0, 1.0))
    for x in range(3):
        board.emit("corpse", float(x), 0.0)
    assert [s.x for s in board.interests] == [1.0, 2.0]
    assert [s.kind for s in signals.of(Modality.HEARING)] == ["footstep"]
