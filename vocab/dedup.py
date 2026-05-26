"""Per-session record of which vocabulary terms have already been injected."""

from __future__ import annotations

from pathlib import Path

from vocab.state import atomic_write_json, load_json_list, state_file


def state_path(cwd: Path, session_id: str) -> Path:
    return state_file(cwd, "vocab-injected", session_id)


def load_injected(cwd: Path, session_id: str) -> set[str]:
    return {str(x) for x in load_json_list(state_path(cwd, session_id))}


def save_injected(cwd: Path, session_id: str, injected: set[str]) -> None:
    atomic_write_json(state_path(cwd, session_id), sorted(injected))
