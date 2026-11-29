# Architecture cible proposée — Knightrock

> **Statut : proposition.** Ce document décrit l'organisation que le projet
> devrait adopter après un futur refactoring. Il ne prétend **pas** que cette
> architecture est déjà implémentée. L'état actuel et les écarts sont décrits
> dans [`ARCHITECTURE_AUDIT.md`](ARCHITECTURE_AUDIT.md), la roadmap dans
> [`REFACTORING_PLAN.md`](REFACTORING_PLAN.md).

## 1. Principes directeurs

1. **Préservation du comportement** : la structure change, pas le jeu.
2. **Évolutions progressives** : branch by abstraction, jamais de réécriture
   totale ; chaque étape reste verte aux oracles.
3. **Dépendances explicites** : injection par constructeur, aucun service locator
   implicite hors racine de composition.
4. **Frontières vérifiables** : chaque règle de dépendance est un contrat
   import-linter exécuté en CI.
5. **YAGNI** : pas d'ECS externe, pas de bus d'événements global pour la
   simulation, pas de couche d'abstraction sans constat correspondant.
6. **Simulation pure** : une tick est reproductible sans fenêtre, sans son et
   sans fichier.

## 2. Architecture actuelle (résumé)

```
main.py → Game (957 lignes) → SceneManager → scenes/*
              ├─ FrameClock + accumulateur (60 Hz fixe)
              ├─ Screen / Presentation
              ├─ InputDispatcher → EventRouter (état mutable)
              └─ Level (628 lignes) → GameplayLoop (15 stages)
```

Couches déjà séparées (`shared`, `platform`, `simulation`, `presentation`,
`application`) avec 4 contrats import-linter respectés. Fuites constatées :
`simulation → presentation` via import local (`feedback_system.py:122-128`),
`os.environ` lu à plusieurs endroits, deux rosters d'entités, PyTMX en trois
modules, pygame dans ~50 modules de simulation, `Game` et `Entity` God Objects.

## 3. Problèmes auxquels répond la cible

| Problème constaté | Réponse architecturale |
|---|---|
| A-010 `Game` God Object | Coordinateurs dédiés, contexte de scène en rôles étroits |
| A-001 transitions dans la frame | File de transitions à frontière de frame |
| A-011 environnement global | Un `RuntimeConfig` immuable injecté |
| B-015 `Entity` façade géante | Sous-facades derrière la surface publique inchangée |
| B-018 deux rosters | `MovementTable` comme roster unique |
| B-024/C-038 présentation dans la simulation | Ports `FxPort`, `AssetPort`, `InputState` obligatoires |
| C-028 rollback incomplet | Snapshot typé, complet et versionné |
| C-033 `HitResolver` feature envy | `DamageOutcome` + application par le système |
| D-045 deux frameworks UI | Infrastructure de cache commune |
| E-053 PyTMX éparpillé | `TmxAdapter` unique |
| E-059 assets absents en CI | Jumeaux programmatiques et gate de packaging |

## 4. Organisation cible des packages

```
src/
├── shared/          noyau : types, ports, événements, constantes, chemins
│   ├── contracts.py      AssetPort, FxPort, SnapshotPort, RendererPort
│   ├── events.py         bus synchrone (faits UI/audio uniquement)
│   ├── paths.py          resource_path / confined_resource_path
│   ├── input_actions.py  InputAction, InputState (snapshot par frame)
│   └── render_hints.py   données publiées par le tick, lues par le rendu
├── platform/        adaptateurs SDL/pygame (aucune dépendance vers simulation/presentation/application)
│   ├── assets.py         AssetLibrary avec LRU et frames en lecture seule
│   ├── audio.py          seul module touchant pygame.mixer
│   ├── input/            EventRouter, DeviceRegistry, bindings_codec, InputProvider
│   └── resource_coordinator.py
├── simulation/      règles de jeu ; aucune dépendance vers presentation/application
│   ├── level/            Level, GameplayLoop, TmxAdapter (seul import pytmx)
│   │   └── systems/      stages ordonnés, ports injectés
│   ├── entities/         façade Entity + sous-facades + components
│   ├── ecs/              magasins de composants denses (pas un ECS externe)
│   ├── combat/           frame data, HitResolver (pur), DamageOutcome
│   ├── physics/          protocoles, broadphase, collisions, intégration
│   ├── states/           state machines sans dépendance de rendu
│   ├── data/             lecteurs JSON stricts et writer atomique unique
│   └── rollback/         snapshots typés
├── presentation/    rendu, UI, FX, fenêtre ; lit la simulation sans l'écrire
│   ├── display/          fenêtre, cadrage, presentation, sdl_probe
│   ├── rendering/        renderer, camera, caches, adapters
│   ├── ui/               vues, caches partagés, world_overlay
│   └── fx/               particles, spawners, adapter
└── application/     racine de composition (seule couche autorisée à composer)
    ├── game.py           orchestration minimale
    ├── coordination/     LoopCoordinator, DisplayCoordinator,
    │                     InputCoordinator, SettingsCoordinator
    ├── scenes/           scènes avec enter/exit/resume
    └── ...               RuntimeConfig, save_game, fatal_screen
```

## 5. Frontières et dépendances autorisées

| De ↓ / Vers → | shared | platform | simulation | presentation | application |
|---|:--:|:--:|:--:|:--:|:--:|
| shared | ✓ | ✗ | ✗ | ✗ | ✗ |
| platform | ✓ | ✓ | ✗ | ✗ | ✗ |
| simulation | ✓ | ✗ | ✓ | **✗ (nouveau)** | ✗ |
| presentation | ✓ | ✓ | ✓ (lecture seule) | ✓ | ✗ |
| application | ✓ | ✓ | ✓ | ✓ | ✓ |

Contrats import-linter cibles (4 existants + 2 nouveaux) :

1. `src.shared` ne dépend d'aucune autre couche (existant).
2. `src.platform` ne dépend ni de `presentation` ni de `application` (existant).
3. `src.presentation` ne dépend pas de `application` (existant).
4. `src.simulation` ne dépend pas de `application` (existant).
5. **Nouveau** : `src.simulation` ne dépend pas de `src.presentation`.
6. **Nouveau (contrat de documentation)** : seule `src.application` compose
   plusieurs couches ; les autres couches n'importent pas deux couches sœurs.

Règles complémentaires :

- Aucun `pygame.display`, `pygame.event`, `pygame.mixer`, `pygame.image` ni
  `pygame.key.get_pressed()` dans `simulation`. Les types géométriques
  (`FRect`, `Vector2`) restent un vocabulaire partagé autorisé.
- Aucun chargement de ressource ni allocation de surface dans une boucle de tick.
- Aucune règle de jeu dans un renderer, une vue ou un panneau debug.
- PyTMX est importé uniquement dans `simulation/level/tmx_adapter.py`.
- Un singleton n'est utilisé qu'à la racine de composition ; ailleurs, injection.

## 6. Communication entre systèmes

- **Tick** : ordre explicite et unique dans `GameplayLoop.update()`. Aucun bus
  global ; les stages reçoivent les données dont ils ont besoin.
- **Fait d'interface** : bus synchrone existant (`shared/events.py`) pour
  navigation, confirmation, retour et feedback audio. Subscribers isolés.
- **Entrées** : `InputDispatcher` produit un `InputState` immuable par frame ;
  `SpawnSystem` le reçoit au lieu de lire le hardware (C-027).
- **Combat** : `HitResolver` calcule un `DamageOutcome` (données) ;
  `CombatSystem` applique les effets via les ports du fighter (C-033).
- **FX** : `FeedbackSystem` reçoit `FxPort` injecté ; plus d'import paresseux de
  `PresentationFx` (C-038).
- **Rendu** : `RenderHints` est publié par les systèmes du tick et consommé par
  la présentation ; exclu du rollback et des digests (doc à corriger, D-044).

## 7. Entités et magasins de composants

- `Entity` reste la façade publique : aucun appelant ne change. Les clusters de
  ~40 propriétés délégantes deviennent `Kinematics`, `Status`, `Geometry`.
- Les tables denses (`ecs/*`) sont des **magasins de composants**, pas un ECS
  : pas de requêtes ni d'archétypes ajoutés.
- `MovementTable` devient le roster unique ; les fixtures ajoutées directement
  au groupe pygame passent par `SpriteGroups.add_fighter`.
- `Vitals.bind()` et `bind_movement()` copient l'état vivant avant de libérer
  l'ancien slot (à investiguer, B-017).
- `ObjectPool.reset()` rend chaque instance inerte ; handles `(id, generation)`
  conservés et persistés dans le snapshot (B-020).
- `NullCombat` est généré depuis le protocole plutôt que dupliqué.

## 8. Physique et combat

- `CollisionLayer` et masques explicites remplacent les `getattr(one_way)`.
- La margin du spatial hash est dérivée du déplacement maximal autorisé ;
  les candidats surnuméraires sont des faux positifs sans danger.
- Position pré-intégration sauvegardée pour récupérer les cas `crushed`.
- `PairCooldown` partagé entre dégâts de contact et de danger, avec
  `can/record/tick/save/load`, afin que rollback et gameplay restent synchrones.
- La timeline de frame data (géométrie autoritaire) est séparée de la sélection
  du clip d'animation (présentation). Les deux restent dérivées de la même
  donnée, sans changer les valeurs livrées.
- `HitResolver` devient une fonction de calcul sans effets de bord.

## 9. Snapshot et rollback

- Snapshots typés et versionnés : `EntitySnapshot`, `PlayerSnapshot`,
  `CombatSnapshot`, `WorldSnapshot`, composés dans `extra` sans clés manuscrites.
- `SnapshotPort` implémenté par **tous** les producteurs d'état :
  `ContactDamageSystem`, `HazardDamageSystem`, `ContactSystem`, timers FX.
- Enregistrement uniquement quand l'état change (ou audit préalable de
  l'équivalence) ; lookup indexé par tick au lieu d'une recherche linéaire.
- Test d'invariant à 440 champs étendu aux nouveaux champs sans élargir
  `NOT_SNAPSHOTTED` pour masquer un oubli.

## 10. Tiled et PyTMX

`TmxAdapter` devient le seul point de contact avec PyTMX et expose :

```
load(path) -> TmxDocument
tile_layers() -> tuple<TileLayerData, ...>
object_layers() -> tuple<ObjectLayerData, ...]
tile_size() -> (int, int)
properties(layer_or_object) -> TypedProperties
flips(gid) -> (bool, bool)
```

- Le chargement, l'itération des layers, la lecture des gid, les propriétés
  personnalisées et les conversions de coordonnées y passent par l'adaptateur.
- La simulation ne reçoit que des dataclasses immuables et validées.
- Validation : `tilewidth == tileheight`, dimensions positives et bornées,
  noms de calques uniques, conversion via `properties.number()/flag()`,
  erreurs typées avec identification de l'objet fautif.
- Sécurité : refus d'entités XML, limite de taille de fichier, chaque ressource
  référencée résolue par `confined_resource_path`.

## 11. Ressources et gestion mémoire

- `AssetLibrary` injectée, caches `image`/`frames` bornés (LRU), `frames()`
  expose une séquence en lecture seule.
- Invalidation centralisée par `ResourceCoordinator` et `generation`.
- Aucun `pygame.image.load` dans une boucle ; absence de frameset dégradée en
  placeholder au lieu d'une exception en pleine frame.
- Caches de présentation déjà bornés conservés ; `_ZONE_FILLS` rejoint la
  même politique (16 entrées).
- `fblits` et réutilisation de buffers uniquement après mesure et vérification
  par checksum de monde.

## 12. Boucle, scènes et cycle de vie

- Une seule horloge : `FrameClock` injecté, y compris pour l'écran fatal.
- Transitions de scènes filettées et appliquées après la dernière tick de la
  frame courante (à investiguer : A-001).
- `Scene.enter/exit/resume` ; `resume()` appelé lors du `pop()`.
- `Game` garde la responsabilité de composition mais délègue à 4 coordinateurs.
- `Game.shutdown()` reste le point unique de libération des ressources.

## 13. Convention de migration

1. Ajouter le contrat d'import ; le faire passer **avant** de l'activer en gate.
2. Extraire une abstraction parallèle, migrer les lecteurs, puis retirer l'ancien
   chemin (branch by abstraction).
3. Un commit = un changement ; oracles exécutés à chaque commit.
4. Aucun golden recapturé sans preuve de cause unique et revert de contrôle.
5. Les ADR historiques ne sont pas réécrites : ajout d'une note datée.
