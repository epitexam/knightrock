"""Exclusive squad roles: one holder, explicit release, snapshot round-trip."""

from src.simulation.ai.roles import RoleCoordinator


def test_a_role_has_one_holder() -> None:
    coordinator = RoleCoordinator()
    assert coordinator.claim("flank", "a") is True
    assert coordinator.claim("flank", "b") is False
    assert coordinator.claim("flank", "a") is True  # idempotent for the holder
    assert coordinator.holder("flank") == "a"


def test_releasing_frees_the_role():
    coordinator = RoleCoordinator()
    coordinator.claim("flank", "a")
    coordinator.release_role("flank", "a")
    assert coordinator.holder("flank") is None
    assert coordinator.claim("flank", "b") is True


def test_purging_forgets_the_dead():
    coordinator = RoleCoordinator()
    coordinator.claim("flank", "a")
    coordinator.claim("ranged", "b")
    coordinator.purge(frozenset({"b"}))
    assert coordinator.holder("flank") is None
    assert coordinator.holder("ranged") == "b"


def test_the_claims_round_trip():
    coordinator = RoleCoordinator()
    coordinator.claim("flank", "a")
    saved = coordinator.save_state()
    restored = RoleCoordinator()
    restored.load_state(saved)
    assert restored.holders == coordinator.holders
    assert repr(restored.save_state()) == repr(saved)
    restored.load_state("bad")
    assert restored.holders == {}


def test_releasing_one_role_leaves_the_others():
    coordinator = RoleCoordinator()
    coordinator.claim("flank", "a")
    coordinator.claim("blocker", "a")
    coordinator.release_role("flank", "a")
    assert coordinator.holder("flank") is None
    assert coordinator.holder("blocker") == "a"
    coordinator.release_role("blocker", "b")  # not the holder: no effect
    assert coordinator.holder("blocker") == "a"
