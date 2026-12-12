"""Exclusive squad roles, claimed and released explicitly.

A rank computed from the roster is enough to *spread* a squad, but not to
guarantee that two enemies do not take the same job on the same tick. A
coordinator is the one shared place that says who holds which role.

It serializes as a sorted tuple of pairs, so it rides the level snapshot and
stays visible to the dedup token. Claims are purged against the living roster
every tick: a corpse must not keep the flanker slot.
"""

from __future__ import annotations


class RoleCoordinator:
    """One holder per role, deterministic and snapshot-friendly."""

    def __init__(self) -> None:
        self.holders: dict[str, str] = {}

    def claim(self, role: str, entity_id: str) -> bool:
        """Take a role; True if this entity holds it now (or already did)."""
        current = self.holders.get(role)
        if current == entity_id:
            return True
        if current is not None:
            return False
        self.holders[role] = entity_id
        return True

    def release_role(self, role: str, entity_id: str) -> None:
        """Drop one role, but only if this entity holds it."""
        if self.holders.get(role) == entity_id:
            del self.holders[role]

    def release(self, entity_id: str) -> None:
        """Drop every role this entity holds."""
        for role in [role for role, holder in self.holders.items() if holder == entity_id]:
            del self.holders[role]

    def purge(self, living_ids: frozenset[str]) -> None:
        """Forget holders that are no longer alive."""
        for role in [role for role, holder in self.holders.items() if holder not in living_ids]:
            del self.holders[role]

    def holder(self, role: str) -> str | None:
        """Who holds a role, if anyone."""
        return self.holders.get(role)

    def save_state(self) -> object:
        """Sorted pairs, so two equal coordinators have equal ``repr``."""
        return tuple(sorted(self.holders.items()))

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape clears the roles."""
        self.holders = {}
        if not isinstance(state, tuple):
            return
        for entry in state:
            if isinstance(entry, tuple) and len(entry) == 2:
                self.holders[str(entry[0])] = str(entry[1])
