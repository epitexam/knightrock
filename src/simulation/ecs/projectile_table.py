"""Dense flight state for projectiles, mirrored from the pooled sprites.

During the migration the pooled ``Projectile`` remains the presentation proxy,
but every value the simulation reads also lives in a dense table keyed by a
generation-checked handle. The mirror is asserted on every tick in test builds;
once both paths agree, the systems can read the table directly and the sprite
can be reduced to a draw adapter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from src.simulation.ecs.table import DenseTable, Handle
from src.simulation.entities.projectile import Projectile

if TYPE_CHECKING:
    from src.simulation.entities.projectile import Projectile as PresentationSprite

_COLUMNS = (
    "owner_id",
    "faction",
    "config",
    "hitbox",
    "velocity",
    "contact_shape",
    "previous_shape",
    "previous_rect",
    "life",
    "active",
    "targets_hit",
    "proxy",
)


class ProjectileTable(DenseTable):
    """The flight columns, plus the mapping from a slot to its sprite proxy."""

    def __init__(self) -> None:
        super().__init__(_COLUMNS)

    def write(self, slot: int, projectile: Projectile) -> None:
        """Copy one pooled projectile's live state into the dense row."""
        self.column("owner_id")[slot] = projectile.id
        self.column("faction")[slot] = projectile.faction
        self.column("config")[slot] = projectile.config
        self.column("hitbox")[slot] = projectile.hitbox.copy()
        self.column("velocity")[slot] = projectile.velocity.copy()
        self.column("contact_shape")[slot] = projectile.contact_shape
        self.column("previous_shape")[slot] = projectile._previous_contact_shape
        self.column("previous_rect")[slot] = (
            None
            if projectile._previous_contact_rect is None
            else projectile._previous_contact_rect.copy()
        )
        self.column("life")[slot] = projectile.life
        self.column("active")[slot] = projectile.active
        self.column("targets_hit")[slot] = set(projectile.targets_hit)
        self.column("proxy")[slot] = projectile

    def assert_mirror(self, slot: int) -> None:
        """Fail loudly if the proxy and the dense row disagree.

        A plain ``if`` rather than ``assert``: an invariant must still hold when
        the interpreter runs with ``-O``, and a divergence is a broken game,
        not a debug-only hint.
        """
        projectile: Projectile = self.column("proxy")[slot]
        pairs = (
            ("owner_id", self.column("owner_id")[slot], projectile.id),
            ("faction", self.column("faction")[slot], projectile.faction),
            ("config", self.column("config")[slot], projectile.config),
            ("hitbox", self.column("hitbox")[slot], projectile.hitbox),
            ("velocity", self.column("velocity")[slot], projectile.velocity),
            ("contact_shape", self.column("contact_shape")[slot], projectile.contact_shape),
            (
                "previous_shape",
                self.column("previous_shape")[slot],
                projectile._previous_contact_shape,
            ),
            (
                "previous_rect",
                self.column("previous_rect")[slot],
                projectile._previous_contact_rect,
            ),
            ("life", self.column("life")[slot], projectile.life),
            ("active", self.column("active")[slot], projectile.active),
            ("targets_hit", self.column("targets_hit")[slot], set(projectile.targets_hit)),
        )
        for name, row_value, proxy_value in pairs:
            if row_value != proxy_value:
                raise RuntimeError(
                    f"Projectile mirror diverged on {name!r}: row={row_value!r}, proxy={proxy_value!r}"
                )

    def handle_of(self, slot: int) -> Handle:
        return self.handle_at(slot)

    def proxy_of(self, slot: int) -> PresentationSprite:
        return cast("PresentationSprite", self.column("proxy")[slot])
