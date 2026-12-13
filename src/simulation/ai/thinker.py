"""A small utility decision layer.

Each decision is scored by its considerations, each consideration is one
normalised input shaped by a response curve. The best score wins, with two
brakes that matter more than the scores themselves: a *hysteresis* so a
challenger must beat the current choice clearly, and a *commitment* so a guard
does not flip every tick.

The thinker is stateless on purpose. The per-entity state -- the current
thought, its timers -- stays plain scalars on the enemy, where the rollback
walker and the snapshot already cover it. This module only answers questions.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import assert_never


class Curve(StrEnum):
    """How a raw input becomes a desire. All map [0, 1] onto [0, 1]."""

    LINEAR = "linear"
    QUADRATIC = "quadratic"
    INVERSE = "inverse"

    def apply(self, value: float) -> float:
        """Shape one normalised input."""
        x = max(0.0, min(1.0, value))
        if self is Curve.QUADRATIC:
            return x * x
        if self is Curve.INVERSE:
            return 1.0 - x
        if self is Curve.LINEAR:
            return x
        assert_never(self)


@dataclass(frozen=True)
class Consideration:
    """One reason for or against a decision, read from a named input."""

    input: str
    curve: Curve = Curve.LINEAR
    weight: float = 1.0
    #: A zero here forbids the decision outright, whatever else it scores.
    veto: bool = False


@dataclass(frozen=True)
class Decision:
    """One thing an enemy may want to do, and the reasons that weigh it."""

    action: str
    considerations: tuple[Consideration, ...]

    def score(self, inputs: Mapping[str, float]) -> float:
        """The weighted mean of the shaped considerations, or 0 if vetoed."""
        total = 0.0
        weight = 0.0
        for consideration in self.considerations:
            shaped = consideration.curve.apply(inputs.get(consideration.input, 0.0))
            if consideration.veto and shaped <= 0.0:
                return 0.0
            total += shaped * consideration.weight
            weight += consideration.weight
        return total / weight if weight > 0.0 else 0.0


def ranked(
    inputs: Mapping[str, float], decisions: tuple[Decision, ...]
) -> tuple[tuple[str, float], ...]:
    """Every action's score, best first, ties by name.

    The inspector reads this: "why did it do that" is answered by the numbers
    of the options it did not take.
    """
    scored = [(decision.action, decision.score(inputs)) for decision in decisions]
    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    return tuple(scored)


def choose(
    inputs: Mapping[str, float],
    decisions: tuple[Decision, ...],
    current: str,
    hysteresis: float,
) -> str:
    """The best action, unless the current one is still close enough.

    Ties are broken by the action name, so the same situation always gives the
    same answer and a player can learn the pattern.
    """
    best_action = current
    best_score = -math.inf
    current_score = 0.0
    for decision in decisions:
        score = decision.score(inputs)
        if decision.action == current:
            current_score = score
        if score > best_score or (score == best_score and decision.action < best_action):
            best_action, best_score = decision.action, score
    if best_action != current and best_score < current_score + hysteresis:
        return current
    return best_action


#: The default vocabulary: close in, spread around, or hold back.
#: "hold" is not hesitation -- it is the guard that is already in reach keeping
#: its footing instead of walking into the player's swing.
DEFAULT_DECISIONS: tuple[Decision, ...] = (
    Decision(
        "engage",
        (
            Consideration("visible", veto=True),
            Consideration("in_reach", weight=1.0),
            Consideration("closeness", weight=1.0),
            Consideration("health", weight=1.0),
            # A target looking elsewhere is a little easier to commit against.
            Consideration("player_facing_away", weight=0.5),
            # A confident enemy commits; a shaken one hesitates.
            Consideration("pressure", weight=0.5),
            # Strike while it is busy with someone else.
            Consideration("player_busy_with_ally", weight=0.5),
        ),
    ),
    Decision(
        "flank",
        (
            Consideration("visible", veto=True),
            Consideration("ally_pressure", weight=2.0),
            Consideration("not_in_reach", weight=1.0),
            # The best flank is on a player who is not looking your way.
            Consideration("player_facing_away", weight=2.0),
            Consideration("player_busy_with_ally", weight=1.0),
        ),
    ),
    Decision(
        "regroup",
        (
            # No sight veto: losing the target is exactly when an ally helps.
            Consideration("danger", curve=Curve.QUADRATIC, weight=2.0),
            Consideration("ally_far", weight=2.0),
        ),
    ),
    Decision(
        "hold",
        (
            Consideration("visible", veto=True),
            Consideration("in_reach", weight=1.0),
            Consideration("danger", curve=Curve.QUADRATIC, weight=2.0),
        ),
    ),
    Decision(
        "hop",
        (
            Consideration("visible", veto=True),
            Consideration("incoming_low", weight=3.0),
            Consideration("in_reach", weight=1.0),
        ),
    ),
    Decision(
        "respect",
        (
            Consideration("visible", veto=True),
            Consideration("player_attacking", weight=2.0),
            Consideration("in_reach", weight=1.0),
        ),
    ),
    Decision(
        "punish",
        (
            Consideration("visible", veto=True),
            Consideration("player_recovery", weight=3.0),
            Consideration("in_reach", weight=1.0),
        ),
    ),
)
