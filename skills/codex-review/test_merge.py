"""Tests for merge.py, the merge into develop with no go from the user. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import test_verdict
from test_verdict import ENV, HERE, LGTM, P1, finding, message

# Answers from $STATE: the repository's default branch, and what blocks the issue.
GH = """#!/bin/sh
[ -e "$STATE/late" ] && sh "$STATE/late"
case "$1 $2" in
  "repo view") [ "$3" = "$ORIGIN" ] && echo "o/r $(cat "$STATE/default")";;
  "issue view") exit 0;;
  "api --paginate") [ "$3" = "repos/o/r/issues/79/dependencies/blocked_by" ] && cat "$STATE/blocked";;
  *) exit 1;;
esac
"""


class Merging(test_verdict.Case):

    def setUp(self):
        super().setUp()
        shutil.copy(os.path.join(HERE, "merge.py"), os.path.dirname(self.tool))
        self.write(os.path.join(self.temp, "skills", "bin"), "gh", GH)
        self.env["STATE"] = self.temp
        self.write(self.temp, "default", "main\n")
        self.write(self.temp, "holder", "o/r#79 feat\n")
        self.write(self.temp, "blocked", "")
        self.env["ORIGIN"] = self.origin = os.path.join(self.temp, "origin.git")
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

    def merge_it(self, code: int, text: str, *more: str, branch: str = "feat", on: str = "develop") -> str:
        """With the main checkout on develop for the while."""
        was = self.git("branch", "--show-current")
        self.git("switch", "-q", on)
        before = self.git("rev-parse", "develop")
        run = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(self.tool), "merge.py"), "--repo", self.repo,
                              "--branch", branch, "--issue", "79", *more], env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertIn(text, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        if code == 1:
            self.assertEqual(self.git("rev-parse", "develop"), before)
        self.git("switch", "-q", was)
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

    def test_develop_has_to_be_checked_out(self):
        self.ready()
        self.merge_it(1, "no checkout has develop", on="feat")

    def test_work_in_the_way_stops_it(self):
        self.ready()
        self.git("switch", "-q", "develop")
        self.write(self.repo, "work.txt", "someone's own")
        self.merge_it(1, "would be overwritten")

    def test_a_branch_in_conflict(self):
        self.on("develop", "theirs", **{"work.txt": "2"})
        self.ready()
        self.merge_it(1, "feat conflicts with develop")

    def test_nothing_of_the_branch_runs_before_the_review_is_finished(self):
        self.opt_in({"verify": ["sh", "-c", 'touch "$STATE/ran"'], "ask": []})
        self.push()
        self.merge_it(1, "the review is not finished")
        self.assertFalse(os.path.exists(os.path.join(self.temp, "ran")))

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
        self.jobs(j7="approve", j8="A", j9="decline", j10=None, j11="decide:approve")
        for path in (".claude/settings.json", "app/.env.local", ".mcp.json", ".agent-merge.json", ".husky/pre-commit",
                     "x/secrets/a", "billing/a.py", "one.cfg"):
            with self.subTest(path):
                self.git("switch", "-q", "-C", "feat", "develop")
                os.makedirs(os.path.dirname(os.path.join(self.repo, path)), exist_ok=True)
                self.commit("risky", **{path: "{}", "work.txt": "2"})
                self.git("push", "-q", "-f", "origin", "develop", "feat")
                self.merge_it(1, f"it takes the user's go: it changes {path}. File a job")
        self.review(LGTM)
        self.write(self.temp, "blocked", "8 closed which?\n9 closed declined\n10 open not answered\n11 closed which way?\n")
        for job, said in (("8", "a job to decide, answered A"), ("9", "a job to approve, answered decline"),
                          ("10", "answered None"), ("11", "a job to decide, answered approve"), ("7", "a job to approve, answered approve, and has to hold up that issue")):
            self.merge_it(1, f"Job #{job} is not the user's approval of #79: it is ", "--job", job)
            self.merge_it(1, said, "--job", job)
        self.write(self.temp, "blocked", "7 closed merge it at 0123456789ab?\n")
        self.merge_it(1, "name the commit, ", "--job", "7")
        self.write(self.temp, "blocked", f"7 closed merge it at {self.git('rev-parse', 'feat')[:12]}?\n")
        self.merge_it(0, "with the user's go in job #7", "--job", "7")

    def test_what_only_looks_like_it_needs_no_go(self):
        os.makedirs(os.path.join(self.repo, "docs/billing"))
        self.commit("harmless", **{"docs/billing/a": "1", "one.cfg.md": "1", "secrets": "a file", "CLAUDE.md": "1", "Makefile": "check:",
                                 "lint.config.ts": "{}"})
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

    def test_a_merge_that_carries_a_change_into_a_guarded_place(self):
        """Codex round 1 of plan 0047: develop moved the file there, and the branch changed it where it was."""
        text = "long enough to count as the same file when it moves\n" * 9
        self.git("switch", "-q", "develop")
        self.commit("a file", **{"a.py": text})
        self.git("switch", "-q", "feat")
        self.merge("develop")
        self.commit("changed", **{"a.py": text + "more\n"})
        self.git("switch", "-q", "develop")
        os.makedirs(os.path.join(self.repo, "billing"))
        self.git("mv", "a.py", "billing/a.py")
        self.commit("moved")
        self.git("switch", "-q", "feat")
        self.ready()
        self.merge_it(1, "it changes billing/a.py")

    def test_a_job_filed_while_verify_runs(self):
        self.opt_in({"verify": ["sh", "-c", 'echo "80 open a question" > "$STATE/blocked"'], "ask": []})
        self.ready()
        self.merge_it(1, "waits for #80")

    def test_a_branch_that_moves_while_verify_runs(self):
        self.opt_in({"verify": ["sh", "-c", 'cd "$REPO" && git push -q -f origin feat~1:feat'], "ask": []})
        self.env["REPO"] = self.repo
        self.ready()
        self.merge_it(1, "feat is")

    def test_no_hook_of_the_branch_runs_before_the_review_is_finished(self):
        self.git("config", "core.hooksPath", ".githooks")
        os.makedirs(os.path.join(self.repo, ".githooks"))
        for name in ("pre-merge-commit", "post-merge", "post-checkout", "commit-msg"):
            self.write(os.path.join(self.repo, ".githooks"), name, f"#!/bin/sh\ntouch {self.temp}/ran\n")
            os.chmod(os.path.join(self.repo, ".githooks", name), 0o700)
            self.git("add", os.path.join(".githooks", name))
        self.git("commit", "-q", "--no-verify", "-m", "hooks")
        self.push()
        self.git("switch", "-q", "develop")
        if os.path.exists(os.path.join(self.temp, "ran")):
            os.remove(os.path.join(self.temp, "ran"))
        self.merge_it(1, "it changes .githooks/")
        self.assertFalse(os.path.exists(os.path.join(self.temp, "ran")))

    def test_a_checkout_that_leaves_develop_at_the_last_moment(self):
        late = f"git -C {self.repo} switch -q --detach develop"
        self.opt_in({"verify": ["sh", "-c", f"echo '{late}' > \"$STATE/late\""], "ask": []})
        self.ready()
        self.merge_it(1, "is no longer on develop")

    def test_ci_takes_the_users_go_only_where_develop_is_the_default_branch(self):
        os.makedirs(os.path.join(self.repo, ".github/workflows"))
        self.commit("ci", **{".github/workflows/nightly.yml": "on: schedule"})
        self.ready()
        self.write(self.temp, "default", "develop\n")
        self.merge_it(1, "it takes the user's go: it changes .github/workflows/nightly.yml")
        self.write(self.temp, "default", "main\n")
        self.merge_it(0, "pushed develop")

    def test_a_workflow_that_a_push_starts_takes_the_users_go(self):
        """It runs from develop's own file, so merge.py's push would start it, whatever the default branch is."""
        path = ".github/workflows/a b.yml"
        for text, asks in (("on:\n  push:\n    branches: [develop]\n", True), ("on: push\n", True), ("on: [pull_request, push]\n", True),
                           ("'on':\r\n  - push\r\n", True), ("on:\n  [\n    release, push\n  ]\n", True), ('"on": {"push": {}}\n', True),
                           ("name: x\non:\n- release\n- push # now\n", True), ("on:\n  {release: {},\n   push: {}}\njobs: {}\n", True),
                           ("on: release # not on push\njobs:\n  push:\n    steps: []\n", False),
                           ("on:\n  release:\n    types: [push-it]\n# push\njobs: {}\n", False),
                           ("on: pull_request\njobs:\n  a:\n    steps:\n      - run: git push\n      - push-it: 1\n", False)):
            with self.subTest(text):
                self.git("switch", "-q", "-C", "feat", "develop")
                os.makedirs(os.path.join(self.repo, ".github/workflows"), exist_ok=True)
                self.commit("ci", **{path: text, "work.txt": "3"})
                self.git("push", "-q", "-f", "origin", "develop", "feat")
                self.merge_it(1, f"it changes {path}" if asks else "the review is not finished")
        self.git("switch", "-q", "-C", "feat", "develop")
        os.makedirs(os.path.join(self.repo, ".github/workflows"), exist_ok=True)
        self.commit("no workflow", **{".github/workflows/notes.md": "on: push\n"})
        self.git("push", "-q", "-f", "origin", "develop", "feat")
        self.merge_it(1, "the review is not finished")
        self.git("switch", "-q", "develop")
        os.makedirs(os.path.join(self.repo, ".github/workflows"), exist_ok=True)
        self.commit("a deploy", **{path: "on: push\n"})
        self.git("switch", "-q", "-C", "feat", "develop")
        self.commit("not touched", **{"work.txt": "4"})
        self.git("push", "-q", "-f", "origin", "develop", "feat")
        self.merge_it(1, "the review is not finished")
        self.git("rm", "-q", path)
        self.commit("gone")
        self.git("push", "-q", "-f", "origin", "develop", "feat")
        self.merge_it(1, "the review is not finished")

    def test_another_issue_than_the_branchs_own(self):
        self.ready()
        for holder in ("o/r#79 fix/other", "o/r#79", "o/other#79 feat", "o/r#79 feat\u00a0"):
            self.write(self.temp, "holder", holder + "\n")
            self.merge_it(1, f"feat has to hold the claim on o/r#79; the board says: {holder}")
        self.write(self.temp, "holder", "o/r#79 feat\n")
        self.merge_it(0, "pushed develop")

    def test_only_develop_is_pushed(self):
        """Codex round 8: a git setting can add tags, which can release."""
        self.ready()
        self.git("config", "push.followTags", "true")
        self.git("tag", "-a", "v1", "-m", "not yet", "feat")
        self.merge_it(0, "pushed develop")
        self.assertEqual(self.git("tag", repo=self.origin), "")

    def test_a_push_that_goes_elsewhere(self):
        """Codex round 5: the branch may be published there for the first time."""
        self.ready()
        self.git("remote", "set-url", "--push", "origin", os.path.join(self.temp, "public.git"))
        self.merge_it(1, "origin pushes to")
        self.git("remote", "set-url", "--push", "origin", self.origin)
        self.git("remote", "set-url", "--add", "--push", "origin", os.path.join(self.temp, "public.git"))
        self.merge_it(1, "origin pushes to")

    def test_an_open_job_holds_it(self):
        self.ready()
        self.write(self.temp, "blocked", "7 closed done\n80 open which of two?\n")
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

    def test_a_commit_made_right_after_is_not_pushed(self):
        self.ready()
        hook = os.path.join(self.repo, ".git", "hooks")
        os.makedirs(hook, exist_ok=True)
        self.write(hook, "post-merge", "#!/bin/sh\ngit commit -q --allow-empty -m 'not tested'\n")
        os.chmod(os.path.join(hook, "post-merge"), 0o700)
        there = self.git("rev-parse", "develop", repo=self.origin)
        self.merge_it(3, "merged here, NOT pushed: develop has moved on")
        self.assertEqual(self.git("rev-parse", "develop", repo=self.origin), there)

    def test_a_push_that_fails_is_said(self):
        self.ready()
        self.write(os.path.join(self.origin, "hooks"), "pre-receive", "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(self.origin, "hooks", "pre-receive"), 0o700)
        self.merge_it(3, "merged here, NOT pushed")


