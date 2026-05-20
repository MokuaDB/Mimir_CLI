"""
Tests for patching.py — pure Python operations on Estado_Actual.md.
No AI calls, no subprocesses.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mimir.patching import (
    _is_duplicate,
    _normalize,
    _replace_section,
    apply_patch_to_state,
    filter_patch,
    validate_patch_schema,
)


# ──────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────

def _valid_patch(**overrides) -> dict:
    base = {
        "completed_tasks": ["Tarea completada"],
        "pending_tasks":   ["Tarea pendiente"],
        "technical_debt":  ["Deuda nueva"],
        "next_step":       "Siguiente acción",
        "adr_summary":     ["Decisión tomada"],
    }
    return {**base, **overrides}


def _write_state(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_patch(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# ──────────────────────────────────────────────────────────
# validate_patch_schema
# ──────────────────────────────────────────────────────────

def test_schema_valid_full_patch() -> None:
    assert validate_patch_schema(_valid_patch()) is True


def test_schema_valid_empty_lists() -> None:
    assert validate_patch_schema(_valid_patch(
        completed_tasks=[], pending_tasks=[], technical_debt=[], adr_summary=[]
    )) is True


def test_schema_rejects_missing_key() -> None:
    data = _valid_patch()
    del data["next_step"]
    assert validate_patch_schema(data) is False


def test_schema_rejects_wrong_type_next_step() -> None:
    assert validate_patch_schema(_valid_patch(next_step=42)) is False


def test_schema_rejects_list_with_non_string() -> None:
    assert validate_patch_schema(_valid_patch(completed_tasks=[123])) is False


def test_schema_rejects_list_with_empty_string() -> None:
    assert validate_patch_schema(_valid_patch(technical_debt=[""])) is False


def test_schema_rejects_list_with_whitespace_only() -> None:
    assert validate_patch_schema(_valid_patch(adr_summary=["   "])) is False


def test_schema_rejects_list_with_dict() -> None:
    assert validate_patch_schema(_valid_patch(pending_tasks=[{"key": "val"}])) is False


def test_schema_rejects_non_dict() -> None:
    assert validate_patch_schema(["not", "a", "dict"]) is False
    assert validate_patch_schema("string") is False
    assert validate_patch_schema(None) is False


# ──────────────────────────────────────────────────────────
# _replace_section
# ──────────────────────────────────────────────────────────

def test_replace_section_replaces_existing() -> None:
    content = "## Siguiente paso\nViejo contenido\n\n## Otro\nTexto\n"
    result = _replace_section(content, "Siguiente paso", "Nuevo contenido")
    assert "Nuevo contenido" in result
    assert "Viejo contenido" not in result


def test_replace_section_creates_if_missing() -> None:
    content = "## Otra sección\nAlgo\n"
    result = _replace_section(content, "Nueva sección", "Cuerpo nuevo")
    assert "## Nueva sección" in result
    assert "Cuerpo nuevo" in result


def test_replace_section_preserves_other_sections() -> None:
    content = (
        "## Stack técnico\nPython\n\n"
        "## Siguiente paso\nAntiguo\n\n"
        "## Pendiente\nTareas\n"
    )
    result = _replace_section(content, "Siguiente paso", "Nuevo paso")
    assert "## Stack técnico" in result
    assert "Python" in result
    assert "## Pendiente" in result
    assert "Tareas" in result


def test_replace_section_no_accumulation_on_repeated_call() -> None:
    """Calling twice replaces, not accumulates."""
    content = "## Siguiente paso\nPrimero\n"
    after_first  = _replace_section(content, "Siguiente paso", "Segundo")
    after_second = _replace_section(after_first, "Siguiente paso", "Tercero")
    assert after_second.count("## Siguiente paso") == 1
    assert "Tercero" in after_second
    assert "Segundo" not in after_second
    assert "Primero" not in after_second


# ──────────────────────────────────────────────────────────
# _normalize and _is_duplicate
# ──────────────────────────────────────────────────────────

def test_normalize_lowercases_and_strips_punctuation() -> None:
    assert _normalize("- Hola, mundo!") == "hola mundo"


def test_normalize_collapses_whitespace() -> None:
    assert _normalize("  múltiples   espacios  ") == "múltiples espacios"


def test_is_duplicate_exact_match() -> None:
    existing = {_normalize("- Sin tests para memory.py")}
    assert _is_duplicate("- Sin tests para memory.py", existing) is True


def test_is_duplicate_trailing_punctuation() -> None:
    existing = {_normalize("- Sin tests para memory.py")}
    assert _is_duplicate("- Sin tests para memory.py.", existing) is True


def test_is_duplicate_substring_extra_detail() -> None:
    existing = {_normalize("- Sin tests automatizados")}
    assert _is_duplicate("- Sin tests automatizados para memory.py", existing) is True


def test_is_duplicate_same_item_different_wording() -> None:
    existing = {_normalize("- QdrantContextProvider sin tests en memory.py")}
    assert _is_duplicate(
        "- QdrantContextProvider sin cobertura de tests en memory.py", existing
    ) is True


def test_is_duplicate_different_module_not_flagged() -> None:
    """'Sin tests para memory.py' vs 'Sin tests para patching.py' — different items."""
    existing = {_normalize("- Sin tests automatizados para memory.py")}
    assert _is_duplicate("- Sin tests para patching.py", existing) is False


def test_is_duplicate_genuinely_new_item() -> None:
    existing = {_normalize("- Sin tests para memory.py")}
    assert _is_duplicate("- validate_env acopla verificacion a CLIs", existing) is False


# ──────────────────────────────────────────────────────────
# filter_patch
# ──────────────────────────────────────────────────────────

SAMPLE_STATE = """\
## Deuda técnica
- Sin tests automatizados para memory.py
- QdrantContextProvider sin tests en memory.py

## ADR 20260517-1730
- Qdrant on-disk en cfg.state_dir — project-scoped
- IDs vectoriales uuid5 — upsert idempotente
"""


def test_filter_patch_removes_duplicate_debt() -> None:
    patch = _valid_patch(technical_debt=[
        "Sin tests automatizados para memory.py — chunking y mtime",  # dup
        "validate_env acopla verificacion a CLIs externas",            # new
    ])
    result = filter_patch(patch, SAMPLE_STATE)
    assert len(result["technical_debt"]) == 1
    assert result["technical_debt"][0] == "validate_env acopla verificacion a CLIs externas"


def test_filter_patch_removes_duplicate_adrs() -> None:
    patch = _valid_patch(adr_summary=[
        "Qdrant on-disk en cfg.state_dir — sin servidor externo",       # dup
        "Separacion patching.py / patch_generator.py — retry indep.",   # new
    ])
    result = filter_patch(patch, SAMPLE_STATE)
    assert len(result["adr_summary"]) == 1
    assert "patching" in result["adr_summary"][0]


def test_filter_patch_passes_through_completed_tasks() -> None:
    patch = _valid_patch(completed_tasks=["Tarea A", "Tarea B"])
    result = filter_patch(patch, SAMPLE_STATE)
    assert result["completed_tasks"] == ["Tarea A", "Tarea B"]


def test_filter_patch_passes_through_next_step() -> None:
    patch = _valid_patch(next_step="Implementar tests de patching")
    result = filter_patch(patch, SAMPLE_STATE)
    assert result["next_step"] == "Implementar tests de patching"


def test_filter_patch_empty_state_keeps_all() -> None:
    patch = _valid_patch(
        technical_debt=["Deuda A", "Deuda B"],
        adr_summary=["Decisión X"],
    )
    result = filter_patch(patch, "")
    assert len(result["technical_debt"]) == 2
    assert len(result["adr_summary"]) == 1


def test_filter_patch_all_duplicates_returns_empty_lists() -> None:
    patch = _valid_patch(
        technical_debt=["Sin tests automatizados para memory.py"],
        adr_summary=["Qdrant on-disk en cfg.state_dir — project-scoped"],
    )
    result = filter_patch(patch, SAMPLE_STATE)
    assert result["technical_debt"] == []
    assert result["adr_summary"] == []


# ──────────────────────────────────────────────────────────
# apply_patch_to_state
# ──────────────────────────────────────────────────────────

@pytest.fixture
def state_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Wire cfg.state_note and cfg.state_dir to tmp_path."""
    import mimir.patching as pat
    state_note = tmp_path / "Estado_Actual.md"
    monkeypatch.setattr(pat.cfg, "state_note", state_note)
    monkeypatch.setattr(pat.cfg, "state_dir", tmp_path)
    return tmp_path


def test_apply_marks_completed_task(state_env: Path) -> None:
    state_note = state_env / "Estado_Actual.md"
    _write_state(state_note, "## Pendiente\n- [ ] Escribir tests\n")

    patch = _valid_patch(completed_tasks=["Escribir tests"], adr_summary=[])
    patch_file = state_env / "patch.json"
    _write_patch(patch_file, patch)

    apply_patch_to_state(patch_file)

    result = state_note.read_text()
    assert "- [x] Escribir tests" in result
    assert "- [ ] Escribir tests" not in result


def test_apply_does_not_mark_partial_task_match(state_env: Path) -> None:
    """Anchored regex — 'tests' must not match '- [ ] Escribir tests adicionales'."""
    state_note = state_env / "Estado_Actual.md"
    _write_state(state_note, "- [ ] Escribir tests adicionales\n- [ ] Escribir tests\n")

    patch = _valid_patch(completed_tasks=["Escribir tests"], adr_summary=[])
    patch_file = state_env / "patch.json"
    _write_patch(patch_file, patch)

    apply_patch_to_state(patch_file)

    result = state_note.read_text()
    assert "- [ ] Escribir tests adicionales" in result  # untouched
    assert "- [x] Escribir tests\n" in result            # only exact match marked


def test_apply_updates_next_step(state_env: Path) -> None:
    state_note = state_env / "Estado_Actual.md"
    _write_state(state_note, "## Siguiente paso\nPaso antiguo\n")

    patch = _valid_patch(next_step="Paso nuevo", adr_summary=[])
    patch_file = state_env / "patch.json"
    _write_patch(patch_file, patch)

    apply_patch_to_state(patch_file)

    result = state_note.read_text()
    assert "Paso nuevo" in result
    assert "Paso antiguo" not in result


def test_apply_appends_adr_block(state_env: Path) -> None:
    state_note = state_env / "Estado_Actual.md"
    _write_state(state_note, "## Stack técnico\nPython\n")

    patch = _valid_patch(adr_summary=["Decisión arquitectónica nueva"])
    patch_file = state_env / "patch.json"
    _write_patch(patch_file, patch)

    apply_patch_to_state(patch_file)

    result = state_note.read_text()
    adr_blocks = re.findall(r"^## ADR \d{8}-\d{4}$", result, re.MULTILINE)
    assert len(adr_blocks) == 1
    assert "- Decisión arquitectónica nueva" in result


def test_apply_atomic_write_original_preserved_on_failure(
    state_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If os.replace raises, the original file must be intact."""
    import mimir.patching as pat
    state_note = state_env / "Estado_Actual.md"
    original = "## Stack técnico\nPython\n"
    _write_state(state_note, original)

    patch = _valid_patch(adr_summary=["Algo"])
    patch_file = state_env / "patch.json"
    _write_patch(patch_file, patch)

    monkeypatch.setattr(pat.os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError("disco lleno")))

    with pytest.raises(OSError):
        apply_patch_to_state(patch_file)

    assert state_note.read_text() == original
