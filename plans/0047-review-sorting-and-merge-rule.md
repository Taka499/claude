# Plan: reviews that end — sort findings before fixing, then merge on `check`

> Superseded in part by `plans/0058-ask-less.md` (2026-12-22): the ten-round limit, the stop after a round that closed no fix, and `begin --job` are gone.

Issue #79; plan 0044 step 3. 2026-12-14. Built on plan 0046's record.

## Why

Plan 0046's `check` passes only when no P1 or P2 of any round is open on the very commit reviewed. So every fix needs a
round, and every round can find more. #78 itself ran 13 recorded rounds. The user's report of 2026-12-14 on agent
review-fix loops puts the boundary where findings become work: a change is approved when no finding survives sorting
as a fix. A count of rounds limits cost and approves nothing.

## Decided (user, 2026-12-14)

- No soft bound. Approval comes from sorting.
- Hard bound: 10 rounds. Reaching it is "not converged" and goes to the user.
- The sorting design below.
- From plan 0044: opt-in per project (D3); the user's go stays for the risk list (D2).

## Design

**1. The bar is written first.** `begin --bar FILE` is required for a registered round: acceptance criteria, what must
stay true, what is out of scope. Its text is kept with the round and goes into the prompt. A later round of the branch
keeps it; a changed bar starts again with a round over the whole branch.

**2. Every P1 and P2 is sorted before anything is fixed.** One command, `sort --finding F --as …`, replaces `reject`:

| As | Needs | Effect |
|---|---|---|
| fix | what reproduced it, and the line of the bar it breaks, or "correctness" or "security" | open until a later round marks it fixed |
| leave | the number of the issue it was filed as | closed |
| reject | the evidence that it is wrong | closed |
| ask | the number of the job filed for the user | open until sorted again, citing that job |

P3 and UNVERIFIED are listed and never block.

**3. A session cannot leave what is dangerous.** The answer schema gets `area`: security, auth, data-loss or other, set
by Codex. `leave` is refused for the first three unless it cites a job the user answered.

**4. Later rounds are small.** The first round reviews the whole branch. `begin` then gives a later round only the diff
since the last round that counts, the findings sorted as fix, and the list of those left and rejected with reasons.
`check` follows that chain back to the whole-branch round, so every commit that merges was in some round's diff. A
finding once marked fixed stays fixed; tests guard against a fix undone later. Once the base is merged in and more
work follows, or on the same commit again, the round reads the whole branch: no small diff would show only this
branch's work.

**5. How it ends.**
- **LGTM:** the last round covers the tip, and nothing is sorted as fix or ask, or unsorted.
- **No progress:** `begin` refuses when the last round closed none of the findings it was given to check.
- **Disputed:** Codex may give NOT FIXED for a left or rejected finding. It can then only be sorted as fix or ask.
- **Not converged:** `begin` refuses round 11.
After the last three, going on needs a job the user answered. `verdict.py` asks the task board's own helper, which checks
that the words are the user's; a project without a board stops there, and the user takes over.

**6. The merge rule.** `merge.py` merges into `develop` without the user's go, in a project that opted in. It checks, in
order, and stops at the first that fails:

1. `.agent-merge.json` is on `develop`. A branch cannot opt in or loosen its own gate.
2. `develop` is checked out, and it and the branch are the same here and on origin.
3. Nothing takes the user's go: the repository is private; the branch touches no harness, permission, hook, CI or
   secrets path, nor one the project lists, nor a file its gate names or its gate's runner reads (`Makefile`, say); judged on what the merge changes.
   Otherwise the user's approval stands in, in a job that holds up the branch's issue and names its commit (D2).
4. No open issue blocks the branch's issue, a job for the user included.
5. `check` passes.
6. The project's own gate passes on the merge commit itself, made in a checkout of its own. Nothing
   of the branch runs before this, a hook included.
7. 2 to 5 still hold once the gate is done.

Then `develop` moves to that very commit, so what was tested is what lands, and is pushed. The release to `main` is never
done here. One additive bullet in `CLAUDE.md` § Git Operations says so; a project that does not opt in keeps today's
rule. gkms-contest-ai keeps its own merge script, which can call `check`.

**What it cannot see:** code that handles logins or keys outside the listed paths. A project lists its own in `ask`.

**Still the user's to do:** auto mode has a rule of its own against merges into `develop` (`~/.claude/settings.json`,
`autoMode.soft_deny`), so a session in auto mode may be stopped until the user adds an exception for this one command.

## Accepted costs

- The session sorts findings on its own work. The limits in 2 and 3 are the guard; no third agent judges.
- Later rounds do not reread the whole diff. Tests cover what a fix breaks elsewhere.
- Some real bugs reach `develop`. On #78, round 10 found nothing serious and round 12 did.

## Steps

1. Record: `sort`, the bar, `area`, the new tables, in a new file, `reviews.db`. Plan 0046's `rounds.db` is left as it
   is: its rounds have no bar, so none could count.
2. Rounds: later diffs, the chain in `check`, the three refusals in `begin`.
3. `SKILL.md`: sorting becomes step 5; the text it replaces goes.
4. The merge rule: `merge.py`, the opt-in, the line in `CLAUDE.md`.
5. Two weeks of measuring in the first project (plan 0044 step 3): rounds per branch, left findings that came back as
   bugs, reverts, waiting time.

This branch is reviewed under its own rule: the bar is the Design above.

## Review

Codex round 1 (2026-12-14), on `dc2c467`, the whole branch, judged by a bar of seven points: eleven findings; SANDBOX
HELD. Sorted before anything was fixed:

- **Fixed, each first shown by a failing test or in the code:**
  - F1 (P1): a round could follow one from before a merge of the base, and a change undone across that merge was then in
    no round's diff. A round now follows only one with the same start.
  - F2: asking again, in a job answered long ago, replaced the question that waited.
  - F5 to F9, all in `merge.py`: guarded paths are judged on the merge result too; an approval has to hold up this
    issue; the repository asked about is the one pushed to, and the board is `develop`'s; a file the gate names is
    guarded; the conditions are checked again after the gate.
- **Rejected:** F3, a round that does not count shows no lack of progress. F4, a finding settled while a round ran was
  not disputed by it.
- **Left:** F10, a retry after a failed push: #86.

Codex round 2, on `3939d84`, reading only what changed since: F2 and F5 fixed; F1, F6, F7, F8 and F9 not wholly; two new.

- **Fixed, each shown by a failing test first, all in `merge.py`:** F6, an approval names the commit; F8, the file a
  runner reads is guarded, and `./x` is `x`; F9, the checkout is still on `develop` at the last moment, and `develop` is
  at the tested commit before the push; F12, no hook of the branch runs before the checks, since the merge commit is made
  without a checkout.
- **Rejected:** what was left of F1 (a record no released version could have made) and of F7 (a separate push URL set on
  purpose). F13, a job for a closed issue: an issue stays open until its branch merges.

Codex round 3, on `55d4d7e`: F12 fixed; F6, F8 and F9 not wholly; one new.

- **Fixed:** F8, every file a known runner reads is guarded, `GNUmakefile` too.
- **Rejected:** what was left of F6: an approval names the branch's commit, not where `develop` stands, or each other
  merge would ask again. Of F9: the moment between two git commands. F14: a folder given to the gate is what it checks,
  and guarding it would ask for every new test.

The last round and what `check` printed are in the pull request.

## Verification

Each refusal and each row of the table has a test that fails when its guard is removed. Plan 0046's histories of wrong
passes stay as tests, except that each round is asked about every fix again, which this plan replaces.

Done on 2026-12-14: 69 guards removed or inverted, one at a time, 44 in `verdict.py` and 25 in `merge.py`. Nine changes
passed unseen at first. Six showed a missing test, now there. Three showed a condition that could never matter, now
removed: two checks of the rounds behind the newest one, and a second guard against a word on a settled finding.
