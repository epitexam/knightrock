import sys

from src.application.cli import _setup_logging, run
from src.application.cli import check as run_check
from src.application.cli import main as main
from src.application.cli import main_debug as main_debug
from src.application.game import Game
from src.application.runtime_config import RuntimeConfig as RuntimeConfig


def check() -> None:
    run_check(Game, _setup_logging)


def _run_from_argv(argv: list[str]) -> None:
    run(argv, check)


if __name__ == "__main__":
    _run_from_argv(sys.argv)
