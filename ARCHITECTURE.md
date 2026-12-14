# Knightrock · architecture et ajout de contenu

Le point de départ est [le test d’extension](tests/unit/test_content_extensions.py). Il copie les quatre fichiers JSON dans un répertoire temporaire, charge un TMX avec PyTMX et joue un tick. Les noms `scout` et `quick_jab` ci-dessous appartiennent à ce test.

## D’une entrée à une image

```mermaid
flowchart LR
    Input[Clavier ou manette] --> App[Game et SceneManager]
    App --> Scene[GameplayScene]
    JSON[JSON de gameplay] --> Build[Construction du niveau]
    TMX[TMX et TSX] --> Adapter[TmxAdapter et LevelData] --> Build
    Scene --> Build --> Level
    Level --> Tick[GameplayLoop]
    Tick --> Hints[RenderHints]
    Hints --> Render[Présentation]
    App --> Render
```

- [Le démarrage](src/application/coordination/bootstrap.py) prépare les services de la partie. [La fabrique](src/application/level_factory.py) relie le niveau à la caméra, au rendu, aux effets et aux images. Un `Level` construit directement utilise des ports nuls par défaut.
- [La boucle](src/application/coordination/loop.py) traite les événements puis exécute au plus six ticks à 60 Hz par image. Une pression brève reste mémorisée jusqu’au tick qui la consomme. Les scènes mises à jour terminent leur travail avant le dessin, y compris si elles ont quitté la pile.
- [Le tick](src/simulation/level/systems/gameplay_loop.py) tient compte du gel d’impact. Quand le monde avance, il prépare les combattants, calcule la perception, déplace plateformes et entités puis résout les contacts, les dégâts et la progression. La caméra, les notifications et l’enregistrement de fin de tick restent actifs pendant le gel.
- [Les instantanés](src/simulation/level/world_snapshot.py) permettent de restaurer un monde. Pour reproduire une apparition, fournir `replay_seed` dès la construction, rejouer les mêmes entrées et comparer les états à chaque tick. [Le scénario d’escouade](tests/headless/test_squad_replay.py) illustre la méthode.

## Ajouter une attaque

1. Dans [attacks.json](data/gameplay/attacks.json), copier le groupe `sets.goblin` sous `sets.scout`. Garder `claw_swipe` et créer `quick_jab` à partir de sa définition. Conserver la version du fichier.
2. Chaque phase exprime `startup_frames`, `active_frames` et `recovery_frames` en ticks. Six ticks durent 100 ms. Vérifier la taille et le décalage de la zone de frappe, les dégâts dans `hit.damage`, les postures `stances` et le délai `cooldown` en secondes. Le test utilise 17 dégâts sur la première phase.
3. Référencer le groupe dans la variante d’ennemi. [Le lecteur](src/simulation/data/attacks.py) vérifie la définition et [la sélection](src/simulation/ai/move_selection.py) tient compte de la distance, du poids et des derniers coups.

### Catalogue des adversaires

Les distances indiquent quand l’IA peut démarrer un coup, en pixels entre les centres des combattants. Le joueur peut encore esquiver pendant l’annonce. Le seuil est strict et la distance tient compte des deux axes.

| Adversaire | Au contact | À plus grande distance | Choix au début de la rencontre |
|---|---|---|---|
| Gobelin | `claw_swipe` · 60 px | `claw_reach` · 80 px | Double coup de griffe de près, attaque en avançant de plus loin |
| Slime | `body_slam` · 50 px | `slime_spit` · 150 px | Coup de corps de près, tir en cloche à distance |
| Tooth | `snap` · 50 px | `bite` · 60 px | Morsure basse de près, morsure haute plus rapide et plus longue |
| Shell | `shell_bash` · 55 px | `shell_roll` · 140 px | Coup de carapace de près, roulade basse imparable à distance |
| Warden | `shell_bash` · 60 px | `shell_roll` · 180 px | Commence par le coup de carapace et débloque la roulade à 60 % de vie |
| Seer | `body_slam` · 50 px | `slime_spit` · 220 px | Commence par le tir et débloque le coup de corps à 55 % de vie |

Le mannequin reste passif. Les deux boss partagent les définitions de Shell et du slime. Les distances, les poids et les listes de coups de chaque phase se règlent dans [enemies.json](data/gameplay/enemies.json).

Pour régler une attaque au sol, ajuster `anchor_offset` pour déplacer la trajectoire entière de la zone de contact. Pendant chaque tick actif de mêlée, l’avancée vaut `chase_speed × attack_move_multiplier / 60` px. Le combattant garde ses appuis pendant l’annonce, le tir et la récupération. Le mouvement passe par les collisions du niveau et s’arrête au bord du vide ou après contact. Le tir utilise le profil `glob` de [shots.py](src/simulation/entities/shots.py).

Le panneau de debug estime l’extension horizontale maximale sur sol plat avec le [calcul de portée](src/simulation/entities/enemies/reach.py). Un obstacle, un dénivelé ou une esquive peuvent empêcher le contact. Après modification, lancer `uv run --frozen pytest -q tests/headless/test_enemy_catalog.py` pour vérifier la portée des deux côtés, les trajectoires et le rejeu.

## Ajouter une variante d’ennemi

Dans [enemies.json](data/gameplay/enemies.json), copier `enemies.goblin` vers `enemies.scout`. Conserver les autres propriétés de la copie et remplacer les champs suivants.

```json
{
  "health": 57,
  "attacks": "scout",
  "attack_name": "quick_jab",
  "moves": [
    {"name": "quick_jab", "range": 80, "weight": 2},
    {"name": "claw_swipe", "range": 30, "weight": 1}
  ]
}
```

`range` sert au choix de la distance d’engagement. La géométrie de la phase détermine si le coup touche. Sans champ `senses`, l’ennemi voit et entend. Une liste vide désactive les deux sens.

Dans Tiled, donner à l’objet le nom exact `scout`. La propriété booléenne `reserve` diffère son arrivée. Pour un garde placé, `reverse` fixe sa direction initiale. En son absence, le jeu conserve le choix habituel. [WorldBuilder](src/simulation/level/world_builder.py) lit le nom et [fighter_setup](src/simulation/level/fighter_setup.py) centralise la création et les services du niveau.

### Déplacements des adversaires

```mermaid
flowchart TD
    Patrol[Patrouille et fuite] -->|Direction| Nav[Navigator]
    Search[Recherche et suspicion] -->|Dernier indice| Nav
    Chase[Poursuite] -->|Cible visible et placement| Nav
    Profile[Capacités de enemies.json] --> Nav
    Nav -->|Trajet vers un point| Graph[PlatformGraph]
    Graph -->|Première étape| Nav
    Nav -->|Saut ou descente envisagé| Probe[predict_landing]
    Probe -->|Corps de simulation| Motion[move_entity]
    Motion -->|Trajectoire et appui| Probe
    Probe -->|Réception vérifiée ou refus| Nav
    Nav --> Act[Marcher, franchir, attendre ou se replier]
```

[Les états](src/simulation/states/enemy_states.py) choisissent un objectif. [Le navigateur](src/simulation/states/chase_navigation.py) évalue le trajet avec les capacités du type. `can_jump` autorise le saut. `jump_height` règle la vitesse verticale initiale en px/s, `jump_cooldown` le délai entre deux sauts en secondes et `leap_speed_mult` la vitesse horizontale par rapport à la course. Le gobelin et Tooth sautent. Slime, Shell, Warden et Seer peuvent descendre quand le trajet et l’arrivée sont sûrs.

La recherche conserve le dernier indice jusqu’à la fin du temps alloué au garde. Les points du balayage sont espacés de 128 px, dans un rayon horizontal maximal de 520 px. Le groupe se répartit les destinations et une case est marquée à l’arrivée. La suspicion limite l’approche à 64 px. Ces valeurs se règlent dans [Perception](src/simulation/settings.py).

Lancer `uv run --frozen pytest -q tests/headless/test_enemy_navigation.py` pour contrôler les trajets, les changements d’état et le rejeu. Sur les cartes Tiled, vérifier en plus les plateformes et dangers mobiles. [La projection](src/simulation/physics/trajectory.py) utilise leur géométrie au moment de la décision.

## Ajouter une carte de campagne

1. Créer une carte orthogonale avec des tuiles de 64 × 64 px dans `assets/data/levels/`. Conserver les chemins relatifs des TSX et des images. Donner à chaque calque un nom unique. `Terrain` porte les collisions et `Platforms` les surfaces franchissables par le dessous.
2. Placer exactement un objet `player`, un rectangle `flag` et les ennemis sur des calques visibles. Le premier objet du calque `Data` porte les réglages, même si ce calque est masqué. Les objets de ce calque ne participent jamais au monde. Éviter les noms de propriétés déjà pris par PyTMX, comme `id`, `name`, `width` ou `gid`.
3. Dans [levels.json](data/gameplay/levels.json), associer par exemple la clé `"7"` au chemin `"assets/data/levels/scout.tmx"`. Choisir un identifiant libre. [LevelManager](src/simulation/level/level_manager.py) parcourt les identifiants par ordre numérique. Vérifier aussi `level_unlock` sur la carte précédente pour la sauvegarde.
4. Mettre à jour [le manifeste](data/levels_manifest.json) avec le chemin, les dimensions en tuiles, la taille d’une tuile et les dimensions en pixels. Les cartes et images locales sont ignorées par Git. Les rendre disponibles sur le poste de jeu avant la recette.

```bash
uv run --frozen pytest -q tests/unit/test_content_extensions.py
uv run --frozen python -m tools.check_levels assets/data/levels/scout.tmx
uv run --frozen pytest -q tests/unit/test_levels_manifest.py tests/unit/test_framing_contract.py
uv run --frozen python -m src --debug
```

La première commande fonctionne sans les ressources locales. Les autres contrôles de contenu nécessitent les fichiers concernés. En jeu, tester le départ, l’approche du garde, le coup, la sortie puis la reprise de la sauvegarde.

Pour aller plus loin, consulter [les dépendances et la migration](docs/ARCHITECTURE.md), [le rendu](docs/architecture/rendering.md), [le combat](docs/architecture/combat-and-physics.md) et [les tests](docs/guides/testing.md).

## Diagnostic d’une partie

En mode debug, Tab ouvre le laboratoire depuis le menu et l’inspecteur pendant la partie.
Le [guide de debug](docs/guides/debugging.md) détaille les raccourcis et les outils en ligne de commande.

```mermaid
flowchart LR
    Menu[Menu] --> Lab[Scenario et LabControls]
    Lab --> Factory[build_level]
    Factory --> Level
    Scene[GameplayScene] --> Debug[DebugSession]
    Debug --> History[History]
    History -->|sonde du personnage choisi| Level
    Level --> Loop[GameplayLoop]
    Loop --> Probe[TickProbe]
    Probe --> Record[TickRecord]
    Record --> History
    History --> View[Inspector]
    Loop -->|mesures facultatives| Perf[Profiler]
    Perf --> View
    Scene -->|laboratoire| Tape[Entrées et empreintes]
    History --> File[Rapport JSON local]
    Tape --> File
    File -->|laboratoire complet| Verify[tools.replay_debug]
```

La scène possède une session par niveau. La sonde relève les choix pendant le tick puis se détache, même sur exception. L’historique garde 300 observations d’un acteur. Le panneau se déplace dans cette séquence sans modifier le monde. Un changement de sélection ou une discontinuité de tick ouvre une nouvelle séquence.

Le laboratoire réutilise la fabrique de niveaux, le catalogue et les systèmes de jeu. Sa graine et les identifiants de création déterminent les générateurs des combattants. Le rapport conserve la taille de vue utilisée pour l’audition, les commandes du banc et les actions consommées. Le rejeu vérifie le contenu et l’état initial puis compare une empreinte par tick, sur 7 200 ticks au maximum. Seule une demande d’export écrit le rapport et l’image facultative.
