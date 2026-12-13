# Tests & quality

The suite runs headless and checks gameplay, rendering and settings. Run it from
the repository root after changing code or content.

```bash
uv run pytest
```

On 2026-12-13 the checkout without `assets/data` or `assets/graphics` collected
4,315 tests. The standard run passed 4,283 and skipped 32. Statement coverage
reached 94.19 %. The separate branch run covered 5,662 of 6,700 branches
(84.51 %). Ruff checked 555 files and mypy checked 294 source files. A run with
the complete campaign and graphics remains outstanding.[^coverage]

The headless suite sets `SDL_VIDEODRIVER=dummy` and `SDL_AUDIODRIVER=dummy`.
Run the following commands to measure coverage.

```bash
uv run pytest --cov=src --cov-report=term-missing --cov-fail-under=90
uv run pytest --cov=src --cov-branch --cov-report=term-missing --cov-report=json:/tmp/knightrock-coverage.json
```

CI requires 90 % statement coverage. The separate branch report includes
`totals.percent_branches_covered` in JSON. The terminal percentage for
`--cov-branch` combines statements and branches.

CI also runs each static check below in `.github/workflows/build.yml`.

```bash
uv run ruff check src tests main.py tools            # lint
uv run ruff format --check src tests main.py tools   # formatting
uv run mypy src main.py tools                         # types
uv run lint-imports
```

`C901` has no standalone CI step — it is enforced because it sits in the ruff
`select` list consumed by the lint step. Ruff covers all four paths.

Mypy checks production code and tools. Test doubles currently use loose types,
so Ruff covers the tests while mypy omits them.[^mypy-tests]

`pre-commit` runs Ruff with fixes, then mypy, `lint-imports` and pytest.
Coverage is measured separately in CI.

```bash
uv run pre-commit install   # once
uv run pre-commit run --all-files
```

`tests/unit/test_readme_claims.py` recounts the tests and verifies the README
figures. It checks the coverage badge against the text. Refresh both figures
after measuring coverage.

## See also

- [Benchmarks](benchmarks.md) — measurement scripts are smoke-tested here, not timed.
- [Development](development.md) — conventions and the module reading map.

[^coverage]: The checkout generates synthetic PNG and TMX fixtures in temporary
    directories. Use `pytest -rs` to see which checks require local resources.

[^mypy-tests]: Adding `tests/` to the mypy gate means first paying down the
    intentionally loose test doubles; re-measure `uv run mypy tests` rather than
    trusting any number quoted here, as it grows with every new test module.
