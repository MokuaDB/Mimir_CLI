"""Session telemetry — tracks AI time, human checkpoint time, and token usage.

At session end, call save_session(state_dir) to persist data used by the dashboard:
  - session_stats.json    → last session summary (overwritten each run)
  - token_history.json    → rolling log of token entries with timestamps
                            (used for rate-limit estimation in dashboard)
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from rich.console import Console

console = Console()

# Entries older than this are pruned from token_history.json on each save.
# 48 h gives enough headroom for multi-day projects while keeping the file small.
_HISTORY_TTL_HOURS = 48


@dataclass
class Telemetry:
    start_time: float         = field(default_factory=time.time)
    input_tokens: int         = 0
    output_tokens: int        = 0
    checkpoint_seconds: float = 0.0
    phase_times: dict[str, float] = field(default_factory=dict)

    def add_tokens(self, inp: int, out: int) -> None:
        self.input_tokens  += inp
        self.output_tokens += out

    # ──────────────────────────────────────────────────────
    # DISK PERSISTENCE  (called once by orchestrator._finalize)
    # ──────────────────────────────────────────────────────

    def save_session(self, state_dir: Path) -> None:
        """
        Persist session data for the dashboard.

        session_stats.json  — overwritten each run (last-session snapshot)
        token_history.json  — appended; old entries (>48 h) are pruned

        Failures are swallowed silently: telemetry persistence must never
        crash a session that otherwise completed successfully.
        """
        if not state_dir.exists():
            return

        try:
            self._write_session_stats(state_dir / "session_stats.json")
        except Exception:
            pass

        try:
            self._append_token_history(state_dir / "token_history.json")
        except Exception:
            pass

    def _write_session_stats(self, path: Path) -> None:
        from pathlib import Path as _Path
        data = {
            "timestamp":     time.time(),
            "project_cwd":   str(_Path.cwd()),   # used by dashboard to locate project root
            "input_tokens":  self.input_tokens,
            "output_tokens": self.output_tokens,
            "phase_times":   {k: round(v, 1) for k, v in self.phase_times.items()},
        }
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _append_token_history(self, path: Path) -> None:
        # Load existing history
        history: list[dict] = []
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    history = raw
            except Exception:
                history = []

        # Append this session's token usage
        if self.input_tokens or self.output_tokens:
            history.append({
                "ts":     time.time(),
                "input":  self.input_tokens,
                "output": self.output_tokens,
            })

        # Prune entries beyond TTL to keep the file bounded
        cutoff = time.time() - _HISTORY_TTL_HOURS * 3600
        history = [e for e in history if e.get("ts", 0) >= cutoff]

        path.write_text(json.dumps(history, indent=2), encoding="utf-8")

    # ──────────────────────────────────────────────────────
    # CONSOLE SUMMARY  (unchanged)
    # ──────────────────────────────────────────────────────

    def print_summary(self) -> None:
        ai_elapsed = time.time() - self.start_time - self.checkpoint_seconds
        ai_m, ai_s = divmod(int(ai_elapsed), 60)
        ck_m, ck_s = divmod(int(self.checkpoint_seconds), 60)
        total = self.input_tokens + self.output_tokens

        console.print("\n[bold yellow]━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━[/]")
        console.print("[bold yellow]  📊 TELEMETRÍA DE SESIÓN[/]")
        console.print("[bold yellow]━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━[/]")
        console.print(f"  ⏱️  Tiempo IA:       {ai_m}m {ai_s}s")
        console.print(f"  ⏸️  Tiempo humano:   {ck_m}m {ck_s}s")
        console.print(
            f"  💰 Tokens Claude:  in={self.input_tokens} | "
            f"out={self.output_tokens} | total={total}"
        )
        if self.phase_times:
            console.print("  📈 Por fase:")
            for pid, t in sorted(self.phase_times.items()):
                m, s = divmod(int(t), 60)
                console.print(f"     {pid}: {m}m {s}s")
        console.print("[bold yellow]━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━[/]")


# Module-level singleton — shared across all modules via import
telemetry = Telemetry()
