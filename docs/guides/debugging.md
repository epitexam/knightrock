# Debugging

> **The flag matters.** Everything below is inert unless the game runs with
> `DEBUG=1` (or `--debug`). Pressing an F-key without the flag shows a transitory
> notice naming it once, then stops: a key that silently does nothing is
> indistinguishable from a bug, but the flag is never implied either.

## Test bench

Every showcase feature is reachable from a single hotkey, live in game.

| Key | Feature | Detail |
|:---:|---|---|
| `1` `2` | Slash finishers | `slash_high_4`, `slash_low_4` |
| `3` `4` | Beat finishers | `punch_3` (uppercut, launches), `kick_2` (roundhouse, into the wall) |
| `5` | Charged slash | `charged_slash` — breaks a guard |
| `6` | Stab | `stab` — kills a downed foe |
| `7` `8` | Finishing moves | `death_blow`, `throw` — kill a helpless foe |
| `9` `0` | Air kit | `air_slash`, `air_kick` — **in the air only** |
| `V` | Projectile | plain `firebolt`, reuses `HitResolver` |
| `B` | Piercing projectile | passes through, hits each target once |
| `C` | Juggle dummy | pops an airborne dummy in front of the player |
| `G` `P` `T` | Spawn | goblin · slime · dummy |
| `O` | Spawn | the `warden` boss |
| `F` (rebindable) | Distraction | a stone: no damage, a noise and an interest where it lands |

<details>
<summary><b>Suggested juggle protocol</b></summary>

Press `C` to pop an airborne dummy, slash it in the air with `A` during the
jump, then `6` -- the stab -- once it lands.

Under `DEBUG=1` the overlay shows the offensive boxes plus `Combo (air xN)`,
`Juggle`, `OTG guard` and the `Shots` counter in the SCENE panel.

</details>

## Debug overlay

| Key | Layer / tool |
|:---:|---|
| `Tab` | Inspect an actor. Click a fighter or choose List. Pin to compare, Solo/All to filter, Page Up/Down to scroll. |
| `F1` | Hitboxes |
| `F2` | Labels |
| `F3` | Velocity arrows |
| `F4` | Static geometry — **off by default** |
| `F5` | Panels |
| `F6` | Freeze the simulation |
| `F7` | Step one tick (while frozen) |
| `F8` | Loop the selected attack while idle. An incompatible posture shows a refusal and the loop retries after the bench cooldown. |
| `F9` | Export it |
| `F10` | Next debug panel |
| `F11` | Panel layout — compact / full |
| `F12` | AI perception — cones, last known position, certainty. On by default. |

In `DEBUG=1` the main menu and the victory screen show the level list, and it
lists **every `.tmx` under `assets/data/levels`**, all unlocked -- including maps
`levels.json` does not know, like the boss arena. Outside debug the entry is
hidden and progression is the normal one. A debug run never overwrites the
saved progression.

The local test maps under `assets/data/levels/` exist to exercise the AI by
hand, and are git-ignored like the other maps:

- `boss.tmx` -- a flat arena: two `hide_zone` patches on the way in, a
  `boss_zone` holding the `warden`, and the exit flag behind it. While the boss
  lives inside the zone the exit stays shut.
- `boss_arena.tmx` -- a closed room, the exit behind the boss.
- `stealth.tmx` -- a mixed patrol (goblin, slime, shell, tooth) with hiding
  patches and raised ledges.
- `gauntlet.tmx` -- one of every archetype on open ground.

`tools/check_levels.py` validates them (and every other map) against the object
vocabulary the game reads.

The full list is recalled on screen by the `DEBUG KEYS` panel.

### What the overlay draws

- **Hitboxes** — blue (player), red (enemy), grey (neutral), with a green hurtbox
  and an orange offensive box on top.
- **Velocity arrows** — tapered shaft, filled head, pivot dot, dark rim so the
  shape survives a bright sky. Head length is clamped and short vectors are
  stretched, so walks and dashes stay legible. Red while a hit is fresh or
  knockback still carries the entity, gold on a parry, yellow for locomotion.
- **Outlines** — cyan for OTG guard, purple for juggle gravity.
- **Labels** — short cards, with a second line only during an attack or when a
  flag is set. Projectiles show speed, lifetime and pierce; tiles are skipped.
  An enemy card also has an `AI` row: its current thought, perception phase and
  certainty, and the engagement point it is heading for.
- **Multi-box indices** — in-situ vector points, first filled, the rest hollow.
- **Enemy intent marks** (always on, not debug) — on a phase *change*, a comic
  mark snaps out over the enemy's head with an overshoot, holds for a third of
  a second, then drifts up and vanishes: `?` when it turns suspicious, `!` when
  alerted: the ladder rises `?` → `??` → `???` → `!` as certainty grows. No
  backdrop, just the outlined glyph, and never permanently: a guard that stays
  alert does not keep a mark, and a guard calming down pops nothing.
- **Sound rings** (always on) — an expanding ring where guards heard something,
  deduplicated by position, so a footstep is a visible fact and not an invisible
  one.
- **AI perception** (F12) — a ray fan shows the vision cone clipped by static geometry;
  the colour follows certainty (cyan calm, gold suspicious, red alert). A gold
  ring marks the last known position, and a bar above the fighter shows how sure
  it is. Enabled at startup. The thicker line shows the sight sample or its blocker.

> **Everything is scaled by the density of the world it annotates**
> (`WorldOverlayMetrics`). An unscaled 1 px outline would arrive at 53 % of its
> intent at density 1.889 — a debug layer too thin to see is not a debug layer.

Culling is `Camera.is_visible`, the renderer's one world-space cull. Melee,
projectile AABB and moving-hazard geometry use **swept** collision; static
hazards and contact damage stay **discrete**.

> **Why `F4` ships off.** A level carries 839 terrain tiles whose outline tells
> you nothing, and drawing them is the most expensive thing the overlay does.
> Measured on level 0 at 1280×720, dropping the layer took the whole overlay pass
> from **1.98 ms to 0.09 ms** — 1.9 ms of a 16.7 ms budget, for a picture of the
> tileset.

## See also

- [Benchmarks](benchmarks.md) — the standalone measurements behind these numbers.
- [Architecture and rendering](../architecture/overview.md) — what the overlay is describing.

### Inspecting decisions

Open **Tab**, pick an actor, then select **AI**, **Nav** or **Time**. The first
two show the recorded decision and route. The third lists events. Choose a
trigger, then **Arm**. The next match pauses at the end of that tick. A new
trigger must be armed again. F6 resumes, F7 steps. The arrows move one sample
or one event, **Live** returns to the latest observation. The simulation stays
at its current tick while browsing. The inspector retains 300 observed ticks
for the selected actor. Gaps, selection changes and rewinds start a new sequence.

The thin fan is an estimate. The thicker ray is the last actual sight sample.
Navigation draws projected foot paths in red (rejected) or green (accepted),
a blue mark at a predicted landing, gold for the goal and violet for tactical
placement. Projection steps are relative to takeoff. Moving terrain can cause
the actual landing to differ. Check the Landed event in Time.

**Fight** separates key/button edges, consumed actions, buffered presses,
posture, active phases, guard and HP deltas. Select the player to follow
their move requests. Pin a second actor to restrict contacts to that pair.
Projectile contacts identify the shooter when known. A recycled projectile gets a new trail.
A missing candidate, a failed overlap and a defensive refusal have different
readouts. **Body** shows foot positions, actual corrections by axis and the
last 24 ticks of projectile tracks. Use the same timeline as for navigation.

### Laboratory without local maps

Start with `uv run --frozen python -m src --debug` and press **Tab at the
main menu**. The level opens paused. Select Lab to cycle through the shipped
profiles, layout, spacing, count, facing and seed. Apply builds a new level.
Reset restores the last applied configuration. F6 starts the simulation.
The player and AI use their normal controllers. The laboratory has no campaign
exit or progression writer. Normal levels expose the Map validation page instead.

Flat, wall, gap, spikes, ceiling, search, pair and range are available. Search
starts with a fixed clue and at least three guards. Pair uses at least two.
Range places the first enemy at the configured distance of its selected move.
It does not force the AI to use that move. Obstacle layouts enforce enough
starting space for both actors. The effective distance is listed on screen.

Capture an actual frame including the navigation readout with
`uv run --frozen python -m tools.capture_debug_overlay /tmp/nav.png --layout spikes --ticks 94 --page Nav --clean`.

### Incident reports and laboratory replay

Choose **File → Export**. The panel displays the result and local path.
PNG is optional and saves the last rendered image. Reports go under
`~/.knightrock/exports` or `KNIGHTROCK_EXPORT_DIR`. No upload takes place.
The interactive gameplay error screen offers **F2** after its safety delay.
That report includes the exception class and recent observations. It omits
the exception message, traceback, free text and campaign save. F9 remains
the attack definition export.

A lab run with 1 to 7,200 consecutive ticks from its start includes the
scenario, creation order, actor seeds, consumed actions, bench commands
and F8 loop state. Check it in a separate process on the same revision with
`uv run --frozen python -m tools.replay_debug /path/to/report.json`.
The verifier checks the gameplay files, tick rate and initial generators,
then compares observed simulation states after each tick starting at zero.
The first mismatch ends the check. This compares gameplay fingerprints,
including positions, movement, attack state and projectiles. It does not
compare rendered images. Campaigns, crashes, gaps and recordings exceeding
two minutes at 60 Hz produce diagnostic reports only. Reset the lab to
start another recording.

### Measuring a slowdown

Open **Perf → Start**. The counters give simulated ticks over scheduled
ticks in the current frame, frames that reached the catch-up cap, frames
over the 60 Hz budget and jump/drop attempts across all actors. **Pause**
keeps the results, **Restart** starts a fresh window and Tab suspends
collection while the inspector is closed. PgUp and PgDn scroll the rows.

Each duration has a rolling window of up to 240 samples, in milliseconds.
The columns give the median, 95th and 99th percentiles and maximum.
**Frame** includes event handling, fixed updates, drawing and presentation
after the frame limiter returns. **Tick** covers an observed level update.
**Steer** measures navigation within **Physics**. **Render** includes
**Overlay** and **Panels**. **Inspector** is separate. **Export** appears
after saving an incident while profiling. These durations overlap.
The exported timing summary includes earlier completed samples.

For comparisons without game assets, run
`uv run --frozen python -m tools.benchmark_debug --ticks 180 --warmup 30 --memory`.
Repeat with `--layout search` to start guards around a shared clue.
Each sample measures one fixed update, end-of-frame work and one game draw,
excluding presentation, rate limiting, replay capture and the external
fingerprint check. Four modes share the same scenario and seed. The two
inspector modes collect timings, with focus on one guard or all layers.
A divergent simulation stops the benchmark. The memory check measures
retained allocations for updates over five history windows using tracemalloc.
SDL dummy results depend on the machine and do not predict campaign frame times.
