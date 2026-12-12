# Enemy AI and perception

[Documentation index](../README.md) - [Repository layout](../reference/repository-layout.md) - [Conventions](../reference/conventions.md)

This page is the map of how an enemy decides. It is the architecture, not the
history: the running log of every step lives in `docs/plan/ai-perception-system.md`.

## Layers

```
Perception ──► Decision ──► Execution ──► Coordination ──► Presentation
 (what it      (what it      (the FSM:      (team state:     (marks, rings,
  knows)        wants)        what it does)   roles, alert)   HUD, debug)
```

The rule is one-way: a layer reads the one on its left and never reaches back.
The FSM does not score; the thinker does not move anybody.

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
| Decision | `src/simulation/ai/thinker.py`, `positioning.py`, `director.py` | Scored options, engagement ring, combat pacing |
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
  thought and its timers, tactical point, boss phase and entrance flag.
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

## Tuning

Every number is in `src/simulation/settings.py` (`Perception`, `Awareness`,
`AI`, `Debug`) or in `data/gameplay/enemies.json`. There are no gameplay
literals in the systems.

## Roles and words

Exclusive squad roles (`flank`, `blocker`, `ranged`) live in one
`RoleCoordinator` (`ai/roles.py`), a snapshot port: one holder per role,
released role by role and purged against the living roster each tick. The rank-based split stays as the fallback when no coordinator
is wired.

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

The platform graph (`physics/platform_graph.py`) is navigation, not a sense:
it answers where a surface connects, not what an enemy can perceive. Its route
is a breadth-first search over surfaces -- measured at about 15 us for 120
surfaces by `perception_benchmark.py`, so it is cheap but the chase still caches
the first step for 0.25 s rather than querying every tick. The chase executes one
edge at a time: walk to the takeoff, leap when aligned, or drop -- and it refuses
a jump or a drop whose landing band crosses a hazard or ends in the void.
