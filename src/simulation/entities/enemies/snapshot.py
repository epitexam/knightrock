from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING

from src.simulation.boss.state import BossAction
from src.simulation.combat.frame_data import Height
from src.simulation.entities.entity import (
    EntitySnapshot,
    read_as,
    read_bool,
    read_float,
    read_int,
    read_optional_str,
    read_str,
)
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import PerceptionState, Stimulus
from src.simulation.states.chase_navigation import Navigator

if TYPE_CHECKING:
    from src.simulation.entities.enemies.enemy import Enemy


def _restore_stimuli(raw: object) -> tuple[Stimulus, ...]:
    """Rebuild the stimulus tuple from its snapshot, dropping any wrong shape.

    A snapshot may come from an older save or a corrupted file; a stimulus
    that does not have the six plain fields is skipped rather than trusted.
    """
    if not isinstance(raw, tuple):
        return ()
    restored: list[Stimulus] = []
    for entry in raw:
        # Six fields is the shape before modality and source were added; a
        # snapshot from that build still restores, without identity.
        if isinstance(entry, tuple) and len(entry) in (6, 8):
            restored.append(Stimulus(*entry))
    return tuple(restored)


def capture(enemy: Enemy, snapshot: EntitySnapshot) -> EntitySnapshot:
    snapshot.extra |= {
        "patrol_direction": enemy.patrol_direction,
        "navigation": replace(enemy.navigation),
        "speed": enemy.speed,
        "guard": None if enemy.guard is None else enemy.guard.value,
        "guard_timer": enemy.guard_timer,
        "guard_broken_timer": enemy.guard_broken_timer,
        "guard_read": enemy.guard_read,
        "guard_reaction_timer": enemy.guard_reaction_timer,
        "guard_answered": enemy.guard_answered,
        "hit_streak": enemy.hit_streak,
        "streak_timer": enemy.streak_timer,
        "counter_timer": enemy.counter_timer,
        "countering": enemy.countering,
        # Perception is a plain scalar record so the rollback dedup token
        # can see it; an object with a repr of its address could not.
        "perception_visible": enemy.perception.visible,
        "perception_awareness": enemy.perception.awareness,
        "perception_phase": enemy.perception.phase.value,
        "perception_last_known_x": enemy.perception.last_known_x,
        "perception_last_known_y": enemy.perception.last_known_y,
        "perception_has_last_known": enemy.perception.has_last_known,
        "perception_since_seen": enemy.perception.since_seen,
        "perception_last_known_dir": enemy.perception.last_known_dir,
        "perception_stimuli": enemy.perception.stimuli,
        "gaze_pitch": enemy.gaze_pitch,
        "thought": enemy.thought,
        "think_timer": enemy.think_timer,
        "think_pending": enemy.think_pending,
        "think_reaction": enemy.think_reaction,
        "think_commit": enemy.think_commit,
        "dismissed_timer": enemy.dismissed_timer,
        "pressure": enemy.pressure,
        "last_heights": enemy.last_heights,
        "blocked_moves": enemy.blocked_moves,
        "tactical_x": enemy.tactical_x,
        "perception_caution_timer": enemy.perception.caution_timer,
        "perception_memory_confidence": enemy.perception.memory_confidence,
        "boss_phase": enemy.boss_phase,
        "boss_introduced": enemy.boss_introduced,
        "boss_enraged": enemy.boss_enraged,
        "summon_timer": enemy.summon_timer,
        "recent_moves": enemy.recent_moves,
        "boss_action": enemy.boss_action,
        "boss_action_timer": enemy.boss_action_timer,
        "boss_resume": enemy.boss_resume,
        "support_boost_timer": enemy.support_boost_timer,
    }
    return snapshot


def restore(enemy: Enemy, snapshot: EntitySnapshot) -> None:
    extra = snapshot.extra
    enemy.navigation = replace(read_as(extra, "navigation", Navigator))
    enemy.speed = read_float(extra, "speed", enemy.speed)
    enemy.patrol_direction = read_int(extra, "patrol_direction", enemy.patrol_direction)
    guard = read_optional_str(extra, "guard")
    enemy.guard = None if guard is None else Height(guard)
    enemy.guard_timer = read_float(extra, "guard_timer", 0.0)
    enemy.guard_broken_timer = read_float(extra, "guard_broken_timer", 0.0)
    enemy.guard_read = read_str(extra, "guard_read", "")
    enemy.guard_reaction_timer = read_float(extra, "guard_reaction_timer", 0.0)
    enemy.guard_answered = read_bool(extra, "guard_answered", False)
    enemy.hit_streak = read_int(extra, "hit_streak", 0)
    enemy.streak_timer = read_float(extra, "streak_timer", 0.0)
    enemy.counter_timer = read_float(extra, "counter_timer", 0.0)
    enemy.countering = read_bool(extra, "countering", False)
    enemy.render_hints.sight_origin = None
    enemy.render_hints.sight_point = None
    enemy.render_hints.search_goal = None
    enemy.render_hints.perception_blocked = False
    enemy.perception = PerceptionState(
        visible=read_bool(extra, "perception_visible", False),
        awareness=read_float(extra, "perception_awareness", 0.0),
        phase=Phase(read_str(extra, "perception_phase", Phase.UNAWARE.value)),
        last_known_x=read_float(extra, "perception_last_known_x", 0.0),
        last_known_y=read_float(extra, "perception_last_known_y", 0.0),
        has_last_known=read_bool(extra, "perception_has_last_known", False),
        since_seen=read_float(extra, "perception_since_seen", -1.0),
        last_known_dir=read_float(extra, "perception_last_known_dir", 0.0),
        stimuli=_restore_stimuli(extra.get("perception_stimuli", ())),
        caution_timer=read_float(extra, "perception_caution_timer", 0.0),
        memory_confidence=read_float(extra, "perception_memory_confidence", 0.0),
    )
    enemy.gaze_pitch = read_float(extra, "gaze_pitch", 0.0)
    enemy.thought = read_str(extra, "thought", "")
    enemy.think_timer = read_float(extra, "think_timer", 0.0)
    enemy.think_pending = read_str(extra, "think_pending", "")
    enemy.think_reaction = read_float(extra, "think_reaction", 0.0)
    enemy.think_commit = read_float(extra, "think_commit", 0.0)
    enemy.dismissed_timer = read_float(extra, "dismissed_timer", 0.0)
    enemy.pressure = read_float(extra, "pressure", 0.5)
    heights = extra.get("last_heights", ())
    enemy.last_heights = tuple(str(h) for h in heights) if isinstance(heights, tuple) else ()
    blocked = extra.get("blocked_moves", ())
    enemy.blocked_moves = tuple(str(m) for m in blocked) if isinstance(blocked, tuple) else ()
    enemy.tactical_x = read_float(extra, "tactical_x", math.inf)
    enemy.boss_phase = read_int(extra, "boss_phase", 0)
    enemy.boss_introduced = read_bool(extra, "boss_introduced", False)
    enemy.boss_enraged = read_bool(extra, "boss_enraged", False)
    enemy.summon_timer = read_float(extra, "summon_timer", 0.0)
    raw_moves = read_as(extra, "recent_moves", tuple) if "recent_moves" in extra else ()
    enemy.recent_moves = tuple(str(name) for name in raw_moves)
    enemy.boss_action = read_str(extra, "boss_action", BossAction.ENGAGE.value)
    enemy.boss_action_timer = read_float(extra, "boss_action_timer", 0.0)
    enemy.boss_resume = read_str(extra, "boss_resume", "")
    enemy.support_boost_timer = read_float(extra, "support_boost_timer", 0.0)
