import json
import shutil
from copy import deepcopy

import pygame
import pytest

from src.platform.input.input_manager import InputManager
from src.shared import paths
from src.simulation.data.enemies import enemy_config_to_dict, read_enemy_config
from src.simulation.data.provider import load_gameplay_data
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.level.level import Level
from src.simulation.level.level_check import validate_level_data
from src.simulation.level.level_manager import LevelManager
from src.simulation.level.world_builder import OBJECT_FACTORIES


def test_new_enemy_selects_a_new_move_in_a_registered_map(tmp_path, monkeypatch):
    folder = shutil.copytree(paths.PROJECT_ROOT / "data/gameplay", tmp_path / "data/gameplay")
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("KNIGHTROCK_DATA_DIR", str(folder.parent))

    attacks_file = folder / "attacks.json"
    attacks = json.loads(attacks_file.read_text())
    moves = attacks["sets"]["goblin"]
    jab = deepcopy(moves["claw_swipe"])
    jab["phases"][0]["hit"]["damage"] = 17
    attacks["sets"]["scout"] = {"quick_jab": jab, "claw_swipe": moves["claw_swipe"]}
    attacks_file.write_text(json.dumps(attacks))

    enemies_file = folder / "enemies.json"
    enemies = json.loads(enemies_file.read_text())
    enemies["enemies"]["scout"] = {
        **enemies["enemies"]["goblin"],
        "health": 57,
        "attacks": "scout",
        "attack_name": "quick_jab",
        "moves": [
            {"name": "quick_jab", "range": 80, "weight": 2},
            {"name": "claw_swipe", "range": 30, "weight": 1},
        ],
    }
    enemies_file.write_text(json.dumps(enemies))

    registry_file = folder / "levels.json"
    registry = json.loads(registry_file.read_text())
    last = max(map(int, registry["levels"]))
    relative = "assets/data/levels/scout.tmx"
    registry["levels"][str(last + 1)] = relative
    registry_file.write_text(json.dumps(registry))
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_text(
        '<map version="1.10" orientation="orthogonal" width="24" height="12" tilewidth="64" tileheight="64">'
        '<objectgroup name="Entities"><object id="1" name="player" x="100" y="160"/>'
        '<object id="2" name="scout" x="160" y="160"/>'
        '<object id="3" name="flag" x="900" y="160" width="64" height="100"/>'
        "</objectgroup></map>"
    )

    data = load_gameplay_data()
    manager = LevelManager(data.levels)
    assert manager.next_id(last) == last + 1
    level_data = manager.get(last + 1)
    assert (
        validate_level_data(
            level_data, frozenset(data.enemies), frozenset(), OBJECT_FACTORIES.names()
        )
        == ()
    )
    level = Level(
        pygame.Surface((1152, 648)),
        level_data,
        InputManager(),
        level_id=last + 1,
        gameplay_data=data,
    )
    (scout,) = (f for f in level.groups.fighters if isinstance(f, Enemy))
    assert scout.enemy_type == "scout"
    assert scout.health == 57
    assert scout.plan_move() == "quick_jab"
    assert scout.combat.has_attack("quick_jab")
    assert scout.config.attacks["quick_jab"].phases[0].hit.damage == 17
    assert "quick_jab" not in data.enemies["goblin"].attacks
    level.update(1 / 60)
    assert level.tick == 1


@pytest.mark.parametrize("senses", [None, [], ["hearing"]])
def test_enemy_senses_survive_a_round_trip(senses):
    raw = json.loads((paths.PROJECT_ROOT / "data/gameplay/enemies.json").read_text())["enemies"][
        "goblin"
    ]
    if senses is None:
        raw.pop("senses", None)
    else:
        raw["senses"] = senses
    sets = load_gameplay_data().attack_sets
    config = read_enemy_config(raw, "goblin", sets)
    expected = {"sight", "hearing"} if senses is None else set(senses)
    assert config.senses == expected
    assert read_enemy_config(enemy_config_to_dict(config), "copy", sets) == config
