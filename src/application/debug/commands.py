"""Commands owned by the application, outside the fixed simulation."""

from src.application.attack_authoring import export_attack
from src.application.scene_context import SceneContext
from src.shared.debug_keys import name
from src.shared.input_actions import InputAction
from src.simulation.level.level import Level


def binding(game: SceneContext, action: InputAction) -> str:
    keys = game.settings.bindings.gameplay
    combo = keys.keyboard_combos.get(action)
    if combo:
        return "+".join(map(name, combo))
    key = keys.keyboard.get(action)
    return name(key) if isinstance(key, int) else "-"


def export_selected(game: SceneContext, level: Level) -> str:
    selected = level.spawn_system.selected_attack()
    if not selected:
        return "F9 · Select an attack with 1-0 or F8 first"
    try:
        path = export_attack(game.gameplay_data.attack_sets, selected)
    except (OSError, ValueError, KeyError) as error:
        return f"F9 · Export failed · {error}"
    return f"F9 · Saved {path}"
