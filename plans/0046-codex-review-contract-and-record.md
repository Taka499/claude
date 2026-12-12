# Plan: the codex-review round contract and a verdict record a merge can check

Issue #78; plan 0044 step 2.

## Goal

Two things plan 0044 needs from `/codex-review`:

- **Fewer rounds.** Single-session projects ran up to six Codex rounds per milestone, findings arriving one or two per round, some of them guesses. MulmoTerminal's reviewer (receptron/mulmoterminal#3590) and pstack's `interrogate` both arrived at the cure: every finding in one pass, every site of each mistake, and a finding without evidence does not block.
- **A verdict a merge can check.** Plan 0044's merge rule (#79) lets a merge into `develop` go ahead without the user's go when every Codex finding is answered. Today the verdict lives in the session's chat and the plan's prose; nothing a script can read.

## Changes

- `skills/codex-review/SKILL.md` step 3: the prompt asks for every finding at once, numbered `F<n>` with a severity `[P1]` (must fix), `[P2]` (should fix before merge) or `[P3]` (nit), each with evidence (a command run and its output, a file:line chain, or a quoted rule) and the smallest fix; `[UNVERIFIED]` for a finding without evidence, which does not block; on later rounds, a status for each earlier finding; changes requested only for an evidenced P1 or P2.
- Step 3 adds `-o "$snapshot/last.txt"`, Codex's final message alone. New step 4b: `verdict.py record` after the sandbox check. Step 5: `verdict.py answer` for each P1 and P2, with the fixing commit or the reason for rejecting it. Step 7: the report includes `verdict.py check --base`.
- `skills/codex-review/verdict.py` and `test_verdict.py`.
- `README.md`: the `codex-review` bullet.

## Design

- **Where:** the repository's common git directory, `codex-review/verdicts.jsonl` plus `codex-review/logs/`. Every worktree of a repository shares it, so a coordinator's merge in the main checkout sees a worker's review; nothing is committed, so no merge conflicts and nothing published.
- **Tied to the reviewed commit,** not a diff hash as #78's title said. The commit names exactly what Codex saw (step 2 clones it). `check --base <base>` considers only verdicts on the branch's own commits (`base..rev`), so one on an inherited commit covers nothing, and takes the one nearest the tip. A patch-id (pstack's choice) survives rebases, which this harness does not do. Commits after the reviewed one are counted in `check`'s output, not judged: whether they moved the logic enough for another round stays step 6's call.
- **Codex's final message is the record.** `codex exec -o` writes it to a file of its own, so command output Codex printed during the run (a file holding a verdict line, say) cannot pose as it. `record` keeps that message and the whole log; `check` re-reads the kept message, checks it against the hash taken when it was recorded, and never trusts the index line. Forging a pass then needs a forged message file, not one edited field. It is not tamper-proof: a session can write that directory, as it can write `verify` stamps.
- **What passes:** the run's sandbox held (step 4), and every P1 and P2 finding has an answer: a fix that is a commit after the reviewed one and still in the branch, or a non-empty reason for rejecting it. An LGTM with no such finding passes at once; an LGTM beside one is held to it. CHANGES REQUESTED with no P1 or P2 finding does not pass, since nothing tells what is open. A message whose last line is not the verdict, or with a `[P1]` or `[P2]` outside a numbered finding, is inconclusive and does not pass. A label given twice keeps its higher severity. Answers carry the id of the verdict they answer, so a later round on the same commit starts with its findings open.

## Review

The `security-guidance` plugin, on the first commit (2026-12-12), four findings, all fixed: the verdict read from the log, where tool output could imitate it (now `-o`); answers matched by commit, so an earlier round's closed a later one's (now by verdict id); any ancestor's verdict covering a branch, an inherited one included (now `base..rev`, nearest the tip); an LGTM passing beside a P1, and P1 tags outside a parsed finding ignored (now held to the finding, and inconclusive).

## Verification

- `python3 -m unittest discover -s skills/codex-review`: all pass (20 for `verdict.py`, the header-check tests unchanged).
- Each check shown to matter by breaking it and watching its test fail: the verdict found anywhere instead of on the last line, the first label winning, a stray P1 tag ignored, LGTM passing beside a P1, answers matched by commit, an inherited verdict covering, the newest record instead of the nearest, P3 counted as blocking, the sandbox result ignored, the hash unchecked, a fix that predates the review, an empty rejection, answers ignored.
- This branch's own review runs the new contract and records its verdict with `verdict.py`.
