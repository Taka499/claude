# Plan: one way to merge into `develop`, through pull requests

Issue #94. 2026-12-15. The user found the conflict and proposed the design, and approved building it that day.

## Why

`merge.py` (plans 0047 and 0048) merged branches here and pushed `develop`, beside projects that merge through pull
requests on GitHub. The two got in each other's way:

- **Two routes for the user's go:** `merge.py` asked for an approve job on the task board, while the `CLAUDE.md` that
  `scaffold-project` writes said to open a pull request.
- **An open pull request could be overtaken:** `merge.py` never looked for one.
- **A pull request the user merged held up the next merge:** the local `develop` was then behind, `merge.py` refused
  every branch, and no rule let a session update it.

The first project to start opted in had both instructions at once: merge through pull requests, and merge with the script.

## Design

Every branch of an opted-in project merges through a pull request. The only difference is who merges it: `merge.py` when
all its conditions hold, the user otherwise.

- **It takes `--pr N`** and reads the branch, its commit and its issue from GitHub. `--branch`, `--issue` and `--job` go.
- **No approve job:** the user approves by merging the pull request. A draft is never merged, which is how the user holds
  one back.
- **It merges nothing here:** it tests a merge commit made from GitHub's `develop`, then runs `gh pr merge --merge
  --match-head-commit`. Checks of the local `develop`, of where `origin` pushes and of what a push would carry go, and so
  does "merged here, but the push failed" (#86).
- **`develop` has to be the default branch,** since only there does GitHub close the issue. Changes under `.github/`
  therefore always take the user's go, as they did before on a default branch, and the rule that read each workflow for
  `push` goes.

## Accepted costs

- **GitHub cannot refuse because `develop` moved** in the second between the last check and the merge. `merge.py` then
  compares what GitHub made with what was tested, and runs the gate on it if they differ. A failure is said, not undone.
- **The user's own merges are not checked by the script.** The evidence in the pull request stands for that, as before.
- **GitHub's own auto-merge is not used:** on the free plan it exists for public repositories only.

## Verification

- **On GitHub,** in a private repository made for this and since unused: a pull request was refused with no review and as
  a draft, passed `--dry-run`, and was merged; GitHub closed its issue, and the board moved it to Done. `gh pr merge`
  refused a commit that was not the branch's.
- **Tests:** 24 for `merge.py`. Each of its 42 checks was then removed or inverted, one at a time, and a test failed each time.
