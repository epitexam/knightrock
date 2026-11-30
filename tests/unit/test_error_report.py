"""One report, formatted and copied the same way by every error screen."""

from pathlib import Path

import pygame

from src.application.error_report import ERROR_FILE, ErrorReport


def test_a_report_takes_its_summary_from_the_last_exception_line() -> None:
    report = ErrorReport.from_text("Traceback\nValueError: broken\n")
    assert report.summary == "ValueError: broken"
    assert report.traceback == "Traceback\nValueError: broken\n"
    assert report.hints


def test_copy_saves_the_full_traceback_even_when_the_clipboard_fails(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("src.application.error_report.tempfile.gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr("src.application.error_report.pygame.scrap.put_text", None, raising=False)
    monkeypatch.setattr("src.application.error_report.pygame.scrap.get_init", lambda: True)
    monkeypatch.setattr(
        "src.application.error_report.pygame.scrap.put",
        lambda *_: (_ for _ in ()).throw(pygame.error("no clipboard")),
        raising=False,
    )

    notice = ErrorReport.from_text("line one\nline two").copy()

    assert (tmp_path / ERROR_FILE).read_text(encoding="utf-8") == "line one\nline two"
    assert "saved to" in notice
