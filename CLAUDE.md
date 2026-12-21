# Global Claude Code Configuration

This is the user-level `~/.claude/CLAUDE.md`, applied to every project on this machine. It carries only cross-project rules; project specifics live in each repository's own `CLAUDE.md`. The file is versioned in the `Taka499/claude` repository and deployed by symlink (per `docs/adr/0001-claude-repo-is-the-live-user-config.md`) — change it there via PR, never by editing a deployed copy in place. When working inside that repository itself, follow its `README.md` § Changing the harness: harness changes use lightweight `plans/` files, not the ExecPlan machinery this file mandates for project work.

> Keywords: **MUST** / **NEVER** = mandatory. **SHOULD** = recommended unless there is a clear reason not to. **MAY** = optional.

## General

- MUST only make changes that were explicitly requested — NEVER autonomously add features, tools, packages, or content. If something additional seems needed, ask first. Inside the requested work, though, a choice that can be undone and has a clear best answer is yours: make it, and say so in your reply. Ask about what only the user knows, and what cannot be undone, costs money or leaves the machine, beyond a pushed branch and its pull request in the user's own repositories (gkms-contest-ai, 2026-12-22: 59 of 69 questions that carried a recommendation were answered as recommended). One exception to asking first: in a project that keeps its tasks on a GitHub board, filing a follow-up you found into its Triage column records work and builds nothing, so it needs no ask. Say in your reply that you filed it. Filing a job for the user there with the `task-board` skill's `ask` (a question, an approval, a capture or a command only the user can run) is itself a way of asking and builds nothing, so it needs no ask either; it goes straight to the board's Needs you column. Starting work on anything not queued still does; the user queues it, or a standing permission of theirs that the project's `CLAUDE.md` states.
- A project's `CLAUDE.md` says where its tasks live: `docs/BACKLOG.md`, or a GitHub board, with a `.task-board.json` at its root. Work a board only through the `task-board` skill. Its board is the record, so keep no second list beside it, and start no branch of work before claiming its issue there, filing one first if the user's ask has none.
  - **A new project gets a board by default,** whatever its owner and visibility. `scaffold-project` sets it up through the skill's `setup_board.py`.
  - **That default holds while Claude Code's sandbox is off** (the `Taka499/claude` repo's `plans/0033-task-board-default.md`). Turning the sandbox back on means revisiting it.
  - **An existing project keeps what its `CLAUDE.md` names.**
- When today's date is needed, MUST run the `date` command — NEVER rely on internal knowledge.
- Scratch files go under `$TMPDIR`, which a SessionStart hook points at this session's own root, `/tmp/cs/<session id>/`.
  - **Create** them with Python's `tempfile` or a template, `mktemp -d "$TMPDIR/name.XXXXXX"`. A bare `mktemp -d` ignores `TMPDIR` on macOS.
  - **Delete** them with `~/.local/libexec/claude-scratch/scratch-rm PATH...`, written with that absolute path, which runs with no prompt. It refuses any argument outside the root. No rule asks before `rm`: auto mode judges it, and outside auto mode it prompts.
  - The `Taka499/claude` repo's `plans/0041-session-scratch-root.md` has the details.

## Git Operations

- Approving a task or plan is standing permission to commit on its feature branch and, when the task needs it, to push that branch to the branch of the same name on `origin` with a plain `git push` (no force, no other refs or tags): do both without asking, and report each commit and push in your reply (short hash and message). Merging the integration branch into your own feature branch, to bring it up to date, is part of that work. Nothing else is standing: NEVER commit on `main`, `master` or `develop`, merge into them, push them, delete a remote branch, rebase, or run any other history-mutating git command without explicit user permission for that operation. Read-only git (`status`, `diff`, `log`, listing branches) MAY run freely; `git branch -f`, `-d`, `-D` and `-m` move or delete refs and are not read-only. A permission rule cannot tell a feature-branch commit from the same command on `develop`, so no permission rule asks before a merge into those three branches: git's own hook (below) refuses every change to them except a merge or creating the branch, and outside auto mode nothing else stops the merge, so ask in chat before running it. (No hook reads the command to ask instead: the one that did ran outside the sandbox from a file every session could write; the `Taka499/claude` repo's `plans/0025-remove-git-gate.md`.)
- **Merging into `develop` without asking, only in a project that opted in** (a `.agent-merge.json` on its `develop`). Every branch there merges through a pull request that closes its issue, and a session may merge one only by running `python3 -I ~/.claude/skills/codex-review/merge.py --repo <repository> --pr <N>`. It checks every condition itself (the review finished, the project's gate green on the merged commit, the branch holding its issue's claim, no open issue blocking it, nothing among the few paths that take the user's go), then has GitHub merge the pull request. When it refuses, fix the cause, or leave the pull request open for the user to merge and say why; NEVER merge another way. Everywhere else, and for `develop` into `main` always, the rule above stands (the `Taka499/claude` repo's `plans/0047-review-sorting-and-merge-rule.md`, `plans/0048-guard-what-cannot-be-undone.md` and `plans/0050-merge-through-pull-requests.md`).
- Commits MUST stay small and focused: commit after each meaningful change (schema done → commit, helper done → commit) once the checks for what changed pass, rather than batching. Frequent small commits that are reported, not silent ones and not giant ones.
- MUST check the current branch before making changes; if it differs from what the task implies, ask which branch to use.
- MUST branch from an up-to-date base: `git fetch` first, every time, then branch from `origin/<base>`, or from the local base once it is checked not to be behind. After a pull request is merged on GitHub, the local base is behind.
- Before merging a feature branch, MUST re-check where the default branch is — other sessions and worktrees move it while you work. If it moved, merge it into the feature branch first, resolve and re-verify there (tests, type-check, build), and only then merge into the default branch, so the default branch never holds a half-resolved state.
- Asking to merge a feature branch into the integration or default branch MUST bring the evidence, because the merge is where the user now reviews: the checks green on the merged result, the `/codex-review` verdict on the branch's whole diff with every finding fixed or answered, and no decision still open. The user should be able to approve without reading the diff.
- Follow Git-flow by default: feature branches, merge commits (no squash), the default branch receives only merges. A repository's own `CLAUDE.md` wins where it differs.
- NEVER use `git add .` or add whole directories — add affected files individually; leave untracked files as they are.
- NEVER delete untracked files.
- NEVER push directly to a default branch; NEVER force-push.
- Every repository has a GitHub remote, under `Taka499` or the `tia-tools` organization, public or private as the user decides when it is created (`scaffold-project` asks). Its `main`, `master` and `develop` change only by merges, with three guards:
  - **Locally, merge-only:** git's own reference-transaction hook from the `Taka499/claude` repo. It refuses every other update of those branches made through git, whatever command or program runs git; creating one (a first commit, `git branch develop <start>`) passes.
    - It is defined once per machine in `~/.gitconfig` by `git-hooks/install-global.sh`, run outside the sandbox, so no repository needs a step of its own.
    - It needs a git that runs config-defined hooks: Homebrew's 2.56 does; Apple's `/usr/bin/git` 2.50 does not, so never write history with it; a `Bash(/usr/bin/git *)` ask rule prompts before it.
    - It acts only in the user's own repositories: any remote whose fetch or push URL is on `github.com` with the owner `Taka499` or `tia-tools` (read from the URL's host and first path segment), or no remote at all. A fork the user owns is protected too, so syncing upstream into it takes a merge. `git-hooks/install-global.sh --check` confirms the configured copy is the current one and enabled, and that a scratch commit on `develop` is refused with the hook's own message.
    - Two things pass it: a `core.hooksPath` or `hook.*` setting given for the command (the user's bypass, never a session's; `Bash(git -c *hooksPath*)` and `Bash(git -c *hook.*)` ask rules prompt for the plain form, but a `GIT_CONFIG_*` variable, a program or a script can set it out of sight), and a process writing ref files directly.
  - **Pushes, from the same branch only:** git's own pre-push hook, installed beside it by the same script. A remote `main`, `master` or `develop` takes only a fast-forward from the local branch of the same name whose new first-parent commits are all merges: no feature branch, tag or commit sent there, no deletion, no rewrite. `git push --no-verify` and a `hook.*` setting given for the command skip it; `core.hooksPath` does not. The deletions `git push --mirror` makes are never shown to it.
  - **On GitHub, no rewriting:** a ruleset blocking deletion and force pushes, applied with `git-hooks/protect-github.sh` when a public repository gets its remote. It keeps the remote record from being rewritten, but it does not make the remote merge-only; the local hook does that. The free plans enforce it on public repositories only.

  A revert of a protected branch therefore goes through a branch and a merge, like any change. Ask to push the integration branch together with each local merge you ask for (one made on GitHub is there already), so the remote stays the record. Only the user bypasses the hooks: the reference-transaction hook with `git -c core.hooksPath=/dev/null …`, the push hook with `git -c hook.protect-push.enabled=false push …`.
- Commit messages MUST use a type prefix (`feat:`, `fix:`, `docs:`, `refactor:`, `chore:`, `ci:`) and SHOULD follow the house pattern `type: summary — key detail` (e.g. `feat: central log lifecycle — launch-time rotation, exclusive session routing`).
- NEVER add coding-agent attribution to commits (no Co-Authored-By, no session trailers, no model IDs).
- Where Claude Code's Bash sandbox is on, read [`docs/claude-code.md`](docs/claude-code.md) § `gh` and git under the sandbox before running `gh`, a git write, or a fetch from a private repository. The user's machine has run with it off since 2026-10-30 (the `Taka499/claude` repo's `plans/0034-sandbox-off.md`): a session whose system prompt describes no Bash sandbox runs `gh` and git directly, with the user's own login.

## Documentation

- Every document MUST be self-sufficient: the reader should never need to hunt for context. Explain concepts inline; when a concept is defined in another checked-in document, reference it precisely (`see docs/PLANS.md § Milestones`), never vaguely ("see the architecture doc").
- MUST verify the actual implementation before writing API or usage documentation — NEVER guess names, parameters, or behavior.
- After changes that alter behavior or commands, MUST check the repo's README/docs and update them in the same change.

## UI Design

- **UI copy:** SHOULD NOT add text the layout already says: subtitles restating a heading, a description under every field, captions announcing what a section shows. Let grouping, order and headings do the explaining. Keep what the layout cannot carry: units, empty and error states, a warning that prevents a misread, and the labels and accessible names assistive technology needs. Applies to app UI, not to pages written to explain (`explainer`).
  - NEVER put on the page the user's request in other words, the reason for a design, or how it works inside. A label SHOULD be a word or two and an error one short line, except where clarity, accessibility or recovering from the error needs more (gkms-tops, 2026-12-19: such texts were sent back).
- **A reference app:** when the user names an app to follow, port from it, as far as its licence allows and with its notice kept: components, behaviour, wording, colours. Look there for a control before designing one of your own, and say in your reply which parts are your own, since those are the ones to look at. If its data and pictures could also come from somewhere else, that is the user's choice: compare the sources before asking, and give what you checked (gkms-tops, 2026-12-19: the parts designed instead of ported, and data taken from another source, were all replaced).
- **A value that something changed:** SHOULD keep the original and put each change behind it, signed and in the colour of its cause, as in `15(+5)(+4)`, rather than show only a highlighted result. The reader then sees how much came from where. What was taken away is struck through, not silently missing.
- **Before calling UI work done,** look at it in a browser: light and dark if it has both, desktop width and 320 px, and with the longest, the shortest and no text in each field a user fills. Tests in a simulated DOM have no layout and miss all of these.
- **An action shows itself:** SHOULD give every action a visible, familiar mark at rest, highlight its whole target on hover and focus where the device has them, and answer with the result itself (a thumbnail of the copied image, not only "copied"). A right-click or other hidden gesture MAY be a second way in, never the only one, and a line of text explaining the gesture is not the fix.
- **A summary is whole without scrolling:** a panel or dashboard that shows key results SHOULD fit them at every window size the app supports, letting the flexible part (a figure) shrink, as long as it stays readable, before the fixed part (its numbers) is cut off. A user who does not notice that a panel scrolls never learns what is below. Long content, such as documents, lists and large tables, scrolls, and SHOULD look as if it does.
- **A result that leaves the app explains itself:** an image of data made to be copied or exported SHOULD carry its own title, labels and units, and the sample size of a statistic, because the interface around it is gone. Not for photographs, icons and the like.
- **Settle a look with rendered options:** SHOULD show two to four mock-ups side by side, made from the user's real data, rather than describe layouts in words. Real data also shows what sample data hides, such as a few extreme values squeezing everything else flat.

## ExecPlans and ADRs (project layer)

Projects persist cross-session knowledge in two layers: **ExecPlans** (immutable narrative logs of how a feature was built — the persistence layer for cross-session development) and **ADRs** (durable cross-plan decisions passing the three-gate test: hard to reverse, surprising without context, a real trade-off), with the project `CLAUDE.md` as an auditable index citing both.

- For complex features or significant refactors, MUST use an ExecPlan as described in the project's `PLANS.md`. If the repository has none, the canonical methodology is [`docs/PLANS.md`](docs/PLANS.md), deployed at `~/.claude/docs/PLANS.md` and readable from any project — MUST read it in full before drafting, rather than improvising a plan format. Before implementing or summarizing an ExecPlan, MUST read the full plan document and confirm understanding by listing its milestones.
- Layouts differ per repo (`docs/` vs `_docs/`; some repos have no ADR dir). MUST discover the project's actual convention before writing; if the scaffold is missing, offer to add it from the `Taka499/project-template` repository rather than inventing a layout (the `scaffold-project` skill does this for a repository that does not exist yet; for an existing one, copy in only the missing files from the same template archive, but not its merge opt-in).
- Decisions crystallised in conversation MUST be captured into their durable home the moment they crystallise (plan Decision Log, ADR, or nowhere if they pass no gate) — chat is ephemeral. The `/grill-me` and `/close-out` skills implement this routing.

## Quality Gates

Let machines enforce what code review used to catch — size, complexity, and type discipline are lint *errors*, not review comments. Per-toolchain configurations live in the stack notes.

- NEVER silence lint or type errors inline (`eslint-disable`, `@ts-ignore`, `@ts-expect-error`, `#[allow]`, `# noqa`) — fix the root cause. A genuinely justified exception goes in the config file as an allowlist entry with its reason and its removal condition ("delete the entry when the reason goes away"); inline suppressions hide the exception inventory and can never be audited.
- Introduce a new strict rule as a warning, drain the existing backlog to zero, then ratchet it to error. NEVER add findings to a warning list nobody reads — a rule is either green-and-enforced or being actively drained.
- Decide gate vs report deliberately. A check with expected false positives (dead-code scans, duplication scans) runs as a non-blocking report; blocking on day one trains reflexive ignore-comments. Promote to a gate only once it is trustworthy.
- Every CI gate SHOULD state, in a comment at the top of its workflow, what it actually guards. A gate whose purpose cannot be written down is either unnecessary or mis-aimed.
- A rule a session must remember to follow (read the clock before writing a time, quote a message rather than paraphrase it) SHOULD be carried by a tool that writes or checks the value, not by more prose. A rule held only in context is lost at compaction and slips under load (gkms-contest-ai, 2026-10-20: progress times typed without reading the clock more than 15 times, 6 of them after a written rule against it).
- Before adding a rule, an approval or a check so that a process failure does not recur, measure what the process already costs: prompts per hour, hours waited on approvals, machine-hours of checking against hours of the work it guards. Prefer the fix that removes a step. Fixing each failure with one more step accretes until the guarding costs more than the work (gkms-contest-ai, 2026-10-20: about 30 job-hours of checking against 1.7 h of evaluation work in three days, and 351 of 438 sessions were automated per-commit reviews, almost all empty).

## Testing

- Design for testability first: extract rules into pure functions in their own files, keep I/O at the call site, and pass dependencies (clock, paths, platform, processes) as arguments. Apply this to EXISTING code too — testability is a property of the codebase to actively restore, not a rule binding only new lines.
- New tests MUST be shown to fail when their target is broken (invert, delete the guard, or revert — watch red — restore).
- Full pattern checklist and doctrine → [`docs/testing.md`](docs/testing.md). Read before writing or refactoring tests.

## Debugging

- MUST diagnose the root cause before attempting fixes — NEVER quick-fix by hardcoding values or papering over symptoms.
- MUST check git history/diffs when investigating regressions.
- NEVER trust an error string as the only evidence; reproduce deterministically where possible.
- When a symptom only shows up in a browser, compare checksums of the data outside the browser before touching the data — a cache can make correct data look stale (see `docs/cloudflare.md` § R2 object storage).
- When trimming a command's output (`grep`, `tail`, `head`), MUST keep every warning and error line whose cause is not already documented — above all for dry runs, previews and deploys. A dry run whose warning was filtered away protects nothing: the one line that mattered is the one the filter dropped. A *named* diagnostic written down as benign MAY be filtered — `failed to store: 100001` on push, per the `Taka499/claude` repo's `plans/0006-sandbox-vs-agent-config-paths.md` § Separately. Suppressing a whole severity is not that: `… | grep "^error"` drops every warning including the ones nobody has classified yet, and it reports the *filter's* status rather than the command's — a failing build matches and exits 0 while a clean one exits 1, so the check is inverted as well as blind. A filter MUST name what it drops, and MUST let the command's own exit status through — redirect to a file and filter *that*, so `$?` is still the command's (`${PIPESTATUS[0]}` is bash-only: zsh leaves `PIPESTATUS` empty and spells it `${pipestatus[1]}`, indexed from 1, so the portable move is not to pipe). Filtering what you have explained is hygiene; filtering what you have not is how a deploy warning dies.

## Skills

Prefer these user-level skills over doing the work by hand:

- **Stress-test a plan or design before building** → suggest the user run `/grill-me` (it runs only when the user invokes it)
- **Start a repository for an idea that has none yet** → `scaffold-project` (copies the `Taka499/project-template` scaffold, inits git, fills the CLAUDE.md overview, proposes the first commit)
- **Close out a completed ExecPlan** → `/close-out` (retrospective, ADR sweep, snapshot sync)
- **Design or restructure a module** → `codebase-design` (deep-module vocabulary; loads automatically when relevant)
- **Port a proven setup from a neighboring local repo** → `/adopt-from-sibling`
- **End-of-task capture of session learnings** → `/harvest-session`
- **Park an idea without building it** → `/backlog` (into the board's Triage where a project keeps its tasks on one)
- **Work a project's tasks on its GitHub board** → `task-board` (what is ready, claim, file follow-ups, close with evidence, through one helper; and a board's setup, by script)
- **Second opinion on a diff before committing** → `/codex-review` (Codex reviews a snapshot, and the repository is checked afterwards, because "read-only" is only a request to it)
- **Explain a concept the user is confused about as a page they can read** → `explainer` (self-contained HTML, built up from zero to their own case, English / 日本語 / 中文 switcher, technical terms kept in English)

## Stack Notes

Distilled cross-project lessons, extracted from real projects. MUST read the relevant note before non-trivial work in that stack; treat entries there as rules unless the project's `CLAUDE.md` overrides them.

- Rust (incl. Windows apps, egui, cargo/test gotchas) → [`docs/rust.md`](docs/rust.md)
- TypeScript / React / web frontends → [`docs/typescript.md`](docs/typescript.md)
- Python (uv, pipelines, testing) → [`docs/python.md`](docs/python.md)
- GitHub Actions (built-in token, schedules, automated PRs) → [`docs/github-actions.md`](docs/github-actions.md)
- Cloudflare (the token that deploys a Worker, R2) → [`docs/cloudflare.md`](docs/cloudflare.md)
- Claude Code itself (code run outside the sandbox, hooks that cannot run, settings in worktrees, permission-rule matching, processes) → [`docs/claude-code.md`](docs/claude-code.md)

## Continuous Learning

When something worth remembering is learned, MUST first choose the right destination:

- **Cross-project rules / workflows** → this file (`CLAUDE.md` in the `Taka499/claude` repo, via PR)
- **Stack-specific lessons** → the matching `docs/*.md` stack note (via PR)
- **Project-scoped rules or facts** → that project's `CLAUDE.md` / ADRs / plan Decision Log
- **Repeatable executable workflows** → a skill in `skills/`
- **Facts about the user or preferences not derivable from code** → file-based memory

A capture that changes shared guidance (a stack note, a rule here) MUST be additive while existing projects still follow the current guidance: add the new approach beside the old one with a criterion for choosing between them, and replace the old one only once nothing depends on it. A projects-wide rewrite through a documentation edit is scope creep, and the projects that followed the old text are left contradicting their own harness. This binds *alternatives*, not *corrections*: where guidance is wrong, unsafe, or contradicted by another rule, propose replacing it in place instead of preserving it beside the new text — confirmed as below, like any other capture — and say in the fix what changed and what a project still on the old text should do.

Shared guidance (this file, a stack note, a skill) MUST NOT cite, as the source of a lesson, file paths, document names or section names inside another project — `docs/plans/EXECPLAN_X.md` § Surprises, `src/foo.ts`, `ADR 0006`. The same text is loaded on every machine using this setup, and on one without that checkout such a pointer cannot be opened, so a session goes looking for it or takes it as a file of the current project. Write the lesson so it stands on its own; name the source project only by its bare name (`(nudge, 2026-09-23)`), keeping any date or tool version that tells a reader how old the claim is; and keep the full evidence in this repository's `plans/` file for the capture, which is history rather than guidance. Not covered: paths inside this repository (`docs/testing.md` § …), public references anyone can open (a URL, or a file in a public `owner/repo`), and instructions that deliberately operate on another repository, such as `scaffold-project` reading the template.

A capture that goes in by a pull request the user merges, or with a branch under the project's own merge rules, needs no question first, not about opening it either: the merge is the confirmation. For any other, such as a memory file, MUST confirm with the user before persisting it. After completing a task, SHOULD review the session for corrections, redirections, or repeated instructions and propose captures — the `/harvest-session` skill runs this ritual on demand.

## Automation Proposals

When the same instruction or pattern is given 2+ times in a session, MUST recognize the repetition and propose automating it (rule here, skill, or script), explain the trade-offs, and let the user decide.
