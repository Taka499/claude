# Plan: the harness on native Windows

Issue #100. 2026-12-20. The user asked for the repository to be applied to a Windows 11 machine, then for what that
showed to be fixed here.

## What was wrong

- **Encoding.** The machine's default is cp936. `board.py`, `page_hook.py`, `setup_board.py`, `verdict.py` and `merge.py`
  read `gh` and git output in that default, so one em dash in an issue title raised `UnicodeDecodeError`.
  `python3 -I` ignores `PYTHONUTF8`, and a script that starts another does not pass `-X utf8` on.
- **`install-global.sh`** installed both hooks, then said they were not configured. Git Bash turns `/c/Users/…` into
  `C:/Users/…` in the arguments it gives git, and `configured()` compared the two as text.
- **README** said nothing about what such a machine needs, and asked for `cat`/`head`/`tail` denies that the `Read(…)`
  denies already cover.

## Changes

- Every text call in the five scripts names UTF-8, and each script sets its own standard streams to it when run as a
  program. `skills/task-board/test_encoding.py` checks both, for every script under `skills/`, on any platform.
- `install-global.sh` takes its folder through `cygpath -m` under Git Bash, so it compares the form git stores.
- README § A native Windows machine.

## Left out

- `scratch/` on Windows: its safety rests on folder modes that Git Bash does not store.
- The test suites' own macOS and Linux assumptions.

## Verification

- `test_encoding.py` failed on all five scripts before the change, and passes after it.
- On the Windows machine, with a Python whose default is cp936 and no `-X utf8`: the old `board.py check` stops on this
  repository's own issues, and the new one passes.
- `install-global.sh` in an empty home under Git Bash, git 2.56.1: the old one exits 1 after installing, the new one
  exits 0, both refusals of its probe seen. `--check` on the machine's real setup passes too.
- The suites, run on `master` and on this branch, fail the same tests: on Windows `task-board`, and in WSL (Ubuntu,
  git 2.43) all three. WSL's git is too old for `git clone --revision`, so part of the `codex-review` suite cannot pass
  there. On Windows the `codex-review` suite was not compared, and 40 of the 81 `git-hooks` tests skip themselves, the
  installer's among them. The whole suites were not run on a Mac.
