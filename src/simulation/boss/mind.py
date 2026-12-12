"""The boss mind: phases from health, enrage, summons.

Stateless beyond its config: ``tick`` takes the current state and returns the
next one with an intent, so the entity stays the only owner of the state and
the rollback keeps working without a nested machine.
"""

from __future__ import annotations

from src.simulation.boss.state import BossContext, BossIntent, BossMindState
from src.simulation.entities.enemies.schema import BossConfig


class BossMind:
    """Turn one boss config and the fight's state into the next decision."""

    def __init__(self, config: BossConfig) -> None:
        self.config = config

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

        speed = phase.speed_mult * (boss.enrage_speed_mult if enraged else 1.0)
        next_state = BossMindState(target, summon_timer, enraged, state.introduced)
        return next_state, BossIntent(
            speed_mult=speed,
            invulnerable_s=boss.transition_invuln_s if entered else 0.0,
            summon=summon,
            entered_phase=entered,
            enraged_now=enraged_now,
        )
