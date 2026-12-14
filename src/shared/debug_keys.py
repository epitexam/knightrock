"""Bindings common to the scene and the in-game reference."""

import pygame

LAYERS = {
    pygame.K_F1: "boxes",
    pygame.K_F2: "labels",
    pygame.K_F3: "velocities",
    pygame.K_F4: "statics",
    pygame.K_F5: "panels",
    pygame.K_F12: "perception",
}
SPAWNS = {pygame.K_g: "goblin", pygame.K_p: "slime", pygame.K_t: "dummy", pygame.K_o: "warden"}
INSPECT = pygame.K_TAB


def name(key: int) -> str:
    return pygame.key.name(key).upper()


def layer_rows(states: dict[str, bool]) -> list[str]:
    labels = {"velocities": "speed", "perception": "AI sight"}

    def label(key: int, layer: str) -> str:
        value = (" on" if states[layer] else " off") if layer in states else ""
        return f"{name(key)} {labels.get(layer, layer)}{value}"

    items = [label(key, layer) for key, layer in LAYERS.items()]
    return [" · ".join(items[:3]), " · ".join(items[3:5]), items[5]]
