from collections.abc import Iterator

from src.simulation.level.level_data import DATA_LAYER_NAME, LevelData, ObjectData


def playable_objects(data: LevelData) -> Iterator[tuple[str, ObjectData]]:
    for layer in data.object_layers.values():
        if layer.name != DATA_LAYER_NAME:
            for obj in layer.objects:
                yield layer.name, obj
