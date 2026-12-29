# Plan: three lessons on scratch repositories, Bash stdin and unpickling in workers

Issue #113. gkms-contest-ai collected five proposed lessons in its issue #13 (2026-11-02). Each was checked again on 2026-12-29, and the user chose three ("#13 C: 1, 3 and 5").

## Changes

- `docs/testing.md`: a new § Tests that run git, on the branch name of a scratch repository.
- `docs/claude-code.md`: a new § Stdin in the Bash tool.
- `docs/python.md` § Process pools and the spawn start method: a paragraph on modules loaded by path.

## Evidence (2026-12-29, macOS)

- **Scratch repository:** `git init -b develop` with no remote; the first commit exited 0, the second 128 with the hook's message. The proposal said that no commit is possible; the entry corrects that.
- **Stdin, Claude Code 2.1.358:** in a plain command `isatty()` was false and stdin a character device. In a command with a heredoc, a later program's stdin was a socket, and `select` found nothing to read and no end of file in 3 s.
- **Unpickling, Python 3.13.7, spawn:** with the module loaded under the main guard, `ProcessPoolExecutor(1)` raised `BrokenProcessPool`, and `Pool(1)` gave no answer in 6 s after its worker died once with `ModuleNotFoundError`. Loaded at the top level, the executor's worker returned the result; loaded in the pool's `initializer`, both `Pool` and the executor did.

## Not taken

- **A table committed with only its header needs a test that ties it to its writer:** it happened once, and is too narrow for a shared note.
- **Broken numpy entries in the shared uv cache:** that cache belonged to the sandboxed setup (`plans/0034-sandbox-off.md`). The cache in use now has six numpy entries, all complete.

## Verification

- `git diff origin/master...HEAD` shows the three entries and this file only.
- A Codex review of the branch.
