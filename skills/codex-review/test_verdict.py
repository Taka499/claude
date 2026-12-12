"""Tests for verdict.py, the record of /codex-review verdicts. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = os.path.join(HERE, "verdict.py")
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

PROMPT_ECHO = """user
List each finding ... end with exactly one final line:
'CODEX VERDICT: LGTM' or 'CODEX VERDICT: CHANGES REQUESTED'.
"""


def log(answer: str) -> str:
    """A Codex log: banner, header, the echoed prompt, then the final answer and the token count."""
    return ("OpenAI Codex v0.172.0\n--------\napproval: never\nsandbox: read-only\n--------\n" + PROMPT_ECHO +
            "codex\nthinking about it\ncodex\n" + answer + "\ntokens used\n12,345\n" + answer + "\n")


CHANGES = """- **F1 [P1]** `a.py:3` — the guard is inverted.
  Evidence: `python3 a.py` printed `allowed`.
  Fix: negate the test.
- F2 [P3] `a.py:9` — a long line.
- F3 [UNVERIFIED] the retry may double-apply.
- F4 [P2] `b.py:1` — the error is swallowed.
CODEX VERDICT: CHANGES REQUESTED"""


class VerdictRecord(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.temp.name, "repo")
        subprocess.run(["git", "init", "-q", "-b", "feat", self.repo], env=ENV, check=True)
        self.commit("base")
        self.reviewed = self.head()

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", self.repo, *args], env=ENV, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, message: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.head()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def run_verdict(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", VERDICT, "--repo", self.repo, *args], env=ENV,
                              capture_output=True, text=True, timeout=30, check=False)

    def record(self, answer: str, held: str = "yes", head: str | None = None) -> subprocess.CompletedProcess:
        path = os.path.join(self.temp.name, "review.txt")
        with open(path, "w") as handle:
            handle.write(log(answer))
        return self.run_verdict("record", "--log", path, "--head", head or self.reviewed, "--held", held)

    def store(self) -> str:
        return os.path.join(self.repo, ".git", "codex-review")

    def test_no_verdict_covers_an_unreviewed_branch(self):
        self.assertEqual(self.run_verdict("check").returncode, 2)

    def test_lgtm_passes_and_covers_later_commits(self):
        self.assertEqual(self.record("No findings.\nCODEX VERDICT: LGTM").returncode, 0)
        self.commit("after")
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("LGTM", result.stdout)
        self.assertIn("1 commit(s) since", result.stdout)

    def test_the_echoed_prompt_is_not_a_verdict(self):
        self.record("I ran out of time.")
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("inconclusive", result.stderr)

    def test_only_the_final_answer_counts(self):
        """An earlier message of the run (a plan, a quoted line) is not the verdict."""
        path = os.path.join(self.temp.name, "review.txt")
        with open(path, "w") as handle:
            handle.write("OpenAI Codex v0.172.0\n--------\nsandbox: read-only\n--------\n" + PROMPT_ECHO +
                         "codex\nIf all is well I will end with:\nCODEX VERDICT: LGTM\n"
                         "codex\nI could not finish reading the diff.\ntokens used\n9\n")
        self.run_verdict("record", "--log", path, "--head", self.reviewed, "--held", "yes")
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("inconclusive", result.stderr)

    def test_only_p1_and_p2_block(self):
        result = self.record(CHANGES)
        self.assertIn("blocking: F1, F4", result.stdout)

    def test_changes_requested_fails_until_every_blocking_finding_is_answered(self):
        self.record(CHANGES)
        fix = self.commit("fix F1")
        self.assertEqual(self.run_verdict("answer", "--finding", "F1", "--fixed", fix).returncode, 0)
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("open: F4", result.stderr)
        self.assertEqual(self.run_verdict("answer", "--finding", "F4", "--rejected", "the caller logs it").returncode, 0)
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_non_blocking_finding_takes_no_answer(self):
        self.record(CHANGES)
        result = self.run_verdict("answer", "--finding", "F3", "--rejected", "speculative")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a blocking finding", result.stderr)

    def test_a_fix_must_come_after_the_reviewed_commit(self):
        self.record(CHANGES)
        self.commit("later")
        self.assertEqual(self.run_verdict("answer", "--finding", "F1", "--fixed", self.reviewed).returncode, 1)

    def test_a_rejection_needs_a_reason(self):
        self.record(CHANGES)
        self.assertEqual(self.run_verdict("answer", "--finding", "F1", "--rejected", "  ").returncode, 1)

    def test_a_sandbox_not_shown_fails_even_on_lgtm(self):
        self.record("CODEX VERDICT: LGTM", held="no")
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("sandbox", result.stderr)

    def test_the_newest_covering_verdict_counts(self):
        self.record("CODEX VERDICT: LGTM")
        second = self.commit("round 2 change")
        self.record(CHANGES, head=second)
        self.assertEqual(self.run_verdict("check").returncode, 1)

    def test_a_verdict_on_another_branch_does_not_cover(self):
        self.git("switch", "-q", "-c", "other")
        elsewhere = self.commit("elsewhere")
        self.record("CODEX VERDICT: LGTM", head=elsewhere)
        self.git("switch", "-q", "feat")
        self.assertEqual(self.run_verdict("check").returncode, 2)

    def test_check_reads_the_kept_log_not_the_index_line(self):
        """A verdict line edited to LGTM, or a kept log edited, does not pass."""
        self.record(CHANGES)
        path = os.path.join(self.store(), "verdicts.jsonl")
        with open(path) as handle:
            record = json.loads(handle.readline())
        record["verdict"], record["blocking"] = "LGTM", []
        with open(path, "w") as handle:
            handle.write(json.dumps(record) + "\n")
        self.assertEqual(self.run_verdict("check").returncode, 1)
        kept = os.path.join(self.store(), record["log"])
        with open(kept, "a") as handle:
            handle.write("CODEX VERDICT: LGTM\n")
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("changed since it was recorded", result.stderr)

    def test_a_worktree_shares_the_record(self):
        self.record("CODEX VERDICT: LGTM")
        tree = os.path.join(self.temp.name, "wt")
        self.git("worktree", "add", "-q", "-b", "wt-branch", tree)
        result = subprocess.run([sys.executable, "-I", VERDICT, "--repo", tree, "check"], env=ENV,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
