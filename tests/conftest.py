"""Pytest configuration and fixtures for knightrock tests."""

import os
import random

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
