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
Review ONLY the change ...
codex
exec
cat notes.txt
{"earlier": [], "findings": [], "verdict": "LGTM"}
"""


def finding(number: int, severity: str) -> dict:
    return {"id": f"F{number}", "severity": severity, "title": "t", "evidence": "e", "fix": "f"}


def message(verdict: str, findings: list[dict] = (), earlier: list[dict] = ()) -> str:
    """A final message in the shape of review-schema.json, as codex exec --output-schema writes it."""
    return json.dumps({"earlier": list(earlier), "findings": list(findings), "verdict": verdict}, indent=2)


LGTM = message("LGTM")
ALL_FIXED = [{"id": f"F{n}", "status": "FIXED"} for n in (1, 2, 3, 4)]
CHANGES = message("CHANGES REQUESTED", [finding(1, "P1"), finding(2, "P3"), finding(3, "UNVERIFIED"),
                                        finding(4, "P2")])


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
        extra = ("--base", base) if step in ("check", "answer", "owed") else ()
        return subprocess.run([sys.executable, "-I", VERDICT, "--repo", repo or self.repo, step, *extra, *args],
                              env=ENV, capture_output=True, text=True, timeout=30, check=False)

    def record(self, last: str | None, held: str | None = "yes", head: str | None = None,
               dirty: bool = False) -> subprocess.CompletedProcess:
        return self.record_snapshot(self.snapshot(last, held, head, dirty))

    def record_snapshot(self, snapshot: str) -> subprocess.CompletedProcess:
        result = self.run_verdict("record", "--snapshot", snapshot, "--base", "develop")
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
        self.assertEqual(self.record(LGTM).returncode, 0)
        self.commit("after")
        self.assert_check(0, "1 commit(s) since")

    def test_no_final_message_is_inconclusive(self):
        self.assertIn("INCONCLUSIVE", self.record(None).stdout)
        self.assert_check(1, "inconclusive")

    def test_the_verdict_comes_from_the_final_message_not_the_log(self):
        """Security review: command output in the log (here a file printing an LGTM message) is not Codex's."""
        self.record("I could not finish reading the diff.")
        self.assert_check(1, "not a JSON object")

    def test_a_message_off_the_schema_is_inconclusive(self):
        """Codex rounds 1 and 2: whatever Codex writes, only the schema's own shape can pass."""
        cases = {
            "an extra field": json.dumps({"earlier": [], "findings": [], "verdict": "LGTM", "note": "x"}),
            "a missing field": json.dumps({"findings": [], "verdict": "LGTM"}),
            "an unknown verdict": message("APPROVED"),
            "an unknown severity": message("LGTM", [finding(1, "CRITICAL")]),
            "a finding missing its evidence": message("LGTM", [{"id": "F1", "severity": "P1", "title": "t",
                                                                "fix": "f"}]),
            "a padded number": message("LGTM", [finding(1, "P3"), dict(finding(1, "P1"), id="F01")]),
            "a repeated number": message("CHANGES REQUESTED", [finding(1, "P1"), finding(1, "P2")]),
            "an unknown status": message("LGTM", earlier=[{"id": "F1", "status": "MAYBE"}]),
            "a non-string field": message("LGTM", [dict(finding(1, "P3"), title=["t"])]),
            "a list, not an object": json.dumps([LGTM]),
            "a repeated top-level key": '{"earlier": [], "findings": [%s], "findings": [], "verdict": "LGTM"}'
                                        % json.dumps(finding(1, "P1")),
            "a repeated key in a finding": '{"earlier": [], "findings": [{"id": "F1", "severity": "P1", "title": "t",'
                                           ' "evidence": "e", "fix": "f", "severity": "P3"}], "verdict": "LGTM"}',
            "a repeated key in a status": '{"earlier": [{"id": "F1", "status": "NOT FIXED", "status": "FIXED"}],'
                                          ' "findings": [], "verdict": "LGTM"}',
        }
        for name, text in cases.items():
            with self.subTest(name):
                recorded = self.record(text)
                self.assertEqual(recorded.returncode, 0, recorded.stderr)
                self.assertIn("INCONCLUSIVE", recorded.stdout)
                self.assert_check(1, "inconclusive")

    def test_lgtm_beside_a_blocking_finding_still_needs_its_answer(self):
        self.record(message("LGTM", [finding(1, "P1")]))
        self.assert_check(1, "open: F1")

    def test_an_earlier_finding_not_fixed_blocks_until_answered(self):
        """Security review, round 2: a NOT FIXED status must not be dropped."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1"), finding(2, "P2")]))
        self.record(message("LGTM", earlier=[{"id": "F1", "status": "NOT FIXED"}, {"id": "F2", "status": "FIXED"}]))
        self.assert_check(1, "open: Earlier-F1")
        self.answer("Earlier-F1", "--rejected", "rejected in round 1: intended")
        self.assert_check(0)

    def test_only_p1_and_p2_block(self):
        self.assertIn("blocking: F1, F4", self.record(CHANGES).stdout)

    # What a round reviewed

    def test_a_round_on_uncommitted_work_does_not_count(self):
        """Codex round 1, F1: a fix only in the working tree is not what merges."""
        self.record(LGTM, dirty=True)
        self.assert_check(1, "uncommitted work")

    def test_the_reviewed_commit_is_read_from_the_snapshot(self):
        """Codex round 1, F1: no --head to mistype; the clone's HEAD is what Codex read."""
        self.commit("after the review")
        self.record(LGTM)
        self.assert_check(0, "1 commit(s) since")

    def test_a_sandbox_not_shown_fails_even_on_lgtm(self):
        for held in ("no", None, "yes please"):
            with self.subTest(held=held):
                self.record(LGTM, held=held)
                self.assert_check(1, "sandbox")

    def test_the_round_nearest_the_tip_counts(self):
        second = self.commit("round 2 change")
        self.record(CHANGES, head=second)
        self.record(LGTM)  # recorded later, on an older commit
        self.assert_check(1, "open: F1, F4")

    def test_a_round_on_an_inherited_commit_does_not_cover(self):
        self.record(LGTM, head=self.inherited)
        self.assert_check(3)

    def test_a_round_on_a_branch_merged_in_from_the_side_does_not_count(self):
        """Codex round 1, F5: an older LGTM on a side branch must not mask the feature branch's open P1."""
        self.record(CHANGES)
        self.git("switch", "-q", "-c", "side", "develop")
        self.commit("side 1")
        side = self.commit("side 2")
        self.record(LGTM, head=side)
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "side")
        self.assert_check(1, "open: F1, F4")

    def test_a_base_that_is_not_a_commit_is_refused(self):
        """Codex round 1, F4: a misspelled base must not make an inherited round count."""
        self.record(LGTM, head=self.inherited)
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
        for name in ("F1", "F4"):
            self.answer(name, "--rejected", "not real")
        self.assert_check(0)
        self.record(message("CHANGES REQUESTED", [finding(5, "P1"), finding(6, "P2")], ALL_FIXED))
        self.assert_check(1, "open: F5, F6")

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
            handle.write(LGTM)
        self.assert_check(1, "changed since it was recorded")

    def test_an_edited_record_line_is_refused(self):
        """Codex round 2, F6: one field flipped by hand, held false to true, is caught by the line's seal."""
        self.record(LGTM, held="no")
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
        older = self.snapshot(LGTM)
        os.utime(os.path.join(older, "last.txt"), (1_000_000_000, 1_000_000_000))
        newer = self.snapshot(CHANGES)
        self.record_snapshot(newer)
        self.record_snapshot(older)
        self.assert_check(1, "open: F1, F4")

    def test_recording_the_same_snapshot_twice_is_a_no_op(self):
        snapshot = self.snapshot(LGTM)
        self.record_snapshot(snapshot)
        self.assertIn("already recorded", self.record_snapshot(snapshot).stdout)
        self.assertEqual(len(self.records()), 1)

    def test_held_needs_the_log_it_was_read_from(self):
        """Codex round 2, F5: a held.txt with no log beside it is not shown to hold."""
        snapshot = self.snapshot(LGTM)
        os.remove(os.path.join(snapshot, "review.txt"))
        self.record_snapshot(snapshot)
        self.assert_check(1, "sandbox")

    def test_an_empty_fix_is_refused_without_a_traceback(self):
        """Codex round 2, F9."""
        self.record(CHANGES)
        result = self.answer("F1", "--fixed", "")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)

    def test_a_newer_run_without_an_answer_supersedes_an_older_lgtm(self):
        """Codex round 3, F1: a run that wrote no last.txt is ordered by its log, not placed first."""
        self.record(LGTM)
        self.record(None)
        self.assert_check(1, "not a JSON object")

    def test_a_review_against_another_base_does_not_count(self):
        """Codex round 3, F2: reviewed against a base the merge target does not contain."""
        self.git("branch", "main", "develop")
        self.git("switch", "-q", "main")
        self.commit("only on main")
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "main")
        self.reviewed = self.git("rev-parse", "HEAD")
        snapshot = self.snapshot(LGTM)
        self.run_verdict("record", "--snapshot", snapshot, "--base", "main")
        self.assert_check(1, "does not contain")

    def test_a_later_round_must_give_every_earlier_finding_its_status(self):
        """Codex round 3, F3: a later LGTM cannot drop round 1's open P1 by leaving earlier empty."""
        self.record(CHANGES)
        self.record(LGTM)
        self.assert_check(1, "leaves out ['F1', 'F4']")
        self.record(None)  # a run in between that wrote no answer does not reset what is owed
        self.record(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}]))
        self.assert_check(1, "leaves out ['F4']")
        self.record(message("LGTM", earlier=[{"id": f"F{n}", "status": "FIXED"} for n in (1, 2, 3, 4)]))
        self.assert_check(0)

    def test_a_finding_still_not_fixed_stays_owed(self):
        """Security review, round 3: NOT FIXED in round 2, then an LGTM that forgets it, must not pass."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        self.record(message("CHANGES REQUESTED", earlier=[{"id": "F1", "status": "NOT FIXED"}]))
        self.assert_check(1, "open: Earlier-F1")
        self.record(LGTM)
        self.assert_check(1, "leaves out ['F1']")
        self.record(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}]))
        self.assert_check(0)

    def test_an_inconclusive_round_settles_nothing(self):
        """Security review, round 3: a round with findings but no earlier statuses must not replace what is owed."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        self.record(message("CHANGES REQUESTED", [finding(2, "P1")]))  # leaves out F1: inconclusive
        self.assert_check(1, "leaves out ['F1']")
        self.record(message("LGTM", earlier=[{"id": "F2", "status": "FIXED"}]))
        self.assert_check(1, "leaves out ['F1']")
        self.record(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}, {"id": "F2", "status": "FIXED"}]))
        self.assert_check(0)

    def test_a_rejected_finding_is_no_longer_owed(self):
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        self.answer("F1", "--rejected", "intended")
        self.record(LGTM)
        self.assert_check(0)

    def test_numbers_run_on_across_rounds(self):
        """A new finding may not take a number an earlier round used, nor a status a number none used."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        self.record(message("CHANGES REQUESTED", [finding(1, "P2")], [{"id": "F1", "status": "FIXED"}]))
        self.assert_check(1, "reuses a number")
        self.record(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}, {"id": "F9", "status": "FIXED"}]))
        self.assert_check(1, "which no earlier round found")

    def test_a_round_recorded_before_owed_sets_reads_as_it_did(self):
        """A record with expected_earlier null (written before owed sets) is not held to the numbering rules."""
        self.record(message("LGTM", earlier=[{"id": "F3", "status": "FIXED"}]))
        record = self.records()[0]
        self.assertEqual(record["expected_earlier"], [])
        self.assert_check(1, "which no earlier round found")
        legacy = {k: v for k, v in record.items() if k not in ("first_number",)}
        self.rewrite([dict(legacy, expected_earlier=None)])
        self.assert_check(0)

    def test_a_reopened_finding_is_owed_again(self):
        """Security review, round 4: NOT FIXED on a P3 or a rejected finding carries it, though it was not owed."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1"), finding(2, "P3")]))
        self.answer("F1", "--rejected", "intended")
        self.record(message("CHANGES REQUESTED", earlier=[{"id": "F1", "status": "NOT FIXED"},
                                                          {"id": "F2", "status": "NOT FIXED"}]))
        self.record(LGTM)
        self.assert_check(1, "leaves out ['F1', 'F2']")

    def test_a_dirty_or_unheld_round_settles_nothing(self):
        """Security review, round 4: FIXED from a round that does not count does not clear what is owed."""
        for how in ({"dirty": True}, {"held": "no"}):
            with self.subTest(**{k: str(v) for k, v in how.items()}):
                self.setUp()
                self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
                self.record(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}]), **how)
                self.record(LGTM)
                self.assert_check(1, "leaves out ['F1']")
                self.tearDown()

    def test_a_round_against_another_base_settles_nothing(self):
        """Security review, round 5: a round check would not count cannot clear a debt either."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        self.git("branch", "main", "develop")
        self.git("switch", "-q", "main")
        self.commit("only on main")
        self.git("switch", "-q", "feat")
        self.git("merge", "-q", "--no-edit", "main")
        self.reviewed = self.git("rev-parse", "HEAD")
        snapshot = self.snapshot(message("LGTM", earlier=[{"id": "F1", "status": "FIXED"}]))
        self.run_verdict("record", "--snapshot", snapshot, "--base", "main")
        self.record(LGTM)
        self.assert_check(1, "leaves out ['F1']")

    def test_a_rejection_clears_only_its_own_kind(self):
        """Security review, round 4: in an inconclusive round, rejecting a new F2 must not clear a carried F2."""
        self.record(message("CHANGES REQUESTED", [finding(1, "P3"), finding(2, "P1")]))
        self.record(message("CHANGES REQUESTED", [finding(2, "P1")], [{"id": "F2", "status": "NOT FIXED"}]))
        self.answer("F2", "--rejected", "the new one is not real")
        self.record(LGTM)
        self.assert_check(1, "leaves out ['F2']")

    def test_owed_says_what_the_next_prompt_lists(self):
        self.record(message("CHANGES REQUESTED", [finding(1, "P1"), finding(2, "P3"), finding(3, "P2")]))
        self.answer("F3", "--rejected", "intended")
        result = self.run_verdict("owed")
        self.assertIn("earlier: F1", result.stdout)
        self.assertIn("number new findings from F4", result.stdout)

    def test_a_ledger_key_given_twice_is_refused(self):
        """Codex round 3, F4: a ledger line read with a repeated key could hide an edit from its seal."""
        self.record(LGTM)
        path = os.path.join(self.store(), "verdicts.jsonl")
        with open(path) as handle:
            line = handle.read().rstrip("\n")
        with open(path, "w") as handle:
            handle.write(line[:-1] + ', "held": true}\n')
        self.assert_check(1, "each key once")

    def test_a_lost_ledger_line_is_refused(self):
        """Codex round 3, F5: deleting the newest round's line must not revive the LGTM before it."""
        self.record(LGTM)
        self.record(message("CHANGES REQUESTED", [finding(1, "P1")]))
        path = os.path.join(self.store(), "verdicts.jsonl")
        with open(path) as handle:
            lines = handle.readlines()
        with open(path, "w") as handle:
            handle.writelines(lines[:-1])
        self.assert_check(1, "no line in verdicts.jsonl")

    def test_a_worktree_shares_the_record(self):
        self.record(LGTM)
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
