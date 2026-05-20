"""Lock management — mimir.lock (process-level) and per-file flock (document-level)."""
from __future__ import annotations

import atexit
import fcntl
import os
from typing import Optional

import typer
from rich.console import Console

from .config import cfg

console = Console()

_lock_fd: Optional[int] = None


def _release_lock() -> None:
    """
    Unlock and close the process lock fd.
    Registered with atexit so it runs on both clean exit and typer.Exit.
    Safe to call multiple times — guards with None check.
    """
    global _lock_fd
    if _lock_fd is not None:
        try:
            fcntl.flock(_lock_fd, fcntl.LOCK_UN)
            os.close(_lock_fd)
        except OSError:
            pass
        _lock_fd = None


def acquire_lock() -> None:
    """
    Acquire exclusive flock on mimir.lock.
    Prevents two mimir instances from running concurrently.
    Released explicitly via atexit — not left to the GC.
    """
    global _lock_fd
    _lock_fd = os.open(str(cfg.lockfile), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(_lock_fd)
        _lock_fd = None
        console.print("❌ Otra sesión de mimir está en ejecución.", style="red")
        raise typer.Exit(1)
    atexit.register(_release_lock)


def update_todo_locked(old_text: str, new_text: str) -> bool:
    """
    Atomic read-modify-write on TODO.md under exclusive flock.

    mimir.lock only protects mimir ↔ mimir.
    This lock protects mimir ↔ sync daemons ↔ editors.

    Returns True if old_text was found and replaced; False if not found
    (e.g. file was modified externally between detection and lock acquisition).
    """
    with open(cfg.todo_file, "r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        content = fh.read()
        if old_text not in content:
            return False
        new_content = content.replace(old_text, new_text, 1)
        fh.seek(0)
        fh.write(new_content)
        fh.truncate()
        fh.flush()
        os.fsync(fh.fileno())
    return True
