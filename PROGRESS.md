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
