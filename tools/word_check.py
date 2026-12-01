#!/usr/bin/env python3
"""Denied terms in the lines a revision range adds.

Uses the term list of papaia-kit (`papaia_kit.repo.find_denied_words`, the
same list as `papaia-kit repo words`), but reads only the lines that the range
adds, so a change is held to the rule without failing on text that was there
before it. Commit messages of the range are checked by
`papaia-kit repo commits`.

A `words-baseline.toml` at the repository root, in the baseline format of
papaia-kit (`repo words --baseline`: path, term, SHA-256 fingerprint of the
line text, optional count, reason), lists the places where a denied term is
the name of something real and stays. It is read whenever it exists. A hit is
let through only when an entry names its file, term and line text, and only
as often as the entry's count; any other hit fails. An entry whose line no
longer holds the term at the end of the range fails as stale until it is
removed. In the baseline file itself, the `term = "..."` and `path = "..."`
lines of its entries are not hits, as in the kit.

Usage: python tools/word_check.py BASE..HEAD
Exit codes: 0 clean, 1 denied terms in added lines or a stale baseline entry,
2 usage error or an unreadable baseline.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from papaia_kit.repo import (
    BaselineEntry,
    BaselineError,
    find_denied_words,
    line_fingerprint,
    load_words_baseline,
    range_end,
    valid_range,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE = "words-baseline.toml"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,\d+)? @@")


def added_lines(root: Path, revision_range: str) -> list[tuple[str, int, str]]:
    """(path, line number in the new file, text) of every added text line."""
    # Fixed argument list without a shell; the range is checked by valid_range.
    diff = subprocess.run(
        [
            "git", "-C", str(root), "diff", "--no-color", "--no-ext-diff", "--no-renames",
            "-U0", revision_range, "--",
        ],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
    ).stdout
    found: list[tuple[str, int, str]] = []
    path: str | None = None
    header = False
    number = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, header = None, True
            continue
        if header:
            # File header up to the first hunk; an added line that starts with
            # "++" cannot be mistaken for it.
            if line.startswith("+++ "):
                target = line[4:]
                path = target[2:] if target.startswith("b/") else None
            hunk = HUNK.match(line)
            if hunk:
                header, number = False, int(hunk["start"])
            continue
        hunk = HUNK.match(line)
        if hunk:
            number = int(hunk["start"])
            continue
        if path is not None and line.startswith("+"):
            found.append((path, number, line[1:]))
            number += 1
    return found


def _exempt_lines(entries: tuple[BaselineEntry, ...]) -> set[str]:
    """The entry lines of the baseline file that name a listed term or path."""
    lines = {f"term = {json.dumps(e.term)}" for e in entries}
    lines |= {f"path = {json.dumps(e.path, ensure_ascii=False)}" for e in entries}
    return lines


def file_at(root: Path, revision: str, path: str) -> str | None:
    """Text of `path` at `revision`, or None when it does not exist there."""
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"{revision}:{path}"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def stale_entries(root: Path, revision: str, entries: tuple[BaselineEntry, ...]) -> list[str]:
    """Entries whose line no longer holds their term as often as listed at `revision`."""
    stale = []
    texts: dict[str, str | None] = {}
    for entry in entries:
        if entry.path not in texts:
            texts[entry.path] = file_at(root, revision, entry.path)
        text = texts[entry.path] or ""
        found = sum(
            find_denied_words(line).count(entry.term)
            for line in text.splitlines()
            if line_fingerprint(line) == entry.fingerprint
        )
        if found < entry.count:
            stale.append(
                f"{entry.path}: stale baseline entry for {entry.term} (fingerprint "
                f"{entry.fingerprint[:12]}, {found} of {entry.count} found)"
            )
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("range", help="revision range, e.g. origin/main..HEAD")
    args = parser.parse_args(argv)
    if not valid_range(args.range):
        print(f"word check: not a revision range: {args.range!r}", file=sys.stderr)
        return 2
    baseline_file = args.root / BASELINE
    entries: tuple[BaselineEntry, ...] = ()
    if baseline_file.is_file():
        try:
            entries = load_words_baseline(baseline_file)
        except BaselineError as exc:
            print(f"word check: {exc}", file=sys.stderr)
            return 2
    try:
        lines = added_lines(args.root, args.range)
    except subprocess.CalledProcessError as exc:
        print(f"word check: git diff failed: {exc.stderr.strip()}", file=sys.stderr)
        return 2
    listed = {e.key: e for e in entries}
    exempt = _exempt_lines(entries)
    # Hits per (path, term, line text) first, so a count is held over the whole range.
    hits: Counter[tuple[str, str, str]] = Counter()
    found: list[tuple[str, int, str, list[str]]] = []
    for path, number, text in lines:
        if path == BASELINE and text.strip() in exempt:
            continue
        words = find_denied_words(text)
        if words:
            found.append((path, number, text, words))
            for word in words:
                hits[(path, word, line_fingerprint(text))] += 1
    failed = 0
    baselined = 0
    for path, number, text, words in found:
        fingerprint = line_fingerprint(text)
        unlisted = []
        for word in words:
            entry = listed.get((path, word, fingerprint))
            if entry is None or hits[(path, word, fingerprint)] > entry.count:
                unlisted.append(word)
        if unlisted:
            print(f"{path}:{number}: {', '.join(unlisted)}", file=sys.stderr)
            failed += 1
        else:
            baselined += 1
    stale = stale_entries(args.root, range_end(args.range), entries) if entries else []
    for line in stale:
        print(line, file=sys.stderr)
    print(
        f"word check: {len(lines)} added lines, {failed} with denied terms"
        + (f", {baselined} in {BASELINE}, {len(stale)} stale entries" if entries else "")
    )
    return 1 if failed or stale else 0


if __name__ == "__main__":
    sys.exit(main())
