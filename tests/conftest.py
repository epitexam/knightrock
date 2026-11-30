"""Pytest configuration and fixtures for knightrock tests."""

import os
import random
from pathlib import Path

# Set the headless SDL drivers before pygame is imported: an import-time
# initialisation in any single module used to be enough for a local run but
# not for a reordered one. Module-level setdefault calls elsewhere are now
# redundant no-ops and can be removed gradually without changing behaviour.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402 - SDL env above must be set before pygame imports
import pytest  # noqa: E402
from pygame.sprite import Group

from src.platform.input.input_manager import InputManager
from src.presentation.fx.adapter import PresentationFx
from src.presentation.rendering.adapter import build_presentation_renderer
from src.shared.paths import PROJECT_ROOT
from src.simulation.level.level import install_default_renderer
from src.simulation.level.systems.feedback_system import install_default_fx

# The test bootstrap is a composition root: a simulation built here without an
# explicit port still gets the same producers as the shipped game.
install_default_fx(PresentationFx)
install_default_renderer(build_presentation_renderer)

#: `assets/` is git-ignored: a fresh checkout (and therefore CI) has fonts and
#: sounds but no TMX maps or sprite art. Tests that build a real Player/Level
#: need those files; gate them with this one marker so they report SKIPPED with
#: an explicit reason instead of failing to import or raising FileNotFoundError.
ASSETS_PRESENT = (PROJECT_ROOT / "assets/graphics/player/idle").is_dir() and (
    PROJECT_ROOT / "assets/data/levels/1.tmx"
).is_file()

requires_assets = pytest.mark.skipif(
    not ASSETS_PRESENT,
    reason=(
        "git-ignored assets/ absent on a fresh checkout: "
        "this test needs real art or TMX (run with the assets present)"
    ),
)


@pytest.fixture(autouse=True)
def _restore_test_globals():
    """Keep global RNG and stand-in ids from leaking between tests."""
    from tests.fakes import BodyStub

    rng_state = random.getstate()
    ids = BodyStub._next_id
    yield
    random.setstate(rng_state)
    BodyStub._next_id = ids


@pytest.fixture
def mock_player():
    """Fixture providing a mock player with hitbox."""

    class MockPlayer:
        def __init__(self):
            self.hitbox = pygame.FRect(0, 0, 48, 56)

    return MockPlayer()


@pytest.fixture
def mock_input_manager():
    return InputManager()


@pytest.fixture
def groups():
    """Fixture providing pygame sprite groups."""
    return Group(), Group()


@pytest.fixture
def empty_groups():
    """Fixture providing empty pygame sprite groups."""
    return Group(), Group()


@pytest.fixture
def synthetic_assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: C901
    # One fixture builds several independent kinds of fake input (animations,
    # hazard art, a tile sheet and all TMX maps); keeping them together avoids
    # half-initialised asset trees in tests that request only one of them.
    """Generate the small PNGs a test needs, in a temp tree, never in the repo.

    Tests that need the *pixels* of shipped art (colliders derived from a real
    saw or spike frame) must stay gated; tests that only need an animator to
    find readable frames can use this and run everywhere.
    """
    import json
    import shutil

    import pygame

    from src.shared import paths
    from src.simulation.entities.player_animation import PLAYER_ANIMATIONS
    from src.simulation.level.world_builder import FLOOR_SPIKES_ART, SAW_ART

    directories = {spec.directory for spec in PLAYER_ANIMATIONS.values()}
    directories.update((SAW_ART, FLOOR_SPIKES_ART))
    for source in (PROJECT_ROOT / "data" / "gameplay").glob("*.json"):
        document = json.loads(source.read_text(encoding="utf-8"))

        def collect(value: object) -> None:
            if isinstance(value, str) and value.startswith("assets/graphics/"):
                directories.add(value)
            elif isinstance(value, dict):
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(document)

    shutil.copytree(PROJECT_ROOT / "data", tmp_path / "data", dirs_exist_ok=True)

    for relative in directories:
        directory = tmp_path / relative
        directory.mkdir(parents=True, exist_ok=True)
        for index in range(2):
            surface = pygame.Surface((16, 16))
            surface.fill((index * 40, 80, 120, 255))
            pygame.image.save(surface, str(directory / f"{index}.png"))

    # Hazard art needs controlled opaque bounds, not arbitrary pixels.
    spikes = tmp_path / FLOOR_SPIKES_ART
    for index in range(2):
        surface = pygame.Surface((64, 64), pygame.SRCALPHA)
        pygame.draw.rect(surface, (200, 200, 200, 255), (0, 32, 64, 32))
        pygame.image.save(surface, str(spikes / f"{index}.png"))
    saw = tmp_path / SAW_ART
    for index in range(2):
        surface = pygame.Surface((76, 76), pygame.SRCALPHA)
        pygame.draw.circle(surface, (200, 200, 200, 255), (38, 38), 38)
        pygame.image.save(surface, str(saw / f"{index}.png"))

    # A patterned two-tile sheet: flat fills would survive a resample and
    # weaken the display tests that compare blits byte for byte.
    tiles = tmp_path / "assets" / "graphics" / "tiles"
    tiles.mkdir(parents=True, exist_ok=True)
    sheet = pygame.Surface((128, 64))
    sheet.fill((30, 60, 90))
    for x in range(0, 128, 8):
        pygame.draw.line(sheet, (180, 200, 220), (x, 0), (x + 64, 64), 2)
    pygame.draw.rect(sheet, (90, 30, 60), (64, 0, 64, 64))
    pygame.image.save(sheet, str(tiles / "arena.png"))

    manifest = json.loads((PROJECT_ROOT / "data" / "levels_manifest.json").read_text())
    for entry in manifest["levels"]:
        relative = Path(entry["file"])
        map_file = tmp_path / relative
        map_file.parent.mkdir(parents=True, exist_ok=True)
        width, height = entry["tiles"]
        tile_width, tile_height = entry["tile_size"]
        rows = []
        for row in range(height):
            cells = []
            for column in range(width):
                cells.append(str(1 + ((column + row) % 2)) if row < 11 and column < 18 else "0")
            rows.append(",".join(cells))
        layers = "".join(
            f'<layer name="{name}" width="{width}" height="{height}">'
            f'<data encoding="csv">{",".join(rows)}</data></layer>'
            for name in ("BG", "Terrain", "Platforms", "FG")
        )
        image = "../../graphics/tiles/arena.png"
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<map version="1.10" orientation="orthogonal" width="{width}" height="{height}" '
            f'tilewidth="{tile_width}" tileheight="{tile_height}">'
            f'<tileset firstgid="1" name="arena" tilewidth="{tile_width}" '
            f'tileheight="{tile_height}" tilecount="2" columns="2">'
            f'<image source="{image}" width="128" height="64"/></tileset>'
            f"{layers}"
            '<objectgroup name="Objects">'
            '<object name="player" x="128" y="128" width="0" height="0"/>'
            '<object name="flag" type="flag" x="256" y="128" width="68" height="186"/>'
            "</objectgroup>"
            '<objectgroup name="Data">'
            '<object name="Data" x="0" y="0">'
            "<properties>"
            '<property name="bg" value=""/>'
            '<property name="death_border_bottom" value="0"/>'
            '<property name="level_unlock" value="1"/>'
            "</properties></object></objectgroup>"
            "</map>"
        )
        map_file.write_text(xml, encoding="utf-8")

    from src.platform.assets import shared_library

    shared_library().clear()
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    yield tmp_path
    shared_library().clear()
