"""The decision layer: shaped considerations, vetoes, hysteresis."""

import pytest

from src.simulation.ai.thinker import Consideration, Curve, Decision, choose


def test_curves_shape_their_input_inside_the_unit_interval() -> None:
    assert Curve.LINEAR.apply(0.5) == 0.5
    assert Curve.QUADRATIC.apply(0.5) == 0.25
    assert Curve.INVERSE.apply(0.25) == 0.75
    assert Curve.LINEAR.apply(-2.0) == 0.0
    assert Curve.LINEAR.apply(2.0) == 1.0


def test_a_veto_forbids_whatever_the_rest_says() -> None:
    decision = Decision("x", (Consideration("seen", veto=True), Consideration("near", weight=5.0)))
    assert decision.score({"seen": 0.0, "near": 1.0}) == 0.0
    assert decision.score({"seen": 1.0, "near": 1.0}) == 1.0


def test_the_score_is_the_weighted_mean_of_the_considerations() -> None:
    decision = Decision("x", (Consideration("a"), Consideration("b", weight=3.0)))
    assert decision.score({"a": 1.0, "b": 0.0}) == pytest.approx(0.25)


def test_an_empty_decision_scores_nothing() -> None:
    assert Decision("x", ()).score({}) == 0.0


def test_choose_breaks_ties_by_name() -> None:
    decisions = (
        Decision("b", (Consideration("x"),)),
        Decision("a", (Consideration("x"),)),
    )
    assert choose({"x": 0.5}, decisions, "", 0.0) == "a"


def _combat_inputs(**overrides: float) -> dict[str, float]:
    base = {
        "visible": 1.0,
        "in_reach": 1.0,
        "not_in_reach": 0.0,
        "closeness": 0.9,
        "ally_pressure": 0.0,
        "health": 1.0,
        "danger": 0.0,
        "player_attacking": 0.0,
        "player_recovery": 0.0,
        "player_facing_away": 0.0,
        "ally_far": 0.0,
        "pressure": 0.5,
        "player_busy_with_ally": 0.0,
    }
    base.update(overrides)
    return base


def test_a_swinging_player_is_respected() -> None:
    from src.simulation.ai.thinker import DEFAULT_DECISIONS

    assert choose(_combat_inputs(player_attacking=1.0), DEFAULT_DECISIONS, "", 0.0) == "respect"


def test_a_recovering_player_is_punished() -> None:
    from src.simulation.ai.thinker import DEFAULT_DECISIONS

    inputs = _combat_inputs(player_recovery=1.0)
    assert choose(inputs, DEFAULT_DECISIONS, "", 0.0) == "punish"


def test_facing_away_flips_the_choice_to_flank() -> None:
    from src.simulation.ai.thinker import DEFAULT_DECISIONS

    inputs = _combat_inputs(in_reach=0.0, not_in_reach=1.0, closeness=0.3)
    assert choose(inputs, DEFAULT_DECISIONS, "", 0.0) == "engage"
    looking_away = dict(inputs, player_facing_away=1.0)
    assert choose(looking_away, DEFAULT_DECISIONS, "", 0.0) == "flank"


def test_a_hurt_lonely_fighter_prefers_to_regroup() -> None:
    from src.simulation.ai.thinker import DEFAULT_DECISIONS

    inputs = _combat_inputs(
        health=0.2,
        danger=0.8,
        ally_far=1.0,
        in_reach=0.0,
        not_in_reach=1.0,
        closeness=0.2,
    )
    assert choose(inputs, DEFAULT_DECISIONS, "", 0.0) == "regroup"


def test_ranked_orders_by_score_then_name() -> None:
    from src.simulation.ai.thinker import ranked

    decisions = (
        Decision("b", (Consideration("x"),)),
        Decision("a", (Consideration("x"),)),
        Decision("c", (Consideration("y"),)),
    )
    assert ranked({"x": 0.5, "y": 0.9}, decisions) == (("c", 0.9), ("a", 0.5), ("b", 0.5))


def test_hysteresis_keeps_the_current_choice_until_clearly_beaten() -> None:
    decisions = (
        Decision("stay", (Consideration("x"),)),
        Decision("go", (Consideration("y"),)),
    )
    assert choose({"x": 0.5, "y": 0.6}, decisions, "stay", 0.2) == "stay"
    assert choose({"x": 0.5, "y": 0.8}, decisions, "stay", 0.2) == "go"
