"""Two-column keyboard/mouse and gamepad remapping screen."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, ClassVar, TypeVar, cast

import pygame

from src.application.scene import Scene
from src.platform.input.event_router import InputDevice, RoutedInput
from src.platform.input.input_bindings import (
    GameplayBindings,
    InputBindings,
    MenuBindings,
    PadBinding,
)
from src.presentation.ui.controls_view import (
    GAMEPAD_COLUMN,
    KEYBOARD_COLUMN,
    BindingCell,
    BindingRow,
    ControlsView,
    RowKind,
)
from src.presentation.ui.menu_model import MenuAction, MenuItem, MenuModel
from src.presentation.ui.menu_view import MenuView
from src.presentation.ui.text import DEVICE_KEYS, t
from src.shared.input_actions import InputAction

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext

T = TypeVar("T")


@dataclass(frozen=True)
class RebindSpec:
    #: A key of :mod:`src.presentation.ui.text`.
    label: str
    action: InputAction | None
    pair: bool = False
    side: int | None = None


class ControlsScene(Scene):
    covers_panels_below = True
    #: Where the panel sits, in design pixels of a 648-tall picture. Higher than
    #: a menu page's: the table is tall, and a panel that does not fit shrinks
    #: its text before it moves up.
    TOP = 80
    MENU_SECTION: str = "menu"
    GAMEPLAY_SECTION: str = "gameplay"
    _key_names: ClassVar[dict[int, str]] = {}
    SECTIONS: dict[str, tuple[RebindSpec, ...]] = {
        MENU_SECTION: (
            RebindSpec("controls.move_up", InputAction.UI_UP),
            RebindSpec("controls.move_down", InputAction.UI_DOWN),
            RebindSpec("controls.move_left", InputAction.UI_LEFT),
            RebindSpec("controls.move_right", InputAction.UI_RIGHT),
            RebindSpec("controls.confirm", InputAction.UI_CONFIRM),
            RebindSpec("controls.back", InputAction.UI_BACK),
            RebindSpec("controls.cancel", InputAction.UI_CANCEL),
            RebindSpec("controls.pause", InputAction.UI_PAUSE),
            RebindSpec("controls.page_up", InputAction.UI_PAGE_UP),
            RebindSpec("controls.page_down", InputAction.UI_PAGE_DOWN),
            RebindSpec("controls.first_row", InputAction.UI_HOME),
            RebindSpec("controls.last_row", InputAction.UI_END),
            RebindSpec("controls.new_game", None),
        ),
        GAMEPLAY_SECTION: (
            RebindSpec("controls.move_left", InputAction.MOVE_X, side=0),
            RebindSpec("controls.move_right", InputAction.MOVE_X, side=1),
            RebindSpec("controls.move_up", InputAction.MOVE_UP),
            RebindSpec("controls.low_stance", InputAction.MOVE_DOWN),
            RebindSpec("controls.jump", InputAction.JUMP),
            RebindSpec("controls.dash", InputAction.DASH),
            RebindSpec("controls.attack_1", InputAction.ATTACK_1),
            RebindSpec("controls.attack_2", InputAction.ATTACK_2),
            RebindSpec("controls.shoot", InputAction.SHOOT),
            RebindSpec("controls.throw", InputAction.THROW),
            RebindSpec("controls.guard", InputAction.GUARD),
            RebindSpec("controls.reset_position", InputAction.RESET),
        ),
    }

    def __init__(self, game: SceneContext, section: str) -> None:
        super().__init__(game)
        if section not in self.SECTIONS:
            raise ValueError(f"unknown controls section: {section}")
        self.section = section
        self.specs = self.SECTIONS[section]
        items = tuple(
            MenuItem(f"rebind_{index}", t(spec.label)) for index, spec in enumerate(self.specs)
        )
        if section == self.MENU_SECTION:
            # The invert-Y toggle is a real navigation row, not decoration:
            # it must be reachable with ↑↓ and activatable, like Reset/Back.
            items += (MenuItem("invert_y", t("controls.invert_y")),)
        self.model = MenuModel(
            items + (MenuItem("reset", t("controls.reset")), MenuItem("back", t("row.back")))
        )
        self.view: ControlsView = ControlsView(game.ui_scale)
        self.selected_column = KEYBOARD_COLUMN
        self._capture: tuple[int, int] | None = None
        # The pointer's own cell, apart from the selection, for the same reason
        # ``MenuModel`` keeps its own: the selection also moves with the
        # keyboard, and comparing the two would make the pointer silent exactly
        # when it contradicts it.
        self._pointer_cell: tuple[int, int] | None = None
        self._pending: list[int] = []
        self._status: str | None = None
        self._ignore_routed = False
        self._rows_cache: list[BindingRow] | None = None
        self._rows_bindings: object = None
        self._rows_capture: tuple[int, int] | None = None
        #: The device the player last used, which the help line names keys for.
        self._device = InputDevice.KEYBOARD

    @property
    def capturing(self) -> bool:
        return self._capture is not None

    @property
    def rows(self) -> list[BindingRow]:
        """The binding grid, memoised on everything the cells depend on.

        Building the row graph ran two cell formatters per row per frame,
        including a ``pygame.key.name`` lookup for every bound key. The result
        is a pure function of the bindings and the armed capture, so it is
        rebuilt only when one of those changes.

        The selection is deliberately **not** an input: which row is focused is
        drawn by the view from its ``selected_row`` argument, and the capture
        prompt follows the armed row, which ``_build_rows`` passes to each
        cell. Keying the cache on ``model.current_index`` is what let the
        prompt leak onto every row of the column.
        """
        bindings = self.game.settings.bindings
        if (
            self._rows_cache is None
            or self._rows_bindings is not bindings
            or self._rows_capture != self._capture
        ):
            self._rows_cache = self._build_rows()
            self._rows_bindings = bindings
            self._rows_capture = self._capture
        return self._rows_cache

    def _build_rows(self) -> list[BindingRow]:
        result = [
            BindingRow(
                t(spec.label),
                self._keyboard_cell(index, spec),
                self._gamepad_cell(index, spec),
            )
            for index, spec in enumerate(self.specs)
        ]
        if self.section == self.MENU_SECTION:
            # The stick Y inversion is a control setting, not a video one, so
            # it lives here next to the bindings it affects. It is a toggle,
            # not a remappable slot: no cell to capture.
            result.append(self._invert_y_row())
        result.append(BindingRow(t("controls.reset"), kind=RowKind.OPTION))
        result.append(BindingRow(t("row.back"), kind=RowKind.OPTION))
        return result

    def _invert_y_row(self) -> BindingRow:
        """The toggle, with its state under the column it actually applies to.

        Keyboard and mouse have no Y axis, so the state belongs in the gamepad
        column: a state printed under "KEYBOARD / MOUSE" reads as a key bound
        to a switch. The keyboard cell is left empty rather than filled, which
        is also what tells the panel there is nothing to capture on this row.
        """
        inverted = self.game.settings.bindings.menu.invert_y
        return BindingRow(
            t("controls.invert_y"),
            gamepad=BindingCell(t("controls.inverted" if inverted else "controls.normal")),
            kind=RowKind.OPTION,
        )

    def _keyboard_cell(self, row: int, spec: RebindSpec) -> BindingCell:
        """The keyboard cell of ``spec``, or the prompt on the *armed* row.

        ``row`` is the row being built, never ``model.current_index``: the two
        are equal while a capture is armed, so comparing the selection here was
        true for every row and painted the whole column with the prompt.
        """
        if self._capture == (row, KEYBOARD_COLUMN):
            return BindingCell(t("controls.press_key"), True)
        value: object
        if spec.action is None:
            value = self.game.settings.bindings.menu.new_game_key
        else:
            value = self._context().keyboard.get(spec.action)
        if spec.side is not None and isinstance(value, tuple):
            value = value[spec.side]
        key_text = self._key_text(value)
        if spec.action is not None and self.section == self.MENU_SECTION:
            mouse_button = self.game.settings.bindings.menu.mouse_buttons.get(spec.action)
            if mouse_button is not None:
                key_text = t("controls.with_mouse", keys=key_text, button=mouse_button)
        return BindingCell(key_text, muted=value is None)

    def _gamepad_cell(self, row: int, spec: RebindSpec) -> BindingCell:
        """The gamepad cell of ``spec``; same per-row rule as the keyboard one."""
        if self._capture == (row, GAMEPAD_COLUMN):
            return BindingCell(t("controls.press_pad"), True)
        if spec.action is None:
            return BindingCell(t("controls.keyboard_only"), muted=True)
        text = self._gamepad_text(spec)
        return BindingCell(text, muted=text == t("controls.unbound"))

    def _context(self) -> GameplayBindings | MenuBindings:
        bindings = self.game.settings.bindings
        return bindings.gameplay if self.section == self.GAMEPLAY_SECTION else bindings.menu

    def _gamepad_text(self, spec: RebindSpec) -> str:
        if spec.action is None:
            return t("controls.unbound")
        context = self._context()
        parts: list[str] = []
        button = context.gamepad_buttons.get(spec.action)
        if spec.side is not None and isinstance(button, tuple):
            button = button[spec.side]
        if button is not None:
            parts.append(t("pad.button", index=self._index_text(button)))
        axis = context.gamepad_axes.get(spec.action)
        if axis is not None:
            parts.append(t("pad.axis", index=axis))
        hat = context.gamepad_hats.get(spec.action)
        if hat is not None:
            parts.append(self._hat_text(hat))
        return " / ".join(parts) or t("controls.unbound")

    @staticmethod
    def _hat_text(hat: object) -> str:
        """A pad has one d-pad as a rule, so its number is said only past the first."""
        index = ControlsScene._index_text(hat)
        return t("pad.hat") if index == "0" else t("pad.hat.numbered", index=index)

    def update(self, delta_time: float) -> None:
        return None

    def handle_routed(self, routed_input: RoutedInput) -> str | None:
        if self._ignore_routed:
            self._ignore_routed = False
            return None
        if routed_input.device is not None and routed_input.variant != "device_removed":
            self._device = routed_input.device
        if self._capture is not None:
            return None
        # This screen moves the cursor through ``MenuModel.move`` directly
        # instead of ``MenuModel.handle_routed``, so it has to honour the same
        # release contract: the router emits one extra event carrying the held
        # action when the stick returns to neutral, and acting on it made a
        # single press skip two rows — the controls screens felt unresponsive
        # with a pad.
        if MenuModel.is_release(routed_input.variant):
            return None
        return self._navigate(routed_input)

    def _navigate(self, routed_input: RoutedInput) -> str | None:
        action = routed_input.action
        if action is InputAction.UI_BACK or (
            action is InputAction.UI_CANCEL and routed_input.variant != "device_removed"
        ):
            self.game.scene_manager.pop()
            return MenuAction.BACK
        if action in (InputAction.UI_UP, InputAction.UI_DOWN):
            # ``move`` reports None when the selection is blocked at an edge, so
            # a key held against the last row is not a navigation.
            return self.model.move(-1 if action is InputAction.UI_UP else 1)
        if action is InputAction.UI_LEFT:
            return self._select_column(KEYBOARD_COLUMN)
        if action is InputAction.UI_RIGHT:
            return self._select_column(GAMEPAD_COLUMN)
        if action is InputAction.UI_POINTER_MOVE and routed_input.position:
            return self._pointer(routed_input.position, False)
        if action is InputAction.UI_POINTER_DOWN and routed_input.position:
            return self._pointer(routed_input.position, True)
        if action is InputAction.UI_CONFIRM:
            return self._activate()
        return None

    def _select_column(self, column: int) -> str | None:
        """Move between the keyboard and gamepad cells of the focused row."""
        if self.selected_column == column:
            return None
        self.selected_column = column
        return MenuAction.HOVER

    def handle_event(self, event: pygame.event.Event) -> None:
        if self._capture is None:
            return
        if event.type == pygame.KEYDOWN:
            self._capture_key(getattr(event, "key", -1))
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self._capture_mouse_button(getattr(event, "button", -1))
        elif event.type == pygame.JOYBUTTONDOWN:
            self._capture_button(getattr(event, "button", -1))
        elif event.type == pygame.JOYAXISMOTION:
            self._capture_axis(getattr(event, "axis", -1), float(getattr(event, "value", 0.0)))
        elif event.type == pygame.JOYHATMOTION:
            self._capture_hat(getattr(event, "hat", -1), getattr(event, "value", (0, 0)))

    def _pointer(self, position: tuple[int, int], activate: bool) -> str | None:
        """Hover moves the focus; a click acts exactly like Enter on that row.

        The whole row is a target, not just the two binding cells: the label
        gutter and the row padding carry no cell of their own, and leaving
        them dead made the pointer focus look like it skipped rows.

        A hover reports the focus only when the pointer actually lands on
        another (row, cell) pair. This screen drives the model itself instead of
        going through ``MenuModel.hover``, because its focus is a cell and not a
        row, so the counterpart of "the pointer is sampled 100 times a second"
        is spelled out here: one report per cell the pointer arrives on.
        """
        hit = self.view.cell_at(position)
        if hit is not None:
            moved = self._focus(hit.row, hit.column)
            if not activate:
                return moved
            # A row that cannot be acted on (invert Y, Reset, Back) focuses
            # like any other, but a click activates it instead of opening a
            # capture it could never fill.
            if hit.activatable:
                return self._start_capture(hit.row, hit.column)
            return self._activate()
        for index, rect in enumerate(self.view.row_rects):
            if not rect.collidepoint(position):
                continue
            moved = self._focus(index, self.selected_column)
            if activate:
                return self._activate()
            return moved
        self._pointer_cell = None
        return None

    def _focus(self, row: int, column: int) -> str | None:
        """Move the focus to a cell, reporting it only if the pointer moved."""
        moved = self._pointer_cell != (row, column)
        self._pointer_cell = (row, column)
        self.model.set_items(self.model.items, row)
        self.selected_column = column
        return MenuAction.HOVER if moved else None

    def _activate(self) -> str | None:
        action = self.model.current_item.action if self.model.current_item else None
        if action == "invert_y":
            self._toggle_invert_y()
            return MenuAction.ACTIVATE
        if action == "reset":
            self._reset()
            return MenuAction.ACTIVATE
        if action == "back":
            self.game.scene_manager.pop()
            return MenuAction.BACK
        return self._start_capture(self.model.current_index, self.selected_column)

    def _toggle_invert_y(self) -> None:
        menu = replace(
            self.game.settings.bindings.menu,
            invert_y=not self.game.settings.bindings.menu.invert_y,
        )
        self._apply_bindings(replace(self.game.settings.bindings, menu=menu))
        self._status = t("status.inverted" if menu.invert_y else "status.normal")

    def _start_capture(self, row: int, column: int) -> str | None:
        """Arm a capture; opening one is a confirmation, not a navigation."""
        if not 0 <= row < len(self.specs):
            return None
        self._capture = (row, column)
        self._pending.clear()
        self._status = t("status.capture", back=self._keys()["back"])
        return MenuAction.ACTIVATE

    def _cancel_capture(self) -> None:
        self._capture = None
        self._pending.clear()
        self._status = t("status.cancelled")

    def _is_cancel_button(self, button: int) -> bool:
        """Whether ``button`` is the pad's cancel, i.e. the way out of a capture.

        Read from the bindings rather than hardcoded, because the player can
        rebind it -- and a cancel that is itself rebindable is the one gesture
        guaranteed to still mean "leave".
        """
        gamepad = self.game.settings.bindings.menu.gamepad_buttons
        return button in (gamepad.get(InputAction.UI_BACK), gamepad.get(InputAction.UI_CANCEL))

    def _clear_capture(self) -> None:
        capture = self._capture
        if capture is None or capture[1] != KEYBOARD_COLUMN:
            self._cancel_capture()
            return
        self._clear_keyboard(self.specs[capture[0]])

    def _capture_key(self, key: int) -> None:
        capture = self._capture
        if capture is None or key < 0:
            return
        if key == pygame.K_ESCAPE:
            # Cancels from any column, not only the keyboard one. It used to be
            # reachable only while capturing a key, so ESC did nothing when the
            # armed cell was a pad button -- the same dead end, reached from the
            # keyboard instead of the pad.
            self._ignore_routed = True
            self._cancel_capture()
            return
        if capture[1] != KEYBOARD_COLUMN:
            return
        spec = self.specs[capture[0]]
        if key == pygame.K_DELETE:
            self._clear_keyboard(spec)
            return
        if spec.side is not None:
            self._apply_keyboard(spec, (key,))
        elif spec.pair:
            if key not in self._pending:
                self._pending.append(key)
            if len(self._pending) == 2:
                self._apply_keyboard(spec, tuple(self._pending))
            return
        self._apply_keyboard(spec, (key,))

    def _capture_mouse_button(self, button: int) -> None:
        capture = self._capture
        if capture is None or button < 0:
            return
        if button == 1:
            self._ignore_routed = True
            self._clear_capture()
            return
        if capture[1] != KEYBOARD_COLUMN:
            self._cancel_capture()
            return
        spec = self.specs[capture[0]]
        if spec.action is None:
            self._status = t("status.keyboard_only")
            return
        self._apply_mouse_button(spec, button)

    def _capture_button(self, button: int) -> None:
        capture = self._capture
        if capture is None or button < 0:
            return
        if self._is_cancel_button(button):
            # The pad's way out, mirroring ESC on the keyboard.
            #
            # There was none at all: every button was a binding, so pressing
            # anything just assigned it and the prompt stayed up. No button got
            # you out, which is the worst kind of stuck -- the screen looks
            # frozen rather than wrong, and the only escape was reaching for the
            # keyboard.
            #
            # The cost is that the cancel button cannot itself be a binding,
            # which is the same trade ESC already makes on the keyboard -- and
            # it is only while it *is* the cancel button. Rebind cancel to
            # another button and this one becomes free again, so nothing is lost
            # permanently.
            #
            # ``_ignore_routed`` because the same physical press also routes as
            # UI_BACK, which would pop the screen on top of cancelling.
            self._ignore_routed = True
            self._cancel_capture()
            return
        if capture[1] == KEYBOARD_COLUMN:
            # A physical button is always a gamepad binding: switch columns
            # without making the player route through the UI first.
            self._capture = (capture[0], GAMEPAD_COLUMN)
            self.selected_column = GAMEPAD_COLUMN
            capture = self._capture
        spec = self.specs[capture[0]]
        if spec.action is None:
            self._status = t("status.keyboard_only")
            return
        if spec.side is not None:
            self._ignore_routed = True
            self._apply_buttons(spec, (button,))
        elif spec.pair:
            if button not in self._pending:
                self._pending.append(button)
            if len(self._pending) == 2:
                self._apply_buttons(spec, tuple(self._pending))
            return
        self._ignore_routed = True
        self._apply_buttons(spec, (button,))

    def _capture_axis(self, axis: int, value: float) -> None:
        capture = self._capture
        if capture is None or capture[1] != GAMEPAD_COLUMN or abs(value) < 0.6:
            return
        self._apply_axis(self.specs[capture[0]], axis)
        self._ignore_routed = self.game.input_router.would_route_axis(axis, value)

    def _capture_hat(self, hat: int, value: object) -> None:
        capture = self._capture
        if capture is None or capture[1] != GAMEPAD_COLUMN or not isinstance(value, (tuple, list)):
            return
        if len(value) < 2 or (int(value[0]) == 0 and int(value[1]) == 0):
            return
        self._apply_hat(self.specs[capture[0]], hat)
        normalized = (int(value[0]), int(value[1]))
        self._ignore_routed = self.game.input_router.would_route_hat(hat, normalized)

    def _reset(self) -> None:
        defaults = InputBindings()
        bindings = self.game.settings.bindings
        if self.section == self.GAMEPLAY_SECTION:
            bindings = replace(bindings, gameplay=defaults.gameplay)
        else:
            bindings = replace(bindings, menu=defaults.menu)
        self._apply_bindings(bindings)
        self._status = t("status.defaults")

    def _clear_keyboard(self, spec: RebindSpec) -> None:
        if spec.action is None:
            menu = replace(self.game.settings.bindings.menu, new_game_key=None)
            self._apply_bindings(replace(self.game.settings.bindings, menu=menu))
        else:
            self._apply_keyboard_map(spec, None)
        self._finish(t("status.unbound", label=t(spec.label)))

    def _apply_keyboard(self, spec: RebindSpec, keys: tuple[int, ...]) -> None:
        self._apply_keyboard_map(spec, keys[0] if len(keys) == 1 else keys)
        self._ignore_routed = self.game.input_router.would_route_key(keys[-1])
        self._bound(spec, self._key_text(keys))

    def _apply_keyboard_map(self, spec: RebindSpec, value: int | tuple[int, ...] | None) -> None:
        if spec.action is None:
            menu = replace(
                self.game.settings.bindings.menu,
                new_game_key=cast(int | None, value),
            )
            self._apply_bindings(replace(self.game.settings.bindings, menu=menu))
            return
        context = self._context()
        keyboard = dict(context.keyboard)
        value = self._merge_side_value(context, spec, value)
        if spec.action is not None and spec.side is not None and value is None:
            return
        codes = set(self._codes(value))
        for action, other in list(keyboard.items()):
            if action == spec.action:
                continue
            overlap = codes & set(self._codes(other))
            if not overlap:
                continue
            remaining = tuple(code for code in self._codes(other) if code not in overlap)
            if not remaining:
                keyboard.pop(action)
            elif len(remaining) == 1:
                keyboard[action] = remaining[0]
            else:
                keyboard[action] = remaining
        if value is None:
            keyboard.pop(spec.action, None)
        else:
            keyboard[spec.action] = value
        self._replace_context(keyboard=keyboard)

    def _merge_side_value(
        self,
        context: GameplayBindings | MenuBindings,
        spec: RebindSpec,
        value: int | tuple[int, ...] | None,
    ) -> int | tuple[int, ...] | None:
        if spec.action is None or spec.side is None or value is None:
            return value
        current = context.keyboard.get(spec.action)
        if isinstance(current, tuple) and len(current) == 2:
            pair = [current[0], current[1]]
        else:
            pair = [pygame.K_LEFT, pygame.K_RIGHT]
        pair[spec.side] = cast(int, value)
        return pair[0], pair[1]

    @staticmethod
    def _displace_scalar[T](mapping: dict[InputAction, T], action: InputAction, value: T) -> None:
        """Remove a scalar binding from every other action in one device map."""
        for other_action, other_value in list(mapping.items()):
            if other_action != action and other_value == value:
                mapping.pop(other_action)

    def _apply_mouse_button(self, spec: RebindSpec, button: int) -> None:
        if spec.action is None:
            return
        current = dict(self.game.settings.bindings.menu.mouse_buttons)
        self._displace_scalar(current, spec.action, button)
        current[spec.action] = button
        self._replace_context(mouse_buttons=current)
        self._ignore_routed = True
        self._bound(spec, t("controls.mouse_button", button=button))

    def _apply_buttons(self, spec: RebindSpec, buttons: tuple[int, ...]) -> None:
        if spec.action is None:
            return
        context = self._context()
        current = dict(context.gamepad_buttons)
        if spec.side is not None and spec.action is not None:
            previous = context.gamepad_buttons.get(spec.action)
            if isinstance(previous, tuple) and len(previous) == 2:
                pair = [previous[0], previous[1]]
            else:
                pair = [0, 1]
            pair[spec.side] = buttons[0]
            value: PadBinding = (pair[0], pair[1])
        else:
            value = buttons[0] if len(buttons) == 1 else buttons
        for action, other in list(current.items()):
            if action != spec.action and set(self._codes(other)) & set(buttons):
                if self.section == self.MENU_SECTION and action in (
                    InputAction.UI_BACK,
                    InputAction.UI_CANCEL,
                ):
                    self._status = t("status.back_reserved")
                    return
                current.pop(action)
        current[spec.action] = value
        if self.section == self.GAMEPLAY_SECTION:
            self._replace_context(
                gamepad_buttons=current,
                gamepad_axes=self._without_action(context.gamepad_axes, spec.action),
                gamepad_hats=self._without_action(context.gamepad_hats, spec.action),
            )
        else:
            self._replace_context(gamepad_buttons=current)
        self._ignore_routed = self.game.input_router.would_route_button(buttons[-1])
        self._bound(spec, t("pad.button", index=self._index_text(value)))

    def _apply_axis(self, spec: RebindSpec, axis: int) -> None:
        if spec.action is None:
            return
        context = self._context()
        current = dict(context.gamepad_axes)
        self._displace_scalar(current, spec.action, axis)
        paired = self._paired_actions(spec.action)
        for action in paired:
            current[action] = axis
        self._replace_context(
            gamepad_axes=current,
            gamepad_buttons=self._without_action(context.gamepad_buttons, spec.action),
            gamepad_hats=self._without_action(context.gamepad_hats, spec.action),
        )
        self._bound(spec, t("pad.axis", index=axis))

    def _apply_hat(self, spec: RebindSpec, hat: int) -> None:
        if spec.action is None:
            return
        context = self._context()
        current = dict(context.gamepad_hats)
        for action in self._paired_actions(spec.action):
            current[action] = hat
        self._replace_context(
            gamepad_hats=current,
            gamepad_buttons=self._without_action(context.gamepad_buttons, spec.action),
            gamepad_axes=self._without_action(context.gamepad_axes, spec.action),
        )
        self._bound(spec, self._hat_text(hat))

    @staticmethod
    def _paired_actions(action: InputAction) -> tuple[InputAction, ...]:
        if action is InputAction.UI_UP:
            return InputAction.UI_UP, InputAction.UI_DOWN
        if action is InputAction.UI_DOWN:
            return InputAction.UI_UP, InputAction.UI_DOWN
        if action is InputAction.UI_LEFT:
            return InputAction.UI_LEFT, InputAction.UI_RIGHT
        if action is InputAction.UI_RIGHT:
            return InputAction.UI_LEFT, InputAction.UI_RIGHT
        return (action,)

    @staticmethod
    def _without_action(
        values: Mapping[InputAction, T], action: InputAction
    ) -> dict[InputAction, T]:
        return {key: value for key, value in values.items() if key != action}

    def _replace_context(self, **changes: object) -> None:
        bindings = self.game.settings.bindings
        if self.section == self.GAMEPLAY_SECTION:
            self._apply_bindings(
                replace(bindings, gameplay=replace(bindings.gameplay, **changes))  # type: ignore[arg-type]
            )
        else:
            self._apply_bindings(
                replace(bindings, menu=replace(bindings.menu, **changes))  # type: ignore[arg-type]
            )

    def _apply_bindings(self, bindings: InputBindings) -> None:
        self.game.apply_bindings(bindings)

    def _bound(self, spec: RebindSpec, binding: str) -> None:
        self._finish(t("status.bound", label=t(spec.label), binding=binding))

    def _finish(self, message: str) -> None:
        self._capture = None
        self._pending.clear()
        self._status = message

    @staticmethod
    def _codes(value: object) -> tuple[int, ...]:
        if isinstance(value, tuple):
            return tuple(int(code) for code in value)
        if isinstance(value, int):
            return (value,)
        return ()

    @staticmethod
    def _key_text(value: object) -> str:
        if value is None:
            return t("controls.unbound")
        codes = ControlsScene._codes(value)
        names = (ControlsScene._key_name(code) for code in codes)
        return " / ".join(names)

    @staticmethod
    def _key_name(code: int) -> str:
        """``pygame.key.name`` uppercased, memoised.

        SDL looks the name up in a table on every call; the grid asks for one
        per bound key, per row, per frame.
        """
        cached = ControlsScene._key_names.get(code)
        if cached is None:
            cached = pygame.key.name(code).upper()
            ControlsScene._key_names[code] = cached
        return cached

    @staticmethod
    def _index_text(value: object) -> str:
        return "/".join(str(code) for code in ControlsScene._codes(value))

    def _keys(self) -> dict[str, str]:
        return DEVICE_KEYS["gamepad" if self._device is InputDevice.GAMEPAD else "keyboard"]

    def draw(self, surface: pygame.Surface) -> None:
        self.view.set_scale(self.game.ui_scale)
        gameplay = self.section == self.GAMEPLAY_SECTION
        footers: tuple[str, ...] = (t("footer.controls", **self._keys()),)
        if self._status:
            footers = (self._status, *footers)
        # No subtitle: the focused column's title is lit instead.
        self.view.draw(
            surface,
            t("title.gameplay_controls" if gameplay else "title.menu_controls"),
            "",
            self.rows,
            selected_row=self.model.current_index,
            selected_column=self.selected_column,
            top=MenuView.scaled_top(self.TOP, surface),
            footers=footers,
        )

    def set_ui_scale(self, scale: float) -> None:
        self.view.set_scale(scale)
