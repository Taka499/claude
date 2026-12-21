# Plan: sessions ask the user less

## Goal

The user, 2026-12-22, in gkms-contest-ai: "Why there are so many questions asking me again and again and all those seems like jsut a tiny decisions whether to do or not to do? Can't you manage by yourself?", and: "the tools and the rules that we defined before that keeps every worker asking tiny questions, this should be removed." They had answered job #385 there with A: one pull request here for the task-board skill. This is that pull request, with the shared rules that asked in it too.

**What the asking cost,** counted there over 2026-11-15 to 12-22 (201 jobs for the user):
- **Decisions with a recommendation:** 69, of which 59 were answered as recommended. Of the other 10, 5 were about the game, the research or what the product is.
- **A review round's own questions** (no progress, or past ten rounds): 7 in 8 days, each answered "go on".
- **"MUST confirm with the user before persisting anything":** 4 jobs, two never answered, although each capture went in by a pull request the user merges.

## Changes

- **`skills/codex-review`**
  - `verdict.py begin` has no limit of ten rounds, and no stop after a round that closed none of its fixes. It prints a note there and begins; `--job` is gone from `begin`.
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

**What gets looser, plainly:** a review can run any number of rounds without the user hearing of it, each one costing a Codex run; and a session can dismiss, a second time and alone, a finding that Codex holds to, outside the three areas. In a project whose sessions merge their own branches, a captured lesson can also reach that project's documents without the user having seen it.

## Left to the user

Settings are permissions, so none is changed here:
- `Bash(git -C * push *-f*)` also stops a plain push of a branch whose name holds `-f`, such as `feature/deck-finder`.
- `settings.json`'s automatic-mode text on merges describes gkms-contest-ai's merge script with a `--finish` step that it no longer has.

## Verification

- `python3 -m unittest discover -s skills/codex-review` and `-s skills/task-board` pass.
- Each changed rule, put back or broken once, turns a test red.
