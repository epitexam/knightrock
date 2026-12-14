import pygame
import pytest

from src.application.debug.export import fingerprint
from src.application.debug.profiling import WINDOW, Profiler, distribution
from src.application.debug.scenarios import LAB_ID, Scenario
from src.application.scenes.gameplay_scene import GameplayScene
from src.simulation.settings import Debug, Simulation
from tests.headless.arena import DT
from tests.headless.test_inspector import click, press
from tools.benchmark_debug import MODES, setup


def test_rolling_window():
    profiler = Profiler()
    assert distribution(range(1, 101)) == (50, 95, 99, 100)
    for i in range(WINDOW * 4):
        profiler.draw(0, {"world_ui_ms": i / 10})
    assert all(len(r) == WINDOW for r in profiler.samples.values())
    assert profiler.summary()["Overlay"][-1] == (WINDOW * 4 - 1) / 10


def test_observed_frames_and_cap(game_runtime, monkeypatch, tmp_path):
    monkeypatch.setattr(Debug, "_override", True)
    monkeypatch.setenv("KNIGHTROCK_EXPORT_DIR", str(tmp_path))
    game = game_runtime
    scene = GameplayScene(game, LAB_ID)
    game.scene_manager.switch(scene)
    scene.frozen = False
    click(scene, "page/Perf")
    assert scene.debug.measuring is None
    click(scene, "profile")
    profiler = scene.debug.measuring
    monkeypatch.setattr(game, "_frame_delta", lambda: DT * 9)
    game.step()
    assert profiler.ticks == profiler.requested == Simulation.MAX_TICKS_PER_FRAME
    assert profiler.caps == profiler.frames == 1
    assert len(profiler.samples["Tick"]) == profiler.ticks
    assert {
        "Perception",
        "Physics",
        "Steer",
        "Melee",
        "Shots",
        "Overlay",
        "Render",
        "Panels",
        "Frame",
        "Inspector",
    } <= profiler.summary().keys()
    assert all(x.tick_times is None for x in scene.level.groups.fighters)
    assert scene.level.gameplay_loop.tick_times is None
    scene.frozen = True
    game.step()
    assert profiler.ticks == 0
    first = scene.debug.history.current().frame
    monkeypatch.setattr(game, "_frame_delta", lambda: 0)
    game.step()
    scene.frozen = False
    monkeypatch.setattr(game, "_frame_delta", lambda: DT)
    game.step()
    assert scene.debug.history.current().frame == first + 3
    click(scene, "page/File")
    click(scene, "export")
    assert profiler.samples["Export"][-1] > 0
    click(scene, "page/Perf")
    click(scene, "profile")
    game.step()
    assert scene.debug.measuring is None and scene.debug.profiler is profiler
    assert profiler.frames == 4 and profiler.summary()["Frame"]
    click(scene, "profile")
    press(scene, pygame.K_TAB)
    game.step()
    assert profiler.frames == 4


@pytest.mark.parametrize("mode", MODES)
def test_debug_does_not_change_simulation(game_runtime, monkeypatch, mode):
    monkeypatch.setattr(Debug, "_override", False)
    spec = Scenario(layout="spikes")

    def observe(setting):
        scene = setup(game_runtime, spec, setting)
        values = []
        for tick in range(110):
            scene.update(DT)
            scene.finish_frame()
            if tick % 10 == 0:
                scene.draw(game_runtime.render_target)
            values.append(fingerprint(scene.level))
        if setting in ("selected", "all"):
            assert scene.debug.profiler.attempts >= 4
            assert max(scene.debug.profiler.samples["Steer"]) > 0
        return values

    assert observe(mode) == observe("off")


def test_history_stays_bounded_after_three_turns(game_runtime, monkeypatch):
    monkeypatch.setattr(Debug, "_override", True)
    scene = setup(game_runtime, Scenario(layout="flat"), "selected")
    for _ in range(950):
        scene.update(DT)
        scene.finish_frame()
    assert len(scene.debug.history.records) == 300
    assert scene.debug.history.dropped == 650
    assert all(len(v) <= WINDOW for v in scene.debug.profiler.samples.values())


def test_history_stops_when_the_selected_actor_leaves(game_runtime, monkeypatch):
    monkeypatch.setattr(Debug, "_override", True)
    scene = setup(game_runtime, Scenario(layout="spikes"), "selected")
    for _ in range(950):
        scene.update(DT)
        scene.finish_frame()
        if scene.debug.selected not in scene.debug.actors:
            break
    assert scene.debug.selected not in scene.debug.actors
    last = scene.debug.history.current()
    for _ in range(10):
        scene.update(DT)
    assert scene.debug.history.current() is last
