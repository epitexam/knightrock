# mypy: disable-error-code=attr-defined
"""Raw-event filtering and routing, extracted from ``Game``.

``Game`` keeps its ``_handle_events`` and coordinate helper as delegating
members so scenes, tools and tests do not change. The coordinator owns the
policy that decides which events are window business, input, or hotplug.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from src.application.game import Game

logger = logging.getLogger(__name__)

WINDOW_SIZE_EVENTS = frozenset({pygame.VIDEORESIZE, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED})
AWAY_EVENTS = frozenset({pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED})


def is_fullscreen_key(event: pygame.event.Event) -> bool:
    """Alt+Enter: the desktop fullscreen shortcut, not the debug F11 layout."""
    return (
        event.type == pygame.KEYDOWN
        and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        and bool(getattr(event, "mod", 0) & pygame.KMOD_ALT)
    )


def is_real_pointer_move(event: pygame.event.Event) -> bool:
    """A rebuild reports MOUSEMOTION with rel == (0, 0): no gesture happened."""
    if event.type != pygame.MOUSEMOTION:
        return True
    return tuple(getattr(event, "rel", (0, 0))) != (0, 0)


_WINDOW_SIZE_EVENTS = frozenset(
    {pygame.VIDEORESIZE, pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED}
)
_AWAY_EVENTS = frozenset({pygame.WINDOWFOCUSLOST, pygame.WINDOWMINIMIZED})


class InputCoordinator:
    """Turn the platform event queue into scene input."""

    def __init__(self, game: Game) -> None:
        self.game = game

    def handle_events(self) -> None:
        game = self.game
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                game.running = False
                return

            # Latched before any filtering so a tap shorter than a frame exists.
            game.input_provider.note_event(event)

            if game._is_fullscreen_key(event):  # noqa: SLF001 - unchanged policy
                game.toggle_fullscreen()
                continue
            if self._is_window_business(event):
                continue

            if event.type == pygame.JOYDEVICEADDED:
                first = game.input_provider.devices.active() is None
                joy = pygame.joystick.Joystick(event.device_index)
                logger.info("Connected controller : %s", joy.get_name())
                game.input_provider.devices.connect(joy)
                game.input_router.notify_joystick_connected(joy.get_instance_id(), joy)
                if first:
                    game.input_provider.connect_joystick(joy)
            elif (
                event.type == pygame.JOYDEVICEREMOVED
                and game.input_provider.devices.get(event.instance_id) is not None
            ):
                gone = game.input_provider.devices.get(event.instance_id)
                assert gone is not None
                logger.info("Controller disconnected : %s", gone.get_name())
                game.input_provider.devices.disconnect(event.instance_id)
                game.input_provider.disconnect_joystick(event.instance_id)
                game.input_router.notify_joystick_removed(event.instance_id)
                game.input_provider.reassign_joystick(game.joysticks)
            elif not game._is_a_real_pointer_move(event):  # noqa: SLF001 - unchanged policy
                continue

            game.scene_manager.handle_event(game._to_target_coordinates(event))

    def _is_window_business(self, event: pygame.event.Event) -> bool:
        """Whether an event is about the window and stops before the scenes."""
        game = self.game
        if event.type in WINDOW_SIZE_EVENTS:
            return True
        if event.type in AWAY_EVENTS:
            return bool(game.screen.window.settling)
        if event.type == pygame.WINDOWDISPLAYCHANGED:
            game.screen.window.moved_to_display(int(event.display_index))
            return True
        return False
