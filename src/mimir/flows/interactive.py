"""
Interactive review — human-in-the-loop pauses, pager display, and design
amendment pass.

All functions here produce output for the human and may block waiting for
input. No AI subprocess calls except the optional design-amendment re-run.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from ..runtime import run_claude
from ..prompt_utils import tag
from ..telemetry import telemetry

console = Console()


def checkpoint(message: str) -> bool:
    """Human confirmation pause. Checkpoint time is excluded from AI telemetry."""
    console.print(f"\n[bold yellow]⚠️  {message}[/]")
    start  = time.time()
    answer = typer.prompt("¿Proceder? (s/n)", default="n")
    telemetry.checkpoint_seconds += time.time() - start
    return answer.strip().lower() == "s"


_FEEDBACK_SENTINEL = "## FEEDBACK"
_FEEDBACK_HINT = (
    "<!-- Escribe aquí tus correcciones o instrucciones. "
    "Borra esta línea y deja vacío para continuar sin cambios. -->"
)


def _inject_feedback_section(design_file: Path) -> None:
    """Append the FEEDBACK section to 6_DESIGN.md if not already present."""
    content = design_file.read_text(encoding="utf-8")
    if _FEEDBACK_SENTINEL in content:
        return
    with design_file.open("a", encoding="utf-8") as fh:
        fh.write(f"\n\n---\n{_FEEDBACK_SENTINEL}\n{_FEEDBACK_HINT}\n")


def _extract_feedback(design_file: Path) -> str:
    """
    Extract the content written under ## FEEDBACK.

    Returns empty string if the section is missing, empty, or contains
    only the hint comment — meaning the user wants no changes.
    """
    content = design_file.read_text(encoding="utf-8")
    if _FEEDBACK_SENTINEL not in content:
        return ""

    after = content.split(_FEEDBACK_SENTINEL, 1)[1]
    # Strip the hint comment and surrounding whitespace
    feedback = after.replace(_FEEDBACK_HINT, "").strip()
    return feedback


def _open_in_editor(path: Path) -> None:
    """
    Open a file in the user's preferred editor ($VISUAL > $EDITOR > nvim > vi).
    Blocks until the editor exits.
    """
    import os
    import shutil

    editor = (
        os.environ.get("VISUAL")
        or os.environ.get("EDITOR")
        or shutil.which("nvim")
        or shutil.which("vim")
        or "vi"
    )
    # Use os.execvp-style via subprocess so the editor gets a proper TTY
    subprocess.call([editor, str(path)])


def _show_and_amend_design(
    ssd_dir: Path, log_dir: Path, manifesto: str, context: str
) -> None:
    """
    Open 6_DESIGN.md in the user's editor with a FEEDBACK section appended.

    The user reads the design and writes corrections under ## FEEDBACK.
    Mimir extracts only that section and runs a refinement pass if non-empty.
    The rest of the design is never treated as feedback — no need to delete anything.
    """
    design_file = ssd_dir / "6_DESIGN.md"
    design = design_file.read_text(encoding="utf-8")

    _inject_feedback_section(design_file)

    console.print(
        "\n[bold blue]📐 Abriendo diseño en el editor...[/]  "
        "[dim]Escribe bajo ## FEEDBACK y guarda. Vacío = sin cambios.[/]"
    )
    _open_in_editor(design_file)

    feedback = _extract_feedback(design_file)
    if not feedback:
        console.print("[dim]Sin feedback — continuando con el diseño actual.[/]")
        return

    console.print("\n[bold blue]🔄 Refinando diseño con tus instrucciones...[/]")
    amendment_prompt = (
        "Eres el arquitecto. El usuario ha revisado el diseño y tiene correcciones.\n\n"
        f"{tag('DISEÑO_ORIGINAL', design)}\n\n"
        f"{tag('CORRECCIONES_USUARIO', feedback)}\n\n"
        "Produce el diseño corregido COMPLETO incorporando las instrucciones del usuario. "
        "Mantén intacto todo lo que no se haya pedido modificar explícitamente. "
        "NO incluyas la sección ## FEEDBACK en el output."
    )
    run_claude(amendment_prompt, design_file, log_dir)
    console.print("[green]✓[/] Diseño actualizado con tus correcciones.")


def _show_gga_report(ssd_dir: Path) -> None:
    """Show GGA report rendered as Markdown in a pager."""
    gga_file = ssd_dir / "GGA_REPORT.md"
    if not gga_file.exists():
        return

    with console.pager(styles=True):
        console.print(
            Panel(
                Markdown(gga_file.read_text()),
                title="[bold cyan]👼 REPORTE GGA[/]",
                subtitle="[dim]q para salir[/]",
                border_style="cyan",
                padding=(1, 2),
            )
        )


def _show_task_plan(ssd_dir: Path) -> None:
    """
    Show a preview of 7_TASK.md rendered as Markdown.
    Informational only — no user action required.
    """
    task_file = ssd_dir / "7_TASK.md"
    if not task_file.exists():
        return

    lines   = task_file.read_text().splitlines()
    preview = "\n".join(lines[:50])
    suffix  = (
        f"\n\n[dim]… {len(lines) - 50} líneas más en .ssd/7_TASK.md[/]"
        if len(lines) > 50
        else ""
    )

    console.print(
        Panel(
            Markdown(preview + suffix),
            title="[bold blue]📋 PLAN DE TAREAS — 7_TASK[/]",
            subtitle="[dim]solo informativo[/]",
            border_style="blue",
            padding=(1, 2),
        )
    )
