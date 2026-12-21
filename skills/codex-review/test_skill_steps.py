"""Runs the shell blocks of SKILL.md in the order a session does, with a stand-in for codex. Each block is read out of
SKILL.md itself, so these tests check the text a session copies.
Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = "/bin/zsh" if os.path.exists("/bin/zsh") else "bash"
# `codex exec … -o FILE -` answers with $ANSWER, and `codex sandbox … touch FILE…` refuses, as the real one does.
CODEX = """#!/bin/bash
if [ "$1" = exec ]; then
  cat > "$TMPDIR/asked"
  while [ $# -gt 0 ]; do case "$1" in --output-schema) cp "$2" "$TMPDIR/schema";; -o) out=$2;; esac; shift; done
  printf 'Reading additional input from stdin...\\nOpenAI Codex v0\\n--------\\napproval: never\\nsandbox: read-only\\n--------\\nuser\\n'
  printf '%s' "$ANSWER" > "$out"
else
  while [ $# -gt 0 ] && [ "$1" != touch ] && [ "$1" != -File ]; do shift; done
  if [ "$1" = -File ]; then shift; fi; shift
  [ -z "$CANARY" ] || { for f in "$@"; do eval "$CANARY"; done; exit 0; }
  for f in "$@"; do echo "touch: $f: Operation not permitted"; done; exit 1
fi
"""


def block(marker: str) -> str:
    """The one ```bash block of SKILL.md that holds marker."""
    with open(os.path.join(HERE, "SKILL.md")) as handle:
        found = [b for b in re.findall(r"^```bash\n(.*?)^```$", handle.read(), re.S | re.M) if marker in b]
    assert len(found) == 1, f"expected one block with {marker!r} in SKILL.md, found {len(found)}"
    return found[0]


class Canary(unittest.TestCase):
    """Step 4's block on its own, on this machine and as Git Bash on Windows runs it (issue #102)."""

    def held(self, windows: bool, canary: str = "") -> str:
        with tempfile.TemporaryDirectory() as temp:
            stand_ins = {"codex": CODEX}
            if windows:
                stand_ins.update(uname="#!/bin/sh\necho MINGW64_NT-10.0\n", cygpath='#!/bin/sh\necho "$2"\n')
            for name, text in stand_ins.items():
                with open(os.path.join(temp, name), "w") as handle:
                    handle.write(text)
                os.chmod(handle.name, stat.S_IRWXU)
            snapshot = os.path.join(temp, "snapshot")
            os.makedirs(os.path.join(snapshot, "repo"))
            with open(os.path.join(snapshot, "review.txt"), "w") as handle:
                handle.write("OpenAI Codex v0\n--------\napproval: never\nsandbox: read-only\n--------\nuser\n")
            env = dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"], snapshot=snapshot, CANARY=canary)
            run = subprocess.run([SHELL, "-c", block("canaries=(")], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(os.path.exists(os.path.join(snapshot, "canary.ps1")), windows)
            with open(os.path.join(snapshot, "sandbox.txt")) as handle:
                self.assertEqual(handle.read().strip() == "yes", "SANDBOX HELD" in run.stdout)
            return run.stdout.strip()

    def test_both_writes_refused(self):
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.assertEqual(self.held(windows), "SANDBOX HELD")

    def test_anything_else_is_not_shown(self):
        for windows in (False, True):
            for canary in ('echo x > "$f"', 'echo "$f: cannot start the program"', ":",
                           'echo "$f: Operation not permitted"; echo x > "$f"'):
                with self.subTest(windows=windows, canary=canary):
                    self.assertEqual(self.held(windows, canary), "SANDBOX NOT SHOWN")


class Steps(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = os.path.realpath(temp.name)
        self.repo = os.path.join(self.temp, "project")
        with open(os.path.join(self.temp, "codex"), "w") as handle:
            handle.write(CODEX)
        os.chmod(handle.name, stat.S_IRWXU)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", TMPDIR=self.temp,
                        PATH=self.temp + os.pathsep + os.environ["PATH"],
                        **{f"GIT_{who}_{what}": "t@example.com" for who in ("AUTHOR", "COMMITTER")
                           for what in ("NAME", "EMAIL")})
        subprocess.run(["git", "init", "-q", "-b", "develop", self.repo], env=self.env, check=True)

    def commit(self, text: str) -> None:
        subprocess.run(["git", "-C", self.repo, "commit", "-q", "--allow-empty", "-m", text], env=self.env, check=True)

    def step(self, marker: str, code: int = 0, also: str = "", **env: str) -> str:
        """Run the block that holds marker in a fresh shell, as each Bash call is, with its placeholders filled in."""
        script = block(marker).replace("<repository>", self.repo).replace("<base>", "develop") \
            .replace("~/.claude/skills/codex-review", HERE) + also
        result = subprocess.run([SHELL, "-c", script], env=dict(self.env, **env), capture_output=True, text=True,
                                timeout=60, cwd=self.temp)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout

    def verdict(self, *step: str) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", "-I", os.path.join(HERE, "verdict.py"), "--repo", self.repo, *step],
                              env=self.env, capture_output=True, text=True)

    def intent(self, snapshot: str) -> None:
        with open(os.path.join(snapshot, "intent.txt"), "w") as handle:
            handle.write("INTENT: \"quoted\" $(touch injected)\n")

    def test_a_branch_before_it_merges(self):
        self.commit("one")
        subprocess.run(["git", "-C", self.repo, "switch", "-q", "-c", "feat"], env=self.env, check=True)
        self.commit("the change")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("--base <base>", snapshot=snapshot, code=1)  # no bar yet
        with open(os.path.join(snapshot, "bar.txt"), "w") as handle:
            handle.write("it works")
        self.assertIn("began round R1", self.step("--base <base>", snapshot=snapshot))
        self.intent(snapshot)
        self.step("codex exec --sandbox read-only -c", snapshot=snapshot,
                  ANSWER='{"earlier": [], "findings": [], "verdict": "LGTM"}')
        with open(os.path.join(self.temp, "asked")) as handle:
            self.assertRegex(handle.read(), r"(?s)`git --literal-pathspecs diff --[-a-z= ]+ [0-9a-f]{40} [0-9a-f]{40}`.*INTENT: \"quoted\" \$\(touch")
        self.assertEqual(self.step("sandbox_mode=", snapshot=snapshot).strip(), "SANDBOX HELD")
        self.assertNotIn("refs/", self.step("-cnewer", snapshot=snapshot))
        self.assertIn("recorded round R1", self.step("record --snapshot", snapshot=snapshot))
        self.assertEqual(self.verdict("check", "--base", "develop").returncode, 0)
        self.commit("a fix")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.assertIn("what changed since R1", self.step("--base <base>", snapshot=snapshot))

    def test_the_listing_covers_the_git_directory_of_a_worktree(self):
        """Codex round 8: in a linked worktree .git is a file, so a commit made there left no trace in the listing."""
        self.commit("one")
        main, self.repo = self.repo, os.path.join(self.temp, "linked")
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", "-b", "feat", self.repo], env=self.env, check=True)
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot)
        self.step("--uncommitted", snapshot=snapshot)
        self.commit("written by Codex")
        listed = self.step("-cnewer", snapshot=snapshot).splitlines()
        self.assertIn(os.path.join(main, ".git/refs/heads/feat"), listed)
        self.assertEqual(listed[-1], "LISTED")
        self.repo = os.path.join(self.temp, "gone")
        self.step("-cnewer", snapshot=snapshot, code=128)
        with open(os.path.join(snapshot, "written.txt")) as handle:
            self.assertNotIn("LISTED", handle.read())

    def test_uncommitted_work(self):
        self.commit("one")
        with open(os.path.join(self.repo, "new.txt"), "w") as handle:
            handle.write("untracked\n")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot)
        self.assertTrue(os.path.exists(os.path.join(snapshot, "repo", "new.txt")))
        self.assertIn("nothing is registered", self.step("--uncommitted", snapshot=snapshot))
        self.intent(snapshot)
        self.step("codex exec --sandbox read-only -c", snapshot=snapshot, ANSWER="{}")
        self.step("sandbox_mode=", snapshot=snapshot)
        self.step("-cnewer", snapshot=snapshot)

    def test_uncommitted_work_under_any_diff_setting_and_force_added(self):
        """Codex round 10: diff.noprefix made git apply strip a real folder, and a staged file that .gitignore names
        reached the snapshot where neither git diff HEAD nor git status shows it."""
        with open(os.path.join(self.repo, "edited.txt"), "w") as handle:
            handle.write("1\n2\n3\n4\n5\n")
        subprocess.run(["git", "-C", self.repo, "add", "edited.txt"], env=self.env, check=True)
        self.commit("one")
        with open(os.path.join(self.repo, "edited.txt"), "w") as handle:
            handle.write("1\n2\nthree\n4\n5\n")
        for name in ("sub/a.txt", ".gitignore", "kept.log"):
            os.makedirs(os.path.dirname(os.path.join(self.repo, name)), exist_ok=True)
            with open(os.path.join(self.repo, name), "w") as handle:
                handle.write("*.log\n")
        subprocess.run(["git", "-C", self.repo, "add", "-f", "."], env=self.env, check=True)
        for setting, value in (("diff.noprefix", "true"), ("diff.context", "0"), ("color.ui", "always")):
            subprocess.run(["git", "-C", self.repo, "config", setting, value], env=self.env, check=True)
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot, GIT_DIFF_OPTS="--unified=0")
        shown = subprocess.run(["git", "-C", os.path.join(snapshot, "repo"), "diff", "--name-only", "HEAD"],
                               env=self.env, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(shown, [".gitignore", "edited.txt", "kept.log", "sub/a.txt"])

    def test_a_snapshot_that_differs_from_the_work_stops(self):
        """Codex round 11: git apply can be set to rewrite whitespace. Whatever bends the copy, it is compared."""
        self.commit("one")
        with open(os.path.join(self.repo, "a.txt"), "w") as handle:
            handle.write("ends in a space \n")
        subprocess.run(["git", "-C", self.repo, "add", "a.txt"], env=self.env, check=True)
        with open(os.path.join(self.temp, "settings"), "w") as handle:
            handle.write("[apply]\n\twhitespace = fix\n")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot, GIT_CONFIG_GLOBAL=handle.name)
        with open(os.path.join(snapshot, "repo", "a.txt")) as copy:
            self.assertEqual(copy.read(), "ends in a space \n")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        with open(os.path.join(snapshot, "repo", ".git", "info", "attributes"), "w") as handle:
            handle.write("*.txt text eol=lf ident\n")
        with open(os.path.join(self.repo, "a.txt"), "w") as handle:
            handle.write("$Id: kept as it is $\n")
        self.assertIn("does not hold the same change", self.step("uncommitted.patch", code=1, snapshot=snapshot))

    def test_a_branch_that_moves_while_it_is_copied_stops(self):
        """Codex round 12: the same patch applies to both commits, so comparing patches does not show it."""
        self.commit("one")
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.commit("another session's")
        self.assertIn("the branch moved", self.step("uncommitted.patch", code=1, snapshot=snapshot))

    def test_work_that_changes_while_it_is_copied_stops(self):
        """Codex round 14: a file staged after the patch was made and before the list was is in neither."""
        with open(os.path.join(self.repo, "tracked.txt"), "w") as handle:
            handle.write("x")
        subprocess.run(["git", "-C", self.repo, "add", "tracked.txt"], env=self.env, check=True)
        self.commit("one")
        for name in ("new.txt", "other.txt"):
            with open(os.path.join(self.repo, name), "w") as handle:
                handle.write("x")
        with open(os.path.join(self.temp, "tar"), "w") as handle:
            handle.write(f'#!/bin/bash\n[[ "$*" = *-xf* ]] && eval "$MEANWHILE"\nexec {shutil.which("tar")} "$@"\n')
        os.chmod(handle.name, stat.S_IRWXU)
        for meanwhile in (f"git -C {self.repo} add new.txt", f"touch {self.repo}/late.txt",
                          f"echo saved >> {self.repo}/tracked.txt"):
            with self.subTest(meanwhile):
                snapshot = self.step("git clone -q --no-hardlinks").strip()
                self.assertIn("changed while it was copied",
                              self.step("uncommitted.patch", code=1, snapshot=snapshot, MEANWHILE=meanwhile))
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot, MEANWHILE=f"echo saved >> {self.repo}/other.txt")
        self.step("--uncommitted", snapshot=snapshot, code=1)

    def test_the_steps_work_through_a_symlink_and_list_no_other_review(self):
        """Codex round 10: find does not follow a symlink it is given, and a hard-linking clone touches every object."""
        self.commit("one")
        real, self.repo = self.repo, os.path.join(self.temp, "link")
        os.symlink(real, self.repo)
        snapshot = self.step("git clone -q --no-hardlinks").strip()
        self.step("uncommitted.patch", snapshot=snapshot)
        self.step("--uncommitted", snapshot=snapshot)
        self.step("git clone -q --no-hardlinks")  # another review begins
        with open(os.path.join(real, "new.txt"), "w") as handle:
            handle.write("x")
        listed = self.step("-cnewer", snapshot=snapshot)
        self.assertIn("link/new.txt\n", listed)
        self.assertNotIn("/objects/", listed)

    def test_an_uncommitted_submodule_change_stops(self):
        """Codex round 9: git apply leaves it out of the snapshot without a word."""
        def link(digit: str) -> None:
            subprocess.run(["git", "-C", self.repo, "update-index", "--add", "--cacheinfo", f"160000,{digit * 40},lib"],
                           env=self.env, check=True)
        link("1")
        self.commit("one")
        link("2")
        for state in ("removed", "at its next commit"):
            with self.subTest(state):
                snapshot = self.step("git clone -q --no-hardlinks").strip()
                self.assertIn("a submodule changed", self.step("uncommitted.patch", code=1, snapshot=snapshot))
            os.makedirs(os.path.join(self.repo, "lib"), exist_ok=True)

    def test_a_repository_with_no_commit_still_gets_its_folder(self):
        out = self.step("git clone -q --no-hardlinks", code=1).splitlines()
        self.assertTrue(os.path.isdir(out[0]), out)
        self.step("--uncommitted", snapshot=out[0])

    def test_a_lost_snapshot_variable_stops_the_run(self):
        self.step("codex exec --sandbox read-only -c", code=1 if SHELL.endswith("zsh") else 127, ANSWER="{}")
        self.assertFalse(os.path.exists(os.path.join(self.temp, "asked")))
        for marker in ("--base <base>", "--uncommitted", "record --snapshot"):
            self.step(marker, code=1 if SHELL.endswith("zsh") else 127)


if __name__ == "__main__":
    unittest.main()
