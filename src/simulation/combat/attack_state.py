"""Frame-accurate state machine for attack progression.

Manages the transition through startup, active, and recovery for each phase
of an attack, advancing one frame at a time using a fixed timestep derived
from ``frame_data.FRAME_RATE``. Supports deterministic network synchronization
and rollback via state snapshots.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.simulation.combat.frame_data import (
    FRAME_RATE,
    AttackDefinition,
    MoveId,
    PhaseDefinition,
    PhaseState,
)


@dataclass
class AttackStateSnapshot:
    """Lightweight, serializable snapshot of the attack state machine.

    Used by rollback netcode to save and restore game state instantly without
    referencing complex objects or memory pointers.

    Attributes
    ----------
    attack_name : str | None
        Name of the currently executing attack.
    phase_index : int
        Index of the current phase within the attack definition.
    sub_state : str
        Serialized sub-state value (idle, startup, active, recovery).
    frame_counter : int
        Number of frames elapsed in the current sub-state.
    targets_hit : tuple[str, ...]
        Stable, serializable entity IDs already hit during the attack.
    locked_facing : bool | None
        Locked facing direction if the attack freezes direction, else None.
    charge_multiplier : float
        Damage multiplier applied from a charge release.
    accumulator : float
        Time accumulator for the fixed-timestep update loop.
    """

    attack_name: MoveId | None
    phase_index: int
    sub_state: str
    frame_counter: int
    targets_hit: tuple[str, ...]
    locked_facing: bool | None
    charge_multiplier: float
    accumulator: float


class AttackStateMachine:
    """Frame-accurate state machine driving attack progression.

    The machine tracks the current attack name, phase index, sub-state,
    and frame counter. It advances in fixed-step increments of
    ``1 / FRAME_RATE`` seconds to guarantee frame-accurate timing
    regardless of the game's variable delta time.

    ``speed`` is how fast the attack's clock runs against the tick's: 1.0 is
    the frame data as written, and above it the startup and the recovery go by
    faster. It is set by the owner before each update and never stored, so a
    snapshot does not carry it.

    Parameters
    ----------
    attacks : dict[MoveId, AttackDefinition]
        Shared reference to the attack registry.
    """

    _FRAME_DURATION: float = 1.0 / FRAME_RATE

    def __init__(self, attacks: dict[MoveId, AttackDefinition]) -> None:
        self._attacks: dict[MoveId, AttackDefinition] = attacks
        self.attack_name: MoveId | None = None
        self.phase_index: int = 0
        self.sub_state: PhaseState = PhaseState.IDLE
        self.frame_counter: int = 0
        self.targets_hit: set[str] = set()
        self._accumulator: float = 0.0
        self._locked_facing: bool | None = None
        self._charge_multiplier: float = 1.0
        self.speed: float = 1.0
        #: Shots thrown this tick by a phase turning active, with the charge
        #: they carry; the level takes them before the tick ends
        #: (:meth:`take_launches`), so a snapshot never holds one.
        self.launches: list[tuple[str, float]] = []

    @property
    def is_idle(self) -> bool:
        """Whether the machine is in the IDLE state."""
        return self.sub_state == PhaseState.IDLE

    @property
    def is_active(self) -> bool:
        """Whether the machine is in the ACTIVE sub-state (hitbox live)."""
        return self.sub_state == PhaseState.ACTIVE

    @property
    def is_attacking(self) -> bool:
        """Whether any attack phase is in progress (non-IDLE)."""
        return self.sub_state != PhaseState.IDLE

    @property
    def effective_facing(self) -> bool | None:
        """The locked facing direction, or ``None`` if not locked."""
        return self._locked_facing

    @property
    def charge_multiplier(self) -> float:
        """Damage multiplier from charging (1.0 = no charge)."""
        return self._charge_multiplier

    @property
    def current_attack_def(self) -> AttackDefinition | None:
        """The ``AttackDefinition`` for the current attack, or ``None``."""
        if self.attack_name is None:
            return None
        return self._attacks.get(self.attack_name)

    @property
    def current_phase_def(self) -> PhaseDefinition | None:
        """The ``PhaseDefinition`` for the current phase, or ``None``."""
        attack = self.current_attack_def
        if attack is None or self.phase_index >= len(attack.phases):
            return None
        return attack.phases[self.phase_index]

    @property
    def animation_frame(self) -> int:
        """Phase-relative frame index driving hitbox animation.

        Counts from the start of startup (``0`` = phase start) through
        the end of the active window, so ``PhaseDefinition.hitbox_at``
        can interpolate the curve at the current tick: startup frames
        contribute their counter, active frames add the startup span.
        Recovery has no live box (``HitboxManager`` clears on exit).
        """
        phase = self.current_phase_def
        if phase is None or self.sub_state == PhaseState.IDLE:
            return 0
        if self.sub_state == PhaseState.ACTIVE:
            return phase.startup_frames + self.frame_counter
        return self.frame_counter

    def resolve_facing(self, entity_facing: bool, allow_track: bool = False) -> None:
        """Lock the facing direction, with a bounded re-aim during the wind-up.

        Facing is resolved from the entity's state, never passed as a player
        input. By default the lock is final on the first frame, which is what
        the player's attacks do. ``allow_track`` lets a caller re-resolve it
        while the attack is still in STARTUP -- an enemy following a target
        that stepped across it -- and never once the hitbox is live.
        """
        if self.attack_name is None:
            return
        attack = self.current_attack_def
        if attack is None or not attack.lock_direction:
            return
        if self._locked_facing is not None and not (
            allow_track and self.sub_state is PhaseState.STARTUP
        ):
            return
        self._locked_facing = entity_facing

    def can_cancel_into(self, attack_name: MoveId) -> bool:
        """Check whether the current recovery allows cancelling into the given attack.

        Parameters
        ----------
        attack_name : str
            Name of the attack to cancel into.

        Returns
        -------
        bool
            ``True`` if the machine is in RECOVERY and the current phase's
            ``cancel_into`` tuple contains ``attack_name``.
        """
        phase = self.current_phase_def
        if phase is None or attack_name not in phase.cancel_into:
            return False
        if self.sub_state == PhaseState.RECOVERY:
            return True
        # A chain link opens on contact: once this phase has hit someone, the
        # next link need not wait for the recovery.
        return (
            self.sub_state == PhaseState.ACTIVE and phase.cancel_on_hit and bool(self.targets_hit)
        )

    def start(self, attack_name: MoveId, charge_multiplier: float = 1.0) -> bool:
        """Begin a new attack sequence deterministically.

        The machine must be IDLE before calling this method.

        Parameters
        ----------
        attack_name : str
            Name of the attack to start.
        charge_multiplier : float
            Damage multiplier from a released charge (default 1.0).

        Returns
        -------
        bool
            ``True`` if the attack started successfully.
        """
        if not self.is_idle:
            return False
        if attack_name not in self._attacks:
            return False

        self.attack_name = attack_name
        self.phase_index = 0
        self.sub_state = PhaseState.STARTUP
        self.frame_counter = 0
        self._accumulator = 0.0
        self.targets_hit.clear()
        self._locked_facing = None
        self._charge_multiplier = charge_multiplier

        # The unconditional clear above already covers the first phase's
        # ``reset_targets``: this method only runs from IDLE, where ``end()``
        # (or ``reset()`` through it) cleared the hit memory.
        return True

    def end(self) -> None:
        """Immediately return to IDLE, clearing all attack state."""
        self.attack_name = None
        self.phase_index = 0
        self.sub_state = PhaseState.IDLE
        self.frame_counter = 0
        self._accumulator = 0.0
        self.targets_hit.clear()
        self._locked_facing = None
        self._charge_multiplier = 1.0

    def save_state(self) -> AttackStateSnapshot:
        """Capture the current state for rollback saving.

        Returns
        -------
        AttackStateSnapshot
            A serializable snapshot of the machine's current state.
        """
        return AttackStateSnapshot(
            attack_name=self.attack_name,
            phase_index=self.phase_index,
            sub_state=self.sub_state.value,
            frame_counter=self.frame_counter,
            targets_hit=tuple(sorted(self.targets_hit)),
            locked_facing=self._locked_facing,
            charge_multiplier=self._charge_multiplier,
            accumulator=self._accumulator,
        )

    def load_state(self, snapshot: AttackStateSnapshot) -> None:
        """Restore a previously saved state during rollback.

        Parameters
        ----------
        snapshot : AttackStateSnapshot
            The snapshot to restore.
        """
        self.attack_name = snapshot.attack_name
        self.phase_index = snapshot.phase_index
        self.sub_state = PhaseState(snapshot.sub_state)
        self.frame_counter = snapshot.frame_counter
        self.targets_hit = set(snapshot.targets_hit)
        self._locked_facing = snapshot.locked_facing
        self._charge_multiplier = snapshot.charge_multiplier
        self._accumulator = snapshot.accumulator

    def update(self, delta_time: float) -> None:
        """Advance the state machine by ``delta_time`` using a fixed timestep.

        Parameters
        ----------
        delta_time : float
            Elapsed time in seconds since the last update.
        """
        if self.is_idle:
            return
        self._accumulator += delta_time * self.speed
        # Resolve at most one attack frame per simulation tick, so an active
        # window always receives a collision pass even after a delayed caller.
        # The surplus is *kept*, not dropped: the frame count is what the attack
        # owes the player, and throwing the remainder away would play the same
        # attack shorter and lose its tail. The cost is elapsed time -- a hitch
        # stretches the attack -- which is the half of the choice that
        # ``test_attack_accumulator.py`` pins down.
        if self._accumulator < self._FRAME_DURATION:
            return
        self._accumulator -= self._FRAME_DURATION
        self._advance_one_frame()
        # A clock running fast owes a second frame now and then. It is paid
        # only outside the active window, which keeps its one collision pass
        # per frame: the speed shortens the startup and the recovery, never
        # the time a hitbox is out.
        if (
            self.speed > 1.0
            and self.sub_state in (PhaseState.STARTUP, PhaseState.RECOVERY)
            and self._accumulator >= self._FRAME_DURATION
        ):
            self._accumulator -= self._FRAME_DURATION
            self._advance_one_frame()

    def _advance_one_frame(self) -> None:
        """Advance one frame and handle sub-state transitions."""
        self.frame_counter += 1
        phase = self.current_phase_def
        if phase is None:
            self.end()
            return

        if self.sub_state == PhaseState.STARTUP and self.frame_counter >= phase.startup_frames:
            self._enter_sub_state(PhaseState.ACTIVE)
        elif self.sub_state == PhaseState.ACTIVE and self.frame_counter >= phase.active_frames:
            self._enter_sub_state(PhaseState.RECOVERY)
        elif self.sub_state == PhaseState.RECOVERY and self.frame_counter >= phase.recovery_frames:
            self._advance_phase()

    def _enter_sub_state(self, new_state: PhaseState) -> None:
        """Transition to a new sub-state within the current phase.

        Parameters
        ----------
        new_state : PhaseState
            The sub-state to enter.
        """
        self.sub_state = new_state
        self.frame_counter = 0
        phase = self.current_phase_def
        if new_state is PhaseState.ACTIVE and phase is not None and phase.launches:
            self.launches.append((phase.launches, self._charge_multiplier))

    def take_launches(self) -> list[tuple[str, float]]:
        """The shots thrown since the last call, forgotten once taken."""
        launches, self.launches = self.launches, []
        return launches

    def _restart_in_place(self, name: MoveId) -> None:
        """Continue as another move without paying for a new attack.

        Charge, locked facing, combo and the already-hit set carry over; no
        cooldown, battery or ``attacks_started`` is touched, so the follow-through
        stays one gesture and does not earn a second lunge.
        """
        self.attack_name = name
        self.phase_index = 0
        self.sub_state = PhaseState.STARTUP
        self.frame_counter = 0
        self._accumulator = 0.0
        first = self._attacks[name].phases[0]
        if first.reset_targets:
            self.targets_hit.clear()

    def _advance_phase(self) -> None:
        """Next phase, an automatic continuation, or the end of the attack."""
        if self.attack_name is None:
            return
        attack = self._attacks[self.attack_name]
        next_index = self.phase_index + 1
        if next_index >= len(attack.phases):
            auto = attack.phases[self.phase_index].auto_into
            if auto is not None and auto in self._attacks:
                self._restart_in_place(auto)
            else:
                self.end()
            return

        self.phase_index = next_index
        phase = attack.phases[next_index]
        if phase.reset_targets:
            self.targets_hit.clear()

        self.sub_state = PhaseState.STARTUP
        self.frame_counter = 0
