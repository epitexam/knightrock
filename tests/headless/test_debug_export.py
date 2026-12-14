import json
import subprocess
import sys

import pygame
import pytest

from src.application.debug.export import export_message, save_incident
from src.application.debug.scenarios import LAB_ID, Scenario
from src.application.scenes.fatal_error_scene import FatalErrorScene
from src.application.scenes.gameplay_scene import GameplayScene
from src.shared.input_state import InputState
from src.simulation.settings import Debug
from tests.headless.arena import DT
from tests.headless.test_inspector import click, press
from tools.replay_debug import verify


@pytest.fixture
def run(game_runtime, monkeypatch, tmp_path):
    monkeypatch.setenv("KNIGHTROCK_EXPORT_DIR", str(tmp_path))
    monkeypatch.setattr(Debug, "_override", True)
    scene = GameplayScene(game_runtime, LAB_ID)
    scene.load_scenario(Scenario(distance=48))
    scene.frozen = False
    controls = scene.lab_controls
    controls.source = controls.keyboard = None
    press(scene, pygame.K_F8)
    for i in range(64):
        controls.keys = tuple(k == pygame.K_g and i == 40 for k in range(256))
        controls.input = InputState(0.5 if 50 < i < 55 else 0.0)
        scene.update(DT)
        scene.finish_frame()
    return scene


def test_export_in_fresh_process(run, tmp_path):
    assert len(run.level.groups.fighters) == 3
    assert any(r.hit_stop for r in run.debug.history.records)
    click(run, "page/File")
    click(run, "picture")
    click(run, "export")
    path = next(tmp_path.glob("incident-*/report.json"))
    assert str(path) in run.debug.last_export and path.with_name("frame.png").is_file()
    data = json.loads(path.read_text())
    assert data["steps"][0]["loop"] and pygame.K_g in data["steps"][40]["keys"]
    assert data["history"] and "save_game" not in data
    proc = subprocess.run(
        [sys.executable, "-m", "tools.replay_debug", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0 and "Verified 64 ticks" in proc.stdout, (
        proc.stdout,
        proc.stderr[-500:],
    )


def test_invalid_or_changed_recordings(run):
    path = save_incident(run.debug, run.level)
    raw = path.read_text()
    assert verify(path) == 64
    for field, value, message in (
        ("steps", [], "Incomplete"),
        ("view_size", [0, 0], "Invalid simulation view"),
        ("view_size", [123, 456], "tick 0"),
        ("content", "no", "Content"),
        ("version", 0, "version"),
        ("kind", "report", "Report only"),
    ):
        path.write_text(json.dumps({**json.loads(raw), field: value}))
        with pytest.raises(ValueError, match=message):
            verify(path)
    for key, value, message in (("axis", 1.0, "tick 0"), ("keys", [pygame.K_ESCAPE], "Unknown")):
        obj = json.loads(raw)
        obj["steps"][0][key] = value
        path.write_text(json.dumps(obj))
        with pytest.raises(ValueError, match=message):
            verify(path)
    obj = json.loads(raw)
    obj["scenario"]["seed"] += 1
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError, match="tick"):
        verify(path)
    path.write_text(raw[:-10])
    with pytest.raises(ValueError):
        verify(path)


def test_incomplete_and_io_failure(run, monkeypatch, tmp_path):
    scene = run
    scene.debug.tape.steps.pop()
    scene.update(DT)
    assert scene.debug.tape.incomplete
    path = save_incident(scene.debug, scene.level)
    assert json.loads(path.read_text())["steps"] == []
    scene.debug.scenario = None
    assert json.loads(save_incident(scene.debug, scene.level).read_text())["kind"] == "report"
    monkeypatch.setenv("KNIGHTROCK_EXPORT_DIR", str(path))
    assert export_message(scene.debug, scene.level).startswith("Export failed")


def test_fatal_debug_export_is_opt_in(run, tmp_path):
    game = run.game
    game.scene_manager.switch(run)
    assert game._enter_fatal_screen(ValueError("private text"))
    scene = game.scene_manager.current
    assert isinstance(scene, FatalErrorScene)
    press(scene, pygame.K_F2)
    assert not list(tmp_path.glob("incident-*"))
    scene.update(1)
    press(scene, pygame.K_F2)
    raw = next(tmp_path.glob("incident-*/report.json")).read_text()
    data = json.loads(raw)
    assert (
        data["kind"] == "report"
        and data["error_type"] == "ValueError"
        and "private text" not in raw
    )
