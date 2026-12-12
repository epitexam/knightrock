"""Bindings to and from the JSON the settings file stores them in.

Reading repairs what older files lack (the universal Back button, the list
keys, conflicting menu arrows) so the rest of the game only ever sees a
complete set. The file itself is :class:`~src.application.settings_store.SettingsStore`'s.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import cast

import pygame

from src.platform.input.input_bindings import (
    XBOX_B,
    XBOX_START,
    XBOX_VIEW,
    ActionMap,
    AxisMap,
    ButtonMap,
    ComboMap,
    GameplayBindings,
    InputBindings,
    KeyBinding,
    MenuBindings,
    PadBinding,
)
from src.shared.input_actions import InputAction

BINDINGS_FORMAT_VERSION = 2


# Actions bound as a (left, right) pair: the keyboard stores them as a tuple,
# and ``gamepad_buttons`` can take a pair of buttons for pads that expose their
# d-pad as buttons.
_PAIR_ACTIONS = frozenset({InputAction.MOVE_X})


def _serialize_flat_map(values: ActionMap | ButtonMap | AxisMap) -> dict[str, object]:
    """Key an action map by its enum's value, widening any tuple to a list.

    One implementation for all three: a key map and a button/axis map are the
    same shape, and the two functions that used to be here differed only in
    their annotation.
    """
    return {
        action.value: list(value) if isinstance(value, tuple) else value
        for action, value in values.items()
    }


def _serialize_combo_map(values: ComboMap) -> dict[str, object]:
    return {action.value: list(value) for action, value in values.items()}


def _parse_action(data: object, allowed: set[InputAction]) -> InputAction:
    if isinstance(data, InputAction):
        action = data
    elif isinstance(data, str):
        try:
            action = InputAction(data)
        except ValueError as error:
            raise ValueError(f"unknown action: {data}") from error
    else:
        raise ValueError("action must be a string")
    if action not in allowed:
        raise ValueError(f"action not allowed in context: {data}")
    return action


def _parse_key_value(value: object, action: InputAction, allow_pair: bool) -> KeyBinding:
    pair_required = allow_pair and action in _PAIR_ACTIONS
    if isinstance(value, int) and not isinstance(value, bool):
        if value < 0:
            raise ValueError("key code must be positive")
        if pair_required:
            # move_x is a (left, right) pair: a single int would break
            # ``InputProvider._calculate_move_axis``.
            raise ValueError(f"{action.value} requires a pair of keys")
        return value
    if isinstance(value, list) and all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        if not value or (allow_pair and len(value) != 2):
            raise ValueError("invalid key binding")
        return tuple(value)
    raise ValueError("invalid key binding")


def _repair_menu_direction_conflicts(bindings: ActionMap) -> ActionMap:
    """Restore defaults for every arrow involved in an old conflict."""
    defaults = {
        InputAction.UI_UP: pygame.K_UP,
        InputAction.UI_DOWN: pygame.K_DOWN,
        InputAction.UI_LEFT: pygame.K_LEFT,
        InputAction.UI_RIGHT: pygame.K_RIGHT,
    }
    result = dict(bindings)
    by_key: dict[int, list[InputAction]] = {}
    for action in defaults:
        value = result.get(action)
        if isinstance(value, int):
            by_key.setdefault(value, []).append(action)
    for actions in by_key.values():
        if len(actions) > 1:
            for action in actions:
                result[action] = defaults[action]
    return MappingProxyType(result)


#: The list keys that arrived after the first bindings file. A file
#: without them was written before they existed, not by a player who
#: removed them, so each gets its default.
_MENU_LIST_DEFAULTS: dict[InputAction, int] = {
    InputAction.UI_PAGE_UP: pygame.K_PAGEUP,
    InputAction.UI_PAGE_DOWN: pygame.K_PAGEDOWN,
    InputAction.UI_HOME: pygame.K_HOME,
    InputAction.UI_END: pygame.K_END,
}


def _fill_menu_defaults(bindings: ActionMap) -> ActionMap:
    """Give the list keys their defaults when an old file has none.

    ``bindings_from_dict``'s contract is that a missing action is an
    unbound one, which is exactly right for a key the player
    detached and exactly wrong for a key that did not exist when
    the file was written. The four arrive as a set: a file that has
    any of them was written after they existed, so it is left alone
    in full -- a player who rebound page down and left page up
    unbound meant to.
    """
    if any(action in bindings for action in _MENU_LIST_DEFAULTS):
        return bindings
    return MappingProxyType({**bindings, **_MENU_LIST_DEFAULTS})


#: The two page buttons, for the same reason and by the same rule.
#: Home and end have no standard gamepad equivalent and stay on the
#: keyboard, so the set here is the two that do.
_MENU_PAGE_BUTTON_DEFAULTS: dict[InputAction, int] = {
    InputAction.UI_PAGE_UP: 4,
    InputAction.UI_PAGE_DOWN: 5,
}


def _fill_menu_page_button_defaults(bindings: ButtonMap) -> ButtonMap:
    """Give the shoulders their defaults when an old file has none.

    The same reading as :func:`_fill_menu_defaults`, on the gamepad
    map: a file that has either of the two was written after they
    existed, so a player who moved page down and deliberately
    unbound page up left the other alone and means it.
    """
    if any(action in bindings for action in _MENU_PAGE_BUTTON_DEFAULTS):
        return bindings
    return MappingProxyType({**bindings, **_MENU_PAGE_BUTTON_DEFAULTS})


def _fill_menu_pause_default(bindings: ButtonMap) -> ButtonMap:
    """Give the pause its button when a file predates it.

    Before ``ui_pause`` the game paused on ``ui_back`` -- the B button, which is
    also an attack in the game. A file without the action gets Start.
    """
    if InputAction.UI_PAUSE in bindings:
        return bindings
    return MappingProxyType({**bindings, InputAction.UI_PAUSE: XBOX_START})


def _fill_move_up_defaults(
    keyboard: ActionMap, axes: AxisMap, hats: ButtonMap
) -> tuple[ActionMap, AxisMap, ButtonMap]:
    """Restore the arrow and D-pad/stick up for files written before MOVE_UP."""
    if InputAction.MOVE_UP not in keyboard:
        keyboard = cast(
            "ActionMap", MappingProxyType({**keyboard, InputAction.MOVE_UP: pygame.K_UP})
        )
    if InputAction.MOVE_UP not in axes:
        axes = cast(AxisMap, MappingProxyType({**axes, InputAction.MOVE_UP: 1}))
    if InputAction.MOVE_UP not in hats:
        hats = cast(ButtonMap, MappingProxyType({**hats, InputAction.MOVE_UP: 0}))
    return keyboard, axes, hats


def _fill_shoot_default[MapT: Mapping[InputAction, object]](bindings: MapT, default: int) -> MapT:
    """``bindings`` with the shot on ``default``, if it has no shot and ``default`` is free."""
    if InputAction.SHOOT in bindings:
        return bindings
    taken = {
        index
        for value in bindings.values()
        for index in (value if isinstance(value, tuple) else (value,))
    }
    if default in taken:
        return bindings
    return cast("MapT", MappingProxyType({**bindings, InputAction.SHOOT: default}))


#: The gameplay pad layout every file had before the Xbox layout, by default.
_OLD_DEFAULT_GAMEPLAY_BUTTONS: dict[InputAction, int] = {
    InputAction.JUMP: 0,
    InputAction.ATTACK_1: 1,
    InputAction.ATTACK_2: 2,
    InputAction.GUARD: 4,
    InputAction.RESET: 7,
}
# (Buttons 3 and 5 held the third and fourth attacks, which are gone: a file
# still naming them has them dropped by ``_without_retired`` before this is
# compared, so the comparison is against what is left.)

#: Gameplay actions the game had once and no longer has: the third and fourth
#: attack buttons, retired when the moves became light/heavy chains. A file
#: that still binds them is read with those entries dropped, not rejected --
#: rejecting would throw away every other binding the player made.
_RETIRED_ACTIONS = frozenset({"attack3", "attack4"})


def _without_retired(section: dict[str, object]) -> dict[str, object]:
    """``section`` with the retired actions removed from every map in it."""
    return {
        key: (
            {action: value for action, value in maps.items() if action not in _RETIRED_ACTIONS}
            if isinstance(maps, dict)
            else maps
        )
        for key, maps in section.items()
    }


_OLD_DEFAULT_GAMEPAD_COMBOS: dict[InputAction, tuple[int, ...]] = {
    InputAction.SPECIAL_ATTACK: (1, 3),
}


def _migrate_gameplay_pad(
    buttons: ButtonMap, combos: ComboMap, pause_button: int | None
) -> tuple[ButtonMap, ComboMap]:
    """Move a pad left on the old defaults to the Xbox layout.

    Only an untouched old default moves: a layout the player built is theirs.
    Either way the reset leaves the pause button, or Start would pause and
    teleport the fighter in one press.
    """
    if dict(buttons) == _OLD_DEFAULT_GAMEPLAY_BUTTONS:
        defaults = GameplayBindings()
        buttons = defaults.gamepad_buttons
        if {action: tuple(keys) for action, keys in combos.items()} == _OLD_DEFAULT_GAMEPAD_COMBOS:
            combos = defaults.gamepad_combos
    if pause_button is not None and buttons.get(InputAction.RESET) == pause_button:
        taken = {value for value in buttons.values() if isinstance(value, int)}
        if XBOX_VIEW not in taken:
            buttons = MappingProxyType({**buttons, InputAction.RESET: XBOX_VIEW})
    return buttons, combos


def _parse_action_map(
    data: object, allowed: set[InputAction], allow_pair: bool = False
) -> ActionMap:
    if not isinstance(data, dict):
        raise ValueError("action map must be an object")
    result: dict[InputAction, KeyBinding] = {}
    for raw_action, raw_value in data.items():
        action = _parse_action(raw_action, allowed)
        result[action] = _parse_key_value(raw_value, action, allow_pair)
    return MappingProxyType(result)


def _int_index(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _parse_int_map(data: object, allowed: set[InputAction], allow_pair: bool = False) -> ButtonMap:
    """Parse a single SDL index, or MOVE_X's (left, right) pair.

    ``allow_pair`` is opened only for the gameplay context, so a pad that
    exposes its d-pad as buttons (Xbox/SDL2) can bind horizontal movement to two
    buttons the way the keyboard does.
    """
    if not isinstance(data, dict):
        raise ValueError("integer map must be an object")
    result: dict[InputAction, PadBinding] = {}
    for raw_action, raw_value in data.items():
        action = _parse_action(raw_action, allowed)
        single = _int_index(raw_value)
        if single is not None:
            if allow_pair and action in _PAIR_ACTIONS:
                raise ValueError(f"{action.value} requires a pair of indices")
            result[action] = single
            continue
        if (
            isinstance(raw_value, list)
            and allow_pair
            and action in _PAIR_ACTIONS
            and len(raw_value) == 2
        ):
            left, right = (_int_index(item) for item in raw_value)
            if left is None or right is None:
                raise ValueError("binding index must be a non-negative integer")
            result[action] = (left, right)
            continue
        raise ValueError("binding index must be a non-negative integer")
    return MappingProxyType(result)


def _parse_combo_map(data: object, allowed: set[InputAction]) -> ComboMap:
    if not isinstance(data, dict):
        raise ValueError("combo map must be an object")
    result: dict[InputAction, tuple[int, ...]] = {}
    for raw_action, raw_value in data.items():
        action = _parse_action(raw_action, allowed)
        if not isinstance(raw_value, list) or not raw_value:
            raise ValueError("combo must be a non-empty list")
        if not all(isinstance(item, int) and not isinstance(item, bool) for item in raw_value):
            raise ValueError("combo values must be integers")
        result[action] = tuple(raw_value)
    return MappingProxyType(result)


def bindings_to_dict(bindings: InputBindings) -> dict[str, object]:
    """Serialise back to the on-disk schema, the exact inverse of `bindings_from_dict`."""
    gameplay = bindings.gameplay
    menu = bindings.menu
    return {
        "version": BINDINGS_FORMAT_VERSION,
        "gameplay": {
            "keyboard": _serialize_flat_map(gameplay.keyboard),
            "gamepad_buttons": _serialize_flat_map(gameplay.gamepad_buttons),
            "gamepad_axes": _serialize_flat_map(gameplay.gamepad_axes),
            "gamepad_hats": _serialize_flat_map(gameplay.gamepad_hats),
            "keyboard_combos": _serialize_combo_map(gameplay.keyboard_combos),
            "gamepad_combos": _serialize_combo_map(gameplay.gamepad_combos),
        },
        "menu": {
            "keyboard": _serialize_flat_map(menu.keyboard),
            "mouse_buttons": _serialize_flat_map(menu.mouse_buttons),
            "gamepad_buttons": _serialize_flat_map(menu.gamepad_buttons),
            "gamepad_hats": _serialize_flat_map(menu.gamepad_hats),
            "gamepad_axes": _serialize_flat_map(menu.gamepad_axes),
            "new_game_key": menu.new_game_key,
            "invert_y": menu.invert_y,
        },
    }


def bindings_from_dict(data: object) -> InputBindings:
    """Validate a bindings file: free-form subsets, context respected.

    The contract comes from the two-column controls screen:

    * every key of a map must belong to its context (gameplay or menu);
    * a map may be partial -- a missing action means unbound, and
      ``InputProvider`` tolerates the gaps, which is what lets the UI detach a
      single key or button;
    * ``move_x`` stays a pair: two keys on the keyboard, two buttons if the
      gameplay ``gamepad_buttons`` section declares it.
    """
    if not isinstance(data, dict) or data.get("version") not in (1, BINDINGS_FORMAT_VERSION):
        raise ValueError("unsupported bindings schema")
    old_file = data["version"] == 1
    gameplay_data = data["gameplay"]
    menu_data = data["menu"]
    if not isinstance(gameplay_data, dict) or not isinstance(menu_data, dict):
        raise ValueError("bindings contexts must be objects")
    gameplay_data = _without_retired(gameplay_data)
    gameplay_actions = {
        InputAction.MOVE_X,
        InputAction.MOVE_UP,
        InputAction.MOVE_DOWN,
        InputAction.JUMP,
        InputAction.DASH,
        InputAction.GUARD,
        InputAction.RESET,
        InputAction.ATTACK_1,
        InputAction.ATTACK_2,
        InputAction.SHOOT,
        InputAction.THROW,
        InputAction.SPECIAL_ATTACK,
    }
    menu_actions = {
        InputAction.UI_UP,
        InputAction.UI_DOWN,
        InputAction.UI_LEFT,
        InputAction.UI_RIGHT,
        InputAction.UI_CONFIRM,
        InputAction.UI_BACK,
        InputAction.UI_CANCEL,
        InputAction.UI_PAUSE,
        InputAction.UI_PAGE_UP,
        InputAction.UI_PAGE_DOWN,
        InputAction.UI_HOME,
        InputAction.UI_END,
    }
    gameplay_keyboard = _parse_action_map(
        gameplay_data["keyboard"], gameplay_actions, allow_pair=True
    )
    gameplay_buttons = _parse_int_map(
        gameplay_data["gamepad_buttons"], gameplay_actions, allow_pair=True
    )
    gameplay_axes = cast(AxisMap, _parse_int_map(gameplay_data["gamepad_axes"], gameplay_actions))
    gameplay_hats = _parse_int_map(gameplay_data["gamepad_hats"], gameplay_actions)
    # The shot came after every other button: a file without it gets the
    # default key and button, unless the player already put something there.
    gameplay_keyboard = _fill_shoot_default(gameplay_keyboard, pygame.K_d)
    gameplay_buttons = _fill_shoot_default(gameplay_buttons, XBOX_B)
    # Up arrived after the other directions: a file written before it gets
    # the arrow and the D-pad/stick up back, not a dead direction in prompts.
    if old_file:
        gameplay_keyboard, gameplay_axes, gameplay_hats = _fill_move_up_defaults(
            gameplay_keyboard, gameplay_axes, gameplay_hats
        )
    gameplay_keyboard_combos = _parse_combo_map(gameplay_data["keyboard_combos"], gameplay_actions)
    gameplay_gamepad_combos = _parse_combo_map(gameplay_data["gamepad_combos"], gameplay_actions)
    menu_keyboard = _parse_action_map(menu_data["keyboard"], menu_actions)
    # Older files: capturing an arrow sometimes left two menu directions on one
    # key. Repaired without disturbing the other custom remaps.
    menu_keyboard = _repair_menu_direction_conflicts(menu_keyboard)
    # Older files still: a map may be partial, and "missing means
    # unbound" is right for a key the player detached on purpose but
    # wrong for one that did not exist when the file was written. The
    # four list keys arrive together, so a file without them predates
    # them; each gets its default rather than nothing, which is the
    # difference between "page down scrolls" and "page down is dead"
    # for every player who never opened the controls screen.
    menu_keyboard = _fill_menu_defaults(menu_keyboard)
    if InputAction.UI_PAUSE not in menu_keyboard:
        # A file from before the pause action: the key that paused was Back's.
        back = menu_keyboard.get(InputAction.UI_BACK, pygame.K_ESCAPE)
        menu_keyboard = MappingProxyType({**menu_keyboard, InputAction.UI_PAUSE: back})
    menu_mouse = _parse_int_map(menu_data.get("mouse_buttons", {"ui_back": 3}), menu_actions)
    menu_buttons = _parse_int_map(menu_data["gamepad_buttons"], menu_actions)
    # The shoulders, by the same rule as the keyboard list keys: an
    # old file has none of them, and "missing means unbound" would
    # leave a gamepad player without the two keys that page a menu.
    menu_buttons = _fill_menu_page_button_defaults(menu_buttons)
    menu_buttons = _fill_menu_pause_default(menu_buttons)
    menu_hats = _parse_int_map(menu_data["gamepad_hats"], menu_actions)
    menu_axes = cast(AxisMap, _parse_int_map(menu_data["gamepad_axes"], menu_actions))
    if InputAction.UI_BACK not in menu_buttons and InputAction.UI_CANCEL in menu_buttons:
        # A file written before universal back (B button / right click) bound
        # that button to ui_cancel. Copy the binding to ui_back so the router
        # emits the action the scenes expect, keeping the rest of the file.
        menu_buttons = MappingProxyType(
            {**menu_buttons, InputAction.UI_BACK: menu_buttons[InputAction.UI_CANCEL]}
        )
    new_game_key = menu_data.get("new_game_key", pygame.K_n)
    if new_game_key is not None and (
        not isinstance(new_game_key, int) or isinstance(new_game_key, bool) or new_game_key < 0
    ):
        raise ValueError("menu.new_game_key must be a non-negative integer or null")
    invert_y = menu_data.get("invert_y", False)
    if not isinstance(invert_y, bool):
        raise ValueError("menu.invert_y must be boolean")

    if InputAction.SPECIAL_ATTACK not in gameplay_keyboard_combos:
        raise ValueError("gameplay.keyboard_combos is missing special_attack")
    if InputAction.SPECIAL_ATTACK not in gameplay_gamepad_combos:
        raise ValueError("gameplay.gamepad_combos is missing special_attack")
    pause_button = menu_buttons.get(InputAction.UI_PAUSE)
    gameplay_buttons, gameplay_gamepad_combos = _migrate_gameplay_pad(
        gameplay_buttons,
        gameplay_gamepad_combos,
        pause_button if isinstance(pause_button, int) else None,
    )
    gameplay = GameplayBindings(
        keyboard=gameplay_keyboard,
        gamepad_buttons=gameplay_buttons,
        gamepad_axes=gameplay_axes,
        gamepad_hats=gameplay_hats,
        keyboard_combos=gameplay_keyboard_combos,
        gamepad_combos=gameplay_gamepad_combos,
    )
    menu = MenuBindings(
        keyboard=menu_keyboard,
        mouse_buttons=menu_mouse,
        gamepad_buttons=menu_buttons,
        gamepad_hats=menu_hats,
        gamepad_axes=menu_axes,
        new_game_key=new_game_key,
        invert_y=invert_y,
    )
    return InputBindings(gameplay=gameplay, menu=menu)
