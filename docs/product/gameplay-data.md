# Data-driven gameplay

Attacks, enemies, the player and the level registry live in **tracked JSON** under
`data/gameplay/`. These files are versioned — unlike `assets/` — so balance changes
are reviewable in a pull request. The frozen dataclasses stay the runtime model.

```mermaid
flowchart LR
    J[data/gameplay/*.json] --> L{Strict loader}
    L -->|valid| F[Frozen dataclasses]
    L -->|unknown key / bad reference| E[GameplayDataError]
    L -->|levels.json missing| D[Built-in level paths + warning]
    F --> G[Gameplay systems]
    D --> G
```

| File | Contents |
|---|---|
| `attacks.json` | Named attack sets (`player`, `goblin`, `slime`, …) with full frame data. |
| `enemies.json` | Enemy configs, referencing attack sets by name or inlining them; `moves` lists the attacks the AI chooses between, `stun_max` and `stun_duration` are the stun gauge, `guards` whether the type holds a guard. Perception is per type: `vision_range`, `vision_fov_deg` (total cone opening), `vision_close_radius` (360° contact bubble), `vision_occluded`, `hearing_range`, `suspicion_duration` and `search_duration`. Combat style is data too: `role` (`rusher`, `skirmisher`, `tank`, `artillery`, `swarm`, `support`), `preferred_range` (the distance band a type holds), `aggression`, `retreat_health` (flees under that fraction of health) and `behavior_flags` (`ambush`, `flee`, `support`), `stealth_takedown` (whether an unnoticed blow from behind is lethal) and `think_weights` (per-input multipliers for the decision layer, so a rusher and a skirmisher weigh the same situation differently). An optional `boss` block turns a type into a phased boss: `phases` (each with `health_threshold`, `moves`, `speed_mult`, `telegraph_min_s`, `punish_window_s`, `summons`), `transition_invuln_s`, and `enrage_at` / `enrage_speed_mult` / `summon_interval_s` for the low-health enrage and the reserve calls. Thresholds are strictly decreasing, every move must exist in the type's attacks, and each must wind up at least as long as its phase's telegraph minimum -- an unreadable attack is refused at load. |
| `player.json` | Player overrides plus the name of the attack set to use. |
| `levels.json` | Level id to TMX path mapping. |

Loading is **strict**: unknown keys, missing fields, bad versions and unknown
attack references raise `GameplayDataError`. `attacks.json`, `enemies.json` and
`player.json` are required — a missing or malformed one is an error, because the
old in-code copies were a second source of truth and booting on unreviewed balance
would be worse than not booting. Only a missing `levels.json` falls back to the
built-in level paths with a warning.

**Environment variables**

| Variable | Purpose |
|---|---|
| `DEBUG=1` | Enable the debug overlay and hotkeys. Same as `main.py --debug`. |
| `KNIGHTROCK_DATA_DIR` | Alternate root containing `gameplay/*.json` (modders, tests). |
| `KNIGHTROCK_EXPORT_DIR` | Destination for `F9` attack exports (default `~/.knightrock/exports/`). |
| `KNIGHTROCK_SAVE_DIR` | Override the save directory (default `~/.knightrock/`). |
| `SDL_VIDEODRIVER=dummy` | Headless rendering (CI, automated tests). |
| `SDL_AUDIODRIVER=dummy` | Headless audio (CI, automated tests). |

## See also

- [Architecture and rendering](../architecture/overview.md) — how these values reach the
  simulation and the renderer.
- [Development](../guides/development.md) — the module map, including `src/simulation/data/`.
