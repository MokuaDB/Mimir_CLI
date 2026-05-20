"""Configuration management — loads ~/.config/mimir/config.toml over defaults."""
from __future__ import annotations

import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import typer
from rich.console import Console

console = Console()

HOME        = Path.home()
MIMIR_HOME = HOME / ".local/share/mimir"

MIMIR_CONFIG_FILE = HOME / ".config/mimir/config.toml"


# ──────────────────────────────────────────────────────────
# TOML I/O
# ──────────────────────────────────────────────────────────

def load_toml_config() -> dict:
    """Read config file. Returns {} if missing or unreadable."""
    if not MIMIR_CONFIG_FILE.exists():
        return {}
    try:
        with open(MIMIR_CONFIG_FILE, "rb") as f:
            return tomllib.load(f)
    except Exception as exc:
        console.print(
            f"⚠️  Error leyendo {MIMIR_CONFIG_FILE}: {exc}. Usando defaults.",
            style="yellow",
        )
        return {}


def write_toml_config(mimir_home: Path, project_id: str = "") -> None:
    """Write (or overwrite) the config file with the given paths."""
    MIMIR_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    project_section = f'\n[project]\nid = "{project_id}"\n' if project_id else ""
    content = (
        "# Mimir — configuración\n"
        "# Edita este fichero para cambiar rutas sin tocar el código fuente.\n\n"
        "[paths]\n"
        f'mimir_home = "{mimir_home}"\n\n'
        "[opencode]\n"
        f'agent_conf     = "{HOME / ".config/opencode/global_agents.json"}"\n'
        f'manifesto_file = "{HOME / ".config/opencode/global_instructions.md"}"\n'
        f"{project_section}"
    )
    MIMIR_CONFIG_FILE.write_text(content)


# ──────────────────────────────────────────────────────────
# CONFIG DATACLASS
# ──────────────────────────────────────────────────────────

@dataclass
class Config:
    mimir_home: Path = field(default_factory=lambda: MIMIR_HOME)
    project_id: str   = ""          # empty = legacy path; set to scope per project
    agent_conf: Path = field(
        default_factory=lambda: HOME / ".config/opencode/global_agents.json"
    )
    manifesto_file: Path = field(
        default_factory=lambda: HOME / ".config/opencode/global_instructions.md"
    )
    lockfile: Path = Path("/tmp/mimir.lock")
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __post_init__(self) -> None:
        raw   = load_toml_config()
        paths = raw.get("paths",   {})
        ocode = raw.get("opencode", {})
        proj  = raw.get("project", {})
        mimir = raw.get("mimir",   {})

        if "mimir_home" in paths:
            self.mimir_home = Path(paths["mimir_home"]).expanduser()
        if "agent_conf" in ocode:
            self.agent_conf = Path(ocode["agent_conf"]).expanduser()
        if "manifesto_file" in ocode:
            self.manifesto_file = Path(ocode["manifesto_file"]).expanduser()
        if "id" in proj:
            self.project_id = proj["id"]
        if "embedding_model" in mimir:
            self.embedding_model = mimir["embedding_model"]

        # Storage: project-scoped if project_id is set, legacy path otherwise.
        # This keeps existing installs working without migration.
        base = (
            self.mimir_home / "projects" / self.project_id
            if self.project_id
            else self.mimir_home / "state"
        )

        self.state_dir  = base
        self.state_note = base / "Estado_Actual.md"
        self.todo_file  = base / "TODO.md"
        self.adr_dir    = base / "ADR"

# Module-level singleton — imported by all other modules
cfg = Config()


# ──────────────────────────────────────────────────────────
# ENVIRONMENT VALIDATION
# ──────────────────────────────────────────────────────────

def validate_env() -> None:
    """Check runtime dependencies and that mimir has been initialised."""
    missing = [
        cmd for cmd in ("opencode", "claude")
        if subprocess.run(["which", cmd], capture_output=True).returncode != 0
    ]
    if missing:
        console.print(f"❌ Comandos no encontrados: {', '.join(missing)}", style="red")
        raise typer.Exit(1)

    if not cfg.manifesto_file.exists():
        console.print(f"❌ No existe: {cfg.manifesto_file}", style="red")
        raise typer.Exit(1)

    if not cfg.agent_conf.exists():
        console.print(f"❌ No existe: {cfg.agent_conf}", style="red")
        raise typer.Exit(1)

    if not cfg.state_dir.exists():
        console.print(
            "❌ Storage de mimir no inicializado. Ejecuta: mimir init",
            style="red",
        )
        raise typer.Exit(1)
