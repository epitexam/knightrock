"""The dense table is the roster, even when a proxy is filed directly.

Fixtures and legacy debug paths used to add a fighter straight to
``entity_sprites``. That left the simulation with two rosters and forced
``GameplayLoop`` to union them. The proxy group now routes such an addition
through ``SpriteGroups.add_fighter``, so one registration seam owns membership.
"""

from src.simulation.ecs.movement_table import MovementTable
from src.simulation.level.systems.gameplay_loop import GameplayLoop
from src.simulation.sprite_groups import SpriteGroups
from tests.unit.helpers import make_entity


def test_direct_proxy_addition_registers_the_fighter_in_the_dense_table() -> None:
    groups = SpriteGroups()
    groups.movement_table = MovementTable()
    entity = make_entity()

    groups.entity_sprites.add(entity.presentation)

    assert groups.fighters == [entity]
    assert tuple(groups.movement_table.iter_entities()) == (entity,)
    assert GameplayLoop._fighters(groups) == (entity,)  # noqa: SLF001 - roster under test


def test_plain_stand_in_sprites_are_still_visible_to_the_roster() -> None:
    """A non-fighter sprite is not registered, but it must not vanish."""
    from pygame.sprite import Sprite

    groups = SpriteGroups()
    groups.movement_table = MovementTable()
    stand_in = Sprite()

    groups.entity_sprites.add(stand_in)  # type: ignore[arg-type]

    assert groups.fighters == []
    assert GameplayLoop._fighters(groups) == (stand_in,)  # noqa: SLF001
