"""
Git operations with Blue Team security scanning.

Blocks .env / key files, scans staged content for secrets,
verifies branch, and handles commit + push safely.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import typer
from rich.console import Console
from rich.table import Table

console = Console()


# ──────────────────────────────────────────────────────────
# CONSTANTS
# ──────────────────────────────────────────────────────────

# Files that must never be committed
_BLOCKED_NAMES: set[str] = {
    ".env", ".env.local", ".env.development",
    ".env.production", ".env.staging", ".env.test",
}
_BLOCKED_SUFFIXES: set[str] = {".pem", ".key", ".p12", ".pfx", ".jks", ".secret"}

# Regex patterns to detect secrets in file content
_SECRET_PATTERNS: list[tuple[str, str]] = [
    (r'(?i)(api[_-]?key|apikey)\s*[=:]\s*["\']?(?!your|example|test|xxx|placeholder)[a-zA-Z0-9_\-]{16,}', "API Key"),
    (r'(?i)(password|passwd|pwd)\s*[=:]\s*["\']?(?!your|example|changeme|test|placeholder)[^\s\'"]{8,}',    "Password"),
    (r'(?i)(secret)\s*[=:]\s*["\']?(?!your|example|test|placeholder)[^\s\'"]{10,}',                         "Secret"),
    (r'(?i)(token)\s*[=:]\s*["\']?(?!your|example|test|placeholder)[a-zA-Z0-9_\-\.]{20,}',                  "Token"),
    (r'-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----',                                               "Private Key"),
    (r'ghp_[a-zA-Z0-9]{36}',                                                                                  "GitHub Token"),
    (r'glpat-[a-zA-Z0-9_\-]{20,}',                                                                            "GitLab Token"),
    (r'AKIA[0-9A-Z]{16}',                                                                                      "AWS Access Key ID"),
    (r'(?i)(?:postgresql|mysql|mongodb|redis)://[^:@\s]+:[^@\s]+@',                                          "DB URL con credenciales"),
]

# .gitignore entries recommended for this stack
_RECOMMENDED_GITIGNORE: list[str] = [
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.secret",
    "__pycache__/",
    "*.pyc",
    ".dart_tool/",
    "build/",
    "*.log",
    ".DS_Store",
]

_MAX_SCAN_BYTES = 512 * 1024  # skip files larger than 512 KB


# ──────────────────────────────────────────────────────────
# DATA
# ──────────────────────────────────────────────────────────

class SecretFinding(NamedTuple):
    file: str
    line: int
    kind: str
    excerpt: str  # truncated line (never the actual secret value)


# ──────────────────────────────────────────────────────────
# SCANNING
# ──────────────────────────────────────────────────────────

def scan_file(path: Path) -> list[SecretFinding]:
    """Scan a single file for secret patterns. Returns findings."""
    findings: list[SecretFinding] = []
    try:
        if path.is_symlink() or not path.exists() or path.stat().st_size > _MAX_SCAN_BYTES:
            return []
        content = path.read_text(errors="ignore")
    except Exception:
        return []

    for i, line in enumerate(content.splitlines(), 1):
        for pattern, kind in _SECRET_PATTERNS:
            if re.search(pattern, line):
                excerpt = line.strip()[:80] + ("…" if len(line.strip()) > 80 else "")
                findings.append(SecretFinding(str(path), i, kind, excerpt))
                break  # one finding per line is enough

    return findings


def blocked_files(staged: list[Path]) -> list[Path]:
    """Return any staged files that must never be committed."""
    return [
        f for f in staged
        if f.name in _BLOCKED_NAMES or f.suffix in _BLOCKED_SUFFIXES
    ]


def missing_gitignore_entries(root: Path = Path(".")) -> list[str]:
    """Return recommended .gitignore entries that are absent."""
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        return _RECOMMENDED_GITIGNORE.copy()

    content = gitignore.read_text()
    return [line for line in _RECOMMENDED_GITIGNORE if line not in content]


# ──────────────────────────────────────────────────────────
# GIT HELPERS
# ──────────────────────────────────────────────────────────

def _run(args: list[str], capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=capture, text=True)


def is_git_repo() -> bool:
    return _run(["git", "rev-parse", "--is-inside-work-tree"], capture=True).returncode == 0


def current_branch() -> str:
    r = _run(["git", "branch", "--show-current"], capture=True)
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def remote_url() -> str:
    r = _run(["git", "remote", "get-url", "origin"], capture=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def staged_files() -> list[Path]:
    r = _run(["git", "diff", "--cached", "--name-only"], capture=True)
    return [Path(f) for f in r.stdout.splitlines() if f.strip()] if r.returncode == 0 else []


def staged_stat() -> str:
    """Human-readable summary of staged changes (insertions/deletions per file)."""
    r = _run(["git", "diff", "--cached", "--stat"], capture=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def detect_platform(url: str) -> str:
    if "gitlab" in url:
        return "GitLab"
    if "github" in url:
        return "GitHub"
    return "remote"


def gh_available() -> bool:
    """Check that the GitHub CLI is installed AND the user is authenticated."""
    if _run(["which", "gh"], capture=True).returncode != 0:
        return False
    return _run(["gh", "auth", "status"], capture=True).returncode == 0


def init_git_repo() -> None:
    """Initialise a new git repo using 'main' as the initial branch."""
    result = _run(["git", "init", "-b", "main"], capture=True)
    if result.returncode != 0:
        console.print(f"❌ git init falló: {result.stderr.strip()}", style="red")
        raise typer.Exit(1)
    console.print("[green]✓[/] Repositorio git inicializado (rama: main).")


def create_github_repo(repo_name: str, private: bool) -> str:
    """
    Create a GitHub repository via the gh CLI and set it as 'origin'.

    Security: no token touches our code — auth delegated entirely to gh.
    repo_name is validated before being passed to the subprocess.
    """
    if not re.fullmatch(r"[a-zA-Z0-9_.\-]{1,100}", repo_name):
        console.print(
            "❌ Nombre de repositorio inválido. Usa solo letras, números, guiones y puntos.",
            style="red",
        )
        raise typer.Exit(1)

    visibility = "--private" if private else "--public"
    result = _run(
        ["gh", "repo", "create", repo_name, visibility, "--source=.", "--remote=origin", "--push"],
        capture=True,
    )
    if result.returncode != 0:
        console.print(f"❌ gh repo create falló:\n{result.stderr.strip()}", style="red")
        raise typer.Exit(1)

    url = remote_url()
    console.print(f"[green]✓[/] Repositorio GitHub creado: {url}")
    return url


def _ensure_gitignore() -> None:
    """Create or complete .gitignore before any push."""
    missing = missing_gitignore_entries()
    if not missing:
        return
    with open(".gitignore", "a") as fh:
        fh.write("\n# Añadido por mimir\n")
        fh.write("\n".join(missing) + "\n")
    console.print("[green]✓[/] .gitignore creado/actualizado con entradas de seguridad.")


def _generate_readme_skeleton(repo_name: str) -> None:
    """
    Write a minimal README.md skeleton if one does not already exist.

    Pulls name and description from pyproject.toml when available.
    No AI call — intentionally a scaffold, not a finished document.
    """
    readme = Path("README.md")
    if readme.exists():
        return

    name        = repo_name
    description = ""
    scripts: list[str] = []

    pyproject = Path("pyproject.toml")
    if pyproject.exists():
        try:
            import tomllib
            with open(pyproject, "rb") as fh:
                data = tomllib.load(fh)
            project     = data.get("project", {})
            name        = project.get("name", repo_name)
            description = project.get("description", "")
            scripts     = list(project.get("scripts", {}).keys())
        except Exception:
            pass

    usage_block = (
        "\n".join(f"  {s} --help" for s in scripts)
        if scripts
        else f"  # TODO: añade ejemplos de uso de {name}"
    )
    desc_line = description if description else "_Descripción pendiente._"

    Path("README.md").write_text(
        f"# {name}\n\n"
        f"> {desc_line}\n\n"
        "## Instalación\n\n"
        "```bash\n# TODO\n```\n\n"
        "## Uso\n\n"
        f"```bash\n{usage_block}\n```\n\n"
        "## Stack\n\n"
        "<!-- TODO: describe el stack tecnológico -->\n\n"
        "## Licencia\n\n"
        "<!-- TODO -->\n\n"
        "---\n"
        "_README generado por mimir — edítalo antes de compartir el proyecto._\n",
        encoding="utf-8",
    )
    console.print("[green]✓[/] README.md creado (esqueleto — edítalo antes de publicar).")


# ──────────────────────────────────────────────────────────
# MAIN FLOW
# ──────────────────────────────────────────────────────────

def run_git_flow() -> None:
    """
    Interactive git commit + push with Blue Team security scanning.

    Steps:
      1. Verify git repo
      2. Check .gitignore coverage
      3. Show git status + stage files
      4. Block forbidden files (.env, *.key, etc.)
      5. Scan staged content for secrets
      6. Verify branch safety
      7. User writes commit message (diff stat shown for reference)
      8. Commit
      9. Optional push
    """

    # 1. Verify repo — offer to initialise + push to GitHub if missing
    if not is_git_repo():
        console.print(
            "\n[bold yellow]⚠️  No hay repositorio git en este directorio.[/]"
        )
        if not typer.confirm("   ¿Inicializar uno ahora?", default=True):
            console.print("Operación cancelada.")
            raise typer.Exit(0)

        init_git_repo()

        if gh_available():
            if typer.confirm(
                "\n   ¿Crear también un repositorio en GitHub y subirlo?",
                default=True,
            ):
                suggested_name = Path.cwd().name
                repo_name = typer.prompt(
                    "   Nombre del repositorio en GitHub",
                    default=suggested_name,
                ).strip()
                private = typer.confirm(
                    "   ¿Repositorio privado?",
                    default=True,
                )

                # Prepare files before the first commit
                _ensure_gitignore()
                _generate_readme_skeleton(repo_name)

                # Initial commit — required before gh can push anything
                _run(["git", "add", "-A"])
                init_commit = _run(
                    ["git", "commit", "-m", "chore: initial commit (mimir)"],
                    capture=True,
                )
                if init_commit.returncode != 0:
                    console.print(
                        f"❌ Commit inicial falló: {init_commit.stderr.strip()}",
                        style="red",
                    )
                    raise typer.Exit(1)
                console.print("[green]✓[/] Commit inicial creado.")

                console.print("\n[bold blue]🚀 Creando repositorio en GitHub...[/]")
                create_github_repo(repo_name, private)
                console.print(
                    "\n[bold green]✅ Repositorio creado y subido a GitHub.[/]\n"
                    "   Vuelve a ejecutar 'mimir git' para futuros commits.",
                )
                raise typer.Exit(0)
        else:
            console.print(
                "\n[yellow]ℹ️  gh CLI no encontrado o no autenticado — "
                "repositorio inicializado solo en local.[/]\n"
                "   Para subir a GitHub instala gh (https://cli.github.com) "
                "y ejecuta 'gh auth login'.",
            )

    # 2. .gitignore coverage
    missing = missing_gitignore_entries()
    if missing:
        console.print("\n[yellow]⚠️  .gitignore incompleto. Entradas recomendadas ausentes:[/]")
        for entry in missing:
            console.print(f"   [dim]{entry}[/]")
        if typer.confirm("   ¿Añadirlas automáticamente?", default=True):
            with open(".gitignore", "a") as fh:
                fh.write("\n# Añadido por mimir\n")
                fh.write("\n".join(missing) + "\n")
            console.print("   [green]✓[/] .gitignore actualizado.\n")

    # 3. Git status + staging
    console.print("\n[bold blue]📊 Estado del repositorio:[/]")
    _run(["git", "status", "--short"])

    console.print()
    choice = typer.prompt(
        "¿Qué stagear?  [a] todo  [p] patch interactivo  [Enter] usar staged actual",
        default="",
    ).strip().lower()

    if choice == "a":
        _run(["git", "add", "-A"])
        console.print("[green]✓[/] Todo añadido al stage.")
    elif choice == "p":
        _run(["git", "add", "-p"])

    staged = staged_files()
    if not staged:
        console.print("\n❌ No hay ficheros staged. Nada que commitear.", style="red")
        raise typer.Exit(1)

    # 4. Block forbidden files
    forbidden = blocked_files(staged)
    if forbidden:
        console.print("\n[bold red]🚨 BLOQUEADO — ficheros peligrosos en el stage:[/]")
        for f in forbidden:
            console.print(f"   ❌  {f}", style="red")
        console.print(
            "\n   Estos ficheros no deben subirse nunca.\n"
            "   Elimínalos del stage con: git restore --staged <fichero>\n"
            "   Y añádelos a .gitignore.",
            style="yellow",
        )
        raise typer.Exit(1)

    # 5. Secret scan
    console.print("\n[bold blue]🔍 Escaneando secretos en ficheros staged...[/]")
    findings: list[SecretFinding] = []
    for f in staged:
        findings.extend(scan_file(f))

    if findings:
        table = Table(title="⚠️  Posibles secretos detectados", style="red")
        table.add_column("Fichero",   style="cyan",  no_wrap=True)
        table.add_column("Línea",     style="yellow", justify="right")
        table.add_column("Tipo",      style="red")
        table.add_column("Fragmento", style="dim",   no_wrap=False)
        for f in findings:
            table.add_row(f.file, str(f.line), f.kind, f.excerpt)
        console.print(table)

        if not typer.confirm(
            "\n¿Confirmas que son falsos positivos y quieres continuar?",
            default=False,
        ):
            console.print("Commit cancelado. Revisa los ficheros antes de continuar.")
            raise typer.Exit(1)
    else:
        console.print("  [green]✓[/] Sin secretos detectados.")

    # 6. Branch safety
    branch  = current_branch()
    url     = remote_url()
    platform = detect_platform(url)

    console.print(f"\n[bold blue]🌿 Rama actual:[/]  {branch}")
    if url:
        console.print(f"[bold blue]🔗 Remote:[/]       {url}  [dim]({platform})[/]")

    if branch in ("main", "master"):
        console.print(
            f"\n[bold yellow]⚠️  Estás en '{branch}' (rama principal).[/]\n"
            "   Considera hacer el commit en una rama de feature y abrir un PR/MR.",
        )
        if not typer.confirm("   ¿Confirmas commit directo en esta rama?", default=False):
            console.print(
                "Operación cancelada.\n"
                "Crea una rama con: git checkout -b feature/<nombre>"
            )
            raise typer.Exit(0)

    # 7. Commit message
    stat = staged_stat()
    if stat:
        console.print(f"\n[bold blue]📋 Cambios staged:[/]\n{stat}")

    msg = typer.prompt("\nCommit message").strip()
    if not msg:
        console.print("❌ El mensaje no puede estar vacío.", style="red")
        raise typer.Exit(1)

    # 8. Commit
    result = _run(["git", "commit", "-m", msg])
    if result.returncode != 0:
        console.print("❌ El commit falló.", style="red")
        raise typer.Exit(1)

    console.print(f"\n[bold green]✅ Commit:[/] {msg}")

    # 9. Push
    if typer.confirm(f"\n¿Subir a {platform} → {branch}?", default=False):
        push = _run(["git", "push", "origin", branch])
        if push.returncode == 0:
            console.print(f"[bold green]✅ Push completado → {platform} ({branch}).[/]")
        else:
            console.print(
                "❌ El push falló. Comprueba permisos y conexión.",
                style="red",
            )
            raise typer.Exit(1)
