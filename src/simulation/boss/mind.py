"""The boss mind: phases from health, enrage, summons.

Stateless beyond its config: ``tick`` takes the current state and returns the
next one with an intent, so the entity stays the only owner of the state and
the rollback keeps working without a nested machine.
"""

from __future__ import annotations

from src.simulation.boss.state import BossAction, BossContext, BossIntent, BossMindState
from src.simulation.entities.enemies.schema import BossConfig, BossPhase


class BossMind:
    """Turn one boss config and the fight's state into the next decision."""

    def __init__(self, config: BossConfig) -> None:
        self.config = config

    def _phase(self, state: BossMindState) -> BossPhase:
        """The phase the state is in, clamped to the table."""
        return self.config.phases[min(state.phase, len(self.config.phases) - 1)]

    def punish_window(self, state: BossMindState) -> float:
        """How long the boss is open after an attack in this phase."""
        return self._phase(state).punish_window_s

    def speed_mult(self, state: BossMindState) -> float:
        """Movement speed of this phase, enrage included."""
        speed = self._phase(state).speed_mult
        return speed * self.config.enrage_speed_mult if state.enraged else speed

    def moves(self, state: BossMindState) -> tuple[str, ...]:
        """The moves this phase may choose; empty means the whole type."""
        return self._phase(state).moves

    def introduce(self, state: BossMindState) -> tuple[BossMindState, BossIntent]:
        """Play the entrance beat once: invulnerable pause, then the fight.

        Idempotent: a second call after the first returns the state untouched,
        so a rewind into the entrance cannot replay it.
        """
        if state.introduced:
            return state, BossIntent(speed_mult=self.speed_mult(state))
        next_state = BossMindState(
            state.phase,
            state.summon_timer,
            state.enraged,
            introduced=True,
            action=BossAction.INTRO.value,
            timer=self.config.transition_invuln_s,
        )
        return next_state, BossIntent(
            speed_mult=self.speed_mult(next_state),
            invulnerable_s=self.config.transition_invuln_s,
        )

    @staticmethod
    def _step_action(
        action: str, resume: str, timer: float, busy: bool, delta_time: float
    ) -> tuple[str, str, float]:
        """Advance the current action, holding a recover opening through a reaction."""
        if busy:
            # A reaction is not a decision: keep the opening for later, and do
            # not let it run down while the boss cannot use it.
            if action == BossAction.RECOVER.value:
                resume = BossAction.RECOVER.value
            return BossAction.ENGAGE.value, resume, timer
        if resume and action == BossAction.ENGAGE.value:
            action, resume = resume, ""
        if action in (BossAction.INTRO.value, BossAction.RECOVER.value):
            timer = max(0.0, timer - delta_time)
            if timer <= 0.0:
                action = BossAction.ENGAGE.value
        return action, resume, timer

    def tick(
        self, state: BossMindState, context: BossContext, delta_time: float
    ) -> tuple[BossMindState, BossIntent]:
        """One decision step: which phase, how hot, and whether to summon.

        A blow that skips two thresholds still enters every phase in order,
        because the target is the last phase whose threshold was passed and
        the intent says so once.
        """
        boss = self.config
        target = 0
        for index, phase in enumerate(boss.phases):
            if context.health_fraction <= phase.health_threshold:
                target = index
        entered = target > state.phase
        phase = boss.phases[min(target, len(boss.phases) - 1)]

        summon_timer = state.summon_timer
        summon = False
        if phase.summons:
            summon_timer -= delta_time
            if summon_timer <= 0.0:
                summon_timer = boss.summon_interval_s
                summon = True
        else:
            summon_timer = boss.summon_interval_s

        enraged = state.enraged
        enraged_now = False
        if boss.enrage_at > 0.0 and not enraged and context.health_fraction <= boss.enrage_at:
            enraged = True
            enraged_now = True

        # An action with a duration (the intro pause, the recover opening)
        # runs out into a plain engagement.
        action, resume, timer = self._step_action(
            state.action, state.resume, state.timer, context.busy, delta_time
        )
        if entered:
            action = BossAction.ENGAGE.value
            timer = 0.0
        next_state = BossMindState(
            target, summon_timer, enraged, state.introduced, action, timer, resume
        )
        return next_state, BossIntent(
            speed_mult=self.speed_mult(next_state),
            invulnerable_s=boss.transition_invuln_s if entered else 0.0,
            summon=summon,
            entered_phase=entered,
            enraged_now=enraged_now,
        )
