# Plan: a pre-push hook guarding remote main, master and develop

Issue #77; decided in #75 (option A); plan 0044 step 1.

## Goal

Plan 0043 lets an approved task push its feature branch without asking, and replaced the `Bash(git push *)` ask rule with ask and deny rules for the push spellings that reach a protected branch. Codex rounds 1–3 on that plan each found spellings the text rules miss: `git push origin HEAD:develop --quiet`, `git push --tags origin`, `git push -fu origin feat/x`, a bare `git push` whose configured refspec or upstream points at a protected branch. Only git, at push time, sees which local ref goes to which remote ref. The user chose, on 2026-12-09, a pre-push hook: a protected remote branch takes only a fast-forward from the local branch of the same name.

## Rule

For each ref a push would update, where the remote ref is `refs/heads/main`, `master` or `develop` (compared case-insensitively):

- a deletion is refused;
- the local ref must be `refs/heads/<the same name>`; `HEAD` counts as the branch it points at. A feature branch, a tag or a commit named by hash is refused;
- if the remote already holds the branch, its tip must be in the local repository (else: fetch first) and an ancestor of what is pushed. A force push or `+refspec` that rewinds or rewrites is refused;
- creating the branch on the remote from the same local branch passes.

Why the same local branch is enough: the `reference-transaction` hook keeps local `main`, `master` and `develop` merge-only, so what they hold went in by merge. The two hooks together make the remote merge-only too, on this machine.

Scope: the user's own repositories, read as the `reference-transaction` hook reads them (a remote URL on `github.com` with the owner `Taka499` or `tia-tools`), plus a repository whose remotes are all local paths, which the installer's probe and the tests use. Replacement objects, graft files and the commit-graph cache are switched off for the ancestry check, as in the other hook.

## Changes

- `git-hooks/pre-push`: the hook.
- `git-hooks/install-global.sh`: installs it as `~/.config/git/protect-push`, defined in `~/.gitconfig` with the event `pre-push`; `--check` also confirms its copy and event, and probes it by pushing a scratch feature branch to `develop` on a scratch bare remote.
- `git-hooks/test_protection.py`: `PushGuard` (16 cases: allowed and refused forms, owner scope) and two installer checks.
- `CLAUDE.md` § Git Operations: a third guard, two lines. `README.md` § Layout, `git-hooks/`.

## What it does not stop

- `git push --no-verify` skips pre-push hooks, config-defined ones included. Proposed to the user: deny rules `Bash(git push --no-verify*)` and `Bash(git push * --no-verify*)` in `~/.claude/settings.json` (untracked, ADR 0002; a permission change is on the user's list in plan 0044 D2).
- The user's bypass, `git -c core.hooksPath=/dev/null`, already behind the `Bash(git -c *)` ask rule.
- A push from another machine, or from GitHub's web interface; the GitHub ruleset covers deletion and force pushes on public repositories only.

## Verification

- `python3 -m unittest discover -s git-hooks`: 65 tests pass.
- Each guard shown to matter by breaking it: the hook disabled (10 PushGuard tests red), the same-branch check removed (6), the ancestry check removed (2), the deletion check removed (1, by its message), the owner scope removed (1), `HEAD` not resolved (1); in the installer, the push copy left unchecked (1) and the push hook left uninstalled (5).
- After merge, the user runs `git-hooks/install-global.sh` outside any sandbox; it prints `protect-branches and protect-push: active`.
