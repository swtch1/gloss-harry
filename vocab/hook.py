"""Claude Code hook entry point: JIT vocabulary injection.

Wire from `.claude/settings.json` against UserPromptSubmit and PostToolUse.
Reads the standard hook JSON payload from stdin; on match, emits one
`hookSpecificOutput.additionalContext` block listing each newly-matched
term's definition. Already-injected terms (per session) stay silent.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from vocab.activation import (
    activation_for_file,
    activation_from_text,
    load_active_dirs,
    save_active_dirs,
)
from vocab.dedup import load_injected, save_injected
from vocab.matcher import Term, filter_terms, find_matches, load_glossaries


# Read alone activates a dir's GLOSSARY.md. Edit requires a prior Read of the
# same file (Claude Code enforces this), so Edit-activation is dead code.
# Write before a Read signals scaffolding, not domain engagement.
_ACTIVATING_TOOLS = {"Read"}


def _scan_text(payload: dict) -> str:
    event = payload.get("hook_event_name", "")
    if event == "UserPromptSubmit":
        return str(payload.get("prompt", ""))
    if event == "PostToolUse":
        resp = payload.get("tool_response", "")
        if isinstance(resp, (dict, list)):
            return json.dumps(resp)
        return str(resp)
    return ""


def _format_injection(terms: list[Term]) -> str:
    blocks: list[str] = []
    for term in terms:
        parts = [f"[vocabulary] {term.canonical}", term.definition]
        if term.synonyms:
            parts.extend(["", f"Synonyms: {', '.join(term.synonyms)}"])
        blocks.append("\n".join(parts))
    return "\n\n".join(blocks)


def _new_activations(
    payload: dict,
    cwd: Path,
    scan_text: str,
    parsed: dict,
) -> set[Path]:
    event = payload.get("hook_event_name", "")
    if event == "PostToolUse" and payload.get("tool_name") in _ACTIVATING_TOOLS:
        file_path = payload.get("tool_input", {}).get("file_path")
        if file_path:
            return activation_for_file(Path(file_path), cwd, set(parsed))
    if event == "UserPromptSubmit":
        return activation_from_text(scan_text, cwd, parsed)
    return set()


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"vocab hook: invalid JSON on stdin ({exc})", file=sys.stderr)
        return 0
    if not isinstance(payload, dict):
        print(
            f"vocab hook: expected JSON object on stdin, got {type(payload).__name__}",
            file=sys.stderr,
        )
        return 0

    session_id = str(payload.get("session_id") or "default")
    cwd = Path(payload.get("cwd") or ".")
    event = payload.get("hook_event_name", "")

    parsed = load_glossaries(cwd)
    scan_text = _scan_text(payload)

    # Activation must run before any early-exit on empty scan_text: a Read
    # with no tool_response still activates the dir for later turns.
    active_dirs = load_active_dirs(cwd, session_id)
    new_active = _new_activations(payload, cwd, scan_text, parsed)
    if new_active - active_dirs:
        active_dirs = active_dirs | new_active
        save_active_dirs(cwd, session_id, active_dirs)

    if not scan_text:
        return 0

    terms = filter_terms(parsed, cwd, active_dirs)
    matched = find_matches(scan_text, terms)
    if not matched:
        return 0

    already = load_injected(cwd, session_id)
    fresh = [t for t in matched if t.canonical not in already]
    if not fresh:
        return 0

    save_injected(cwd, session_id, already | {t.canonical for t in fresh})

    out = {
        "systemMessage": f"vocab: {', '.join(t.canonical for t in fresh)}",
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": _format_injection(fresh),
        },
    }
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
