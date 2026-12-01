"""Tests for tools/word_check.py; run with `python -m unittest discover -s tools`.

Needs papaia-kit (tools/ci); skipped where it is not installed, as in the
plain `python -m unittest` run without the CI tool set.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import papaia_kit.repo  # noqa: F401
except ImportError:  # pragma: no cover - the CI job installs the kit
    word_check = None
else:
    import word_check
    from papaia_kit.repo import line_fingerprint

REPO_ROOT = Path(__file__).resolve().parent.parent

# A denied term, encoded so that this file itself stays clean.
DENIED = base64.b64decode("Q29waWxvdA==").decode()


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout


@unittest.skipIf(word_check is None, "papaia-kit is not installed")
class WordCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "dev@example.com")
        git(self.root, "config", "user.name", "Dev")
        self.commit("README.md", f"old line naming {DENIED}\nclean line\n")
        self.base = git(self.root, "rev-parse", "HEAD").strip()

    def commit(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")
        git(self.root, "add", name)
        git(self.root, "commit", "-q", "-m", "change")

    def run_check(self, revision_range: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = word_check.main(["--root", str(self.root), revision_range])
        return code, err.getvalue()

    def test_added_line_with_denied_term_fails(self) -> None:
        self.commit("new.md", f"a new line naming {DENIED}\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("new.md:1", err)

    def test_existing_lines_are_not_reported(self) -> None:
        self.commit("README.md", f"old line naming {DENIED}\nclean line\nanother clean line\n")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_removed_line_is_not_reported(self) -> None:
        self.commit("README.md", "clean line\n")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_added_line_number_is_the_new_line(self) -> None:
        self.commit("README.md", f"old line naming {DENIED}\nclean line\nx {DENIED}\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("README.md:3", err)
        self.assertNotIn("README.md:1", err)

    def test_binary_file_is_skipped(self) -> None:
        (self.root / "blob.bin").write_bytes(b"\0\1" + DENIED.encode())
        git(self.root, "add", "blob.bin")
        git(self.root, "commit", "-q", "-m", "binary")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_invalid_range_is_a_usage_error(self) -> None:
        code, _ = self.run_check("main..HEAD;true")
        self.assertEqual(code, 2)
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            word_check.main(["--root", str(self.root), "--output=/tmp/x"])
        self.assertEqual(raised.exception.code, 2)


def baseline(*entries: tuple[str, str, str, int]) -> str:
    """A words baseline in the kit's format: (path, term, line text, count) per entry."""
    parts = ["version = 1\n"]
    for path, term, line, count in entries:
        parts.append(
            "\n[[entry]]\n"
            f"path = {json.dumps(path)}\n"
            f"term = {json.dumps(term)}\n"
            f'fingerprint = "{line_fingerprint(line)}"\n'
            + (f"count = {count}\n" if count > 1 else "")
            + 'reason = "The name of a real thing in this test; no tool."\n'
        )
    return "".join(parts)


@unittest.skipIf(word_check is None, "papaia-kit is not installed")
class WordCheckBaselineTest(WordCheckTest):
    LINE = f"keeps the name {DENIED} of a real thing"

    def test_listed_hit_passes(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"{self.LINE}\n")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_listed_hit_after_a_move_passes(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"first\n   {self.LINE}   \n")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_unlisted_hit_still_fails(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"{self.LINE}\nanother {DENIED} line\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("doc.md:2", err)
        self.assertNotIn("doc.md:1", err)

    def test_same_line_in_another_file_fails(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"{self.LINE}\n")
        self.commit("other.md", f"{self.LINE}\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("other.md:1", err)

    def test_more_hits_than_the_count_fail(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"{self.LINE}\n{self.LINE}\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("doc.md:1", err)
        self.assertIn("doc.md:2", err)

    def test_count_covers_a_term_twice_on_one_line(self) -> None:
        line = f"{DENIED} and {DENIED} again"
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, line, 2)))
        self.commit("doc.md", f"{line}\n")
        self.assertEqual(self.run_check(f"{self.base}..HEAD"), (0, ""))

    def test_stale_entry_fails(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", "the line is gone\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("stale baseline entry", err)

    def test_stale_check_reads_the_end_of_the_range(self) -> None:
        self.commit("words-baseline.toml", baseline(("doc.md", DENIED, self.LINE, 1)))
        self.commit("doc.md", f"{self.LINE}\n")
        listed = git(self.root, "rev-parse", "HEAD").strip()
        self.commit("doc.md", "rewritten without it\n")
        self.assertEqual(self.run_check(f"{self.base}..{listed}"), (0, ""))
        self.assertEqual(self.run_check(f"{self.base}..HEAD")[0], 1)

    def test_other_lines_of_the_baseline_file_are_checked(self) -> None:
        text = baseline(("doc.md", DENIED, self.LINE, 1)) + f"# a comment naming {DENIED}\n"
        self.commit("words-baseline.toml", text)
        self.commit("doc.md", f"{self.LINE}\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("words-baseline.toml:", err)

    def test_invalid_baseline_is_a_usage_error(self) -> None:
        self.commit("words-baseline.toml", "version = 2\n")
        code, err = self.run_check(f"{self.base}..HEAD")
        self.assertEqual(code, 2)
        self.assertIn("words-baseline.toml", err)


@unittest.skipIf(word_check is None, "papaia-kit is not installed")
class RepositoryBaselineTest(unittest.TestCase):
    def test_repository_baseline_is_valid_and_not_stale(self) -> None:
        from papaia_kit.repo import load_words_baseline

        path = REPO_ROOT / word_check.BASELINE
        if not path.is_file():
            self.skipTest("no words baseline in this repository")
        entries = load_words_baseline(path)
        head = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, check=False
        )
        if head.returncode != 0:
            self.skipTest("not a git checkout")
        self.assertEqual(word_check.stale_entries(REPO_ROOT, "HEAD", entries), [])


if __name__ == "__main__":
    unittest.main()
