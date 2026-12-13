import os
import subprocess
import sys
from pathlib import Path

import pygame

from src.simulation.perception.model import PerceptionConfig
from src.simulation.perception.senses import SenseWorld, SightSense
from tests.benchmarks.perception_benchmark import CountingSense, Guard


def run_module(name: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, "-m", name, *args],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )


def test_benchmark_measures_sense_costs_in_a_clean_process():
    result = run_module("tests.benchmarks.perception_benchmark", "--iterations", "2")
    assert result.returncode == 0, result.stderr
    assert "rays_per_tick=39 sight=31 hearing=8" in result.stdout


def test_empty_world_uses_no_rays():
    counter = CountingSense(SightSense(PerceptionConfig()))
    counter.perceive(Guard(pygame.FRect(0, 0, 20, 20)), SenseWorld(), 10)
    assert counter.rays == 0


def test_level_command_reads_a_real_tmx(tmp_path):
    path = tmp_path / "arena.tmx"
    path.write_text(
        '<map version="1.10" orientation="orthogonal" width="12" height="10" tilewidth="64" tileheight="64">'
        '<objectgroup name="Entities"><object id="1" name="player" x="80" y="100"/>'
        '<object id="2" name="flag" x="300" y="100"/></objectgroup></map>'
    )
    result = run_module("tools.check_levels", str(path))
    assert result.returncode == 0, result.stderr
    assert f"{path}: ok" in result.stdout


def test_level_command_checks_objects_without_a_tile(tmp_path):
    path = tmp_path / "typo.tmx"
    path.write_text(
        '<map version="1.10" orientation="orthogonal" width="12" height="10" tilewidth="64" tileheight="64">'
        '<objectgroup name="Entities"><object id="1" name="player" x="80" y="100"/>'
        '<object id="2" name="flag" x="300" y="100"/>'
        '<object id="3" name="gobln" x="120" y="160"/>'
        '<object id="4" name="hide_zone" x="250" y="160"/>'
        "</objectgroup></map>"
    )
    result = run_module("tools.check_levels", str(path))
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "object 'gobln' at (120, 160) has no image and no factory" in result.stdout
    assert "'hide_zone' at (250, 160) has no area" in result.stdout
