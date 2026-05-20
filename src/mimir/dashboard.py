"""
Terminal dashboard — btop/htop style session overview for Mimir.

Reads exclusively from disk — safe to run while a session is active.
Data sources:
  - timings.json          → historical phase medians
  - session_stats.json    → last-session token counts (written by telemetry)
  - token_history.json    → rolling entries for rate-limit estimation
  - .ssd/*.md             → current session phase state
  - Estado_Actual.md      → last ADR block
  - git status / mtime    → project panel (tree + recent files + git status)

Press Ctrl-C to exit.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich import box
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from .config import cfg
from .phases import PHASES
from .timings import load_timings

console = Console()

# ──────────────────────────────────────────────────────────
# SIMPLE TTL CACHE
# Avoids shelling out to git or scanning the filesystem on
# every 2-second refresh tick.
# ──────────────────────────────────────────────────────────

@dataclass
class _CacheEntry:
    value: object
    expires: float


_cache: dict[str, _CacheEntry] = {}


def _cached(key: str, ttl: float, fn):  # type: ignore[return]
    now   = time.time()
    entry = _cache.get(key)
    if entry and entry.expires > now:
        return entry.value
    result = fn()
    _cache[key] = _CacheEntry(value=result, expires=now + ttl)
    return result


# ──────────────────────────────────────────────────────────
# CONSTANTS
# ──────────────────────────────────────────────────────────

_IGNORE_DIRS: set[str] = {
    "__pycache__", ".git", "build", "node_modules", ".ssd",
    ".dart_tool", "dist", ".venv", "venv", ".mypy_cache",
    ".ruff_cache", ".pytest_cache", "coverage",
}
_SOURCE_EXTS: set[str] = {
    ".py", ".dart", ".ts", ".tsx", ".js", ".jsx",
    ".go", ".sql", ".yaml", ".yml", ".toml", ".json",
}
_EXT_COLOR: dict[str, str] = {
    ".py":   "cyan",
    ".dart": "blue",
    ".ts":   "yellow", ".tsx": "yellow",
    ".js":   "yellow", ".jsx": "yellow",
    ".sql":  "green",
    ".toml": "magenta", ".yaml": "magenta", ".yml": "magenta",
}


# ──────────────────────────────────────────────────────────
# DISK / GIT READERS
# ──────────────────────────────────────────────────────────

def _load_json(path: Path) -> object:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _phase_icon(phase_id: str, ssd_dir: Path) -> str:
    """✅ completed  🔄 running (empty file)  ○ not started"""
    f = ssd_dir / f"{phase_id}.md"
    if not f.exists():
        return "○"
    return "✅" if f.stat().st_size > 0 else "🔄"


def _last_adr(state_note: Path, max_lines: int = 12) -> str:
    if not state_note.exists():
        return "(sin ADR todavía)"
    content = state_note.read_text(encoding="utf-8")
    blocks  = re.findall(
        r"(## ADR \d{8}-\d{4}.*?)(?=\n## ADR \d{8}|\Z)",
        content, re.DOTALL,
    )
    if not blocks:
        return "(sin ADR todavía)"
    lines = blocks[-1].strip().splitlines()
    out   = lines[:max_lines]
    if len(lines) > max_lines:
        out.append(f"[dim]… +{len(lines) - max_lines} líneas[/dim]")
    return "\n".join(out)


def _git_status(cwd: Path) -> str:
    """
    Compact git status with colored M/A/D/? prefixes.
    Cached 10 s.
    """
    def _run() -> str:
        try:
            r = subprocess.run(
                ["git", "status", "--short"],
                capture_output=True, text=True, timeout=5, cwd=cwd,
            )
            if r.returncode != 0 or not r.stdout.strip():
                return "(sin cambios pendientes)"
            raw_lines = r.stdout.strip().splitlines()
            out: list[str] = []
            for line in raw_lines[:18]:
                if len(line) < 2:
                    continue
                xy, rest = line[:2], line[3:]
                if   "M" in xy: out.append(f"[yellow]M[/yellow] [dim]{rest}[/dim]")
                elif "A" in xy: out.append(f"[green]A[/green]  [dim]{rest}[/dim]")
                elif "D" in xy: out.append(f"[red]D[/red]  [dim]{rest}[/dim]")
                elif "R" in xy: out.append(f"[cyan]R[/cyan]  [dim]{rest}[/dim]")
                elif "?" in xy: out.append(f"[dim]?  {rest}[/dim]")
                else:           out.append(f"[dim]{line}[/dim]")
            if len(raw_lines) > 18:
                out.append(f"[dim]… +{len(raw_lines) - 18} más[/dim]")
            return "\n".join(out)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return "(git no disponible)"

    return _cached(f"git:{cwd}", ttl=10.0, fn=_run)  # type: ignore[return-value]


def _recent_files(cwd: Path, n: int = 8) -> list[tuple[Path, float]]:
    """
    n most recently modified source files under cwd.
    Cached 15 s.
    """
    def _scan() -> list[tuple[Path, float]]:
        results: list[tuple[Path, float]] = []
        try:
            for f in cwd.rglob("*"):
                if any(part in _IGNORE_DIRS for part in f.parts):
                    continue
                if f.is_file() and not f.is_symlink() and f.suffix in _SOURCE_EXTS:
                    try:
                        results.append((f, f.stat().st_mtime))
                    except OSError:
                        pass
        except Exception:
            pass
        results.sort(key=lambda x: x[1], reverse=True)
        return results[:n]

    return _cached(f"recent:{cwd}", ttl=15.0, fn=_scan)  # type: ignore[return-value]


def _file_tree(cwd: Path, max_depth: int = 2) -> Tree:
    """
    Rich Tree of source structure, top max_depth levels.
    Ignores build dirs, virtualenvs, caches.
    Cached 30 s.
    """
    def _build() -> Tree:
        root_tree = Tree(f"[bold white]{cwd.name}/[/bold white]", guide_style="dim")
        _fill(root_tree, cwd, depth=0)
        return root_tree

    def _fill(node: Tree, path: Path, depth: int) -> None:
        if depth >= max_depth:
            return
        try:
            entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except PermissionError:
            return

        dirs  = [e for e in entries if e.is_dir()  and e.name not in _IGNORE_DIRS][:8]
        files = [e for e in entries if e.is_file() and e.suffix in _SOURCE_EXTS]

        for d in dirs:
            child = node.add(f"[bold blue]{d.name}/[/bold blue]")
            _fill(child, d, depth + 1)

        # Show files only at the deepest visible level to avoid clutter
        if depth == max_depth - 1:
            for f in files[:6]:
                color = _EXT_COLOR.get(f.suffix, "white")
                node.add(f"[{color}]{f.name}[/{color}]")
        elif depth == 0 and not dirs:
            for f in files[:8]:
                color = _EXT_COLOR.get(f.suffix, "white")
                node.add(f"[{color}]{f.name}[/{color}]")

    return _cached(f"tree:{cwd}", ttl=30.0, fn=_build)  # type: ignore[return-value]


# ──────────────────────────────────────────────────────────
# TOKEN WINDOW HELPERS
# ──────────────────────────────────────────────────────────

def _rolling_tokens(history: list[dict], window_hours: float) -> tuple[int, int]:
    cutoff = time.time() - window_hours * 3600
    inp = sum(int(e.get("input",  0)) for e in history if e.get("ts", 0) >= cutoff)
    out = sum(int(e.get("output", 0)) for e in history if e.get("ts", 0) >= cutoff)
    return inp, out


def _reset_countdown(history: list[dict], window_hours: float) -> Optional[float]:
    cutoff    = time.time() - window_hours * 3600
    in_window = [e for e in history if e.get("ts", 0) >= cutoff]
    if not in_window:
        return None
    return max(0.0, min(e["ts"] for e in in_window) + window_hours * 3600 - time.time())


def _fmt_secs(total: float) -> str:
    h, rem = divmod(int(total), 3600)
    m, s   = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s" if m else f"{s}s"


# ──────────────────────────────────────────────────────────
# PANEL BUILDERS
# ──────────────────────────────────────────────────────────

def _build_pipeline_panel(ssd_dir: Path, timings: dict[str, list[float]]) -> Panel:
    agents: dict = {}
    raw = _load_json(cfg.agent_conf)
    if isinstance(raw, dict):
        agents = raw.get("agents", {})

    tbl = Table(
        box=box.SIMPLE_HEAD, show_header=True, header_style="bold cyan",
        expand=True, padding=(0, 1), show_edge=False,
    )
    tbl.add_column("Fase",   style="bold white", min_width=22)
    tbl.add_column("Modelo", style="dim",         min_width=18, max_width=28, no_wrap=True)
    tbl.add_column("Med.",   justify="right",     min_width=7)
    tbl.add_column("",       justify="center",    min_width=2)

    for ph in PHASES:
        model_raw = agents.get(ph.id, {}).get("model", "—")
        model     = model_raw.split("/")[-1] if "/" in model_raw else model_raw
        hist      = timings.get(ph.id, [])
        sorted_h  = sorted(hist)
        t_str     = _fmt_secs(sorted_h[(len(sorted_h) - 1) // 2]) if sorted_h else "—"
        icon      = _phase_icon(ph.id, ssd_dir)

        if not ph.enabled:
            tbl.add_row(
                f"[dim]{ph.id}[/dim]", f"[dim]{model}[/dim]",
                f"[dim]{t_str}[/dim]", "[dim]—[/dim]",
            )
        else:
            tbl.add_row(ph.id, model, t_str, icon)

    return Panel(
        tbl,
        title="[bold blue]⚡ PIPELINE[/bold blue]",
        border_style="blue",
        padding=(0, 0),
    )


def _build_token_panel(state_dir: Path, output_limit: int, window_hours: float) -> Panel:
    stats_raw   = _load_json(state_dir / "session_stats.json")
    history_raw = _load_json(state_dir / "token_history.json")

    stats:   dict       = stats_raw   if isinstance(stats_raw,   dict) else {}
    history: list[dict] = history_raw if isinstance(history_raw, list) else []

    last_inp = int(stats.get("input_tokens",  0))
    last_out = int(stats.get("output_tokens", 0))
    last_ts  = stats.get("timestamp")
    last_dt  = (
        datetime.fromtimestamp(float(last_ts)).strftime("%d/%m/%Y %H:%M")
        if last_ts else "—"
    )

    roll_inp, roll_out = _rolling_tokens(history, window_hours)
    pct       = min(100, int(roll_out / output_limit * 100)) if output_limit else 0
    bar_w     = 20
    filled    = round(pct / 100 * bar_w)
    bar_color = "green" if pct < 60 else "yellow" if pct < 85 else "red"
    bar       = f"[{bar_color}]{'█' * filled}[/{bar_color}][dim]{'░' * (bar_w - filled)}[/dim]"
    reset_str = _fmt_secs(_reset_countdown(history, window_hours) or 0.0)

    return Panel(
        Text.from_markup(
            f"[dim]Última sesión:[/dim] {last_dt}\n"
            f"  [cyan]in[/cyan]={last_inp:,}  [cyan]out[/cyan]={last_out:,}  "
            f"[cyan]Σ[/cyan]={last_inp + last_out:,}\n\n"
            f"[dim]Ventana {window_hours:.0f}h  (output tokens):[/dim]\n"
            f"  {bar} [bold]{pct}%[/bold]\n"
            f"  {roll_out:,} / {output_limit:,}\n\n"
            f"[dim]Reset estimado:[/dim] [bold]{reset_str}[/bold]\n"
            f"[dim italic]⚠ Estimación local — Anthropic no expone el límite real[/dim italic]"
        ),
        title="[bold yellow]💰 TOKENS[/bold yellow]",
        border_style="yellow",
        padding=(0, 1),
    )


def _build_adr_panel(state_note: Path) -> Panel:
    return Panel(
        Text.from_markup(_last_adr(state_note)),
        title="[bold magenta]📋 ÚLTIMO ADR[/bold magenta]",
        border_style="magenta",
        padding=(0, 1),
    )


def _build_project_panel(cwd: Path) -> Panel:
    """
    Three sections:
      📁 Árbol filtrado top-2 niveles        (cached 30s)
      📝 Archivos modificados recientemente  (cached 15s)
      🔀 Git status compacto M/A/D/?         (cached 10s)
    """
    # ── Árbol ─────────────────────────────────────────────
    tree = _file_tree(cwd)

    # ── Archivos recientes ─────────────────────────────────
    recent = _recent_files(cwd)
    if recent:
        recent_lines: list[str] = []
        now = time.time()
        for path, mtime in recent:
            try:
                rel = path.relative_to(cwd)
            except ValueError:
                rel = path
            age   = now - mtime
            color = _EXT_COLOR.get(path.suffix, "white")
            if   age < 3600:  age_str = f"[green]{int(age / 60)}m ago[/green]"
            elif age < 86400: age_str = f"[yellow]{int(age / 3600)}h ago[/yellow]"
            else:             age_str = f"[dim]{int(age / 86400)}d ago[/dim]"
            recent_lines.append(f"  [{color}]{rel}[/{color}]  {age_str}")
        recent_renderable = Text.from_markup("\n".join(recent_lines))
    else:
        recent_renderable = Text("  (ninguno)", style="dim")

    # ── Git status ─────────────────────────────────────────
    git_renderable = Text.from_markup(_git_status(cwd))

    return Panel(
        Group(
            Text("📁 Árbol", style="bold dim"),
            tree,
            Rule(style="dim"),
            Text("📝 Modificados recientemente", style="bold dim"),
            recent_renderable,
            Rule(style="dim"),
            Text("🔀 Git status", style="bold dim"),
            git_renderable,
        ),
        title="[bold green]🗂 PROYECTO[/bold green]",
        border_style="green",
        padding=(0, 1),
    )


def _build_header(project: str, cwd: Path, now: str) -> Panel:
    return Panel(
        Text.from_markup(
            f"[bold cyan]🧠 MIMIR DASHBOARD[/bold cyan]  [dim]│[/dim]  "
            f"[dim]proyecto:[/dim] [bold white]{project}[/bold white]  "
            f"[dim]│[/dim]  [dim]{cwd}[/dim]  "
            f"[dim]│[/dim]  [dim]{now}[/dim]"
        ),
        border_style="blue",
        padding=(0, 1),
    )


# ──────────────────────────────────────────────────────────
# LAYOUT  — 3 columnas: pipeline | tokens+adr | proyecto
# ──────────────────────────────────────────────────────────

def _build_layout(
    cwd: Path,
    ssd_dir: Path,
    state_dir: Path,
    state_note: Path,
    output_limit: int,
    window_hours: float,
    project_label: str,
) -> Layout:
    timings = load_timings()
    now     = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")

    root = Layout()
    root.split_column(
        Layout(name="header",  size=3),
        Layout(name="body"),
        Layout(name="footer",  size=1),
    )
    root["body"].split_row(
        Layout(name="pipeline", ratio=3),
        Layout(name="center",   ratio=2),
        Layout(name="project",  ratio=2),
    )
    root["center"].split_column(
        Layout(name="tokens", ratio=2),
        Layout(name="adr",    ratio=3),
    )

    root["header"].update(_build_header(project_label, cwd, now))
    root["pipeline"].update(_build_pipeline_panel(ssd_dir, timings))
    root["tokens"].update(_build_token_panel(state_dir, output_limit, window_hours))
    root["adr"].update(_build_adr_panel(state_note))
    root["project"].update(_build_project_panel(cwd))
    root["footer"].update(
        Text(
            f"  Ctrl-C para salir  │  pipeline/adr: {2}s  │  "
            f"git: 10s  │  árbol: 30s  │  "
            f"límite output: {output_limit:,} tok / {window_hours:.0f}h",
            style="dim",
            justify="center",
        )
    )

    return root


# ──────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────

def run_dashboard(
    output_limit: int      = 88_000,
    window_hours: float    = 5.0,
    refresh: float         = 2.0,
    project_id: str | None = None,
    cwd_override: str | None = None,
) -> None:
    """
    Launch the live dashboard. Ctrl-C to exit.

    project_id   : override the active project. Reads state from
                   mimir_home/projects/<project_id>/ instead of the
                   currently configured project.
    cwd_override : force a specific working directory for the project panel
                   (tree, recent files, git status). Useful if session_stats.json
                   doesn't exist yet or the saved path is wrong.
    output_limit : soft cap for Claude output tokens in the rolling window.
    window_hours : rolling window size (Claude resets ~every 5h).
    refresh      : seconds between full redraws. Git (10s) and tree (30s)
                   use their own TTL regardless of this value.
    """
    import typer

    if project_id:
        state_dir  = cfg.mimir_home / "projects" / project_id
        state_note = state_dir / "Estado_Actual.md"
        label      = project_id
    else:
        state_dir  = cfg.state_dir
        state_note = cfg.state_note
        label      = cfg.project_id or "(global)"

    # ── Resolve cwd for project panel (tree / git / recent) ──────────────
    # Priority: --cwd flag > project_cwd saved in session_stats.json > Path.cwd()
    # When --project is used from an arbitrary directory (e.g. ~), Path.cwd()
    # would point to home — we must read the saved path from the last session.
    if cwd_override:
        cwd = Path(cwd_override).expanduser().resolve()
    else:
        stats_raw = _load_json(state_dir / "session_stats.json")
        saved_cwd = stats_raw.get("project_cwd") if isinstance(stats_raw, dict) else None  # type: ignore[union-attr]

        if project_id and not saved_cwd:
            # --project used but no session has run yet — we don't know where
            # the project lives on disk. Refuse rather than scan the wrong dir.
            console.print(
                f"\n[red]❌ No se encontró sesión previa para el proyecto '[bold]{project_id}[/bold]'.[/red]\n"
                f"   Opciones:\n"
                f"   1. Lanza 'mimir start' una vez desde la raíz del proyecto\n"
                f"      para que mimir registre su ubicación.\n"
                f"   2. Pasa la ruta explícitamente:\n"
                f"      [bold]mimir dashboard --project {project_id} --cwd ~/ruta/al/proyecto[/bold]"
            )
            raise typer.Exit(1)

        cwd = Path(saved_cwd).resolve() if saved_cwd else Path.cwd()

    ssd_dir = cwd / ".ssd"

    def _render() -> Layout:
        return _build_layout(
            cwd, ssd_dir, state_dir, state_note,
            output_limit, window_hours, label,
        )

    try:
        with Live(
            _render(),
            console=console,
            refresh_per_second=1 / refresh,
            screen=True,    # full-screen; terminal restored automatically on exit
        ) as live:
            while True:
                time.sleep(refresh)
                live.update(_render())
    except KeyboardInterrupt:
        pass
