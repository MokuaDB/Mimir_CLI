"""
Tests for memory.py — pure Python functions only.
No qdrant-client or fastembed required.
"""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from mimir.memory import (
    _NAMESPACE,
    _mtime_changed,
    _record_mtime,
    chunk_state_note,
    index_state_note,
    resolve_project_name,
    semantic_search,
)


# ──────────────────────────────────────────────────────────
# chunk_state_note
# ──────────────────────────────────────────────────────────

def test_chunk_splits_by_h2(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "# Título principal\n\n"
        "## Stack técnico\nPython + Typer\n\n"
        "## Pendiente\nEscribir tests\n"
    )
    chunks = chunk_state_note(note)
    assert len(chunks) == 2
    assert chunks[0].section == "## Stack técnico"
    assert chunks[1].section == "## Pendiente"


def test_chunk_skips_empty_sections(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "## Stack técnico\nPython\n\n"
        "## Vacía\n\n"
        "## Pendiente\nTests\n"
    )
    chunks = chunk_state_note(note)
    sections = [c.section for c in chunks]
    assert "## Vacía" not in sections
    assert len(chunks) == 2


def test_chunk_missing_file(tmp_path: Path) -> None:
    result = chunk_state_note(tmp_path / "no_existe.md")
    assert result == []


def test_chunk_text_contains_header_and_body(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text("## Stack técnico\nPython + Typer\n")
    chunks = chunk_state_note(note)
    assert len(chunks) == 1
    assert "## Stack técnico" in chunks[0].text
    assert "Python + Typer" in chunks[0].text


def test_chunk_ignores_content_before_first_h2(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "# Mimir — Estado\n"
        "Texto introductorio ignorado.\n\n"
        "## Stack técnico\nPython\n"
    )
    chunks = chunk_state_note(note)
    assert len(chunks) == 1
    assert chunks[0].section == "## Stack técnico"


def test_chunk_captures_last_section_without_trailing_h2(tmp_path: Path) -> None:
    """Last section has no following ## — must still be captured."""
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "## Primera\ncontenido A\n\n"
        "## Última\ncontenido B"  # no trailing newline or H2
    )
    chunks = chunk_state_note(note)
    assert len(chunks) == 2
    assert chunks[-1].section == "## Última"


def test_chunk_idx_sequential(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "## A\ncontenido A\n\n"
        "## B\ncontenido B\n\n"
        "## C\ncontenido C\n"
    )
    chunks = chunk_state_note(note)
    assert [c.chunk_idx for c in chunks] == [0, 1, 2]


def test_chunk_source_matches_path(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text("## Stack técnico\nPython\n")
    chunks = chunk_state_note(note)
    assert chunks[0].source == str(note)


def test_chunk_ids_deterministic(tmp_path: Path) -> None:
    """Same file content → same uuid5 values on every call."""
    note = tmp_path / "Estado_Actual.md"
    note.write_text(
        "## Stack técnico\nPython + Typer\n\n"
        "## Pendiente\nTests\n"
    )
    chunks_a = chunk_state_note(note)
    chunks_b = chunk_state_note(note)

    ids_a = [str(uuid.uuid5(_NAMESPACE, c.text)) for c in chunks_a]
    ids_b = [str(uuid.uuid5(_NAMESPACE, c.text)) for c in chunks_b]

    assert ids_a == ids_b
    assert len(set(ids_a)) == len(ids_a)  # no duplicates within run


def test_chunk_whitespace_only_body_is_skipped(tmp_path: Path) -> None:
    note = tmp_path / "Estado_Actual.md"
    note.write_text("## Solo espacios\n   \n   \n\n## Con contenido\ntexto\n")
    chunks = chunk_state_note(note)
    assert len(chunks) == 1
    assert chunks[0].section == "## Con contenido"


# ──────────────────────────────────────────────────────────
# mtime guard
# ──────────────────────────────────────────────────────────

def test_mtime_changed_no_sidecar(tmp_path: Path) -> None:
    """Always True when sidecar doesn't exist yet."""
    path = tmp_path / "file.md"
    path.write_text("content")
    sidecar = tmp_path / ".state_mtime"
    assert _mtime_changed(path, sidecar) is True


def test_mtime_unchanged_after_record(tmp_path: Path) -> None:
    """False immediately after recording — file hasn't changed."""
    path = tmp_path / "file.md"
    path.write_text("content")
    sidecar = tmp_path / ".state_mtime"
    _record_mtime(path, sidecar)
    assert _mtime_changed(path, sidecar) is False


def test_mtime_changed_after_stale_sidecar(tmp_path: Path) -> None:
    """True when sidecar holds an outdated timestamp."""
    path = tmp_path / "file.md"
    path.write_text("content")
    sidecar = tmp_path / ".state_mtime"
    _record_mtime(path, sidecar)
    # Simulate staleness by overwriting sidecar with a wrong value
    sidecar.write_text("0")
    assert _mtime_changed(path, sidecar) is True


def test_mtime_record_creates_sidecar(tmp_path: Path) -> None:
    path = tmp_path / "file.md"
    path.write_text("content")
    sidecar = tmp_path / ".state_mtime"
    assert not sidecar.exists()
    _record_mtime(path, sidecar)
    assert sidecar.exists()
    assert sidecar.read_text() == str(path.stat().st_mtime_ns)


def test_mtime_guard_no_reindex_when_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """index_state_note is a no-op when mtime hasn't changed (even if qdrant available)."""
    import mimir.memory as mem

    path = tmp_path / "Estado_Actual.md"
    path.write_text("## Stack\nPython\n")

    calls: list[str] = []

    # Patch _mtime_changed to return False (file unchanged)
    monkeypatch.setattr(mem, "_mtime_changed", lambda p, s: False)
    # Patch chunk_state_note to track calls
    original_chunk = mem.chunk_state_note
    monkeypatch.setattr(mem, "chunk_state_note", lambda p: calls.append("chunk") or [])

    index_state_note(path)
    assert "chunk" not in calls  # bailed out at mtime guard, never reached chunking


# ──────────────────────────────────────────────────────────
# resolve_project_name
# ──────────────────────────────────────────────────────────

def test_resolve_project_name_uses_project_id(monkeypatch: pytest.MonkeyPatch) -> None:
    import mimir.memory as mem
    monkeypatch.setattr(mem.cfg, "project_id", "relik")
    assert resolve_project_name() == "relik"


def test_resolve_project_name_fallback_to_dirname(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import mimir.memory as mem
    monkeypatch.setattr(mem.cfg, "project_id", "")
    monkeypatch.setattr(mem.cfg, "state_dir", tmp_path / "mi-proyecto")
    assert resolve_project_name() == "mi-proyecto"


def test_resolve_project_name_empty_string_triggers_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Empty string is falsy — must fall back to dirname."""
    import mimir.memory as mem
    monkeypatch.setattr(mem.cfg, "project_id", "")
    monkeypatch.setattr(mem.cfg, "state_dir", tmp_path / "fallback-name")
    assert resolve_project_name() == "fallback-name"


# ──────────────────────────────────────────────────────────
# fallbacks when qdrant / fastembed not available
# ──────────────────────────────────────────────────────────

def test_semantic_search_returns_empty_without_deps(monkeypatch: pytest.MonkeyPatch) -> None:
    import mimir.memory as mem
    monkeypatch.setattr(mem, "_QDRANT_OK", False)
    monkeypatch.setattr(mem, "_FASTEMBED_OK", False)
    assert semantic_search("cualquier query") == ""


def test_semantic_search_returns_empty_for_blank_query(monkeypatch: pytest.MonkeyPatch) -> None:
    import mimir.memory as mem
    monkeypatch.setattr(mem, "_QDRANT_OK", True)
    monkeypatch.setattr(mem, "_FASTEMBED_OK", True)
    assert semantic_search("   ") == ""


def test_index_state_note_noop_without_deps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import mimir.memory as mem
    monkeypatch.setattr(mem, "_QDRANT_OK", False)
    monkeypatch.setattr(mem, "_FASTEMBED_OK", False)

    path = tmp_path / "Estado_Actual.md"
    path.write_text("## Stack\nPython\n")

    # Should complete without raising, touching nothing
    index_state_note(path)
