# Standards d'ingénierie logicielle — Knightrock

> **Statut : proposition.** Règles à appliquer lors du refactoring autorisé et
> pour les développements ultérieurs. Ce document ne constate pas qu'elles sont
> déjà respectées : voir [`ARCHITECTURE_AUDIT.md`](ARCHITECTURE_AUDIT.md).
> Aucun outil n'a été installé et aucune configuration modifiée pendant l'audit.

## 1. Principe directeur : préservation du comportement

1. Une modification est interne ou n'est pas acceptée : structure, noms et
   responsabilités peuvent changer, pas les résultats d'une tick, d'un combat,
   d'une animation ou d'un rendu.
2. Un changement à la fois, avec exécution des oracles après **chaque** changement :
   - 3 digests de simulation (`tests/headless/test_simulation_golden.py`) ;
   - matrice des 675 issues de coups (`tests/golden/hit_outcomes.json`) ;
   - invariant à 440 champs de snapshot ;
   - goldens PNG de menu, cible de rendu et overlay ;
   - `tests/unit/test_readme_claims.py`, `python main.py --check` ;
   - suite complète **et** suite `DEBUG=1`.
3. Un golden ou digest n'est jamais recapturé sans preuve de cause unique :
   un changement, un diff lu et expliqué, ancienne valeur reproduite par revert.
4. Un bug de gameplay est documenté mais exclu (`OUT_OF_SCOPE`) : aucun
   rééquilibrage, nouvelle mécanique ou « correction » de sensation de jeu.

## 2. Conventions Python

| Sujet | Règle |
|---|---|
| Version | Python ≥ 3.14, `target-version = "py314"`. |
| Style | `ruff format` (guillemets doubles, 100 colonnes), `ruff check` avec `E,F,W,I,UP,B,C4,C901,SIM,N`. |
| Complexité | `C901` actif ; fixer `mccabe.max-complexity = 10`, chaque dérogation justifiée par un commentaire. |
| Typage | `mypy src main.py tools` strict (`disallow_untyped_defs`, `disallow_incomplete_defs`) bloquant ; aucune signature partiellement annotée, aucun override de module. |
| Nouveau code | 100 % annoté ; `Any` uniquement aux frontières dynamiques (pygame, PyTMX brut), converti immédiatement en type de domaine. |
| Données | `dataclass(frozen=True)` pour config et frame data ; `StrEnum` pour identifiants textuels (états, factions, types de box). |
| Contrats | `typing.Protocol` pour les ports ; injection explicite plutôt que `getattr(x, name, default)` tolérant un double incomplet. |
| Nommage | `snake_case` modules/fonctions, `PascalCase` classes, `MAJUSCULES` constantes ; port `XxxPort`, implémentation `XxxAdapter` / `PresentationXxx`. |
| Docstrings | intention + raison de la règle ; l'historique va dans `docs/`. |
| Commentaires | expliquent un invariant, jamais ce que le code dit ; aucun `TODO`/`FIXME` sans suivi. |

**Interdit dans le nouveau code** : `except Exception` sans journalisation ni
conversion en erreur de domaine ; `globals()[...] = ...` ; lecture de
`os.environ` hors de la couche d'assemblage ; import de `pygame` dans une règle
pure ; `import *` ; mutation d'une surface partagée par un appelant.

## 3. Responsabilités et règles de dépendance

Hiérarchie conservée : `shared` (noyau) → `platform`/`simulation`/`presentation`
→ `application` (racine de composition). Matrice complète dans
[`ARCHITECTURE.md`](ARCHITECTURE.md#5-frontières-et-dépendances-autorisées).

Règles complémentaires :

- `src.application` est le seul endroit autorisé à composer les couches et à
  lire la configuration d'environnement.
- Aucun chargement de ressource, allocation de surface ou accès matériel dans
  une boucle de simulation.
- Aucune règle de jeu dans un renderer, une vue ou un panneau de debug.
- Pygame confiné aux adaptateurs et aux types géométriques partagés.
- PyTMX confiné à `simulation/level/tmx_adapter.py`.
- Dépendances explicites ; singleton uniquement à la racine, ailleurs injecté.
- Un import circulaire se résout en déplaçant le contrat dans `shared`, jamais
  par un import local permanent.

## 4. Erreurs, robustesse et sécurité

1. **Erreurs de domaine** : donnée externe invalide → erreur typée avec chemin
   du champ (`DataValidationError`, `LevelPropertyError`), convertie en message
   utilisateur par l'application.
2. **Ne jamais masquer la cause** : pas de `except Exception` transformant une
   erreur de propriété en « cannot be loaded » ; journaliser avec contexte.
3. **Écriture atomique** : un seul helper (tempfile unique, `fsync`, backup,
   nettoyage) pour sauvegarde, réglages et export d'attaques.
4. **Frontière de confiance** : tout chemin lu dans une donnée passe par
   `confined_resource_path` (symlinks résolus) ; `resource_path` reste réservé
   aux chemins construits par le code.
5. **Données externes** : JSON borné en taille/profondeur, nombres finis
   uniquement, clés d'identifiant canoniques, propriétés Tiled converties par
   les helpers stricts, dimensions de carte bornées, noms de calques uniques.
6. **XML/TMX** : refus des entités, limite de taille, ressources référencées
   validées avant PyTMX. Évaluer `defusedxml` sans l'installer maintenant.
7. **Entrées** : codes de touche persistés bornés ; listes de sauvegarde
   plafonnées ; ids de niveau filtrés par le registre.
8. **Journalisation** : configurée une fois dans `main.py`, un logger par
   module, pas de `print` en production, traceback complet avant toute UI.
9. **Cycle de vie** : toute ressource acquise a un chemin de libération dans
   `Game.shutdown()` ou le `finally` du propriétaire.

## 5. Exigences de tests

| Niveau | Périmètre | Obligation |
|---|---|---|
| Unitaire | règles pures (physique, combat, données, états) | chaque nouvelle branche a un test ; doubles issus de `tests/fakes.py`. |
| Headless | tick complet, scènes, rollback, entrées | exécutable sans fenêtre réelle (`SDL_*_DRIVER=dummy`). |
| Intégration | JSON/TMX + construction du monde | au moins un cas programmatique indépendant des assets ignorés. |
| Golden / digest | simulation, menus, rendu, overlay | lecture seule ; recapture interdite sans preuve. |
| Performance | benchmarks existants | seuils de caractérisation avec tolérance, jamais d'absolus machine. |

Déterminisme : aucune horloge murale ni `random` global dans la simulation ;
graines explicites ; temps via `FrameClock`/`ManualFrameClock` ; variables SDL
définies une fois dans le `conftest.py` racine ; aucun test dépendant de l'ordre
ou d'un global non restauré ; tout test `requires_assets` critique dispose d'un
jumeau programmatique.

Gates : Ruff check + format, mypy, import-linter, pytest, `DEBUG=1 pytest`,
`--cov-fail-under` aligné sur la valeur documentée, `--check` empaqueté.

## 6. Protocole de modification behaviour-preserving

Avant de toucher au code, une tâche doit répondre :

1. Quel comportement exact est préservé (entrée → sortie observable) ?
2. Quels oracles l'évaluent et quelles sont leurs valeurs avant modification ?
3. Quels fichiers et systèmes sont sensibles ?
4. Quel est le plan de repli et comment reproduire l'ancienne valeur ?
5. Si l'équivalence ne peut être garantie → `REQUIRES_INVESTIGATION`, hors plan.

Après modification : suite complète, suite `DEBUG=1`, oracles, gates statiques,
revue du diff des fichiers de gameplay.

## 7. Évaluation des outils (aucun installé pendant l'audit)

| Outil | État vérifié | Recommandation |
|---|---|---|
| Ruff | check et format propres, 458 fichiers ; `C901` sans seuil | Conserver ; fixer `max-complexity = 10`, ajouter import-linter au pre-commit. |
| Mypy | Strict, 228 fichiers, 0 erreur ; `tests` exclu | Conserver bloquant ; ne pas ajouter `tests` sans plan de dette. |
| Pyright | Absent | **Écarter** : redondant avec mypy strict, deux sources de vérité. |
| Pytest | 3 454 passés / 416 skippés / 19 warnings | Conserver ; centraliser SDL ; jumeaux programmatiques. |
| Coverage.py | 91 % mesuré ici ; 94 %/84 % annoncés ; gate 80 %, branches non gate | Aligner gate et badge ; activer `--cov-branch` si 84 % est revendiqué. |
| Bandit | Absent | Audit non bloquant d'abord (XML/JSON/chemins), puis décision de gate. |
| Pre-commit | Ruff + mypy + pytest ; import-linter absent ; doc décalée | Aligner hook set et documentation sur la CI. |
| import-linter | 4 contrats respectés, 223 fichiers, 869 dépendances | Ajouter `simulation ⊄ presentation` et le contrat de composition. |
| CI/CD | lint, format, mypy, import-linter, pytest+cov, DEBUG, matrix build | Smoke `--check` non effectif : le rendre obligatoire avant release. |

## 8. Definition of Done d'une tâche

- [ ] Tests ciblés, suite complète et suite `DEBUG=1` verts.
- [ ] Oracles inchangés ou changement prouvé et validé.
- [ ] Ruff, mypy, import-linter verts ; nouveaux contrats en place.
- [ ] Aucune dépendance interdite introduite.
- [ ] Section « Préservation du comportement » remplie.
- [ ] Documentation mise à jour par note datée, sans réécrire l'historique.
- [ ] Statut de la tâche modifié uniquement en mission d'implémentation autorisée.

## 9. Anti-patterns à surveiller

God Objects (`Game`, `Entity`, `Level`, renderer), imports de présentation dans
la simulation, `getattr` permissifs sur des contrats connus, singletons
implicites, cooldowns et writers atomiques dupliqués, snapshots incomplets,
caches non bornés, pygame dans les règles pures, conditionnels imbriqués dans
le tick, goldens recapturés « en passant ». Chacun doit être relié à un constat
et à une tâche du plan.
