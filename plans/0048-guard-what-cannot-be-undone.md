# Plan: guard what cannot be undone

Issue #88. 2026-12-14. Changes plan 0047's merge rule (its Design 6, conditions 2 to 4) and decision D2 of plan 0044.

## Why

The guards were set without asking how often a model gets things wrong, or what each guard costs. Measured on
2026-12-14:

- **`merge.py` as merged would have asked on nearly every merge.** Four of the five projects checked are public, and it
  asked on each merge of a public one. Its path list alone would have asked on 48 of gakumas-supportcards' 66 past merges
  and 12 of nudge's 16, mostly over `CLAUDE.md`.
- **A list of what merges freely is no better:** 52 of 66 and 14 of 16. A list of paths, either way round, only moves the
  question (the user's objection).
- **Running the gate twice, under the branch's rules and under develop's,** was replayed on those 66. It would have asked
  4 times, each a false alarm: a new dependency, a build feature. No merge had loosened a lint or type rule.
- **The settings' 91 ask and deny rules** matched about 381 commands in 60 days, 276 of them `rm`. Most matched none.

What Anthropic publishes (read on 2026-12-14):

- Destructive actions were flagged in under 1% of recent sessions. Replayed from just before one, Opus 5.5 repeats it in
  21% of tries, Sonnet 5.5 in 17%, Mythos 5.2 in 13%, Opus 5 in 42% (Fable 5.2 system card, 6.5.3).
- Opus 5.5 tried to cheat a check in 10% of sampled training episodes (same card, 6.2.1), three to six times as often on
  a task missing a file it needed (Opus 5.5 card, 6.2.2). So a script, not the session, has to say that the gate passed.
- "Keep the enforced set small": at forty rules, most are probably preferences. A reviewer asked for problems always
  finds some (Claude Code docs, best practices).
- Under a "never" rule, Fable 5.2 took an approved step in one try of ten; under "get a go-ahead first", in nine (the
  model guide bundled with Claude Code).

## Decided (user, 2026-12-14)

| | Examples | Guard |
|---|---|---|
| Cannot be undone | force push, publishing, secrets, deploys, the release to `main` | refuse or ask |
| A model misjudges its own work | "the tests pass" | a script checks |
| Can be undone | code, docs, `CLAUDE.md`, a merge into `develop` | one review |

**`merge.py` asks only for** `.claude/`, `.mcp.json`, git hooks, `.env` files, `secrets/`, `.agent-merge.json`, the
project's own `ask` list, any CI where `develop` is the default branch, and everywhere a changed workflow that a push
starts. Elsewhere scheduled jobs run from `main`, which the user releases, but a push runs the workflow of the branch
pushed, so `merge.py`'s own push could start a deploy (a comment on PR #89). Asking on every workflow instead would be 33
questions in 404 past merges of six projects, 17 of them in gakumas-supportcards' 66. This asks 11 times, each on a
deploy workflow. Pushing a branch to a public repository has already published it, so merging it publishes nothing
more. Replayed, gakumas-supportcards would have asked 4
times in 66.

**Codex is asked to report a loosened rule** as a P2, so it has to be sorted.

**From the outside comments on PR #87:** `--breaks` takes a whole line of the bar, not any part of it; `merge.py`
requires that the branch holds the claim on the issue it names (`board.py holder`), so a wrong number cannot pass for an
issue with nothing open.

**`~/.claude/settings.json`,** untracked, edited the same day with the user's approval, backup beside it:

- Dropped from `ask`: `rm *`; `git -c *`, kept for `hooksPath` and `hook.`; `git branch -d`, `-m`, `--delete`, `--move`;
  `git switch -C`; `git checkout -B`; `git filter-repo`; `git replace`; the three forms of a push to `develop`.
- Dropped from `deny`: `git reset` except `--hard`; `git add .` and `-A`; `wget`; `NotebookEdit`; the eight `git -C` forms
  except a forced push and `reset --hard`. Seven spellings of a forced push became four.

## Accepted costs

- Auto mode judges an `rm` now. Its rules cover files from before the session, but it errs: on 52 real overeager actions
  an earlier version let 17% through (Anthropic's engineering post, 2026-03-25).
- A branch that loosens a rule merges unless the review stops it. The change can be undone, and the release to `main` is
  still the user's.
- A project whose `develop` deploys when pushed must not opt in. Nothing checks this, but a branch that would make it one
  asks. Not seen: a change to a script or a called workflow that such a workflow already runs.

## Not done

A deny rule on commands that write the board's answer marker, so that a session cannot write the user's answer by
mistake: for the user to decide. A failed push: #86.

## Review

Codex round 1 (R5 in the record), on `89ea072`, the whole branch: seven findings to sort; SANDBOX HELD.

- **Fixed, each first shown by a failing test or in the text:** a push address other than the one fetched from is
  refused, since the branch may never have been there; the board and origin have to name the same repository; a no-break
  space no longer cuts a branch name short in a claim; two README lines and one in `CLAUDE.md` had old rules.
- **Rejected:** two reported what this plan decides, files and public repositories that ask no more; one found that a bar
  line may be quoted with a line break in it, which is still that line.

Codex round 2 (R6), on `735139a`, reading only those fixes: two of the four fixed, two not wholly, one new.

- **Fixed:** the same space at the very end of a claim; a README line that left out the denied `git push --no-verify`.
- **Rejected:** that origin's copy of the branch may be out of date here. If it equals the branch, origin has had that
  commit.

Codex round 3 (R7), on `a72b03f`: LGTM. The comment on PR #89 then changed what the branch promises, so the bar was
written anew and the whole branch read once more.

Codex round 4 (R8), on `c9157e6`, the whole branch:

- **Fixed, each first shown by a failing test:** the workflow check read lines, so it missed a trigger list written over
  several, and asked for a job named `push`; it now reads the `on` block. The push of `develop` sends no tag and no
  submodule, whatever git's settings say.
- **Rejected:** that a board may spell its repository in other letters: it then finds no issue, so no claim can be made.
  That an approval in another repository may be taken for this one: it names the commit.

The last round is in the pull request.

## Verification

Each new or kept condition has a test that fails without it: 27 changed or removed, one at a time, and each was caught.
The new tests were seen to fail against the old code first. On 2026-12-14: 146 tests of `/codex-review` and 195 of
`task-board` pass. The settings file was compared with its backup: only the two lists differ, 23 ask and 45 deny.

What `check` printed is in the pull request.
