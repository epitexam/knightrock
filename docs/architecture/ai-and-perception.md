# Enemy AI and perception

[Documentation index](../README.md) - [Repository layout](../reference/repository-layout.md) - [Conventions](../reference/conventions.md)

This page maps how a guard decides what to do. The development history lives in
[`PROGRESS.md`](../../PROGRESS.md) and [the perception plan](../plan/ai-perception-system.md).

## Layers

```mermaid
flowchart TD
    Sense[PerceptionState] --> Think[Enemy._think]
    Squad[Allies and their destinations] --> View[observe_squad]
    View --> Rank[rank_actions]
    Think --> Rank
    Rank <--> Roles[RoleCoordinator]
    Rank --> Choose[choose_ranked]
    Choose --> Pending[Reserve role and wait for reaction]
    Pending --> Check[Recheck action and role]
    Check --> Action[Current thought]
    View --> Ring[choose_engagement_point]
    Choose --> Ring
    Ring --> Point[tactical_x]
    Point --> Chase[EnemyChaseState]
    Action --> Chase
    Sense --> Chase
    Chase -->|lost sight| Search[EnemySearchState]
    Chase -->|in reach and slot free| Ready[ready_move]
    Ready --> Refusal[CombatComponent.attack_refusal]
    Ready -->|available| Attack[EnemyAttackState]
    Rank --> Hints[RenderHints.ai_scores]
```

The arrows show dependencies and decisions for a pursuing guard. The state
machine owns movement. The inspector reads the same scores and destination
that drive the decision.

## What lives where

| Concern | Module | Notes |
|---|---|---|
| Sight and hearing | `src/simulation/perception/system.py` | Cone, coffin shape, occlusion, ray budget per enemy, noise queue, team alert sharing, world interests |
| Pure geometry | `src/simulation/perception/geometry.py` | `in_cone`, `coffin_half_angle`, `distance_falloff`, `BoxIndex`, `segment_first_hit` |
| Certainty | `src/simulation/perception/awareness.py` | `step`, `phase`, hysteresis |
| Memory and state | `src/simulation/perception/model.py` | `PerceptionState`, `Stimulus`, `step_perception`, `mark_tier` |
| Team belief | `src/simulation/perception/belief_map.py` | Diffused probability of where the player is |
| Encounter pacing | `src/simulation/perception/alerts.py` | Phase ladder, alert level, radio calls |
| World interests | `src/simulation/perception/interests.py` | Corpses and other things worth noticing |
| Sound pathing | `src/simulation/perception/sound_path.py` | Walkable flood between ear and noise |
| Squad and decision | `src/simulation/ai/decision_inputs.py`, `tactics.py`, `thinker.py`, `roles.py` | Sensed inputs, action eligibility, scoring, role ownership |
| Position and attack | `src/simulation/ai/positioning.py`, `move_selection.py`, `director.py` | Engagement ring, move ranking, combat pacing |
| Boss mind | `src/simulation/boss/` | Phases from health, enrage, summons, action machine (intro/engage/attack/recover) and policy for punish and moveset; the FSM executes |
| Execution | `src/simulation/states/enemy_states.py` | The shared FSM: idle, patrol, suspicious, search, chase, attack, ambush, flee, reactions |
| Per-type data | `data/gameplay/enemies.json` | Senses, role, preferred range, weights, boss phases |

## Invariants

- **Determinism.** Nothing in a tick reads the wall clock or an unseeded RNG.
  The decision layer draws no random numbers; the entity's random stream is
  left for the things that should be random (guard height, patrol seed).
- **Rollback.** Every scalar that changes a decision travels in
  `EntitySnapshot.extra` or through a `SnapshotPort` (noise queue, belief map,
  interests, alert board, combat director). Per enemy: perception, gaze pitch,
  thought and its timers, tactical point, boss phase and entrance flag. The
  chase state also saves its planned move and the time until reconsideration.
  Presentation read-outs (marks, rings, HUD state) live in `RenderHints` and are
  deliberately outside the snapshot.
- **Data over code.** A new enemy type is a row in `enemies.json`, not a class.
  A new behaviour is a flag, a role or a weight before it is a branch.
- **Readability before cleverness.** A guard that loses to something it could
  not show is a bug even when the simulation is right.

## Signals

Everything the world announces -- a noise, a corpse, a smell trail -- is moving
toward one shape, `Signal(modality, kind, x, y, intensity, priority, source_id,
age)` in `src/simulation/perception/signal.py`. The `SignalBoard` ages them,
bounds them and serializes as plain tuples. Hearing already speaks it: the
`NoiseQueue` is an adapter that turns the producers' ergonomic `Noise` into a
hearing signal, and the blackboard's one `SignalBoard` carries both sounds and
interests: the queue takes only its own channel, so draining hearing never
steals a lingering corpse.

Senses are registered, not hardcoded: `PerceptionSystem.senses` holds
`SightSense` and `HearingSense` from `src/simulation/perception/senses.py`, each
with its modality and its own rules. Adding a smell sense is a class and one
registration. The pass gives them one shared ray budget per enemy and hands each
a `SenseWorld` -- the target, walls, noises, view and concealment of the tick --
so a sense never reaches into the level.

A type has only the senses its data gives it (`senses` in `enemies.json`): the
range says how far, the list says whether it exists at all. A stimulus carries
its modality and its source, so the memory keeps one entry per source instead
of one per word.

The world-facing memory is one `WorldBlackboard` (`perception/blackboard.py`):
pending signals, belief, interests and the alert ladder are saved and restored
under a single snapshot port, so the rollback token sees one value instead of
four that could drift apart.

## The stealth loop

`AlertBoard` carries the encounter mood: `infiltration -> alert -> evasion ->
caution -> infiltration`, each phase timed. A guard in sight arms it and queues
a radio call; the level answers with a reserve guard. The belief map spreads
where the player might be and is wiped where any guard can see. Marks over the
head are brief comic pops on a rising tier (`? -> ?? -> ??? -> !`), never a
permanent badge.

## Choosing and executing an action

1. A guard reads player orientation relative to its own position. One pass over
   living AI allies supplies the nearest distance and the destinations of
   engaged allies. An ally without a destination contributes its current x.
2. The guard checks preconditions and exclusive roles before scoring. It ranks
   eligible options once, displays the best three and applies hysteresis to
   the choice. A wounded guard can choose to regroup if another guard already
   holds the blocker role.
3. During the reaction delay the guard reserves its role. It rechecks the
   intent before committing and checks the current action on every tick.
   Losing sight cancels the reservation. Chase gives search priority over
   starting an attack and leaves the last known position intact.
4. The engagement ring favours free destinations. A flanker chooses from the
   two positions behind the player. Ordinary approach follows the resulting
   `tactical_x` directly. Retreat, waiting for a slot and traversal have their
   own steering rules.
5. Chase reconsiders an out-of-range move at `AI.THINK_INTERVAL_S`. A reachable
   move takes priority over avoiding a third repetition. Among equally reachable
   moves the guard prefers variety, then scores fit, recent blocks and
   interruption potential. Distance uses both axes and the same strict range
   check as attack initiation.
6. Chase and counters check combat readiness before entering the attack state.
   Combat checks the same conditions when starting the move. Generic follow-ups
   need a visible target in reach and a legal transition. Authored chains retain
   priority and use the existing combat windows.

The [arena tests](../../tests/headless/test_enemy_decisions.py) exercise
these choices and compare 120 ticks on either side of a restore.

## Tuning

Decision timing and spacing live in `src/simulation/settings.py` under `AI`.
Enemy-specific weights and preferred ranges live in `data/gameplay/enemies.json`.
The shared scoring rules live in `thinker.py`, `positioning.py` and `move_selection.py`.

## Roles and words

Exclusive squad roles (`flank`, `blocker`, `ranged`) live in one
`RoleCoordinator` (`ai/roles.py`). It saves one holder per role and purges
departed holders against the living roster each tick. Without a coordinator the
guard checks allies' pending and committed choices for the same role.

Barks are a text *key* on `RenderHints` (`bark.suspicious`), never a string: the
simulation decides when to speak, the interface owns the words and the language.

Sight accepts one target or many (`PerceptionSystem.process`); the player is the
only in-game source today, and the API is tested with two.

## Closed decisions

These were open questions, now answered on purpose. Reopen only with new
evidence, not by taste.

- **No temporal perception LOD.** `perception_benchmark.py` measures about
  0.6 ms per tick for twelve guards; a staggered cadence would add snapshot
  state for no measured gain.
- **Belief resolution is a setting.** `BELIEF_CELL_SIZE_PX` (64 by default)
  trades precision for a bounded map; it is tuning, not a defect.
- **TMX maps are not versioned.** `assets/data` is git-ignored. Levels are
  validated locally by `tools/check_levels.py`, and `data/levels_manifest.json`
  records their sizes so CI can still enforce the framing contract.
- **The seer has no animation.** It draws as its configured coloured surface
  until art exists.

## Tests

The contract is the suite: geometry properties (no angular hole, no missed
wall), a perception shape that matches between debug and simulation, rollback
invariants that walk every field, and characterization digests for the whole
pipeline (`tests/headless/test_simulation_golden.py`), re-captured only for an
intentional change and with the cause stated.

## Traversal

Patrol, suspicion, search, pursuit and flight share the enemy's `Navigator`
in `states/chase_navigation.py`. Each state supplies its movement intent. Search
keeps the original clue and its height when sight memory fades. It assigns
distinct leads, records a visit on arrival and sweeps in 128 px steps within
520 px of the clue. Alert phase and the per-type search timer limit the sweep.
Suspicion counts actual travel toward its 64 px budget.

The static graph in `physics/platform_graph.py` gives the navigator a candidate
takeoff and landing. The navigator caches the first step for up to 0.25 s.
Only Goblin and Tooth can jump in the shipped data. A ground-bound enemy can
still take a safe descent. To tune another type, set `can_jump`, `jump_height`,
`jump_cooldown`, `chase_speed` and `leap_speed_mult` in `data/gameplay/enemies.json`.

Before committing, `physics/trajectory.py` runs the fixed-step movement solver
on a separate body. A crossing needs support under the centre of the feet, a
clear path through the current hazard bounds, and a landing above the death
border. The solver uses the current geometry of moving platforms and hazards.
Their future motion, a shove or a hit can still change the outcome.
An unreachable edge makes a searcher check its own side. A chaser brakes,
turns once, then rechecks the route as long as it can see the target.
Cooldown, flight, route and search progress survive rollback.
