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
    monkeypatch.setattr(
        "src.application.error_report.pygame.scrap.put_text",
        lambda _: (_ for _ in ()).throw(pygame.error("no clipboard")),
    )

    notice = ErrorReport.from_text("line one\nline two").copy()

    assert (tmp_path / ERROR_FILE).read_text(encoding="utf-8") == "line one\nline two"
    assert "saved to" in notice


def test_a_missing_file_gets_a_plain_language_headline() -> None:
    report = ErrorReport.from_exception(FileNotFoundError(2, "No such file", "levels/1.tmx"))

    assert report.headline == "A required file is missing: 1.tmx."
    assert "FileNotFoundError" in report.summary


def test_a_formatted_traceback_also_gets_a_plain_headline() -> None:
    report = ErrorReport.from_text("FileNotFoundError: [Errno 2] No such file or directory\n")

    assert report.headline == "A required file is missing."


def test_copy_reports_a_successful_clipboard_write(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("src.application.error_report.tempfile.gettempdir", lambda: str(tmp_path))
    written: list[str] = []
    monkeypatch.setattr("src.application.error_report.pygame.scrap.put_text", written.append)

    notice = ErrorReport.from_text("Traceback\nValueError: broken\n").copy()

    assert written == ["Traceback\nValueError: broken\n"]
    assert notice.startswith("Copied to clipboard")
