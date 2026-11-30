# Audit architectural et de qualité logicielle — Knightrock

> **Document d'audit, non prescriptif.** Il décrit l'état du code au commit
> `f6f51d7` (branche `master`) tel qu'observé le 2026-11-29. Les recommandations
> ne sont **pas** implémentées ici : elles sont planifiées dans
> [`REFACTORING_PLAN.md`](REFACTORING_PLAN.md).
>
> Contrainte de la mission : lecture, diagnostic et planification uniquement.
> Aucun fichier source, configuration, asset, carte Tiled ou test n'a été
> modifié pendant l'audit.

## 1. Périmètre et méthodologie

| Élément | Portée inspectée |
|---|---|
| Source | 222 fichiers Python sous `src/`, 48 395 lignes, plus `main.py` et `tools/` |
| Tests | 216 modules `test_*.py`, 2 429 fonctions, 3 870 cas collectés |
| Données | `data/gameplay/*.json`, `data/levels_manifest.json` |
| Configuration | `pyproject.toml`, `.pre-commit-config.yaml`, `.python-version`, `knightrock.spec`, `.github/workflows/build.yml`, `.gitignore` |
| Documentation | 30 fichiers Markdown dans `docs/`, plus le `README.md` racine |
| Assets | `assets/fonts/`, `assets/sounds/` présents ; `assets/data/` et `assets/graphics/` absents (ignorés par Git) |

Méthode : six audits parallèles couvrant (1) application/boucle, (2) entités/états/ECS,
(3) combat/physique/systèmes de niveau, (4) présentation, (5) plateforme/Tiled/données,
(6) tests/outils/documentation. Chaque constat a été revérifié dans le code, pas
seulement dans les documents existants. Les documents historiques de `docs/audit/`
sont traités comme des traces de décision, pas comme des vérités courantes.

### Git

- Branche au moment de l'audit : `master`, HEAD `f6f51d7` (`Merge branch 'rebalance/frame-data'`).
- `git status --short` : vide ; aucun travail local en cours.
- Aucune commande destructive n'a été exécutée.

## 2. État initial : architecture réellement observée

### 2.1 Couches et points d'entrée

```
main.py ──> Game (composition root) ──> SceneManager ──> scenes/*
                 │                         │
                 ├── FrameClock + accumulateur (tick fixe 60 Hz)
                 ├── Screen / Presentation (pygame.display)
                 ├── InputDispatcher ──> EventRouter ──> InputAction
                 └── Level ──> GameplayLoop (15 stages ordonnés)
                                ├── PhysicsSystem / PlatformSystem / SeparationSystem
                                ├── ContactSystem / CombatSystem / ProjectileSystem
                                ├── SpawnSystem / ProgressionSystem / RespawnSystem
                                ├── FeedbackSystem / CameraSystem / NotificationSystem
                                └── TickSystem (snapshot)
```

- `src/shared` : noyau sans dépendance vers les autres couches (contrat vérifié).
- `src/platform` : adaptateurs pygame/SDL, entrées, audio, `AssetLibrary`.
- `src/simulation` : règles, tick, entités, composants, tables denses, physique, combat, niveau.
- `src/presentation` : rendu, caméra, UI, FX, fenêtre.
- `src/application` : racine de composition, boucle, scènes, réglages, sauvegarde.

### 2.2 Systèmes découverts

Gestion du joueur et des ennemis, entrées clavier/souris/manette, physique
(swept collisions, plateformes mobiles et one-way, spatial hash), combat
(frame data, charge, guard, combo, juggle, stun, doom, throws), états
(player/enemy/reaction/ledge/turn), animation par clip et frame data, FX et
particles, caméra et interpolation, HUD et panneaux debug, scènes de menu et
d'options, sauvegarde et réglages atomiques, rollback par snapshots, chargement
Tiled via PyTMX et données JSON strictes, benchmarks et mode `--check`.

### 2.3 Baseline des diagnostics (non destructif)

| Commande | Résultat |
|---|---|
| `pytest -q -p no:cacheprovider` | **3 454 passés, 416 skippés**, 19 warnings, 31 s |
| `pytest --cov=src` | **91 % d'instruction** (sans assets) |
| `ruff check src tests main.py tools` | propre |
| `ruff format --check …` | 458 fichiers déjà formatés |
| `mypy src main.py tools` | 0 erreur, 228 fichiers |
| `lint-imports` | 4 contrats respectés, 223 fichiers, 869 dépendances |
| `python main.py --check` | exit 0 (headless, SDL dummy) |

Les 416 skips proviennent de `tests/conftest.py:14-24` : `assets/data/` et
`assets/graphics/` sont absents. Le README annonce 94 % de couverture et
84 % de branches, mesurés sur une machine disposant des assets ; la CI gate
à 80 % et ne gate pas les branches. Écart documenté en F-068.

Dépendances : pygame-ce ≥ 2.5.7 (2.5.8 présent en cache), PyTMX ≥ 3.32,
Python ≥ 3.14. Aucun `TODO`/`FIXME`/`HACK` dans `src/`.

## 3. Points forts vérifiés (à préserver)

- Accumulateur explicite avec clamp 0,1 s et 6 ticks maximum par frame (`game.py:791-818`) ; `FrameClock` et `ManualFrameClock` rendent le temps injectable (`runtime_clock.py:10-63`).
- Ordre des stages du tick centralisé et documenté (`gameplay_loop.py:205-231`) ; buffers de contact ordonnés de façon déterministe (`entity_grid.py:160-205`, `contact_system.py:394-405`).
- Physique pilotée par protocoles et broadphase interchangeable (`physics/movement.py:29-132`, `spatial_query.py:53-59`) ; friction intégrée en forme close (`velocity.py:29-58`).
- Frame data immutable et validée (`combat/frame_data.py:230-253`) ; sweeps bornés (`sweep.py:57-62`) ; projectiles poolés avec handles `(id, generation)` (`ecs/table.py:45-70`).
- Lecteurs JSON stricts avec chemin du champ fautif (`data/errors.py:65-160`) et frontière de chemin résolvant les symlinks (`shared/paths.py:15-34`).
- Règle d'arrondi caméra unique (`rendering/camera.py:114-141,319-357`) ; caches de rendu bornés et invalidés sur `set_surface` (`renderer.py:181-199`).
- Bus d'événements synchrone isolant les abonnés (`shared/events.py:235-256`) ; audio tolérant les erreurs (`platform/audio.py:160-194`).
- Écriture atomique avec fsync et backup (`simulation/atomic_json.py:32-55`) ; sauvegarde tolérante aux fichiers corrompus (`save_game.py:58-98`).

## 4. Constats

Chaque ligne contient : **ID**, catégorie, description, preuves (fichier:ligne),
fichiers/classes concernés, principe architectural, conséquences, gravité,
priorité, recommandation, risque de régression. `C/H/M/B` = critique/haute/moyenne/basse.

### 4.1 Application, boucle et cycle de vie

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| A-001 | État / lifecycle | Une transition de scène dans `update()` est suivie des ticks restants de la frame : `game.py:791-818`, `gameplay_scene.py:127-137` | `Game`, `SceneManager`, `GameplayScene` | Game loop, update ordering | Le nouveau niveau démarre après jusqu'à 5 ticks ; animations d'entrée et états initiaux sautés | M | P1 | File de transitions appliquée à frontière de frame | Timing du premier tick : nécessite une preuve par digest |
| A-002 | Frame independence | Répétition de touche au plus une par frame, avec `time.monotonic()` : `game.py:761`, `event_router.py:269-293` | `Game`, `EventRouter` | Frame-rate independence | Cadence des menus dépend du FPS | B | P3 | Injecter `FrameClock` dans le routeur | Doit rester identique à 60 fps |
| A-003 | Lifecycle | `Scene` n'a que `enter`/`exit` ; `pop()` documente un « resume » inexistant : `scene.py:41-74`, `scene_manager.py:73-90` | `Scene`, `SceneManager` | Lifecycle des systèmes | Pas de point pour re-dériver l'état géométrique au retour | M | P2 | Ajouter `resume()` optionnel appelé par `pop()` | Aucun changement d'état attendu |
| A-004 | Stale state | Flag fatal permanent et `_target` conservé : `game.py:130-132,644-646`, `scene_manager.py:36-38,195` | `Game`, `SceneManager` | Lifecycle | Après récupération, un crash utilise l'écran statique appauvri | B | P3 | Réinitialiser le flag au retour menu ; vider `_target` | UX d'erreur seulement |
| A-005 | Error handling | `self._fatal_exit_code or 1` transforme 0 en 1 : `game.py:612-625` (vérifié) | `Game.run` | Exception handling | Un retry réussi est signalé comme échec à la CI | M | P2 | Tester `is not None` | Change un code de sortie observable |
| A-006 | Error handling | `FatalErrorScene` est empilée sur une scène potentiellement cassée : `game.py:637-690` | `Game`, `FatalErrorScene` | Séparation des responsabilités | L'écran d'erreur peut être masqué ou échouer | M | P2 | `switch()` vers une scène isolée |UX d'erreur seulement |
| A-007 | Robustesse | Settings, sauvegarde et JSON chargés dans `__init__`, hors du `try` de `run()` : `game.py:70-108`, `main.py:40,56` | `Game` | Error boundary | Une config corrompue donne un traceback brut sans shutdown coordonné | M | P2 | Déplacer les chargements dans `bootstrap()` | Ordre d'initialisation à préserver |
| A-008 | Couplage | Chemin d'entrée en 5 couches avec état mutable du routeur réinitialisé à chaque transition : `game.py:840-882`, `event_router.py:62-73` | `InputDispatcher`, `EventRouter` | Command/Input abstraction | Comportement d'entrée difficile à tracer ; settings le mutent | M | P2 | Une carte d'événements + snapshot par frame | Répétition et latence à comparer |
| A-009 | Temps | Écran fatal utilise `time.monotonic()` et `pygame.time.Clock()` propres : `fatal_screen.py:358-394` | `show_fatal_error` | Time source unique | Deux modèles de pacing ; non testable par `ManualFrameClock` | B | P3 | Injecter `FrameClock` | Pacing de 30 fps à conserver |
| A-010 | God Object | `Game` 957 lignes, `__init__` 73 L, `SceneContext` 30 membres : `game.py:53-1009`, `scene_context.py:35-105` | `Game`, `SceneContext` | High cohesion, low coupling | Scènes à très large surface ; tests nécessitent de gros stubs | H | P1 | Extraire 4 coordinateurs et des rôles de contexte étroits | Ordre update/draw et accumulator |
| A-011 | Global state | `os.environ` lu/écrit comme service locator : `runtime_config.py:38-62`, `main.py:69-73`, `settings.py:769-778` | `RuntimeConfig`, `Debug`, `Game` | Dependency inversion | `config.debug` peut diverger de l'overlay réel | M | P2 | Un flag immuable injecté depuis la racine | Compléments de tests nécessaires |
| A-012 | Couplage | Navigator incomplet ; imports concrets directs dans 4 scènes : `scene_navigator.py:22-65`, `menu_scene.py:79,97`, `pause_scene.py:8,42` | Scènes de menu/fin | Indirection contrôlée | Table de navigation non exhaustive | M | P2 | Toutes les transitions via `SceneNavigator` | Cibles et états de retour identiques |
| A-013 | Duplication | Trois résolutions du chemin `.knightrock` : `runtime_config.py:51-57`, `save_game.py:101-105`, `settings_store.py:499-503` | 3 modules application | DRY | Un changement d'override désynchronise les défauts | B | P3 | Propriétés uniques sur `RuntimeConfig` | Valeurs par défaut à comparer |
| A-014 | Gouvernance | `C901` sélectionné sans `max-complexity` : `pyproject.toml:28` | Configuration | Complexité maîtrisée | Le seuil dépend de la version de Ruff | B | P3 | Fixer `max-complexity = 10` | Peut faire échouer le lint sur du code existant |

### 4.2 Entités, états et ECS

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| B-015 | God Object | `Entity` 1 341 lignes / 110 méthodes ; `Player` 710 L / 44 méthodes ; 7 composants avec back-ref : `entity.py:103-1443,169,867` | `Entity`, `Player`, `Enemy` | High cohesion | Navigation façade → composant → table → state machine ; tests lourds | H | P1 | Sous-facades typées derrière la surface publique | Chaque propriété doit rester sémantiquement identique |
| B-016 | Couplage | Composants qui mutent l'owner et changent d'état : `doom.py:32-47,68-87`, `reaction.py:133-154,262-275` | `Doom`, `Reaction` | State pattern, ownership | Transitions hors de la politique d'interruption ; non testables isolément | M | P2 | Intentions typées appliquées par `Entity.update` | Timing des transitions |
| B-017 | Lifecycle | `bind()` libère l'ancien slot sans copy-back : `vitals.py:78-85`, `entity.py:537-544` | `Vitals`, `MovementComponent` | Resource lifecycle | PV, vélocité et flags réinitialisés lors d'un rebind | H | P1 | Appeler le chemin de copy-back avant libération | Changerait un comportement observable |
| B-018 | Architecture | Tables = magasins, pas un ECS ; deux rosters : `combat_table.py:24-34`, `geometry_table.py:26-34`, `gameplay_loop.py:104-114` | `ecs/*`, `GameplayLoop` | Entity architecture, YAGNI | Double source de vérité pour l'appartenance au tick | M | P2 | Table dense unique ; renommer la couche | Un fighter directement groupé pourrait disparaître |
| B-019 | Testabilité | Miroir projectiles réécrit chaque tick, gardé par `assert` : `projectile_system.py:141-148`, `projectile_table.py:61-74` | `ProjectileSystem`, `ProjectileTable` | Invariant, tests | Divergence acceptée sous `python -O` ; coût par tick | M | P2 | Écriture au spawn ; invariant en fonction de test | Aucun changement de données attendu |
| B-020 | Lifecycle | Générations perdues au rebuild rollback : `level.py:568-595`, `table.py:26-32` | `Level`, `DenseTable` | Entity lifecycle | Un handle périmé peut redevenir valide après rewind | M | P1 | Persister les compteurs dans le snapshot | Équivalence rollback à prouver |
| B-021 | Lifecycle | `reset()` ne réinitialise que 6 champs : `projectile.py:138-146` | `ObjectPool`, `Projectile` | Object pooling | Champs résiduels sur les instances en attente | B | P3 | Réinitialiser tous les champs mutables | `launch()` surcharge déjà ces champs |
| B-022 | Snapshot | Snapshot `dict[str, Any]` à clés manuscrites : `entity.py:1395-1404`, `player.py:650-710`, `state_machine.py:57-81,101-108` | `Entity`, `Player`, `StateMachine` | Data-driven, robustesse | Oubli de champ silencieux ; `KeyError` au restore | M | P2 | Dataclasses typées par sous-système + test round-trip | Format de snapshot interne |
| B-023 | Primitive obsession | 3 vocabulaires d'états et retours littéraux : `state_names.py:16-41`, `player_states.py:580-605,96-105`, `enemy_states.py:22-41` | `StateName`, `PlayerState`, `EnemyState` | Type safety | Dérive détectée seulement par les tests | B/M | P2 | Une `StrEnum`, alias conservés | Valeurs sérialisées inchangées |
| B-024 | Couplage | `pygame.Surface` et `smoothscale` dans la simulation : `entity.py:245`, `animator.py:165-190`, `animation_publisher.py:54-87`, `ecs/presentation.py:32-44` | `Entity`, `Animator`, `Presentation` | Simulation/presentation split | Deux écrivains de `image` ; simulation non pure | M | P2 | Publisher `(clip, frame, facing)` ; scale dans l'adaptateur | Pixels finals à comparer |
| B-025 | Global state | `shared_library()`, `shipped_gameplay_data()`, `shared_id_factory()`, `PROFILES` mutable : `player.py:9,125-129`, `id_factory.py:38-46`, `settings.py:1009-1014` | `Player`, `Entity`, `Debug` | Dependency injection | Tests non hermétiques ; collisions d'IDs entre mondes | M | P2 | Injection depuis la racine ; `PROFILES` gelé | Valeurs de tuning par défaut |
| B-026 | Documentation | Doc annonçant un clip manquant no-op, contredite : `player_animation.py:52-54` vs `animator.py:119-132,185` | `PlayerAnimation`, `Animator` | Documentation fiable | Ajouter le mapping `crouch` ferait crasher | B | P3 | Attraper l'erreur ou corriger la doc | Aucun comportement livré |

### 4.3 Combat, physique et systèmes de niveau

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| C-027 | Déterminisme | Inputs normaux gelés pendant hit-stop, touches debug lues directement : `gameplay_loop.py:75-81,234`, `level.py:427-434`, `spawn_system.py:137-145` (vérifié) | `GameplayLoop`, `Level`, `SpawnSystem` | Input abstraction | Deux vérités d'entrée dans la même tick | M | P2 | Injecter `InputState` dans `SpawnSystem` | Bench debug conservé hors freeze |
| C-028 | Déterminisme | Snapshot à chaque tick ; cooldowns non capturés : `tick_system.py:34-39`, `level.py:451-503`, `contact_damage.py:79,201-206`, `hazard_damage.py:66,185-190` | `TickSystem`, `Level`, 2 systèmes de dégâts | Rollback determinism | Re-simuler donne des dégâts différents | H | P1 | `SnapshotPort` pour producteurs ; lookup O(1) | Équivalence des ticks rejoués |
| C-029 | Physique | Pas de layers/masks ; filtrage par `getattr(one_way)` : `collisions.py:124-141`, `spatial_hash.py:58-64` | `collisions`, `spatial_hash` | Collision layers | Tout collider ajouté entre en collision avec tout | M | P2 | `CollisionLayer` + masque explicite | Résultats de collision |
| C-030 | Physique | Margin 32 px pour un sweep jusqu'à 64 px, query une fois : `spatial_hash.py:76-80`, `settings.py:188-190`, `movement.py:269-272` | `SpatialHash`, `Movement` | CCD, stabilité | Pass-through possible sous fort knockback | M | P2 | Margin dérivée du déplacement maximal | Peut ajouter des candidats (faux positifs) |
| C-031 | Physique | `crushed` ne restaure que le portage : `collisions.py:154-160`, `movement.py:348-357` | `collisions`, `movement` | Stabilité numérique | Interpénétration avec vélocité nulle | B/M | P3 | Sauvegarder la position pré-intégration | Comportement de collision |
| C-032 | Coordonnées | Hitbox `FRect` mais rect de dessin `Rect(int)` : `projectile.py:96,113`, `renderer.py:596-600` | `Projectile`, `Renderer` | World vs screen coordinates | Hit possible hors sprite visible d'1 px | B | P3 | Dériver le rect de dessin côté présentation | Pixels livrés |
| C-033 | Feature envy | `HitResolver` appelle 5 méthodes sur fighters : `hit_resolver.py:107-112,231-245` | `HitResolver` | Dependency inversion | Nouveau combattant doit implémenter tout le protocole | M | P2 | Retourner `DamageOutcome` ; effets par `CombatSystem` | Ordre des effets |
| C-034 | Duplication | Cooldowns contact et danger dupliqués : `contact_damage.py:84-112,185-206`, `hazard_damage.py:71-92,173-190` | 2 systèmes | DRY, high cohesion | Correctifs à appliquer deux fois ; snapshots divergents | M | P2 | Composant `PairCooldown` | 675 issues de coups |
| C-035 | Primitive obsession | `kind: str`, `faction: str`, tags et caches par `id()` : `contact_system.py:80,84,111,185-193,264,397` | `ContactSystem` | Type safety | Fautes de frappe silencieuses ; garde d'ID à répéter | B/M | P3 | `StrEnum` + helper `IdMap` | Aucun changement de données |
| C-036 | Couplage | Frame data pilote géométrie **et** animation ; hints écrits dans le tick : `attack_state.py:136-151`, `hitbox_manager.py:156-200`, `gameplay_loop.py:232-233` | Combat, animation, loop | Séparation état visuel / gameplay | Changer l'art change les hitboxes ; animation hors snapshot | M | P2 | Timeline autoritaire séparée du clip | Décalage d'une frame possible |
| C-037 | Performance | Trace debug écrit sur disque dans le tick : `gameplay_loop.py:303-314` | `GameplayLoop`, `CombatTrace` | Resource loading inside update | Stall en mode debug (désactivé par défaut) | B | P3 | File drained par hook de frame | Sortie de trace identique |
| C-038 | Couplage | Import de présentation dans la simulation : `feedback_system.py:122-128` (vérifié) ; assets dans `update()` : `hazards.py:7,59-92` ; `get_pressed()` dans un système : `spawn_system.py:137-145` ; `spritecollide` : `progression_system.py:29-34` | 4 systèmes | Simulation headless | Simulation non exécutable sans pygame ; temps d'animation absent du snapshot | H | P1 | Ports injectés obligatoires ; tick d'animation en présentation | Ordre des stages |
| C-039 | Performance | Allocations par tick : `contact_system.py:386-390,460-466`, `hitbox_manager.py:63-102`, `spatial_hash.py:270-285`, `determinism.py:26-43` | Hot paths | Allocations par frame | Pression GC à 60 Hz × 6 ticks | M | P3 | Buffers réutilisés ; checksum en vérification seule | Checksums de monde |
| C-040 | Duplication | `NullCombat` réimplémente ~25 méthodes : `null_combat.py:26-187,189-264` | `NullCombat` | Null object / DRY | Toute nouvelle méthode à écrire deux fois | B | P3 | Fabriquer le null depuis le protocole | Surface publique |
| C-041 | Complexité | `ContactSystem.resolve` 93 L, `GameplayLoop.update` 87 L, `SeparationSystem.process` 80 L, `HitResolver.resolve` 74 L | 4 systèmes | Complexité maîtrisée | Surface de conflit élevée ; réordonnance silencieuse | M | P2 | Extraire trace et résolution par producteur | Ordre de résolution |

### 4.4 Présentation

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| D-042 | Logique dans le rendu | Panel debug re-résout `resolve_move` avec un contexte incomplet : `ui_manager.py:286-293,308`, `attack_moves.py:99-110,117-139` | `UIManager`, `resolve_move` | Gameplay logic inside rendering | Le panneau affiche un move que l'entrée ne choisirait pas | M | P2 | Publier le move résolu dans les hints | Valeurs affichées |
| D-043 | Ownership | L'adaptateur assigne `sprite.image` sur des entités simulées : `adapter.py:174-186`, `level.py:272-274,348`, `ecs/presentation.py:32-35` | `RendererAdapter`, `Entity` | Rendering dependencies in gameplay | Frontière de propriété nominale seulement | B/M | P2 | `prepare_surface()` sur le proxy | Pixels après reconversion |
| D-044 | Documentation | Doc `render_hints` contredite par ses writers : `render_hints.py:1,8-13`, `feedback_system.py:265,293`, `gameplay_loop.py:233`, `turn_state.py:136,149,171` | `RenderHints` | Documentation fiable | Frontière cruée à tort par les revueurs | B | P3 | Reformuler : publié par le tick, consommé par le rendu | Aucun |
| D-045 | Duplication | `MenuView` et `GridView` dupliquent font/text/panel caches : `menu_view.py:97-124,671-744,774-802`, `grid_view.py:94-125,603-661` | 2 vues | DRY, single responsibility | Correctifs appliqués à une seule vue | M | P2 | `FontSetCache`, `PanelSurfaceCache`, renderer texte commun | Goldens de menu |
| D-046 | Performance | Un changement de sélection vide tout le cache texte : `menu_view.py:371-381`, `text_cache.py:81-93` | `MenuView` | Caching, dirty flag | Re-render de tous les labels à chaque flèche | M | P2 | Supprimer le `clear()` manuel | Pixels identiques |
| D-047 | Global state | `_ZONE_FILLS` non borné et `_compact_panels` global : `geo.py:61-73`, `panel_renderer.py:394-405` | Debug overlay | Memory management | Fuites entre densités et scènes | B/M | P3 | LRU 16 ; état sur `UIManager` | Apparence des panneaux |
| D-048 | Performance | Surfaces créées par frame : `sprite_transforms.py:36-46`, `renderer.py:646-649`, `strike_trails.py:545-554,700-725`, `geo.py:235-238`, `hud.py:431-433` | 5 modules | Surface reuse | GC pendant dash/hit-stop/debug | M | P3 | Cache par `(source, densité)`, scratch borné | Pixels identiques |
| D-049 | Performance | DEBUG rescans tous les sprites malgré le cull : `renderer.py:465-487`, `world_ui.py:137,145-175`, `tile_chunk_index.py:142-155` | Renderer, WorldUI | Rendering efficiency | Profils DEBUG trompeurs | B/M | P3 | Réutiliser la liste déjà cullée | Contenu du overlay |
| D-050 | Couplage | pygame importé dans toute la présentation : `renderer.py:8`, `camera.py:3`, `hud.py:28`, `particles.py:20-21`, etc. | Toute la présentation | Encapsulation de pygame | Aucune abstraction interne ; ports avec `cast` | M | P3 | Alias `SurfaceFactory` ; pygame borné à 3 dossiers | API publique des adaptateurs |
| D-051 | Couplage | `UIManager` introspecte la scène courante : `ui_manager.py:221-280,642-652` | `UIManager`, `SceneHost` | Low coupling | UI non réutilisable hors scene stack | B/M | P3 | `ScenePanelSnapshot` gelé | Contenu du panneau |
| D-052 | Complexité | `particles.py` 1 378 L, `strike_trails.py` 908, `panel_renderer.py` 880, `menu_view.py` 803 | 4 modules | High cohesion | Rayon de changement élevé | B | P3 | Séparer sampling/peinture et helpers | Signatures publiques |

### 4.5 Ressources, Tiled, données et plateforme

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| E-053 | Encapsulation | PyTMX importé aussi dans `level_data.py:10,151,153` et `level_manager.py:8,118` malgré `tmx_adapter.py:1-8` | 3 modules | Encapsulation de PyTMX | Une montée de version casse 3 modules | M | P1 | Chargement et itération derrière `TmxAdapter` | Format des dataclasses de niveau |
| E-054 | Robustesse | Gid privés lus par `getattr` avec défaut silencieux : `tmx_adapter.py:25-31`, `pyproject.toml:9` | `TmxAdapter` | Validation des données externes | Objets miroir non retournés sans erreur | M | P2 | Valider la structure ; borner la version | Cartes avec gid inhabituels |
| E-055 | Validation | Seul `tilewidth` vérifié ; dimensions et noms de calques non validés : `level_data.py:159-175,185-202`, `world_builder.py:53-56,69-74,84-88` | `LevelData`, `WorldBuilder` | Validation Tiled | Tuiles non carrées et calques dupliqués mal rendus | M | P2 | Valider `tileheight`, bornes, unicité, flips | Cartes livrées à revalider |
| E-056 | Validation | Propriétés converties hors helpers stricts : `level_data.py:215-219`, `world_builder.py:108-114`, `properties.py:29-41,60`, `level_manager.py:124-130` | 4 modules | Data-driven design | Erreur « cannot be loaded » sans champ fautif | M | P2 | Routage par `number()`/`flag()` | Messages d'erreur |
| E-057 | Ressources | Caches non bornés et listes mutables partagées : `assets.py:26-31,115,148-158`, `contracts.py:42-51` | `AssetLibrary` | Asset caching, ownership | Croissance mémoire ; mutation globale possible | M | P2 | LRU + séquence en lecture seule | Surface partagée |
| E-058 | Ressources | Chargement dans `update()` et propriétés : `animator.py:103,143,154,185,113-117`, `world_builder.py:206-209,282-285,188-189` | `Animator`, `WorldBuilder` | Resource loading inside update | Hitch ou crash en pleine frame | B/M | P3 | Placeholder sur erreur ; chemins centralisés | Assets manquants visibles |
| E-059 | Robustesse | Assets ignorés et absents : `.gitignore:41-43`, `levels.json:4`, `levels_manifest.json:2-5`, `knightrock.spec:12-15`, `conftest.py:14-24` | Repository, CI | Resource lifecycle | 416 tests skippés ; build sans monde | H | P1 | Étape de récupération documentée + gate packaging | fourniture externe des assets |
| E-060 | Sécurité | `LevelManager` utilise `resource_path` permissif : `paths.py:8-12,15-34`, `level_manager.py:72-80,109` | `LevelManager` | Path traversal | Un registre externe peut charger n'importe quel fichier | M | P1 | `confined_resource_path` dans register/get | Chemins absolus légitimes |
| E-061 | Validation | NaN/Inf acceptés, pas de limite de taille, clés normalisées : `errors.py:50-62,146-150`, `player.py:52-62,208`, `levels.py:38` | Lecteurs JSON | Validation des entrées | Valeurs non finies en physique ; fautes silencieuses | M | P2 | Rejet non-fini, limites, clés canoniques, faction enum | JSON livré à revalider |
| E-062 | Robustesse | Deux writers atomiques, celui des attaques plus faible : `atomic_json.py:32-55`, `attack_writer.py:176-198` | `attack_writer` | Atomic writes | Corruption possible sur crash/concurrence | M | P2 | Déléguer au helper unique | Valeur de retour identique |
| E-063 | Documentation | Fallbacks et commentaires périmés : `provider.py:80-86,91-99`, `game.py:85-87`, `level.py:108-110`, `world_builder.py:372-374` | 4 modules | Documentation fiable | Trois lieux à mettre à jour ; fausse promesse « loaded once » | B/M | P3 | Un loader injecté ; corriger les commentaires | Aucun comportement |
| E-064 | Robustesse | Constantes SDL dans les bindings ; codes de touche non bornés : `input_bindings.py:35-38,46-56`, `bindings_codec.py:71-87,93-97`, `input_provider.py:257-260`, `event_router.py:73,212-220` | Input layer | Input validation | `IndexError` sur settings falsifiés ; hotplug divergente | M | P2 | Borner les codes ; registry unique des pads | Bindings existants |
| E-065 | Sécurité | TMX/XML non durci, sans limite de taille ni refus d'entités : `level_manager.py:4,118-124`, `pyproject.toml:7-9` | `LevelManager` | Parsing XML sécurisé | Allocation excessive ou expansion d'entités | M | P2 | Limites + refus d'entités + chemins confinés | Cartes livrées |
| E-066 | Robustesse | `unlocked_levels` non plafonné et non filtré : `save_game.py:58-79,69,85-98` | `save_game` | Validation des sauvegardes | Sauvegarde falsifiée volumineuse ou ids inconnus | B | P3 | Plafonner et filtrer par le registre | Sauvegardes existantes |
| E-067 | God Object | `Level.__init__` 194 L, `EventRouter` 484 L, `WorldBuilder.build` 141 L, `globals()[name] = table` : `level.py:61-628,77-270`, `event_router.py:54-538`, `world_builder.py:351-492`, `attack_data.py:64` | 4 unités | High cohesion, explicit dependencies | Constructeurs géants ; dépendances implicites | M | P2 | Fabriques dédiées ; injection obligatoire | Ordre de construction |

### 4.6 Tests, outillage et documentation

| ID | Catégorie | Description et preuves | Fichiers / classes | Principe | Conséquences | Gravité | Priorité | Recommandation | Risque de régression |
|---|---|---|---|---|---|---|---|---|---|
| F-068 | Quality gate | 94 % annoncés, gate CI 80 %, branches non gate, **91 % mesuré ici** : `README.md:7-8,63`, `testing.md:11,23-25`, `build.yml:50` | Docs, CI | Tests et validation | Régression silencieuse de 3 points | M | P1 | Aligner badge et gate | Échec CI si le seuil est relevé |
| F-069 | Couverture | 416 skippés ; golden simulation programmatique pourtant désactivé : `conftest.py:14-24`, `test_simulation_golden.py:35` vs `40-43` | Tests headless | Regression tests | Scènes, TMX et 440 champs non exercés en CI | H | P1 | Jumeaux programmatiques ; retirer le marker du golden | Aucun changement de gameplay |
| F-070 | Isolation | SDL/RNG/counters dispersés : `conftest.py:27-52`, `headless/conftest.py:26-32`, `fakes.py:140-152`, ~60 `os.environ.setdefault` | Tests | Test isolation | Résultats dépendant de l'ordre | M | P2 | Fixture racine autouse | Aucun |
| F-071 | Lacunes | Seams non couverts : `runtime_selection.py:18-23`, `level_registry.py:14-60`, `attack_writer.py:20`, `rollback/*`, `tick_system.py` | 5 modules | Unit tests | Compatibilité et ordre non protégés | M | P2 | Tests unitaires dédiés | Aucun |
| F-072 | Outilillage | Pre-commit ≠ CI ≠ docs : `.pre-commit-config.yaml:10-24`, `testing.md:27-45`, `build.yml:47-48` | Config | Gates cohérents | Le local ne prédit pas la CI | M | P2 | Ajouter import-linter au hook ; documenter | Aucun |
| F-073 | CI/CD | Smoke packaged conditionné à un TMX absent : `build.yml:79-90,120-138`, `README.md:34` | CI | Validation de build | Artefacts de release non vérifiés (localement `--check` passe) | H | P2 | TMX minimal en CI ou échec release | Temps de CI |
| F-074 | Benchmarks | Banc natif donne un tuple là où le compilé attend une liste : `native_benchmark.py:101`, `platforms.py:79-111` | Benchmark | Tests reproductibles | Procédure documentée échoue | M | P3 | Remplacer par une liste | Mesures A/B |
| F-075 | Documentation | Dérive historique : `0001:89` (5 contrats vs 4), chemins `src/core/*` dans `phase-e-plan.md:109` et `performance-2026-11.md:45` | Docs audit | Documentation fiable | Revueurs induits en erreur | B | P3 | Notes datées, pas réécriture d'ADR | Aucun |
| F-076 | Typage | `mypy tests` = 1 733 erreurs annoncées : `testing.md:66-69` | Tests | Type safety | Dette croissante | B | P3 | Ne pas activer sans plan dédié | Aucun |
| F-077 | Warnings | 19 warnings : `fatal_screen.py:102` API dépréciée, `stage.py:187` no fast renderer | 2 modules | Robustesse | Bruit CI ; future casse pygame-ce | B | P3 | Utiliser `Window.get_surface`/`flip` ; documenter SDL dummy | Écran fatal |

## 5. Anti-patterns confirmés

God Objects (A-010, B-015, E-067), couplage fort (A-008, B-016, C-038, D-051),
faible cohésion (C-034, D-045), duplication (A-013, C-034, C-040, D-045, E-062),
primitive obsession (B-023, C-035, E-061), logique de gameplay dans le rendu
(D-042), dépendances de présentation dans la simulation (C-038, B-024), chargement
de ressources dans une boucle (C-037, E-058), état global (A-011, B-025, D-047),
getattr permissifs (C-029, E-054), tests non hermétiques (F-070).
Aucun ECS externe, event bus global ou service locator généralisé n'est à
introduire : le projet en souffrirait plus qu'il n'en bénéficierait.

## 6. Classification des constats

- `IN_SCOPE` : A-002…A-004, A-006…A-014, B-015, B-018…B-026, C-027, C-033…C-041, D-042…D-052, E-053…E-058, E-060…E-067, F-068…F-077, ainsi que A-005 (à réévaluer, voir X-007).
- `OUT_OF_SCOPE` : tout rééquilibrage ou frame data, toute nouvelle mécanique, toute recapture de golden sans preuve de cause unique, changement de `render_scale` par défaut, réactivation de `ENABLE_BAKED_PLANES`, correction de bugs de gameplay.
- `REQUIRES_INVESTIGATION` : A-001 (timing des transitions), B-017 (rebind), B-020 (générations), C-028 (rollback), C-029/C-030/C-031 (collisions), C-036 (frame data/animation), E-059 (fourniture des assets), A-005 (exit code).
