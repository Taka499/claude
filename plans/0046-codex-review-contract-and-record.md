# Plan: the codex-review round contract and a verdict record a merge can check

Issue #78; plan 0044 step 2.

## Goal

Two things plan 0044 needs from `/codex-review`:

- **Fewer rounds.** Single-session projects ran up to six Codex rounds per milestone, findings arriving one or two per round, some of them guesses. MulmoTerminal's reviewer (receptron/mulmoterminal#3590) and pstack's `interrogate` both arrived at the cure: every finding in one pass, every site of each mistake, and a finding without evidence does not block.
- **A verdict a merge can check.** Plan 0044's merge rule (#79) lets a merge into `develop` go ahead without the user's go when every Codex finding is answered. Today the verdict lives in the session's chat and the plan's prose; nothing a script can read.

## Changes

- `skills/codex-review/SKILL.md`:
  - **Step 2** resolves the base once, to a commit, in `base.txt`.
  - **Step 3**: the prompt asks for every finding at once, with a severity P1 (must fix), P2 (should fix before merge) or P3 (nit), each with evidence (a command run and its output, a file:line chain, or a quoted rule) and the smallest fix; UNVERIFIED for a finding without evidence, which does not block; on later rounds, a status for each earlier finding; changes requested only for an evidenced P1 or P2. The diff command is a field of the template, one form per scope. The answer is JSON in the shape of the new `review-schema.json` (`codex exec --output-schema`), in a file of its own (`-o`).
  - **Step 4** ends in a stamp, `held.txt`, that a moved ref nobody named turns to `no`. **Step 4b** records the round, **step 5** answers its findings, **step 7** reports `check`.
- `skills/codex-review/verdict.py`: `record`, `owed`, `answer`, `check`, `show`. Tests in `test_verdict.py`, and in `test_skill_steps.py` for the skill's own shell blocks.
- `README.md`: the `codex-review` bullet.

## Design

This is the design as of 2026-12-13, after the move to SQLite. `verdict.py`'s docstring states the same rules; § Review says how they came about.

- **Where:** one SQLite file, `codex-review/rounds.db` in the repository's common git directory. Every worktree shares it, so a coordinator's merge in the main checkout sees a worker's review; nothing is committed or published. It holds four tables: rounds (with Codex's message and log), findings, statuses, and answers.
- **Every finding is stored once, and what is open is never stored.** Each step works it out again from all the rounds on the branch. Before, each round kept a copy of what the round before left open, and every round that was out of order, partial or failed made the copy wrong (§ Review). SQL is not what fixes that, since a copied list in a table would fail the same way; it is what makes asking the question afresh the short way to write it.
- **The branch's rounds** are those on a commit of its own first-parent line outside the base, ordered by commit, then by when the run ended. A round on an inherited commit, or on a branch merged in from the side, is not among them. A patch-id (pstack's choice) would survive rebases, which this harness does not do.
- **A round counts** when its diff was the whole branch, from a commit the merge target contains, over a clean commit, with its sandbox held and its answer in shape. One function says so, for the round that decides and for every round that marks a finding fixed. `record` reads all of it from the snapshot folder: the base from `base.txt`, and the scope from the prompt itself, which must hold `` `git diff <that commit>...HEAD` ``.
- **What raises a finding:** a round that reports it as P1 or P2, or marks an earlier one `NOT FIXED`. Whether that round counts does not matter.
- **What closes it:** a later round that counts and marks it fixed; or an answer to that raise, by a reason for rejecting it or by a fix, a commit after the round that raised it. A fix the last round had in front of it needs that round's word, and a fix made since does not, or every fix would need another round. Silence closes nothing.
- **`check` passes** when the branch's last round counts and nothing is open. CHANGES REQUESTED with nothing blocking fails, since nothing says what is open. Commits since the round are counted, not judged: whether they moved the logic enough for another round stays step 6's call.
- **The database numbers the findings,** across the repository. The schema has no number for a new finding, so Codex cannot reuse one.
- **What guards the record:** a round is saved in one transaction, so an interrupted `record` leaves nothing and can be run again; one writer at a time; triggers refuse every update and delete; the message is checked against the schema's shape field by field, since a schema is a request to the model. It is not tamper-proof: a session can write `.git`, as it can write `verify` stamps.
- **Exit status:** 0 done or passing, 1 refused or failing, 2 bad usage (argparse's own), 3 no round on the branch's own commits.

**What it does not do:**
- It cannot find a bug Codex missed, and takes any non-blank reason for a rejection.
- What cannot be read in an answer off the schema is lost with it. That round does not count, and the next one reviews the whole branch again.
- A process that rewrites the file on purpose can make it say anything.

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

**The record moved to SQLite (2026-12-13), with `/codex-review` round 4** on `c3adec8`: CHANGES REQUESTED; SANDBOX HELD. Its findings, and one more from the plugin on the fix before it (a partial review between two whole ones dropped what was open), were run against the code. Four gave a wrong pass: F10, F11, F13 and the plugin's. The first plan was to write F11 and F13 up as residual risk, on the ground that only a session gaming its record would meet them. That was wrong: runs side by side, a partial review and a restarted numbering are all ordinary. And the list of findings still open was where the Markdown parser had been: each fix added a rule for one more sequence of rounds, and each rule a new edge. So its cause went instead, the list copied from round to round. The user proposed the database. A prototype passed the three bookkeeping cases and the interrupted save before anything was rewritten. Answered:

- F10, the record's base not the one Codex used: `base.txt`, one commit for the prompt and the record, checked in the prompt.
- F11, an older run recorded after a newer one; F12, a round against another base clearing a finding; the plugin's partial review: what is open is worked out from all the rounds, and only a round that counts closes a finding.
- F13, numbers reused or invented: the database gives them; a status for a finding of no round of this branch is inconclusive.
- F14, an interrupted `record` blocking every later step: one transaction. The seals, the hash of the message and the check for lost lines went with the text file they guarded; triggers refuse changes instead.
- F15, the prompt template always naming the whole diff: the diff command is a field, with a form for each scope.
- F16, the final stamp not looking at the refs: it does, and a moved ref must be named as explained. Not simply "no ref moved": in a project with several sessions another branch moves during most runs.
- F17, documents describing earlier rules: the schema, the skill, the README and this plan's design rewritten together.

The records of rounds 2 to 4 were in the old format, which nothing else ever wrote, so there is no import: round 4's findings go to the next round in its prompt, and the old files were set aside.

## Verification

- `python3 -m unittest discover -s skills/codex-review`: all 56 pass, the four wrong passes of round 4 among them (F10, F11, F13 and the plugin's partial review).
- Each guard shown to matter by breaking it and watching a test fail, 58 in `verdict.py` and 6 in the skill's shell blocks. (A seventh there, step 2's `fetch` of the base, can be dropped unnoticed: a clone from a local path copies every object anyway. It stays, so that the step does not lean on that.) The first run let six of 60 through: four were gaps in the tests (an order of runs that only the last round's own state shows, a side branch's pass with nothing else on record, a failed run recorded late, an unknown status on a finding that exists), each closed with a test; two were conditions that could never matter, and were removed.
- This branch's own review runs the new contract and records its verdict with `verdict.py`.
