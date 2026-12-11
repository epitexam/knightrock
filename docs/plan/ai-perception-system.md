# Plan — Système de perception pour les IA

> **Statut** : planifié le 2026-12-01, étendu les 5–7 décembre 2026. Sur la
> branche `feature/ai-perception-system`, **les sept lots du plan initial puis
> les trois phases d'extension (P0, P1, P2) sont implémentés** :
>
> - socle : noyau pur, suppression de `can_see_player()`, états SUSPICIOUS/SEARCH,
>   snapshot de perception, stage dans le tick, profils archétypaux, producteurs
>   de bruits attaque/atterrissage/pas/block, overlay F12, benchmark de perception ;
> - **P0** : cône à deux zones (focus/périphérie), dégressivité avec la distance,
>   grâce à la perte de vue, plancher de prudence, points d'échantillonnage
>   tête/torse ;
> - **P1** : confidence de mémoire décroissante, stimuli typés (priorité), recherche
>   multi-points, read-out de diagnostic dans l'overlay (seuils sur la jauge,
>   marqueur du collider bloquant) ;
> - **P2** : ouïe par chemin marchable autour des murs, carte de croyance partagée
>   (SnapshotPort), cône exact de debug aux extrémités de murs.
>
> Digests recapturés à chaque phase avec preuve de cause unique (RESPAWN, sans
> ennemi, est resté bit-identique). Tous les gates passent, y compris `DEBUG=1`.
>
> **Radio et renforts (2026-12-11)** : chaque escalade en ALERT met un appel
> radio en file (`AlertBoard.radio_calls`, snapshoté) ; la boucle le consomme et
> le niveau libère un garde « réserve » déclaré dans la couche d'objets
> (`reserve=true`), câblé comme un garde placé.
>
> **Arène de boss (2026-12-11)** : la caméra est bornée à la `boss_zone` (clamp
> de la cible suivie, `CameraPort` expose la taille de vue), et l'entrée joue
> une fois une pause invulnérable + flash (`boss_introduced` snapshoté).
>
> **Ledge et progression (2026-12-11)** : au bord, la poursuite attend d'abord
> (1,5 s) au lieu de faire demi-tour immédiatement, et frappe si sa portée le
> permet ; le demi-tour ne reste que le repli après l'attente. `levels.json`
> déclare désormais les niveaux 0 à 6 (id = numéro de fichier, cohérent avec les
> `level_unlock` des TMX), donc la progression normale les enchaîne.
>
> **Audit de perception et correctifs (2026-12-11)** : parcours exact des
> cellules (DDA) pour l'index de murs au lieu de l'échantillonnage (fuite
> mesurée 1/2000), éventail de debug densifié (plus de trous visuels), cône
> borné au viewport, forme « cercueil » et rayon de perte appliqués aussi au
> debug, epsilon au bord du rayon de contact, budget de rayons par ennemi,
> cinq points d'échantillonnage, croyance et intérêts avec le même cône
> effectif, alerte d'équipe bloquée par les murs, grille sonore à 16 px.
>
> **Sense Manager, phases 3 à 7 (2026-12-11)** : stimuli avec modalité et id de
> source (mémoire par source) ; sens déclarés par type dans `enemies.json` ;
> `WorldBlackboard` unique derrière un seul port de snapshot ; inspecteur par
> sens (cône, anneaux de son, ligne AI avec meilleur stimulus). La phase 4
> (multi-sources de vue) n'a pas été réécrite : cadavres, cailloux et alliés
> blessés entrent déjà comme signaux/intérêts, et aucun consommateur n'a besoin
> d'une cible de vue multiple tant qu'il n'y a qu'un joueur à voir.
>
> **Directeur et niveaux de test (2026-12-11)** : `CombatDirector` (intensité
> snapshotée suivant l'alerte et la cohue, +/- 1 attaquant autorisé) branché dans
> le tick. Niveaux Tiled locaux créés pour tester à la main : `stealth.tmx`,
> `gauntlet.tmx`, `boss_arena.tmx` (en plus de `boss.tmx`), tous découverts par le
> level select en debug et validés par `tools/check_levels.py`.
>
> **Profondeur IA (2026-12-11)** : couche de décision utility (`src/simulation/ai/`)
> avec considérations/courbes, hystérésis, délai de réaction et engagement ;
> réaction à l'état du joueur (respecter une attaque, punir un recovery) ;
> sélection de point d'engagement sur un anneau scoré ; revendication exclusive
> du flanqueur ; attente active (pas de figement) ; et `think_weights` par type
> dans `enemies.json`. Restent : barks textuels, inspecteur IA en debug, et un
> directeur de combat.
>
> **Regard incliné (2026-12-11)** : `gaze_pitch` (scalaire snapshoté, ±30°,
> vitesse de rotation bornée) oriente la vue vers le stimulus ou la LKP, sans
> toucher au `facing_right` du combat ni à l'attaque. Le cône de debug s'incline
> avec lui. Corrige l'angle mort vertical des plateformes.
>
> **Level select en debug (2026-12-11)** : en `DEBUG=1`, le `LevelManager`
> découvre tous les `.tmx` de `assets/data/levels` (ids après le plus grand
> existant), le menu et l'écran de victoire exposent la liste, toutes les
> entrées sont débloquées et la progression sauvegardée n'est pas écrasée.
> Hors debug, l'entrée est masquée. L'arène de boss est donc jouable en debug.
>
> **Niveau boss d'essai (2026-12-11)** : `assets/data/levels/boss.tmx` (local,
> ignoré par Git) -- monde plat 40x15, deux `hide_zone`, une `boss_zone` avec le
> `warden`, drapeau derrière. Le code lit les zones (`zones_named`), le builder
> les ignore sans avertir, la sortie reste verrouillée tant que le boss de
> l'arène vit, et `tools/check_levels.py` valide le vocabulaire des objets
> (`level_check.py`). L'arène n'a pas encore de verrou caméra ni de séquence
> d'entrée.
>
> **Infiltration (2026-12-11)** : les six chantiers validés sont livrés --
> dissimulation dans des `hide_zone` (partielle), readout de visibilité au HUD,
> anneaux de son, échelle d'alerte MGS avec paliers `?/??/???/!` (le `!!!` par
> attaque est supprimé), prise silencieuse dans le dos et caillou de
> distraction (touche debug `N`). Restent à faire : le contenu de niveau
> (zones de cache, patrouilles) et une vraie touche de lancer du caillou.
>
> **Alerte de zone (2026-12-11)** : `AlertBoard` partagée et snapshotée, armée
> quand un garde voit, relâchée lentement, qui accélère la poursuite.
>
> **Intérêts du monde (2026-12-11)** : `InterestBoard` bornée et snapshotée
> (cadavres, à étendre), consommée par la perception comme stimuli visibles ;
> les gardes vont enquêter sur un intérêt, pas sur un simple bruit de pas.
>
> **Côtés d'engagement (2026-12-11)** : les attaquants se répartissent de part
> et d'autre du joueur par rang déterministe (aucune table de claims à
> snapshoter).
>
> **Utility généralisée (2026-12-11)** : le choix d'attaque de tous les
> ennemis est scoré (portée, ajustement, poids, anti-répétition), sans tirage
> aléatoire ; `remember_move` vaut pour tous les types.
>
> **Bruits d'action (2026-12-11)** : pas d'intensité proportionnelle à la
> vitesse, bruit de dash et de saut, émis par un unique `Entity.announce()`.
>
> **Marques d'intention (2026-12-11)** : elles ne sont plus permanentes. Un
> changement de phase pousse `?`/`!`/`!!`/`!!!` pendant 0,5 s avec un dépassement
> d'échelle puis une disparition ; la marque dérive vers le haut. Quatre paliers :
> doute, alerte sans contact, alerte avec cible en vue, attaque effective.
> Timer dans `RenderHints` (hors snapshot), écrit par `pop_mark()` depuis la
> perception et depuis l'état d'attaque. Pas de fond : le glyphe contouré seul,
> mis à l'échelle par pas de 0,1 depuis des surfaces mises en cache.
>
> **Marques d'intention (2026-12-10)** : `?`/`??`/`!`/`!!` toujours affichés
> au-dessus de la barre de vie ennemie (police pixelisée, cache de texte),
> lisibles par le joueur et non seulement en debug.
>
> **Écarts clos (2026-12-10)** : boss livré (type `warden`, bannière de vie,
> spawn debug `O`, annonce de phase par flash) ; ouïe hors écran atténuée ;
> slots de recherche exclusifs par rang déterministe ; riposte sur la vraie
> position de l'attaquant (`source_center_x` mémorisé) ; cône « cercueil » ;
> ambuscade qui lit l'orientation du joueur ; aura de support typée (soin +
> impulsion de vitesse). Restent volontairement ouverts, avec leur raison :
> **arène et entrée de boss** (nécessitent une scène de niveau et des assets) ;
> **points d'échantillonnage selon posture** (la hitbox change déjà avec la
> posture, donc les points dérivent d'elle) ; **carte de croyance plus fine**
> (réglage `BELIEF_CELL_SIZE_PX`, coût mesuré) ; **LOD temporel** (la mesure
> donne 0,6 ms pour 12 gardes, inutile pour l'instant) ; **polygone de debug**
> (les rayons sont déjà lancés aux extrémités de murs).
>
> **Boss (2026-12-10)** : bloc `boss` optionnel dans `enemies.json` (phases
> strictement décroissantes, moveset par phase, télégraphe minimum validé au
> chargement, fenêtre de punition, invulnérabilité de transition). Côté runtime :
> `boss_phase` avancé par les seuils de PV, choix d'attaque par utility sans
> aléa (portée, ajustement, anti-répétition « jamais 3 fois »), vitesse par
> phase, fenêtre de punition après chaque attaque. Reste à faire : arène et
> séquence d'entrée de boss, contenu réel (niveau, art).
>
> **Percepts enrichis (2026-12-10)** : liste bornée de 3 stimuli typés (kind,
> position, priorité, force, âge) remplaçant le dernier bruit ; direction
> mémorisée avec la LKP ; alerte d'équipe plafonnée (jamais `visible`) ; riposte
> immédiate sur dégât ; un aperçu périphérique ou partiel ne peut plus confirmer
> une cible (seuil ALERT réservé à la vue focus non occluse). Digests recapturés
> avec preuve de cause unique (RESPAWN et RIDE inchangés).
>
> **Archétypes (2026-12-10)** : `role`, `preferred_range`, `aggression`,
> `retreat_health` et `behavior_flags` dans `enemies.json` ; distance préférée
> (kiter qui recule), plafonds d'attaque par rôle, états `AMBUSH` et `FLEE`, et
> soin de support. Voir `docs/plan/` et les tests `test_enemy_roles.py`.
>
> **Raffinement (2026-12-10)** : rayon de perte plus long que le rayon de vue,
> cône qui se resserre avec la distance, force pondérée par la fraction du corps
> exposée (tête/torse/pieds, détail à la demande), plafond `MAX_SEARCHERS` avec
> points de recherche décalés, readout de debug déplacé dans `RenderHints` (hors
> snapshot) et suppression du champ mort `Noise.duration_s`. Digests recapturés
> avec preuve de cause unique (RESPAWN inchangé).
>
> **Correctif de performance (2026-12-08)** : à 17 fps en mode debug, deux
> hotspots mesurés ont été corrigés. Le cône de debug (160 rayons × tous les
> murs, ~36 ms/ennemi/frame) teste désormais chaque rayon via un `BoxIndex`
> partagé et cache l'éventail tant que l'ennemi n'a pas bougé (~9 ms pire cas,
> proche de zéro sur un ennemi immobile). L'effacement de la carte de croyance
> (512 cellules × 400 murs, ~12 ms/tick/garde) teste chaque cellule contre les
> seuls murs traversés (~3 ms pire cas) et la diffusion est mise en lot
> (`BELIEF_INTERVAL_S`), l'accumulateur étant snapshotté. Le benchmark
> `perception_benchmark.py` mesure les trois chemins.
> **Portée** : remplacer la détection distance-only des ennemis par un système de
> perception complet (cône + occlusion, awareness graduée, mémoire/recherche,
> ouïe), avec un overlay de debug, un comportement global nouveau (aucune
> compatibilité ascendante) et un profil par type d'ennemi.
>
> Ce document est la source de vérité pour l'implémentation. Il consolide
> l'analyse du code existant, les recherches externes et trois audits
> (tests impactés, invariants rollback/tick, conventions et intégration).

---

## 1. Contexte : ce que fait le code aujourd'hui

### 1.1 Détection actuelle

- `src/simulation/entities/enemies/enemy.py:500-515` — `Enemy.can_see_player()`
  est un **test de distance euclidien** entre les centres :
  `Vector2(hitbox.center).distance_to(player.hitbox.center) < vision_range`.
  Aucun angle, aucune occlusion, aucune mémoire, aucun état intermédiaire.
- `src/simulation/states/enemy_states.py` — quatre appelants directs :
  - `:64-73` `EnemyTurnState.resume_state()` (retour CHASE/PATROL après pivot) ;
  - `:76-93` `EnemyIdleState.update()` ;
  - `:96-131` `EnemyPatrolState.update()` ;
  - `:138-206` `EnemyChaseState.update()` (perte de vue → IDLE en `:204-205`).
- `enemy.py:345-353` — `_pre_update()` **fait face au joueur** à chaque tick
  dès que l'ennemi est dans un état « libre » (`_FREE_STATES`, `:42-49`) et que
  le joueur existe. Un cône greffé tel quel pointerait donc toujours vers le
  joueur : cette ligne doit être conditionnée à l'awareness.
- `enemy.py:517-529` `is_player_in_range()`, `:531-546` `plan_move()`,
  `:555-569` `attack_slot_free()` : ce sont des **décisions**, pas de la
  perception. Elles restent inchangées.
- `enemy_states.py:303-306` `_sight_range()` réutilise `vision_range` pour les
  **sauts de fosse**. Le champ numérique doit donc survivre au retrait de la
  fonction de détection.

### 1.2 Ce qui existe déjà et sera réutilisé

- **Géométrie / collisions** : `SpatialHash` (`physics/spatial_hash.py:110-350`,
  cellules de 128 px, `QUERY_MARGIN_PX = 32`, `get_nearby` en `:248-285`),
  rempli une fois pour le niveau dans `level.py:190-223`. Les colliders
  statiques et mobiles y sont tous présents — c'est le broadphase naturel de
  la line-of-sight. `collider_box()` (`:44-55`) gère indifféremment `hitbox`
  et `rect`.
- **Sondes environnementales** : `entities/components/environment.py:31-111`
  (`is_at_ledge`, `find_landing_ahead`) montre le motif à suivre : composant
  sans état, délégué par l'entité, qui interroge `spatial_hash` et
  `collision_sprites`.
- **Données** : `EnemyConfig` (`entities/enemies/schema.py:22-85`, champ
  `vision_range` en `:42`), chargement strict (`data/enemies.py:108-195`),
  sérialisation (`:216-274`), fichier `data/gameplay/enemies.json` (5 types).
- **Tick** : `GameplayLoop` (`level/systems/gameplay_loop.py:153-288`) séquence
  les systèmes ; ordre documenté en `:209-235`, gate du hit-stop en `:241`,
  `world_delta = effective_delta * player.world_time_scale` en `:253-255`.
- **Rollback** : `EntitySnapshot` (`entities/entity.py:77-102`),
  `state_extras()` (`:1373-1388`), `Enemy.save_state/load_state`
  (`enemy.py:464-487`), `State.snapshot_fields`
  (`states/state_machine.py:73-81,101-108`), `SnapshotPort`
  (`shared/contracts.py:282-287`) et `Level.register_snapshot_provider`
  (`level.py:460-462`).
- **Overlay** : port `WorldOverlay` (`presentation/rendering/overlay.py:44-109`),
  `NullOverlay` (`:112-166`), `UIManager` (`ui_manager.py:523`),
  `WorldUI` (`world_ui.py:123`), appel du renderer (`renderer.py:358`).
- **Qualité** : 3906 tests collectés, mypy strict sur 258 fichiers, Ruff sur
  491 fichiers, couverture ≥ 90 % en CI, import-linter, exécution `DEBUG=1`.

### 1.3 Pourquoi changer

Le comportement actuel est binaire et omniscient : l'ennemi « sait » dès que le
joueur est à `vision_range`, même derrière un mur, même dans le dos. Il passe
instantanément de `PATROL` à `CHASE`, et de `CHASE` à `IDLE` dès que la distance
réaugmente — ce qui se lit comme une triche. La perception doit devenir une
**donnée produite par un système**, distincte des décisions prises par la
machine à états.

---

## 2. Objectifs et non-objectifs

### Objectifs

1. Cône de vision avec portée, angle et occlusion par les murs.
2. Awareness graduée (calme → suspect → alerte) avec montée, descente et
   hystérésis.
3. Mémoire de la dernière position connue et comportement de recherche.
4. Ouïe : bruits émis par des actions de gameplay, portée × intensité,
   atténuation par les murs.
5. Profils de perception distincts par type d'ennemi, dans `enemies.json`.
6. Overlay `DEBUG=1` dessinant cônes, dernière position connue et phase.
7. Déterminisme, rollback et gates de CI intégralement préservés.

### Non-objectifs

- Pas de machine à états nouvelle génération (behavior tree, utility AI, GOAP).
- Pas de champ de vision « parfait » pour l'affichage (polygones de visibilité
  avec ombres douces) : le debug utilise un éventail de rayons suffisant.
- Pas de propagation sonore par A* sur un maillage (approche *Mark of the
  Ninja*) : atténuation simple retenue.
- Pas de compatibilité ascendante : l'ancien comportement disparaît.
- Pas de nouveau stockage ECS dense (table SoA) : les composants existants sont
  des objets ordinaires attachés à l'entité.

---

## 3. Sources et inspirations

| Source | Apport retenu |
|---|---|
| [How to Catch a Ninja — NPC Awareness in a 2D Stealth Platformer (Game AI Pro, ch. 32)](http://www.gameaipro.com/GameAIPro/GameAIPro_Chapter32_How_to_Catch_a_Ninja_NPC_Awareness_in_a_2D_Stealth_Platformer.pdf) | Séparation vue/ouïe, *interest sources*, rayon de contact, cône + lumière + occlusion |
| [CryEngine — Sensory Models](https://www.cryengine.com/docs/static/engines/cryengine-3/categories/1638401/pages/1605672) | Liste de visibilité, liste de mémoire avec expiration, priorité du visible sur le mémorisé, raycasts distribués |
| [Estella — Perception](https://estellaengine.com/docs/gameplay/ai/perception/) et [source du plugin](https://github.com/esengine/estella/blob/944e4af02703271248546d2959c51a7cfef51a1d/sdk/src/ai/perception/PerceptionPlugin.ts) | `stepPerception` pure en `PreUpdate`, cible visible la plus proche, `Noise` avec loudness |
| [Game AI Kit — ai_perception](https://github.com/boscocp/game-ai-kit/blob/main/docs/techniques/ai_perception.md) | `VisionCone`, `Awareness` en phases, `TargetMemory`, « perception ≠ décision » |
| [Asago — Enemy Perception](https://asago.itch.io/enemy-perception) | 4 phases Unaware → Suspicious → Detected → Searching, vision périphérique, LKP |
| [Baltor — perception, hearing and memory](https://baltor.ai/gallery/perception-senses) | Cône + ouïe + mémoire comme composant séparé, signaux `target_spotted`/`target_lost` |
| [Xepsa — AI agents](https://xepsa.net/manual/book/procedural/ai-agents) | `lose_range` (rayon de perte), awareness graduée, stimuli vieillissants |
| [CycloneGames AIPerception](https://github.com/MaiKuraki/UnityStarter/blob/main/UnityStarter/Assets/ThirdParty/CycloneGames/CycloneGames.AIPerception/README.md) | Budget de raycasts par update, LOD, mémoire bornée par sensor |
| [2D FOV — legends2k](https://legends2k.github.io/2d-fov/design.html) | Optimisation par rayons sur les extrémités d'arêtes ; non retenue pour la décision, utile si on veut un rendu exact |

---

## 4. Décisions verrouillées

| # | Décision | Raison |
|---|---|---|
| D1 | **Supprimer entièrement `can_see_player()`** | mypy strict et les tests/fonts signaleront chaque appel oublié ; aucune ancienne sémantique ne peut survivre silencieusement |
| D2 | **Conserver le nom `vision_range`** | Il sert aussi aux sauts (`enemy_states.py:303-306`) ; évite une migration JSON inutile ; il devient la portée du cône |
| D3 | Comportement **global nouveau**, pas de défauts compatibles | Demande explicite ; les goldens et pins sont recapturés en conséquence |
| D4 | Cône + occlusion, awareness, mémoire/recherche, ouïe — **tout** dans le même changement | Évite deux systèmes coexistant et des tests qui passent sur le vieux comportement |
| D5 | Ouïe avec **atténuation simple** derrière les murs | Deterministe, bon marché, facile à régler ; le pathfinding sonore est reporté |
| D6 | **Profils par type** dans `enemies.json` | Goblin réactif, slime quasi-aveugle mais bonne ouïe, shell lent/champ étroit, tooth large/rapide |
| D7 | Overlay de debug **dès le départ** | Indispensable pour régler portée/angle et constater l'occlusion |
| D8 | Bruits dans une **file locale à la simulation**, pas sur le bus applicatif | `GameEvent` est une union fermée (`events.py:122-126`) ; les handlers du bus sont isolés et peuvent échouer sans casser le tick |
| D9 | **Aucun tirage dans `enemy.rng`** pour la perception | Ce flux alimente la garde (2 tirages, `enemy.py:369-370`) et le choix d'attaque (`:541`) ; un tirage de plus décale les digests |
| D10 | Perception stockée en **scalars dans `EntitySnapshot.extra`**, pas dans une table ECS | Motif `guard`/`counter` ; `_state_token` (`rollback.py:131-148`) ne hache que `repr()` des entités et des `parts` |
| D11 | Remplacement **atomique** en un seul lot de travail | Un état intermédiaire « ancien retiré / nouveau absent » casserait snapshots, digests et RNG sans filet |
| D12 | Profil explicite « aveugle et sourd » pour les fixtures | Remplace le hack `vision_range=0.0` utilisé par 5 modules headless et un outil |

---

## 5. Architecture proposée

### 5.1 Nouveau paquet `src/simulation/perception/`

Convention : `__init__.py` avec docstring, **aucun re-export**
(modèle `src/simulation/combat/__init__.py:1-12`) ; imports leaf par les
appelants ; tout typé (mypy strict, `explicit_package_bases = true`).

#### `geometry.py` — fonctions pures

```python
def in_cone(
    eye: tuple[float, float],
    facing: tuple[float, float],
    target: tuple[float, float],
    range_px: float,
    half_angle_rad: float,
    close_radius_px: float,
) -> bool: ...

def line_is_clear(
    a: tuple[float, float],
    b: tuple[float, float],
    colliders: Sequence[pygame.FRect],
) -> bool: ...
```

- `in_cone` : test de portée en comparant les **carrés** (pas de `sqrt`), puis
  produit scalaire normalisé `dot(target-eye, facing) >= cos(half_angle)`.
  `close_radius_px` court-circuite à 360° pour le contact très proche (motif
  *Mark of the Ninja*). Aucun `acos`.
- `line_is_clear` : interpolation paramétrique du segment `a→b` et test
  d'intersection segment/rectangle (slab clipping) contre les boxes fournies.
  Les boxes sont collectées via `spatial_hash.get_nearby(FRect englobant)` —
  attention à la marge de 32 px et aux murs fins. Exclure la propre hitbox de
  l'observateur et celle de la cible (comme Estella/CryEngine).
- Complexité visée : O(nb de cellules traversées) par requête ; aucun `random`.

#### `awareness.py`

```python
class Phase(StrEnum): UNAWARE = "unaware"; SUSPICIOUS = "suspicious"; ALERT = "alert"

@dataclass(frozen=True)
class AwarenessConfig:
    rise_per_s: float
    decay_per_s: float
    suspicious_at: float
    alert_at: float
    alert_exit_at: float        # hystérésis

def step(value: float, perceived: float, cfg: AwarenessConfig, dt: float) -> float: ...
def phase(value: float, cfg: AwarenessConfig, previous: Phase = Phase.UNAWARE) -> Phase: ...
```

`perceived` est une force dans [0, 1] : 1 en pleine vue dans le cône, valeur
réduite en vision périphérique, 0 sinon. Montée et descente proportionnelles à
`dt`, bornées à [0, 1]. Hystérésis : on entre en ALERT à `alert_at`, et on ne
sort d'ALERT que sous `alert_exit_at` (la phase précédente est passée à
`phase()`), pour éviter l'oscillation.

> **Implémenté (lot 1)** : la classe `Perception`, les constantes `Awareness` et
> `OCCLUDER_QUERY_MARGIN_PX` sont dans `src/simulation/settings.py` ; `Phase`,
> `AwarenessConfig`, `step()` et `phase()` sont dans `awareness.py`.

#### `model.py` — état perçu

```python
@dataclass
class PerceptionState:
    visible: bool = False
    awareness: float = 0.0
    phase: Phase = Phase.UNAWARE
    last_known_x: float = 0.0
    last_known_y: float = 0.0
    has_last_known: bool = False
    since_seen: float = -1.0
    heard_x: float = 0.0
    heard_y: float = 0.0
    heard_kind: str = ""
    heard_loudness: float = 0.0
    since_heard: float = -1.0
```

`step_perception(state, sight_result, noise, cfg, dt) -> PerceptionState` est
une fonction **pure** (motif `stepPerception` d'Estella) : testable avec un
monde factice, aucun accès à `random`, aucune horloge murale. `Noise` et
`SightResult` sont des dataclasses immutables du même module : la file de bruits
et l'état ont ainsi la même forme simple.

> **Implémenté (lot 1)** : `PerceptionState`, `Noise`, `SightResult` et
> `step_perception()` sont dans `model.py`.

#### `system.py` — système de tick

```python
class NoiseQueue:
    def emit(self, noise: Noise) -> None: ...
    def drain(self) -> tuple[Noise, ...]: ...
    def save_state(self) -> object: ...
    def load_state(self, state: object) -> None: ...

class PerceptionSystem:
    def process(
        self,
        dt: float,
        enemies: Iterable[Enemy],
        player: PlayerReference,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[QuerySprite],
    ) -> None: ...
```

- Une passe par tick, **avant** `PhysicsSystem`, sur la même roster que le
  reste de la boucle (`CombatLoop._fighters`, `gameplay_loop.py:95-114`).
- Cache local des boxes de colliders par tick (motif `EnvironmentScanner`).
- Budget de raycasts par tick configurable dans `settings.py`.
- La file de bruits est enregistrée comme `SnapshotPort`
  (`level.py:460-462`), avec purge des entrées des entités fauchées lors de
  `Level.load_state()` (`:565-573`). **Ne pas keyer par `entity_id`** :
  `IdFactory` (`id_factory.py:19-35`) n'est pas rewound.

### 5.2 Intégration dans `Enemy`

- `Enemy.perception: PerceptionState` initialisée depuis `config` dans
  `__init__` (`enemy.py:123-273`, là où `vision_range` est déjà copié en `:192`).
- `can_see_player()` **supprimé** ; les 4 appelants lisent `perception.visible`
  ou `phase`/`awareness`.
- `_pre_update()` (`:345-353`) : ne tourner vers le joueur que si
  `awareness >= ALERT` ou en réaction à un bruit récent. Conséquence acceptée :
  un tick de décalage entre « voir » et « tourner ».
- Snapshot : champs dans `Enemy.save_state()` via `snapshot.extra |= {...}`
  (`:464-475`) et lecture symétrique dans `load_state()` (`:477-487`) ; valeurs
  **scalaires** (floats, bools, enum en `.value`), jamais d'objet custom.
- Extension du *walker* `test_rollback_invariant.py:127-145` pour couvrir le
  composant, sinon ses champs ne sont jamais vérifiés.

### 5.3 Machine à états

- `src/shared/state_names.py:16-41` : ajouter `SUSPICIOUS` et `SEARCH` à
  `StateName` (sinon `test_state_names.py:12-18` et le garde-fou de la machine
  nulle échouent).
- `enemy_states.py` : nouveaux états avec `snapshot_fields` déclarés :
  - `EnemySuspiciousState` : tourner vers le stimulus, marquer une pause,
    laisser monter l'awareness ; retour PATROL si l'awareness retombe.
  - `EnemySearchState` : se déplacer vers la dernière position connue,
    regarder autour, abandonner après `search_duration` ; retour PATROL.
- Transitions :
  - PATROL + bruit ou aperçu périphérique → SUSPICIOUS ;
  - SUSPICIOUS + ALERT et cible visible → CHASE ;
  - SUSPICIOUS sans confirmation et awareness décroissante → PATROL ;
  - CHASE + cible perdue (après `lose_grace_s`) → SEARCH sur la LKP ;
  - SEARCH + revue → CHASE ; SEARCH + expiration → PATROL.
- `EnemyTurnState.resume_state()` (`:64-73`) doit pouvoir revenir vers
  SEARCH/SUSPICIOUS et être couvert par `test_turn_state.py:931-967`.
- `CHASE` continue d'utiliser `_sight_range()` (`:303-306`) avec
  `vision_range` conservé.

### 5.4 Ouïe

- Producteurs : début d'attaque, atterrissage, dash, garde bloquée. Émission
  dans une file locale, consommée **au tick suivant** pour ne pas dépendre de
  l'ordre des systèmes.
- Portée effective = `hearing_range × loudness`. Si le segment
  auditeur→source est bloqué, la portée est multipliée par
  `Awareness.WALL_ATTENUATION` (0 < facteur < 1) au lieu d'être nulle.
- L'awareness reçoit une force réduite d'un bruit entendu, ce qui fait passer
  l'ennemi en SUSPICIOUS sans lui donner la position exacte du joueur.

### 5.5 Profils de données

Nouveaux champs de `EnemyConfig` (`schema.py:22-85`), **tous avec défauts**
(9 constructions directes dans les tests) :

| Champ | Type | Rôle |
|---|---|---|
| `vision_range` | float | existant — portée du cône |
| `vision_fov_deg` | float | ouverture totale du cône |
| `vision_close_radius` | float | détection à 360° au contact |
| `vision_occluded` | bool | le mur bloque-t-il la vue ? |
| `hearing_range` | float | portée de base pour un bruit de loudness 1 |
| `awareness_rise` | float | montée par seconde |
| `awareness_decay` | float | descente par seconde |
| `search_duration` | float | durée de la recherche sur LKP |

Valeurs **absentes** du dataclass : le profil « aveugle et sourd » est une
**configuration de test** explicite (`vision_range=0`, `hearing_range=0`,
`vision_fov_deg=0`) portée par les fixtures, pas un champ booléen spécial.

Archétypes indicatifs (`data/gameplay/enemies.json`) :

| Type | Cône | Portée | Ouïe | Réaction |
|---|---|---|---|---|
| goblin | ~110° | 300 | moyenne | rapide |
| slime | ~360° (vision pauvre) | 250 | bonne | lente, réagit surtout au bruit |
| shell | ~70° | 280 | faible | lente, tank |
| tooth | ~140° | 360 | moyenne | très rapide |
| dummy | inerte (`has_ai=false`) | 0 | 0 | aucune |

### 5.6 Ordre du tick

`GameplayLoop.update()` (`gameplay_loop.py:209-288`) devient :

```
spawner → hit-stop → sweep origins → [PERCEPTION] → platforms → hazards
→ physics → feedback → shots → combat+separation → projectiles → damage
→ deaths → respawn → progression → camera → notifications → tick counter
```

- Stage inséré **dans** `if effective_delta > 0.0` (`:241`) : un tick gelé ne
  fait pas progresser la perception (tests *still picture*).
- Horloge : `world_delta` (`:253-255`), pas `effective_delta`, pour rester
  synchrone avec les ennemis pendant la fury/le ralentissement.
- Jamais de lecture hardware dans la perception : utiliser le snapshot
  `held_keys` (`:197-199,244`) ou `InputState` du `LevelSnapshot`.
- `GameplayLoop.__init__` (`:161-199`) : nouveau paramètre keyword-only avec
  système neutre optionnel (les 4 constructeurs directs ne doivent pas casser).
- `Level.__init__` (`:225-288`) : assemblage et injection.

### 5.7 Overlay de debug

- Nouvelle couche, par exemple `cones`, dans
  `presentation/ui/world_overlay/metrics.py:169-170` (`OVERLAY_LAYERS`).
- Dessin : éventail de rayons dans le cône, clippé par `line_is_clear` ;
  anneau de dernière position connue qui s'estompe ; barre/couleur de phase
  sur la carte d'identité.
- Nouvelle touche : **F12** (F1–F5 = couches, F6–F11 déjà prises) + entrée
  dans `_KEY_PURPOSE` (`gameplay_scene.py:274-303`) + ligne dans
  `ui_manager.py:321-355`.
- Nouvelles dimensions dans `metrics.py:27-81` et `EXPECTED` du test :
  elles doivent **scaler linéairement** avec la densité
  (`test_world_overlay_metrics.py:110-126`).
- Gate `WorldUI.draw_debug_overlays` (`:138`) et seed `layers` (`:78`).
- Port : si une méthode est ajoutée à `WorldOverlay`, la mettre aussi dans
  `NullOverlay` (`rendering/overlay.py:112-166`) et dans le Null de
  `shared/contracts.py:106-119` (contrôle `test_layer_boundaries.py:90-98`).
- **Ne pas** enregistrer les cônes dans `AnnotationSink`, sinon les goldens
  de placement de labels bougent (`test_world_overlay_golden.py:51-79,272-333`).
- Aucun import `src.presentation` depuis `src/simulation` :
  `test_headless_and_ports.py:25-54` vérifie l'absence de modules UI dans un
  tick headless.

---

## 6. Plan d'exécution en 7 lots

Chaque lot est destiné à être commité séparément, **dans l'ordre**, avec ses
tests. Le lot 2 précède le lot 3 : on sécurise le rollback avant de brancher
le comportement.

### Lot 0 — Garde-fous et décisions écrites

- [ ] Ce document est relu et validé ; les décisions D1–D12 sont actées.
- [ ] Note `docs/audit/` enregistrant le retrait de l'ancien détecteur et la
      règle de recapture avec preuve de cause unique
      (`test_simulation_golden.py:175-247`).
- [ ] Profil « aveugle et sourd » défini pour les fixtures.

### Lot 1 — Noyau pur de perception

- [ ] `src/simulation/perception/__init__.py` (docstring, pas de re-export).
- [ ] `geometry.py`, `awareness.py`, `model.py`, `system.py`.
- [ ] Constantes dans `settings.py` (`AI`/classes dédiées), aucun literal
      gameplay dans les modules.
- [ ] Tests unitaires : limites du cône, bord de portée, mur fin, exclusion
      de soi/cible, montée/descente/hystérésis, expiration LKP, atténuation,
      déterminisme, budget de raycasts.
- [ ] Gates : `ruff check`, `ruff format --check`, `mypy src`.

### Lot 2 — État, rollback et suppression de l'ancien système

- [ ] `StateName` enrichi ; nouveaux états avec `snapshot_fields`.
- [ ] `Enemy.perception` sérialisé dans `extra` et relu ; `|=` jamais de
      remplacement ; walker de rollback étendu.
- [ ] Aucun RNG partagé ; si RNG séparé, `getstate()` visible du token.
- [ ] `can_see_player()` supprimé ; 4 appelants migrés.
- [ ] `_pre_update()` conditionné à l'awareness.
- [ ] Stubs mis à jour : `test_enemy_jump.py:50`, `test_ledge.py:174,245`.
- [ ] Tests : `test_rollback_invariant.py`, `test_rollback_e2e.py`,
      `test_rollback_snapshots.py`, `test_state_names.py`,
      `test_null_state_machine*.py`, `test_turn_state.py`.
- [ ] **Tous les tests de rollback passent avant de passer au lot 3.**

### Lot 3 — Étage du tick

- [ ] `PerceptionSystem` + variante neutre, paramètre optionnel de
      `GameplayLoop`.
- [ ] Insertion dans le gate `effective_delta > 0`, `world_delta`, avant
      `PhysicsSystem`.
- [ ] Table d'ordre du docstring et liste exacte de `test_gameplay_loop.py:218-235`.
- [ ] 4 constructeurs directs mis à jour
      (`test_gameplay_loop.py:185,241,268`, `test_simulation_and_config.py:76`).
- [ ] `Level` assemblage et enregistrement de la file de bruits comme
      `SnapshotPort`.
- [ ] Tests : `test_gameplay_loop.py`, `test_tick_sequences.py`,
      `test_press_during_freeze.py`, `test_halted_scene_is_a_still_picture.py`,
      `test_death_is_a_still_picture.py`, `test_interpolation.py`,
      `test_uncovered_seams.py`, `test_simulation_and_config.py`.

### Lot 4 — Données et profils

- [ ] Champs `EnemyConfig` avec défauts (`schema.py:22-85`).
- [ ] Lecture stricte (`data/enemies.py:130-195`) et sérialisation
      (`:216-274`).
- [ ] `data/gameplay/enemies.json` : 5 types, profils archétypaux.
- [ ] Copie des champs sur `Enemy` (`enemy.py:183-254`).
- [ ] Tests : `test_gameplay_data.py:248-395,464-488,774-810`,
      `test_data_type_validation.py:57-74`, `test_factory_pattern.py:125-154`,
      `test_shipped_enemies.py`.
- [ ] Piège à éviter : `test_gameplay_data.py:464-488` utilise le typo
      intentionnel `attack_ranges` — ne pas nommer un champ ainsi.

### Lot 5 — Ouïe et bruits

- [ ] `NoiseQueue` déterministe, `SnapshotPort`, purge sur reaping.
- [ ] Producteurs : attaques, atterrissages, dashes, gardes bloquées.
- [ ] Atténuation par les murs, consommation au tick suivant.
- [ ] Tests : bruit entendu/attenué/non entendu, pas de fuite après rollback,
      pas de consommation de `enemy.rng`.

### Lot 6 — Overlay de debug

- [ ] Couche `cones`, métriques + `EXPECTED`, seed/gate `WorldUI`.
- [ ] Touche F12, `_KEY_PURPOSE`, chaîne DEBUG KEYS.
- [ ] Deux implémentations nulles du port.
- [ ] Tests : `test_world_overlay_metrics.py`, `test_debug_ui_style.py:52-67`,
      `test_debug_overlay.py:749-806`, `test_world_overlay_geo.py:504-521`,
      `test_layer_boundaries.py:90-98`.
- [ ] Vérification `DEBUG=1 pytest -q`.

### Lot 7 — Recapture, benchmarks et documentation

- [ ] Recapture des 3 digests (`test_simulation_golden.py:248-250`) avec
      preuve de cause unique et commentaire daté.
- [ ] Re-caractérisation des pins (`test_benchmark_reference.py:38-81`) avec
      raison documentée.
- [ ] Vérification de `hit_outcomes.json` (recapture seulement si changement
      réel, `test_hit_outcome_matrix.py:15-17`).
- [ ] README : nombre de tests (`:7,63`), paire de couverture cohérente.
- [ ] Docs : `docs/reference/repository-layout.md`, `docs/guides/development.md`,
      `docs/product/gameplay-data.md`, `docs/guides/debugging.md`,
      `docs/guides/testing.md`, `docs/README.md`.
- [ ] Benchmark de perception + `test_benchmarks_runnable.py`.
- [ ] Gates complets (§11).

---

## 7. Audit des risques — tests impactés (audit 1)

### P0 — échec quasi certain

| Risque | Référence |
|---|---|
| `StateName` non enrichi | `src/shared/state_names.py:16-41`, `tests/unit/test_state_names.py:12-18,27-34`, `tests/unit/test_reaction_status.py:27-30` |
| 3 digests de simulation | `tests/headless/test_simulation_golden.py:248-250,253-265` ; procédure `:175-247` ; seed `:94-100` |
| `vision_range=0` comme interrupteur | `tests/headless/test_combat_loop.py:46` (+ ~20 usages), `test_charge_and_buttons.py:19`, `test_shots_and_charges.py:34`, `test_press_during_freeze.py:70`, `test_feel_latency.py:132,141`, `tools/capture_debug_overlay.py:41` |
| Garde-fou d'engagement | `tests/headless/test_entity_grid_integration.py:46,61-74,116-148` (« no chase happened ») |
| Engagement immédiat supposé | `tests/headless/test_combat_dynamism.py:318-359`, `tests/unit/test_enemy_jump.py:172-196,249-301` |
| Rollback exhaustif | `tests/headless/test_rollback_invariant.py:118-154,204-229`, `test_rollback_e2e.py:49-60` |
| Pins de benchmarks | `tests/unit/test_benchmark_reference.py:38-81`, `tests/benchmarks/combat_feel.py:86-139,234-296` |

### P1 — à vérifier / mettre à jour

| Risque | Référence |
|---|---|
| Golden des coups | `tests/golden/hit_outcomes.json`, `tests/unit/test_hit_outcome_matrix.py:41,206-255,270-308,311-327` |
| Round-trip config | `tests/unit/test_gameplay_data.py:248-394,464-488,774-810`, `test_data_type_validation.py:21,57-74` |
| Factory | `tests/unit/test_factory_pattern.py:125-154` |
| État initial/reset = idle | `tests/unit/test_reset_position.py:153-175` |
| Pivot | `tests/unit/test_turn_state.py:857-872,874-892,931-967,1000-1019` |
| Patrol/ledge/reverse | `tests/unit/test_ledge.py:162-333`, `test_enemy_reverse.py:42-62` |
| Pas / FX | `tests/unit/test_juice_effects.py:971-996`, `test_fx_invariants.py:408-462`, `src/simulation/fx_tuning.py:369,396` |
| Facing manuel | `tests/headless/test_shots_and_charges.py:115-129`, `test_combat_loop.py:622-657`, `test_debug_overlay.py:411` |
| Contenu shipé | `tests/unit/test_shipped_enemies.py:49-82`, `test_level_orchestration.py:15-48,97-103`, `test_single_source.py:3-15` |

### P2 — probablement stables

`tests/golden/*-*.png` (menus, `test_menu_goldens.py:29-30,42-60`),
`tests/unit/test_sim_is_display_independent.py:60-100`, `test_tick_sequences.py:63-93,115-180`,
`tests/headless/test_feel_latency.py` hors fixtures `vision_range=0`.

---

## 8. Audit des risques — rollback et tick (audit 2)

### 8.1 Ce que capture le snapshot

- `Level.save_state()` (`level.py:464-524`) itère **`groups.fighters`** (`:473`) :
  un fighter non enregistré via `SpriteGroups.add_fighter` est invisible au
  rollback. Entity grid et camera sont dérivés (`:467-470`) ; `render_hints`
  sont presentation-only (`entity.py:404-410`).
- `EntitySnapshot` (`entity.py:77-102`) : hitbox, velocity, on_surface,
  facing, move_axis, **`rng_state`**, vitals/combat/state-machine, `groups`,
  `extra`.
- `state_extras()` (`:1373-1388`) est le hook officiel pour les scalars de
  l'entité. `Enemy` étend `extra` avec `|=` (`:464-475`) — jamais de
  remplacement (piège déjà documenté pour `Player`, `player.py:650-655`).
- `State.snapshot_fields` (`state_machine.py:73-81`) est le **schema déclaré**
  : un champ non déclaré est silencieusement absent du rewind (`:101-108`).
- `StateMachine.load_state` est une **teleport** (`:229-250`) : pas de
  `enter()`/`exit()` rejoués ; un état absent de `state_attrs` est ignoré.
- `RollbackSystem` = 8 frames (`rollback.py:48-52`, `settings.py:794-804`).
- `_state_token` (`rollback.py:131-148`) hache `repr()` des entités et des
  `parts` : **tout état perceptif doit apparaître dans l'un ou l'autre**.

### 8.2 RNG

Sites de consommation de `enemy.rng` :
1. direction de patrol initiale (1 tirage, `enemy.py:209-215`, seulement si
   `config.reverse is None`) ;
2. garde `_tick_guard` (2 tirages, `:369-370`, à chaque tick libre) ;
3. `plan_move` (1 tirage si > 1 move, `:541`), appelé depuis `CHASE.enter`
   (`enemy_states.py:153-158`) et `_tick_counter` (`enemy.py:432-457`).

Conséquence : un tirage supplémentaire dans la perception décale la garde et
les attaques **dès le premier tick**, ce que fingerprintent les digests et le
golden des coups. Si un RNG séparé est nécessaire : le capturer en `getstate()`
dans `extra`/`parts` et l'ajouter au walker de rollback
(`test_rollback_invariant.py:153`).

### 8.3 Roster

Quatre façons de parcourir les fighters existent ; la perception doit
utiliser la même que le reste de la boucle :
- `CombatLoop._fighters()` — union des lignes denses et des sprites non
  enregistrés (`gameplay_loop.py:95-114`) ;
- `Level.save_state()` — `groups.fighters` (`level.py:473`) ;
- `PhysicsSystem` — `movement_table.iter_entities()` si disponible
  (`physics_system.py:44-50`) ;
- les fixtures de test qui ajoutent directement dans `entity_sprites`.

Une quatrième roster silencieuse sauterait ces fixtures.

### 8.4 Pas de table ECS dense

Les tables sont des *component stores*, pas un ECS obligatoire
(`docs/ARCHITECTURE.md:142-145`, `ecs/table.py:23-81`). Ajouter une table
impliquerait `SpriteGroups`, `Level.__init__`, `add_fighter`, `bind_*`,
`kill()`, `_restore_entity` et le snapshot — sans bénéfice mesuré ici.
`ReactionComponent`, `EnvironmentScanner`, `AnimationPublisher`, `DoomTracker`
sont des objets ordinaires (`entity.py:294-301`) : suivre ce modèle.

---

## 9. Audit des risques — conventions et intégration (audit 3)

### 9.1 Gates CI

| Gate | Référence |
|---|---|
| Ruff lint + format | `.github/workflows/build.yml:41-44`, `pyproject.toml:23-44` (line-length 100, `C901` max 10) |
| mypy strict | `build.yml:45-46`, `pyproject.toml:46-58` (aucun override par module, `tests/` exclu) |
| import-linter | `build.yml:47-48`, `pyproject.toml:60-99` ; contrat clé `:95-99` : simulation ne dépend pas de presentation |
| couverture ≥ 90 % | `build.yml:49-50` |
| `DEBUG=1` re-run | `build.yml:51-54` |
| README claims | `tests/unit/test_readme_claims.py:25-41,48-57,65-87` |
| benchmarks smoke | `tests/unit/test_benchmarks_runnable.py:37-93` |

Marges C901 mesurées : `read_enemy_config=6`, `_read_moves=8`,
`Enemy.__init__=7`, `_tick_counter=8`, `WorldUI.draw_debug_overlays=9`,
`GeoLayer.draw_hurtbox_zones=9`. **Aucun `noqa: C901` dans `src`** : extraire
des helpers plutôt que d'empiler des branches.

### 9.2 Couches et fakes

- Nouveau paquet **nested** sous `src/simulation/` : aucun changement à
  `test_no_legacy_packages.py:11-31` ni aux contrats import-linter. Ne pas créer
  `src/perception/` à la racine (non détecté par le test, mais illégal).
- `test_layer_boundaries.py:17-25,58-81` (AST) et
  `test_headless_and_ports.py:25-54` (subprocess, aucun `src.presentation*`
  dans `sys.modules`) : aucun import UI depuis la simulation, **même pour typer**.
- `test_source_conventions.py:28-43` : les protocoles ne sont pas
  `runtime_checkable`.
- `tests/fakes.py` (`BodyStub` `:128-194`, `FighterSprite` `:100-126`) et
  `test_fakes.py:19-52` : si la perception lit de nouveaux champs sur les
  fighters, les ajouter aux stubs en partant de la vraie forme de l'entité.
- Null-objects existants : `null_combat.py:26-50`, `null_state_machine.py:12`,
  `rendering/overlay.py:112-166`, `shared/contracts.py:54-119,225-280,345-405`.

### 9.3 Bus d'événements (si bruits sur le bus — option écartée)

`GameEvent` est une union fermée (`events.py:122-126`) ; `emit` refuse un type
non enregistré (`:244-245`) ; `test_event_bus.py:258-278` énumère
explicitement tous les événements. Un `UiEffect` supplémentaire imposerait
`audio.py:105-112` et `test_audio.py:38-60`. D'où le choix D8 (file locale).

### 9.4 Overlay — listes exactes à mettre à jour

- `OVERLAY_LAYERS` (`world_overlay/metrics.py:169-170`) et
  `test_world_overlay_metrics.py:137-138` (égalité exacte).
- `__all__` de `metrics.py:27-81` et `EXPECTED` du test (`:19-92`).
- `WorldOverlayMetrics` : chaque attribut public scale linéairement (`:110-126`).
- `WorldUI.layers` seed (`:78`), `toggle` (`:116-121`), gate (`:138`) ;
  `test_world_overlay_geo.py:504-521`.
- `gameplay_scene.py:28-35` (`_OVERLAY_TOGGLES`), `:37-53`, `:274-303`
  (`_KEY_PURPOSE`) ; `ui_manager.py:321-355` ; `test_debug_ui_style.py:52-67` ;
  `test_debug_overlay.py:749-806`.
- Deux Nulls du port : `rendering/overlay.py:112-166` et
  `shared/contracts.py:106-119` ; `test_layer_boundaries.py:90-98`.
- `world_overlay/__init__.py:8-16` : lister le nouveau module.
- Couleurs : `shared/colors.py:56-80` (source unique).
- `tools/capture_debug_overlay.py:33-54` : optionnel.

### 9.5 Documentation à mettre à jour

| Fichier | Raison |
|---|---|
| `README.md:7,8,63` | compte de tests (testé), paire de couverture |
| `docs/reference/repository-layout.md:5-47` | arborescence (déjà périmée : noms legacy) |
| `docs/guides/development.md:9-15` | carte des modules |
| `docs/product/gameplay-data.md:17-29` | nouveaux champs `enemies.json` |
| `docs/guides/debugging.md:36-69` | touche F12, légende cônes/LKP |
| `docs/guides/testing.md:11-17,27-30,41-47,57-61` | baselines et gates |
| `docs/README.md:15,32` | index |
| `docs/guides/benchmarks.md:8-26` | si nouveau benchmark |

---

## 10. Les dix pièges silencieux

Cocher chacun explicitement avant de considérer le travail terminé :

1. **`_state_token`** (`rollback.py:131-148`) : perception dans `extra`/`parts`,
   sinon deux ticks différents sont aliasés et le rewind est faux sans erreur.
2. **RNG** : zéro tirage dans `enemy.rng` (`:369-370`, `:541`) depuis la
   perception.
3. **Lecteur de config** : `reject_unknown` (`data/enemies.py:116`) accepte le
   champ automatiquement, mais le lecteur (`:130-195`) doit lire la valeur ;
   le sérialiseur (`:216-274`) doit l'écrire.
4. **`StateName`** : `SUSPICIOUS`/`SEARCH` dans `state_names.py:16-41`.
5. **`snapshot_fields`** : déclarer tout scalaire d'état, sinon perte au rewind.
6. **Gate du tick** : stage dans `effective_delta > 0` et avec `world_delta`
   (`gameplay_loop.py:241,253-255`).
7. **Gate overlay** : couche dans `WorldUI.draw_debug_overlays` (`:138`),
   sinon jamais dessinée.
8. **Port** : toute nouvelle méthode de `WorldOverlay` doit exister dans les
   deux implémentations nulles.
9. **FX** : nouveaux états → `DEFAULT_TIER` (`fx_tuning.py:369,396`).
10. **`IdFactory`** non rewound (`id_factory.py:19-35`) : ne pas keyer les
    bruits par `entity_id`.

---

## 11. Procédures de recapture et commandes

### Digests de simulation

`tests/headless/test_simulation_golden.py:248-250` (PHYSICS/RIDE/RESPAWN).
Règle explicite en `:11-12` : **si un digest change après un changement
gameplay intentionnel, le re-capturer — jamais assouplir le scénario**. La
procédure historique (`:175-247`) exige :
- identifier la **cause unique** du changement ;
- prouver la sole cause en révertant temporairement uniquement ce facteur et
  en vérifiant que les anciens digests reviennent bit pour bit ;
- documenter la cause, la date et les digests touchés dans le commentaire.

### Golden des coups

`UPDATE_GOLDENS=1 uv run pytest tests/unit/test_hit_outcome_matrix.py`
(`test_hit_outcome_matrix.py:15-17`). Ne recapturer que si une règle a
réellement changé.

### Benchmarks

`tests/unit/test_benchmark_reference.py:38-81` : valeurs de caractérisation,
pas des lois (`:8-11`). Re-caractériser avec raison documentée. Conserver les
clés stdout `kill_s` et `enemy_warning_ms` (`test_benchmarks_runnable.py:72-76`).

### Gates complets

```bash
uv run ruff check src tests main.py tools
uv run ruff format --check src tests main.py tools
uv run mypy src main.py tools
uv run lint-imports
uv run pytest --cov=src --cov-fail-under=90
DEBUG=1 uv run pytest -q
```

Baseline au 2026-12-01 : 3906 tests collectés, 92 % instruction / 84 % branch,
258 fichiers source mypy-strict, 491 fichiers Ruff propres.

---

## 12. Définition de « terminé »

- [ ] `can_see_player()` n'existe plus dans le code.
- [ ] Les 4 anciens appelants utilisent la perception ; les stubs sont à jour.
- [ ] Aucun appel à `enemy.rng` depuis le système de perception.
- [ ] Awareness/LKP/bruits sont restaurés bit pour bit après rollback.
- [ ] Les ennemis ne voient pas à travers les murs ; l'overlay le montre.
- [ ] Un ennemi qui perd la cible va à la dernière position connue puis
      abandonne.
- [ ] Un bruit fait passer un ennemi en suspicion.
- [ ] Les profils des 4 types diffèrent dans `enemies.json` et sont testés.
- [ ] Les 3 digests et les pins de benchmarks ont été recapturés avec preuve
      de cause unique.
- [ ] Le compte de tests du README est exact.
- [ ] Tous les gates du §11 passent, y compris `DEBUG=1`.
- [ ] La documentation du §9.5 est à jour.

---

## 13. Journal des décisions

| Date | Décision | Raison |
|---|---|---|
| 2026-12-01 | Tout le système de perception retenu (cône, awareness, mémoire, ouïe) | Demande initiale |
| 2026-12-01 | Changement global, sans compatibilité ascendante | Demande explicite |
| 2026-12-01 | Overlay de debug dès le départ | Réglage des valeurs et visualisation de l'occlusion |
| 2026-12-01 | Ouïe avec atténuation simple par les murs | Simplicité, déterminisme |
| 2026-12-01 | Profils distincts par type d'ennemi | Différenciation gameplay |
| 2026-12-01 | `can_see_player()` supprimé, `vision_range` conservé | Forcer la migration des appelants ; garder `_sight_range` |
| 2026-12-01 | Ancien système retiré avant implémentation, remplacement atomique | Éviter deux sources de vérité et un état intermédiaire non testable |
