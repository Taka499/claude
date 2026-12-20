# Plan: the codex-review canary on Windows

Issue #102, found while working on #100 (plan 0052). 2026-12-20.

## What was wrong

Step 4 of `codex-review` runs `touch` under `codex sandbox` and expects two refusals. `touch` is not a Windows program,
so the CLI could not start it (`CreateProcessAsUserW failed: 2`). Every review on Windows then printed
`SANDBOX NOT SHOWN`, was recorded as `--not-held`, and counted for no merge.

## Change

Under Git Bash the block writes `canary.ps1` into the snapshot and runs that instead. It tries the same two writes and
prints `Operation not permitted` only for `UnauthorizedAccessException`: the text Windows gives is in the display
language, and any other failure is no evidence of a refusal. What has to hold is unchanged: the header, two refusals,
no file. macOS and Linux still run `touch`.

## Verification

- The block as it stands in SKILL.md, against a real review's snapshot, codex-cli 0.156.1 on Windows 11: the old one
  prints `SANDBOX NOT SHOWN`, the new one `SANDBOX HELD`. With `workspace-write` in its place both files appear, and it
  prints `SANDBOX NOT SHOWN`.
- `test_skill_steps.Canary` runs the block on its own, with stand-ins for `codex`, and for `uname` and `cygpath` on the
  Windows path. In WSL it passes, and fails with the file check, the refusal count or the Windows branch taken out.
- The rest of the `codex-review` suite fails the same tests in WSL as on `master` (git 2.43, too old for
  `clone --revision`). Not run on a Mac.
