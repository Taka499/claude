# Plan: new projects start opted in to `merge.py`

Issue #80; plan 0044 decision D3. 2026-12-14. Approved by the user that day, starter check included.

## Design

`Taka499/project-template` ships two more files, so every project `scaffold-project` makes has them from its first commit:

- **`.agent-merge.json`:** `{"verify": ["sh", "tools/verify.sh"], "ask": []}`.
- **`tools/verify.sh`:** prints "no checks yet" and exits 1.

A new project has nothing to test, and `merge.py` needs a gate. One that passes would let everything merge; leaving the
file out would rest on a session remembering to add it. One that fails needs no memory: `merge.py` refuses, naming the
script, until someone writes real checks. Until then the project merges through PRs, as before.

`scaffold-project` keeps `develop` checked out in the project's folder, where `merge.py` needs it, and has the Tasks
section say how the project merges. A project whose `develop` deploys, or whose user wants every merge asked, deletes
`.agent-merge.json`.

## Accepted costs

- A session can write a weak check. The review of that branch is what catches it, and the change can be undone.
- Existing projects are not touched: each opts in through a merge the user approves.

## Still the user's to do

Auto mode has its own rule against merges into `develop` (`autoMode.soft_deny` in `~/.claude/settings.json`). Until it
names `merge.py` as an exception, a session in auto mode may be stopped there.

## Verification

On 2026-12-14, with the template's files as committed, in `merge.py`'s own test repository: a finished branch is refused
with "verify failed on the merged result (exit 1): tools/verify.sh: no checks yet", and merges and is pushed once a real
check replaces the last two lines. The scaffold's git steps were run in a scratch repository with a local remote; its
folder ends on `develop`. The steps on GitHub itself were not run.
