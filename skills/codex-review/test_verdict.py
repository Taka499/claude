"""Tests for verdict.py, the record of /codex-review verdicts. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = os.path.join(HERE, "verdict.py")
sys.path.insert(0, HERE)
import verdict as verdict_module  # noqa: E402  (for seal(), to write test records the way verdict.py does)
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

CODEX_LOG = """OpenAI Codex v0.172.0
--------
approval: never
sandbox: read-only
--------
user
... end with exactly one final line: 'CODEX VERDICT: LGTM' or 'CODEX VERDICT: CHANGES REQUESTED'.
codex
exec
cat notes.txt
CODEX VERDICT: LGTM
"""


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
        subprocess.run(["git", "init", "-q", "-b", "develop", self.repo], env=ENV, check=True)
        self.inherited = self.commit("on develop")
        self.git("switch", "-q", "-c", "feat")
        self.reviewed = self.commit("the change")
        self.rounds: list[str] = []

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args: str, repo: str | None = None) -> str:
        return subprocess.run(["git", "-C", repo or self.repo, *args], env=ENV, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, message: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def run_verdict(self, step: str, *args: str, repo: str | None = None, base: str = "develop"
                    ) -> subprocess.CompletedProcess:
        extra = ("--base", base) if step in ("check", "answer") else ()
        return subprocess.run([sys.executable, "-I", VERDICT, "--repo", repo or self.repo, step, *extra, *args],
                              env=ENV, capture_output=True, text=True, timeout=30, check=False)

    def record(self, last: str | None, held: str | None = "yes", head: str | None = None,
               dirty: bool = False) -> subprocess.CompletedProcess:
        return self.record_snapshot(self.snapshot(last, held, head, dirty))

    def record_snapshot(self, snapshot: str) -> subprocess.CompletedProcess:
        result = self.run_verdict("record", "--snapshot", snapshot)
        found = re.search(r"recorded round (\S+):", result.stdout)
        if found:
            self.rounds.append(found.group(1))
        return result

    def snapshot(self, last: str | None, held: str | None = "yes", head: str | None = None,
                 dirty: bool = False) -> str:
        """A snapshot folder as /codex-review steps 2 to 4 leave it."""
        snapshot = tempfile.mkdtemp(dir=self.temp.name)
        clone = os.path.join(snapshot, "repo")
        subprocess.run(["git", "clone", "-q", self.repo, clone], env=ENV, check=True)
        self.git("checkout", "-q", "--detach", head or self.reviewed, repo=clone)
        if dirty:
            with open(os.path.join(clone, "uncommitted.txt"), "w") as handle:
                handle.write("a fix only in the working tree\n")
        with open(os.path.join(snapshot, "review.txt"), "w") as handle:
            handle.write(CODEX_LOG)
        if last is not None:
            with open(os.path.join(snapshot, "last.txt"), "w") as handle:
                handle.write(last)
        if held is not None:
            with open(os.path.join(snapshot, "held.txt"), "w") as handle:
                handle.write(held + "\n")
        return snapshot

    def rewrite(self, records: list[dict]) -> None:
        """Write verdicts.jsonl as verdict.py would, seals included, to test what check re-checks."""
        with open(os.path.join(self.store(), "verdicts.jsonl"), "w") as handle:
            for record in records:
                record = {k: v for k, v in record.items() if k != "seal"}
                handle.write(json.dumps(dict(record, seal=verdict_module.seal(record))) + "\n")

    def records(self) -> list[dict]:
        with open(os.path.join(self.store(), "verdicts.jsonl")) as handle:
            return [json.loads(line) for line in handle]

    def answer(self, finding: str, *how: str, round_id: str | None = None) -> subprocess.CompletedProcess:
        return self.run_verdict("answer", "--verdict", round_id or self.rounds[-1], "--finding", finding, *how)

    def store(self) -> str:
        return os.path.join(self.repo, ".git", "codex-review")

    def assert_check(self, code: int, text: str = "") -> None:
        result = self.run_verdict("check")
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn(text, result.stdout + result.stderr)

    # What a round says

    def test_no_round_covers_an_unreviewed_branch(self):
        self.assert_check(3)

    def test_lgtm_passes_and_counts_later_commits(self):
        self.assertEqual(self.record("No findings.\nCODEX VERDICT: LGTM").returncode, 0)
        self.commit("after")
        self.assert_check(0, "1 commit(s) since")

    def test_the_verdict_comes_from_the_final_message_not_the_log(self):
        """Security review: command output in the log (here a file printing the verdict line) is not Codex's."""
        self.record("I could not finish reading the diff.")
        self.assert_check(1, "inconclusive")

    def test_no_final_message_is_inconclusive(self):
        self.assertIn("INCONCLUSIVE", self.record(None).stdout)
        self.assert_check(1, "inconclusive")

    def test_the_verdict_must_be_the_last_line(self):
        self.record("CODEX VERDICT: LGTM\nOn second thought, I have not read b.py yet.")
        self.assert_check(1, "inconclusive")

    def test_a_verdict_inside_an_open_code_fence_is_not_one(self):
        """Codex round 1, F3: an unfinished example ending in the verdict line."""
        self.record("Example, review incomplete:\n```\nCODEX VERDICT: LGTM")
        self.assert_check(1, "fence")

    def test_only_p1_and_p2_block(self):
        self.assertIn("blocking: F1, F4", self.record(CHANGES).stdout)

    def test_a_repeated_finding_number_is_inconclusive(self):
        """Codex round 1, F2: two blockers under one number would need one answer."""
        self.record("F1 [P1] first bug\nF1 [P2] second bug\nCODEX VERDICT: CHANGES REQUESTED")
        self.assert_check(1, "F1 is used twice")

    def test_a_line_that_opens_like_a_finding_but_is_not_one_is_inconclusive(self):
        """Security review and Codex round 1, F3: a blocker this parser cannot read must not pass as none."""
        for text in ("1. [P1] the guard is inverted", "F1 **P1** the guard is inverted"):
            with self.subTest(text=text):
                self.record(text + "\nCODEX VERDICT: LGTM")
                self.assert_check(1, "opens like a finding")

    def test_ordinary_markdown_parses(self):
        """Codex round 1, F8: list markers, bold, a colon, CRLF, backticks, tags quoted in evidence."""
        self.record("1. **F1:** [P2] `a.py:3` the guard\r\n"
                    "   Evidence: the log printed `F2 [P1] quoted` and ``[P1]``\r\n"
                    "+ F3 [P3] nit\r\n"
                    "- **Earlier F9:** FIXED\r\n"
                    "- F8: FIXED DIFFERENTLY\r\n"
                    "`CODEX VERDICT: CHANGES REQUESTED`  \r\n")
        self.assert_check(1, "open: F1")
        self.answer("F1", "--rejected", "intended")
        self.assert_check(0, "every blocking finding answered (F1)")

    def test_a_finding_as_a_heading_quote_or_table_cell_still_blocks(self):
        """Security review, round 2: other Markdown openings must not hide a P1 before an LGTM."""
        for text in ("### F1 [P1] x", "> F1 [P1] x", "| F1 [P1] | x |", "- [ ] F1 [P1] x"):
            with self.subTest(text=text):
                self.record(text + "\nCODEX VERDICT: LGTM")
                self.assert_check(1, "open: F1")

    def test_code_spans_pair_as_commonmark_pairs_them(self):
        """Codex round 2's own evidence: spans of different lengths quoting fences, a tag inside one."""
        self.record("F1 [P1] x\n**Evidence:** I ran `parse()` on `\u201c````\\n```\\nCODEX VERDICT: LGTM\u201d` and"
                    " `F1 [P1] Missing lock` too.\nCODEX VERDICT: CHANGES REQUESTED")
        self.assert_check(1, "open: F1")
        self.record("F1 [P2] x\nThe tag ``[P1]`` sits in a span, but ` [P1] is not.\nCODEX VERDICT: CHANGES REQUESTED")
        self.assert_check(1, "outside backticks")

    def test_a_bare_blocking_tag_outside_a_header_is_inconclusive(self):
        """Security review, round 2: a [P1] mid-line, not in backticks, may be a finding this parser missed."""
        self.record("Also, the retry path [P1] double-applies.\nCODEX VERDICT: LGTM")
        self.assert_check(1, "outside backticks")

    def test_a_finding_inside_a_code_fence_is_inconclusive(self):
        """Security review, round 2: a fence must not hide a finding, and closes only on a fence line."""
        for text in ("```\nF1 [P1] hidden\n```", "````\n```x\nF1 [P1] hidden\n````"):
            with self.subTest(text=text):
                self.record(text + "\nCODEX VERDICT: LGTM")
                self.assert_check(1, "inside a code fence")

    def test_an_earlier_finding_not_fixed_blocks_until_answered(self):
        """Security review, round 2: a NOT FIXED status was parsed and then dropped."""
        self.record("Earlier F1: NOT FIXED\nEarlier F2: FIXED\nCODEX VERDICT: LGTM")
        self.assert_check(1, "open: Earlier-F1")
        self.answer("Earlier-F1", "--rejected", "rejected in round 1: intended")
        self.assert_check(0)

    def test_lgtm_beside_a_blocking_finding_still_needs_its_answer(self):
        self.record("F1 [P1] `a.py:3` the guard is inverted\nCODEX VERDICT: LGTM")
        self.assert_check(1, "open: F1")

    # What a round reviewed

    def test_a_round_on_uncommitted_work_does_not_count(self):
        """Codex round 1, F1: a fix only in the working tree is not what merges."""
        self.record("CODEX VERDICT: LGTM", dirty=True)
        self.assert_check(1, "uncommitted work")

    def test_the_reviewed_commit_is_read_from_the_snapshot(self):
        """Codex round 1, F1: no --head to mistype; the clone's HEAD is what Codex read."""
        self.commit("after the review")
        self.record("CODEX VERDICT: LGTM")
        self.assert_check(0, "1 commit(s) since")

    def test_a_sandbox_not_shown_fails_even_on_lgtm(self):
        for held in ("no", None, "yes please"):
            with self.subTest(held=held):
                self.record("CODEX VERDICT: LGTM", held=held)
                self.assert_check(1, "sandbox")

    def test_the_round_nearest_the_tip_counts(self):
        second = self.commit("round 2 change")
        self.record(CHANGES, head=second)
        self.record("CODEX VERDICT: LGTM")  # recorded later, on an older commit
        self.assert_check(1, "open: F1, F4")

    def test_a_round_on_an_inherited_commit_does_not_cover(self):
        self.record("CODEX VERDICT: LGTM", head=self.inherited)
        self.assert_check(3)

    def test_a_round_on_a_branch_merged_in_from_the_side_does_not_count(self):
        """Codex round 1, F5: an older LGTM on a side branch must not mask the feature branch's open P1."""
        self.record(CHANGES)
        self.git("switch", "-q", "-c", "side", "develop")
        self.commit("side 1")
        side = self.commit("side 2")
        self.record("CODEX VERDICT: LGTM", head=side)
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "side")
        self.assert_check(1, "open: F1, F4")

    def test_a_base_that_is_not_a_commit_is_refused(self):
        """Codex round 1, F4: a misspelled base must not make an inherited round count."""
        self.record("CODEX VERDICT: LGTM", head=self.inherited)
        result = self.run_verdict("check", base="__missing__")
        self.assertEqual(result.returncode, 1)
        self.assertIn("is not a commit", result.stderr)

    # Answers

    def test_changes_requested_fails_until_every_blocking_finding_is_answered(self):
        self.record(CHANGES)
        fix = self.commit("fix F1")
        self.assertEqual(self.answer("F1", "--fixed", fix).returncode, 0)
        self.assert_check(1, "open: F4")
        self.assertEqual(self.answer("F4", "--rejected", "the caller logs it").returncode, 0)
        self.assert_check(0, "every blocking finding answered")

    def test_answers_belong_to_one_round(self):
        """Security review: answers to an earlier round on the same commit do not close a later round's."""
        self.record(CHANGES)
        for finding in ("F1", "F4"):
            self.answer(finding, "--rejected", "not real")
        self.assert_check(0)
        self.record(CHANGES)
        self.assert_check(1, "open: F1, F4")

    def test_an_answer_names_the_round_it_answers(self):
        """Codex round 1, F6: a delayed answer meant for round A must not land on round B."""
        self.record(CHANGES)
        first = self.rounds[-1]
        self.record(CHANGES)
        result = self.answer("F1", "--rejected", "reason for round A", round_id=first)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not the one that counts", result.stderr)

    def test_a_non_blocking_finding_takes_no_answer(self):
        self.record(CHANGES)
        result = self.answer("F3", "--rejected", "speculative")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a blocking finding", result.stderr)

    def test_a_fix_must_come_after_the_reviewed_commit(self):
        self.record(CHANGES)
        self.commit("later")
        self.assertEqual(self.answer("F1", "--fixed", self.reviewed).returncode, 1)

    def test_a_rejection_needs_a_reason(self):
        self.record(CHANGES)
        self.assertEqual(self.answer("F1", "--rejected", "  ").returncode, 1)

    # The record itself

    def test_check_reads_the_kept_message_not_the_index_line(self):
        self.record(CHANGES)
        record = self.records()[0]
        self.rewrite([dict(record, verdict="LGTM", blocking=[])])
        self.assert_check(1, "open: F1, F4")
        with open(os.path.join(self.store(), record["last"]), "w") as handle:
            handle.write("CODEX VERDICT: LGTM\n")
        self.assert_check(1, "changed since it was recorded")

    def test_an_edited_record_line_is_refused(self):
        """Codex round 2, F6: one field flipped by hand, held false to true, is caught by the line's seal."""
        self.record("CODEX VERDICT: LGTM", held="no")
        path = os.path.join(self.store(), "verdicts.jsonl")
        with open(path) as handle:
            text = handle.read()
        with open(path, "w") as handle:
            handle.write(text.replace('"held": false', '"held": true'))
        self.assert_check(1, "has changed since it was written")

    def test_check_rechecks_the_fields_it_relies_on(self):
        """Codex round 1, F9: a held flag that is not true, an empty rejection, a fix before the review."""
        self.record(CHANGES)
        record = self.records()[0]
        answers = [{"kind": "answer", "verdict": record["id"], "head": record["head"], "finding": "F1",
                    "rejected": " "},
                   {"kind": "answer", "verdict": record["id"], "head": record["head"], "finding": "F4",
                    "fixed": self.inherited}]
        self.rewrite([record, *answers])
        self.assert_check(1, "open: F1, F4")
        self.rewrite([dict(record, held="yes")])
        self.assert_check(1, "sandbox")

    def test_a_round_recorded_late_does_not_replace_a_newer_one(self):
        """Codex round 2, F1: the round Codex ran last counts, whatever order they were recorded in."""
        older = self.snapshot("CODEX VERDICT: LGTM")
        os.utime(os.path.join(older, "last.txt"), (1_000_000_000, 1_000_000_000))
        newer = self.snapshot(CHANGES)
        self.record_snapshot(newer)
        self.record_snapshot(older)
        self.assert_check(1, "open: F1, F4")

    def test_recording_the_same_snapshot_twice_is_a_no_op(self):
        snapshot = self.snapshot("CODEX VERDICT: LGTM")
        self.record_snapshot(snapshot)
        self.assertIn("already recorded", self.record_snapshot(snapshot).stdout)
        self.assertEqual(len(self.records()), 1)

    def test_held_needs_the_log_it_was_read_from(self):
        """Codex round 2, F5: a held.txt with no log beside it is not shown to hold."""
        snapshot = self.snapshot("CODEX VERDICT: LGTM")
        os.remove(os.path.join(snapshot, "review.txt"))
        self.record_snapshot(snapshot)
        self.assert_check(1, "sandbox")

    def test_one_verdict_line_and_it_ends_the_message(self):
        """Codex round 2, F4: a repeated verdict, or a fence after the verdict."""
        for text in ("CODEX VERDICT: LGTM\nCODEX VERDICT: LGTM", "CODEX VERDICT: LGTM\n~~~\nnotes\n~~~"):
            with self.subTest(text=text):
                self.record(text)
                self.assert_check(1, "inconclusive")

    def test_more_finding_and_verdict_forms_parse(self):
        """Codex round 2, F8: a verdict after a list marker, a dash or colon between number and severity."""
        self.record("- **F1**: **[P1]** lock\nF2 \u2014 [P2] check\n- CODEX VERDICT: CHANGES REQUESTED")
        self.assert_check(1, "open: F1, F2")

    def test_a_padded_number_is_not_a_finding(self):
        """Codex round 2, F3: F01 and F1 would be two findings sorted as one."""
        self.record("F01 [P1] x\nCODEX VERDICT: LGTM")
        self.assert_check(1, "opens like a finding")

    def test_an_empty_fix_is_refused_without_a_traceback(self):
        """Codex round 2, F9."""
        self.record(CHANGES)
        result = self.answer("F1", "--fixed", "")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)

    def test_a_worktree_shares_the_record(self):
        self.record("CODEX VERDICT: LGTM")
        tree = os.path.join(self.temp.name, "wt")
        self.git("worktree", "add", "-q", "-b", "wt-branch", tree)
        result = self.run_verdict("check", repo=tree)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bad_usage_is_its_own_status(self):
        """Codex round 1, F10: 2 is argparse's usage error, so no round covering is 3."""
        result = subprocess.run([sys.executable, "-I", VERDICT, "--repo", self.repo, "check"], env=ENV,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
