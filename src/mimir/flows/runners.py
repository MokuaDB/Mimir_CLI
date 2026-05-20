"""
Phase runners — individual phase execution and GGA sentinel.

Each function owns exactly one phase's lifecycle: prompt construction,
dispatch to the right subprocess (claude vs opencode), and console output.
No orchestration logic lives here.
"""
from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from ..config import cfg
from ..phases import PHASE_MAP
from ..runtime import get_model, run_claude, run_model
from ..prompt_utils import tag

console = Console()


def phase_completed(phase_id: str, ssd_dir: Path) -> bool:
    """Pure boolean check — no side effects, no output."""
    output = ssd_dir / f"{phase_id}.md"
    return output.exists() and output.stat().st_size > 0


def run_phase(
    phase_id: str,
    task: str,
    manifesto: str,
    context: str,
    ssd_dir: Path,
    log_dir: Path,
) -> None:
    """Generic phase runner — dispatches to claude or opencode based on PhaseConfig."""
    ph     = PHASE_MAP[phase_id]
    model  = "" if ph.uses_claude else get_model(phase_id)
    output = ssd_dir / f"{phase_id}.md"

    console.print(f"\n[bold blue][🚀 {phase_id}][/] [dim]{model}[/]")

    prompt = (
        f"{tag('MANIFESTO', manifesto)}\n\n"
        f"{tag('CONTEXT', context)}\n\n"
        f"{tag('TASK', task)}"
    )

    if ph.uses_claude:
        run_claude(prompt, output, log_dir)
    else:
        run_model(phase_id, prompt, output, log_dir, f"Ejecutando {phase_id}...")


def run_phase_apply(
    manifesto: str, context: str, ssd_dir: Path, log_dir: Path
) -> None:
    """Phase 8 — implementation driven by the approved design from phase 6."""
    design_file = ssd_dir / "6_DESIGN.md"
    if not design_file.exists():
        console.print("❌ 8_APPLY requiere 6_DESIGN.md — ejecuta las fases anteriores primero.", style="red")
        raise typer.Exit(1)
    design = design_file.read_text()
    prompt = (
        f"{tag('MANIFESTO', manifesto)}\n\n"
        f"{tag('CONTEXT', context)}\n\n"
        f"Implementa el código siguiendo este diseño:\n{tag('DESIGN', design)}"
    )
    console.print("\n[bold blue][🚀 8_APPLY][/]")
    run_model("8_APPLY", prompt, ssd_dir / "8_APPLY.md", log_dir, "Implementando...")


def run_phase_verify(ssd_dir: Path, log_dir: Path) -> None:
    """Phase 9 — Blue Team audit of the implemented code."""
    apply_file = ssd_dir / "8_APPLY.md"
    if not apply_file.exists():
        console.print("❌ 9_VERIFY requiere 8_APPLY.md — ejecuta la fase de implementación primero.", style="red")
        raise typer.Exit(1)
    code = apply_file.read_text()
    console.print("\n[bold blue][🚀 9_VERIFY][/]")
    run_model(
        "9_VERIFY",
        f"Auditoría Blue Team Profunda:\n{tag('CODE', code)}",
        ssd_dir / "9_VERIFY.md",
        log_dir,
        "Auditando...",
    )


def run_phase_pentest(ssd_dir: Path, log_dir: Path) -> None:
    """Phase 11 — Full security pentest feeding both code and prior audit."""
    apply_file  = ssd_dir / "8_APPLY.md"
    verify_file = ssd_dir / "9_VERIFY.md"
    if not apply_file.exists():
        console.print("❌ 11_SECURITY_PENTEST requiere 8_APPLY.md.", style="red")
        raise typer.Exit(1)
    if not verify_file.exists():
        console.print("❌ 11_SECURITY_PENTEST requiere 9_VERIFY.md — ejecuta 9_VERIFY primero.", style="red")
        raise typer.Exit(1)
    code  = apply_file.read_text()
    audit = verify_file.read_text()
    prompt = (
        "Eres el Pentester Blue Team. Analiza el codebase completo buscando fallos "
        "críticos de seguridad bajo OWASP Mobile Top 10 y OWASP API Security Top 10. "
        "Propón contramedidas concretas.\n\n"
        f"{tag('CODE', code)}\n\n"
        f"{tag('AUDIT_PREVIO', audit)}"
    )
    console.print("\n[bold blue][🚀 11_SECURITY_PENTEST][/]")
    run_model(
        "11_SECURITY_PENTEST",
        prompt,
        ssd_dir / "11_SECURITY_PENTEST.md",
        log_dir,
        "Pentestando...",
    )


def gga_sentinel(ssd_dir: Path, log_dir: Path) -> None:
    """
    Gentleman-Guardian-Angel — analyses the design for drift, architecture
    violations, and Blue Team risks before implementation begins.
    Model is read from global_agents.json like any other phase.

    In audit mode (no 6_DESIGN.md) falls back to analysing 8_APPLY.md.
    """
    design_file = ssd_dir / "6_DESIGN.md"
    apply_file  = ssd_dir / "8_APPLY.md"

    if design_file.exists():
        target     = design_file
        target_tag = "DESIGN"
    elif apply_file.exists():
        target     = apply_file
        target_tag = "CODE"
        console.print("[dim][👼 GGA] Sin 6_DESIGN.md — analizando código de 8_APPLY.md[/]")
    else:
        console.print("[dim][👼 GGA] Sin código ni diseño disponible — saltando[/]")
        return

    model = get_model("GGA")
    if not model:
        console.print(
            "⚠️  GGA: no hay modelo configurado en global_agents.json "
            "(añade clave 'GGA' bajo 'agents'). Saltando.",
            style="yellow",
        )
        return

    historical = ""
    if cfg.state_note.exists():
        historical = "\n".join(cfg.state_note.read_text().splitlines()[-100:])

    prompt = (
        "Eres el Gentleman-Guardian-Angel. Protege el proyecto.\n\n"
        "ANALIZA:\n"
        "1. Anti-Drift: Contradicciones con el historial.\n"
        "2. Clean Police: Lógica fuera de su capa.\n"
        "3. Blue Team Hardening: RLS, Secretos, Inyecciones.\n"
        "4. Cognitive Load: Complejidad innecesaria.\n"
        "5. Violaciones Clean Architecture.\n\n"
        f"{tag('HISTORIAL', historical)}\n\n"
        f"{tag(target_tag, target.read_text())}"
    )

    console.print("\n[bold cyan][👼 GGA][/]")
    run_model("GGA", prompt, ssd_dir / "GGA_REPORT.md", log_dir, "GGA analizando...")
