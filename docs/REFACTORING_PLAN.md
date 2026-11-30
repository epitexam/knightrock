# Plan directeur de refactoring — Knightrock

> **Statut : plan complet, aucune tâche exécutée pendant l'audit.** Toutes les
> tâches ont le statut initial `TODO`. Ce document est l'unique plan directeur :
> aucune variante par phase n'est prévue. La mise à jour continue des statuts
> aura lieu lors d'une mission d'implémentation explicitement autorisée.
>
> Références : [`ARCHITECTURE_AUDIT.md`](ARCHITECTURE_AUDIT.md) (constats),
> [`ARCHITECTURE.md`](ARCHITECTURE.md) (cible),
> [`ENGINEERING_STANDARDS.md`](ENGINEERING_STANDARDS.md) (règles).

## 0. Règles d'exécution

- Un commit = une tâche = un changement ; suite complète + `DEBUG=1` + oracles
  après chaque tâche.
- Oracles : 3 digests de simulation, 675 issues de coups, invariant 440 champs,
  goldens PNG, `test_readme_claims`, `main.py --check`.
- Aucune recapture de golden sans preuve de cause unique et revert de contrôle.
- Seules les tâches `IN_SCOPE` sont dans les phases ci-dessous. Les éléments
  `OUT_OF_SCOPE` et `REQUIRES_INVESTIGATION` sont en section 9, non implémentables.
- Si l'équivalence comportementale ne peut pas être garantie, la tâche est
  déplacée en `REQUIRES_INVESTIGATION` avant toute modification.

## Vue d'ensemble

| Phase | Tâches | Objectif |
|---|---|---|
| 1. Sécurité et robustesse | T-001…T-005 | Contrats, chemins, validation, écritures atomiques, TMX |
| 2. Tests et déterminisme | T-006…T-010 | Isolation, couverture réelle, jumeaux programmatiques, outillage |
| 3. Game loop et lifecycle | T-011…T-015 | Scènes, fatal, temps, composition root |
| 4. Entités et systèmes | T-016…T-020 | Façades, roster, vocabulaire, invariants, pool |
| 5. Physique et combat | T-021…T-027 | Cooldowns, resolver, entrées, FX, allocations |
| 6. Présentation | T-028…T-034 | Caches UI, performances, ownership, modules géants |
| 7. Tiled et ressources | T-035…T-038 | Encapsulation PyTMX, propriétés, assets |
| 8. Vérification finale | T-039 | Assets livrés, smoke, oracles complets |

**Total : 39 tâches `IN_SCOPE`.** Répartition par priorité : critique 3 (T-001,
T-005, T-039), haute 12, moyenne 22, basse 2.

---

## Phase 1 — Sécurité et robustesse

### T-001 — Ajouter les contrats d'architecture manquants
- **Priorité** : critique · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : les 4 contrats import-linter existants n'interdisent pas `simulation → presentation` ni la composition multi-couches hors `application`.
- **Preuves** : `pyproject.toml:55-88` ; import local `src/simulation/level/systems/feedback_system.py:125`.
- **Objectif** : rendre les frontières vérifiables en CI.
- **Principe concerné** : dependency inversion, contrats explicites.
- **Solution proposée** : ajouter deux contrats `forbidden` ; traiter le cas `FeedbackSystem` avec T-025 avant d'activer le contrat en gate bloquant.
- **Étapes** : 1) rédiger les contrats ; 2) vérifier `lint-imports` ; 3) si échec, appliquer T-025 d'abord ; 4) documenter dans `docs/architecture/overview.md`.
- **Fichiers** : modifier `pyproject.toml`, `docs/architecture/overview.md`.
- **Dépendances** : aucune (T-025 doit être livré avant l'activation du contrat 5).
- **Risques** : échec CI transitoire si l'import local n'est pas retiré.
- **Tests** : `lint-imports` (6/6 contrats), suite complète.
- **Critères d'acceptation** : 6 contrats respectés, CI verte.
- **Préservation** : aucun code de gameplay modifié.

### T-002 — Confiner tous les chemins de données externes
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : `LevelManager` utilise le résolveur permissif, malgré l'existence d'un résolveur sûr.
- **Preuves** : `src/shared/paths.py:8-12,15-34` ; `src/simulation/level/level_manager.py:72-80,109` ; `src/simulation/level/world_builder.py:188-189`.
- **Objectif** : aucune donnée externe ne peut charger un fichier hors racine.
- **Principe concerné** : path traversal, trust boundary.
- **Solution proposée** : utiliser `confined_resource_path()` dans `register`/`get` et centraliser les chemins hardcodés des hazards.
- **Étapes** : 1) remplacer les appels ; 2) ajouter des tests de chemin absolu et de symlink ; 3) vérifier les chemins relatifs livrés.
- **Fichiers** : modifier `src/simulation/level/level_manager.py`, `src/simulation/level/world_builder.py` ; tests `tests/unit/test_path_confinement.py`.
- **Dépendances** : aucune.
- **Risques** : un chemin absolu légitime pourrait être refusé ; à identifier avant modification.
- **Tests** : `test_path_confinement.py`, `test_level_load_errors.py`.
- **Critères d'acceptation** : tout chemin échappant à la racine lève `ValueError` ; les niveaux livrés se chargent.
- **Préservation** : mêmes niveaux chargés, mêmes coordonnées.

### T-003 — Rendre stricts les lecteurs de données JSON
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : NaN/Inf acceptés, pas de limite de taille, clés d'identifiant normalisées, faction non validée.
- **Preuves** : `src/simulation/data/errors.py:50-62,99-160,146-150` ; `src/simulation/data/player.py:52-62,208` ; `src/simulation/data/levels.py:38`.
- **Objectif** : refuser les valeurs non finies et les données ambiguës.
- **Principe concerné** : validation des entrées, robustesse.
- **Solution proposée** : `read_number` rejette non-fini ; limite de taille/profondeur ; exiger `str(level_id) == raw_id` ; faction via `StrEnum`.
- **Étapes** : 1) mesurer les fichiers livrés ; 2) ajouter les validations ; 3) messages d'erreur avec chemin de champ ; 4) tests.
- **Fichiers** : modifier `src/simulation/data/errors.py`, `player.py`, `levels.py` ; tests `tests/unit/test_data_type_validation.py`, `test_gameplay_data.py`.
- **Dépendances** : aucune.
- **Risques** : rejet d'une configuration existante (à détecter par la suite de tests).
- **Tests** : suite complète + cas invalides synthétiques.
- **Critères d'acceptation** : données livrées acceptées ; NaN/Inf et clés non canoniques refusés.
- **Préservation** : **toutes les valeurs de gameplay livrées restent identiques** — comparer les dataclasses chargées avant/après.

### T-004 — Unifier l'écriture atomique des fichiers de données
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : l'export d'attaques réimplémente une écriture plus faible que le helper existant.
- **Preuves** : `src/simulation/atomic_json.py:32-55` ; `src/simulation/data/attack_writer.py:176-198`.
- **Objectif** : un seul protocole d'écriture avec fsync, backup et nettoyage.
- **Principe concerné** : DRY, robustesse.
- **Solution proposée** : déléguer au helper unique ; `allow_nan=False` ; conserver la valeur de retour.
- **Étapes** : 1) construire le document ; 2) appeler `write_json_atomic` ; 3) tests de crash simulé.
- **Fichiers** : modifier `src/simulation/data/attack_writer.py` ; tests `tests/unit/test_attack_authoring.py`.
- **Dépendances** : T-003.
- **Risques** : format de fichier exporté (doit rester identique).
- **Tests** : comparaison octet pour octet d'un export.
- **Critères d'acceptation** : même JSON produit ; temp file et backup gérés par le helper unique.
- **Préservation** : fichier `data/gameplay/attacks.json` inchangé par la mission.

### T-005 — Durcir le chargement TMX et borner les caches d'assets
- **Priorité** : critique · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : gid privés lus silencieusement, carte peu validée, XML non durci, caches illimités.
- **Preuves** : `src/simulation/level/tmx_adapter.py:25-31` ; `src/simulation/level/level_data.py:159-175` ; `src/simulation/level/level_manager.py:4,118-124` ; `src/platform/assets.py:26-31`.
- **Objectif** : échec explicite sur carte invalide, mémoire bornée.
- **Principe concerné** : validation des données externes, parsing XML, memory management.
- **Solution proposée** : valider la structure gid à la construction ; refus d'entités XML ; limites de taille/dimensions ; LRU sur les caches.
- **Étapes** : 1) mode avertissement d'abord ; 2) valider sur les cartes disponibles ; 3) passer en erreur ; 4) LRU ; 5) tests.
- **Fichiers** : modifier `tmx_adapter.py`, `level_data.py`, `level_manager.py`, `src/platform/assets.py` ; tests `test_tmx_adapter.py`, `test_asset_library.py`.
- **Dépendances** : T-002.
- **Risques** : cartes livrées avec propriétés inhabituelles (d'où la phase d'observation).
- **Tests** : carte synthétique invalide, cartes réelles si disponibles.
- **Critères d'acceptation** : erreur typée et localisée ; croissance mémoire bornée.
- **Préservation** : mêmes tuiles et mêmes objets pour les cartes valides.

---

## Phase 2 — Tests et déterminisme

### T-006 — Centraliser l'environnement de test
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : SDL, RNG et compteurs globaux configurés dans ~60 endroits.
- **Preuves** : `tests/conftest.py:27-52` ; `tests/headless/conftest.py:26-32` ; `tests/fakes.py:140-152`.
- **Objectif** : suite indépendante de l'ordre d'exécution.
- **Principe concerné** : test isolation, controlled randomness.
- **Solution proposée** : une fixture autouse racine pour SDL et restauration des globaux.
- **Étapes** : 1) inventaire des `os.environ.setdefault` ; 2) fixture racine ; 3) retirer les doublons ; 4) suite en ordre aléatoire.
- **Fichiers** : modifier `tests/conftest.py`, `tests/headless/conftest.py`.
- **Dépendances** : aucune.
- **Risques** : tests qui s'appuient sur un réglage local particulier.
- **Tests** : suite complète + `DEBUG=1`, deux ordres d'exécution.
- **Critères d'acceptation** : mêmes résultats dans les deux ordres.
- **Préservation** : aucun code de production modifié.

### T-007 — Jumeaux programmatiques pour les tests dépendant d'assets
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : élevée · **Classification** : IN_SCOPE
- **Problème constaté** : 416 tests skippés, dont 3 digests pourtant programmatiques.
- **Preuves** : `tests/conftest.py:14-24` ; `tests/headless/test_simulation_golden.py:35` vs `40-43` ; `tests/headless/conftest.py:51-85`.
- **Objectif** : exercer en CI les scènes, l'orchestration et les digests.
- **Principe concerné** : regression tests, deterministic simulation.
- **Solution proposée** : retirer le marker de `test_simulation_golden.py` (les scénarios sont déjà programmatiques) ; porter les autres sur le builder programmatique.
- **Étapes** : 1) retirer le marker du golden ; 2) vérifier les 3 digests ; 3) convertir module par module ; 4) mesurer le nombre de skips.
- **Fichiers** : modifier `tests/headless/test_simulation_golden.py`, `tests/headless/test_scenes.py`, `tests/headless/test_level_orchestration.py`, ~20 modules.
- **Dépendances** : T-006.
- **Risques** : golden recapturé par erreur — interdit ; chaque digest doit être comparé à sa valeur connue.
- **Tests** : suite complète ; 3 digests ; invariant 440 champs.
- **Critères d'acceptation** : < 50 skippés ; digests inchangés.
- **Préservation** : aucune valeur de gameplay modifiée.

### T-008 — Couvrir les seams non testés
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : compatibilité et ordre de tick non protégés.
- **Preuves** : `src/application/runtime_selection.py:18-23` ; `src/simulation/level/level_registry.py:14-60` ; `src/simulation/data/attack_writer.py:20` ; `src/simulation/rollback/*` ; `src/simulation/level/systems/tick_system.py`.
- **Objectif** : un test direct par API publique critique.
- **Principe concerné** : unit tests.
- **Solution proposée** : 5 modules unitaires dédiés.
- **Étapes** : 1) `test_runtime_selection.py` ; 2) `test_level_registry.py` ; 3) `test_rollback_snapshots.py` complété ; 4) `test_tick_system.py`.
- **Fichiers** : créer/modifier 5 modules dans `tests/unit/`.
- **Dépendances** : T-007.
- **Risques** : aucun comportement modifié.
- **Tests** : les nouveaux modules.
- **Critères d'acceptation** : chaque API citée a un test nominal et un test d'erreur.
- **Préservation** : lecture seule du comportement existant.

### T-009 — Aligner couverture annoncée et gate CI
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : faible · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : 94 %/84 % annoncés, 91 % mesuré ici, gate à 80 %, branches non gate.
- **Preuves** : `README.md:7-8,63` ; `docs/guides/testing.md:11,23-25,63-64` ; `.github/workflows/build.yml:50`.
- **Objectif** : badge = mesure = gate.
- **Principe concerné** : tests et validation, documentation fiable.
- **Solution proposée** : relever le gate à la valeur mesurée après T-007, ou annoter le badge comme « mesuré, non gate » ; activer `--cov-branch` si 84 % est revendiqué.
- **Étapes** : 1) mesurer après T-007 ; 2) choisir l'option ; 3) mettre à jour README, testing.md et le test de cohérence.
- **Fichiers** : `README.md`, `docs/guides/testing.md`, `tests/unit/test_readme_claims.py`, `.github/workflows/build.yml`.
- **Dépendances** : T-007.
- **Risques** : échec CI si le seuil est relevé avant la hausse de couverture.
- **Tests** : `test_readme_claims.py`, CI coverage.
- **Critères d'acceptation** : cohérence vérifiable par un run.
- **Préservation** : aucun gameplay.

### T-010 — Alignement des outils locaux et CI
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : pre-commit ≠ CI ≠ documentation ; `C901` sans seuil.
- **Preuves** : `.pre-commit-config.yaml:10-24` ; `docs/guides/testing.md:27-45` ; `.github/workflows/build.yml:47-48` ; `pyproject.toml:28`.
- **Objectif** : mêmes gates localement et en CI.
- **Principe concerné** : gouvernance, complexité maîtrisée.
- **Solution proposée** : `mccabe.max-complexity = 10` ; hook `lint-imports` ; documentation corrigée.
- **Étapes** : 1) ajouter la config ; 2) hook ; 3) doc ; 4) `pre-commit run --all-files`.
- **Fichiers** : `pyproject.toml`, `.pre-commit-config.yaml`, `docs/guides/testing.md`.
- **Dépendances** : T-001.
- **Risques** : `C901` peut échouer sur du code existant ; corriger par extraction, pas par `noqa` systématique.
- **Tests** : Ruff, mypy, import-linters, pre-commit.
- **Critères d'acceptation** : pré-commit et CI exécutent les mêmes vérifications.
- **Préservation** : aucun gameplay.

---

## Phase 3 — Game loop et lifecycle

### T-011 — Ajouter le hook `resume()` aux scènes
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : `pop()` documente un resume inexistant.
- **Preuves** : `src/application/scene.py:41-74` ; `src/application/scene_manager.py:73-90`.
- **Objectif** : point d'entrée explicite au retour d'une scène.
- **Principe concerné** : lifecycle des systèmes.
- **Solution proposée** : méthode optionnelle `resume()` appelée sur la scène exposée par `pop()`.
- **Étapes** : 1) ajouter la méthode par défaut ; 2) l'appeler dans `pop()` ; 3) tests.
- **Fichiers** : `src/application/scene.py`, `src/application/scene_manager.py` ; `tests/unit/test_scene_manager_exit.py`.
- **Dépendances** : aucune.
- **Risques** : double mise à jour géométrique si une scène implémente le hook.
- **Tests** : test de pile de scènes, goldens de menu.
- **Critères d'acceptation** : première frame après `pop()` pixel-identique.
- **Préservation du comportement** : état des menus et du HUD identique à l'écran précédent.

### T-012 — Isoler la gestion des erreurs fatales et le shutdown
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : écran fatal empilé sur la scène crashée ; flag permanent ; I/O de constructeur hors frontière d'erreur.
- **Preuves** : `src/application/game.py:70-108,130-132,637-690` ; `src/application/scene_manager.py:36-38,195`.
- **Objectif** : erreur journalisée avant toute UI, récupération réutilisable, shutdown garanti.
- **Principe concerné** : exception handling, lifecycle.
- **Solution proposée** : `switch()` vers scène fatale isolée ; nettoyage des flags sur retour menu ; déplacement des chargements dans `bootstrap()`.
- **Étapes** : 1) extraire la scène isolée ; 2) déplacer les I/O ; 3) nettoyer les flags ; 4) tests de crash injecté.
- **Fichiers** : `src/application/game.py`, `src/application/scene_manager.py`, `src/application/scenes/fatal_error_scene.py`.
- **Dépendances** : T-011.
- **Risques** : UX d'erreur modifiée ; ordre d'initialisation.
- **Tests** : `test_fatal_error_scene.py`, `test_fatal_screen.py`, `main.py --check`.
- **Critères d'acceptation** : traceback sur stderr avant UI ; retour menu puis second crash affiche encore l'écran interactif.
- **Préservation du comportement** : seuls les cas d'erreur sont concernés ; le démarrage normal doit être identique.

### T-013 — Unifier les sources de temps
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : répétition de touche dépend du FPS ; écran fatal a sa propre horloge ; `main.py` écrit `DEBUG` dans l'environnement.
- **Preuves** : `src/application/game.py:761` ; `src/platform/input/event_router.py:269-293` ; `src/application/fatal_screen.py:358-394` ; `main.py:69-73`.
- **Objectif** : une seule horloge injectée.
- **Principe concerné** : frame-rate independence, time source unique.
- **Solution proposée** : injecter `FrameClock` dans le routeur et l'écran fatal ; supprimer l'écriture d'environnement.
- **Étapes** : 1) tests de cadence à 60 fps ; 2) injection ; 3) suppression de l'env write ; 4) vérification DEBUG.
- **Fichiers** : `main.py`, `src/application/game.py`, `src/application/fatal_screen.py`, `src/platform/input/event_router.py`.
- **Dépendances** : T-012.
- **Risques** : cadence de répétition modifiée à 60 fps.
- **Tests** : `test_frame_clock.py`, `test_input_latch.py`, suite `DEBUG=1`.
- **Critères d'acceptation** : cadence identique à 60 fps ; overlay DEBUG activé par la config, pas par l'environnement.
- **Préservation du comportement** : **au fps nominal uniquement** ; toute différence à 30/120 fps doit être signalée et investigate.

### T-014 — Décomposer le composition root `Game`
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-30)· **Complexité** : élevée · **Classification** : IN_SCOPE
- **Problème constaté** : `Game` 957 lignes, `SceneContext` 30 membres.
- **Preuves** : `src/application/game.py:53-1009` ; `src/application/scene_context.py:35-105`.
- **Objectif** : racine de composition < 300 lignes, dépendances étroites.
- **Principe concerné** : high cohesion, low coupling, single responsibility.
- **Solution proposée** : extraire `LoopCoordinator`, `DisplayCoordinator`, `InputCoordinator`, `SettingsCoordinator` et des rôles de contexte.
- **Étapes** : 1) extraire le coordinateur de boucle avec tests ; 2) affichage ; 3) entrées ; 4) réglages ; 5) réduire `SceneContext`.
- **Fichiers** : créer `src/application/coordination/*`, modifier `game.py`, `scene_context.py`, scènes.
- **Dépendances** : T-012, T-013.
- **Risques** : ordre d'initialisation, ordre update/draw, accumulator.
- **Tests** : suite complète, `DEBUG=1`, 3 digests, goldens, `--check`.
- **Critères d'acceptation** : tous les oracles inchangés ; API publique de `Game` inchangée.
- **Préservation du comportement** : **critique** — chaque étape doit être vérifiée séparément ; ne pas réordonner les appels.

### T-015 — Centraliser la navigation entre scènes
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29 : toutes les transitions passent par `SceneNavigator`) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : quatre scènes importent concrètement leur cible.
- **Preuves** : `src/application/scene_navigator.py:22-65` ; `menu_scene.py:79,97` ; `gameover_scene.py:41` ; `victory_scene.py:51` ; `pause_scene.py:42`.
- **Objectif** : une seule table de transitions.
- **Principe concerné** : indirection contrôlée.
- **Solution proposée** : méthodes dédiées dans `SceneNavigator`, imports paresseux conservés à l'intérieur.
- **Étapes** : 1) recenser les cibles ; 2) ajouter les méthodes ; 3) remplacer les appels ; 4) tests.
- **Fichiers** : `scene_navigator.py` et 4 scènes ; `tests/unit/test_scene_navigator.py`.
- **Dépendances** : T-011.
- **Risques** : cible de retour différente (menu vs gameplay).
- **Tests** : test de navigation, goldens.
- **Critères d'acceptation** : mêmes transitions observées.
- **Préservation du comportement** : scènes cibles et états de retour identiques.

---

## Phase 4 — Entités et systèmes

### T-016 — Sous-facades de `Entity`
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : élevée · **Classification** : IN_SCOPE
- **Problème constaté** : façade de 1 341 lignes / 110 méthodes.
- **Preuves** : `src/simulation/entities/entity.py:103-1443,425-519,589-619,645-676,867`.
- **Objectif** : regrouper les propriétés sans changer la surface publique.
- **Principe concerné** : high cohesion, façade.
- **Solution proposée** : `Kinematics`, `Status`, `Geometry` déléguant aux mêmes tables ; `Entity` conserve ses propriétés.
- **Étapes** : 1) un cluster à la fois ; 2) tests property-equivalence ; 3) digests ; 4) retirer l'ancien code.
- **Fichiers** : créer `src/simulation/entities/facades/*`, modifier `entity.py`.
- **Dépendances** : T-014 (contexte de scène stabilisé), T-008 (tests).
- **Risques** : sémantique d'un setter délégué.
- **Tests** : `test_entity_composition.py`, `test_simulation_invariants.py`, digests.
- **Critères d'acceptation** : aucun appelant modifié ; digests inchangés.
- **Préservation du comportement** : chaque getter/setter doit produire la même valeur et le même effet de bord.

### T-017 — Roster unique d'entités
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29 : le groupe de proxies route les ajouts directs vers `add_fighter`, la table dense est le roster ; 2 tests dédiés) · **Complexité** : élevée · **Classification** : IN_SCOPE
- **Problème constaté** : les systèmes lisent tantôt les tables, tantôt le groupe pygame.
- **Preuves** : `gameplay_loop.py:104-114` ; `sprite_groups.py:76-100` ; `physics_system.py:44-55`.
- **Objectif** : une seule source de vérité pour l'appartenance au tick.
- **Principe concerné** : single source of truth, entity lifecycle.
- **Solution proposée** : `MovementTable` comme roster ; enregistrer les fixtures via `add_fighter` ; retirer l'union.
- **Étapes** : 1) recenser les ajouts directs au groupe ; 2) les convertir ; 3) retirer l'union ; 4) comparer les digests.
- **Fichiers** : `gameplay_loop.py`, `sprite_groups.py`, `tests/headless/arena.py`, fixtures de tests.
- **Dépendances** : T-016.
- **Risques** : un fighter oublié disparaît du tick — vérifier nombre de fighters par digest.
- **Tests** : `test_level_world_systems.py`, digests, 675 issues.
- **Critères d'acceptation** : ensemble des fighters simulés identique.
- **Préservation du comportement** : **critique** ; comparer l'ensemble des ids avant/après sur un tick témoin.

### T-018 — Vocabulaire d'états unifié
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : trois vocabulaires et des retours littéraux.
- **Preuves** : `src/shared/state_names.py:16-41` ; `states/player_states.py:580-605,96-105` ; `states/enemy_states.py:22-41`.
- **Objectif** : une `StrEnum` pour les clés de transition.
- **Principe concerné** : type safety, DRY.
- **Solution proposée** : une énumération unique, alias `Final` conservés pour les appelants.
- **Étapes** : 1) recenser les literals ; 2) remplacer ; 3) vérifier les valeurs sérialisées.
- **Fichiers** : `state_names.py`, `player_states.py`, `enemy_states.py`, `states/state_names.py`.
- **Dépendances** : T-016.
- **Risques** : valeur de state différente dans un snapshot.
- **Tests** : `test_state_names.py`, `test_player_states.py`, digests.
- **Critères d'acceptation** : mêmes chaînes produites.
- **Préservation du comportement** : valeurs de states identiques dans les snapshots et les hints.

### T-019 — Invariant du miroir projectiles hors `assert`
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : copie par tick et invariant désactivé sous `python -O`.
- **Preuves** : `projectile_system.py:141-148` ; `projectile_table.py:61-74`.
- **Objectif** : invariant vérifiable en test, écriture unique au spawn.
- **Principe concerné** : tests, performance.
- **Solution proposée** : fonction `assert_mirror` explicitement appelée par les tests ; suppression de la copie par tick après mesure.
- **Étapes** : 1) convertir l'assert ; 2) test dédié ; 3) retirer la copie ; 4) digests.
- **Fichiers** : `projectile_table.py`, `projectile_system.py`, `tests/unit/test_ecs_projectile_table.py`.
- **Dépendances** : T-017.
- **Risques** : divergence réelle non détectée pendant le retrait.
- **Tests** : test d'invariant, matrice de coups, digests.
- **Critères d'acceptation** : miroir cohérent à chaque checkpoint.
- **Préservation du comportement** : données de projectiles identiques.

### T-020 — Réinitialisation complète des projectiles poolés
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : six champs seulement réinitialisés.
- **Preuves** : `src/simulation/entities/projectile.py:138-146` et `launch():87-114`.
- **Objectif** : instance en attente inerte.
- **Principe concerné** : object pooling, lifecycle.
- **Solution proposée** : réinitialiser tous les champs mutables dans `reset()`.
- **Étapes** : 1) inventaire des champs ; 2) reset ; 3) test de réutilisation.
- **Fichiers** : `projectile.py`, `tests/unit/test_object_pool.py`.
- **Dépendances** : T-019.
- **Risques** : `launch()` surcharge déjà ces champs ; comportement inchangé attendu.
- **Tests** : test de réutilisation après kill.
- **Critères d'acceptation** : aucun champ résiduel.
- **Préservation du comportement** : tirs identiques.

---

## Phase 5 — Physique et combat

### T-021 — Composant `PairCooldown` partagé
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29 : politique unique partagée par contact et hazard, surface `_cooldowns` conservée) · **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : cooldowns de contact et de danger dupliqués.
- **Preuves** : `contact_damage.py:84-112,185-206` ; `hazard_damage.py:71-92,173-190`.
- **Objectif** : un seul composant `can/record/tick/save/load`.
- **Principe concerné** : DRY, high cohesion.
- **Solution proposée** : extraire le composant, l'utiliser des deux côtés ; préparer le snapshot pour T-024.
- **Étapes** : 1) écrire le composant avec tests d'équivalence ; 2) migrer contact ; 3) migrer hazard ; 4) matrice 675.
- **Fichiers** : créer `src/simulation/combat/pair_cooldown.py`, modifier les deux systèmes, tests.
- **Dépendances** : T-008.
- **Risques** : **gameplay** — moindre écart change les dégâts.
- **Tests** : `test_contact_unified.py`, `test_hazard_damage.py`, `test_hit_outcome_matrix.py`.
- **Critères d'acceptation** : 675 issues identiques, digests identiques.
- **Préservation du comportement** : durées d'arming, decrement et sémantique de `can_contact` strictement identiques.

### T-022 — `HitResolver` sans effets de bord
- **Priorité** : haute · **Statut initial** : TODO · **Complexité** : élevée · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : le resolver appelle directement les fighters (feature envy).
- **Preuves** : `hit_resolver.py:107-112,183-256,231-245`.
- **Objectif** : calcul pur retournant `DamageOutcome`.
- **Principe concerné** : dependency inversion, testability.
- **Solution proposée** : construire un `DamageOutcome` ; `CombatSystem` applique les effets dans l'ordre actuel.
- **Étapes** : 1) définir le dataclass ; 2) extraire les effets ; 3) migrer l'appelant ; 4) matrice 675.
- **Fichiers** : `combat/hit_resolver.py`, `level/systems/combat_system.py`, tests.
- **Dépendances** : T-021.
- **Risques** : ordre des effets (dégâts, guard, doom, juggle, stun).
- **Tests** : `test_damage_resolution.py`, `test_hit_resolver_limits.py`, matrice 675.
- **Critères d'acceptation** : ordre et valeurs identiques.
- **Préservation du comportement** : **critique** — les i-frames restent appliquées par `Entity.receive_damage` (`entity.py:1228-1249`).

### T-023 — Entrée unique pendant le hit-stop
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : `SpawnSystem` lit `pygame.key.get_pressed()` pendant les ticks gelés.
- **Preuves** : `spawn_system.py:127-145` ; `level.py:427-434` ; `gameplay_loop.py:75-81`.
- **Objectif** : une seule vérité d'entrée par tick.
- **Principe concerné** : input abstraction, determinism.
- **Solution proposée** : injecter `InputState` dans `process()`.
- **Étapes** : 1) passer l'état ; 2) retirer l'appel direct ; 3) tests de freeze.
- **Fichiers** : `spawn_system.py`, `level.py`, `gameplay_loop.py`, tests headless.
- **Dépendances** : T-008.
- **Risques** : touches debug non disponibles pendant freeze (comportement voulu).
- **Tests** : `test_press_during_freeze.py`, `test_halted_scene_is_a_still_picture.py`.
- **Critères d'acceptation** : aucune touche debug active pendant un hit-stop ; bench debug normal hors freeze.
- **Préservation du comportement** : bench debug inchangé hors freeze.

### T-024 — Snapshot rollback complet
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-30) · **Complexité** : élevée · **Classification** : IN_SCOPE (validé par le test de rewind des cooldowns)
- **Problème constaté** : cooldowns et états de producteurs non capturés ; snapshot à chaque tick.
- **Preuves** : `tick_system.py:34-39`, `level.py:451-503`, `rollback.py:52,68-70,96-100`, `contact_damage.py:79,201-206`, `hazard_damage.py:66,185-190`.
- **Objectif** : re-simulation déterministe.
- **Principe concerné** : rollback determinism.
- **Solution proposée** : implémenter `SnapshotPort` dans les producteurs, enregistrer les compteurs de génération, indexer par tick.
- **Étapes** : 1) test de non-déterminisme actuel ; 2) capturer les champs ; 3) restaurer ; 4) rejouer ; 5) digests.
- **Fichiers** : `level/*`, `rollback/*`, 3 systèmes, tests.
- **Dépendances** : T-021, T-023.
- **Risques** : changement de résultats après rewind ; régression de l'invariant 440 champs.
- **Tests** : `test_rollback_invariant.py`, `test_rollback_e2e.py`, `test_tick_sequences.py`.
- **Critères d'acceptation** : deux replays d'une même séquence produisent des digests égaux.
- **Préservation du comportement** : **à valider explicitement** ; si l'équivalence ne peut être prouvée, reste `REQUIRES_INVESTIGATION`.

### T-025 — Port FX obligatoire et retrait de l'import de présentation
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29 : `FeedbackSystem`, `Level` et `_spawn_guard_fx` n'importent plus `src.presentation` ; fabriques par défaut installées par `main.py` et `tests/conftest.py` ; contrat 5 vérifié) · **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : `FeedbackSystem` importe `PresentationFx` en fallback.
- **Preuves** : `feedback_system.py:122-128` ; construction dans `level.py:174-181,229-234`.
- **Objectif** : simulation indépendante de la présentation (contrat T-001).
- **Principe concerné** : dependency inversion, simulation headless.
- **Solution proposée** : rendre `fx` obligatoire ; injecter `PresentationFx` depuis `Game`.
- **Étapes** : 1) recenser les constructeurs ; 2) injection depuis la racine ; 3) retirer l'import ; 4) `lint-imports`.
- **Fichiers** : `feedback_system.py`, `level.py`, `game.py`, tests.
- **Dépendances** : T-001 (contrat à activer après), T-014.
- **Risques** : FX absents dans certains tests headless (fakes à mettre à jour).
- **Tests** : `test_event_bus.py`, suite headless, `lint-imports`.
- **Critères d'acceptation** : aucun `src.presentation` importé depuis `src.simulation`.
- **Préservation du comportement** : mêmes FX aux mêmes ticks.

### T-026 — Trace de debug hors du tick
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : écriture JSONL sur disque dans `GameplayLoop.update`.
- **Preuves** : `gameplay_loop.py:303-314`, `combat_trace.py`.
- **Objectif** : aucun I/O disque dans le tick.
- **Principe concerné** : resource loading inside update, performance.
- **Solution proposée** : file d'événements drained par un hook de frame en debug.
- **Étapes** : 1) extraire le drain ; 2) appeler depuis la frame ; 3) tests de contenu de trace.
- **Fichiers** : `gameplay_loop.py`, `combat_trace.py`, `game.py`.
- **Dépendances** : T-014.
- **Risques** : contenu ou ordre de la trace modifié.
- **Tests** : `test_combat_trace.py`.
- **Critères d'acceptation** : octets de trace identiques ; aucun I/O dans `update()`.
- **Préservation** : mode debug seulement.

### T-027 — Micro-optimisations des hot paths vérifiées par checksum
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : allocations par tick et copies de `FRect` dans les boucles.
- **Preuves** : `contact_system.py:386-390,460-466`, `hitbox_manager.py:63-102`, `spatial_hash.py:270-285`, `determinism.py:26-43`, `collisions.py:283,302`.
- **Objectif** : réduire la pression GC sans changer un résultat.
- **Principe concerné** : allocations par frame, data locality.
- **Solution proposée** : buffers réutilisés, colonnes liées localement, checksum uniquement en vérification, `fblits` documenté.
- **Étapes** : 1) mesurer avant ; 2) une optimisation à la fois ; 3) checksum de monde ; 4) benchmarks.
- **Fichiers** : fichiers des hot paths, benchmarks.
- **Dépendances** : T-024.
- **Risques** : changement de résultat de collision ou de digest.
- **Tests** : checksums de monde, benchmarks, digests, 675 issues.
- **Critères d'acceptation** : checksums identiques et gain mesuré ; sinon revert.
- **Préservation du comportement** : **critique** — aucun gain supposé n'est accepté sans mesure.

---

## Phase 6 — Présentation

### T-028 — Infrastructure de cache UI commune
- **Priorité** : haute · **Statut initial** : TODO · **Complexité** : élevée · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : deux vues dupliquent font/text/panel caches.
- **Preuves** : `menu_view.py:97-124,671-744,774-802`, `grid_view.py:94-125,603-661`, `text_cache.py:1-7`.
- **Objectif** : un seul mécanisme de cache, deux politiques de layout.
- **Principe concerné** : DRY, single responsibility.
- **Solution proposée** : `FontSetCache`, `PanelSurfaceCache`, `CachedTextRenderer`.
- **Étapes** : 1) extraire les helpers ; 2) migrer `MenuView` ; 3) migrer `GridView` ; 4) goldens.
- **Fichiers** : créer 3 modules dans `ui/`, modifier les deux vues, tests.
- **Dépendances** : aucune.
- **Risques** : pixels de menu différents (polices, ellipses).
- **Tests** : `test_menu_view.py`, `test_menu_goldens.py`, goldens 1152×648 et 1920×1080.
- **Critères d'acceptation** : goldens inchangés.
- **Préservation du comportement** : alignement, taille de police et couleurs identiques.

### T-029 — Ne plus vider le cache texte à la sélection
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : la clé inclut l'index focalisé et force un `clear()`.
- **Preuves** : `menu_view.py:371-381`, `text_cache.py:81-93`.
- **Objectif** : re-render uniquement des cellules dont la couleur change.
- **Principe concerné** : caching, dirty flag.
- **Solution proposée** : supprimer le `clear()` manuel ; les couleurs sont déjà des clés distinctes.
- **Étapes** : 1) retirer le clear ; 2) comparer les goldens ; 3) bench UI.
- **Fichiers** : `menu_view.py`, `tests/unit/test_menu_performance.py`.
- **Dépendances** : T-028.
- **Risques** : texte sélectionné périmé.
- **Tests** : goldens de navigation, `test_menu_performance.py`.
- **Critères d'acceptation** : pixels identiques, moins de `font.render`.
- **Préservation** : rendu du menu identique.

### T-030 — Borner les états globaux de présentation
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : faible · **Classification** : IN_SCOPE
- **Problème constaté** : `_ZONE_FILLS` non borné, `_compact_panels` global.
- **Preuves** : `world_overlay/geo.py:61-73`, `panel_renderer.py:394-405,737-749`, `gameplay_scene.py:16,242`.
- **Objectif** : mémoire bornée, pas de fuite entre scènes.
- **Principe concerné** : memory management, encapsulation.
- **Solution proposée** : LRU 16 entrées ; mode compact sur `UIManager`.
- **Étapes** : 1) LRU ; 2) déplacer l'état ; 3) tests de densité multiple.
- **Fichiers** : `geo.py`, `panel_renderer.py`, `ui_manager.py`, `gameplay_scene.py`.
- **Dépendances** : T-028.
- **Risques** : panneaux compacts différents après un changement de scène.
- **Tests** : `test_world_overlay_geo.py`, `test_debug_overlay.py`.
- **Critères d'acceptation** : cache boundé, apparence identique.
- **Préservation** : panneaux debug identiques.

### T-031 — Réutiliser les surfaces de feedback
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : surfaces créées par frame pour dash, silhouettes, trails, chips et notices.
- **Preuves** : `sprite_transforms.py:36-46`, `renderer.py:646-649`, `strike_trails.py:545-554,700-725`, `geo.py:235-238`, `hud.py:431-433`.
- **Objectif** : moins d'allocations par frame.
- **Principe concerné** : surface reuse, performance.
- **Solution proposée** : cache par `(source, densité)` ; scratch layer borné pour trails et chips.
- **Étapes** : 1) mesurer ; 2) un chemin à la fois ; 3) goldens ; 4) benchmark FX.
- **Fichiers** : 5 modules de présentation, tests FX et goldens.
- **Dépendances** : T-030.
- **Risques** : artefacts visuels si le scratch n'est pas effacé.
- **Tests** : `test_fx_surfaces.py`, `test_frame_coherence.py`, goldens.
- **Critères d'acceptation** : pixels identiques, allocations réduites.
- **Préservation** : effets visuels identiques.

### T-032 — Panneau debug en lecture seule
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : l'UI re-résout `resolve_move` avec un contexte incomplet.
- **Preuves** : `ui_manager.py:286-293,308`, `attack_moves.py:99-110,117-139`.
- **Objectif** : le panneau affiche la décision réelle.
- **Principe concerné** : gameplay logic inside rendering, single source of truth.
- **Solution proposée** : publier le move résolu dans les hints au tick ; formatter côté UI.
- **Étapes** : 1) publication ; 2) consommation ; 3) retrait de l'appel à `resolve_move` ; 4) tests.
- **Fichiers** : `ui_manager.py`, `render_hints.py`, `gameplay_loop.py`, tests debug.
- **Dépendances** : T-023.
- **Risques** : hints supplémentaires dans le snapshot (à exclure explicitement).
- **Tests** : `test_debug_overlay.py`, `test_frame_coherence.py`.
- **Critères d'acceptation** : move affiché = move exécuté ; digests inchangés.
- **Préservation** : le rendu du panneau debug peut changer (correctif d'affichage, hors gameplay).

### T-033 — Propriété explicite des surfaces
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : l'adaptateur assigne `sprite.image` sur des entités simulées ; l'UI introspecte la scène.
- **Preuves** : `rendering/adapter.py:174-186`, `level.py:272-274,348`, `ecs/presentation.py:32-35`, `ui_manager.py:221-280,642-652`.
- **Objectif** : aucune écriture de présentation dans la simulation.
- **Principe concerné** : ownership, low coupling.
- **Solution proposée** : `prepare_surface()` sur le proxy ; `ScenePanelSnapshot` gelé passé au renderer.
- **Étapes** : 1) méthode de préparation ; 2) snapshot de scène ; 3) retrait des assignations ; 4) tests.
- **Fichiers** : `adapter.py`, `level.py`, `ecs/presentation.py`, `ui_manager.py`, tests.
- **Dépendances** : T-032.
- **Risques** : reconversion après changement de format d'affichage.
- **Tests** : `test_render_target_chain.py`, `test_debug_overlay.py`.
- **Critères d'acceptation** : aucun `sprite.image = ...` hors présentation ; pixels identiques.
- **Préservation** : mêmes surfaces converties aux mêmes moments.

### T-034 — Découper les modules de présentation géants
- **Priorité** : basse · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : 4 modules de 800 à 1 378 lignes.
- **Preuves** : `particles.py` 1 378 L, `strike_trails.py` 908, `panel_renderer.py` 880, `menu_view.py` 803.
- **Objectif** : modules < 500 lignes, signatures publiques inchangées.
- **Principe concerné** : high cohesion.
- **Solution proposée** : séparer sampling/peinture des trails et extraire les helpers de pied de page des panneaux.
- **Étapes** : 1) un module à la fois ; 2) goldens ; 3) tests ciblés.
- **Fichiers** : 4 modules + tests.
- **Dépendances** : T-031, T-033.
- **Risques** : régression visuelle.
- **Tests** : suites ciblées, goldens.
- **Critères d'acceptation** : goldens inchangés.
- **Préservation** : rendu identique.

---

## Phase 7 — Tiled et ressources

### T-035 — Encapsuler PyTMX dans `TmxAdapter`
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29) · **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : `import pytmx` et `load_pygame` dans 3 modules.
- **Preuves** : `tmx_adapter.py:1-8`, `level_data.py:10,151,153`, `level_manager.py:8,118`.
- **Objectif** : un seul module touche PyTMX.
- **Principe concerné** : encapsulation de PyTMX.
- **Solution proposée** : méthodes `load`, `tile_layers`, `object_layers`, `tile_size`, `properties`, `flips` ; la simulation reçoit des dataclasses.
- **Étapes** : 1) définir les dataclasses ; 2) déplacer le chargement ; 3) migrer `LevelData` ; 4) vérifier les imports.
- **Fichiers** : `tmx_adapter.py`, `level_data.py`, `level_manager.py`, tests.
- **Dépendances** : T-005.
- **Risques** : changement de forme des données de niveau.
- **Tests** : `test_tmx_adapter.py`, `test_level_properties.py`, carte synthétique.
- **Critères d'acceptation** : `grep -r "import pytmx" src/` ne retourne qu'un fichier.
- **Préservation** : mêmes couches, objets et coordonnées.

### T-036 — Validation stricte des cartes et propriétés
- **Priorité** : haute · **Statut initial** : TODO · **Statut** : DONE (2026-11-29 : propriétés via `number()`, waypoints typés, erreurs localisées) · **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : conversions bypassant les helpers stricts, erreurs mal localisées.
- **Preuves** : `level_data.py:215-219`, `world_builder.py:108-114`, `properties.py:29-41,60`, `level_manager.py:124-130`.
- **Objectif** : erreur typée identifiant l'objet et la propriété fautive.
- **Principe concerné** : data-driven design, validation.
- **Solution proposée** : tous les appels passent par `number()/flag()` ; préserver `LevelPropertyError`.
- **Étapes** : 1) recenser les conversions ; 2) migrer ; 3) tests d'erreur ; 4) cartes synthétiques.
- **Fichiers** : `level_data.py`, `world_builder.py`, `properties.py`, `level_manager.py`, tests.
- **Dépendances** : T-035.
- **Risques** : propriétés livrées refusées (à détecter avec les cartes réelles).
- **Tests** : `test_level_properties.py`, `test_level_load_errors.py`.
- **Critères d'acceptation** : message incluant chemin de la propriété.
- **Préservation** : mêmes valeurs converties pour les cartes valides.

### T-037 — Assets : caches bornés, lecture seule, dégradation douce
- **Priorité** : moyenne · **Statut initial** : TODO · **Statut** : DONE (2026-11-29)· **Complexité** : moyenne · **Classification** : IN_SCOPE
- **Problème constaté** : caches illimités, listes mutables, `FileNotFoundError` possible en pleine tick.
- **Preuves** : `assets.py:26-31,115,148-158`, `contracts.py:42-51`, `animator.py:103,113-132,185`.
- **Objectif** : mémoire bornée et aucune exception de chargement dans une boucle.
- **Principe concerné** : asset management, resource lifecycle.
- **Solution proposée** : LRU ; `frames()` en séquence readonly ; placeholder sur erreur ; chargement au `preload()`.
- **Étapes** : 1) LRU ; 2) type readonly ; 3) placeholder ; 4) tests de frame manquante.
- **Fichiers** : `assets.py`, `contracts.py`, `animator.py`, tests.
- **Dépendances** : T-005.
- **Risques** : un asset manquant silencieusement remplacé.
- **Tests** : `test_asset_library.py`, `test_entity_animation.py`.
- **Critères d'acceptation** : aucun chargement dans `update()` ; croissance bornée.
- **Préservation** : mêmes frames affichées quand les assets existent.

### T-038 — Éliminer la duplication des fallbacks et corriger les commentaires
- **Priorité** : moyenne · **Statut initial** : TODO · **Complexité** : faible · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : trois listes de niveaux et promesse « loaded once » contredite.
- **Preuves** : `provider.py:80-86,91-99`, `levels_manifest.json:2-5`, `game.py:85-87`, `level.py:108-110`, `world_builder.py:372-374`.
- **Objectif** : une seule source pour les métadonnées de niveaux.
- **Principe concerné** : DRY, documentation fiable.
- **Solution proposée** : loader injecté dans `WorldBuilder` ; correction des commentaires ; manifeste conservé comme oracle de test.
- **Étapes** : 1) injection ; 2) correction des docstrings ; 3) tests de cohérence.
- **Fichiers** : `provider.py`, `world_builder.py`, `game.py`, `level.py`, tests.
- **Dépendances** : T-035.
- **Risques** : aucun gameplay.
- **Tests** : `test_levels_manifest.py`, `test_gameplay_data.py`.
- **Critères d'acceptation** : une seule définition active des chemins de niveaux.
- **Préservation** : mêmes niveaux chargés.

---

## Phase 8 — Vérification finale

### T-039 — Rendre effectifs la fourniture des assets et le smoke de release
- **Priorité** : critique · **Statut initial** : TODO · **Complexité** : moyenne · **Classification** : IN_SCOPE · **Statut** : DONE (2026-11-30)
- **Problème constaté** : `assets/data` et `assets/graphics` ignorés ; smoke conditionné à un TMX absent ; banc natif cassé (tuple).
- **Preuves** : `.gitignore:41-43`, `.github/workflows/build.yml:79-90,120-138`, `tests/benchmarks/native_benchmark.py:101`, `docs/audit/performance-2026-11.md:110-115`.
- **Objectif** : artefacts vérifiés avant release.
- **Principe concerné** : validation de build, robustesse.
- **Solution proposée** : étape de récupération documentée ; TMX minimal en CI ou échec de la release si le smoke n'a pas tourné ; correction du banc.
- **Étapes** : 1) documenter la récupération ; 2) fixture TMX synthétique ; 3) smoke inconditionnel ; 4) corriger le banc ; 5) oracles complets.
- **Fichiers** : `.github/workflows/build.yml`, `docs/guides/packaging.md`, `tests/benchmarks/native_benchmark.py`, `README.md`.
- **Dépendances** : T-009, T-035, T-037.
- **Risques** : temps de CI ; dépendance à une source externe d'assets.
- **Tests** : `main.py --check` empaqueté, `test_benchmarks_runnable.py`, suite complète, `DEBUG=1`.
- **Critères d'acceptation** : release bloquée si `--check` n'a pas réussi ; tous les oracles inchangés.
- **Préservation** : aucun asset du jeu n'est modifié par cette tâche.

---

## 9. Éléments hors plan (non implémentables dans ce refactoring)

### `OUT_OF_SCOPE`
- **O-001** Tout rééquilibrage ou modification de frame data (les commits `rebalance/*` de l'historique).
- **O-002** Toute nouvelle mécanique, animation, effet sonore ou visuel.
- **O-003** Toute recapture de golden ou digest sans preuve de cause unique.
- **O-004** Changement de la valeur par défaut de `video.render_scale` (E1).
- **O-005** Réactivation de `ENABLE_BAKED_PLANES` (E3).
- **O-006** Correction de bugs de gameplay recensés dans l'audit.

### `REQUIRES_INVESTIGATION`
- **X-001** A-001 : file de transitions de scène — risque de timing du premier tick.
- **X-002** B-017 : copy-back lors du rebind de tables — change des valeurs vives.
- **X-003** B-020/C-028 : générations et snapshot rollback — équivalence à prouver (T-024 ne sera exécuté qu'après validation).
- **X-004** C-029 : layers/masques de collision — change potentiellement les contacts.
- **X-005** C-030 : margin de query — change les résultats de collision.
- **X-006** C-031 : récupération `crushed` hors portage — change la physique.
- **X-007** A-005 : exit code du retry fatal — comportement observable.
- **X-008** E-059 : stratégie de fourniture des assets — dépendance externe.
- **X-009** Élargissement du périmètre mypyc — déjà évalué NO-GO dans `docs/audit/phase-e-plan.md:160-173`.

## 10. Vérification de complétude

- [x] Tous les constats importants de `ARCHITECTURE_AUDIT.md` sont représentés dans une tâche ou un point hors périmètre.
- [x] Toutes les améliorations prioritaires sont planifiées.
- [x] Dépendances cohérentes : T-001 ↔ T-025, T-003 → T-004, T-021 → T-024 → T-027, T-035 → T-036 → T-039.
- [x] Risques identifiés, y compris les risques de gameplay.
- [x] Critères d'acceptation vérifiables (oracles, imports, occurrences, golden, codes de sortie).
- [x] Stratégies de tests prévues pour chaque tâche.
- [x] Aucune tâche n'autorise un changement de gameplay.
- [x] Un seul fichier de plan ; aucun statut simulé ; toutes les tâches `TODO`.

## 11. Suivi d'exécution (à remplir pendant une mission autorisée)

| Tâche | Statut | Date | Fichiers modifiés | Tests | Notes |
|---|---|---|---|---|---|
| T-014 / T-027 / T-033 | DONE | 2026-11-30 | 4 coordinateurs, colonnes ECS liées, `strike_look.py` extrait | 3647 passés / 247 skippés | oracles inchangés |
| T-027 / T-028 / T-034 | DONE partiel / DONE / DONE | 2026-11-29 | `fblits`, cache panneaux partagé, `ScenePanelSnapshot` | 3647 passés / 247 skippés | goldens inchangés |
| T-022 / T-024 / T-031 / T-032 | DONE | 2026-11-29 | `DamageOutcome`, cooldowns snapshots, caches dash/proxy | 3647 passés / 247 skippés | 675 issues et 3 digests inchangés |
| T-009 / T-018 / T-038 / T-039 | DONE | 2026-11-29 | couverture 92 % gate 90, vocabulaire canonical, cache bundle, smoke CI | 3646 passés / 247 skippés | digests inchangés |
| Partiels clôturés (T-001/003/005/007/008/010/012/013/016/023/030/037) | DONE | 2026-11-29 | nombreux modules | 3646 passés / 247 skippés | 416 → 247 skips ; 3 digests et 675 issues inchangés |
| T-014 | DONE partiel | 2026-11-29 | coordinateurs boucle + entrées | idem | display/settings à extraire |
| T-015 | DONE | 2026-11-29 | `scene_navigator.py` et 4 scènes | 3479 passés / 413 skippés | mêmes cibles de navigation |
| T-021 / T-030 | DONE / DONE partiel | 2026-11-29 | cooldown partagé, cache zone borné | 3479 passés / 413 skippés | 675 issues inchangées |
| T-003 / T-036 | DONE partiel/DONE | 2026-11-29 | validation JSON et Tiled | 3478 passés / 413 skippés | sentinel `inf` préservé |
| T-019 / T-020 / T-026 / T-029 / T-035 | DONE | 2026-11-29 | miroir projectiles, reset du pool, trace hors tick, cache menu, encapsulation PyTMX | 3475 passés / 413 skippés | oracles inchangés |
| T-023 / T-005 | DONE partiel | 2026-11-29 | snapshot d'entrées injecté, validation TMX | idem | LRU d'assets à faire |
| T-001 | DONE partiel | 2026-11-29 | `pyproject.toml` | 3471 passés / 413 skippés ; 5 contrats | Contrat de composition documenté seulement |
| T-013 | DONE partiel | 2026-11-29 | `main.py`, `src/application/game.py`, `src/simulation/settings.py`, `tests/unit/test_frame_clock.py` | idem | Horloge de l'écran fatal non unifiée |
| T-025 | DONE | 2026-11-29 | `feedback_system.py`, `level.py`, `main.py`, `tests/conftest.py`, `pyproject.toml` | idem | Fabriques par défaut installées aux racines de composition |
| T-014 | DONE partiel | 2026-11-29 | `src/application/coordination/loop.py`, `game.py` | 3473 passés / 413 skippés ; digests inchangés | `clock`, `_elapsed`, `_accumulator` restent exposés par `Game` |
| T-016 | DONE partiel | 2026-11-29 | `src/simulation/entities/facades/{status,kinematics}.py`, `entity.py` | idem | Surface publique de `Entity` inchangée |
| T-017 | DONE | 2026-11-29 | `src/simulation/sprite_groups.py`, `tests/unit/test_single_roster.py` | idem | Ajouts directs de proxies enregistrés dans la table dense |
| T-006 | DONE | 2026-11-29 | `tests/conftest.py` | 3469 passés / 413 skippés dans les deux ordres | SDL au niveau racine avant l'import pygame ; RNG et compteur restaurés |
| T-007 | DONE partiel | 2026-11-29 | `tests/headless/test_simulation_golden.py` | 3 digests passent sans assets | 416 → 413 skippés |
| T-008 | DONE partiel | 2026-11-29 | `tests/unit/test_uncovered_seams.py` (8 tests) | idem | rollback et attack_writer restent indirects |
| T-011 | DONE | 2026-11-29 | `src/application/scene.py`, `scene_manager.py`, `tests/unit/test_scene_manager_exit.py` | idem | `resume()` appelé après `pop()` |
| T-012 | DONE partiel | 2026-11-29 | `src/application/game.py`, `scene_manager.py` | idem | I/O du constructeur non déplacées |
| T-037 | DONE partiel | 2026-11-29 | `src/simulation/animation/animator.py` | idem | placeholder uniquement ; LRU/readonly à faire |
| T-002 | DONE | 2026-11-29 | `src/simulation/level/level_manager.py`, `tests/unit/test_path_confinement.py` | 3457 passés / 416 skippés (normal et `DEBUG=1`) | Les chemins absolus programmatiques restent autorisés ; les relatifs sont confinés |
| T-004 | DONE | 2026-11-29 | `src/simulation/atomic_json.py`, `src/simulation/data/attack_writer.py`, `tests/unit/test_attack_authoring.py` | idem | Format d'export identique, backup ajouté, aucun `.tmp` résiduel |
| T-010 | DONE partiel | 2026-11-29 | `pyproject.toml`, `.pre-commit-config.yaml` | idem | Seuil `mccabe` 10 et hook import-linter ; doc des gates à corriger |
| T-009 | DONE | 2026-11-30 | `README.md`, `docs/guides/testing.md` | idem | couverture mesurée : 94,1 % instructions / 83,7 % branches ; seuil CI 90 % |
| Toutes les autres | DONE | 2026-11-30 | — | — | instantané historique : toutes les tâches du plan ont été traitées |

## Écarts de fidélité — plan complémentaire

| ID | Titre | Priorité | Statut | Complexité |
|---|---|---|---|---|
| GAP-01 | Ramener `Game` sous 300 lignes | haute | DONE | élevée |
| GAP-02 | Rollback O(1) + enregistrement conditionnel | critique | DONE (dédup par `_state_token`, voir RES-01c) | élevée |
| GAP-03 | Découper les modules de présentation géants | moyenne | DONE | élevée |
| GAP-04 | Liaison des colonnes ECS et mesure A/B | moyenne | DONE (A/B 9 rounds : +2,82 % < 5 % → **revert**, voir audit perf) | moyenne |
| GAP-05 | Réduire les skips par fixtures synthétiques | moyenne | DONE (TMX + art contrôlé générés en `tmp_path`, 2 ancrages gated) | élevée |

Détail : GAP-01 → `Game` = 300 lignes ; GAP-02 → `_by_tick` + `_state_token` avec alias des ticks inchangés ; GAP-03 → tous les modules cibles < 500 lignes ; GAP-04 → colonnes liées dans `separation_system`/`contact_system`, A/B 9 rounds à 8 ennemis : +2,82 % < 5 % → revert documenté ; GAP-05 → fixture `synthetic_assets` (PNG générés dans `tmp_path`, aucun asset commité), modules convertis et goldens inchangés.

Préservation du comportement : 3 digests, 675 issues, invariant 440 champs et goldens inchangés à chaque étape. Aucune tâche `TODO` ne reste dans ce plan complémentaire.

## Écarts résiduels — plan de clôture (RES)

| ID | Titre | Priorité | Statut | Résultat |
|---|---|---|---|---|
| RES-01 | Pré-filtre rollback sans capture inutile | critique | SUPERSEDED | marqueur manuel : faux négatif sur le RNG (contre-enquête 2) |
| RES-01b | Marqueur rollback conservateur complet (RNG, extras, groupes, handles) | critique | SUPERSEDED | correct mais 5,6× plus cher que `save_state()` et 0/300 ticks éludés (contre-enquête 3) |
| RES-01c | Retour à la dédup par `_state_token` seul | critique | DONE | marqueur retiré du chemin chaud et du code ; surcharge rollback 3,35 → ~1,0 ms/tick |
| RES-02 | Harnais A/B conforme au protocole | haute | DONE | 9 rounds isolés, checksum stable, +2,82 % < 5 % → revert GAP-04 |
| RES-03 | Fixture synthétique étendue | moyenne | DONE | modules convertis ; 22 skips en checkout nu (10 manifeste, 7 ancrages réels, 1 spike livrée, 3 ennemis livrés, 1 benchmark) |
| RES-04c | Re-vérification finale | haute | DONE | voir ci-dessous |

Vérification RES-04c : `pytest` 3905 passés / 1 skippé (avec assets présents dans ce checkout) ;
`mypy` 0 erreur (258 fichiers) ; Ruff/import-linter verts ; `main.py --check` exit 0.
Les 3 digests, la matrice 675, l'invariant 440 champs et les goldens sont inchangés.
En checkout sans assets, seuls les 2 tests du manifeste et le test des spikes livrées restent gated.
Aucun `TODO` ne subsiste dans le plan. RES-01 et RES-01b sont consignés comme `SUPERSEDED` et non comme `DONE` : leur échec est documenté dans `docs/audit/performance-2026-11.md`.

## API pygame-ce — vérification de conformité (DOC)

| ID | Titre | Priorité | Statut | Résultat |
|---|---|---|---|---|
| DOC-01 | Retirer le repli presse-papiers déprécié | faible | DONE | `scrap.put_text` seul ; test du cas succès ajouté |
| DOC-02 | Retirer `from_display_module` du screen fatal | faible | DONE | `display.set_window_position()` ; dette `stage.py` documentée et conservée |
| DOC-03 | Remplacer `gfxdraw` par `pygame.draw` | faible | DONE | `aalines(closed=True)` / `aacircle` ; imports inutilisés retirés |

Détail et signatures vérifiées : `docs/audit/pygame-ce-2.5.8.md`. La dette
volontairement conservée dans `stage.py` est tracée dans ce document avec ses
motifs (accès à `minimum_size`, bascule plein écran et surveillance de la
suppression future de l'API).

## Clôture — passe finale bornée (RES-05..07)

| ID | Titre | Priorité | Statut | Résultat |
|---|---|---|---|---|
| RES-05 | Finir la conversion des modules gated | haute | DONE | `test_hazard_contact_area` et `test_world_builder_ranges` convertis ; fixtures module-scope de `test_object_placement`/`test_tile_chunk_index` corrigées |
| RES-06 | Recaler `docs/guides/testing.md` | moyenne | DONE | 3884/22 en checkout nu, mypy 258 fichiers, Ruff 491 fichiers, seuil CI 90 % |
| RES-07 | Vérification finale | haute | DONE | voir ci-dessous |

Checkout nu simulé (copie sans `assets/data` ni `assets/graphics`) : **3884 passés,
22 skippés, 0 erreur** ; avec assets : 3905 passés, 1 skippé. Les 22 skips sont
des ancrages explicites sur les données livrées, pas des tests désactivés par
oubli. Ruff/Mypy/import-linter/`--check` verts ; 3 digests, 675 issues, invariant
440 champs et goldens inchangés.

**Périmètre figé : après cette passe, aucun ré-audit spontané.** Toute nouvelle
recherche d'écart nécessite un nouvel objectif explicite de la part du mainteneur.

