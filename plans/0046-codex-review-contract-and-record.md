# Plan: the codex-review round contract and a verdict record a merge can check

Issue #78; plan 0044 step 2.

## Goal

Two things plan 0044 needs from `/codex-review`:

- **Fewer rounds.** Single-session projects ran up to six Codex rounds per milestone, findings arriving one or two per round, some of them guesses. MulmoTerminal's reviewer (receptron/mulmoterminal#3590) and pstack's `interrogate` both arrived at the cure: every finding in one pass, every site of each mistake, and a finding without evidence does not block.
- **A verdict a merge can check.** Plan 0044's merge rule (#79) lets a merge into `develop` go ahead without the user's go when every Codex finding is answered. Today the verdict lives in the session's chat and the plan's prose; nothing a script can read.

## Changes

- `skills/codex-review/SKILL.md` step 3: the prompt asks for every finding at once, numbered `F<n>` with a severity P1 (must fix), P2 (should fix before merge) or P3 (nit), each with evidence (a command run and its output, a file:line chain, or a quoted rule) and the smallest fix; UNVERIFIED for a finding without evidence, which does not block; on later rounds, a status for each earlier finding; changes requested only for an evidenced P1 or P2. The answer is JSON in the shape of the new `skills/codex-review/review-schema.json`, passed with `codex exec --output-schema`.
- Step 3 adds `-o "$snapshot/last.txt"`, Codex's final message alone, and names the forms a finding, an earlier finding's status and the verdict may take. Step 4 writes its result to `held.txt`, and `no` there on a write it cannot explain. New step 4b: `verdict.py record --snapshot` once Codex has exited. Step 5: `verdict.py answer --verdict <id>` for each P1 and P2, with the fixing commit or the reason for rejecting it. Step 7: the report includes `verdict.py check --base` and its exit status.
- `skills/codex-review/verdict.py` and `test_verdict.py`.
- `README.md`: the `codex-review` bullet.

## Design

- **Where:** the repository's common git directory, `codex-review/verdicts.jsonl` plus `codex-review/logs/`. Every worktree of a repository shares it, so a coordinator's merge in the main checkout sees a worker's review; nothing is committed, so no merge conflicts and nothing published.
- **Tied to the reviewed commit,** not a diff hash as #78's title said. `record` reads the commit from the snapshot's clone, so it is the one Codex saw, and notes whether the clone held uncommitted work; such a round never counts. `record --base` keeps the base Codex diffed against, and `check` refuses a round whose base the merge target does not contain, since the merge would bring in commits it did not see. A review scoped to some paths is not visible to the script, so the skill says not to record one, and step 3 always diffs the whole branch. `check --base <base>` walks the branch's own first-parent line outside the base, nearest the tip first, and takes the first commit with a round, and of its rounds the one that ended last (the last write of its log or answer, so a run that wrote no answer still supersedes an older pass); a round on an inherited commit or on a branch merged in from the side does not count. A base that is not a commit is refused, as is any git error, rather than read as "not an ancestor". A patch-id (pstack's choice) survives rebases, which this harness does not do. Commits after the reviewed one are counted in `check`'s output, not judged: whether they moved the logic enough for another round stays step 6's call.
- **Codex's final message is the record.** `codex exec -o` writes it to a file of its own, so command output Codex printed during the run (a file holding a verdict line, say) cannot pose as it. `record` keeps that message and the whole log; `check` re-reads the kept message against the hash taken when it was recorded, and re-checks every other field it relies on: `clean` and `held` must be the boolean `true`, a rejection non-blank, a fix a commit after the reviewed one that the branch still contains. The hash guards the message from accidental change. Each line of `verdicts.jsonl` carries a seal, a hash over its fields, and is read with each key once; every kept message in `logs/` must have its line. An edited, duplicated or lost line therefore stops every step instead of changing the answer. None of this is tamper-proof: a session can write `.git`, as it can write `verify` stamps.
- **What passes:** the run's sandbox held (step 4), and every blocking finding (P1, P2, or an earlier one marked `NOT FIXED`) has an answer: a fix that is a commit after the reviewed one and still in the branch, or a non-empty reason for rejecting it. An LGTM with no such finding passes at once; an LGTM beside one is held to it. CHANGES REQUESTED with nothing blocking does not pass, since nothing tells what is open. The message must be JSON in `review-schema.json`'s shape; `verdict.py` checks that again on its own, since a schema is a request to the model, and any other shape, a repeated or padded number, a key given twice at any level, or an unknown value is inconclusive. An earlier finding marked `NOT FIXED` blocks as `Earlier-F3`, answered like a finding. **What a round owes** is cumulative and sealed in each round's record: the blocking items the round before owed and did not mark FIXED (all of them if it was inconclusive, dirty or not shown to hold, since such a round settles nothing), any earlier item it marked NOT FIXED whether owed or not, plus its own P1 and P2 findings, less those the session rejected with a reason; a rejection of `Earlier-F3` clears only the carried item, one of `F3` only the new finding. `earlier` must give every owed item a status; numbers run on across rounds (`first_number`), so a carried F1 is never confused with a new finding, and a status for a number no round used is refused. `verdict.py owed` prints both for the next prompt. So no round, LGTM or not, can drop a finding still open by leaving it out. Answers name their round's id; `answer` refuses one for a round that no longer counts, so a later round on the same commit starts with its findings open.
- **Exit status:** 0 done or passing, 1 refused or failing, 2 bad usage (argparse's own), 3 no round on the branch's own commits.

## Review

The `security-guidance` plugin, on the first commit (2026-12-12), four findings, all fixed: the verdict read from the log, where tool output could imitate it (now `-o`); answers matched by commit, so an earlier round's closed a later one's (now by verdict id); any ancestor's verdict covering a branch, an inherited one included (now `base..rev`, nearest the tip); an LGTM passing beside a P1, and P1 tags outside a parsed finding ignored (now held to the finding, and inconclusive).

`/codex-review` round 1 (2026-12-12), run on this branch with this contract and recorded with `verdict.py` itself: CHANGES REQUESTED, nine blocking findings and a nit; SANDBOX HELD. The record step marked that round INCONCLUSIVE, because Codex quoted `F1 [P1]` inside its evidence and the tag counter took it for a stray tag: F8 in practice. Accepted and fixed, with a test each:

- F1, a round tied to a commit it did not review: `record --snapshot` reads the commit from the clone and marks uncommitted work, which never counts. Path-scoped reviews are excluded by the skill's text, not the script.
- F2, a repeated number: inconclusive.
- F3, a verdict in an open fence, a malformed header: inconclusive; the wait in step 3 is on process exit.
- F4, an unresolved base: refused.
- F5, a side branch's round masking the branch's own: first-parent line only.
- F6, a delayed answer landing on a later round: `answer --verdict`.
- F7, `--held yes` typed by hand: step 4 writes `held.txt`, `record` reads it, no file is not held.
- F8, ordinary Markdown inconclusive: list markers, bold, a colon, backticks, CRLF and tags inside evidence parse; status lines have their own form.
- F9, fields `check` trusted: all re-checked.
- F10 (nit), commands and exit statuses: full invocations in steps 5 and 7; no-round is 3, apart from argparse's 2.

The `security-guidance` plugin, on the round-1 fixes (2026-12-12), three findings, all fixed: a finding written as a heading, quote or table cell, or a bare `[P1]` mid-line, was not seen, so an LGTM after it passed; a fence hid findings and closed on any line starting with its marker; `NOT FIXED` was parsed and dropped.

`/codex-review` round 2 (2026-12-12), on `6597cc8`: CHANGES REQUESTED; SANDBOX HELD. Its F3 and F4 overlapped the plugin's round, fixed already. Accepted and fixed, with a test each:

- F1, a round recorded late replacing a newer one: rounds on a commit are ordered by when Codex wrote `last.txt`; recording one snapshot twice is a no-op.
- F3 remainder: `F01` is not a finding number; a tag after a status line is inconclusive.
- F4 remainder: exactly one verdict line, which must also be the raw message's last line.
- F5, `held.txt` written before the file and ref checks: step 4 removes it first and writes it last, after every entry is judged; `record` counts it only with the run's log beside it.
- F6, one field of a record line flipped by hand: each line carries a seal, a hash over its fields; a line that no longer matches stops every step.
- F7, the inline prompt's double quotes splitting the shell argument: single quotes.
- F8, a verdict after a list marker, a dash or colon between number and severity: parsed.
- F9 (nit): `--fixed ''` no longer ends in a traceback; `answer`'s status 3 and `check`'s exit status in the skill.

Recording round 2 with this script marked it INCONCLUSIVE: Codex's evidence quoted nested fences in backtick spans of different lengths, which the span regex paired wrongly. Code spans are now paired as CommonMark pairs them (a run of n backticks closes on the next run of exactly n), and the round re-recorded.

Rejected: F2's snapshot whose `HEAD` is moved after the run. It needs a deliberate change to the snapshot, which this gate does not defend against. Scoping a review to some paths or another base is not visible to the script, so the skill tells the session not to record such a round.

The `security-guidance` plugin, on the CommonMark span fix: a code span opened inside the finding header and closed after it, and backslash-escaped backticks, could each hide a `[P1]`. Answered by the change below rather than patched: the Markdown parser is gone.

**The contract moved to JSON (2026-12-13).** Two Codex rounds and three plugin reviews of the Markdown parser each found new forms that either hid a blocking finding (a heading, a quote, a fence, a span across the header) or marked an honest review inconclusive (Codex's own evidence quoting nested fences). Each fix added a rule, and each rule a new edge. `codex exec --output-schema FILE` makes Codex's final answer JSON in a given schema; a probe on codex-cli 0.172 returned a schema-shaped answer. `verdict.py` now reads that JSON and checks every field against the same shape itself, which removes the Markdown parser and its edge cases. Codex's prose and reasoning stay in the log for the reader.

`/codex-review` round 3 (2026-12-13), the first answered as JSON through `--output-schema` with the checked-in schema, and in shape on the first try (which answers its own F8, UNVERIFIED, that the schema was not sent to the backend). CHANGES REQUESTED; SANDBOX HELD. Earlier statuses: round 2's F1, F2, F3, F7 and F9 NOT FIXED. Accepted and fixed, with a test each:

- F1, a run with no answer placed first in order: runs are ordered by the last write of their log or answer.
- F2, a review against one base passing a merge into another: `record --base`, checked by `check`.
- F3, a later round leaving out earlier findings: `earlier` must match the round before's findings exactly; working this test found that a failed round in between reset the expectation, fixed by walking back by each round's own standard.
- F4, repeated JSON keys: fixed in the message already (the plugin's finding), now in the ledger too.
- F5, a lost ledger line reviving an older pass: every kept message must have its line.
- F6, the prompt in a shell argument: step 3 always writes it to a file and pipes it in.
- F7 (nit), doc consistency: one definition of blocking everywhere, `held.txt` as step 4's final result, step 6 including 4b, step 7 reporting the message's own outcome.

Round 2's statuses answered with these: its F1 by F1 here, F2 by F2 here (the base; path scoping stays the skill's rule), F3 by F3 here, F7 by F6 here, F9 by F7 here.

The `security-guidance` plugin, on the round-3 fixes: a finding marked NOT FIXED was owed for one round only, so another run that forgot it passed; and an inconclusive round with findings of its own replaced what was owed. Both fixed by the cumulative owed set above, with tests for each, and for rejections dropping off and numbers running on.

The plugin again, on the owed set: a reopened item (NOT FIXED on a P3 or a rejected finding) was not carried; a dirty or unheld round could settle debts by marking FIXED; and in an inconclusive round a rejection of a new `F2` also cleared a carried `F2`. All three fixed as above, with a test each.

The plugin, on the settlement rules: a round recorded against a base the merge target does not contain could still settle debts; fixed, since `owed_after` now uses the same test as `check` (`counts_for`), with a test. **Not fixed, a residual risk:** if a round that is already inconclusive gives a new blocking finding the number of a carried one, the two share that number in the owed set, and a later round marking it FIXED clears both. It takes Codex breaking the numbering in a round that already failed, and then a later round marking FIXED something that is not; keeping the two apart would mean carrying a title for every owed item across rounds.

## Verification

- `python3 -m unittest discover -s skills/codex-review`: all pass (45 for `verdict.py`, the header-check tests unchanged).
- Each check shown to matter by breaking it and watching its test fail. In the JSON reader: a non-object accepted, extra fields accepted, any verdict, an entry's shape unchecked, non-string fields, padded numbers, unknown severities or statuses, repeated numbers, `NOT FIXED` dropped. In the record (kept from the Markdown rounds, where each was first shown): rounds ordered by recording rather than by run, no idempotence, held without its log, no seal check, side-branch rounds counting, the base left unresolved, uncommitted rounds counting, `held` read as truthy, the hash unchecked, the round id unchecked in `answer`, answers matched by commit, a blank rejection counting, a fix not re-checked, a fix before the review, an LGTM beside a P1 passing, no-round sharing argparse's status. From round 3: runs ordered by their answer alone, the base unchecked, `earlier` uncompared, the walk-back ignoring a round's own standard or stopping at the first round, ledger keys given twice, a lost ledger line. From the owed set: owed items not required, statuses for unknown numbers, reused numbers, NOT FIXED not carried, an inconclusive round settling its debts, new findings not owed, rejections still owed, numbering restarting, reopened items not carried, a dirty round settling, rejections crossing kinds. A schema subtest once passed under a mutant only because an earlier subtest's round was still on record; each case now asserts its own `record` output.
- This branch's own review runs the new contract and records its verdict with `verdict.py`.
