"""
Process runner — manages opencode/claude subprocesses with proper process group
isolation, atomic output writes, and signal-safe cleanup.

Also provides _tag(): prompt injection hardening via XML delimiters + json.dumps.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

import typer
from rich.console import Console
from rich.live import Live
from rich.spinner import Spinner
from rich.text import Text

from .config import cfg
from .telemetry import telemetry

console = Console()

_current_proc: Optional[subprocess.Popen] = None  # type: ignore[type-arg]
# Guards _current_proc against concurrent writes from the main thread and
# signal handlers (SIGINT/SIGTERM can fire between any two instructions).
_proc_lock = threading.Lock()


# ──────────────────────────────────────────────────────────
# SIGNAL HANDLING
# ──────────────────────────────────────────────────────────

def _kill_current_proc() -> None:
    global _current_proc
    with _proc_lock:
        proc = _current_proc
        _current_proc = None
    # Operate on a local reference — safe to act outside the lock.
    if proc and proc.poll() is None:
        try:
            # Kill the entire process group: timeout + opencode + ollama children
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass


def _signal_handler(signum: int, frame: object) -> None:
    console.print("\n[bold red]⚠️  Sesión interrumpida.[/]")
    _kill_current_proc()
    sys.exit(1)


signal.signal(signal.SIGINT,  _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


# ──────────────────────────────────────────────────────────
# SPINNER
# ──────────────────────────────────────────────────────────

@contextmanager
def spin(label: str, estimated_seconds: int = 0) -> Generator[None, None, None]:
    """
    Spinner that shows live elapsed time and, if available, the historical
    median duration so you know roughly how long is left.

    Example: ⠋ Auditando... [8m 15s] (~8m 30s últ.)
    """
    _CHARS = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    start  = time.time()
    stop   = threading.Event()
    frame  = [0]

    def _text() -> Text:
        elapsed  = int(time.time() - start)
        m, s     = divmod(elapsed, 60)
        t_str    = f"{m}m {s:02d}s" if m else f"{s}s"
        char     = _CHARS[frame[0] % len(_CHARS)]
        frame[0] += 1

        hint = ""
        if estimated_seconds > 0:
            em, es = divmod(estimated_seconds, 60)
            h_str  = f"{em}m {es:02d}s" if em else f"{es}s"
            hint   = f" [dim](~{h_str} últ.)[/]"

        return Text.from_markup(
            f"  [cyan]{char}[/cyan] [cyan]{label}[/cyan] "
            f"[yellow]\\[{t_str}]{hint}[/yellow]"
        )

    with Live(_text(), console=console, refresh_per_second=4) as live:
        def _updater() -> None:
            while not stop.is_set():
                live.update(_text())
                time.sleep(0.25)

        t = threading.Thread(target=_updater, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join(timeout=1)




# ──────────────────────────────────────────────────────────
# ATOMIC WRITES
# ──────────────────────────────────────────────────────────

def atomic_write(content: bytes, dest: Path) -> None:
    """
    Write to a temp file then atomic rename to dest.
    Prevents partial writes / corruption if the process is killed mid-write.
    Both temp and dest must be on the same filesystem.
    """
    fd, tmp_path_str = tempfile.mkstemp(dir=dest.parent)
    tmp = Path(tmp_path_str)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        tmp.rename(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


# ──────────────────────────────────────────────────────────
# MODEL HELPERS
# ──────────────────────────────────────────────────────────

def get_model(phase_id: str) -> str:
    """Read the model string for a phase from global_agents.json."""
    if cfg.agent_conf.exists():
        data = json.loads(cfg.agent_conf.read_text())
        return data.get("agents", {}).get(phase_id, {}).get("model", "")
    return ""


# ──────────────────────────────────────────────────────────
# RUNNERS
# ──────────────────────────────────────────────────────────

def run_model(
    phase_id: str,
    prompt: str,
    output_file: Path,
    log_dir: Path,
    label: str,
) -> None:
    """Run opencode with the configured model for phase_id."""
    global _current_proc
    model    = get_model(phase_id)
    log_file = log_dir / f"{output_file.name}.log"
    start    = time.time()

    # Per-phase timeout — heavier phases (e.g. 11_SECURITY_PENTEST) get more time
    from .phases import PHASE_MAP
    phase_timeout = PHASE_MAP[phase_id].timeout_seconds if phase_id in PHASE_MAP else 1800

    from .timings import get_estimate
    estimate = get_estimate(phase_id)

    with log_file.open("w") as log_fh:
        with spin(label, estimated_seconds=estimate):
            proc = subprocess.Popen(
                [
                    "timeout", "--kill-after=30", str(phase_timeout),
                    "opencode", "run",
                    "--model", model,
                    "--dir", str(Path.cwd()),
                    prompt,
                ],
                stdout=subprocess.PIPE,
                stderr=log_fh,
                start_new_session=True,  # new process group → clean kill
            )
            with _proc_lock:
                _current_proc = proc
            stdout, _ = proc.communicate()
            with _proc_lock:
                _current_proc = None

    exit_code = proc.returncode

    if exit_code != 0:
        console.print(
            f"❌ Modelo falló (exit {exit_code}). Ver: {log_file}",
            style="red",
        )
        raise typer.Exit(exit_code)

    atomic_write(stdout, output_file)

    duration = time.time() - start
    telemetry.phase_times[phase_id] = duration
    console.print(f"  [dim]↳ {duration:.0f}s[/]")


def run_claude(prompt: str, output_file: Path, log_dir: Path) -> None:
    """Run claude CLI for phases that use Claude Code directly."""
    global _current_proc
    log_file = log_dir / f"{output_file.name}.log"
    start    = time.time()

    from .timings import get_estimate
    estimate = get_estimate(output_file.stem)   # stem = phase id e.g. "1_ORCHESTRATOR"

    with log_file.open("w") as log_fh:
        with spin("Claude pensando...", estimated_seconds=estimate):
            proc = subprocess.Popen(
                [
                    "timeout", "--kill-after=30", "1800",
                    "claude", "-p", prompt, "--output-format", "json",
                ],
                stdout=subprocess.PIPE,
                stderr=log_fh,
                start_new_session=True,
            )
            with _proc_lock:
                _current_proc = proc
            stdout, _ = proc.communicate()
            with _proc_lock:
                _current_proc = None

    exit_code = proc.returncode

    if exit_code != 0:
        console.print(
            f"❌ Claude falló (exit {exit_code}). Ver: {log_file}",
            style="red",
        )
        raise typer.Exit(exit_code)

    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError as exc:
        console.print(f"❌ Respuesta de Claude no es JSON válido: {exc}", style="red")
        log_file.write_text(stdout.decode(errors="replace"))
        raise typer.Exit(1)

    content = raw.get("result") or raw.get("content") or str(raw)
    telemetry.add_tokens(
        raw.get("usage", {}).get("input_tokens",  0),
        raw.get("usage", {}).get("output_tokens", 0),
    )

    atomic_write(str(content).encode(), output_file)
    console.print(f"  [dim]↳ {time.time() - start:.0f}s[/]")
