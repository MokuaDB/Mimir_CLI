"""
Orchestration flows — full session, resumable session, and audit-only flow.

Composes runners (phase execution) and interactive (human pauses) layers.
Owns the .ssd/ lifecycle, state patches, and session telemetry.
No prompt construction or subprocess management lives here.
"""
from __future__ import annotations

import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console

from ..config import cfg, validate_env
from ..context import ContextProvider
from ..locks import acquire_lock
from ..context import QdrantContextProvider
from ..patch_generator import generate_project_patch
from ..patching import apply_patch_to_state, save_artifacts
from ..phases import PHASE_MAP, PHASES
from ..telemetry import telemetry
from .interactive import (
    _show_and_amend_design,
    _show_gga_report,
    _show_task_plan,
    checkpoint,
)
from .runners import (
    gga_sentinel,
    phase_completed,
    run_phase,
    run_phase_apply,
    run_phase_pentest,
    run_phase_verify,
)

console = Console()


# ──────────────────────────────────────────────────────────
# SHARED INTERNALS
# ──────────────────────────────────────────────────────────

def _run_phases_1_7(
    manifesto: str,
    context: str,
    ssd_dir: Path,
    log_dir: Path,
    resume: bool = False,
    full: bool = False,
) -> None:
    for ph in PHASES[:7]:   # 1_ORCHESTRATOR → 7_TASK
        if not ph.enabled and not full:
            console.print(f"\n[dim][⏭️  {ph.id}] Desactivado (usa --full para activar)[/]")
            continue
        if resume and phase_completed(ph.id, ssd_dir):
            console.print(f"\n[dim][⏭️  {ph.id}] Ya completado, saltando...[/]")
            continue
        run_phase(ph.id, ph.default_task, manifesto, context, ssd_dir, log_dir)


def _finalize(
    ssd_dir: Path,
    log_dir: Path,
    state_json: Path,
    timestamp: str,
) -> None:
    # Backup before any modification (preserves clean pre-patch state)
    if cfg.state_note.exists():
        shutil.copy(cfg.state_note, cfg.adr_dir / f"Estado_Backup-{timestamp}.md")

    generate_project_patch(ssd_dir, log_dir, state_json)
    apply_patch_to_state(state_json)
    save_artifacts(ssd_dir, state_json, timestamp)

    from ..timings import save_timings
    if telemetry.phase_times:
        save_timings(telemetry.phase_times)

    telemetry.save_session(cfg.state_dir)   # persist for dashboard


# ──────────────────────────────────────────────────────────
# PUBLIC FLOWS
# ──────────────────────────────────────────────────────────

def run_full_flow(
    task: str,
    full: bool = False,
    provider: ContextProvider | None = None,
) -> None:
    """
    Full session from scratch.

    full=True  → activates disabled phases (e.g. 11_SECURITY_PENTEST).
    provider   → swap context backend without touching this function.
    """
    if provider is None:
        provider = QdrantContextProvider()
    acquire_lock()

    ssd_dir    = Path.cwd() / ".ssd"
    log_dir    = ssd_dir / "logs"
    state_json = ssd_dir / "project_state.json"

    ssd_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)
    cfg.adr_dir.mkdir(parents=True, exist_ok=True)

    validate_env()

    for f in list(ssd_dir.glob("*.md")) + list(ssd_dir.glob("*.json")):
        f.unlink()
    console.print("🧹 Nueva sesión")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    manifesto = cfg.manifesto_file.read_text()
    console.print("📡 Sincronizando memoria...")
    context = provider.retrieve(task)

    _run_phases_1_7(manifesto, context, ssd_dir, log_dir, full=full)

    _show_and_amend_design(ssd_dir, log_dir, manifesto, context)
    _show_task_plan(ssd_dir)
    gga_sentinel(ssd_dir, log_dir)
    _show_gga_report(ssd_dir)
    telemetry.print_summary()

    if not checkpoint("¿Proceder con la implementación?"):
        console.print("Abortado. Usa 'mimir resume' para continuar.")
        raise typer.Exit(0)

    run_phase_apply(manifesto, context, ssd_dir, log_dir)
    run_phase_verify(ssd_dir, log_dir)

    pentest = PHASE_MAP.get("11_SECURITY_PENTEST")
    if pentest and (pentest.enabled or full):
        run_phase_pentest(ssd_dir, log_dir)
    else:
        console.print(
            "\n[dim][⏭️  11_SECURITY_PENTEST] Desactivado. "
            "Usa 'mimir audit' para ejecutarlo cuando quieras.[/]"
        )

    _finalize(ssd_dir, log_dir, state_json, timestamp)


def run_resume_flow(
    full: bool = False,
    provider: ContextProvider | None = None,
) -> None:
    """Resume a session from the last completed phase."""
    if provider is None:
        provider = QdrantContextProvider()
    acquire_lock()

    ssd_dir    = Path.cwd() / ".ssd"
    log_dir    = ssd_dir / "logs"
    state_json = ssd_dir / "project_state.json"

    ssd_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)
    cfg.adr_dir.mkdir(parents=True, exist_ok=True)

    validate_env()

    existing = [f for f in ssd_dir.glob("*.md") if f.is_file()]
    if not existing:
        console.print("❌ No hay sesión en progreso — usa 'mimir start \"tarea\"'")
        raise typer.Exit(1)

    console.print("\n[bold blue]📂 Estado actual del .ssd/:[/]")
    for f in sorted(existing, key=lambda p: p.name):
        console.print(f"  [green]✓[/] {f.name}")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    manifesto = cfg.manifesto_file.read_text()
    console.print("\n📡 Sincronizando memoria...")
    context = provider.retrieve("resume")

    _run_phases_1_7(manifesto, context, ssd_dir, log_dir, resume=True, full=full)

    gga_report = ssd_dir / "GGA_REPORT.md"
    if gga_report.exists():
        console.print("\n[dim][⏭️  GGA] Reporte ya existe, saltando...[/]")
    else:
        _show_and_amend_design(ssd_dir, log_dir, manifesto, context)
        _show_task_plan(ssd_dir)
        gga_sentinel(ssd_dir, log_dir)

    _show_gga_report(ssd_dir)
    telemetry.print_summary()

    if not phase_completed("8_APPLY", ssd_dir):
        if not checkpoint("¿Proceder con la implementación?"):
            console.print("Abortado. Usa 'mimir resume' de nuevo.")
            raise typer.Exit(0)
        run_phase_apply(manifesto, context, ssd_dir, log_dir)

    if not phase_completed("9_VERIFY", ssd_dir):
        run_phase_verify(ssd_dir, log_dir)

    pentest = PHASE_MAP.get("11_SECURITY_PENTEST")
    if not phase_completed("11_SECURITY_PENTEST", ssd_dir):
        if pentest and (pentest.enabled or full):
            run_phase_pentest(ssd_dir, log_dir)
        else:
            console.print(
                "\n[dim][⏭️  11_SECURITY_PENTEST] Desactivado. "
                "Usa 'mimir audit' para ejecutarlo cuando quieras.[/]"
            )

    _finalize(ssd_dir, log_dir, state_json, timestamp)


def run_audit_flow(source_path: Path | None) -> None:
    """
    Audit existing code without running the full 9-phase pipeline.
    Runs 9_VERIFY + 11_SECURITY_PENTEST + GGA and saves reports to ADR.

    source_path: file or directory to audit.
                 None → uses git diff HEAD (changed files only).
    """
    acquire_lock()

    ssd_dir    = Path.cwd() / ".ssd"
    log_dir    = ssd_dir / "logs"
    state_json = ssd_dir / "project_state.json"

    ssd_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)
    cfg.adr_dir.mkdir(parents=True, exist_ok=True)

    validate_env()

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")

    code = _collect_audit_source(source_path)
    if not code.strip():
        console.print("❌ No se encontró código para auditar.", style="red")
        raise typer.Exit(1)

    lines = code.splitlines()
    console.print(
        f"\n[bold blue]🔍 Auditando[/] {len(lines)} líneas"
        f"{f' de {source_path}' if source_path else ' (git diff HEAD)'}"
    )

    # Write to 8_APPLY.md so existing phase runners can read it
    apply_file = ssd_dir / "8_APPLY.md"
    apply_file.write_text(code)

    run_phase_verify(ssd_dir, log_dir)
    run_phase_pentest(ssd_dir, log_dir)
    gga_sentinel(ssd_dir, log_dir)
    _show_gga_report(ssd_dir)

    from ..timings import save_timings
    if telemetry.phase_times:
        save_timings(telemetry.phase_times)
    telemetry.save_session(cfg.state_dir)   # persist for dashboard
    save_artifacts(ssd_dir, state_json, timestamp)
    telemetry.print_summary()
    console.print("\n[bold green]✅ Auditoría completada.[/]")


# ──────────────────────────────────────────────────────────
# AUDIT SOURCE COLLECTION
# ──────────────────────────────────────────────────────────

def _collect_audit_source(source_path: Path | None) -> str:
    """
    Collect source code for auditing.
    - source_path is a file → read that file
    - source_path is a directory → collect all source files recursively
    - source_path is None → try git diff HEAD; fall back to current directory
    """
    _EXTENSIONS  = {".dart", ".py", ".ts", ".js", ".tsx", ".jsx", ".go"}
    _IGNORE_DIRS = {"__pycache__", ".git", "build", "node_modules", ".ssd", ".dart_tool"}

    if source_path is not None:
        if source_path.is_file():
            return source_path.read_text()
        if source_path.is_dir():
            return _collect_dir(source_path, _EXTENSIONS, _IGNORE_DIRS)
        console.print(f"❌ Ruta no encontrada: {source_path}", style="red")
        raise typer.Exit(1)

    # Try git diff HEAD first — minimises noise vs full directory scan
    try:
        result = subprocess.run(
            ["git", "diff", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    console.print(
        "[yellow]⚠️  Sin git diff. Recopilando ficheros fuente del directorio actual...[/]"
    )
    return _collect_dir(Path.cwd(), _EXTENSIONS, _IGNORE_DIRS)


def _collect_dir(root: Path, extensions: set[str], ignore: set[str]) -> str:
    parts: list[str] = []
    for f in sorted(root.rglob("*")):
        if any(part in ignore for part in f.parts):
            continue
        if f.is_file() and f.suffix in extensions:
            try:
                rel = f.relative_to(root)
                parts.append(f"# {rel}\n{f.read_text()}")
            except Exception:
                pass
    return "\n\n".join(parts)
