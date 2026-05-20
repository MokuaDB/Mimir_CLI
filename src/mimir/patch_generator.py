"""
Patch generator — asks Claude to summarise a session as structured JSON.

Separated from patching.py so that the AI call and the filesystem mutation
can fail, be debugged, and be retried independently.

If generation succeeds but application fails later, re-run `mimir patch`
— it reads the already-written state_json without calling Claude again.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import typer
from rich.console import Console

from .config import cfg
from .patching import _PATCH_REQUIRED, validate_patch_schema
from .runtime import run_claude
from .prompt_utils import tag

console = Console()


def generate_project_patch(ssd_dir: Path, log_dir: Path, state_json: Path) -> None:
    """
    Ask Claude to produce a structured JSON summary of the session and write
    it to state_json.

    Strips markdown fences from the response (Claude adds them despite
    instructions) and validates the schema before returning. Raises
    typer.Exit(1) on JSON decode error or schema mismatch so the caller
    can surface a clear error without applying a corrupt patch.
    """
    phase_files = sorted(
        (
            f for f in ssd_dir.iterdir()
            if f.is_file() and re.match(r"^\d+_.*\.md$", f.name)
        ),
        key=lambda p: int(re.match(r"^(\d+)_", p.name).group(1)),  # type: ignore[union-attr]
    )
    session_summary = "\n\n".join(f.read_text(encoding="utf-8") for f in phase_files)
    current_state   = cfg.state_note.read_text(encoding="utf-8") if cfg.state_note.exists() else ""

    prompt = (
        "Analiza el progreso de la sesión.\n\n"
        "Devuelve SOLO JSON válido.\n\n"
        "Formato:\n"
        '{\n  "completed_tasks": [],\n  "pending_tasks": [],\n'
        '  "technical_debt": [],\n  "next_step": "",\n  "adr_summary": []\n}\n\n'
        "REGLAS:\n"
        "- NO escribas markdown\n"
        "- NO reescribas documentos\n"
        "- NO inventes tareas\n"
        "- SOLO usa hechos confirmados\n\n"
        f"{tag('ESTADO_ACTUAL', current_state)}\n\n"
        f"{tag('RESUMEN_SESION', session_summary)}"
    )

    run_claude(prompt, state_json, log_dir)

    # Claude may wrap JSON in markdown fences or add preamble text despite
    # instructions. Extract only the outermost { … } to be safe.
    raw_text = state_json.read_text(encoding="utf-8").strip()
    start = raw_text.find("{")
    end   = raw_text.rfind("}") + 1
    if start != -1 and end > start:
        raw_text = raw_text[start:end]
    state_json.write_text(raw_text, encoding="utf-8")

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        console.print(f"❌ JSON inválido en state_json: {exc}", style="red")
        raise typer.Exit(1)

    if not validate_patch_schema(data):
        missing = _PATCH_REQUIRED - set(data.keys()) if isinstance(data, dict) else _PATCH_REQUIRED
        console.print(
            f"❌ JSON no tiene el schema esperado. Faltan o inválidos: {missing}",
            style="red",
        )
        raise typer.Exit(1)
