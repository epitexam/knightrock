# Knightrock

Lire [PROGRESS.md](PROGRESS.md) au début d’une reprise et [ARCHITECTURE.md](ARCHITECTURE.md) avant de modifier le contenu. Utiliser Python 3.14 et pygame-ce. Les deux distributions pygame et pygame-ce partagent le même module et entrent en conflit.

## Commandes depuis la racine

```bash
uv sync --frozen --dev
uv lock --check
uv run --frozen ruff check src tests main.py tools
uv run --frozen ruff format --check src tests main.py tools
uv run --frozen mypy src main.py tools
uv run --frozen lint-imports
export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
uv run --frozen pytest -q -rs --cov=src --cov-fail-under=90
DEBUG=1 uv run --frozen pytest -q -rs
uv run --frozen python -m src --check
uv run --frozen python main.py --check
git diff --check
```

Pour jouer, lancer `uv run --frozen python -m src --debug` dans un terminal sans les pilotes SDL factices. `--check` vérifie le démarrage et le dessin d’une image du menu. Les cartes et les graphismes locaux sont nécessaires pour valider la campagne. Le validateur `uv run --frozen python -m tools.check_levels` renvoie 1 si aucune carte n’est disponible.

## Conventions

- Identifiants anglais, signatures typées, fonctions courtes, nouveaux corps sans commentaires. Charger les chemins avec `pathlib` et les utilitaires de `src/shared/paths.py`.
- Assembler les services dans `src/application`. La simulation et la plateforme communiquent via `src/shared`. PyTMX reste dans `tmx_adapter.py`. Lancer les modules avec `python -m`.
- Préserver le pas fixe, l’ordre des systèmes et les fronts d’entrée. Le rendu peut gérer ses caches sans modifier les décisions du monde. Pour un état persistant, vérifier la capture et la restauration sur plusieurs ticks.
- Tester les extensions dans des données temporaires. Quand le nombre de cas change, mesurer avec `uv run --frozen pytest --collect-only -q` et synchroniser le README. Signaler les cas ignorés et leur cause.
- Pour cette refonte, consigner les vérifications dans PROGRESS.md, préserver les références graphiques et laisser AUDIT.md et PLAN.md hors des commits.
