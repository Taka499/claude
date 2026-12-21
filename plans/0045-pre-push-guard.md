# Plan: a pre-push hook guarding remote main, master and develop

Issue #77; decided in #75 (option A); plan 0044 step 1.

## Goal

Plan 0043 lets an approved task push its feature branch without asking, and replaced the `Bash(git push *)` ask rule with ask and deny rules for the push spellings that reach a protected branch. Codex rounds 1–3 on that plan each found spellings the text rules miss: `git push origin HEAD:develop --quiet`, `git push --tags origin`, `git push -fu origin feat/x`, a bare `git push` whose configured refspec or upstream points at a protected branch. Only git, at push time, sees which local ref goes to which remote ref. The user chose, on 2026-12-09, a pre-push hook: a protected remote branch takes only a fast-forward from the local branch of the same name.

## Rule

For each ref a push would update, where the remote ref is `refs/heads/main`, `master` or `develop` (compared case-insensitively):

- a deletion is refused;
- the local ref must be `refs/heads/<the same name>`; `HEAD` counts as the branch it points at (git reports `@` as `HEAD`). A feature branch, a tag or a commit named by hash is refused;
- the object pushed must be that local branch's tip: a newline in a `:/<message search>` source could otherwise forge a line naming `refs/heads/develop`;
- if the remote already holds the branch, its tip must be in the local repository (else: fetch first) and an ancestor of what is pushed; the old tip must stay on the first-parent line, and every new first-parent commit must be a merge, the rule the `reference-transaction` hook applies locally. Checked here rather than trusted to that hook, which a git that ignores config-defined hooks (Apple's 2.50) or the bypass skips;
- creating the branch on the remote from the same local branch passes.

Also refused: any push to a remote configured as a mirror (`remote.<name>.mirror`), because a mirror deletes remote branches missing locally and git leaves those deletions out of the hook's input; and a line from git the hook cannot read. Lines are read from the right, since the local ref is the source as spelled and may hold spaces (`feat^{/work on}:develop`).

Scope: the user's own repositories, read as the `reference-transaction` hook reads them (a URL on `github.com` with the owner `Taka499` or `tia-tools`), with the push's destination URL counted beside the remotes. A local path is read as git on macOS reads one (`file://`, or no scheme and no colon or a slash before the first colon; a drive letter is host `C`), and only a network URL can name a GitHub owner. A repository whose remotes and destination are all local paths counts as the user's too; the installer's probe and the tests use one. Replacement objects, graft files and the commit-graph cache are switched off for the ancestry checks, as in the other hook.

## Changes

- `git-hooks/pre-push`: the hook.
- `git-hooks/install-global.sh`: installs it as `~/.config/git/protect-push`, defined in `~/.gitconfig` with the event `pre-push`; `--check` also confirms its copy and event, and probes it: a seed push of `develop` to a scratch bare remote (push signing off, its error printed if it fails), a feature commit that must exist, then `feature:develop` refused with this hook's own message.
- `git-hooks/test_protection.py`: `PushGuard` (30 cases) and two more installer tests.
- `CLAUDE.md` § Git Operations: a third guard. `README.md` § Layout, `git-hooks/`.

## What it does not stop

- `git push --no-verify`, which skips pre-push hooks, config-defined ones included. Applied on 2026-12-12 with the user's go (a permission change, plan 0044 D2): deny rules `Bash(git push --no-verify*)` and `Bash(git push * --no-verify*)` in `~/.claude/settings.json` (untracked, ADR 0002). A text rule, so a spelling it does not match still gets through.
- `git push --mirror` on the command line: the hook cannot see the flag or the deletions. Plan 0043's deny rules name it; the GitHub ruleset blocks deletion on public repositories.
- A `hook.protect-push.*` setting given for one command (`hook.protect-push.enabled=false`), behind the `Bash(git -c *)` ask rule. `core.hooksPath=/dev/null` does not skip a config-defined pre-push hook on git 2.56.1 (Codex, rounds 1 and 2, by a read-only check; not re-measured here, since a bypass probe was refused by the auto-mode classifier).
- A symbolic ref or filesystem alias on the receiving side (`refs/heads/alias` → `develop`; `maſter` on a case-insensitive disk): the hook sees only the name pushed to. On GitHub neither reaches `develop`: a push creates no symbolic ref, and refs are case-sensitive names, not files.
- An SSH host alias standing for `github.com`, which neither hook recognises as the user's.
- A push from another machine, or GitHub's web interface.

## Review

`/codex-review` round 1 (2026-12-12): CHANGES REQUESTED. The `security-guidance` plugin's review of the first commit, the same day, raised three.

- **Accepted and fixed:** the right-to-left read and refusing unreadable lines (plugin); the destination in the owner scope (plugin and Codex); the merge check at push time instead of trusting local `develop` (plugin); zero object names of 40 or 64 characters, for SHA-256 repositories; bare relative paths as local; a mirror remote refused; the installer probe's seed push with signing off and its error kept, its feature commit checked, and its refusal matched on this hook's exact message; tests for `remote.<name>.push`, `@`, the fetch-first reason, the old tip as a second parent; docs naming what gets past the hook.
- **Answered, not changed:** `--mirror` on the command line and receiver-side symbolic refs cannot be seen from a pre-push hook (listed above); `git remote -v` printing only some URLs is the reading the `reference-transaction` hook already uses, kept the same for both; `--check` cannot rule out another program printing this hook's exact message, as with the existing hook, whose copy and command it does check.

`security-guidance` review of the round-1 fix: a newline in a `:/` source can forge a line naming `develop`. Accepted: the pushed object must be the local branch's tip.

`/codex-review` round 2 (2026-12-12): CHANGES REQUESTED; round-1 fixes confirmed. Accepted: local paths classified as git reads them, with no owner read from a local path; the probe clears inherited push options and reports a setup failure as such; tests for a bare relative destination and the path forms; docs on the mirror gap, object-name widths and `core.hooksPath`. Answered: filesystem aliases on the receiver (above); the probe's matching of another program's exact message (round 1).

`/codex-review` round 3 (2026-12-12): CHANGES REQUESTED. Accepted: `git remote -v` rows annotated `[blob:none]` (partial clones) parsed, rows without a URL dropped; the local tip read with `show-ref --verify`, an exact ref, unpeeled; drive letters not local on macOS; the installer's probe status captured so `set -e` cannot end the script before its report and cleanup; the bypass sentence in `CLAUDE.md`. Tried and reverted: `symbolic-ref --no-recurse` for `HEAD`, since a `HEAD` → `develop` → feature chain is refused either way (test kept).

## Verification

- `python3 -m unittest discover -s git-hooks`: 81 tests pass.
- Each guard shown to matter by breaking it and watching its test fail: the hook disabled, the same-branch check, the ancestry check, the first-parent check, the merge-only check, the deletion check (by its message), `HEAD` resolution, the right-to-left read, the unreadable-line refusal, the destination in scope, the owner scope, bare relative paths, the mirror refusal, 64-zero object names, the local-tip check, the local-path classifier and owners read only from network URLs, the partial-clone row, drive letters; in the installer, the push copy unchecked, the push hook uninstalled, the probe's status under `set -e`.
- After merge, the user runs `git-hooks/install-global.sh` outside any sandbox; it prints `protect-branches and protect-push: active`.
