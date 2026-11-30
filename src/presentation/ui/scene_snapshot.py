"""A frozen view of the scene facts the debug panel needs.

The panel used to reach into the live scene manager and level groups itself.
Wrapping those facts in one typed snapshot keeps the introspection in one place
and lets a caller build the same panel without owning the application stack.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.simulation.level.scene_host import SceneHost


@dataclass(frozen=True)
class ScenePanelSnapshot:
    scene_name: str
    level_str: str
    deaths: int
    entity_count: int
    enemy_count: int
    hazard_count: int
    shot_count: int

    @classmethod
    def from_host(cls, host: SceneHost | None) -> ScenePanelSnapshot:
        """Read the handful of facts the panel prints from a scene host."""
        current = None if host is None else host.scene_manager.current
        scene_name = type(current).__name__ if current else "None"
        level = getattr(current, "level", None) if current is not None else None
        level_id = getattr(current, "level_id", None)
        entities = tuple(level.groups.entity_sprites) if level is not None else ()
        projectiles = getattr(level.groups, "projectile_sprites", ()) if level is not None else ()
        return cls(
            scene_name=scene_name,
            level_str=str(level_id) if level_id is not None else "-",
            deaths=level.deaths if level is not None else 0,
            entity_count=len(entities),
            enemy_count=sum(getattr(entity, "faction", None) == "enemy" for entity in entities),
            hazard_count=len(level.groups.hazard_sprites) if level is not None else 0,
            shot_count=len(projectiles),
        )
