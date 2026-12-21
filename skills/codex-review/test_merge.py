"""Tests for merge.py, the merge into develop with no go from the user. Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import test_verdict
from test_verdict import ENV, HERE, LGTM, P1, finding, message

# GitHub: the pull request's branch and develop are those of $ORIGIN, the rest is $STATE/pull.json; "late" runs before a merge.
GH = """#!/usr/bin/env python3
import json, os, subprocess, sys
state, origin, args = os.environ["STATE"], os.environ["ORIGIN"], sys.argv[1:]
path = os.path.join(state, "pull.json")
pull = json.load(open(path))

def git(*words):
    return subprocess.run(["git", "-C", origin, *words], capture_output=True, text=True, check=True).stdout.strip()

def asked(*words):
    return args[:len(words)] == list(words)

head = git("rev-parse", pull["headRefName"])
if asked("repo", "view", origin):
    print("o/r " + pull["default"])
elif asked("issue", "view"):
    pass
elif asked("pr", "view", "5", "--repo", origin):
    if os.path.exists(os.path.join(state, "down")):
        sys.exit("no network")
    print(json.dumps({"headRefOid": head, **pull}))
elif asked("api", "--method", "PUT", "repos/o/r/pulls/5/merge", "-f", "merge_method=merge", "-f") and args[8:] == ["--jq", ".sha"]:
    if os.path.exists(os.path.join(state, "late")):
        subprocess.run(["sh", os.path.join(state, "late")], check=True)
        head = git("rev-parse", pull["headRefName"])
    if args[7] != f"sha={head}" or pull.get("rules"):
        sys.exit(pull.get("rules", "Head branch was modified"))
    lands = os.environ.get("LANDS", "develop")
    base = git("rev-parse", "develop")
    made = git("-c", "user.name=GitHub", "-c", "user.email=g@h", "commit-tree", git("merge-tree", "--write-tree", base, head),
               "-p", base, "-p", head, "-m", "Merge pull request #5")
    git("update-ref", f"refs/heads/{lands}", made)
    json.dump({**pull, "state": "MERGED"}, open(path, "w"))
    if os.path.exists(os.path.join(state, "cut")):
        sys.exit("connection lost")
    print(made)
elif asked("api", "--paginate", "repos/o/r/issues/79/dependencies/blocked_by", "--jq"):
    run = subprocess.run(["jq", "-r", args[4]], stdin=open(os.path.join(state, "blocked.json")), check=True)
else:
    sys.exit(f"not expected: {args}")
"""
ISSUE = "https://github.com/o/r/issues/79"


class Merging(test_verdict.Case):

    def setUp(self):
        super().setUp()
        shutil.copy(os.path.join(HERE, "merge.py"), os.path.dirname(self.tool))
        self.write(os.path.join(self.temp, "skills", "bin"), "gh", GH)
        self.env["STATE"] = self.temp
        self.write(self.temp, "holder", "o/r#79 feat\n")
        self.blocked()
        self.pull()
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

    def pull(self, **said: object) -> None:
        self.write(self.temp, "pull.json", json.dumps({
            "default": "develop", "state": "OPEN", "isDraft": False, "isCrossRepository": False, "baseRefName": "develop",
            "headRefName": "feat", "closingIssuesReferences": [{"url": ISSUE}], **said}))

    def blocked(self, *issues: tuple[int, str, str]) -> None:
        self.write(self.temp, "blocked.json", json.dumps([dict(zip(("number", "state", "title"), issue)) for issue in issues]))

    def there(self, *revs: str) -> list[str]:
        return self.git("rev-parse", *revs, repo=self.origin).split()

    def merge_it(self, code: int, text: str, *more: str, moved: list[str] | None = None) -> str:
        here, there = self.git("rev-parse", "develop"), self.there("develop")
        run = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(self.tool), "merge.py"), "--repo", self.repo,
                              "--pr", "5", *more], env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertIn(text, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        if code == 1:
            self.assertEqual(self.there("develop"), moved or there)
        self.assertEqual(self.git("rev-parse", "develop"), here)
        return run.stdout

    def ready(self) -> None:
        self.review(LGTM)
        self.push()

    def test_a_finished_review_merges(self):
        self.ready()
        base, rev = self.there("develop", "feat")
        self.merge_it(0, "would merge pull request #5", "--dry-run")
        self.assertEqual(self.there("develop"), [base])
        self.assertIn("nothing left to fix", self.merge_it(0, "merged pull request #5: "))
        self.assertEqual(self.there("develop^1", "develop^2"), [base, rev])

    def test_the_checkout_here_does_not_matter(self):
        """develop may be behind, and work may lie about: nothing is merged here."""
        self.ready()
        self.git("branch", "-q", "-f", "develop", "develop~1")
        self.write(self.repo, "work.txt", "someone's own")
        self.merge_it(0, "merged pull request #5")
        with open(os.path.join(self.repo, "work.txt")) as file:
            self.assertEqual(file.read(), "someone's own")

    def test_a_pull_request_that_is_not_for_it(self):
        self.ready()
        other = {"url": "https://github.com/o/other/issues/79"}
        for said, text in (({"isDraft": True}, "is a draft"), ({"state": "MERGED"}, "is merged already"), ({"state": "CLOSED"}, "is closed already"),
                           ({"isCrossRepository": True}, "has to go from a feature branch"), ({"baseRefName": "main"}, "has to go from a feature branch"),
                           ({"default": "main"}, "its default branch"), ({"closingIssuesReferences": []}, "has to close one issue"),
                           ({"closingIssuesReferences": [other]}, "has to close one issue"),
                           ({"closingIssuesReferences": [{"url": ISSUE}, other]}, "has to close one issue")):
            with self.subTest(said):
                self.pull(**said)
                self.merge_it(1, text)

    def test_what_is_not_on_github(self):
        self.ready()
        self.commit("more")
        self.merge_it(1, "pull or push first")

    def test_github_refuses(self):
        self.ready()
        self.pull(rules="a rule of the repository")
        self.merge_it(1, "a rule of the repository")

    def test_a_merge_whose_answer_is_lost(self):
        self.ready()
        self.write(self.temp, "cut", "")
        self.merge_it(3, "perhaps merged, look at pull request #5: MERGED")

    def test_a_merge_that_is_not_in_develop(self):
        """Retargeted in the moment before: GitHub takes no target with the request."""
        self.ready()
        self.git("push", "-q", "origin", "feat:elsewhere")
        self.env["LANDS"] = "elsewhere"
        self.merge_it(3, "not shown to pass: it is not in develop")

    def test_a_protected_branch_is_not_a_feature(self):
        self.ready()
        for name in ("main", "master"):
            self.git("push", "-q", "-f", "origin", f"feat:{name}")
            self.git("branch", "-q", "-f", name, "feat")
            self.pull(headRefName=name)
            self.write(self.temp, "holder", f"o/r#79 {name}\n")
            self.merge_it(1, "has to go from a feature branch")

    def test_develop_is_read_from_github_whatever_is_configured(self):
        self.ready()
        self.git("config", "remote.origin.fetch", "+refs/heads/feat:refs/remotes/origin/feat")
        other = self.elsewhere("develop", **{".agent-merge.json": '{"verify": ["false"], "ask": []}'})
        subprocess.run(other, shell=True, env=ENV, check=True)
        self.merge_it(1, "verify failed on the merged result")

    def test_no_hook_of_the_branch_runs_before_the_review_is_finished(self):
        self.git("config", "core.hooksPath", ".githooks")
        os.makedirs(os.path.join(self.repo, ".githooks"))
        self.write(os.path.join(self.repo, ".githooks"), "post-checkout", f"#!/bin/sh\ntouch {self.temp}/ran\n")
        os.chmod(os.path.join(self.repo, ".githooks", "post-checkout"), 0o700)
        self.git("add", ".githooks/post-checkout")
        self.git("commit", "-q", "-m", "hooks")
        self.push()
        self.merge_it(1, "it changes .githooks/post-checkout")
        self.assertFalse(os.path.exists(os.path.join(self.temp, "ran")))

    def test_no_word_from_github_after_the_merge(self):
        self.ready()
        self.write(self.temp, "late", 'touch "$STATE/down" "$STATE/cut"\n')
        self.merge_it(3, "perhaps merged, look at pull request #5")

    def elsewhere(self, branch: str, **files: str) -> str:
        """A shell command with which another clone pushes a commit to branch."""
        other = os.path.join(self.temp, "other")
        subprocess.run(["git", "clone", "-q", self.origin, other], env=ENV, check=True, capture_output=True)
        self.git("switch", "-q", branch, repo=other)
        for name, text in files.items():
            self.write(other, name, text)
            self.git("add", name, repo=other)
        self.git("commit", "-q", "-m", "elsewhere", repo=other)
        return f"git -C {other} push -q origin {branch}"

    def test_what_moves_while_verify_runs(self):
        self.ready()
        for branch, text in (("develop", "develop or the branch moved while verify ran"), ("feat", "pull or push first")):
            with self.subTest(branch):
                push = self.elsewhere(branch, new="1")
                self.opt_in({"verify": ["sh", "-c", push], "ask": []})
                self.git("push", "-q", "-f", "origin", "develop", "feat")
                self.git("-C", os.path.join(self.temp, "other"), "fetch", "-q")
                self.git("rebase", "-q", f"origin/{branch}", repo=os.path.join(self.temp, "other"))
                self.merge_it(1, text, moved=self.git("rev-parse", "develop", repo=os.path.join(self.temp, "other")).split() if branch == "develop" else None)
                shutil.rmtree(os.path.join(self.temp, "other"))

    def test_the_branch_moves_here_and_there_while_verify_runs(self):
        """Back to a commit that was reviewed too, so that only the comparison can tell."""
        self.commit("more", **{"more.txt": "1"})
        self.opt_in({"verify": ["sh", "-c", 'git -C "$REPO" reset -q --hard feat~1; git -C "$REPO" push -q -f origin feat'], "ask": []})
        self.env["REPO"] = self.repo
        self.review(LGTM)
        rev = self.git("rev-parse", "feat")
        self.git("reset", "-q", "--hard", "feat~1")
        self.review(LGTM)
        self.git("reset", "-q", "--hard", rev)
        self.push()
        self.merge_it(1, "develop or the branch moved while verify ran")

    def test_the_branch_moves_after_the_checks(self):
        self.ready()
        self.write(self.temp, "late", self.elsewhere("feat", new="1"))
        self.merge_it(1, "Head branch was modified")

    def test_develop_moves_after_the_checks(self):
        self.opt_in({"verify": ["sh", "-c", "! test -f broken.txt"], "ask": []})
        self.ready()
        self.write(self.temp, "late", self.elsewhere("develop", **{"fine.txt": "1"}))
        self.merge_it(0, "merged pull request #5")

    def test_develop_moves_after_the_checks_and_breaks_it(self):
        self.opt_in({"verify": ["sh", "-c", "! test -f broken.txt"], "ask": []})
        self.ready()
        self.write(self.temp, "late", self.elsewhere("develop", **{"broken.txt": "1"}))
        self.merge_it(3, "merged, but what GitHub made was not shown to pass: verify failed")

    def test_another_issue_than_the_branchs_own(self):
        self.ready()
        for holder in ("o/r#79 fix/other", "o/r#79", "o/other#79 feat", "o/r#79 feat\u00a0"):
            self.write(self.temp, "holder", holder + "\n")
            self.merge_it(1, f"feat has to hold the claim on o/r#79; the board says: {holder}")

    def test_an_open_job_holds_it(self):
        self.ready()
        self.blocked((7, "closed", "done"), (80, "open", "which of two?"))
        self.merge_it(1, "#79 waits for #80 which of two?")

    def test_a_job_filed_while_verify_runs(self):
        self.opt_in({"verify": ["sh", "-c", """echo '[{"number": 80, "state": "open", "title": "a question"}]' > "$STATE/blocked.json\""""], "ask": []})
        self.ready()
        self.merge_it(1, "waits for #80")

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

    def test_what_takes_the_users_go(self):
        for path in (".claude/settings.json", "app/.env.local", ".mcp.json", ".agent-merge.json", ".husky/pre-commit",
                     "x/secrets/a", "billing/a.py", "one.cfg", ".github/workflows/ci.yml", "git-hooks/x"):
            with self.subTest(path):
                self.git("switch", "-q", "-C", "feat", "develop")
                os.makedirs(os.path.dirname(os.path.join(self.repo, path)), exist_ok=True)
                self.commit("risky", **{path: "{}", "work.txt": "2"})
                self.git("push", "-q", "-f", "origin", "develop", "feat")
                self.merge_it(1, f"it takes the user's go: it changes {path}. Leave pull request #5 to the user")
    def test_what_only_looks_like_it_needs_no_go(self):
        os.makedirs(os.path.join(self.repo, "docs/billing"))
        self.commit("harmless", **{"docs/billing/a": "1", "one.cfg.md": "1", "secrets": "a file", "CLAUDE.md": "1", "Makefile": "check:",
                                 "lint.config.ts": "{}"})
        self.ready()
        self.merge_it(0, "merged pull request #5")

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
