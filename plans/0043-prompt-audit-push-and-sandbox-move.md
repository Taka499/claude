# Plan: prompt-audit fixes — feature-branch push without asking, sandbox rules moved to the stack note

## Goal

A `/claude-api prompt-audit` of this repository, run on 2026-12-04 against Claude Opus 5.5 and later extended to `~/.claude/settings.json` at the user's request, found:

- `skills/adopt-from-sibling/SKILL.md` step 4 pushes a feature branch to watch a CI run, while global `CLAUDE.md` § Git Operations forbade any push without explicit permission.
- About 30 lines of `gh` and git rules that apply only under Claude Code's Bash sandbox sat in `CLAUDE.md`, loaded by every session in every project, while the sandbox has been off since 2026-10-30 (plan 0034).
- `CLAUDE.md` § Skills listed `/grill-me` as a skill to prefer, but its frontmatter sets `disable-model-invocation: true`.
- `docs/PLANS.md` and `commands/execplan.md` carried emphasis written for older models ("to the letter", "NON-NEGOTIABLE", "Be thorough in reading (and re-reading)").
- In `settings.json`, `autoMode.environment` said Taka499/claude has no rulesets, but GitHub lists ruleset 24907980, "protect main, master and develop", active; and `Bash(git pull *)` in `permissions.allow` also allowed `git pull --rebase`, which rewrites the branch.

## Decision

The user chose, on 2026-12-05, to resolve the push conflict by loosening the rule rather than restricting the skill. On 2026-12-07 the user suggested dropping the `Bash(git push *)` ask rule instead of keeping a prompt on every push; this plan does that, and the user approved the `settings.json` edit, applied on 2026-12-09 before this plan's commit.

- **Granted:** approving a task is standing permission to push its feature branch to the branch of the same name on `origin` with a plain `git push` (no force, no other refs or tags), and to report each push.
- **Still needs explicit permission:** pushing `main`, `master` or `develop`, deleting a remote branch, rebasing. Force pushes stay banned (`CLAUDE.md` § Git Operations, "NEVER force-push").
- **Rejected: keep `Bash(git push *)` in `ask`.** Every push would still prompt, so the standing permission would remove only the agent's question in chat.
- **Rejected: a global `pre-push` hook refusing protected destinations.** It would also refuse the user's own approved `develop` pushes after a merge, and needs a design of its own.

## What is lost

- **Outside auto mode,** nothing: `git push` is in no `allow` rule, so it prompts as an unlisted command.
- **In auto mode,** an explicit push to `main`, `master` or `develop` still prompts, through the `ask` rules listed under Changes. What no rule can match by text is left to the classifier: a bare `git push` or a configured push refspec that sends the branch somewhere protected, force given in a bundled flag (`-vf`) or set in a configured refspec, and a mirror remote. It is a model's judgment, not a deterministic check; the local hook still keeps local `main`, `master` and `develop` merge-only, but it guards no push: a configured refspec can send a feature branch's commits to a protected remote branch, and the GitHub ruleset blocks force pushes and deletion (not fast-forwards) on public repositories only.
- **A project whose own `CLAUDE.md` wants every push asked** keeps that by saying so there; the global rule is the default, as for Git-flow.

## Changes

- `CLAUDE.md`: § Git Operations' first bullet grants the push; the two sandbox-only bullets move to `docs/claude-code.md` § `gh` and git under the sandbox, unchanged apart from the phrase naming § Git Operations' first bullet, leaving a pointer; the `/grill-me` line says to suggest it to the user.
- `docs/claude-code.md`: the new section, and its intro line points at it.
- `skills/task-board/SKILL.md`: "Push the branch" no longer says a push asks; its two token references point at the new section.
- `README.md`, `skills/scaffold-project/SKILL.md`, `skills/task-board/board.py`, `git-hooks/protect-github.sh`: references to the moved text point at the new section; `README.md`'s permission bullets describe the new push and pull rules.
- `docs/PLANS.md`, `commands/execplan.md`: plain wording, same requirements. Follow-up: sync `docs/PLANS.md` to `Taka499/project-template`.
- `~/.claude/settings.json` (untracked per ADR 0002), edited before this plan's commit, with the user's approval: `Bash(git push *)` out of `permissions.ask`, replaced there by rules for the explicit forms that reach a protected branch or go beyond one branch: `Bash(git push * main)`, `* master)`, `* develop)`, `*:main)`, `*:master)`, `*:develop)`, `*refs/heads/main*)`, `*refs/heads/master*)`, `*refs/heads/develop*)`, `* --tags*)`, `* --all*)`, `* --delete*)`, `* -d *)` and `* :*)` (all `Bash(git push …)`). An `ask` rule prompts in auto mode too, so these forms prompt deterministically there, and the user can still approve a `develop` push after a merge. `Bash(git pull *)` out of `permissions.allow`. `permissions.deny`, which already held `Bash(git push -f *)` and `Bash(git push --force *)`, gains `Bash(git push --force)`, `Bash(git push -f)`, `Bash(git push --force-with-lease*)`, `Bash(git push * --force*)`, `Bash(git push * -f*)`, `Bash(git push * +*)`, `Bash(git push --mirror*)` and `Bash(git push * --mirror*)`; `Bash(git -C * push*)` was already denied. `autoMode.allow`'s feature-branch entry adds the plain push; `autoMode.soft_deny`'s protected-branch entry names every other push, including a bare `git push` while a protected branch is checked out and force in a bundled flag, and any `git pull` that rebases; `autoMode.environment` states the ruleset.

## Verification

- `jq '.permissions.ask | index("Bash(git push *)")' ~/.claude/settings.json` and the same query on `.permissions.allow` for `"Bash(git pull *)"` print `null`.
- In auto mode, in a scratch repository whose `origin` is a scratch remote: a plain push of a feature branch runs without a prompt; `git push origin HEAD:develop` prompts; `git push --force` and `git push origin feat/x --force` are refused by a `deny` rule (the refusal names the rule, so no divergent remote ref is needed to show it).
- Outside auto mode, `git push` prompts.

## Review

`/codex-review` round 1 (2026-12-07): CHANGES REQUESTED. Accepted: the push grant conflicted with `settings.json` and the README (this plan's settings changes); the grant now names destination, force and tags; five references to the moved text, one of them found outside Codex's list (`README.md:164`); this plan file. Rejected: restoring "thorough reading and re-reading" in `docs/PLANS.md`, a generic booster on the target model; the rewrite still requires reading the source before writing.

`/codex-review` round 2 (2026-12-07): CHANGES REQUESTED. Accepted: an explicit protected-destination push needed a deterministic check in auto mode (the `ask` rules above); force spelled first with no argument and `--mirror` were unmatched; README must describe the pull-rebase and environment entries, and land only after the settings edit; "verbatim" and the text-rule claim were inaccurate. Answered: `git push --force <args>`, `git push -f <args>` and `git -C <repo> push` were already denied in the settings Codex could not see; bundled flags and configured refspecs stay with the classifier, as recorded under What is lost.

## Open

- `autoMode.environment` in `settings.json` names Taka499/claude as the only trusted repository and `origin`, although the file applies to every project and `CLAUDE.md` § Git Operations puts every repository under `Taka499` or `tia-tools`. In other projects the classifier may treat their own `origin` as untrusted. Widening it widens a trust boundary, so it is left to the user.

## Merged with master (2026-12-14)

The branch waited on one decision: what protects the remote `main`, `master` and `develop` once a feature-branch push no
longer asks. The `pre-push` hook of plan 0045 (#77) is that protection: on those branches it accepts only a fast-forward
from the local branch of the same name whose new commits are merges, however the push was spelled. So "it guards no push"
under What is lost no longer holds.

Plan 0048 has since shortened the permission lists. The rules under Changes for a push to `develop`, and some spellings of
a forced push, are gone or merged into others; `README.md` describes the lists as they are now.

Codex reviewed the whole merged branch (R10 in the record, on `29ba4ea`). **Fixed:** the pointer in `CLAUDE.md` to the
sandbox rules names private fetches too; `CLAUDE.md`, `README.md` and the `task-board` skill say that `merge.py` pushes
`develop` and, once it has (exit 0), may be followed by `done`; the skill's PR step no longer fixes `develop` as the base, which is wrong in this
repository. **Rejected:** that the push permission removes an approval, which is this plan's decision.
