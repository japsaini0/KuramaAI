"""Tests for WindowsAppIndex discovery, aliases, and fuzzy matching."""

from __future__ import annotations

from kurama.automation.app_index import WindowsAppIndex


def test_app_index_discovers_builtin_and_system_apps() -> None:
    index = WindowsAppIndex()
    apps = index.refresh()
    assert len(apps) >= 10
    names = {a.name.lower() for a in apps}
    assert "notepad" in names
    assert "calculator" in names


def test_app_index_alias_and_fuzzy_resolution() -> None:
    index = WindowsAppIndex()
    index.refresh()
    aliases = {"calc": "Calculator", "editor": "Notepad"}

    entry, score = index.resolve("calc", aliases=aliases)
    assert entry is not None
    assert entry.name == "Calculator"
    assert score == 100.0

    entry2, score2 = index.resolve("notepd")
    assert entry2 is not None
    assert entry2.name == "Notepad"
    assert score2 >= 65.0
