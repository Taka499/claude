"""Runs the shell blocks of SKILL.md in the order a session does, with a stand-in for codex. Each block is read out of
SKILL.md itself, so these tests check the text a session copies.
Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import os
import re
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
  while [ "$1" != touch ]; do shift; done; shift
  for f in "$@"; do echo "touch: $f: Operation not permitted"; done; exit 1
fi
"""


def block(marker: str) -> str:
    """The one ```bash block of SKILL.md that holds marker."""
    with open(os.path.join(HERE, "SKILL.md")) as handle:
        found = [b for b in re.findall(r"^```bash\n(.*?)^```$", handle.read(), re.S | re.M) if marker in b]
    assert len(found) == 1, f"expected one block with {marker!r} in SKILL.md, found {len(found)}"
    return found[0]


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
        snapshot = self.step("git clone -q --revision").strip()
        self.assertIn("began round R1", self.step("begin --snapshot \"$snapshot\" --base", snapshot=snapshot))
        self.intent(snapshot)
        self.step("codex exec --sandbox read-only -c", snapshot=snapshot,
                  ANSWER='{"earlier": [], "findings": [], "verdict": "LGTM"}')
        with open(os.path.join(self.temp, "asked")) as handle:
            self.assertRegex(handle.read(), r"(?s)`git diff --[-a-z= ]+ [0-9a-f]{40}\.\.\.[0-9a-f]{40}`.*INTENT: \"quoted\" \$\(touch")
        self.assertEqual(self.step("sandbox_mode=", snapshot=snapshot).strip(), "SANDBOX HELD")
        self.assertNotIn("refs/", self.step("-cnewer", snapshot=snapshot))
        self.assertIn("recorded round R1", self.step("record --snapshot", snapshot=snapshot))
        self.assertEqual(self.verdict("check", "--base", "develop").returncode, 0)

    def test_the_listing_covers_the_git_directory_of_a_worktree(self):
        """Codex round 8: in a linked worktree .git is a file, so a commit made there left no trace in the listing."""
        self.commit("one")
        main, self.repo = self.repo, os.path.join(self.temp, "linked")
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", "-b", "feat", self.repo], env=self.env, check=True)
        snapshot = self.step("git clone -q --revision").strip()
        self.step("--unrecorded", snapshot=snapshot)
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
        snapshot = self.step("git clone -q --revision").strip()
        self.step("uncommitted.patch", snapshot=snapshot)
        self.assertTrue(os.path.exists(os.path.join(snapshot, "repo", "new.txt")))
        self.assertIn("nothing is registered", self.step("--unrecorded", snapshot=snapshot))
        self.intent(snapshot)
        self.step("codex exec --sandbox read-only -c", snapshot=snapshot, ANSWER="{}")
        self.step("sandbox_mode=", snapshot=snapshot)
        self.step("-cnewer", snapshot=snapshot)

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
                snapshot = self.step("git clone -q --revision").strip()
                self.assertIn("a submodule changed", self.step("uncommitted.patch", code=1, snapshot=snapshot))
            os.makedirs(os.path.join(self.repo, "lib"), exist_ok=True)

    def test_a_repository_with_no_commit_still_gets_its_folder(self):
        out = self.step("git clone -q --revision", code=1).splitlines()
        self.assertTrue(os.path.isdir(out[0]), out)
        self.step("--unrecorded", snapshot=out[0])

    def test_a_lost_snapshot_variable_stops_the_run(self):
        self.step("codex exec --sandbox read-only -c", code=1 if SHELL.endswith("zsh") else 127, ANSWER="{}")
        self.assertFalse(os.path.exists(os.path.join(self.temp, "asked")))


if __name__ == "__main__":
    unittest.main()
