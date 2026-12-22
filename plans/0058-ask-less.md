# Plan: sessions ask the user less

## Goal

The user, 2026-12-22, in gkms-contest-ai: "Why there are so many questions asking me again and again and all those seems like jsut a tiny decisions whether to do or not to do? Can't you manage by yourself?", and: "the tools and the rules that we defined before that keeps every worker asking tiny questions, this should be removed." They had answered job #385 there with A: one pull request here for the task-board skill. This is that pull request, with the shared rules that asked in it too.

**What the asking cost,** counted there over 2026-11-15 to 12-22 (201 jobs for the user):
- **Decisions with a recommendation:** 69, of which 59 were answered as recommended. Of the other 10, 5 were about the game, the research or what the product is.
- **A review round's own questions** (no progress, or past ten rounds): 7 in 8 days, each answered "go on".
- **"MUST confirm with the user before persisting anything":** 4 jobs, two never answered, although each capture went in by a pull request the user merges.

## Changes

- **`skills/codex-review`**
  - `verdict.py begin` no longer stops for the user's answer after ten rounds, or after a round that closed none of its fixes; `--job` is gone from `begin`. At those points the session steps back instead: `begin` refuses the round after one that closed no fix, and the 11th, 21st and every tenth round after, until `--step-back FILE` gives the session's decision and its reasons. The decision is kept in a table of its own, `step_back`, which an older record gets at its next write, and `show` prints it with its round. Step 6 of the skill lists the choices: go on, change the approach, sort a finding again, ask the user, or stop.
  - A finding outside security, auth and data-loss that Codex raises again can be left or rejected again by the session, with its reason. In those three areas nothing changes: leaving one, or rejecting one raised again, takes the user's answer.
  - `check` is as strict as before: every finding settled, every commit read.
- **`skills/task-board`**
  - A message that begins with `BRIEF ` is not the user's words. MulmoTerminal pastes such a text into the prompt of a session that a script opens, and Claude Code records it as typed, so it could have answered a job.
  - "Since you last looked" counts from the user's last message in any session of the project, not only one in the main checkout.
  - Queueing out of Triage is allowed on a standing permission that a project's `CLAUDE.md` states, not only on the user's ask.
- **`CLAUDE.md`**
  - § General: inside the requested work, a choice that can be undone and has a clear best answer is the session's.
  - § Continuous Learning: a capture that goes in by a pull request or a branch needs no question first; the merge confirms it. Memory files still do.
- **`skills/harvest-session`** follows the second.

**What gets looser, plainly:** a review can run any number of rounds without the user hearing of it, each one costing a Codex run, though the 11th, the 21st and every tenth after, and the one after a round that counts and closed none of the fixes it was asked about, wait for a recorded step-back; and a session can dismiss, a second time and alone, a finding that Codex holds to, outside the three areas. In a project whose sessions merge their own branches, a captured lesson can also reach that project's documents without the user having seen it.

## Decision Log

- **2026-12-22, the user, on the first version of this pull request:** rather than remove the ten-round cap outright, "ask the agent to step back and re-assess if it gets into a rabbit hole, and then decide whether to proceed or seek for new solutions". Hence the step-back: a tool's refusal, not a rule to remember (global `CLAUDE.md` § Quality Gates), and a recorded decision rather than a note that scrolls by. The two signals are the ones the old stops used. The decision stays with the session; the user hears of it only where a finding turns on something they alone can settle.

## Settings, outside this repository

`~/.claude/settings.json` is untracked (ADR 0002). The first version of this plan left two of its problems to the user; on 2026-12-22 they asked for both to be fixed, and they were, in place:
- **The deny rule `Bash(git -C * push *-f*)`** also stopped a plain push of a branch whose name holds `-f`, such as `feature/deck-finder`, and `--follow-tags`. It is now `Bash(git -C * push -f*)` and `Bash(git -C * push * -f*)`, the shape of the rules for `git push` without `-C`. Matched with shell-style globs, both still stop `-f` first or last and the bundle `-fu`; `--force` and `--force-with-lease` stay under `Bash(git -C * push *--force*)`. As before, `-uf` and a `+` refspec after `-C` are left to the auto-mode rule on force pushes.
- **The auto-mode entry on gkms-contest-ai's merge script** named `integrate.sh <branch>` and then `--finish`, which that script no longer has (since 2026-12-21). It now names `integrate.sh --merge <branch>`, the one step that merges and pushes `develop`, closing the branch's issue only with `--last --closes N`, the gate's conditions as `tools/merge_gate.py` lists them, and `tools/merge_branch.py` and `tools/publish.py` among the files a session must not change without the user's approval.

## Verification

- `python3 -m unittest discover -s skills/codex-review` and `-s skills/task-board` pass.
- Each changed rule, put back or broken once, turns a test red. For the step-back, six breakages were tried, each red: the refusal off, either signal off, the table not added to an older record, the decision not kept, an empty decision taken.
