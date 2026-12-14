# Knightrock · Phase 4

Plan validé le 13 décembre 2026 pour la branche `feature/ai-perception-system` à partir de `5d8918c`. Accord pour les lots 0 à 9 dans cet ordre, les retraits listés et toutes les corrections recommandées en section 7, y compris B4 (indicateur limité aux gardes vivants) et B5 (services complets pour les gardes de debug, mannequin distinct). AUDIT.md et PLAN.md restent locaux, hors commits.

Chaque ligne de résultats résume la vérification du lot sur SDL factice. Les deux nombres de chaque suite sont les tests réussis puis ignorés. Les contrôles communs sont uv lock, Ruff, format, mypy, contrats d'import, pytest avec seuil de couverture de 90 %, pytest DEBUG=1, démarrage --check et vérification Git.

## Recette sur poste graphique à effectuer

- [ ] Reprendre la même sauvegarde et la même fenêtre. Comparer poursuite, perte de vue, parade, mort et pause à la version de départ.
- [ ] Contrôler les gardes placés, de réserve et de debug, la radio, les rôles, le mannequin et le changement de phase du boss.
- [ ] Essayer bruit derrière un mur, cônes, rebords, mort du dernier observateur et alerte collective.
- [ ] Parcourir les niveaux, plateformes, dangers inversés, zones et sorties. Vérifier la dernière trace au changement de scène.
- [ ] Tester clavier, manette, son, écran, retour au menu et persistance après relance.

Les cartes et graphismes non suivis sont absents au départ. Les tests synthétiques ne valent pas une recette de ces ressources.

## Lot 0 · test: pin squad decisions and input across hit stop and pause

Empreinte SHA-256 du parcours de 160 ticks (repr de squad_run sous Python 3.14.10) c015d63de27a30ab8f77d42a544dc70a012e4d5070ed825d6e65efb283ee4293. Les sondes B1 à B9 ont été reproduites pendant l’audit. Les sept niveaux de campagne restent absents.
Contrôles communs réussis. Normal 4246/32 · DEBUG 4243/35 · couverture 94.22 %.

## Lot 1 · fix(tools): count perception rays and test module entry points

B7 et B8. La passe hors chrono donne rays_per_tick=39 sight=31 hearing=8. Une carte TMX de test passe dans le sous-processus. Sans les assets, le module annonce no .tmx under assets/data/levels et quitte avec le code 1.
Contrôles communs réussis. Normal 4249/32 · DEBUG 4246/35 · couverture 94.22 %.

## Lot 2 · fix(rollback): restore logical ticks, reserves, roles and pooled identities

B1 à B3. Quatre nouveaux cas en échec avant correction, puis 33 tests ciblés réussis. Une copie par état distinct, au plus capacity copies et capacity alias récents. Capture des compteurs et des générations des projectiles libres. Vérifier la radio en campagne lors de la recette.
Contrôles communs réussis. Normal 4253/32 · DEBUG 4250/35 · couverture 94.22 %.

## Lot 3 · refactor(level): share guard assembly and separate snapshot and tick stages

B5. Création commune pour carte, renfort, arène et debug. Le mannequin reste distinct. La gravité agit dès le tick du garde de debug et au suivant pour le renfort radio. Empreinte du lot 0 inchangée.
Contrôles communs réussis. Normal 4255/32 · DEBUG 4252/35 · couverture 94.23 %.

## Lot 4 · refactor(ai): separate guard decisions, navigation and snapshot conversion

Empreinte du lot 0 inchangée. Un renfort recréé avec replay_seed rejoue 90 ticks identiques. Les égalités de priorité et la séparation des canaux sont testées. La graine reste facultative.
Contrôles communs réussis. Normal 4257/32 · DEBUG 4254/35 · couverture 94.24 %.

## Lot 5 · refactor(tiled): share playable layers and validate reserve objects

B6. Doublons, faux départ dans Data et réserve inconnue couverts. Vérification du chargement TSX externe et du miroir horizontal sur carte temporaire. 7 cartes de campagne et 13 entrées du manifeste à contrôler avec les assets.
Contrôles communs réussis. Normal 4261/32 · DEBUG 4258/35 · couverture 94.25 %.

## Lot 6 · refactor(app): compose levels with per-session assets and explicit ports

Assemblage via application/level_factory.py pour le jeu et les tests de rendu. Cache de session contrôlé lors des changements d’affichage, ancienne fonction shared_library conservée pour compatibilité. 7 contrats respectés. Import SDL inactif, seule distribution pygame-ce 2.5.8. main.py, python -m src et exécutable Linux PyInstaller 6.22.2 terminent --check. Empreinte du lot 0 inchangée.
Contrôles communs réussis. Normal 4264/32 · DEBUG 4261/35 · couverture 94.14 %.

## Lot 7 · fix(gameplay): report living observers and flush traces after fixed ticks

B4 et B9. 3 échecs reproduits avant correction puis 72 tests ciblés réussis. Vérification du HUD à découvert et en zone cachée, corps, autre garde et alerte collective. Trace ordonnée sur 0, 1 et 6 ticks, y compris au départ de la scène, dans la limite de 256 entrées par tick.
Contrôles communs réussis. Normal 4270/32 · DEBUG 4267/35 · couverture 94.16 %.

## Lot 8 · perf(perception): record paired obstacle index measurements

J12. Le benchmark corrigé donne 1 171,3 µs et 39 rayons pour 12 gardes. Les murs y masquent la cible et cProfile ne relève aucun appel à _update_belief. La scène de mesure distincte donne 896 appels à BoxIndex en 120 images, pour 46 ms cumulées sous cProfile (src/simulation/perception/geometry.py:66).

Protocole sur SDL factice, même machine et Python 3.14.10. Game.step à 60 Hz via ManualFrameClock, cible 944 × 531. Terrain de 40 tuiles en ligne 7, joueur (1000, 300), huit gobelins en (840 + 46i, 340), quatre derniers retournés, plateforme boat en (750, 235) de taille 500 × 32. Graine 20261130, puis graine + rang pour chaque combattant. Chaque série comporte 60 images de chauffe et 120 mesurées. Neuf paires alternées par mode. Variante temporaire limitée à huit index par tick avec pour clé la suite ordonnée des (x, y, largeur, hauteur) après exclusions. Médiane des neuf p50 et des neuf p95 en millisecondes.

| Mode et mesure | Référence p50 / p95 | Variante p50 / p95 | Gain p50 |
| --- | --- | --- | --- |
| Normal, Level.update | 1,872 / 2,351 | 1,855 / 2,338 | +0,92 % |
| Normal, Game.step | 2,659 / 3,136 | 2,616 / 3,152 | +1,61 % |
| DEBUG, Level.update | 2,015 / 2,653 | 2,122 / 2,822 | −5,30 % |
| DEBUG, Game.step | 6,276 / 10,448 | 6,648 / 11,371 | −5,92 % |

Empreintes identiques à chaque tick, y compris les alertes, stimuli, cellules, positions, vitesses, états, santé et plateforme. Les adresses id(self) des émetteurs divergent même entre deux témoins (src/simulation/entities/entity.py:1150). Seule la comparaison les traduit en identifiants de combattants. SHA-256 des 180 empreintes concaténées 42cbbe9a53fca045fb6e9234f6273dc877e96e88e06ba9dc9bb2acf5db32e782. Gain inférieur à 5 % et p95 debug en hausse. Variante écartée, aucun changement du jeu.
Contrôles communs réussis. Normal 4270/32 · DEBUG 4267/35 · couverture 94.16 %.

## Lot 9 · docs(gameplay): verify data-driven extensions and document project conventions

Le test temporaire charge un niveau de campagne via LevelManager, crée scout et sélectionne quick_jab parmi deux coups. Les configurations de sens absentes, vides et explicites survivent à la conversion JSON. Les guides racine décrivent ces recettes et les commandes de contrôle. Le relevé de couverture de branches avant raccordement de l’arène donne 5 652 sur 6 688 (84,51 %).

Le sous-agent de relecture a comparé le diff depuis 5d8918c et le plan, puis transmis ses constats avant une interruption de quota. L’arène de test utilisait add_enemy sans les services collectifs. Les gardes passent désormais par wire_fighter dans tests/headless/arena.py:105 et le test vérifie les services. Empreinte du lot 0 inchangée. Les autres constats seront traités dans deux compléments autorisés à cette étape.

- Le premier tick rejoué écrase le point de retour (tick_system.py:44). Le rechargement manuel de deux branches peut dupliquer un renfort de même identifiant (world_snapshot.py:121) et ses lignes de composants ne sont pas toutes rétablies.
- Un projectile recyclé garde parfois la taille de sa dernière utilisation et change de place dans le groupe (world_snapshot.py:152).
- PyTMX utilise aussi gid=0 pour un objet sans tuile. Le validateur peut ignorer une faute de nom ou une zone vide (level_check.py:56).

Recette en attente. L’outil indique « no .tmx under assets/data/levels ». Manquent les sept fichiers de campagne de 0.tmx à 6.tmx et les six autres entrées du manifeste, boss.tmx, boss_arena.tmx, gauntlet.tmx, stealth.tmx et omni.tmx dans assets/data/levels, puis assets/data/overworld/overworld.tmx. Les graphismes de campagne sont absents.
Contrôles communs réussis. Normal 4274/32 · DEBUG 4271/35 · couverture 94.19 %.

## Lot 10 · fix(rollback): resume on the next tick and restore original fighters and shots

Complément de relecture approuvé. Quatre nouveaux cas reproduits puis corrigés (tests/headless/test_rollback_e2e.py:366-465). Le tick restauré reste consultable après deux relectures. Une sonde avec alias obtient deux fois y=300 puis y=300,20834 avec les clés 1 puis 2. Le marqueur de reprise est capturé même lors d’une sauvegarde manuelle faite juste après un retour (src/simulation/level/level.py:523).

Les tables réinscrivent chaque combattant restauré. Les branches alternatives et les fabriques isolées peuvent réutiliser un identifiant sans écraser une autre instance dans la capture. Les tirs réutilisent leur géométrie de lancement et conservent leurs cibles, générations et ordre de contact (src/simulation/level/world_snapshot.py:128-175). Les deux tests de pipeline construisant un Level sans constructeur restent inchangés. Empreinte du lot 0 inchangée.
Contrôles communs réussis. Normal 4278/32 · DEBUG 4275/35 · couverture 94.19 %.

## Lot 11 · fix(tiled): validate untextured objects with a zero tile id

Complément de relecture approuvé. Le test de commande sur une carte TMX temporaire aboutissait à « typo.tmx: ok ». Il vérifie désormais le code de sortie 1, le nom gobln inconnu et la zone hide_zone de surface nulle (tests/unit/test_tool_entrypoints.py:50-63). Le validateur traite zéro et None comme des absences de tuile (src/simulation/level/level_check.py:56). Une décoration avec un identifiant de tuile reste acceptée. Série ciblée 38 réussites, 1 cas ignoré faute de graphismes. Couverture des branches 5 656 sur 6 690. Le démarrage de l’exécutable Linux reconstruit termine --check.
Contrôles communs réussis. Normal 4279/32 · DEBUG 4276/35 · couverture 94.18 %.

## Seconde relecture indépendante

Comparaison du diff depuis 5d8918c avec les lots 0 à 9 et les compléments des lots 10 et 11. Le relecteur confirme la correction des cas signalés initialement, y compris les services de l’arène et le validateur sur TMX réel. Trois autres écarts ont été reproduits séparément en restauration locale sous SDL factice. Les références ci-dessous se rapportent à 6e4413d.

- Après retrait du premier de deux gardes superposés puis restauration, l’ordre de mouvement devient e0, e2, e1. Le même contact laisse respectivement 0 et 80 PV au premier passage, puis 80 et 0 PV au second (src/simulation/level/world_snapshot.py:93-100,133-134).
- Après un demi-tour et un retour à la capture, la patrouille d’un garde placé en x=2000 aboutit à x=1913,53 au lieu de 2086,47 après 120 ticks (src/simulation/entities/enemies/snapshot.py:41-138).
- En debug, G maintenu crée e1 au premier passage. À la restauration, le délai de 0,5 s empêche cette apparition (src/simulation/level/systems/spawn_system.py:299-303,356).

## Lot 12 · fix(rollback): preserve fighter order, patrol direction and spawn cooldowns

Les trois corrections de la seconde relecture ont été approuvées. Quatre nouveaux tests échouaient avant correction. Les deux fichiers concernés totalisent désormais 19 tests réussis.

- L’ordre de la capture est rétabli dans la liste des combattants, les quatre tables et les groupes de sprites (src/simulation/level/world_snapshot.py:108-139). La comparaison de deux captures tient compte de cet ordre (src/simulation/rollback/rollback.py:146). Avant et après restauration, le contact simultané laisse 0 puis 80 PV aux deux gardes dans l’ordre e1, e2 (tests/headless/test_squad_replay.py:151 et tests/unit/test_rollback_system.py:159).
- Le sens de patrouille est capturé puis restauré (src/simulation/entities/enemies/snapshot.py:43,93). Les positions et orientations coïncident à chacun des 120 ticks après un demi-tour et un retour en arrière (tests/headless/test_squad_replay.py:187).
- Les délais de création et de debug sont restaurés avec la réserve (src/simulation/level/systems/spawn_system.py:307-324). G maintenu recrée e1 avec le même délai de 0,5 s. Un retour pendant le délai évite un doublon (tests/headless/test_squad_replay.py:206).

Empreinte des 160 ticks du lot 0 inchangée. Couverture des branches mesurée séparément, 5 662 sur 6 700 (84,51 %). Les deux entrées Python et l’exécutable Linux reconstruit terminent --check. Les 11 avertissements SDL par suite signalent l’absence d’accélération vidéo. Les 32 cas ignorés dépendent des cartes ou des graphismes locaux. En debug, deux tests d’image fixe et un test de niveau verrouillé sont aussi ignorés. La recette graphique et les sept niveaux de campagne restent à vérifier avec les ressources locales.
Contrôles communs réussis. Normal 4283/32 · DEBUG 4280/35 · couverture 94.19 %.

## Refonte des décisions des adversaires · 13 décembre 2026

Base de comparaison `6209452`. Le périmètre validé couvre les décisions de groupe, la réaction après perte de vue, le choix des coups, le contrôle des tentatives impossibles et la mise à jour des seules empreintes justifiées. Les vitesses, dégâts, collisions, paramètres de perception, délais et enchaînements imposés restent inchangés.

### Situations vérifiées

- Le garde reconnaît le dos du joueur de chaque côté. Le facteur de distance d’un allié passe de 0,03125 à 0,9375 quand il s’éloigne de 10 à 300 px. Un garde seul ou un mannequin ne déclenche pas de regroupement (`src/simulation/ai/decision_inputs.py:25-58`, `tests/headless/test_enemy_decisions.py:54-78`).
- Le garde écarte les actions impossibles et les rôles pris avant de classer les options. Il revalide son choix après la réaction et interrompt une action devenue impossible. Un garde blessé rejoint un allié quand le rôle de bloqueur est pris. La perte de vue libère le rôle et la poursuite passe en recherche avant de lancer un coup. Le recul au bord du vide bloque aussi l’attaque (`src/simulation/ai/tactics.py:34-76`, `src/simulation/entities/enemies/enemy.py:589-650`, `src/simulation/states/enemy_states.py:285-319,401-406`).
- Trois gobelins du même côté visaient tous x = 1 000. Avec le joueur centré en x = 1 024, ils visent 1 000, 976 et 1 048. La poursuite lit la même destination que la fiche de debug. Après restauration pendant le délai de réaction, les décisions, rôles, positions, attaques et délais de poursuite coïncident à chacun des 120 ticks (`src/simulation/ai/positioning.py:18-58`, `src/simulation/states/chase_navigation.py:58`, `src/presentation/ui/world_overlay/cards.py:494`, `tests/headless/test_enemy_decisions.py:254-292`).
- À 108 px pour le slime et 58 px pour Tooth, le seul coup à portée reste permis après deux répétitions. À 25 px, un autre coup est privilégié. La poursuite revoit les coups trop courts à la cadence de décision et borne le recul selon la portée. Les suites libres exigent une cible visible à portée (`src/simulation/ai/move_selection.py:6`, `src/simulation/states/enemy_states.py:268-276,360-366`, `tests/headless/test_enemy_decisions.py:172-213`).
- La poursuite et le contre interrogent le même contrôle de posture et de disponibilité que le combat (`src/simulation/combat/combat_component.py:268-286`, `src/simulation/entities/enemies/enemy.py:1183-1193`). Deux tests de contre déclenchaient une transition au tick 5 en plein vol. Ils attendent désormais 16 ticks, vérifient le contact au sol puis le lancement effectif du coup (`tests/headless/test_combat_loop.py:749-762,832-844`).

### Références et mesures

Dans le scénario de chute de 300 ticks, huit attaques au sol étaient refusées en vol, la première au tick 57. La nouvelle version ne tente aucun de ces coups. En rétablissant temporairement l’ancienne mesure de distance, le plan fixe et l’ancien recul, la vérification de disponibilité donne encore `79b173a1…`. La désactiver aussi rétablit `6d20687d…`. Seule `PHYSICS_DIGEST` change (`tests/headless/test_simulation_golden.py:273`). Les deux autres scénarios et les références graphiques restent intacts.

Avec `uv run --frozen python -m tests.benchmarks.decision_benchmark`, six paires alternées sur la même machine donnent une médiane des médianes de 544,18 µs avant et 334,27 µs après pour douze décisions simultanées, soit 38,6 % de temps en moins. Chaque exécution chauffe l’arène 80 fois et mesure 11 séries de 90 passages. Le premier passage calcule 13 scores au lieu de 168. Ce test isole les décisions et le placement dans une arène fixe. Il exclut rendu, physique et perception (`tests/benchmarks/decision_benchmark.py:15-37`).

Avec `uv run --frozen python -m tests.benchmarks.combat_feel --seconds 10 --json`, 12 des 13 entrées sont identiques. Dans `mash_slash_vs_goblin`, le gobelin tombe en 16,38 s au lieu de 21,48 s et le joueur perd 152 PV au lieu de 164. Pendant la récupération de `claw_swipe`, le gobelin choisit trois fois `claw_reach` et attend une fois. Ignorer uniquement ce contrôle dans la sonde rétablit 21,48 s et 164 PV. Ce duel scripté reste à apprécier en jeu.

Contrôles communs réussis sous SDL factice. 4 342 tests collectés, dont 25 nouveaux cas de décision et 2 vérifications du banc de mesure. Normal 4 310/32 · DEBUG 4 307/35 · instructions 94,21 % · branches 5 697 sur 6 736 (84,58 %). Ruff 558 fichiers, mypy 295 fichiers, 7 contrats d’import respectés. Les deux commandes Python `--check` terminent. Les 11 avertissements par suite concernent le rendu vidéo sans accélération.

Le validateur de niveaux renvoie 1 avec « no .tmx under assets/data/levels ». Les 32 cas ignorés attendent les cartes ou les graphismes locaux. En debug, deux tests d’image fixe et un test de niveau verrouillé sont aussi ignorés. La campagne et le ressenti sur les cartes réelles restent à vérifier.

## Catalogue des attaques des adversaires · 13 décembre 2026

Base de comparaison `aa184e0`. Refonte, stabilisation au sol, correction de la portée de debug et publication sur la branche approuvées. Le [catalogue](ARCHITECTURE.md#catalogue-des-adversaires) décrit les huit attaques et leurs douze usages par les six adversaires actifs.

- Au départ arrêté sur sol plat, 9 des 12 combinaisons manquaient le joueur à 0,5 px du seuil. Désormais, les 24 essais à 0,1 px du seuil touchent dans les deux orientations. Les zones de contact sont décalées avec leur animation. Les fenêtres de chaque phase, les dégâts et délais de récupération sont identiques à la base. Le joueur et le mannequin sont inchangés (`data/gameplay/attacks.json:4742-7598`, `tests/headless/test_enemy_catalog.py:61-78`).
- Le gobelin glissait de 39 px pendant l’approche du contact et le Seer reculait de 35 px en tirant. La vitesse d’attaque est désormais calculée à partir de la vitesse nominale de l’ennemi et du multiplicateur du coup pendant les ticks actifs de mêlée. Une roulade part de l’arrêt et s’arrête devant un mur ou un vide. Tests du changement de côté, du recul après interruption et de la restauration en pleine roulade (`src/simulation/entities/enemies/enemy.py:1167-1187`, `tests/headless/test_enemy_catalog.py:81-173`).
- Le tir en cloche passe à hauteur du joueur à 80 px et atteint la limite de 220 px du Seer. Le diagnostic utilise l’enveloppe des poses actives et le vol avant contact avec le sol. Les douze comparaisons entre la portée affichée et les positions extrêmes observées passent avec une tolérance de 0,005 px (`src/simulation/entities/shots.py:105-123`, `src/simulation/entities/enemies/reach.py:13-55`, `tests/headless/test_enemy_catalog.py:211-228`).

Sonde de poursuite sous SDL factice, mêmes graines 67 et 68, joueur immobile sur sol plat, garde en alerte. Départs des deux côtés depuis la distance de contact des corps, par pas de 15 px jusqu’à la plus petite valeur entre 240 px et la portée de vue, borne exclue. Les deux boss passent par leurs trois phases. Le premier coup touche dans 268 cas sur 268 contre 156 sur 268 avant. Ce résultat mesure les ratés de portée sur une cible immobile.

Avec `uv run --frozen python -m tests.benchmarks.combat_feel --seconds 10 --json`, les huit temps d’annonce sont inchangés. Face à l’attaque légère répétée, le gobelin tombe en 16,32 s contre 16,38 s et le joueur perd toujours 152 PV. Shell tombe en 27,18 s contre 29,78 s et le joueur perd 200 PV contre 216. L’esquive parfaite mesurée face au gobelin passe de 9 à 10 ticks d’avance. Les autres entrées du rapport sont identiques.

Contrôles communs réussis. 77 nouveaux cas, 4 419 tests collectés, normal 4 387/32, DEBUG 4 384/35, instructions 94,22 %, branches 5 712 sur 6 750 (84,62 %). Ruff 560 fichiers, mypy 296 fichiers, 7 contrats d’import respectés. Les deux démarrages `--check` terminent. Aucune référence graphique ou de simulation modifiée dans ce lot. Les cartes et graphismes locaux restent absents, avec les mêmes cas ignorés et avertissements SDL que dans le lot précédent.

## Navigation des ennemis · accord du 13 décembre 2026

Navigation commune à cinq états, capacités propres à chaque ennemi, contrôle des trajectoires et réceptions, repli et sortie bornée de LEDGE validés. Accord pour corriger les compteurs, étendre la recherche jusqu’au rayon configuré et adapter uniquement les empreintes de simulation dont la divergence est expliquée. À partir de 69d2584, en arène à 60 Hz, le gobelin en recherche reste à x = 182 devant un mur de 40 px, abandonne sur terrain libre au tick 44 avec 11,28 s restantes et persiste en LEDGE avec un délai de −3,12 s au tick 240.

Complément validé pour le dernier indice figé pendant la recherche et la visite enregistrée à l’arrivée. La mémoire de perception expire toujours après 4 s. Sur un niveau synthétique avec un obstacle à x = 1 020, le gobelin est à x = 1 236 au tick 241, sans contact visuel ni mémoire active, et poursuit le balayage centré sur x = 1 170.

Les deux compléments de franchissement sont validés. La sonde au pied couvre l’intervalle entre les marches automatiques et le contact latéral (`src/simulation/entities/components/environment.py:73`). Quand les deux côtés d’un bloc rejoignent la même plateforme, la descente du côté de l’objectif est examinée en premier (`src/simulation/physics/platform_graph.py:197`). Les collisions du joueur restent inchangées.

- En recherche, départ à 105 px du centre du bloc, objectif à 120 px de l’autre côté. Dans les deux sens, le gobelin monte une marche de 6 px sans saut et atteint l’objectif au tick 218. Pour 10, 16, 24 et 40 px, il l’atteint au tick 124, pour 80 px au tick 133 et pour 120 px au tick 223. Devant 240 px, aucun saut ni chute en 325 ticks.
- Sur sol plat, le gobelin en suspicion parcourt 64 px puis s’arrête. Devant un trou infranchissable, le garde entre en LEDGE au tick 35, en sort au tick 54 et reprend la poursuite au tick 85. Il reste sur le sol et repart dès que la cible revient de son côté. Les essais couvrent les deux directions, les îlots, une plateforme traversable par le dessous, les dangers avant la descente et à la réception, le plafond bas, la limite mortelle et la restauration en plein saut (`tests/headless/test_enemy_navigation.py:79-325`).
- `tests/headless/test_simulation_golden.py:277` contient la seule nouvelle empreinte. Sur RIDE, avec la même graine et les mêmes entrées pendant 300 ticks, premier écart au tick 49. Le slime, deuxième chercheur, vise x = 279,54 au lieu de 103,54 autour de l’indice x = 151,54. Replacer le pas à 48 px rétablit le départ vers la gauche. Avec le pas de 128 px, accepter une visite en pleine chute change la trace au tick 59. Le contrôle de l’arrivée au sol reste actif. Les empreintes PHYSICS et RESPAWN et les références graphiques sont inchangées.

Les rapports de `uv run --frozen python -m tests.benchmarks.combat_feel --seconds 10 --json` sont identiques avant et après le lot (SHA-256 `09443e27bb9de3bb10a59d569042b95fbe333c650767d300b1e102385793f00c`). Le [schéma des déplacements](ARCHITECTURE.md#déplacements-des-adversaires) précise les responsabilités de chaque composant et les paramètres de chaque profil.

Rejeu supplémentaire dans la boucle complète. Au tick 120 du niveau synthétique, il reste 36 ticks de vol au gobelin. Deux restaurations de cet instantané reproduisent chacune les 240 ticks suivants à l’identique pour les positions, les vitesses, la mémoire visuelle, l’orientation, l’axe, le navigateur et la machine à états.

Contrôles communs réussis. 39 nouveaux cas de navigation, 214 tests ciblés réussis et 4 458 tests collectés au total. Normal 4 426/32, DEBUG 4 423/35, instructions 94,27 %, branches 5 799 sur 6 834 (84,86 %). Ruff 562 fichiers, mypy 297 fichiers, 7 contrats d’import respectés. Les deux commandes de démarrage `--check` terminent.

Les 32 cas ignorés attendent les cartes ou les graphismes locaux. En debug, deux tests d’image fixe et un test de niveau verrouillé sont aussi ignorés. Les 11 avertissements des suites normale et debug signalent le rendu SDL sans accélération. Pendant la mesure séparée des branches, pygame a également utilisé la police de secours après un délai de `fc-list`. Le validateur de niveaux renvoie 1 avec « no .tmx under assets/data/levels ». La campagne et les trajectoires des obstacles mobiles restent à vérifier avec les ressources réelles.

## Outils de debug · 14 décembre 2026

Plan de diagnostic validé dans son intégralité sur la branche `feature/ai-perception-system` à partir de `7025569`. Lots 0 à 7 dans l'ordre. Les deux documents de travail restent hors du dépôt. Les changements visibles visent exclusivement le mode debug.

Lot 0 — Les cinq reproductions D1–D5 échouent comme attendu et seront activées au lot 1. Empreintes sur 120 ticks pour quatre traversées. Médianes des annotations 1,643 ms pour huit gardes et 0,319 ms avec filtrage manuel. Les cas ignorés exigent les ressources locales, plus trois scénarios propres au mode normal. SDL factice sans accélération.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4430 passed, 32 skipped, 5 xfailed, 11 warnings (94% de couverture). DEBUG 4427 passed, 35 skipped, 5 xfailed, 11 warnings.

Lot 1 — Les cinq reproductions passent sans dérogation. Correction du cône et du point réellement perçu, invalidation sur changement des murs, destination de recherche active, corrélation des contacts avec le tick du niveau. Les quatre trajectoires restent identiques.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4435 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4432 passed, 35 skipped, 11 warnings.

Lot 2 — Inspecteur activé par Tab, sélection et comparaison, filtrage, liste, commandes, aide et retours du banc. Tests de recouvrement, de disparition, de recadrage et de liaison personnalisée. La disposition sur petit écran reste couverte.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4440 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4437 passed, 35 skipped, 11 warnings.

Lot 3 — Trajectoires et motifs exacts, décisions, cible, escouade, historique de 300 ticks et arrêts conditionnels. Refus au pas 35 et quatre projections de danger au pas simulé 50, empreintes et suite des décisions inchangées. Les doubles de test sans sonde ont révélé un accès obligatoire corrigé avant validation.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4448 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4445 passed, 35 skipped, 11 warnings.

Lot 4 — Onglets Fight et Body, lecture des commandes et des temps de gel, collisions, refus, dégâts réels, filtrage par paire et observations des projectiles. Le cas touche, invincibilité et absence de recouvrement rapporte trois résultats distincts.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4451 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4448 passed, 35 skipped, 11 warnings.

Lot 5 — Laboratoire accessible depuis le menu par Tab et capture par le rendu du jeu. Les sept profils et huit dispositions passent dans les 56 combinaisons sans cartes locales. Avec la graine 67, le scénario des piques arrête le gobelin au tick logique 93. Scénario reconstruit et contrôle des données temporaires réussis.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4510 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4507 passed, 35 skipped, 11 warnings.

Lot 6 — Export File local avec PNG facultatif, rapport F2 en cas d’erreur de jeu et rejeu des 7 200 premiers ticks si le parcours est complet. Le second processus retrouve les 64 ticks incluant F8, apparition et gel. Une graine changée est détectée avant le premier tick et une direction modifiée au tick 0. Les sept profils ont aussi reproduit 180 ticks chacun en recherche à trois avec tir.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4514 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4511 passed, 35 skipped, 11 warnings.

### Mesures du lot 7

Les commandes `python -m tools.benchmark_debug --ticks 180 --warmup 30 --memory` et `python -m tools.benchmark_debug --ticks 180 --warmup 30 --layout search` comparent les mêmes entrées et la même graine 67. Chaque échantillon comprend un tick, la fin de l’image et le dessin, sans attente, présentation, écriture ni enregistrement de rejeu. Les modes Garde seul et Toutes les couches activent aussi le profilage. SDL factice, 944 × 531, Python 3.14.10, pygame-ce 2.5.8. Durées en millisecondes et nombre d’images au-dessus du budget sur 180. Les empreintes coïncident à chaque tick dans les quatre modes pour chaque situation.

| Terrain | Enn. | Affichage | Médiane | p95 | p99 | Pic | Écart type | > 16,67 ms |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| Plat | 1 | Sans debug | 0,766 | 1,009 | 1,565 | 1,895 | 0,169 | 0 |
| Plat | 1 | Par défaut | 1,846 | 3,024 | 4,502 | 4,533 | 0,486 | 0 |
| Plat | 1 | Garde seul | 2,400 | 3,170 | 3,693 | 4,198 | 0,349 | 0 |
| Plat | 1 | Toutes les couches | 2,611 | 5,680 | 9,189 | 39,413 | 2,927 | 1 |
| Plat | 8 | Sans debug | 2,547 | 4,436 | 5,742 | 8,484 | 0,921 | 0 |
| Plat | 8 | Par défaut | 5,142 | 6,682 | 13,996 | 46,000 | 3,236 | 1 |
| Plat | 8 | Garde seul | 3,679 | 5,238 | 7,735 | 16,512 | 1,233 | 0 |
| Plat | 8 | Toutes les couches | 6,268 | 8,290 | 13,939 | 62,582 | 4,359 | 1 |
| Plat | 24 | Sans debug | 5,349 | 7,499 | 9,942 | 12,187 | 1,405 | 0 |
| Plat | 24 | Par défaut | 11,053 | 15,705 | 18,210 | 48,551 | 3,487 | 6 |
| Plat | 24 | Garde seul | 7,274 | 11,396 | 27,304 | 55,549 | 4,345 | 3 |
| Plat | 24 | Toutes les couches | 11,134 | 16,510 | 24,125 | 25,871 | 2,726 | 9 |
| Recherche | 3 | Sans debug | 1,099 | 1,581 | 2,817 | 3,298 | 0,283 | 0 |
| Recherche | 3 | Par défaut | 2,456 | 5,114 | 12,138 | 12,286 | 1,401 | 0 |
| Recherche | 3 | Garde seul | 2,633 | 3,582 | 5,027 | 6,260 | 0,535 | 0 |
| Recherche | 3 | Toutes les couches | 3,110 | 4,391 | 6,711 | 27,115 | 1,852 | 1 |
| Recherche | 8 | Sans debug | 2,117 | 2,834 | 3,080 | 3,217 | 0,321 | 0 |
| Recherche | 8 | Par défaut | 4,749 | 6,794 | 10,886 | 11,722 | 1,149 | 0 |
| Recherche | 8 | Garde seul | 3,475 | 5,352 | 6,801 | 7,524 | 0,765 | 0 |
| Recherche | 8 | Toutes les couches | 5,578 | 6,929 | 10,299 | 11,169 | 0,766 | 0 |
| Recherche | 24 | Sans debug | 5,172 | 6,228 | 7,074 | 7,205 | 0,808 | 0 |
| Recherche | 24 | Par défaut | 11,444 | 16,035 | 22,389 | 23,379 | 2,146 | 7 |
| Recherche | 24 | Garde seul | 7,279 | 9,312 | 12,252 | 13,515 | 1,348 | 0 |
| Recherche | 24 | Toutes les couches | 12,465 | 16,043 | 17,756 | 20,440 | 1,813 | 5 |

La mémoire suivie par tracemalloc pendant les mises à jour atteint 765, 833, 844, 846 et 850 Kio à chaque tranche de 300 ticks, avec 300 enregistrements conservés et 1 200 évincés au tick 1 500. Un garde de l’arène à piques disparaît au tick 664. Le test de saturation utilise donc le terrain plat. Un second test vérifie l’arrêt de la collecte à la disparition du garde.

L’échantillonnage de la mêlée de 24 ennemis avec cProfile a isolé les cônes et les essais de placement des étiquettes. Le rendu interroge directement les petits ensembles de trois murs au plus et utilise `Rect.collidelist` pour ces étiquettes. Sur le contrôle à huit gardes du lot 0, les médianes après refonte valent 1,728 ms par défaut et 0,332 ms filtré. La dispersion et les pics ne permettent pas de promettre 60 images par seconde en campagne.

### Relecture et recette

La relecture indépendante a reproduit une erreur de posture en boucle F8, une attribution de tir au projectile au lieu du tireur dans le filtre et un risque de raccord entre trajectoires recyclées. Les tests de régression couvrent le refus pendant le saut, la reprise après réception, les deux perspectives du contact, le filtrage par paire et la restauration de la génération et du tireur. Les identifiants de collision existants restent inchangés.

En recherche, la chronologie indique le point visité avant le changement de cible. La restauration du dernier tick ouvre une nouvelle séquence. Le rejeu utilise la taille de vue de la simulation pour les sons hors écran. Depuis le menu, Tab puis Lab, « spikes », Apply, Nav, Arm et F6 arrêtent le gobelin au tick 93. La capture montre trois projections refusées pour danger et une quatrième sous la limite du monde. Le vérificateur indépendant rejoue les 94 ticks à partir de zéro. Les indications de gel et d’alerte restent distinctes.

Les 32 cas ignorés demandent les cartes TMX ou les graphismes locaux. En debug, deux tests d’image fixe et un test de niveau verrouillé sont aussi ignorés. Les 11 avertissements signalent le rendu SDL sans accélération. Le validateur `python -m tools.check_levels` renvoie 1 faute de cartes dans `assets/data/levels`. La recette sur les niveaux réels reste à effectuer avec les ressources de campagne. Aucune référence graphique ou de simulation n’a été modifiée.

Lot 7 — Chronométrage facultatif par étape, affichage des percentiles et des pics, compteur de rattrapage et banc de comparaison. Contrôle de la limite en partie avec le mannequin, 7 200 ticks rejouables, 300 observations conservées et 6 900 évincées. À 7 201 ticks, le rapport signale la fin de l’enregistrement et ne propose plus le rejeu. Couverture des branches mesurée séparément, 6 262 sur 7 330 (85,43 %). Au total 4 561 tests collectés, 583 fichiers contrôlés par Ruff, 313 par mypy et 7 contrats d’import respectés.

Contrôles communs réussis (Ruff, format, mypy, contrats, démarrages). Normal 4529 passed, 32 skipped, 11 warnings (94% de couverture). DEBUG 4526 passed, 35 skipped, 11 warnings.
