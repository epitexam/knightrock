"""One report of a fatal error, shared by every error screen.

The interactive scene, the asset-free fallback window and the last-resort
static panel used to format the traceback and copy it in three different ways.
They now build one :class:`ErrorReport` and decide only how to present it.
"""

from __future__ import annotations

import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path

import pygame
import pygame.scrap

ERROR_FILE = "knightrock-error.txt"

HINTS = (
    "Arrows / PageUp-Down / wheel: scroll",
    "C: copy the report · Enter: confirm · Esc: quit",
)


@dataclass(frozen=True)
class ErrorReport:
    """The user-facing facts of a crash, independent of the screen that shows it."""

    summary: str
    traceback: str
    hints: tuple[str, ...] = HINTS

    @classmethod
    def from_exception(cls, error: Exception) -> ErrorReport:
        text = "".join(traceback.format_exception(type(error), error, error.__traceback__))
        return cls.from_text(text)

    @classmethod
    def from_text(cls, text: str) -> ErrorReport:
        """Build a report from an already formatted traceback string."""
        return cls(summary=_summary(text), traceback=text)

    def copy(self, tempdir: str | None = None) -> str:
        """Save the report to a file and try the clipboard; return the notice."""
        directory = tempdir if tempdir is not None else tempfile.gettempdir()
        path = Path(directory) / ERROR_FILE
        try:
            path.write_text(self.traceback, encoding="utf-8")
        except OSError:
            return "Could not save the error to a file"
        try:
            put_text = getattr(pygame.scrap, "put_text", None)
            if put_text is not None:
                # pygame-ce 2.2+: one call, no explicit scrap init.
                put_text(self.traceback)
            else:
                if not pygame.scrap.get_init():
                    pygame.scrap.init()
                pygame.scrap.put(pygame.SCRAP_TEXT, self.traceback.encode("utf-8"))
        except AttributeError, pygame.error, TypeError:
            return f"Error saved to {path}"
        return f"Copied to clipboard · saved to {path}"


def _summary(text: str) -> str:
    """The exception line, so the error is visible without scrolling."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "Unknown error"
