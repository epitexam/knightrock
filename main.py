"""Application bootstrap: logging setup (dictConfig) then Game."""

import contextlib
import logging
import logging.config
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

from src.application.fatal_screen import show_fatal_error
from src.application.game import Game
from src.application.runtime_config import RuntimeConfig
from src.application.runtime_selection import game_class
from src.presentation.fx.adapter import PresentationFx
from src.presentation.rendering.adapter import build_presentation_renderer
from src.simulation.level.level import install_default_renderer
from src.simulation.level.systems.feedback_system import install_default_fx
from src.simulation.settings import Debug

# The application bootstrap is the composition root for these seams too: a
# Level built without explicit ports still uses the shipped producers.
install_default_fx(PresentationFx)
install_default_renderer(build_presentation_renderer)  # type: ignore[arg-type]  # the composition root hands the real Camera

LOGGING_CONFIG: dict[str, object] = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {
            "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
            "stream": "ext://sys.stderr",
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
}


def _setup_logging() -> None:
    """Configure logging once at the application entry point (audit F7.3)."""
    logging.config.dictConfig(LOGGING_CONFIG)


def _build_game(config: RuntimeConfig) -> Game:
    """Construct the composition root inside the error boundary.

    Settings, save and gameplay JSON are read in ``Game.__init__``. A corrupt
    file must reach the same fatal path as a crash during the loop instead of
    producing a bare traceback before ``Game.run`` can install its handler.
    """
    return cast(Game, game_class(Game)(config=config))


def main() -> None:
    """Run the game with INFO console logging."""
    _setup_logging()
    try:
        game = _build_game(RuntimeConfig.from_environment())
    except Exception as error:
        logger.critical("Fatal error; the game cannot continue", exc_info=error)
        show_fatal_error(error)
        raise SystemExit(1) from error
    game.run()


logger = logging.getLogger(__name__)


def _check_log_path() -> Path:
    """Where `check()` records its phase log; readable even on a windowed exe."""
    return Path(os.environ.get("KNIGHTROCK_CHECK_LOG", "knightrock-check.log"))


def _check_phase(message: str, log_path: Path) -> None:
    """Report one phase; never let a missing console stream break the check.

    A PyInstaller windowed build has ``sys.stdout``/``sys.stderr`` set to
    ``None``, so printing is best-effort; the file always records the phase so
    a CI step can show where a slow or stuck packaged launch stopped.
    """
    line = f"[knightrock-check] {message}"
    with contextlib.suppress(Exception):  # diagnostics must not break the check
        if sys.stderr is not None:
            print(line, file=sys.stderr, flush=True)
    with contextlib.suppress(OSError), log_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def check() -> None:
    """Verify a boot and one frame, then exit. The CI smoke test uses this.

    :func:`Game.step` is already a single frame driven from outside; using it
    here means the check exercises the same load, layout and draw path as a
    real launch, without opening the interactive error screen or waiting for
    input that a headless driver cannot deliver. The full traceback is written
    to stderr and the exit code says whether the build is sound. Phases are
    recorded (console + ``knightrock-check.log``) so a packaged slow/hung
    launch can be located even when no console exists.
    """
    _setup_logging()
    game: Game | None = None
    log_path = _check_log_path()
    with contextlib.suppress(OSError):
        log_path.write_text("", encoding="utf-8")
    _check_phase("setup-logging", log_path)
    try:
        _check_phase("build-game", log_path)
        game = _build_game(RuntimeConfig.from_environment())
        _check_phase("bootstrap", log_path)
        game.bootstrap()
        _check_phase("step", log_path)
        game.step()
        _check_phase("shutdown", log_path)
    except Exception as error:
        logger.critical("Fatal error; the game cannot continue", exc_info=error)
        _check_phase(f"error {type(error).__name__}: {error}", log_path)
        raise SystemExit(1) from error
    finally:
        if game is not None:
            game.shutdown()
            _check_phase("shutdown done", log_path)
    _check_phase("done", log_path)


def main_debug() -> None:
    """Run the game with the debug overlay enabled."""
    # The overlay's leaf helpers ask Debug.is_enabled(); an explicit override
    # keeps them in step with config.debug without mutating os.environ.
    Debug.set_enabled(True)
    _setup_logging()
    try:
        game = _build_game(replace(RuntimeConfig.from_environment(), debug=True))
    except Exception as error:
        logger.critical("Fatal error; the game cannot continue", exc_info=error)
        show_fatal_error(error)
        raise SystemExit(1) from error
    game.run()


def _run_from_argv(argv: list[str]) -> None:
    """Entry point for ``python main.py``.

    ``--debug`` exists because the overlay used to be reachable only by calling
    ``main_debug()`` from a REPL, and nothing said so. So ``python main.py``
    quietly started a game with no panels and no F-keys, which reads as the
    feature being broken rather than as a flag nobody was told about.

    ``--check`` is the one-off process a CI smoke test calls: one boot, one
    frame, then exit with a code and a stderr traceback instead of an error
    window nobody can see or click.
    """
    if "--check" in argv[1:]:
        check()
        return
    if "--debug" in argv[1:]:
        main_debug()
        return
    if any(arg in ("-h", "--help") for arg in argv[1:]):
        print(__doc__)
        print("usage: python main.py [--debug] [--check]")
        print("  --debug   draw the debug panels and enable F1-F11")
        print("  --check   boot and draw one frame, then exit (for CI smoke tests)")
        return
    main()


if __name__ == "__main__":
    _run_from_argv(sys.argv)
