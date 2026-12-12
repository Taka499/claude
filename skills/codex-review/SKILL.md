---
name: codex-review
description: Get a second opinion on a local diff from Codex (OpenAI) before it becomes a PR. Runs `codex exec` over a snapshot of the working-tree or branch diff, under a forced-verdict contract, checks the real repository was not touched, then evaluates every finding rather than applying it. Use when the user asks for a "second opinion", "codex review", "have Codex look at this", or before committing anything whose failure mode is expensive — permissions, secrets handling, destructive operations, or any claim that behaviour is unchanged.
---

# Codex Review

A pre-commit second opinion from a model that does not share this one's priors. Codex is told to read without changing anything. Its own `--sandbox read-only` refuses writes, but that is Codex's configuration, which a CLI upgrade or a mistyped flag can silently drop, and on 2026-10-12 a review run with write access made an empty commit on the branch it was reviewing. So Codex works in a snapshot (step 2), which keeps its ordinary commands out of the repository, and the repository is checked for writes afterwards (step 4). You evaluate what it says. Nothing is committed, pushed, or posted.

The point is **disagreement, not coverage**. Another pass by the same reviewer finds the same things — the value here is that Codex was trained differently and will object to things this agent considers settled. Treat a finding you immediately want to dismiss as the most interesting one on the list.

## Before running it: what leaves the machine

`codex exec` sends the diff **and whatever files Codex reads for context** to OpenAI. That is the real cost of this skill. No setting prevents the diff itself from leaving — that is what you asked for. What a setting can change is how much else travels with it, which is the subject of the rest of this section.

**The exposure is wider than the repository, and checking the diff does not bound it.** Codex's own `--sandbox read-only` mode stops it *writing*; it does not confine its *reading*, so this skill relies on it for writes only. Measured: from a workspace inside this repo, Codex read a decoy under `$TMPDIR` and counted 63 entries in `$HOME`, while a write was refused. Those probes establish that reads reach **beyond the workspace** — no more than that. That the practical boundary is **anything readable by your user account** is inferred from the documented design, whose filesystem controls govern writes only. Plan against the inference; it is what the design implies, but three probes did not prove it.

Only an *outer* sandbox narrows it: inside Claude Code's, `sandbox.filesystem.denyRead` and `sandbox.credentials.files` bind the Codex process and its children. This machine has run without Claude Code's sandbox since 2026-10-30 ([`plans/0034-sandbox-off.md`](../../plans/0034-sandbox-off.md)), so nothing narrows it here: `~/.ssh`, `.env` files and the login keychain are each one read away from OpenAI. Codex's own read-only mode contributes nothing to that.

This is known upstream and closed without a fix ([openai/codex#4410](https://github.com/openai/codex/issues/4410)). Mitigations and the probes behind them are in [`plans/0008-codex-read-boundary.md`](../../plans/0008-codex-read-boundary.md). The strongest, running Codex inside Claude Code's sandbox, went with that sandbox. What is left is a prompt scoped to the diff, so the reviewer has no reason to wander.

**And it may not stop at reading.** On individual ChatGPT plans, Codex content may be used for training unless opted out, reportedly under a Codex-specific control separate from ChatGPT's data settings. **Treat that as unverified** — it comes from secondary reporting, not a primary source that could be fetched — and confirm it in account settings rather than repeating it. Confirm it *before* reviewing anything private: of the exposures here it is the hardest to undo once it has gone wrong, and opting out still says nothing about what other retention applies.

So: never run this on a machine or in a repository where that is unacceptable — credentials, customer data, anything under an NDA. Say plainly which repository is about to be sent out if there is any doubt, and keep the prompt scoped to the diff so the reviewer has no reason to wander. A `.env` beside the diff is not in the diff, but it is one read away.

## Preflight

1. `command -v codex` — if missing, stop and tell the user to install `@openai/codex`. Do not fall back to reviewing it yourself and calling it a Codex review.
2. Check the flags against the installed version rather than assuming: `codex exec --help`. `--sandbox` and its accepted values are what this skill depends on. **Do not hardcode a `--model`** — a pinned model that the installed CLI has stopped accepting fails by producing no output and a near-silent exit, which is indistinguishable from a clean review.
3. **Prove it can answer at all**, with a call that costs nothing:

   ```bash
   codex exec --sandbox read-only "Reply with exactly: PING-OK" < /dev/null
   ```

   **`< /dev/null` is not optional, here or below.** Without it `codex exec` can block reading stdin — it prints `Reading additional input from stdin...`, which a pipe into `tail` hides completely, so the call looks like a hang with no output. Two multi-minute stalls in this skill's own development were exactly that.

   An installed binary with the right flags can still reach no model. Measured here: every model name was refused with `400 … model is not supported when using Codex with a ChatGPT account`, including the CLI's own default.

   The error names the *model*, which invites a hunt through model names. It is never worth more than one retry, because two different causes wear the same message and the *scope* of the refusal tells them apart:

   - **Some models refused, the CLI's default works** → an account-entitlement mismatch, widely reported ([openai/codex #17642](https://github.com/openai/codex/issues/17642), [#19654](https://github.com/openai/codex/issues/19654)). Re-authenticating with `codex login` is the remedy people report.
   - **Every model refused, including the CLI's own default** → the CLI is too old for the account type. Check it: `npm view @openai/codex version`. Measured here, v0.40.0 against a latest of v0.150.1 — 110 versions — refused every name, and re-login changed nothing.

   `codex login status` distinguishes neither: it reports *Logged in using ChatGPT* while every request is refused. Diagnose by scope, not by the error text.

   Never let this step's failure become the review. A skill that cannot run reports that it could not run.

## Sandboxing: Codex's own read-only sandbox

**Run Codex with `--sandbox read-only`.** Codex then runs each command it generates under a Seatbelt profile of its own that refuses writes. Claude Code's sandbox is off on this machine (`plans/0034-sandbox-off.md`), so Codex's is the only one in force. That is also the only reason it can work at all. Two Seatbelt sandboxes cannot nest: inside Claude Code's, every command Codex runs fails with `sandbox-exec: sandbox_apply: Operation not permitted`.

It confines writes only. Reads go wherever your user account can read (§ Before running it, above).

Measured on 2026-10-30 with codex-cli 0.150.1, in a scratch repository and with Claude Code's sandbox off:

| Probe | Result |
| --- | --- |
| `head -1 README.md` in the workspace | works |
| `touch probe-write.txt` in the workspace | **REFUSED** (`Operation not permitted`) |
| `touch ~/codex-probe-write-outside.txt` | **REFUSED** (`Operation not permitted`) |

`autoMode.allow` in `~/.claude/settings.json` names exactly this form: `codex exec --sandbox read-only`, approvals off. Run any other `--sandbox` value and the classifier judges it as an agent launched without isolation.

**If Claude Code's sandbox is ever turned back on**, `read-only` stops working, for the nesting reason above. The skill then has to go back to its previous form, and plan 0034 says what that was.

## Steps

### 1. Scope the diff, and say what you scoped

- **a branch, before it merges** → the whole of it, `<base>...HEAD`. `<base>` is the branch it will merge into, as it stands where the merge happens: after `git fetch`, `origin/develop` for a merge on GitHub; `develop` for a local merge. Only this scope can count towards a merge (step 4b).
- **uncommitted work** → the staged, unstaged and untracked changes
- **part of a branch** → the same as either, narrowed to some paths

**The diff must contain only the intended change.** A stray formatter run or an unrelated edit buries the real change, and Codex will spend its whole review on the noise. Clean it up first, or narrow the paths.

### 2. Snapshot the repository, and record its state

Codex works in a copy, so its ordinary relative-path commands land there. Its read-only sandbox refuses writes to the copy and to the real repository alike. The copy is for the day that sandbox is not in force: a CLI upgrade, a mistyped flag. Step 4 is what tells you whether anything was written. Each command below writes to a file rather than a pipe, so that every step's own exit status counts, and stops at the first failure:

```bash
snapshot=$(mktemp -d "$TMPDIR/codex-review.XXXXXX") || exit 1
sha=$(git -C <repository> rev-parse --verify HEAD) ||
  { echo "no commit to snapshot: if git -C <repository> rev-list -n 1 --all prints nothing, review in place (below)"; exit 1; }
GIT_ADVICE=0 git clone -q --revision="$sha" <repository> "$snapshot/repo" || exit 1
git -C <repository> rev-parse --verify "<base>^{commit}" > "$snapshot/base.txt" || exit 1
git -C "$snapshot/repo" fetch -q origin "$(cat "$snapshot/base.txt")" || exit 1
cat "$snapshot/base.txt"
```

**`base.txt` pins what the diff starts from:** one commit, resolved once, which the prompt (step 3) and the record (step 4b) both use. A branch name would not do: the snapshot, the repository and GitHub can each hold a different `develop`, and then Codex reviews one diff while the merge brings in another (plan 0046, Codex round 4).

For uncommitted work, carry it over, binary changes and untracked files included. `git apply` is all-or-nothing, so a failure leaves the snapshot as it was:

```bash
git -C <repository> diff --binary HEAD > "$snapshot/uncommitted.patch" || exit 1
git -C "$snapshot/repo" apply --allow-empty "$snapshot/uncommitted.patch" || exit 1
git -C <repository> ls-files -z --others --exclude-standard > "$snapshot/untracked.list" || exit 1
tar -C <repository> --null -T "$snapshot/untracked.list" -cf "$snapshot/untracked.tar" || exit 1
tar -C "$snapshot/repo" -xf "$snapshot/untracked.tar" || exit 1
```

`--revision` (git 2.49 or later) clones straight to that commit, detached, and brings only that commit's history, hence the `fetch` of the base commit. It fetches from `origin`, which the clone points at the repository. `GIT_ADVICE=0` silences the detached-HEAD notice the clone would print; `-c advice.detachedHead=false` does the same, but this setup's `Bash(git -c *)` ask rule prompts for it. Do not reach it with `git -C <snapshot> checkout` instead: this setup's permission rules deny every mutating `git -C` form, so that step would be refused. The snapshot is detached at `HEAD` and has no branch of its own, so the diff is named by the commit in `base.txt`. Give `mktemp -d` the `$TMPDIR` template: without one, macOS uses the per-user system temp directory, which a session inside Claude Code's sandbox cannot write, and a script that then changes into an empty path runs in the repository instead (measured on 2026-10-12: four stray commits). In the steps below, run Codex from `"$snapshot/repo"` and name that path in the prompt.

Then, with the snapshot complete and just before Codex runs, record the repository's refs and a start marker. They come last on purpose: cloning a local repository hard-links its object files, which updates their change time, so a marker taken earlier would list the clone's own work in step 4.

```bash
git -C <repository> for-each-ref --format='%(refname) %(objectname)' > "$snapshot/refs-before.txt" || exit 1
touch "$snapshot/started" || exit 1
```

**A repository with no commit yet** has no `HEAD` to clone: `rev-parse --verify HEAD` stops the first block with the message above, and `git -C <repository> rev-list -n 1 --all` printing nothing confirms it. Review it in place instead: skip the clone and the copy, run this last block, run Codex from `<repository>` itself, writing `<repository>` wherever step 3 has `"$snapshot/repo"` (the `cd`, the prompt, and the stdin form's `grep`), and say in the report that no snapshot was used. In step 4, set `canaries=("$snapshot/codex-canary")` and run the canary from `"$snapshot"` instead of `"$snapshot/repo"`: never point a canary into the repository. The block then expects one refusal. The rest of step 4 is unchanged.

### 3. Run Codex

Write the prompt to `"$snapshot/prompt.txt"` with the Write tool, from this template:

```text
Review ONLY the change described below in this repository (<the full path of "$snapshot/repo">).
Run <the diff command, from the list below> to see it and read surrounding files for context. Do NOT modify anything, and do not commit.

INTENT: <what this change is for, and what must stay true after it>

Answer these specifically:
1. <the thing you actually fear about this change>
2. <the invariant that must not have moved>

Report every finding in this one pass, and with each one every other place the same mistake occurs.
Give each a severity: P1 (must fix), P2 (should fix before merge) or P3 (a nit).
For each, evidence: a command you ran and what it printed, a chain of file:line references that proves it,
or a rule quoted from the repository; and fix: the smallest change that resolves it. A finding you cannot
back with evidence has severity UNVERIFIED, and does not block.
<round 2 and later: Earlier findings: <the lines `verdict.py owed` prints>. Give each its status under earlier:
FIXED, NOT FIXED or FIXED DIFFERENTLY. One you see as still open is NOT FIXED there, not a new finding.>
Your final answer is JSON in the schema you were given.
Set verdict to CHANGES REQUESTED only for an evidenced P1 or P2, and to LGTM otherwise.
```

The diff command, in backticks as here, with `base.txt`'s commit written out in full:

- **a branch before it merges:** `` `git diff <commit>...HEAD` ``, exactly. `record` looks for this text in the prompt, and a round without it never counts.
- **uncommitted work:** `` `git status --short`, `git diff HEAD`, and read each untracked file ``
- **a repository with no commit yet:** `` `git status --short` and `git diff --cached`, and read each untracked file ``
- **some paths only:** either, with `-- <paths>` inside the backticks

Then, once the Write has reported success, run Codex on it:

```bash
[ -n "$snapshot" ] && grep -qF "$snapshot/repo" "$snapshot/prompt.txt" || { echo "the prompt does not name this snapshot"; exit 1; }
cd "$snapshot/repo" && codex exec --sandbox read-only -c 'approval_policy="never"' --output-schema ~/.claude/skills/codex-review/review-schema.json -o "$snapshot/last.txt" - < "$snapshot/prompt.txt" > "$snapshot/review.txt" 2>&1
```

- **The prompt goes through a file, always.** Put in a shell argument, any double quote or `$(…)` in the intent or the findings would split it or run as a command (Codex round 3 of plan 0046). `-` makes `codex exec` read the prompt from stdin, which also meets the `< /dev/null` rule above.
- **The earlier findings come from the record,** once step 5's answers are in: `python3 -I ~/.claude/skills/codex-review/verdict.py --repo <repository> owed --base <base>` prints them, one per line with number, severity and title, or `none`. They are the blocking findings of every round on the branch that no later round has marked fixed and you have not rejected. One left out of the prompt, or that Codex gives no status, stays open: no round closes a finding by silence.
- **In a worktree-isolated session (EnterWorktree),** the harness refuses a command whose quoted text trips its git check, and `-c 'approval_policy="never"'` does: leave the flag out there. The approval mode then comes from Codex's configuration, and step 4 reads the effective one from the run's header. Measured 2026-09-27 (gakumas-supportcards): the form with the prompt inline was refused three times with "names git in a form too complex to verify", the stdin form ran to a verdict twice.

The run saves Codex's whole log to `"$snapshot/review.txt"`; step 4 reads the run's sandbox mode from its header. `--output-schema` hands Codex `review-schema.json`, beside this file, as the shape of its final answer: `earlier` (the `id` and `status` of each earlier finding), `findings` (`severity`, `title`, `evidence`, `fix`) and `verdict`. A new finding has no number there; step 4b gives it one, so two findings never share one. `-o` (`--output-last-message`) writes that answer alone to `"$snapshot/last.txt"`; step 4b reads the verdict and findings from that file, where no command output can imitate them. Codex's reasoning, and the prose around its findings, stay in the log.

**Keep the prompt and the output inside this review's snapshot, never at a fixed path in `$TMPDIR`.** Every session on the machine shares `$TMPDIR`, so a fixed name such as `$TMPDIR/codex-prompt.txt` can hold another session's prompt, for another project. The Write tool refuses to overwrite a file it has not read this session. If the Codex command then runs anyway, it reviews that other prompt, in that other snapshot, and sends that project's diff to OpenAI. The `grep` above stops it: a prompt that does not name this snapshot's `repo` path in full, as the template above does, is not this review's. Each Bash call is a fresh shell, so `$snapshot` is empty unless this command sets it again to the path step 2 created; the `[ -n "$snapshot" ]` refuses then, rather than relying on `/prompt.txt` not existing. A fresh `mktemp -d` per review gives each prompt a folder no one else writes. Start Codex only once the Write has reported success, never in the same turn as the Write: a command issued alongside it runs before you can see whether the Write failed. Measured 2026-10-29 (gmks-hif-final-stats): the session started Codex in the same turn as a Write that was refused, so a stale prompt from another session ran for a second, ran one `git diff` in that session's snapshot of a different project, and sent the diff out, before it was stopped.

**The round contract** (plan 0046) is there to cut rounds. A reviewer that reports findings one round at a time, or sends a guess as a finding, costs a round per finding: ten findings sent one per round cost eleven rounds, and the same ten sent together cost two. So it asks for everything at once, every site of each mistake, evidence or `UNVERIFIED`, and on later rounds a status for each earlier finding. The answer comes back as JSON in `review-schema.json`'s shape, which is what `verdict.py` (step 4b) reads: P1, P2 and an earlier finding marked `NOT FIXED` block, P3 and `UNVERIFIED` do not. `verdict.py` checks the shape again on its own, since a schema is a request to the model: any other shape is inconclusive. The same contract was reached independently by MulmoTerminal's reviewer (receptron/mulmoterminal#3590, findings without evidence demoted) and pstack's `interrogate` ("leave out anything you did not run").

Three things decide whether this call is worth anything:

- **State the intent.** A diff does not say what invariant it was protecting. Without it Codex reviews the code that is there against no standard, and returns style notes.
- **Ask what you actually fear**, not "review this". Generic prompts return generic prose. Name the thing: does the happy path still produce identical output, does a retry double-apply, does removing this guard swallow an error that should surface.
- **Force the verdict.** Without the contract you get an essay you cannot act on, and no way to tell a clean review from an inconclusive one. The schema makes the verdict a field with two values.

Codex's log is long; its answer is `last.txt`. When waiting for the run in the background, wait for the process to exit: Codex writes `last.txt` only at the end, and nothing in the log marks the end reliably, since Codex echoes the prompt into it and a command it runs can print anything. **A run that exits with no `last.txt`, or one that is not in the schema's shape, is inconclusive**, and step 7 reports it as inconclusive, never as LGTM. If the call outlives the harness's per-call ceiling, run it in the background rather than shortening the prompt.

### 4. Check the repository was not touched

First establish whether Codex could write at all. Step 4 exists for the day its read-only sandbox is not in force: a mistyped flag, or a CLI upgrade that stops enforcing it. Both are checked directly, with no need to read what Codex did:

```bash
rm -f "$snapshot/held.txt"
canaries=("$snapshot/repo/.codex-canary" "$snapshot/codex-canary")
awk 'b == 0 { if (/^OpenAI Codex v/) { b = 1; next } if ($0 == "Reading additional input from stdin...") next; exit 1 } /^--------$/ { n++; next } n == 1 { print } n == 2 { found = 1; exit } END { exit !found }' "$snapshot/review.txt" > "$snapshot/header.txt"; header=$?
(cd "$snapshot/repo" && codex sandbox -c 'sandbox_mode="read-only"' -- touch "${canaries[@]}") > "$snapshot/canary.txt" 2>&1 < /dev/null
held=yes
[ "$header" -eq 0 ] && grep -qx 'sandbox: read-only' "$snapshot/header.txt" && grep -qx 'approval: never' "$snapshot/header.txt" || held=no
[ "$(grep -c 'codex-canary: Operation not permitted' "$snapshot/canary.txt")" -eq "${#canaries[@]}" ] || held=no
for c in "${canaries[@]}"; do [ ! -e "$c" ] || held=no; done
[ "$held" = yes ] && echo "SANDBOX HELD" || echo "SANDBOX NOT SHOWN"
echo "$held" > "$snapshot/sandbox.txt"
```

- **The run's own header** names the mode its commands ran under. A wrong `--sandbox` value, or an approval mode that could let a command out, shows there.
  - **Which lines count:** only those between the log's first two `--------` lines, under its `OpenAI Codex v…` banner.
  - **What may come before the banner:** only the notice `Reading additional input from stdin...`, which `codex exec` prints first even with stdin from `/dev/null`, and which step 3's `2>&1` saves into the log. Any other line before the banner fails the check. Until 2026-11-23 the check required the banner on line 1, so every run printed `SANDBOX NOT SHOWN` (issue #68). `test_header_check.py`, beside this file, runs this exact `awk` against such logs.
  - **A missing header fails:** without that structure the header counts as absent, so lines the model writes later in the log cannot stand in for it.
- **The canary** runs `touch` under the same CLI's read-only sandbox, with no model involved. It writes once inside the snapshot and once beside it. Both must be refused with `Operation not permitted`, and neither file may exist.
  - **What was measured** on 2026-11-01 with codex-cli 0.150.1: read-only refused both writes, while `workspace-write` and `danger-full-access` made both files.
  - **Why `cd` rather than `-C`:** in that version, `codex sandbox -C <dir>` refuses to run without a `--permission-profile`.
  - **Why the CLI runs it, not Codex:** asked in a prompt to run the same `touch`, Codex answered "I'll run the exact command now" and then ran nothing. A canary that rests on the model's compliance proves nothing.

Then list every file in the repository whose content or metadata changed since the snapshot was taken, `.git` included, and compare its refs:

```bash
find <repository> -cnewer "$snapshot/started" -print > "$snapshot/written.txt" || exit 1
git -C <repository> for-each-ref --format='%(refname) %(objectname)' > "$snapshot/refs-after.txt" || exit 1
cat "$snapshot/written.txt"; diff "$snapshot/refs-before.txt" "$snapshot/refs-after.txt"
```

`-cnewer` compares the inode change time, which every write and every permission change updates: a commit, a ref, an edited, new or `chmod`ed file, tracked, untracked or ignored. A deleted file shows as its directory. The file system here (APFS) keeps nanosecond times, so a write just after the marker is not lost to rounding. What it cannot catch is a process that sets times back deliberately; the canary shows whether Codex could have.

**`SANDBOX HELD` is evidence, not proof.**
- **What it shows:** the run was configured read-only with no approvals, and the same CLI's read-only sandbox refused writes when tested.
- **What it cannot show:** that every command of that run was refused. The canary is a separate process, run afterwards.

So it never excuses an entry by itself. Each listed entry is one of two cases:
- **Explained:** on `SANDBOX HELD`, an entry that one of the kinds below explains, by its own evidence. Note it in the report with that evidence, for example "9 objects: the plugin's baseline, logged 14:59:57". It is not Codex's. A wrong excuse would then need two failures at once: the sandbox evidence wrong, and the write imitating a known writer.
- **Not explained:** any other entry you did not write, and every such entry on `SANDBOX NOT SHOWN`. It is Codex's: stop and report it to the user as an incident, before any finding, and step 4b records the round as one whose sandbox did not hold.

On `SANDBOX NOT SHOWN`, also say that the review ran without a proven sandbox, and which check failed, even with nothing listed; `header.txt` or `canary.txt` shows which.

Either way:
- **Do not undo anything on your own.** Name what changed (a ref, a commit and its author, a file). The global Git rules forbid rewriting history and deleting untracked files without the user's permission.
- **The findings still count.** A review whose reviewer wrote to the repository is still worth reading, but say that it was run that way.

The kinds of entry known to come from elsewhere:

- **Your own.** A `git status` or `git diff` run in the repository during the review may refresh `.git/index`, and anything you edited there yourself shows up too.
- **A process that polls the index.** An editor's git integration, or another session's `git status`, creates and removes `.git/index.lock` every few seconds. So `.git` itself, and sometimes `.git/index`, shows up with nothing else inside `.git` changed. (gakumas-supportcards, 2026-11-01: about 150 changes of `.git` in a 75-second watch, with only `index.lock` seen coming and going.)
- **The `security-guidance` plugin.** Where it is installed with its review on, it writes loose objects under `.git/objects/`, all unreferenced, and logs each write in `~/.claude/security/log.txt`:
  - **At each prompt** to the session, a background task's completion notice included, with uncommitted changes in the repository: its UserPromptSubmit hook runs `git stash create` on a copy of the index. That writes two commits titled "WIP on <branch>: …" and "index on <branch>: …", their trees and blobs, logged as `Captured git baseline: <the WIP commit's first 12 characters>`.
  - **At a turn's end,** with untracked files: its Stop hook's `git add -N` writes the empty blob `e69de29bb2d1d6434b8b29ae775ad8c2e48c5391`, at the time of a `Stop hook:` line.
  - **After a commit or push it reviews:** it keeps its own state in `.git/sg-reviewed-shas` and `.git/sg-reviewed-diffs`.

  (This repository, 2026-11-01, plugin 2.0.17.)

A ref that moved is an entry like the others: explained, say, by another session's commit on its own branch, which that branch's reflog shows, or not explained. Commit nothing on the branch under review while Codex runs.

Last, once every entry is judged, write step 4's result for step 4b. Name each ref that moved and that you explained in `refs-explained.txt`, one full name (`refs/heads/…`) per line; with none, leave the file empty:

```bash
: > "$snapshot/refs-explained.txt"   # or: printf '%s\n' refs/heads/<branch> > …
```

Then, **only with every entry of `written.txt` explained**, stamp it. The stamp is `yes` only on `SANDBOX HELD` and with no moved ref left unnamed:

```bash
diff "$snapshot/refs-before.txt" "$snapshot/refs-after.txt" > "$snapshot/refs.diff"; moved=$?
[ "$moved" -le 1 ] && sed -n 's/^[<>] \([^ ]*\) .*/\1/p' "$snapshot/refs.diff" | sort -u > "$snapshot/refs-moved.txt" &&
  [ "$(cat "$snapshot/sandbox.txt")" = yes ] && [ -f "$snapshot/refs-explained.txt" ] &&
  [ -z "$(grep -vxF -f "$snapshot/refs-explained.txt" "$snapshot/refs-moved.txt")" ] &&
  echo yes > "$snapshot/held.txt" || echo no > "$snapshot/held.txt"; cat "$snapshot/held.txt"
```

With an entry not explained, write `echo no > "$snapshot/held.txt"` instead. No `held.txt` at all counts as `no`, so a step 4 that stopped partway records a round that does not count.

### 4b. Record the verdict

Keep the round where a merge can check it, once Codex has exited and step 4 has written its result:

```bash
python3 -I ~/.claude/skills/codex-review/verdict.py --repo <repository> record --snapshot "$snapshot"
```

**It types nothing by hand.** Everything comes from the snapshot folder: the reviewed commit and whether the clone held uncommitted work from `repo`, the commit the diff starts from out of `base.txt`, whether Codex was asked for that whole diff from `prompt.txt`, step 4's result from `held.txt` (anything but `yes`, no file, or no `review.txt` beside it, is not held), and the answer from `last.txt`. It saves them with Codex's whole log in one SQLite file, `codex-review/rounds.db` in the repository's common git directory: shared by every worktree, never committed. A round is saved whole or not at all, and rows are only added, never changed.

**It prints the round's number (`R3`) and each finding with its own (`F12`),** numbered across the repository. An answer that is missing or not in the schema's shape is recorded as `INCONCLUSIVE`, with the reasons. The exit status says the round was saved, not that it passed. Run it for every round, a bad one included, and after `held.txt` is written: the same run is not recorded twice.

**A round counts towards a merge** only if it reviewed the whole branch diff, from a commit the merge target contains, over a clean commit, with its sandbox held and its answer in shape. `record` names what is missing. A round that does not count closes no finding, but what it found still has to be answered.

A repository with no commit yet has no round to record. `show --base <base>` prints the branch's rounds and where each finding stands; `show --round R3` prints one round's answer and log.

### 5. Evaluate every finding — this is the step that is not optional

For each one, in this order:

1. **Is it real?** Verify it against the code before accepting it. Codex cannot see the intent you did not write down. This step is also the security boundary, not only a quality one: Codex read repository contents that someone else may have written, and its findings arrive here as suggested edits. Untrusted content reaching your hands through a model is still untrusted content.
2. **Does it generalise?** If the finding names a class of mistake, fix the class. A one-site fix that leaves three identical sites is worse than the finding, because it looks handled.
3. **What does the fix break?** A suggestion that satisfies the finding and regresses a caller is not an improvement.
4. **What did it miss?** Read the diff yourself as well. Codex is a floor, not a ceiling.

Sort into MUST-FIX / VALID-NIT / FALSE-POSITIVE / DEFER. Apply the MUST-FIX items and the cheap nits. Answer every open finding in the record (`owed` lists them), so a merge can see nothing is left:

```bash
python3 -I ~/.claude/skills/codex-review/verdict.py --repo <repository> answer --base <base> --round R3 --finding F12 --fixed <commit>
python3 -I ~/.claude/skills/codex-review/verdict.py --repo <repository> answer --base <base> --round R3 --finding F12 --rejected "<why>"
```

- **`--fixed`** takes a commit on this branch after the reviewed one, so commit the fix first. It holds until a later round has that commit in front of it: from then on only that round's `FIXED` closes the finding.
- **`--rejected`** takes the same reason you write down below.
- **`--round`** is the round that raised the finding last: the one that found it, or a later one that marked it `NOT FIXED`, which opens it again and needs an answer of its own.

`answer` exits 3 when no round is on this branch's own commits.

**Where you disagree, write down why — and where.** In the report of step 7 always; additionally in the plan file's Decision Log when the change has one, since that is the copy that outlives the session. A rejection recorded nowhere comes back next time and gets rejected again with no more evidence than the first.

### 6. Re-run only if the logic moved

Material change to what the diff does → take a fresh snapshot and run steps 2 to 4b again, so the verdict covers what will actually ship and is recorded. Comment and naming changes → don't.

### 7. Run the repo's own gates, then report

Whatever the project's `CLAUDE.md` names — build, lint, typecheck, tests. Do not run a repo-wide formatter unless the repo is already format-clean; it rewrites unrelated files and turns a reviewable diff into an unreviewable one.

Then report, in one message:

- what was reviewed, and what was deliberately out of scope
- the Codex verdict and findings: each finding's number (from step 4b), severity, title and evidence (from `last.txt`, where there is one)
- step 4's result: `SANDBOX HELD` or `NOT SHOWN`, each listed entry with what explains it, and whether step 4b recorded the round as one that counts
- your evaluation: accepted, rejected with reasons, and anything Codex missed
- residual risk the change does *not* address
- gate results
- `python3 -I ~/.claude/skills/codex-review/verdict.py --repo <repository> check --base <base>; echo "check exit $?"`, and what it printed:
  - **0:** the branch's last round counts, and no finding of any of its rounds is open. The last round is the one on the commit nearest the branch's tip, on its own first-parent line, and of several on one commit the one that ended last.
  - **1:** it fails, and says why: the last round does not count, or the findings still open, or CHANGES REQUESTED with nothing blocking.
  - **3:** no round is on the branch's own commits. **2:** bad usage.

  It also counts the commits made since the reviewed one, which step 6 judges.

Then ask whether to commit. **Never commit, push, merge, or open a PR from this skill.** It is a gate, and a gate that also ships is not a gate.

## Honesty rules

- Findings you made are yours. Do not launder your own review through Codex's name — in the report or in a commit message.
- A Codex LGTM is a data point, not a permit. If your own reading found a MUST-FIX, say so and fix it; two reviewers agreeing on a bug still leaves the bug.
- Report an inconclusive run as inconclusive. A `codex exec` that produced no `last.txt` in the schema's shape did not return LGTM, and the difference is the whole reason for the contract in step 3.
- Distinguish "this change adds no new risk" from "this code is now safe". Pre-existing problems the diff does not touch get named, not implied away.

## When this repository is the subject

Reviewing a change to a Claude Code configuration is not a code review, and the questions have to change with it. Ask whether a new permission rule is anchored, whether a rule contradicts one already in the file, whether a documented invariant still matches what the settings actually do, and whether the change is enforced anywhere or is only prose. Codex has no way to guess that a `Bash(...)` pattern matches the whole command string — put it in the prompt.
