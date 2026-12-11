"""The engagement ring: behind the player, uncrowded, on the ring."""

from src.simulation.ai.positioning import choose_engagement_point, engagement_score


def test_a_spot_behind_the_player_beats_one_in_front() -> None:
    behind = engagement_score(-20.0, 0.0, -20.0, True, (), 24.0)
    in_front = engagement_score(20.0, 0.0, -20.0, True, (), 24.0)
    assert behind > in_front


def test_a_crowded_spot_loses_to_an_empty_one() -> None:
    crowded = engagement_score(24.0, 0.0, 0.0, True, (24.0,), 24.0)
    empty = engagement_score(-24.0, 0.0, 0.0, True, (), 24.0)
    assert empty > crowded


def test_standing_on_the_player_is_not_a_position() -> None:
    on_top = engagement_score(0.0, 0.0, 0.0, True, (), 24.0)
    beside = engagement_score(-24.0, 0.0, 0.0, True, (), 24.0)
    assert beside > on_top


def test_the_choice_prefers_the_near_side_and_ties_deterministically() -> None:
    # The enemy is far left, the player looks right: the empty left ring wins.
    x = choose_engagement_point(0.0, -200.0, True, (), 24.0)
    assert x == -24.0
    # Same inputs, same answer.
    assert choose_engagement_point(0.0, -200.0, True, (), 24.0) == x


def test_an_ally_on_one_side_pushes_the_choice_away_from_it() -> None:
    x = choose_engagement_point(0.0, 0.0, True, (-24.0,), 24.0)
    assert x != -24.0


def test_a_zero_offset_scores_nothing() -> None:
    assert engagement_score(10.0, 0.0, 0.0, True, (), 0.0) == 0.0
