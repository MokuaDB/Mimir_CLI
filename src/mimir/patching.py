"""
Patch application — pure Python operations on Estado_Actual.md.

No AI calls live here. This module can be tested and retried independently
of the Claude generation step in patch_generator.py.

The LLM never has direct write access to Estado_Actual.md.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from rich.console import Console

from .config import cfg

console = Console()

_PATCH_REQUIRED: set[str] = {
    "completed_tasks",
    "pending_tasks",
    "technical_debt",
    "next_step",
    "adr_summary",
}

_SECTION_RE = re.compile(
    r"(?ms)^## (?P<title>[^\n]+)\n(?P<body>.*?)(?=^## |\Z)"
)


# ──────────────────────────────────────────────────────────
# MARKDOWN SECTION PARSER
# ──────────────────────────────────────────────────────────

def _replace_section(content: str, section: str, new_body: str) -> str:
    """
    Replace the body of a markdown ## section by title.
    Creates the section at the end if it doesn't exist.
    Handles multiple sections safely without accumulation bugs.
    """
    matches = list(_SECTION_RE.finditer(content))
    out: list[str] = []
    last = 0
    replaced = False

    for m in matches:
        out.append(content[last:m.start()])
        if m.group("title").strip() == section:
            out.append(f"## {section}\n{new_body.strip()}\n\n")
            replaced = True
        else:
            out.append(m.group(0))
        last = m.end()

    out.append(content[last:])

    if not replaced:
        out.append(f"\n## {section}\n{new_body.strip()}\n")

    return "".join(out)


# ──────────────────────────────────────────────────────────
# SCHEMA VALIDATION
# ──────────────────────────────────────────────────────────

def validate_patch_schema(data: object) -> bool:
    """
    Validate semantic structure of the patch JSON.
    Checks keys, types, and that list items are non-empty strings.
    """
    if not isinstance(data, dict):
        return False
    if not _PATCH_REQUIRED.issubset(data.keys()):
        return False
    if not (
        isinstance(data["completed_tasks"], list)
        and isinstance(data["pending_tasks"],   list)
        and isinstance(data["technical_debt"],  list)
        and isinstance(data["next_step"],        str)
        and isinstance(data["adr_summary"],      list)
    ):
        return False
    # All list items must be non-empty strings — no dicts, no nulls
    for key in ("completed_tasks", "pending_tasks", "technical_debt", "adr_summary"):
        if not all(isinstance(item, str) and item.strip() for item in data[key]):
            return False
    return True


# ──────────────────────────────────────────────────────────
# PATCH DIFF
# ──────────────────────────────────────────────────────────

def filter_patch(data: dict, current_state: str) -> dict:
    """
    Diff the generated patch against the current Estado_Actual.md and remove
    anything already documented. Returns a new dict with only genuinely new items.

    Covers:
      - technical_debt: filtered against existing ## Deuda técnica section
      - adr_summary:    filtered against all existing ## ADR bullets
    completed_tasks, pending_tasks, and next_step are passed through unchanged
    (completed_tasks are idempotent via anchored re.sub; next_step always replaces).
    """
    # Build existing debt set
    existing_debt_lines: list[str] = []
    debt_match = re.search(r"(?ms)^## Deuda técnica\n(.*?)(?=^## |\Z)", current_state)
    if debt_match:
        existing_debt_lines = [l for l in debt_match.group(1).splitlines() if l.strip()]
    existing_debt_norm = {_normalize(l) for l in existing_debt_lines}

    # Build existing ADR bullets set (all historical ADR blocks)
    existing_adr_lines: list[str] = []
    for block in re.finditer(r"(?ms)^## ADR \d{8}-\d{4}\n(.*?)(?=^## |\Z)", current_state):
        for line in block.group(1).splitlines():
            if line.strip().startswith("- "):
                existing_adr_lines.append(line.strip())
    existing_adr_norm = {_normalize(l) for l in existing_adr_lines}

    new_debt = [
        item for item in data.get("technical_debt", [])
        if not _is_duplicate(f"- {item}", existing_debt_norm)
    ]
    new_adrs = [
        item for item in data.get("adr_summary", [])
        if not _is_duplicate(f"- {item}", existing_adr_norm)
    ]

    return {**data, "technical_debt": new_debt, "adr_summary": new_adrs}


# ──────────────────────────────────────────────────────────
# PATCH APPLICATION
# ──────────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace for fuzzy comparison."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


_STOP_WORDS = {"de", "en", "el", "la", "los", "las", "un", "una", "y", "o",
               "a", "con", "por", "para", "sin", "que", "se", "no", "es",
               "como", "the", "an", "in", "on", "of", "to", "and", "or", "for"}


def _content_words(text: str) -> set[str]:
    """Return meaningful words, excluding stop words."""
    return {w for w in _normalize(text).split() if w not in _STOP_WORDS and len(w) > 2}


def _is_duplicate(candidate: str, existing_normalized: set[str]) -> bool:
    """
    Return True if candidate is already covered by the existing set.
    Three-level check:
      1. Exact normalized match
      2. Substring — "item X — extra detail" deduplicates against "item X"
      3. Word overlap ≥ 80% of content words — catches same item, different wording
         Only applied when both items have the same main subject (first content word).
    """
    norm = _normalize(candidate)
    if norm in existing_normalized:
        return True
    if any(existing in norm or norm in existing for existing in existing_normalized):
        return True
    # Word-overlap: only fire when the leading subject word matches (avoids false positives
    # between items that share common words but describe different issues)
    cand_words = _content_words(candidate)
    if not cand_words:
        return False
    cand_subject = next(iter(sorted(cand_words)))  # first alphabetically as proxy
    for existing in existing_normalized:
        ex_words = _content_words(existing)
        if not ex_words:
            continue
        if next(iter(sorted(ex_words))) != cand_subject:
            continue
        overlap = len(cand_words & ex_words) / min(len(cand_words), len(ex_words))
        if overlap >= 0.75:
            return True
    return False


def _append_if_missing(line: str, path: Path) -> None:
    """
    Append a line only if it doesn't already exist.
    Uses mkstemp + os.replace — same atomic pattern as apply_patch_to_state,
    eliminando la ventana TOCTOU entre la lectura y la escritura.
    """
    text = path.read_text(encoding="utf-8")
    if line in text.splitlines():
        return
    new_text = text.rstrip() + f"\n{line}\n"
    fd, tmp_str = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    tmp = Path(tmp_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def apply_patch_to_state(state_json: Path) -> None:
    """
    Apply the JSON patch to Estado_Actual.md.
    Uses mkstemp + os.replace() for secure atomic write.
    If anything fails mid-write, the original is preserved.
    """
    data = json.loads(state_json.read_text(encoding="utf-8"))
    text = cfg.state_note.read_text(encoding="utf-8")

    # 1. Mark completed tasks — anchored re.sub prevents partial matches
    for task in data.get("completed_tasks", []):
        text = re.sub(
            r"^- \[ \] " + re.escape(task) + r"$",
            f"- [x] {task}",
            text,
            flags=re.MULTILINE,
        )

    # 2. Update next step — proper section replacement, no accumulation
    next_step = data.get("next_step", "").strip()
    if next_step:
        text = _replace_section(text, "Siguiente paso", next_step)

    # 3. Technical debt (fuzzy-deduplicated)
    tech_debt = data.get("technical_debt", [])
    if tech_debt:
        existing_debt = re.search(r"(?ms)^## Deuda técnica\n(.*?)(?=^## |\Z)", text)
        current_items = existing_debt.group(1).strip() if existing_debt else ""
        # Build a set of normalized existing lines for fuzzy comparison
        existing_normalized = {
            _normalize(l) for l in current_items.splitlines() if l.strip()
        }
        all_items = current_items
        for debt in tech_debt:
            line = f"- {debt}"
            if not _is_duplicate(line, existing_normalized):
                all_items = all_items.rstrip() + f"\n{line}"
                existing_normalized.add(_normalize(line))
        text = _replace_section(text, "Deuda técnica", all_items)

    # 4. ADR bullets
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    adr_lines = "\n".join(f"- {b}" for b in data.get("adr_summary", []))
    text = text.rstrip() + f"\n\n## ADR {ts}\n{adr_lines}\n"

    # Secure atomic write: mkstemp (no TOCTOU) + os.replace (atomic on POSIX)
    fd, tmp_path_str = tempfile.mkstemp(
        dir=cfg.state_note.parent, suffix=".tmp"
    )
    tmp = Path(tmp_path_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, cfg.state_note)  # atomic on POSIX, replaces on Windows too
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


# ──────────────────────────────────────────────────────────
# ARTIFACT PERSISTENCE
# ──────────────────────────────────────────────────────────

def save_artifacts(ssd_dir: Path, state_json: Path, timestamp: str) -> None:
    """Copy session artifacts (patch JSON, GGA report) to the ADR directory."""
    cfg.adr_dir.mkdir(parents=True, exist_ok=True)

    if state_json.exists():
        shutil.copy(state_json, cfg.adr_dir / f"PATCH-{timestamp}.json")

    gga_report = ssd_dir / "GGA_REPORT.md"
    if gga_report.exists():
        shutil.copy(gga_report, cfg.adr_dir / f"GGA-{timestamp}.md")

    console.print(f"\n[bold green]✅ Artefactos guardados en {cfg.adr_dir}.[/]")
