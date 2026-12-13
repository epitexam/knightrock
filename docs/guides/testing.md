# Tests & quality

The suite is the contract: it runs headless, in a fixed order, and pins behaviour
rather than implementation. Start here before changing anything that touches
combat, rendering or settings.

```bash
uv run pytest
```

On 2026-12-13 the checkout without `assets/data` or `assets/graphics` collected
4,306 tests. The standard run passed 4,274 and skipped 32. Statement coverage
rounded to 94 %. The separate branch run covered 5,652 of 6,688 branches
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

Static analysis — every check below is **blocking in CI**
(`.github/workflows/build.yml`):

```bash
uv run ruff check src tests main.py tools            # lint
uv run ruff format --check src tests main.py tools   # formatting
uv run mypy src main.py tools                         # types
uv run lint-imports
```

`C901` has no standalone CI step — it is enforced because it sits in the ruff
`select` list consumed by the lint step. Ruff covers all four paths.

`tests/` is **deliberately not type-checked**, which is why the mypy command omits
it.[^mypy-tests] The suite pins behaviour, not annotations, and test doubles are
intentionally loose; Ruff *does* cover `tests/`. Do not add `tests` to the mypy
command in `build.yml` without treating that debt first.

`pre-commit` runs Ruff check/format (auto-fixing), then mypy, `lint-imports`
and pytest. It does not run coverage, which stays a CI-only gate:

```bash
uv run pre-commit install   # once
uv run pre-commit run --all-files
```

`tests/unit/test_readme_claims.py` runs as part of the suite and re-checks the
**root README**: it recounts the collected tests and asserts that every test-count
figure there equals the real one, and that the coverage badge and the coverage
pair agree with each other. It checks internal consistency, not truth — keep the
numbers in sync when they move.

## See also

- [Benchmarks](benchmarks.md) — measurement scripts are smoke-tested here, not timed.
- [Development](development.md) — conventions and the module reading map.

[^coverage]: The checkout generates synthetic PNG and TMX fixtures in temporary
    directories. Use `pytest -rs` to see which checks require local resources.

[^mypy-tests]: Adding `tests/` to the mypy gate means first paying down the
    intentionally loose test doubles; re-measure `uv run mypy tests` rather than
    trusting any number quoted here, as it grows with every new test module.
