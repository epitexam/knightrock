"""Re-aiming a wind-up, and only a wind-up."""

from src.simulation.combat.attack_data import PLAYER_ATTACKS
from src.simulation.combat.attack_state import AttackStateMachine
from src.simulation.combat.frame_data import PhaseState


def _windup_machine() -> AttackStateMachine:
    """A machine on an attack that locks direction and has a real wind-up."""
    name, attack = next(
        (name, attack)
        for name, attack in PLAYER_ATTACKS.items()
        if attack.lock_direction and attack.phases[0].startup_frames > 0
    )
    machine = AttackStateMachine({name: attack})
    assert machine.start(name)
    return machine


def test_a_wind_up_can_re_aim() -> None:
    machine = _windup_machine()
    assert machine.sub_state is PhaseState.STARTUP
    machine.resolve_facing(True, allow_track=True)
    assert machine.effective_facing is True
    machine.resolve_facing(False, allow_track=True)
    assert machine.effective_facing is False


def test_a_locked_attack_without_tracking_keeps_its_first_facing() -> None:
    machine = _windup_machine()
    machine.resolve_facing(True)
    machine.resolve_facing(False)  # no allow_track: ignored
    assert machine.effective_facing is True


def test_an_active_attack_cannot_re_aim() -> None:
    machine = _windup_machine()
    machine.resolve_facing(True, allow_track=True)
    while machine.sub_state is PhaseState.STARTUP:
        machine.update(1 / 60)
    assert machine.sub_state is PhaseState.ACTIVE
    machine.resolve_facing(False, allow_track=True)
    assert machine.effective_facing is True
