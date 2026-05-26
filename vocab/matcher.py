"""Parse GLOSSARY.md and find term matches in arbitrary text."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Term:
    canonical: str
    definition: str
    synonyms: list[str] = field(default_factory=list)


_TERM_HEADER_RE = re.compile(r"^##\s+(.+?)\s*$")
_SYNONYMS_RE = re.compile(r"^_Synonyms_\s*:\s*(.+)$", re.IGNORECASE)


def parse_glossary(text: str, source: str = "<glossary>") -> list[Term]:
    """Parse a GLOSSARY.md body into Term records.

    A term is introduced by a level-2 markdown header:

        ## Primary
        One or more lines of definition. Blank lines, bullets, and
        sub-headers (### or deeper) are preserved verbatim.

        _Synonyms_: alias1, alias2

    Everything between one `## ` header and the next is the term's body.
    Lines matching `_Synonyms_:` are extracted as metadata; the rest is
    the definition, with leading/trailing blank lines stripped.

    Anything above the first `## ` header (e.g. an optional `# Title` or
    prose intro) is ignored. Empty bodies are skipped with a stderr warning
    so silent misconfiguration becomes visible.
    """
    lines = text.splitlines()
    terms: list[Term] = []
    # Walk by header positions so we can slice the body between them.
    # Track fenced code blocks so `## something` inside ``` ... ``` does NOT
    # get treated as a new term header.
    headers: list[tuple[int, str]] = []
    in_fence = False
    for i, ln in enumerate(lines):
        if ln.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _TERM_HEADER_RE.match(ln)
        if m:
            headers.append((i, m.group(1).strip()))
    headers.append((len(lines), ""))  # sentinel end-of-file
    for (start, canonical), (end, _) in zip(headers, headers[1:]):
        body_lines = lines[start + 1 : end]
        synonyms: list[str] = []
        def_lines: list[str] = []
        for ln in body_lines:
            syn = _SYNONYMS_RE.match(ln.strip())
            if syn:
                synonyms.extend(
                    s.strip() for s in syn.group(1).split(",") if s.strip()
                )
            else:
                def_lines.append(ln)
        # Strip leading/trailing blank lines but keep internal structure.
        while def_lines and not def_lines[0].strip():
            def_lines.pop(0)
        while def_lines and not def_lines[-1].strip():
            def_lines.pop()
        definition = "\n".join(def_lines)
        if not canonical:
            print(
                f"{source}: line {start + 1}: empty term header, skipping",
                file=sys.stderr,
            )
            continue
        if not definition:
            print(
                f"{source}: line {start + 1}: term '{canonical}' has no definition body, skipping",
                file=sys.stderr,
            )
            continue
        terms.append(Term(canonical, definition, synonyms))
    return terms


def _compile(needle: str) -> re.Pattern[str]:
    # Smart case: any uppercase in the needle makes the match case-sensitive;
    # an all-lowercase needle matches any casing in the haystack.
    flags = 0 if any(c.isupper() for c in needle) else re.IGNORECASE
    return re.compile(rf"\b{re.escape(needle)}\b", flags)


def find_matches(text: str, terms: list[Term]) -> list[Term]:
    """Return Terms whose canonical or any synonym appears in text.

    Order of returned terms follows the order of `terms`. Each Term appears
    at most once even if multiple needles hit.
    """
    out: list[Term] = []
    for term in terms:
        needles = (term.canonical, *term.synonyms)
        if any(_compile(n).search(text) for n in needles):
            out.append(term)
    return out


def load_glossaries(cwd: Path) -> dict[Path, list[Term]]:
    """Read and parse every GLOSSARY.md at or below cwd.

    Returns a dict keyed by the *resolved* parent directory of each GLOSSARY.md
    in sorted-path insertion order so callers can iterate deterministically
    and look up "is this dir a glossary dir?" in O(1).
    """
    cwd = Path(cwd)
    if not cwd.exists():
        return {}
    out: dict[Path, list[Term]] = {}
    for path in sorted(cwd.rglob("GLOSSARY.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"{path}: read failed ({exc}), skipping", file=sys.stderr)
            continue
        out[path.parent.resolve()] = parse_glossary(text, source=str(path))
    return out


def filter_terms(
    parsed: dict[Path, list[Term]],
    cwd: Path,
    active_dirs: set[Path],
) -> list[Term]:
    """Flatten parsed GLOSSARY.md terms, keeping only the root entry plus
    entries whose parent dir is in active_dirs.

    Cross-file canonical dedup runs *here* (after eligibility), not in
    load_glossaries: otherwise an inactive file would silently shadow an
    active file that defines the same canonical term.
    """
    cwd_resolved = Path(cwd).resolve()
    eligible = {cwd_resolved} | {Path(d).resolve() for d in active_dirs}
    seen: set[str] = set()
    out: list[Term] = []
    for parent, terms in parsed.items():
        if parent not in eligible:
            continue
        for term in terms:
            if term.canonical in seen:
                continue
            seen.add(term.canonical)
            out.append(term)
    return out
