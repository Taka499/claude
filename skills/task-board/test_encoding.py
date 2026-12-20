"""The skills' scripts read and write UTF-8 whatever the machine's default encoding is (plan 0052, issue #100). On
Windows that default can be cp936 or cp1252, and `python3 -I` ignores PYTHONUTF8, so each call names its encoding.
Tests: python3 -m unittest discover -s skills/task-board
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent
SCRIPTS = sorted(path for path in SKILLS.glob("*/*.py") if not path.name.startswith("test_"))
TEXT_CALLS = ("open", "fdopen", "read_text", "write_text")


def constant(node):
    return node.value if isinstance(node, ast.Constant) else None


def unnamed_encodings(source: str) -> list:
    """The lines of `source` that open a file or run a program as text without naming the encoding."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        given = {keyword.arg: keyword.value for keyword in node.keywords}
        mode = constant(given.get("mode", node.args[1] if len(node.args) > 1 else None)) or ""
        text = constant(given.get("text")) is True or (name in TEXT_CALLS and "b" not in str(mode))
        if text and "encoding" not in given:
            found.append(node.lineno)
    return found


class Utf8(unittest.TestCase):
    def test_every_text_call_names_its_encoding(self):
        self.assertTrue(SCRIPTS)
        for script in SCRIPTS:
            with self.subTest(script=script.name):
                self.assertEqual(unnamed_encodings(script.read_text(encoding="utf-8")), [])

    def test_the_search_sees_each_kind_of_call(self):
        source = ('open(p)\nos.fdopen(h, "w")\np.read_text()\np.write_text(t)\nsubprocess.run(c, text=True)\n'
                  'open(p, "rb")\nsubprocess.run(c)\nopen(p, encoding="utf-8")\nrun(c, text=True, encoding="utf-8")\n')
        self.assertEqual(unnamed_encodings(source), [1, 2, 3, 4, 5])

    def test_the_scripts_print_utf8(self):
        """Each names a bad argument in its usage error; the environment asks for ASCII."""
        for script, arguments in (("task-board/board.py", ["\u2014"]),
                                  ("task-board/setup_board.py", ["o/r", "--\u2014"]),
                                  ("codex-review/verdict.py", ["--repo", ".", "\u2014"]),
                                  ("codex-review/merge.py", ["--repo", ".", "--pr", "\u2014"])):
            with self.subTest(script=script):
                run = subprocess.run([sys.executable, str(SKILLS / script), *arguments], capture_output=True,
                                     env=dict(os.environ, PYTHONIOENCODING="ascii"))
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("\u2014", (run.stdout + run.stderr).decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
