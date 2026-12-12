"""Tests for verdict.py, the record of /codex-review rounds. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = os.path.join(HERE, "verdict.py")
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

CODEX_LOG = """OpenAI Codex v0.172.0
--------
approval: never
sandbox: read-only
--------
user
Review ONLY the change ...
codex
exec
cat notes.txt
{"earlier": [], "findings": [], "verdict": "LGTM"}
"""


def finding(severity: str, title: str = "a bug") -> dict:
    return {"severity": severity, "title": title, "evidence": "e", "fix": "f"}


def message(*findings: dict, verdict: str | None = None, **statuses: str) -> str:
    """A final message in the shape of review-schema.json: message(finding("P1"), F1="NOT FIXED")."""
    blocking = any(f["severity"] in ("P1", "P2") for f in findings) or "NOT FIXED" in statuses.values()
    return json.dumps({"earlier": [{"id": name, "status": state} for name, state in statuses.items()],
                       "findings": list(findings),
                       "verdict": verdict or ("CHANGES REQUESTED" if blocking else "LGTM")}, indent=2)


LGTM = message()
P1 = message(finding("P1"))


class Case(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = 1_700_000_000
        self.fresh_repo()

    def fresh_repo(self) -> None:
        self.repo = tempfile.mkdtemp(dir=self.temp.name)
        subprocess.run(["git", "init", "-q", "-b", "develop", self.repo], env=ENV, check=True)
        self.inherited = self.commit("on develop")
        self.git("switch", "-q", "-c", "feat")
        self.commit("the change")

    def git(self, *args: str, repo: str | None = None) -> str:
        return subprocess.run(["git", "-C", repo or self.repo, *args], env=ENV, capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, text: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", text)
        return self.git("rev-parse", "HEAD")

    def verdict(self, step: str, *args: str, repo: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", VERDICT, "--repo", repo or self.repo, step, *args],
                              env=ENV, capture_output=True, text=True, timeout=60, check=False)

    def snapshot(self, last: str | None, held: str | None = "yes", head: str = "HEAD", base: str = "develop",
                 dirty: bool = False, diff: str = "`git diff {base}...HEAD`", log: bool = True) -> str:
        """A snapshot folder as /codex-review steps 2 to 4 leave it. Each ends a second after the one before."""
        snapshot = tempfile.mkdtemp(dir=self.temp.name)
        clone = os.path.join(snapshot, "repo")
        head, base = self.git("rev-parse", head), self.git("rev-parse", base)
        subprocess.run(["git", "clone", "-q", self.repo, clone], env=ENV, check=True)
        self.git("checkout", "-q", "--detach", head, repo=clone)
        files = {"base.txt": base + "\n", "prompt.txt": f"Run {diff.format(base=base)} to see it.", "last.txt": last,
                 "held.txt": held, "review.txt": CODEX_LOG if log else None}
        if dirty:
            files["repo/uncommitted.txt"] = "a fix only in the working tree\n"
        self.clock += 1
        for name, text in files.items():
            if text is not None:
                with open(os.path.join(snapshot, name), "w") as handle:
                    handle.write(text)
                os.utime(os.path.join(snapshot, name), (self.clock, self.clock))
        return snapshot

    def save(self, snapshot: str) -> str:
        result = self.verdict("record", "--snapshot", snapshot)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def record(self, last: str | None, **how) -> str:
        return self.save(self.snapshot(last, **how))

    def answer(self, round_: str, finding_: str, *how: str, code: int = 0, text: str = "") -> None:
        self.expect(code, text, "answer", "--base", "develop", "--round", round_, "--finding", finding_, *how)

    def expect(self, code: int, text: str, *step: str) -> None:
        result = self.verdict(*step)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn(text, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def check(self, code: int, text: str = "", base: str = "develop") -> None:
        self.expect(code, text, "check", "--base", base)

    def owed(self) -> str:
        return self.verdict("owed", "--base", "develop").stdout.strip()

    def database(self) -> sqlite3.Connection:
        db = sqlite3.connect(os.path.join(self.repo, ".git", "codex-review", "rounds.db"), isolation_level=None)
        self.addCleanup(db.close)
        return db

    def merge_main_with_its_own_commit(self) -> None:
        """feat contains a commit of main that develop lacks."""
        self.git("switch", "-q", "-c", "main", "develop")
        self.commit("only on main")
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "main")


class WhatARoundSays(Case):

    def test_no_round_covers_an_unreviewed_branch(self):
        self.check(3, "no Codex round")
        self.answer("R1", "F1", "--rejected", "x", code=3)
        self.check(3, "no Codex round")  # a refused answer leaves no half-made record
        self.assertEqual(self.owed(), "none")

    def test_lgtm_passes_and_counts_later_commits(self):
        self.assertIn("recorded round R1", self.record(LGTM))
        self.commit("after")
        self.check(0, "1 commit(s) since")

    def test_the_verdict_comes_from_the_final_message_not_the_log(self):
        """The log holds a command's output that imitates an LGTM message."""
        for last in ("I could not finish reading the diff.", None):
            with self.subTest(last):
                self.assertIn("INCONCLUSIVE", self.record(last))
                self.check(1, "not a JSON object")

    def test_a_message_off_the_schema_is_inconclusive(self):
        good = json.loads(LGTM)
        cases = {
            "an extra field": json.dumps(dict(good, note="x")),
            "a missing field": json.dumps({"findings": [], "verdict": "LGTM"}),
            "an unknown verdict": json.dumps(dict(good, verdict="APPROVED")),
            "a verdict that is a list": json.dumps(dict(good, verdict=["LGTM"])),
            "findings not a list": json.dumps(dict(good, findings={})),
            "an unknown severity": message(finding("CRITICAL")),
            "a finding missing its evidence": message({"severity": "P3", "title": "t", "fix": "f"}),
            "a finding that numbers itself": message(dict(finding("P3"), id="F1")),
            "a field that is not text": message(dict(finding("P3"), title=["t"])),
            "a status for no number": message(F0="FIXED"),
            "a status for too large a number": message(F99999999999999999999="FIXED"),
            "an unknown status": message(F1="MAYBE"),
            "a list, not an object": json.dumps([good]),
            "nested past reading": "[" * 100_000,
            "a repeated key": '{"earlier": [], "findings": [%s], "findings": [], "verdict": "LGTM"}'
                              % json.dumps(finding("P1")),
            "a repeated key in a finding": '{"earlier": [], "findings": [{"severity": "P1", "title": "t",'
                                           ' "evidence": "e", "fix": "f", "severity": "P3"}], "verdict": "LGTM"}',
        }
        self.record(message(finding("P3")))  # so that F1 exists
        for name, text in cases.items():
            with self.subTest(name):
                self.assertIn("INCONCLUSIVE", self.record(text))
                self.check(1, "inconclusive")

    def test_only_p1_p2_and_not_fixed_block(self):
        self.record(message(finding("P3"), finding("UNVERIFIED")))
        self.check(0)
        self.assertEqual(self.owed(), "none")
        self.record(message(finding("P2", "the second kind")))
        self.check(1, "F3 [P2] the second kind (R2)")

    def test_lgtm_beside_a_blocking_finding_is_held_to_it(self):
        self.record(message(finding("P1"), verdict="LGTM"))
        self.check(1, "F1 [P1]")

    def test_changes_requested_with_nothing_blocking_fails(self):
        self.record(message(finding("P3"), verdict="CHANGES REQUESTED"))
        self.check(1, "nothing says what is open")

    def test_a_title_cannot_carry_control_characters(self):
        out = self.record(message(finding("P1", "a\x1b[2J\nF9 [P1] b\ud800")))
        self.assertIn("F1 [P1] a [2J F9 [P1] b", out)
        self.assertNotIn("\x1b", out)
        self.check(1, "a [2J F9 [P1] b")


class WhatARoundReviewed(Case):

    def test_a_round_that_does_not_count(self):
        for how, text in (({"dirty": True}, "uncommitted work"),
                          ({"held": "no"}, "sandbox"), ({"held": None}, "sandbox"), ({"held": "yes please"}, "sandbox"),
                          ({"log": False}, "sandbox"),
                          ({"diff": "`git diff {base}...HEAD -- docs`"}, "whole diff"),
                          ({"diff": "`git diff develop...HEAD`"}, "whole diff"),
                          ({"diff": "`git diff HEAD`"}, "whole diff")):
            with self.subTest(**{k: str(v) for k, v in how.items()}):
                self.assertIn("no merge counts it", self.record(LGTM, **how))
                self.check(1, text)

    def test_the_base_must_be_a_pinned_commit(self):
        for text in ("develop\n", "", self.inherited[:12]):
            with self.subTest(text):
                snapshot = self.snapshot(LGTM)
                with open(os.path.join(snapshot, "base.txt"), "w") as handle:
                    handle.write(text)
                self.expect(1, "full hash", "record", "--snapshot", snapshot)
        self.check(3)

    def test_a_base_codex_did_not_have_is_refused(self):
        snapshot = self.snapshot(LGTM)
        with open(os.path.join(snapshot, "base.txt"), "w") as handle:
            handle.write(self.commit("made after the snapshot"))
        self.expect(1, "is not a commit", "record", "--snapshot", snapshot)

    def test_a_base_the_merge_target_lacks_does_not_count(self):
        """Codex round 4, F10: local develop holds X and origin/develop does not, so Codex's diff left X out."""
        self.git("update-ref", "refs/remotes/origin/develop", "develop")
        self.git("switch", "-q", "develop")
        self.commit("X, never reviewed")
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "develop")
        self.record(LGTM, base="develop")
        self.check(1, "does not contain", base="origin/develop")
        self.check(0, base="develop")

    def test_the_round_nearest_the_tip_counts(self):
        second = self.commit("round 2 change")
        self.record(P1, head=second)
        self.record(LGTM, head="HEAD~1")  # run later, on an older commit
        self.check(1, "F1 [P1]")

    def test_a_round_on_an_inherited_commit_does_not_cover(self):
        self.record(LGTM, head=self.inherited)
        self.check(3)

    def test_a_round_on_a_branch_merged_in_from_the_side_does_not_count(self):
        self.record(P1)
        self.git("switch", "-q", "-c", "side", "develop")
        self.commit("side 1")
        side = self.commit("side 2")
        self.record(LGTM, head=side)
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "side")
        self.check(1, "F1 [P1]")

    def test_a_side_branch_pass_does_not_cover_the_branch_it_was_merged_into(self):
        self.git("switch", "-q", "-c", "side", "develop")
        self.record(LGTM, head=self.commit("side 1"))
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "side")
        self.check(3)

    def test_a_base_that_is_not_a_commit_is_refused(self):
        self.record(LGTM)
        for base in ("__missing__", "--all", ""):
            with self.subTest(base):
                self.expect(1, "is not a commit", "check", f"--base={base}")


class WhatStaysOpen(Case):

    # The wrong passes of Codex round 4 and the security review after it.

    def test_an_older_run_recorded_after_a_newer_one(self):
        """F11: run A found a P1, run B on the same commit passed, and B was recorded first."""
        a, b = self.snapshot(P1), self.snapshot(LGTM)
        self.save(b)
        self.check(0)
        self.save(a)
        self.check(1, "F1 [P1]")

    def test_a_round_that_does_not_count_closes_nothing(self):
        """F12, and the security review: a partial review between two whole ones, or any other that cannot count."""
        self.commit("more work")
        for how in ({"dirty": True}, {"held": "no"}, {"base": "HEAD~1"}, {"base": "main"},
                    {"diff": "`git diff {base}...HEAD -- docs`"}):
            for between in (LGTM, message(F1="FIXED")):
                with self.subTest(between=between, **{k: str(v) for k, v in how.items()}):
                    self.fresh_repo()
                    self.merge_main_with_its_own_commit()
                    self.record(P1)
                    self.record(between, **how)
                    self.record(LGTM)
                    self.check(1, "F1 [P1]")

    def test_an_inconclusive_round_closes_nothing_but_raises_what_it_found(self):
        self.record(P1)
        self.record(json.dumps(dict(json.loads(message(finding("P2"), F1="FIXED")), note="x")))
        self.record(LGTM)
        self.check(1, "F1 [P1]")
        self.check(1, "F2 [P2]")

    def test_two_findings_never_share_a_number(self):
        """F13: each round's finding is a row of its own, so one FIXED closes one."""
        self.record(message(finding("P1", "bug A")))
        self.record(message(finding("P1", "bug B"), F1="FIXED"))
        self.record(message(F1="FIXED"))
        self.check(1, "F2 [P1] bug B")
        self.record(message(F2="FIXED"))
        self.check(0)

    def test_silence_closes_nothing(self):
        self.record(P1)
        self.record(LGTM)
        self.check(1, "F1 [P1]")
        self.record(message(F1="FIXED DIFFERENTLY"))
        self.check(0)

    def test_a_fixed_finding_marked_not_fixed_later_is_open_again(self):
        self.record(P1)
        self.record(message(F1="FIXED"))
        self.record(message(F1="NOT FIXED"))
        self.record(LGTM)
        self.check(1, "F1 [P1] a bug (R3)")

    def test_a_nit_or_a_rejected_finding_marked_not_fixed_is_open(self):
        self.record(message(finding("P1"), finding("P3")))
        self.answer("R1", "F1", "--rejected", "intended")
        self.check(0)
        self.record(message(F1="NOT FIXED", F2="NOT FIXED"))
        self.check(1, "F1 [P1] a bug (R2)")
        self.check(1, "F2 [P3] a bug (R2)")

    def test_a_later_run_on_an_older_commit_does_not_close_a_finding_on_a_newer_one(self):
        second = self.commit("round 2 change")
        self.record(P1, head=second)
        self.save(self.snapshot(message(F1="FIXED"), head="HEAD~1"))
        self.check(1, "F1 [P1]")

    def test_a_status_for_a_finding_of_no_round_here_is_inconclusive(self):
        self.record(message(F7="FIXED"))
        self.check(1, "F7, which no round of this branch found")
        self.git("switch", "-q", "-c", "other", "develop")
        self.commit("another branch's work")
        self.record(P1)
        self.git("switch", "-q", "feat")
        self.record(message(F1="NOT FIXED"))
        self.check(1, "F1, which no round of this branch found")
        self.assertEqual(self.owed(), "none")

    def test_of_two_statuses_for_one_finding_not_fixed_is_kept(self):
        self.record(message(finding("P3")))
        for states in (("FIXED", "NOT FIXED"), ("NOT FIXED", "FIXED")):
            self.record(json.dumps({"earlier": [{"id": "F1", "status": s} for s in states], "findings": [],
                                    "verdict": "LGTM"}))
            self.check(1, "F1 has two statuses")
            self.assertIn("F1 [P3]", self.owed())
            self.record(message(F1="FIXED"))
            self.check(0)

    def test_owed_lists_what_the_next_prompt_must(self):
        self.record(message(finding("P1", "one"), finding("P3", "two"), finding("P2", "three"), finding("P2", "four")))
        self.answer("R1", "F3", "--rejected", "intended")
        self.answer("R1", "F4", "--fixed", self.commit("fix four"))
        self.assertEqual(self.owed(), "F1 [P1] one\nF4 [P2] four")
        self.record(message(F1="FIXED", F4="FIXED"))
        self.assertEqual(self.owed(), "none")


class Answers(Case):

    def test_open_until_every_finding_is_answered(self):
        self.record(message(finding("P1"), finding("P2")))
        self.answer("R1", "F1", "--fixed", self.commit("fix F1"))
        self.check(1, "F2 [P2]")
        self.answer("R1", "F2", "--rejected", "the caller logs it")
        self.check(0, "rejected the caller logs it")

    def test_an_answer_is_to_one_raise(self):
        """A delayed answer to round 1 must not land on what round 2 says about the same finding."""
        self.record(P1)
        self.record(message(F1="NOT FIXED"))
        self.answer("R1", "F1", "--rejected", "reason for round 1", code=1, text="last raised by round R2")
        self.answer("R2", "F1", "--rejected", "reason for round 2")
        self.check(0)

    def test_a_fix_the_last_round_reviewed_needs_its_word(self):
        self.record(P1)
        fix = self.commit("fix F1")
        self.answer("R1", "F1", "--fixed", fix)
        self.check(0, "claimed")
        self.record(LGTM)  # it had the fix in front of it and says nothing about F1
        self.check(1, "did not mark it FIXED")
        self.record(message(F1="FIXED"))
        self.check(0)

    def test_what_takes_no_answer(self):
        self.record(message(finding("P1"), finding("P3")))
        self.answer("R1", "F2", "--rejected", "a nit", code=1, text="not a blocking finding")
        self.answer("R1", "F9", "--rejected", "no such", code=1, text="not a blocking finding")
        self.record(message(F1="FIXED"))
        self.answer("R1", "F1", "--rejected", "late", code=1, text="marked it fixed")

    def test_a_fix_is_a_commit_of_this_branch_after_the_reviewed_one(self):
        reviewed = self.git("rev-parse", "HEAD")
        self.record(P1)
        self.git("switch", "-q", "-c", "elsewhere")
        elsewhere = self.commit("not on feat")
        self.git("switch", "-q", "feat")
        self.commit("later")
        for fix, text in ((reviewed, "not a commit on this branch after"), (elsewhere, "not a commit on this branch"),
                          (self.inherited, "not a commit on this branch"), ("", "is not a commit")):
            with self.subTest(text, fix=fix):
                self.answer("R1", "F1", f"--fixed={fix}", code=1, text=text)

    def test_a_fix_no_longer_on_the_branch_does_not_count(self):
        self.record(P1)
        self.answer("R1", "F1", "--fixed", self.commit("fix F1"))
        self.expect(1, "F1 [P1]", "check", "--base", "develop", "--rev", "HEAD~1")

    def test_a_rejection_needs_a_reason(self):
        self.record(P1)
        self.answer("R1", "F1", "--rejected", "  ", code=1, text="needs its reason")
        self.answer("R1", "F1", "--rejected", "\x1b", code=1)
        self.check(1)


class TheRecord(Case):

    def test_an_interrupted_record_leaves_nothing_behind(self):
        """Codex round 4, F14: saving stops halfway, here on its last row; it is then retried."""
        self.record(P1)
        db = self.database()
        db.execute("create trigger interrupt before insert on finding when new.severity = 'P2'"
                   " begin select raise(abort, 'interrupted'); end")
        snapshot = self.snapshot(message(finding("P1"), finding("P2"), F1="FIXED"))
        self.expect(1, "interrupted", "record", "--snapshot", snapshot)
        self.check(1, "F1 [P1]")
        db.execute("drop trigger interrupt")
        self.save(snapshot)
        self.check(1, "F3 [P2] a bug (R2)")

    def test_rows_are_never_changed_or_removed(self):
        self.record(message(finding("P1"), finding("P3")))
        self.record(message(F2="NOT FIXED"))
        self.answer("R1", "F1", "--rejected", "x")
        db = self.database()
        for table in ("round", "finding", "status", "answer"):
            for change in (f"delete from {table}", f"update {table} set rowid = 99"):
                with self.subTest(change), self.assertRaisesRegex(sqlite3.Error, "only grows"):
                    db.execute(change)

    def test_rounds_recorded_at_once_are_all_kept(self):
        snapshots = [self.snapshot(P1) for _ in range(6)]
        runs = [subprocess.Popen([sys.executable, "-I", VERDICT, "--repo", self.repo, "record", "--snapshot", s],
                                 env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for s in snapshots]
        for run in runs:
            _, error = run.communicate(timeout=60)
            self.assertEqual(run.returncode, 0, error)
        self.assertEqual(len(self.owed().splitlines()), 6)

    def test_recording_the_same_run_twice_is_a_no_op(self):
        snapshot = self.snapshot(P1)
        self.save(snapshot)
        self.assertIn("already recorded as round R1", self.save(snapshot))
        self.assertEqual(self.owed(), "F1 [P1] a bug")

    def test_a_run_without_an_answer_supersedes_an_older_lgtm(self):
        self.record(LGTM)
        self.record(None)
        self.check(1, "not a JSON object")

    def test_the_run_that_ended_last_is_the_last_round_whatever_the_order_of_recording(self):
        for last, code in ((None, 1), (LGTM, 0)):
            with self.subTest(code=code):
                self.fresh_repo()
                older, newer = self.snapshot(LGTM if last is None else None), self.snapshot(last)
                self.save(newer)
                self.save(older)
                self.check(code, "round R1")

    def test_a_damaged_or_newer_record_stops_every_step(self):
        self.record(LGTM)
        self.database().execute("pragma user_version = 2")
        self.check(1, "version 2")
        with open(os.path.join(self.repo, ".git", "codex-review", "rounds.db"), "w") as handle:
            handle.write("not a database" * 100)
        self.check(1, "the review record")

    def test_a_worktree_shares_the_record(self):
        self.record(LGTM)
        tree = os.path.join(self.temp.name, "wt")
        self.git("worktree", "add", "-q", "-b", "wt-branch", tree)
        self.assertEqual(self.verdict("check", "--base", "develop", repo=tree).returncode, 0)

    def test_show(self):
        self.expect(3, "no Codex round", "show", "--base", "develop")
        self.record(P1, held="no")
        self.answer("R1", "F1", "--rejected", "intended")
        self.expect(0, "does not count: the run's sandbox", "show", "--base", "develop")
        self.expect(0, "F1 [P1] a bug (R1): rejected intended", "show", "--base", "develop")
        self.expect(0, '"evidence": "e"', "show", "--round", "R1")
        self.expect(0, "OpenAI Codex v0.172.0", "show", "--round", "R1")
        self.expect(1, "no round R9", "show", "--round", "R9")

    def test_bad_usage_is_its_own_status(self):
        for step in (("check",), ("show",), ("answer", "--base", "develop", "--round", "1", "--finding", "F1",
                                             "--rejected", "x")):
            with self.subTest(step):
                self.assertEqual(self.verdict(*step).returncode, 2)


if __name__ == "__main__":
    unittest.main()
