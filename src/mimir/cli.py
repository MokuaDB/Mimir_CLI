"""CLI entry point — all user-facing commands."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from .config import MIMIR_CONFIG_FILE, cfg, write_toml_config
from .dashboard import run_dashboard
from .flows    import run_audit_flow, run_full_flow, run_resume_flow
from .git_ops  import run_git_flow
from .locks import update_todo_locked

app = typer.Typer(
    help="Mimir — AI agent runtime para proyectos persistentes.",
    add_completion=False,
)
console = Console()


# ──────────────────────────────────────────────────────────
# INIT
# ──────────────────────────────────────────────────────────

@app.command()
def init() -> None:
    """
    Inicializa mimir: crea config y storage.

    Ejecutar una vez antes de usar mimir por primera vez.
    Seguro de relanzar: actualiza config si es necesario.
    """
    console.print("\n[bold blue]🔧 Configurando gentle...[/]\n")

    home_input = typer.prompt(
        "Directorio de storage",
        default=str(cfg.mimir_home),
    )
    project_input = typer.prompt(
        "ID del proyecto (vacío = storage global sin proyecto)",
        default=cfg.project_id or "",
    )

    mimir_home = Path(home_input).expanduser()
    project_id  = project_input.strip()

    write_toml_config(mimir_home, project_id)
    console.print(f"\n[green]✓[/] Config escrita en {MIMIR_CONFIG_FILE}")

    # Reload cfg with the new values
    cfg.mimir_home    = mimir_home
    cfg.project_id     = project_id
    cfg.__post_init__()

    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    cfg.adr_dir.mkdir(parents=True, exist_ok=True)

    if not cfg.state_note.exists():
        cfg.state_note.write_text("# Estado Actual\n")
    if not cfg.todo_file.exists():
        cfg.todo_file.write_text("# TODOs\n")

    console.print(f"[green]✓[/] Storage: {cfg.mimir_home}")
    console.print(
        "\n[dim]Para cambiar rutas: edita ~/.config/mimir/config.toml[/]"
    )


# ──────────────────────────────────────────────────────────
# START / RESUME
# ──────────────────────────────────────────────────────────

@app.command()
def start(
    task: str = typer.Argument(..., help="Tarea a ejecutar en esta sesión."),
    full: bool = typer.Option(False, "--full", help="Activa fases desactivadas (ej. 11_SECURITY_PENTEST)."),
) -> None:
    """Nueva sesión desde cero. Limpia .ssd/ y ejecuta las fases configuradas."""
    run_full_flow(task, full=full)


@app.command()
def resume(
    full: bool = typer.Option(False, "--full", help="Activa fases desactivadas (ej. 11_SECURITY_PENTEST)."),
) -> None:
    """Continúa la sesión en progreso desde la última fase completada."""
    console.print("[bold blue]🔄 Reanudando sesión en progreso...[/]")
    run_resume_flow(full=full)


# ──────────────────────────────────────────────────────────
# TODO
# ──────────────────────────────────────────────────────────

@app.command()
def todo() -> None:
    """Lee el primer TODO pendiente y lo ejecuta como sesión."""
    if not cfg.todo_file.exists():
        console.print(f"❌ TODO.md no encontrado en {cfg.todo_file}", style="red")
        raise typer.Exit(1)

    content = cfg.todo_file.read_text()
    match   = re.search(r"- \[ \] TODO: (.+)", content)
    if not match:
        console.print("✅ No hay TODOs pendientes.")
        raise typer.Exit(0)

    task = match.group(1).strip()
    console.print(f"\n[bold blue]📋 TODO detectado:[/] {task}")

    if not typer.confirm("¿Ejecutar esta tarea?", default=False):
        console.print("Abortado.")
        raise typer.Exit(0)

    if not update_todo_locked(
        f"- [ ] TODO: {task}",
        f"- [/] TODO: {task} (en progreso)",
    ):
        console.print(
            "⚠️  Tarea ya no está pendiente (modificada externamente).",
            style="yellow",
        )
        raise typer.Exit(1)
    console.print("📝 Tarea marcada como en progreso.")

    try:
        run_full_flow(task)
        update_todo_locked(
            f"- [/] TODO: {task} (en progreso)",
            f"- [x] TODO: {task}",
        )
        console.print("✅ Tarea marcada como completada.")
    except (typer.Exit, SystemExit, Exception):
        # Explicit rollback on any failure or abort
        update_todo_locked(
            f"- [/] TODO: {task} (en progreso)",
            f"- [ ] TODO: {task}",
        )
        console.print("[yellow]⚠️  Tarea revertida a pendiente.[/]")
        raise


@app.command()
def git() -> None:
    """
    Commit y push con escaneo de seguridad Blue Team.

    Verifica .gitignore, bloquea ficheros peligrosos (.env, *.key…),
    escanea secretos en el stage, comprueba la rama y guía el commit + push.
    """
    run_git_flow()


# ──────────────────────────────────────────────────────────
# AUDIT
# ──────────────────────────────────────────────────────────

@app.command()
def patch() -> None:
    """
    Aplica manualmente el patch de estado desde .ssd/project_state.json.

    Útil cuando el pipeline falla a medias (fase 11, GGA, etc.) y ya tienes
    el JSON listo — ya sea generado por mimir o escrito a mano.
    """
    from .patching import apply_patch_to_state, save_artifacts
    from .config   import validate_env
    from datetime  import datetime

    state_json = Path.cwd() / ".ssd" / "project_state.json"

    if not state_json.exists():
        console.print(f"❌ No existe {state_json}", style="red")
        console.print("   Crea el fichero o ejecuta 'mimir start' para generarlo.")
        raise typer.Exit(1)

    validate_env()

    console.print(f"\n[bold blue]🔧 Aplicando patch desde {state_json}[/]")

    try:
        apply_patch_to_state(state_json)
        console.print("[green]✓[/] Estado_Actual.md actualizado.")
    except Exception as exc:
        console.print(f"❌ Error aplicando patch: {exc}", style="red")
        raise typer.Exit(1)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    ssd_dir   = Path.cwd() / ".ssd"
    save_artifacts(ssd_dir, state_json, timestamp)
    console.print("[bold green]✅ Patch completado.[/]")


@app.command()
def audit(
    path: Optional[str] = typer.Argument(
        None,
        help="Fichero o directorio a auditar. Sin argumento usa 'git diff HEAD'.",
    ),
) -> None:
    """
    Audita código existente sin el pipeline completo.

    Corre 9_VERIFY + 11_SECURITY_PENTEST + GGA y guarda los reportes en ADR.
    Útil cuando ya tienes código escrito y quieres solo el análisis de seguridad.

    Ejemplos:
        mimir audit                        # cambios en git diff HEAD
        mimir audit lib/auth/jwt_service.dart
        mimir audit src/api/
    """
    source = Path(path) if path else None
    run_audit_flow(source)


# ──────────────────────────────────────────────────────────
# DASHBOARD
# ──────────────────────────────────────────────────────────

@app.command()
def dashboard(
    project: Optional[str] = typer.Option(
        None,
        "--project", "-p",
        help="ID de proyecto a inspeccionar (por defecto usa el config activo).",
    ),
    cwd: Optional[str] = typer.Option(
        None,
        "--cwd",
        help="Ruta raíz del proyecto para el árbol/git. "
             "Solo necesario si no hay sesión previa guardada.",
    ),
    output_limit: int = typer.Option(
        88_000,
        "--output-limit",
        help="Límite soft de output tokens para el cálculo de ventana rolling.",
    ),
    window: float = typer.Option(
        5.0,
        "--window",
        help="Horas de la ventana de rate-limit de Claude (por defecto 5).",
    ),
) -> None:
    """
    Dashboard de sesión en tiempo real — estilo btop/htop.

    Muestra el pipeline de fases con modelos y tiempos históricos,
    uso de tokens con estimación de la ventana de rate-limit de Claude,
    último ADR, árbol de archivos filtrado, archivos modificados
    recientemente y git status compacto.

    La ruta del proyecto se lee automáticamente de la última sesión guardada.
    Si nunca has lanzado 'mimir start' en ese proyecto, usa --cwd.

    Ejemplos:
        mimir dashboard
        mimir dashboard --project omnidex
        mimir dashboard --project relik --output-limit 50000 --window 8
        mimir dashboard --project relik --cwd ~/code/relik
    """
    run_dashboard(
        output_limit=output_limit,
        window_hours=window,
        project_id=project,
        cwd_override=cwd,
    )


# ──────────────────────────────────────────────────────────
# STATUS / CONFIG
# ──────────────────────────────────────────────────────────

@app.command()
def status() -> None:
    """Muestra qué fases están completadas en .ssd/"""
    ssd_dir  = Path.cwd() / ".ssd"
    existing = [f for f in ssd_dir.glob("*.md") if f.is_file()] if ssd_dir.exists() else []
    if not existing:
        console.print("📭 No hay sesión en progreso en .ssd/")
        return
    console.print("[bold blue]📂 Sesión en progreso:[/]")
    for f in sorted(existing, key=lambda p: p.name):
        console.print(f"  [green]✓[/] {f.name}")


@app.command()
def config() -> None:
    """Muestra la configuración activa y dónde editarla."""
    exists = MIMIR_CONFIG_FILE.exists()

    console.print(f"\n[bold blue]📋 Configuración activa:[/]")
    console.print(
        f"  Fichero:     {MIMIR_CONFIG_FILE} "
        f"{'[green](existe)[/]' if exists else '[yellow](no existe — usando defaults)[/]'}"
    )
    console.print(f"  Storage:     {cfg.mimir_home}")
    console.print(f"  Manifesto:   {cfg.manifesto_file}")
    console.print(f"  Agents:      {cfg.agent_conf}")

    if exists:
        console.print(f"\n[dim]── {MIMIR_CONFIG_FILE} ──[/]")
        console.print(MIMIR_CONFIG_FILE.read_text().rstrip())
    else:
        console.print(
            "\n[yellow]Ejecuta 'mimir init' para crear el fichero de configuración.[/]"
        )
