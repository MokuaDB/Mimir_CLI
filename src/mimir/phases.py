"""Declarative phase pipeline — eliminates hardcoded conditionals."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PhaseConfig:
    id: str
    default_task: str
    uses_claude: bool     = False
    checkpoint_after: bool = False
    timeout_seconds: int  = 1800
    enabled: bool         = True   # False = skipped unless --full flag is passed


PHASES: list[PhaseConfig] = [
    PhaseConfig("1_ORCHESTRATOR",      "Plan de sesión.",    uses_claude=True),
    PhaseConfig("2_INIT",              "Analiza código."),
    PhaseConfig("3_EXPLORE",           "Riesgos."),
    PhaseConfig("4_PROPOSE",           "Propuestas."),
    PhaseConfig("5_SPEC",              "Especificaciones.", uses_claude=True),
    PhaseConfig("6_DESIGN",            "Arquitectura.",     uses_claude=True, checkpoint_after=True),
    PhaseConfig("7_TASK",              "Plan de tareas."),
    PhaseConfig("8_APPLY",             "Implementa."),
    PhaseConfig("9_VERIFY",            "Auditoría."),
    PhaseConfig(
        "11_SECURITY_PENTEST",
        "Pentest de seguridad.",
        timeout_seconds=7200,
        enabled=False,   # heavy — run manually with 'mimir start --full' or 'mimir audit'
    ),
    # 10_ARCHIVE removed intentionally — replaced by the JSON patch system
]

PHASE_MAP: dict[str, PhaseConfig] = {p.id: p for p in PHASES}
