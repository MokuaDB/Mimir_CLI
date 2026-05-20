"""
Historical phase timings — persists duration of each phase across sessions
so the spinner can show "~8m 30s últ." while a slow phase runs.
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import cfg

_MAX_HISTORY = 5   # keep the last 5 runs per phase
_FILENAME    = "timings.json"


def _timings_file() -> Path:
    return cfg.state_dir / _FILENAME


def load_timings() -> dict[str, list[float]]:
    f = _timings_file()
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text())
    except Exception:
        return {}


def save_timings(phase_times: dict[str, float]) -> None:
    """Append this session's phase durations to the history file."""
    if not cfg.state_dir.exists():
        return  # not initialised yet — skip silently

    current = load_timings()
    for phase_id, duration in phase_times.items():
        history = current.get(phase_id, [])
        history.append(round(duration, 1))
        current[phase_id] = history[-_MAX_HISTORY:]

    _timings_file().write_text(json.dumps(current, indent=2))


def get_estimate(phase_id: str) -> int:
    """
    Return median duration in seconds from history.
    Returns 0 if there is no history for this phase yet.
    Uses lower-median (floor) so the index is always valid for any list length.
    """
    history = load_timings().get(phase_id, [])
    if not history:
        return 0
    sorted_h = sorted(history)
    mid = (len(sorted_h) - 1) // 2
    return int(sorted_h[mid])
