from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from src.application.debug.scenarios import LAB_ID
from src.application.scenes.menu_page import MenuPage
from src.platform.input.event_router import RoutedInput
from src.presentation.ui.fonts import MENU_FONT_GRID, menu_font_size
from src.presentation.ui.menu_model import MenuAction, MenuItem, MenuModel
from src.presentation.ui.menu_view import DESIGN_ITEM, MenuView
from src.presentation.ui.text import t
from src.presentation.ui.title_backdrop import TitleBackdrop
from src.shared.input_actions import InputAction
from src.simulation.settings import Debug

if TYPE_CHECKING:
    from src.application.scene_context import SceneContext


class MenuScene(MenuPage):
    opaque = True
    covers_panels_below = False
    TITLE = t("title.game")
    CONFIRM_TITLE = t("title.quit")
    CONFIRM_ITEMS = (MenuItem("no", t("row.quit_no")), MenuItem("yes", t("row.quit_yes")))

    def __init__(self, game: SceneContext) -> None:
        save = game.save_game
        has_progress = save.last_level_id != 0 or len(save.unlocked_levels) > 1
        # The level list is a debug tool: it exposes every map on disk, which
        # is not a thing to put in front of a player mid-progress.
        levels = (MenuItem("levels", t("row.levels"), kind="page"),) if Debug.is_enabled() else ()
        items: tuple[MenuItem, ...]
        self.options: tuple[str, ...]
        if has_progress:
            items = (
                MenuItem("continue", t("row.continue", level=save.last_level_id)),
                MenuItem("new_game", t("row.new_game")),
                *levels,
                MenuItem("options", t("row.options"), kind="page"),
                MenuItem("quit", t("row.quit")),
            )
            self.options = (
                f"ENTER: continue (level {save.last_level_id})",
                "N: new game",
                *(() if not levels else ("LEVEL SELECT",)),
                "OPTIONS",
                "ESC: quit",
            )
        else:
            items = (
                MenuItem("play", t("row.play")),
                *levels,
                MenuItem("options", t("row.options"), kind="page"),
                MenuItem("quit", t("row.quit")),
            )
            self.options = ("ENTER: play", "ESC: quit")
        super().__init__(game, items)
        self.backdrop = TitleBackdrop()
        self.confirm_model = MenuModel(self.CONFIRM_ITEMS)
        self.confirm_view = MenuView(game.ui_scale)
        self._confirming = False

    @property
    def confirming(self) -> bool:
        """Whether the quit confirmation is currently armed."""
        return self._confirming

    def footers(self) -> tuple[str, ...]:
        base = super().footers()
        return (*base, "TAB   Debug lab") if Debug.is_enabled() else base

    def handle_event(self, event: pygame.event.Event) -> None:
        if (
            Debug.is_enabled()
            and not self._confirming
            and event.type == pygame.KEYDOWN
            and event.key == pygame.K_TAB
        ):
            self.game.navigator.switch_to_gameplay(LAB_ID)

    def _arm_quit(self) -> None:
        """Ask for confirmation instead of quitting straight away.

        Quitting on a single stray Escape threw away the run without warning,
        so the prompt is drawn under the menu and defaults to "No".
        """
        self._confirming = True
        self.confirm_model.set_items(self.CONFIRM_ITEMS, 0)

    def _disarm_quit(self) -> None:
        self._confirming = False

    def handle_routed(self, routed_input: RoutedInput) -> str | None:

        if routed_input.variant == "device_removed":
            # A controller dropping out is not the player asking to quit.
            return None
        if self._confirming:
            return self._handle_confirm(routed_input)
        action, _ = self.model.handle_routed(
            routed_input.action, routed_input.position, self.view.item_rects, routed_input.variant
        )
        if action == "quit" or routed_input.action is InputAction.UI_BACK:
            # Same outcome either way — arming the prompt — so both report the
            # dismissal, and the row does not sound different from the key.
            self._arm_quit()
            return MenuAction.BACK
        if action in ("play", "continue"):
            save = self.game.save_game
            start_id = save.last_level_id if save.is_unlocked(save.last_level_id) else 0
            self.game.navigator.switch_to_gameplay(start_id)
        elif action == "new_game":
            self.game.navigator.switch_to_gameplay(0)
        elif action == "levels":
            self.game.scene_manager.navigator.push_level_select()
        elif action == "options":
            self.game.scene_manager.navigator.push_options()
        return action

    def _handle_confirm(self, routed_input: RoutedInput) -> str | None:
        """Route input to the confirmation panel, which owns it while armed."""
        if (
            routed_input.action is InputAction.UI_BACK
            or routed_input.action is InputAction.UI_CANCEL
        ):
            self._disarm_quit()
            return MenuAction.BACK
        action, _ = self.confirm_model.handle_routed(
            routed_input.action,
            routed_input.position,
            self.confirm_view.item_rects,
            routed_input.variant,
        )
        if action == "yes":
            self.game.quit()
        elif action == "no":
            self._disarm_quit()
            return MenuAction.BACK
        return action

    def set_ui_scale(self, scale: float) -> None:
        self.view.set_scale(scale)
        self.confirm_view.set_scale(scale)

    def update(self, delta_time: float) -> None:
        self.backdrop.update(delta_time)

    def draw(self, surface: pygame.Surface) -> None:
        # The embers are squares of the menu font's own pixel.
        unit = menu_font_size(DESIGN_ITEM, self.game.ui_scale) // MENU_FONT_GRID
        self.backdrop.draw(surface, unit)
        super().draw(surface)

    def draw_over(self, surface: pygame.Surface, panel: pygame.Rect) -> None:
        if self._confirming:
            self.confirm_view.set_scale(self.game.ui_scale)
            self.confirm_view.draw(
                surface,
                self.CONFIRM_TITLE,
                self.confirm_model,
                top=MenuView.design_y(panel.bottom, surface) + 24,
            )
