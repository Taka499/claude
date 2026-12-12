# Plan: the codex-review round contract and a verdict record a merge can check

Issue #78; plan 0044 step 2.

## Goal

Two things plan 0044 needs from `/codex-review`:

- **Fewer rounds.** Single-session projects ran up to six Codex rounds per milestone, findings arriving one or two per round, some of them guesses. MulmoTerminal's reviewer (receptron/mulmoterminal#3590) and pstack's `interrogate` both arrived at the cure: every finding in one pass, every site of each mistake, and a finding without evidence does not block.
- **A verdict a merge can check.** Plan 0044's merge rule (#79) lets a merge into `develop` go ahead without the user's go when every Codex finding is answered. Today the verdict lives in the session's chat and the plan's prose; nothing a script can read.

## Changes

- `skills/codex-review/SKILL.md` step 3: the prompt asks for every finding at once, numbered `F<n>` with a severity `[P1]` (must fix), `[P2]` (should fix before merge) or `[P3]` (nit), each with evidence (a command run and its output, a file:line chain, or a quoted rule) and the smallest fix; `[UNVERIFIED]` for a finding without evidence, which does not block; on later rounds, a status for each earlier finding; changes requested only for an evidenced P1 or P2.
- New step 4b: `verdict.py record` after the sandbox check. Step 5: `verdict.py answer` for each P1 and P2, with the fixing commit or the reason for rejecting it. Step 7: the report includes `verdict.py check`.
- `skills/codex-review/verdict.py` and `test_verdict.py`.
- `README.md`: the `codex-review` bullet.

## Design

- **Where:** the repository's common git directory, `codex-review/verdicts.jsonl` plus `codex-review/logs/`. Every worktree of a repository shares it, so a coordinator's merge in the main checkout sees a worker's review; nothing is committed, so no merge conflicts and nothing published.
- **Tied to the reviewed commit,** not a diff hash as #78's title said. The commit names exactly what Codex saw (step 2 clones it), and `check` takes the newest verdict whose commit is an ancestor of the one being merged. A patch-id (pstack's choice) survives rebases, which this harness does not do. Commits after the reviewed one are counted in `check`'s output, not judged: whether they moved the logic enough for another round stays step 6's call.
- **The log is the record.** `check` re-reads the kept copy of Codex's own log, checks it against the hash taken when it was recorded, and reads the verdict and findings from Codex's final answer (after the last `codex` line, before `tokens used`), never from the index line. Forging a pass then needs a whole Codex log, not one edited field. It is not tamper-proof: a session can write that directory, as it can write `verify` stamps.
- **What passes:** the run's sandbox held (step 4), and the verdict is LGTM, or every P1 and P2 finding has an answer: a fix that is a commit after the reviewed one and still in the branch, or a non-empty reason for rejecting it. A verdict of CHANGES REQUESTED with no P1 or P2 finding does not pass, since nothing tells what is open. A run with no verdict line is inconclusive and does not pass.

## Verification

- `python3 -m unittest discover -s skills/codex-review`: all pass (14 for `verdict.py`, the header-check tests unchanged).
- Each check shown to matter by breaking it: reading the whole log instead of the final answer, P3 counted as blocking, the sandbox result ignored, the log hash unchecked, the index line trusted, any verdict covering any branch, a fix that predates the review, an empty rejection, answers ignored.
- This branch's own review runs the new contract and records its verdict with `verdict.py`.
