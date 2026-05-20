"""
Context extraction — smart loading from Estado_Actual.md.

ContextProvider is the stable interface for context backends (Qdrant, Postgres,
Git, Sentry…). Add new providers without touching orchestration code.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol, runtime_checkable

from rich.console import Console

from .config import cfg

console = Console()

_CONTEXT_SECTIONS = [
    "## Stack técnico",
    "## Siguiente paso",
    "## Pendiente",
    "## Deuda técnica",
]


# ──────────────────────────────────────────────────────────
# STABLE INTERFACE
# ──────────────────────────────────────────────────────────

@runtime_checkable
class ContextProvider(Protocol):
    """
    Stable interface for context retrieval.

    Implement this protocol to add new context sources without changing
    orchestration code.

    Future implementations could include:
        QdrantProvider, GitProvider, PostgresProvider, SentryProvider…
    """
    def retrieve(self, query: str) -> str:
        """Return a context string relevant to the given query/task."""
        ...


def _extract_section(lines: list[str], header: str) -> str:
    """Extract a single markdown section by exact header match."""
    result: list[str] = []
    inside = False
    for line in lines:
        if line.strip() == header:
            inside = True
            result.append(line)
        elif inside:
            if line.startswith("## ") and line.strip() != header:
                break
            result.append(line)
    return "\n".join(result)


def extract_smart_context(state_note: Path) -> str:
    """
    Load only relevant sections + the last ADR block.
    Avoids injecting full history (which degrades LLM coherence over time).
    """
    if not state_note.exists() or state_note.stat().st_size == 0:
        console.print("⚠️  Estado_Actual.md vacío o inexistente.", style="yellow")
        return ""

    content = state_note.read_text()
    lines   = content.splitlines()

    parts = [_extract_section(lines, h) for h in _CONTEXT_SECTIONS]
    parts = [p for p in parts if p]

    # Only the last ADR block — older ones are noise
    adr_blocks = re.findall(
        r"(## ADR \d{8}-\d{4}.*?)(?=\n## ADR \d{8}|\Z)",
        content,
        re.DOTALL,
    )
    if adr_blocks:
        parts.append(adr_blocks[-1].strip())

    return "\n\n".join(parts)


# ──────────────────────────────────────────────────────────
# CONTEXT PROVIDER
# ──────────────────────────────────────────────────────────

class QdrantContextProvider:
    """ContextProvider por defecto — retrieval semántico + estructural."""

    def retrieve(self, query: str) -> str:
        from .memory import index_state_note, semantic_search

        structural_str = extract_smart_context(cfg.state_note)
        index_state_note(cfg.state_note)
        semantic_str = semantic_search(query)

        return (
            f"CONTEXTO ESTRUCTURAL:\n{structural_str}\n\n"
            f"CONTEXTO SEMÁNTICO:\n{semantic_str}"
        )
