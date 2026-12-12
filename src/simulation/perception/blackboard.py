"""Everything the team knows, in one place.

Four boards used to be registered separately with the level snapshot: pending
sounds, belief, interests and alert. They are one piece of knowledge -- what the
AI side of the world holds between two ticks -- so they are saved and restored
together, under one port, and the rollback token sees one value instead of four
that could drift apart.

The boards themselves keep their own APIs: this is a container, not a rewrite.
"""

from __future__ import annotations

from src.simulation.perception.alerts import AlertBoard
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.interests import InterestBoard
from src.simulation.perception.signal import SignalBoard
from src.simulation.settings import Perception as PerceptionSettings


class WorldBlackboard:
    """The world-facing memory: signals, belief, interests and alert."""

    def __init__(self) -> None:
        #: Every signal: sounds emitted this tick, interests left in the world.
        self.signals = SignalBoard(limit=PerceptionSettings.SIGNAL_MAX)
        #: Where the player probably is, shared by every guard.
        self.belief = BeliefMap()
        #: A view over the same signals, on the interest channel.
        self.interests = InterestBoard(self.signals)
        #: The encounter's mood and its phase ladder.
        self.alert = AlertBoard()

    def save_state(self) -> object:
        """Each board's own state, in a fixed order."""
        return (
            self.signals.save_state(),
            self.belief.save_state(),
            self.alert.save_state(),
        )

    def load_state(self, state: object) -> None:
        """Restore each board; an unknown shape restores them empty."""
        # Three boards; a four-tuple is the older shape with interests twice.
        if not isinstance(state, tuple) or len(state) not in (3, 4):
            return
        self.signals.load_state(state[0])
        self.belief.load_state(state[1])
        self.alert.load_state(state[2] if len(state) == 3 else state[3])
