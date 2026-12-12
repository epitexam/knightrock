"""The per-tick perception pass: sight, hearing, budget and the noise queue."""

import math

import pygame
import pytest

from src.shared.render_hints import RenderHints
from src.simulation.perception.awareness import AwarenessConfig, Phase
from src.simulation.perception.model import Noise, PerceptionConfig, PerceptionState, best_stimulus
from src.simulation.perception.senses import SightSense
from src.simulation.perception.signal import Modality, Signal
from src.simulation.perception.system import NoiseQueue, PerceptionSystem
from src.simulation.physics.spatial_hash import SpatialHash


class StubPerceiver:
    """The slice of an enemy the system reads, in the real entity's shape."""

    def __init__(
        self,
        x: float = 0.0,
        *,
        fov: float = 360.0,
        sight: float = 300.0,
        hearing: float = 200.0,
        occluded: bool = True,
    ) -> None:
        self.hitbox = pygame.FRect(x, 0.0, 20.0, 20.0)
        self.render_hints = RenderHints()
        self.facing_right = True
        self.gaze_pitch = 0.0
        self.senses = frozenset({"sight", "hearing"})
        self.vision_range = sight
        self.vision_fov_deg = fov
        self.vision_close_radius = 0.0
        self.vision_occluded = occluded
        self.hearing_range = hearing
        self.perception = PerceptionState()


class StubTarget:
    low_stance = False

    def __init__(self, x: float, y: float = 0.0) -> None:
        self.hitbox = pygame.FRect(x, y, 20.0, 20.0)


class StubWall:
    def __init__(self, x: float) -> None:
        self.rect = pygame.FRect(x, -20.0, 10.0, 60.0)


def config(**kwargs: object) -> PerceptionConfig:
    return PerceptionConfig(awareness=AwarenessConfig(rise_per_s=8.0), **kwargs)  # type: ignore[arg-type]


def test_a_target_in_the_open_is_seen() -> None:
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], StubTarget(200.0))
    assert perceiver.perception.visible is True
    assert perceiver.perception.has_last_known is True


def test_a_target_behind_a_hash_indexed_wall_is_not_seen() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], StubTarget(200.0), spatial_hash=grid)
    assert perceiver.perception.visible is False
    assert perceiver.perception.has_last_known is False


def test_the_linear_fallback_uses_the_obstacle_list() -> None:
    wall = StubWall(100.0)
    perceiver = StubPerceiver()
    system = PerceptionSystem(config())
    system.process(0.1, [perceiver], StubTarget(200.0), obstacles=[wall])
    assert perceiver.perception.visible is False
    assert perceiver.perception.has_last_known is False


def test_a_target_outside_the_cone_is_not_seen_at_all() -> None:
    perceiver = StubPerceiver(fov=60.0)
    system = PerceptionSystem(config(peripheral_strength=0.25))
    system.process(0.1, [perceiver], StubTarget(-200.0))
    assert perceiver.perception.visible is False
    assert perceiver.perception.awareness == 0.0


def test_a_target_between_the_focus_and_the_edge_is_only_peripherally_seen() -> None:
    # A 180-degree opening keeps the plain cone (the coffin does not narrow a
    # sense that wide), so this target sits clearly outside the 45-degree focus
    # cone while staying inside the 90-degree edge.
    perceiver = StubPerceiver(fov=180.0)
    system = PerceptionSystem(config(peripheral_strength=0.25))
    system.process(0.1, [perceiver], StubTarget(90.0, 167.0))
    assert perceiver.perception.visible is True
    assert 0.0 < perceiver.perception.awareness < 0.2


def test_out_of_range_targets_and_missing_targets_are_not_seen() -> None:
    perceiver = StubPerceiver(sight=100.0)
    system = PerceptionSystem(config())
    system.process(0.1, [perceiver], StubTarget(300.0))
    assert perceiver.perception.visible is False
    system.process(0.1, [perceiver], None)
    assert perceiver.perception.visible is False


def test_a_frozen_tick_does_not_touch_perception() -> None:
    perceiver = StubPerceiver()
    before = perceiver.perception
    PerceptionSystem(config()).process(0.0, [perceiver], StubTarget(200.0))
    assert perceiver.perception is before


def test_a_budget_of_zero_lets_sight_through_a_wall() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    perceiver = StubPerceiver()
    PerceptionSystem(config(max_raycasts_per_tick=0)).process(
        0.1, [perceiver], StubTarget(200.0), spatial_hash=grid
    )
    assert perceiver.perception.visible is True


def test_no_emitted_noise_is_heard_outside_the_hearing_range() -> None:
    perceiver = StubPerceiver(hearing=10.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(200.0, 10.0, 1.0, "hit"))
    system.process(0.1, [perceiver], None)
    assert best_stimulus(perceiver.perception.stimuli) is None
    assert perceiver.perception.awareness == 0.0


def test_a_heard_noise_lands_in_the_memory() -> None:
    perceiver = StubPerceiver(hearing=300.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(150.0, 10.0, 1.0, "footstep"))
    system.process(0.1, [perceiver], None)
    stimulus = best_stimulus(perceiver.perception.stimuli)
    assert stimulus is not None and stimulus.kind == "footstep"
    assert stimulus.age == 0.0
    assert perceiver.perception.awareness > 0.0


def test_a_wall_attenuates_a_sound_instead_of_silencing_it() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    near = StubPerceiver(hearing=800.0)
    far = StubPerceiver(hearing=300.0)
    system = PerceptionSystem(config(wall_attenuation=0.3, path_hearing=False))
    system.noise_queue.emit(Noise(200.0, 10.0, 1.0, "hit"))
    system.process(0.1, [near, far], None, spatial_hash=grid)
    near_stimulus = best_stimulus(near.perception.stimuli)
    assert near_stimulus is not None and near_stimulus.kind == "hit"
    assert best_stimulus(far.perception.stimuli) is None


def test_a_sound_round_a_wall_is_heard_by_its_path_not_its_line() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    around = StubPerceiver(hearing=300.0)
    system = PerceptionSystem(config(wall_attenuation=0.3, path_hearing=True))
    system.noise_queue.emit(Noise(200.0, 10.0, 1.0, "hit"))
    system.process(0.1, [around], None, spatial_hash=grid)
    around_stimulus = best_stimulus(around.perception.stimuli)
    assert around_stimulus is not None and around_stimulus.kind == "hit"


def test_a_loud_noise_travels_further_than_a_quiet_one() -> None:
    perceiver = StubPerceiver(hearing=100.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(150.0, 10.0, 0.5, "step"))
    system.noise_queue.emit(Noise(150.0, 10.0, 2.0, "slam"))
    system.process(0.1, [perceiver], None)
    stimulus = best_stimulus(perceiver.perception.stimuli)
    assert stimulus is not None and stimulus.kind == "slam"
    assert stimulus.strength == 1.0


def test_a_priority_noise_outranks_a_nearer_ordinary_one() -> None:
    perceiver = StubPerceiver(hearing=400.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(60.0, 10.0, 1.0, "footstep", priority=0))
    system.noise_queue.emit(Noise(200.0, 10.0, 1.0, "gunshot", priority=3))
    system.process(0.1, [perceiver], None)
    stimulus = best_stimulus(perceiver.perception.stimuli)
    assert stimulus is not None and stimulus.kind == "gunshot"


def test_the_readout_records_distance_zone_and_blocker() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], StubTarget(200.0), spatial_hash=grid)
    assert perceiver.render_hints.perception_blocked is True
    assert perceiver.render_hints.perception_blocker is not None

    open_perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [open_perceiver], StubTarget(200.0))
    assert open_perceiver.render_hints.perception_blocked is False
    assert open_perceiver.render_hints.perception_zone == 1.0
    assert open_perceiver.render_hints.perception_distance > 0.0


def test_an_alert_guard_raises_a_neighbours_suspicion_not_its_sight() -> None:
    source = StubPerceiver(x=0.0)
    source.perception = PerceptionState(
        visible=True, phase=Phase.ALERT, awareness=1.0, last_known_x=90.0
    )
    ally = StubPerceiver(x=200.0)
    far = StubPerceiver(x=2000.0)
    PerceptionSystem(config())._share_alerts([source, ally, far], None, ())  # noqa: SLF001
    assert ally.perception.phase is Phase.SUSPICIOUS
    assert ally.perception.visible is False
    team = best_stimulus(ally.perception.stimuli)
    assert team is not None and team.kind == "team"
    assert (team.x, team.y) == (90.0, 0.0)
    assert far.perception.phase is Phase.UNAWARE


def test_the_config_only_holds_runtime_overrides() -> None:
    """Everything else is read from settings, so no value can drift between two tables."""
    import dataclasses

    names = {field.name for field in dataclasses.fields(PerceptionConfig)}
    assert names == {
        "awareness",
        "peripheral_strength",
        "wall_attenuation",
        "max_raycasts_per_tick",
        "path_hearing",
    }


def test_sight_casts_at_most_three_rays_per_guard() -> None:
    system = PerceptionSystem(config())
    guards = [StubPerceiver(x=float(index * 20)) for index in range(10)]
    system.process(0.1, guards, StubTarget(200.0))
    sight = next(sense for sense in system.senses if isinstance(sense, SightSense))
    assert 0 < sight.rays <= 3 * len(guards)


def test_an_off_screen_guard_hears_minor_sounds_at_half_reach() -> None:
    guard = StubPerceiver(x=800.0, hearing=100.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(880.0, 10.0, 1.0, "footstep", priority=0))
    system.process(0.1, [guard], None, on_screen=lambda x, y: x < 500.0)
    assert best_stimulus(guard.perception.stimuli) is None


def test_an_off_screen_guard_still_hears_a_major_sound() -> None:
    guard = StubPerceiver(x=800.0, hearing=100.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(880.0, 10.0, 1.0, "attack", priority=2))
    system.process(0.1, [guard], None, on_screen=lambda x, y: x < 500.0)
    stimulus = best_stimulus(guard.perception.stimuli)
    assert stimulus is not None and stimulus.kind == "attack"


def test_without_a_view_the_off_screen_rule_does_not_apply() -> None:
    guard = StubPerceiver(x=800.0, hearing=100.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(880.0, 10.0, 1.0, "footstep", priority=0))
    system.process(0.1, [guard], None)
    assert best_stimulus(guard.perception.stimuli) is not None


def test_a_world_interest_in_view_becomes_a_stimulus() -> None:
    perceiver = StubPerceiver()
    system = PerceptionSystem(config())
    system.interest_board.emit("corpse", 150.0, 10.0)
    system.process(0.1, [perceiver], None)
    stimulus = best_stimulus(perceiver.perception.stimuli)
    assert stimulus is not None and stimulus.kind == "corpse"


def test_an_interest_behind_a_wall_or_out_of_range_is_not_noticed() -> None:
    grid = SpatialHash()
    grid.add(StubWall(100.0))
    behind = StubPerceiver()
    system = PerceptionSystem(config())
    system.interest_board.emit("corpse", 150.0, 10.0)
    system.process(0.1, [behind], None, spatial_hash=grid)
    assert best_stimulus(behind.perception.stimuli) is None

    far = StubPerceiver()
    fresh = PerceptionSystem(config())
    fresh.interest_board.emit("corpse", 5000.0, 10.0)
    fresh.process(0.1, [far], None)
    assert best_stimulus(far.perception.stimuli) is None


def test_a_sighted_guard_heats_the_zone_and_its_absence_cools_it() -> None:
    perceiver = StubPerceiver()
    system = PerceptionSystem(PerceptionConfig(awareness=AwarenessConfig(rise_per_s=50.0)))
    for _ in range(10):
        system.process(0.1, [perceiver], StubTarget(150.0))
    assert system.alert_board.level > 0.0
    calm = PerceptionSystem(PerceptionConfig(awareness=AwarenessConfig(rise_per_s=50.0)))
    calm.process(0.1, [StubPerceiver()], None)
    assert calm.alert_board.level == 0.0


def test_a_rising_tier_pops_a_mark_and_a_falling_one_does_not() -> None:
    perceiver = StubPerceiver()
    system = PerceptionSystem(config())
    system.process(0.1, [perceiver], StubTarget(150.0))
    hints = perceiver.render_hints
    assert hints.perception_mark in ("?", "??", "???", "!")
    assert hints.perception_mark_timer > 0.0

    hints.perception_mark = ""
    hints.perception_mark_timer = 0.0
    system.process(0.1, [perceiver], None)  # certainty falls: no new mark
    assert hints.perception_mark == ""


def test_the_bark_timer_runs_out_and_clears_the_key() -> None:
    hints = RenderHints()
    hints.pop_bark("bark.flank", 0.1)
    assert hints.bark_key == "bark.flank"
    hints.tick(0.2)
    assert hints.bark_key == ""


def test_the_mark_timer_runs_out_and_clears_the_glyph() -> None:
    hints = RenderHints(perception_mark="!", perception_mark_timer=0.1)
    hints.tick(0.05)
    assert hints.perception_mark_timer == pytest.approx(0.05)
    assert hints.perception_mark == "!"
    hints.tick(0.1)
    assert hints.perception_mark == ""


def test_the_default_senses_are_registered_in_order() -> None:
    from src.simulation.perception.senses import HearingSense
    from src.simulation.perception.signal import Modality

    system = PerceptionSystem()
    assert [sense.modality for sense in system.senses] == [
        Modality.SIGHT,
        Modality.HEARING,
    ]
    assert isinstance(system.senses[0], SightSense)
    assert isinstance(system.senses[1], HearingSense)


def test_a_type_without_sight_does_not_see() -> None:
    perceiver = StubPerceiver()
    perceiver.senses = frozenset({"hearing"})
    PerceptionSystem(config()).process(0.1, [perceiver], StubTarget(200.0))
    assert perceiver.perception.visible is False


def test_a_fully_concealed_target_is_not_seen() -> None:
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], StubTarget(200.0), concealment=1.0)
    assert perceiver.perception.visible is False


def test_partial_concealment_weakens_sight_but_never_hearing() -> None:
    open_perceiver = StubPerceiver()
    hidden = StubPerceiver()
    system = PerceptionSystem(config())
    system.process(0.1, [open_perceiver], StubTarget(200.0))
    system.process(0.1, [hidden], StubTarget(200.0), concealment=0.5)
    assert hidden.perception.awareness < open_perceiver.perception.awareness

    listener = StubPerceiver(hearing=300.0)
    system = PerceptionSystem(config())
    system.noise_queue.emit(Noise(150.0, 10.0, 1.0, "footstep"))
    system.process(0.1, [listener], None, concealment=1.0)
    assert best_stimulus(listener.perception.stimuli) is not None


def test_a_target_above_is_seen_once_the_gaze_lifts() -> None:
    # Eye at (10, 4); the target sits ~44 degrees up, outside a level cone.
    flat = StubPerceiver(fov=60.0)
    lifted = StubPerceiver(fov=60.0)
    lifted.gaze_pitch = math.radians(44.0)
    target = StubTarget(200.0, -200.0)
    system = PerceptionSystem(config())
    system.process(0.1, [flat], target)
    system.process(0.1, [lifted], target)
    assert flat.perception.visible is False
    assert lifted.perception.visible is True


def test_the_noise_queue_drains_and_restores_through_plain_state() -> None:
    queue = NoiseQueue()
    queue.emit(Noise(1.0, 2.0, 1.0, "one"))
    queue.emit(Noise(3.0, 4.0, 0.5, "two"))
    saved = queue.save_state()
    assert queue.drain() == (
        Signal(Modality.HEARING, "one", 1.0, 2.0, 1.0),
        Signal(Modality.HEARING, "two", 3.0, 4.0, 0.5),
    )
    assert queue.drain() == ()
    queue.load_state(saved)
    assert len(queue.drain()) == 2
    queue.load_state("not a tuple")
    assert queue.drain() == ()


def test_the_best_of_several_targets_is_seen() -> None:
    perceiver = StubPerceiver()
    near = StubTarget(150.0)
    far = StubTarget(290.0)
    PerceptionSystem(config()).process(0.1, [perceiver], (far, near))
    assert perceiver.perception.visible is True


def test_an_empty_source_list_sees_nothing() -> None:
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], ())
    assert perceiver.perception.visible is False


def test_a_generator_of_targets_is_accepted() -> None:
    perceiver = StubPerceiver()
    PerceptionSystem(config()).process(0.1, [perceiver], iter((StubTarget(150.0),)))
    assert perceiver.perception.visible is True
