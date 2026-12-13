"""Tests for merge.py, the merge into develop with no go from the user. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import test_verdict
from test_verdict import ENV, HERE, LGTM, P1, finding, message

# Answers from $STATE: the repository's visibility, and what blocks the issue.
GH = """#!/bin/sh
case "$1 $2" in
  "repo view") cat "$STATE/visibility";;
  "issue view") exit 0;;
  "api --paginate") [ "$3" = "repos/{owner}/{repo}/issues/79/dependencies/blocked_by" ] && cat "$STATE/blocked";;
  *) exit 1;;
esac
"""


class Merging(test_verdict.Case):

    def setUp(self):
        super().setUp()
        shutil.copy(os.path.join(HERE, "merge.py"), os.path.dirname(self.tool))
        self.write(os.path.join(self.temp, "skills", "bin"), "gh", GH)
        self.env["STATE"] = self.temp
        self.write(self.temp, "visibility", "PRIVATE\n")
        self.write(self.temp, "blocked", "")
        self.origin = os.path.join(self.temp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", self.origin], env=ENV, check=True)
        self.git("remote", "add", "origin", self.origin)
        self.opt_in({"verify": ["sh", "-c", "test -f work.txt && test -f theirs.txt"], "ask": ["billing/", "one.cfg"]})
        self.on("develop", "theirs", **{"theirs.txt": "1"})
        self.commit("the work", **{"work.txt": "1"})

    def opt_in(self, config: object) -> None:
        self.git("switch", "-q", "develop")
        self.commit("opt in", **{".agent-merge.json": config if isinstance(config, str) else json.dumps(config)})
        self.git("switch", "-q", "feat")

    def push(self) -> None:
        self.git("push", "-q", "origin", "develop", "feat")

    def merge_it(self, code: int, text: str, *more: str, branch: str = "feat") -> str:
        before = self.git("rev-parse", "develop")
        run = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(self.tool), "merge.py"), "--repo", self.repo,
                              "--branch", branch, "--issue", "79", *more], env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertIn(text, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        if code == 1:
            self.assertEqual(self.git("rev-parse", "develop"), before)
        return run.stdout

    def ready(self) -> None:
        self.review(LGTM)
        self.push()

    def test_a_finished_review_merges_and_is_pushed(self):
        self.ready()
        base, rev = self.git("rev-parse", "develop"), self.git("rev-parse", "feat")
        self.merge_it(0, "would merge feat", "--dry-run")
        self.assertEqual(self.git("rev-parse", "develop"), base)
        self.merge_it(0, "pushed develop")
        self.assertEqual(self.git("rev-parse", "develop^1", "develop^2").split(), [base, rev])
        self.assertEqual(self.git("rev-parse", "develop", repo=self.origin), self.git("rev-parse", "develop"))

    def test_a_branch_that_holds_develop_still_gets_a_merge_commit(self):
        self.merge("develop")
        self.ready()
        rev = self.git("rev-parse", "feat")
        self.merge_it(0, "pushed develop")
        self.assertEqual(self.git("rev-parse", "develop^2"), rev)

    def test_a_checkout_of_develop_gets_the_files(self):
        self.ready()
        self.git("switch", "-q", "develop")
        self.merge_it(0, "pushed develop")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "work.txt")))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_work_in_the_way_stops_it(self):
        self.ready()
        self.git("switch", "-q", "develop")
        self.write(self.repo, "work.txt", "someone's own")
        self.merge_it(1, "would be overwritten")

    def test_a_review_not_finished(self):
        self.push()
        self.merge_it(1, "the review is not finished: no Codex round reviewed")
        self.review(P1)
        self.merge_it(1, "F1 [P1] a bug (R1): not sorted yet")
        self.sort("R1", "F1", "leave", "--issue", "12")
        self.merge_it(0, "left, #12")

    def test_a_project_that_has_not_opted_in(self):
        self.git("switch", "-q", "develop")
        self.git("rm", "-q", ".agent-merge.json")
        self.commit("opt out")
        self.git("switch", "-q", "feat")
        self.commit("the branch opts in", **{".agent-merge.json": '{"verify": ["true"], "ask": []}'})
        self.ready()
        self.merge_it(1, "has not opted in")

    def test_settings_out_of_shape(self):
        for config in ("{", "[]", "null", {"verify": [], "ask": []}, {"verify": "true", "ask": []}, {"verify": ["true"]},
                       {"verify": ["true"], "ask": [""]}, {"verify": ["true"], "ask": [], "asks": ["x"]}):
            with self.subTest(config=config):
                self.opt_in(config)
                self.push()
                self.merge_it(1, "has to hold verify")

    def test_what_is_not_on_origin(self):
        self.ready()
        self.commit("more")
        self.merge_it(1, "feat is")
        self.push()
        self.on("develop", "not pushed")
        self.merge_it(1, "develop is")
        self.push()
        self.merge_it(1, "is not a commit", branch="none")

    def test_a_protected_branch_is_not_a_feature(self):
        self.ready()
        self.merge_it(1, "is a protected branch", branch="develop")

    def test_what_takes_the_users_go(self):
        self.jobs(j7="approve", j8="A", j9=None)
        for path in (".claude/settings.json", "app/.env.local", "CLAUDE.md", "sub/CLAUDE.md", ".agent-merge.json",
                     "x/secrets/a", "billing/a.py", "one.cfg"):
            with self.subTest(path):
                self.git("switch", "-q", "-C", "feat", "develop")
                os.makedirs(os.path.dirname(os.path.join(self.repo, path)), exist_ok=True)
                self.commit("risky", **{path: "{}", "work.txt": "2"})
                self.git("push", "-q", "-f", "origin", "develop", "feat")
                self.merge_it(1, f"it takes the user's go, in a job to approve it (--job): it changes {path}")
        self.merge_it(1, "that is not an approval", "--job", "8")
        self.merge_it(1, "has not answered it", "--job", "9")
        self.review(LGTM)
        self.merge_it(0, "with the user's go in job #7: approve", "--job", "7")

    def test_what_only_looks_like_it_needs_no_go(self):
        os.makedirs(os.path.join(self.repo, "docs/billing"))
        self.commit("harmless", **{"docs/billing/a": "1", "one.cfg.md": "1", "secrets": "a file", "CLAUDE.md.txt": "1"})
        self.ready()
        self.merge_it(0, "pushed develop")

    def test_a_file_moved_out_of_a_guarded_place(self):
        self.git("switch", "-q", "develop")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.commit("a hook", **{".claude/hook.py": "long enough to count as the same file when it moves\n" * 9})
        self.git("switch", "-q", "feat")
        self.merge("develop")
        self.git("mv", ".claude/hook.py", "hook.py")
        self.commit("moved")
        self.push()
        self.merge_it(1, "it changes .claude/hook.py")

    def test_a_public_repository_publishes(self):
        self.ready()
        self.write(self.temp, "visibility", "PUBLIC\n")
        self.merge_it(1, "the push publishes")

    def test_an_open_job_holds_it(self):
        self.ready()
        self.write(self.temp, "blocked", "#80 which of two?\n")
        self.merge_it(1, "#79 waits for #80 which of two?")

    def test_verify_judges_the_merged_result(self):
        self.ready()
        for verify, text in ((["sh", "-c", "echo broken; exit 3"], "verify failed on the merged result (exit 3):\nbroken"),
                             (["sh", "-c", "echo x > work.txt"], "changed what it was to judge"),
                             (["sh", "-c", "git commit -q --allow-empty -m x"], "changed what it was to judge"),
                             (["no-such-command"], "verify could not run")):
            with self.subTest(text):
                self.opt_in({"verify": verify, "ask": []})
                self.push()
                self.merge_it(1, text)

    def test_a_push_that_fails_is_said(self):
        self.ready()
        self.write(os.path.join(self.origin, "hooks"), "pre-receive", "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(self.origin, "hooks", "pre-receive"), 0o700)
        self.merge_it(3, "merged here, NOT pushed")


