"""Progressive exposure: a sub-directory's GLOSSARY.md is only eligible for
injection after the agent has touched a file under that directory.

State lives in `.claude/state/vocab-active-dirs-${session_id}.json` as a JSON
list of paths (relative to cwd). The repo-root GLOSSARY.md is always-on,
handled by `vocab.matcher.filter_terms`, and never tracked here.
"""

from __future__ import annotations

from pathlib import Path

from vocab.matcher import Term, find_matches
from vocab.state import atomic_write_json, load_json_list, state_file


def active_dirs_path(cwd: Path, session_id: str) -> Path:
    return state_file(cwd, "vocab-active-dirs", session_id)


def load_active_dirs(cwd: Path, session_id: str) -> set[Path]:
    cwd_resolved = Path(cwd).resolve()
    out: set[Path] = set()
    for entry in load_json_list(active_dirs_path(cwd, session_id)):
        if not isinstance(entry, str):
            continue
        p = (cwd_resolved / entry).resolve()
        if p.is_relative_to(cwd_resolved):
            out.add(p)
    return out


def save_active_dirs(cwd: Path, session_id: str, dirs: set[Path]) -> None:
    cwd_resolved = Path(cwd).resolve()
    rels: list[str] = []
    for d in dirs:
        try:
            rels.append(str(d.resolve().relative_to(cwd_resolved)))
        except ValueError:
            continue
    atomic_write_json(active_dirs_path(cwd, session_id), sorted(rels))


def activation_from_text(
    text: str,
    cwd: Path,
    parsed: dict[Path, list[Term]],
) -> set[Path]:
    """Return parent dirs of sub-GLOSSARY.md files whose terms (primary or
    synonym) appear in text.

    User-prompt mentions are an activation trigger: surfacing a term opens
    its directory for the rest of the session. Root GLOSSARY.md is always-on,
    so its dir is never returned.
    """
    if not text:
        return set()
    cwd_resolved = Path(cwd).resolve()
    return {
        parent
        for parent, terms in parsed.items()
        if parent != cwd_resolved and find_matches(text, terms)
    }


def activation_for_file(
    file_path: Path,
    cwd: Path,
    glossary_dirs: set[Path],
) -> set[Path]:
    """Walk file_path's parents up to (not including) cwd, returning every
    directory that owns a GLOSSARY.md (per `glossary_dirs`).

    cwd itself is excluded - the root GLOSSARY.md is always-on and never lives
    in the activated set.
    """
    try:
        f = Path(file_path).resolve()
        root = Path(cwd).resolve()
    except OSError:
        return set()
    if not f.is_relative_to(root) or f == root:
        return set()
    out: set[Path] = set()
    p = f.parent
    while p != root:
        if p in glossary_dirs:
            out.add(p)
        if p == p.parent:
            break
        p = p.parent
    return out
