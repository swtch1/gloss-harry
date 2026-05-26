"""Per-session JSON state file primitives under .claude/state/."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


def _safe_session_id(session_id: str) -> str:
    return _SAFE_ID.sub("_", session_id) or "default"


def state_file(cwd: Path, prefix: str, session_id: str) -> Path:
    return (
        Path(cwd)
        / ".claude"
        / "state"
        / f"{prefix}-{_safe_session_id(session_id)}.json"
    )


def load_json_list(path: Path) -> list[Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def atomic_write_json(path: Path, value: Any) -> None:
    # PostToolUse fires per tool call; a crash mid-write must not leave the
    # JSON state file truncated. load_json_list silently treats decode errors
    # as empty, which would defeat dedup if it ever fired on real data.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    os.replace(tmp, path)
