# Plan: the codex-review round contract and a verdict record a merge can check

Issue #78; plan 0044 step 2.

## Goal

Two things plan 0044 needs from `/codex-review`:

- **Fewer rounds.** Single-session projects ran up to six Codex rounds per milestone, findings arriving one or two per round, some of them guesses. MulmoTerminal's reviewer (receptron/mulmoterminal#3590) and pstack's `interrogate` both arrived at the cure: every finding in one pass, every site of each mistake, and a finding without evidence does not block.
- **A verdict a merge can check.** Plan 0044's merge rule (#79) lets a merge into `develop` go ahead without the user's go when every Codex finding is answered. Today the verdict lives in the session's chat and the plan's prose; nothing a script can read.

## Changes

- `skills/codex-review/SKILL.md`: step 2 ends by beginning the round, which writes the fixed part of the prompt; step 3 adds the intent and runs Codex, with its answer as JSON in the shape of the new `review-schema.json` (`codex exec --output-schema`, `-o`); step 4b records the result; step 5 rejects what will not be fixed; step 6 says when another round is needed; step 7 reports `check`.
- `skills/codex-review/verdict.py`: `begin`, `record`, `raise`, `reject`, `check`, `show`. Tests in `test_verdict.py`, and in `test_skill_steps.py`, which runs the skill's own shell blocks in order with a stand-in for Codex.
- `README.md`: the `codex-review` bullet.

## Design

This is the design as of 2026-12-13, after `/codex-review` round 18. `verdict.py`'s docstring states the same rules; § Review says how they came about.

- **The contract cuts rounds.** The prompt asks for every finding at once, with a severity P1 (must fix), P2 (should fix before merge) or P3 (nit), evidence (a command run and its output, a file:line chain, or a quoted rule) and the smallest fix. A finding without evidence is UNVERIFIED and does not block.
- **Where:** one SQLite file, `codex-review/rounds.db` in the repository's common git directory. Every worktree shares it, so a coordinator's merge in the main checkout sees a worker's review; nothing is committed or published.
- **A round is registered before Codex runs.** `begin` resolves the base, keeps both commits, and writes the request Codex gets: the diff from where the branch leaves the base to its tip, the contract, and every blocking finding not rejected, with its evidence. So the diff on record is the diff asked for, no earlier finding is left out of the prompt, and a run that is interrupted, or not recorded yet, is seen: `check` fails until it has a result. Reviews no merge relies on (uncommitted work, some paths, a repository with no commit) get the same request and no round.
- **What is open is never stored.** Each step works it out from all the rounds on commits the branch would bring into the base, those of a branch merged into it included. SQL is not what fixes the wrong passes of the earlier versions, since a list copied from round to round would fail in a table too; it is what makes asking the question afresh the short way to write it.
- **A round raises a finding** by reporting it as P1 or P2, or by marking an earlier one `NOT FIXED`. Whether `check` could rely on the round does not matter.
- **One round answers for the branch's tip:** the newest that reviewed it. **Two things close a finding:** a reason for rejecting it, which names every round that raised it, so that a raise nobody read is not swept along; or that one round marking it fixed. What an older round said does not count, so every round is asked about every finding not rejected, those fixed before included, and a fix undone since is seen. `begin` keeps which raises it asked about. That is a fact about the prompt, not a list of what is open, and it is what makes rounds side by side safe: a round cannot close what it was not shown. Silence closes nothing, and neither does a claim that some commit is the fix.
- **`check` can rely on a round** when its diff starts where the branch leaves the merge target as that now stands, its sandbox held and its answer was in shape. A branch with several merge bases cannot begin a round, since no one diff shows what it would merge.
- **`check` passes on the very commit Codex reviewed,** when no round is without a result, it can rely on the one that answers for the tip, nothing is open, and the branch merges without conflict. The one way the branch may be ahead of the review is by merges of the base that git completes on its own: `check` repeats each with `git merge-tree` and compares the trees. Otherwise every merge into `develop` by one session would cost all the others a round. What such a merge breaks without a conflict is for the tests on the merged tree, which plan 0044's D1 requires too. It prints the reviewed commit and the two it answers for. It reads one state of the record, and answers for that moment: #79's merge script must merge those two commits, right after, and with the history settings `check` reads them by (`HISTORY` and `GIT` in `verdict.py`, the convention of `git-hooks/pre-push`).
- **An answer off the contract, or a run that ended without one,** raises a finding of its own, `UNREAD`, which only a reason closes, never Codex. What can be read of a malformed entry, a severity and a title, is kept as a finding too, and `raise` puts on record what a person or session reads in the rest.
- **`INCOMPLETE` is the third verdict,** for a reviewer who could not read all of the change. It counts as off the contract, so `check` never passes on it.
- **The database numbers the findings,** across the repository. The schema has no number for a new finding, so Codex cannot reuse one.
- **What guards the record:** each step is one transaction, so an interrupted one leaves no rows (after an interrupted `begin`, take a fresh snapshot), and a reading step sees one state of the record; one writer at a time; triggers refuse every update and delete.
- **Exit status:** 0 done or passing, 1 refused or failing, 2 bad usage (argparse's own), 3 no round of this commit.

**What it does not do:**
- It cannot find a bug Codex missed, and takes any non-blank reason for a rejection.
- It reviews no change of a submodule: `begin` refuses the branch, so a person has to review that merge.
- It answers for the commit it is given. A finding made on a later commit of the branch is not seen when an older one is checked, so #79's merge script must check the branch's newest commit, as pushed.
- A rewritten history (an amend, a rebase) leaves the findings of the old commits behind. The new tip still needs a review of the whole diff.
- It is not tamper-proof: a process that rewrites the file or the snapshot on purpose can make it say anything, as a session can write `verify` stamps.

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

`/codex-review` round 5 (2026-12-13), on `8326616`, the first SQLite version: CHANGES REQUESTED; SANDBOX HELD. Asked about round 4's findings as questions, it reported none as still there. Fourteen new ones, all accepted except as noted. It is not in the record, whose tables they changed.

- **An older review let later commits merge** (P1), and a fix undone after it. This was by design, "counted, not judged", and wrong for a gate that stands in for a person: `check` now passes only on the reviewed commit, and `answer --fixed` is gone, since the next round has to confirm a fix anyway.
- **A side branch's P1 dropped out of sight once merged in** (P1): raises come from every commit the branch brings.
- **A run in flight or interrupted was invisible** (P1): `begin`.
- **A blocker in a malformed entry was lost** (P1): `UNREAD`, rather than guessing at what an entry out of shape meant.
- **The whole diff's command anywhere in the prompt made a partial review whole** (P2), and **a status could close a finding the prompt never showed** (P2): `begin` writes the request and keeps what it asked about.
- **The base moving with a conflict** (P2): `check` asks git whether the merge is clean, and a resolved conflict needs a round. A round against an older commit of the base still counts otherwise, as above.
- **A round `check` would refuse could still close findings** (P2): the contradiction (CHANGES REQUESTED with nothing blocking) is part of what makes a round not count.
- **The stamp's shell hid a failed comparison** (P2): the stamp is gone; `record --held` compares the refs.
- **The skill asked for a fix commit and forbade commits** (P2): committing follows the repository's rules.
- The four nits: `show` prints the round each finding needs; the schema and `verdict.py` agree on numbers and on the verdict; uncommitted work is said to be net; `begin` does the fetch, which a `git -C` deny rule could have refused. Not done: carrying staged and unstaged changes separately, since a review of the net change is what is wanted there.

`/codex-review` round 6 (2026-12-13), on `dedee29`, the first recorded in SQLite, as R1: CHANGES REQUESTED; SANDBOX HELD. All eight accepted:

- **F1 (P1), two reads of `check` could see two states of the record,** and pass on neither: each step now reads in one transaction.
- **F2 (P1), rejecting `UNREAD` could bury a P1 the operator had read:** a readable severity and title in a malformed entry is kept as a finding, and the skill says `UNREAD` stands until each blocker in it is dealt with.
- **F3 (P2), a fix undone after a round confirmed it** was not asked about again; **F4 (P2), a round `check` could not rely on** could supersede an earlier raise. Both came from letting several rounds close findings. Now only the round that answers for the tip can, and it is asked about every finding not rejected, which also removed the rule for which rounds count.
- **F5 (P2), an interrupted `begin` without its marker, and a listing that failed unseen:** the marker is written before the round is saved, and `record --held` needs the finished listing.
- **F6 (P2), the unrecorded scopes lacked their commands:** one form for each.
- **F7, F8 (P3), wording:** aligned; `check` prints the reviewed commit.

`/codex-review` round 7 (2026-12-13), on `2ec049e`, recorded as R2: CHANGES REQUESTED; SANDBOX HELD. It marked F1, F3 and F4 fixed, and F2, F5 and F6 not, without a word why: the schema had no field for one. All accepted:

- **F9 (P1), a base that had moved hid part of the change.** The diff was taken from an old base, where the branch's undoing of a newer commit does not show, and `check` asked only whether the base contained that old commit. Now the round keeps the merge base, and `check` requires it to be the same still.
- **F10 (P1), a rejection could cover a raise recorded after the operator last looked:** it now names every round it answers.
- **F11 (P2), an interrupted run's log could hold a blocker nobody had to read:** it raises `UNREAD`. With `raise`, which records a finding read by hand, this is what was left of F2 and F5.
- **F12 (P2), the next round saw titles without evidence:** the request carries the evidence, the proposed fix and what later rounds said of each, and a status now comes with a note.
- **F13 (P2), `show` credited a fix from a round `check` refuses:** it no longer does.
- **F6, found by rereading:** the command for some paths of a branch named the base's tip, which the clone may lack; it names the merge base.

The tables gained three columns for this. The two rounds recorded before were carried over by hand, from the answers kept whole in the old file, so their open findings are asked about in round 8.

`/codex-review` round 8 (2026-12-13), on `63de16a`, recorded as R3: CHANGES REQUESTED; SANDBOX HELD. Eight of the eleven earlier findings fixed, each with a note saying why. All the rest accepted:

- **F14 (P1), a repository can hide a submodule's new commit from `git diff`** (`ignore = all` in `.gitmodules`): every diff command given to Codex now overrides that, and external diff programs and text conversions, which hide changes the same way. Codex sees the submodule move in the diff and judges it there; the contract asks nothing more.
- **F15 (P1), a finding the operator made themselves could be put on a round that later leaves the branch's scope.** `raise` was offered for that in round 7 without need. The record holds Codex's findings, so `raise` now takes only a round with `UNREAD`, where the finding was read.
- **F5 (P2), the listing missed a linked worktree's git directory, and a failed repeat left the old listing in place:** it covers the common git directory, and its last line says it is whole.
- **F11 (P2), a run whose log is gone too raised nothing:** every run without an answer raises `UNREAD`.
- **F13 (P2), `show` credited a fix while another round was running:** `show` and `check` now ask one function which round to rely on.
- **F16 (P2), `show` could name fewer rounds than `reject` wants;** **F17 (P2), an answer whose clone was gone could not be recorded;** **F18 (P3), wording.** Fixed.

`/codex-review` round 9 (2026-12-13), on `aed8f66`, recorded as R4: CHANGES REQUESTED; SANDBOX HELD. Thirteen of the fifteen earlier findings fixed. All the rest accepted:

- **F19 (P1), a reviewer whose diff command failed had no verdict for that,** and an LGTM with an unverified note passed: `INCOMPLETE` is that verdict, and `begin` runs the command in the snapshot first, so a setting that breaks it stops the round before Codex runs.
- **F14 (P1), the rest of it:** the diff shows a submodule's new commit, but the snapshot does not hold what it points to. The prompt names that as a case of `INCOMPLETE`. A branch that moves a submodule therefore needs a person to review the merge. An uncommitted submodule change stops step 2, since `git apply` leaves it out.
- **F16 (P2), a raise made on another branch** was missing from `show` and wanted by `reject`: both now read the same list.
- **F20 (P2), `check` wrote the trees of its trial merges into the repository,** where the step 4 of another review would call them Codex's: they go to a temporary folder.

`/codex-review` round 10 (2026-12-13), on `9ba8252`, recorded as R5: CHANGES REQUESTED; SANDBOX HELD. No P1, and no way found to a pass with a finding open or a change unread. Fifteen of the seventeen earlier findings fixed. All the rest accepted:

- **F21 (P2), `FIXED` with a blank note closed a finding:** a blank field is off the contract.
- **F22 (P2), a review beginning while another runs** hard-linked the repository's objects, which the other's step 4 would call Codex's: the clone no longer does.
- **F23, F24 (P2), uncommitted work:** the user's diff settings could bend the patch, and a file added despite `.gitignore` was carried over but not shown. The patch fixes its own format, and is applied to the index too.
- **F5 (P2), the listing did not follow a repository path that is a symlink;** **F16 (P2), `show` left out another branch's raise of a fixed or rejected finding;** **F25 (P3), wording.** Fixed.

`/codex-review` round 11 (2026-12-13), on `645a083`, recorded as R6: CHANGES REQUESTED; SANDBOX HELD. Again no P1 and no way found to a wrong pass. Eighteen of the twenty-one earlier findings fixed. All the rest accepted:

- **F23, F26 (P2), more git settings could bend the copy of uncommitted work** (`diff.context`, `apply.whitespace`). Besides the options for these, step 2 now compares the snapshot's diff with the original's, so a setting nobody thought of stops it.
- **F16 (P2), `show` named only the newest of several raises on another branch;** **F21 (P2), a `NOT FIXED` with a blank note was dropped,** though the finding stayed open by its earlier raise: both fixed.

`/codex-review` round 12 (2026-12-13), on `41c0564`, recorded as R7: CHANGES REQUESTED; SANDBOX HELD. Twenty of the twenty-two earlier findings fixed. All the rest accepted:

- **F27 (P1), a partial review begun in a round's own snapshot replaced its request,** and its answer could then be recorded as the whole review: a snapshot takes one request, of either kind.
- **F14 (P1), the rest of it:** whether a submodule's missing commits stopped a pass was left to Codex saying `INCOMPLETE`. `begin` now refuses a branch that changes a submodule.
- **F28 (P2), a second, blank note replaced the first one's evidence:** both are kept. **F29 (P2), a commit made while uncommitted work was being copied** went unseen: step 2 compares the two commits at the end.
- **F6 (P2), F30 (P3), the skill's text for unrecorded reviews:** the fork point is taken from the snapshot's commit, step 5 says there is no record to close findings in, and step 7 says which verdict to report.

`/codex-review` round 13 (2026-12-13), on `a389d70`, recorded as R8: CHANGES REQUESTED; SANDBOX HELD. No new P1. Twenty-three of the twenty-five earlier findings fixed. All the rest accepted:

- **F6, F31 (P2), the commands for a review of some paths or of uncommitted work** had a new hole in four rounds, because they were prose in the skill for a session to fill in. `begin --uncommitted` and `--only` now write them, from the same code as the recorded diff, so the fork point, the submodule rule and the options hold for them too.
- **F27 (P1), the rest of it:** two `begin` steps at the same instant in one snapshot. The request file is created exclusively.
- **F32 (P3), wording.** Fixed.

`/codex-review` round 14 (2026-12-13), on `70d32bc`, recorded as R9: CHANGES REQUESTED; SANDBOX HELD. Twenty-five of the twenty-six earlier findings fixed. All the rest accepted:

- **F33 (P1), `git replace` can show another commit under the reviewed one's name.** It takes someone replacing the reviewed commit, but costs one line: `verdict.py` reads the commits themselves, and #79's merge must too.
- **F31, F34 (P2), untracked files:** the clone's own ignore rules could hide one that was copied, and one staged while the work was being copied was in neither list. `begin` now names the files step 2 copied, and step 2 ends by comparing the work with what it copied.
- **F35 (P2), `--only` took a path as a pattern.** Now a path is a name.

`/codex-review` round 15 (2026-12-13), on `f4ee825`, recorded as R10: CHANGES REQUESTED; SANDBOX HELD. Nothing on the path a merge relies on: every finding left concerns reviews of uncommitted work, which a person reads and no merge uses.

- **Fixed:** F31 (P2), names with a carriage return or bytes that are not UTF-8; with it a line break in a file name, which the security plugin found, could become a line of the prompt. Each name is now a JSON string. F23 (P2), the `GIT_DIFF_OPTS` variable. F36 (P2), an untracked file saved while it was being copied: step 2 archives twice and compares.
- **Rejected,** with these reasons in the record: F34 (P2) needs one file staged, unstaged and staged again, each between two given commands of one block. F37 (P2) wants refs compared for these reviews too: a ref that moved is in the listing of step 4 already, as its file or `packed-refs`, and has to be explained.
- **Left:** F38 (P3), `--only README.md/` also matches a file of that name.

Round 16 (2026-12-13), on `de03e32`, recorded as R11: no answer. OpenAI's content filter stopped the run as a possible security risk, and `codex exec` exited 0 with an empty `last.txt`. `record` refused it as an answer and `check` failed, as designed. The log named no finding. Round 17 reviewed the same commit with the intent in plainer words.

`/codex-review` round 17 (2026-12-14), on `de03e32`, recorded as R12: CHANGES REQUESTED; SANDBOX HELD. Twenty-eight of the twenty-nine earlier findings fixed. From round 16 on the intent also says that no merge relies on a review that is not registered, so that severity is weighed by it.

- **F40 (P1), a graft file can hide the commits between a branch's tip and its base,** and an open finding with them. `verdict.py` now reads history the way this repository's hooks do.
- **F42 (P2), an empty `$snapshot`** made `begin --uncommitted` review the folder it ran in: refused, as is a folder without its clone.
- **F36, F41 (P2), comparing two archives** missed a late save and could differ with nothing changed: `begin` compares each untracked file with its copy instead.
- **F38, F43 (P3), `--only README.md/`:** matches a folder only.

`/codex-review` round 18 (2026-12-14), on `f1cbd47`, recorded as R13: CHANGES REQUESTED; SANDBOX HELD. Thirty of the thirty-two earlier findings fixed.

- **F44 (P1), Codex's shell could read history with a graft that `begin` ignores,** and so find another fork point for `base...head`. The command now names the two commits directly, so no history decides what it shows.
- **F45 (P1), a shallow fetch into a full checkout can cut off the commit an open finding is on:** a shortened history is refused.
- **F31 (P2), an `--only` path that is not UTF-8** is refused at the start. **F46, F47 (P3):** each rejection is shown with its own reason, and the skill says an empty `last.txt` is no answer.
- **Rejected:** F36 (P2), a file saved after it was compared. Every comparison has a moment after it: the snapshot then holds the file as it was when compared, and a later save is newer work, like one made after `begin`.

**No round 19 (user, 2026-12-14).** Every fix is a new commit that needs a round, and every round can find more, so this contract has no end of its own: thirteen recorded rounds on this branch. `check` therefore does not pass on the branch's last commit. F31, F44 and F45 are fixed there, with tests, and stay open in the record. The user reviews this merge, and nothing relies on `check` yet. #79 makes the reviews end, by sorting each finding before anything is fixed.

## Verification

- `python3 -m unittest discover -s skills/codex-review`: all pass.
- 127 ways to break `verdict.py`, one at a time, each watched to make a test fail, but one: without `status.state <> 'NOT FIXED'` in `STANDING` nothing changes, since a `NOT FIXED` raises its finding anew. It stays, so that the query says what it means. Earlier versions of the list let a few through, each a gap in the tests, closed with a case, or a condition that could never matter, removed.
- `test_skill_steps.py` follows the skill from the snapshot to `check` with its own blocks, so a step that needs a value no earlier step leaves fails there.
- This branch's own reviews, from round 6 on, ran the new contract and are in its record. They ended after round 18, and its fixes were not reviewed by Codex (§ Review, the end).
