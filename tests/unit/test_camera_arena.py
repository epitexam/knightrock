"""The camera clamps its follow target to a boss arena."""

from types import SimpleNamespace

import pygame

from src.simulation.level.systems.camera_system import CameraSystem


class RecordingCamera:
    """A camera double: records what it was asked to follow."""

    def __init__(self, width: float, height: float) -> None:
        self._width = width
        self._height = height
        self.followed: list[pygame.FRect] = []
        self.held = 0

    def follow(self, target_rect: pygame.FRect, delta_time: float) -> None:
        self.followed.append(target_rect.copy())

    def hold(self, delta_time: float) -> None:
        self.held += 1

    def add_trauma(self, amount: float) -> None:
        pass

    @property
    def viewport_width(self) -> float:
        return self._width

    @property
    def viewport_height(self) -> float:
        return self._height


def _player(x: float, y: float) -> SimpleNamespace:
    return SimpleNamespace(hitbox=pygame.FRect(x, y, 40.0, 48.0), is_dead=False)


def test_the_view_stays_inside_a_room_bigger_than_it() -> None:
    camera = RecordingCamera(320.0, 240.0)
    system = CameraSystem(camera)  # type: ignore[arg-type]
    arena = pygame.FRect(1000.0, 500.0, 2000.0, 1000.0)

    system.process(1 / 60, _player(1010.0, 510.0), arena)

    target = camera.followed[0]
    assert target.centerx >= arena.left + 160.0
    assert target.centery >= arena.top + 120.0


def test_a_room_smaller_than_the_view_is_centred() -> None:
    camera = RecordingCamera(1280.0, 720.0)
    system = CameraSystem(camera)  # type: ignore[arg-type]
    arena = pygame.FRect(0.0, 0.0, 400.0, 300.0)

    system.process(1 / 60, _player(10.0, 10.0), arena)

    target = camera.followed[0]
    assert (target.centerx, target.centery) == (200.0, 150.0)


def test_without_an_arena_the_player_is_followed_as_is() -> None:
    camera = RecordingCamera(320.0, 240.0)
    system = CameraSystem(camera)  # type: ignore[arg-type]
    player = _player(123.0, 456.0)

    system.process(1 / 60, player, None)

    assert camera.followed[0].center == player.hitbox.center


def test_a_dead_player_holds_the_camera_even_in_an_arena() -> None:
    camera = RecordingCamera(320.0, 240.0)
    system = CameraSystem(camera)  # type: ignore[arg-type]
    dead = _player(0.0, 0.0)
    dead.is_dead = True

    system.process(1 / 60, dead, pygame.FRect(0.0, 0.0, 1000.0, 1000.0))

    assert camera.held == 1
    assert camera.followed == []
