"""Tests for the shell blocks of SKILL.md that verdict.py relies on: step 2's snapshot with its pinned base, and step
4's final stamp. Each block is read out of SKILL.md itself, so these tests check the text a session copies.
Run: python3 -m unittest discover -s skills/codex-review"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")


def block(marker: str) -> str:
    """The one ```bash block of SKILL.md that holds marker."""
    with open(os.path.join(HERE, "SKILL.md")) as handle:
        found = [b for b in re.findall(r"^```bash\n(.*?)^```$", handle.read(), re.S | re.M) if marker in b]
    assert len(found) == 1, f"expected one block with {marker!r} in SKILL.md, found {len(found)}"
    return found[0]


class Case(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = os.path.realpath(temp.name)

    def shell(self, script: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/zsh" if os.path.exists("/bin/zsh") else "bash", "-c", script],
                              env=dict(ENV, **env), capture_output=True, text=True, timeout=60)


class PinnedBase(Case):

    def test_step_2_pins_the_base_and_record_accepts_it(self):
        repo = os.path.join(self.temp, "repo")

        def git(*args: str) -> str:
            return subprocess.run(["git", "-C", repo, *args], env=ENV, capture_output=True, text=True,
                                  check=True).stdout.strip()

        subprocess.run(["git", "init", "-q", "-b", "develop", repo], env=ENV, check=True)
        git("commit", "-q", "--allow-empty", "-m", "one")
        git("switch", "-q", "-c", "feat")
        git("commit", "-q", "--allow-empty", "-m", "the change")
        git("switch", "-q", "develop")
        git("commit", "-q", "--allow-empty", "-m", "develop moved, so feat's history lacks the base")
        base = git("rev-parse", "develop")
        git("switch", "-q", "feat")
        script = block('git clone -q --revision').replace("<repository>", repo).replace("<base>", "develop")
        result = self.shell(script + '\necho "$snapshot" > "$TMPDIR/where"', TMPDIR=self.temp)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.temp, "where")) as handle:
            snapshot = handle.read().strip()
        for name, text in (("prompt.txt", f"Run `git diff {base}...HEAD` to see it"), ("review.txt", "log"),
                           ("last.txt", '{"earlier": [], "findings": [], "verdict": "LGTM"}'), ("held.txt", "yes")):
            with open(os.path.join(snapshot, name), "w") as handle:
                handle.write(text)
        for step in (("record", "--snapshot", snapshot), ("check", "--base", "develop")):
            result = subprocess.run([sys.executable, "-I", os.path.join(HERE, "verdict.py"), "--repo", repo, *step],
                                    env=ENV, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


class FinalStamp(Case):
    BEFORE = "refs/heads/feat aaa\nrefs/heads/other bbb\n"

    def stamp(self, after: str | None = BEFORE, sandbox: str | None = "yes", explained: str | None = "") -> str:
        files = {"refs-before.txt": self.BEFORE, "refs-after.txt": after, "sandbox.txt": sandbox,
                 "refs-explained.txt": explained}
        snapshot = tempfile.mkdtemp(dir=self.temp)
        for name, text in files.items():
            if text is not None:
                with open(os.path.join(snapshot, name), "w") as handle:
                    handle.write(text)
        self.shell(block('> "$snapshot/refs.diff"'), snapshot=snapshot)
        with open(os.path.join(snapshot, "held.txt")) as handle:
            return handle.read().strip()

    def test_unmoved_refs_and_a_held_sandbox(self):
        self.assertEqual(self.stamp(), "yes")

    def test_a_sandbox_not_shown_to_hold(self):
        self.assertEqual(self.stamp(sandbox="no"), "no")
        self.assertEqual(self.stamp(sandbox=None), "no")

    def test_a_moved_ref_must_be_named(self):
        """Codex round 4, F16: a ref moved during the run, and the stamp said yes."""
        moved = self.BEFORE.replace("bbb", "ccc")
        self.assertEqual(self.stamp(moved), "no")
        self.assertEqual(self.stamp(moved, explained="refs/heads/oth\n"), "no")
        self.assertEqual(self.stamp(moved, explained="refs/heads/other\n"), "yes")
        both = moved.replace("aaa", "ddd")
        self.assertEqual(self.stamp(both, explained="refs/heads/other\n"), "no")
        self.assertEqual(self.stamp(self.BEFORE + "refs/heads/new eee\n"), "no")
        self.assertEqual(self.stamp("refs/heads/feat aaa\n"), "no")

    def test_a_step_that_did_not_finish(self):
        self.assertEqual(self.stamp(after=None), "no")
        self.assertEqual(self.stamp(explained=None), "no")


if __name__ == "__main__":
    unittest.main()
