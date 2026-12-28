# Plan: the attention page as HTML, three lanes by default, by goal one click away

Issue #111.

## Goal

The user, 2026-12-28, choosing between two mock-ups of the task-board's attention page: "Main B, but also keep A as a toggle switch from B. The time will answer which I look more often". They want the page to say what is going on, what has ended and what is waiting to go on. They avoid the GitHub board, and found the Markdown page "good, but not good enough".

The Markdown page's faults, from the issue:
1. **Finished work disappears.** "Since you last looked" counts from the user's last message in any session, so typing anywhere clears it.
2. **The queue is missing.** Todo is not on the page.
3. **An old report reads as current.** A project's `page_blocks` (in gkms-contest-ai, its daily report) stands beside the live lines and can contradict them.
4. **An answer nobody acts on is invisible.** On 2026-12-28 an answered job's work stayed in Triage for five hours.
5. **The Needs you table has 8 columns,** too many for a pane about 560 px wide.

## Decisions

- **D1. The format follows the page's name.** A `page` ending in `.html` is drawn as HTML; any other, `.htm` included, stays the Markdown page, unchanged, so a project that uses it now keeps it until it switches. The hooks and the out-of-date mark work for both. The drawn copy in `.git/task-board/` is kept per format (`page.md`, `page.html`): with one copy, a project that switched and whose first HTML draw failed would get its Markdown copy, whose titles are not escaped for HTML, marked stale or restored into the HTML page (Codex R35, F75).
- **D2. A goal is a GitHub milestone,** one per issue, native to the issue, shown on the board and settable on GitHub by hand. `file --goal NAME` sets it as an issue is filed; `goal N --name NAME` sets it on an open issue later, on the user's ask or on an issue the session filed or claimed, never on a stranger's issue. A name no milestone has is refused unless `--new` is given, so a typo does not start a second goal. An issue without one is listed under "No goal", last.
- **D3. Short titles are cut from the title,** not written a second time: the part before the first ` — `, `: ` or ` (`, where that leaves at least 12 characters, then at most 48 characters, cut at a word with "…". The whole title is the card's tooltip, and its number links to the issue. A job's question is shown whole: it is already one line of at most 120 characters.
- **D4. The pane.** MulmoTerminal's Files pane shows an `.html` file in its Preview and reloads it within about a second of a change on disk (MulmoTerminal 17.5.2, its guide's `features.md`). The helper redraws the page on every write step and in the main checkout's Stop hook, so the page needs no refresh of its own. The Preview runs scripts in an opaque origin (`sandbox="allow-scripts"`), where `localStorage` throws: the chosen view is kept in `localStorage` where it works, else in `window.name`, which survives a reload of the same frame. A script turns `Updated HH:MM` into `Updated HH:MM, n min ago`, so a page that stopped being drawn shows its age.
- **D5. Done covers a fixed period:** issues closed as completed since 00:00 yesterday, local time, jobs left out, grouped by goal. Answers, merges and the coordinator's calls and findings over the same period go in a closed "Log" line under the lanes, so they no longer vanish when the user types.
- **D6. Slots.** An optional `"slots": N` in `.task-board.json` says how many issues may run at once; Running then reads "n of N". Without it, Running reads "n".
- **D7. Waiting, in queue order:** Todo with no open blocker, in `ready`'s order (Priority, then oldest), numbered; then blocked Todo. Each says what it waits for: you (a job blocks it, highlighted), another issue (by number and short title), or a free slot (or "ready" while a slot is free). An issue in Triage whose blocking job is closed with an answer is listed after them, highlighted: "answered, not queued", fault 4. Queue and job state come from the board only.
- **D8. `page_blocks` on the HTML page** are shown last, closed, under "From the project, not from the board", as plain text: kept for a project that relies on them, apart from the live lanes (fault 3). The Markdown page keeps them where they are.
- **D9. Needs you, on top in both views:** one card per job, oldest first: the question, the options in one line each with the recommended one marked, what to type, what it holds up and how long it has waited. A malformed block is a card saying so. The warning above 7 open jobs stays.
- **D10. Ideas in Triage:** one closed line with their count; opened, their short titles.
- **D11. Views.** B, three lanes (Done, Running, Waiting), is the default; A, by goal, is one click away, each goal with what is running, next, waiting and done. Light and dark follow the system.

## Codex review (2026-12-28)

Round R35 on the whole branch: CHANGES REQUESTED, ten findings, the sandbox held. Each P1 and P2 was reproduced and fixed, with a test that a breakage turns red:
- **F75 (P1):** one drawn copy for both formats; now one per format (D1).
- **F76:** a link took `http://` too; now `https://` only, and nothing that could end the attribute.
- **F77:** open work in Needs you (put there by hand) or Done (reopened) was on no lane; now under Waiting, saying where it is. A test checks that every open issue is shown once.
- **F78:** a job closed by hand read as answered; now only one closed by the helper's answer.
- **F79:** a blocker of another repository was taken by its number for a local issue or job; now it keeps its own link and title, and only this repository's closed blockers are read.
- **F80:** milestones were read from one page of 100, and an entry without a title or state passed; now every page is read, and such an entry stops the step before anything is made.
- **F81:** `.htm` was drawn as HTML; now only `.html` (D1).
- **F82:** 00:00 yesterday took today's UTC offset, an hour off across a change of summer time; now that day's own.
- **F83:** the real-gh acceptance test's `skipUnless` had come to decorate a test helper.
- **F84 (P3), left:** the page's script assumes its own two views and buttons, which the page always has.

Round R36 on the fixes: F76, F79, F81, F82 and F83 fixed; four not yet, and one new, each fixed with a test:
- **F75:** a page whose symlink leads to a file of the other format could still take the other copy; the page's real path must now be of the format its name gives.
- **F77:** work under a Status option of the board's own, beyond the five, was on no lane; every open issue not placed is now listed with its Status.
- **F78:** a job read without a confirmed close (reopened since) still counted; it must now be closed, with a close time.
- **F80:** a blank milestone title, or one title both open and closed, passed; both now stop the step.
- **F85 (new):** the rewrite dropped what a malformed card holds up; it keeps it again.

## Changes

- `skills/task-board/page_html.py`: new, pure: the snapshot's rules (lanes, goals, what each item waits for, short titles) and the HTML.
- `skills/task-board/board.py`: `slots` in the config; milestones in the issue reads; closed issues of the period; the HTML snapshot; `draw` by format; `file --goal`, `goal`; the out-of-date mark for HTML.
- `skills/task-board/page_hook.py`: nothing format-specific expected; checked.
- `skills/task-board/SKILL.md` § The attention page and § Steps: the HTML page, goals, slots.
- Tests beside each.

## Verification

- `python3 -m unittest discover -s skills/task-board` passes; each new rule, broken once, turns a test red.
- The page drawn from a real board, looked at in a browser in both views, light and dark, at 560 px and 320 px.
- A follow-up filed for gkms-contest-ai to switch over: `page` to `coord/board.html`, its goals as milestones, `slots: 4`, and what to do with its `page_blocks`.
