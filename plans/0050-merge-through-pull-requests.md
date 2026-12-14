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
- **It merges nothing here:** it tests a merge commit made from GitHub's `develop`, then has GitHub's API merge
  that commit of the branch, at once or not at all. Checks of the local `develop`, of where `origin` pushes and of what a push would carry go, and so
  does "merged here, but the push failed" (#86).
- **`develop` has to be the default branch,** since only there does GitHub close the issue. Changes under `.github/`
  therefore always take the user's go, as they did before on a default branch, and the rule that read each workflow for
  `push` goes.

## Accepted costs

- **GitHub cannot refuse because `develop` moved** in the second between the last check and the merge. `merge.py` then
  compares the files GitHub's merge holds with those tested, and runs the gate on it if they differ. A failure is said,
  not undone. The same goes for a pull request retargeted in that second: the script says that it is not in `develop`.
- **The user's own merges are not checked by the script.** The evidence in the pull request stands for that, as before.
- **GitHub's own auto-merge is not used:** on the free plan it exists for public repositories only.

## Review

Codex round R18, the whole branch, SANDBOX HELD.

- **Fixed:** the merge went through `gh pr merge`, which can also arrange a later merge; `develop` was read through
  whatever fetch setting `origin` has, and compared before the last checks; a merge by someone else could be reported as
  this run's; the refusal of `main` and `master` as the branch, and two tests, had been dropped; two instructions were
  unclear.
- **Rejected:** that GitHub be made to enforce the conditions at the merge itself, which the free plan does not offer for
  private repositories; and that the gate run again on GitHub's commit when its files are those tested.

Round R19 read the fixes, SANDBOX HELD. **Fixed:** one lookup stood between the last look at `develop` and the merge.
**Rejected:** a second GitHub host with the same repository, pull request and commit; a clone that fetches only some
branches; and wording and test cases beyond what round R18 asked.

## Verification

- **On GitHub,** in a private repository made for this: a pull request was refused with no review and as a draft, and
  passed `--dry-run`; two were merged, the second with the script as fixed. GitHub closed their issues, and the board
  moved them to Done.
- **Tests:** 29 for `merge.py`. Its checks were removed or inverted one at a time, 42 before the review and 13 after it,
  and a test failed each time.
