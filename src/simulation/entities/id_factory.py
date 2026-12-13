"""Entity and projectile ids, behind an injectable factory.

Ids used to come from module-level ``count()`` objects shared by every
``Game`` and every test in the process. The shared factory below keeps those
sequences byte-for-byte for existing callers; a caller that owns a world can
pass its own factory and get ids isolated from other worlds.
"""

from __future__ import annotations

from src.simulation.ecs.table import Handle


class IdFactory:
    """Allocates entity and projectile ids with separate sequences."""

    def __init__(self, start: int = 0, *, replay_seed: int | None = None) -> None:
        self.replay_seed = replay_seed
        self._entities = start
        self._projectiles = start

    def seed_for(self, entity_id: str) -> str | None:
        return None if self.replay_seed is None else f"{self.replay_seed}:{entity_id}"

    def entity_id(self) -> str:
        value = self._entities
        self._entities += 1
        return f"e{value}"

    def projectile_id(self) -> str:
        value = self._projectiles
        self._projectiles += 1
        return f"p{value}"

    def save_state(self) -> tuple[int, int]:
        return self._entities, self._projectiles

    def load_state(self, state: object) -> None:
        match state:
            case (int(entities), int(projectiles)):
                self._entities, self._projectiles = entities, projectiles
            case _:
                raise ValueError("Invalid id counters")

    def entity_handle(self) -> Handle:
        """A fresh entity identity, with the generation the table will track."""
        return self.entity_id(), 0

    def projectile_handle(self) -> Handle:
        """A fresh projectile identity, with the generation the table will track."""
        return self.projectile_id(), 0


_shared: IdFactory | None = None


def shared_id_factory() -> IdFactory:
    """The process-wide factory, created lazily like the asset library."""
    global _shared
    if _shared is None:
        _shared = IdFactory()
    return _shared
