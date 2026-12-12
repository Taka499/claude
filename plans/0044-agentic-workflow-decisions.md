# Plan: agentic workflow — merges on machine conditions, multi-agent loop port paused

Issue #76. Work items #77–#81.

## Goal

The user asked, on 2026-12-09, how to (1) bring the multi-agent development loop run in gkms-contest-ai into the harness so new projects get it, and (2) cut the time work waits on the user, with deterministic checks standing in where the user's approval adds only latency. An investigation of 2026-12-09..11 compared that loop, MulmoTerminal's own development and pstack (poteto's skill set for Cursor and Claude Code). The user decided on 2026-12-12. This plan records the decisions and the order; each step has its own issue, and the larger ones their own plan.

## Findings the decisions rest on

- **Merge approvals add latency, not catches.** In gkms-contest-ai, every merge approval over two weeks was answered "approve" unchanged, after waits that summed to hundreds of branch-hours. The defects were caught earlier, by the Codex review (changes requested in nearly every plan) and by the verify stamp. The user's answers that differed from a recommendation were all policy or domain choices, on decide jobs.
- **A merge condition held only in prose gets bent.** MulmoTerminal's repository (public, receptron/mulmoterminal, 2026-11-25..12-10): no branch protection, the merge condition stated to the agent; about a quarter of merges show no review evidence, some merged on red CI or mid-review, and defects surfaced after merge.
- **Three independent setups converge on two rules:** a verdict is bound to the exact code it covers (tree hash here, head sha in MulmoTerminal, `git patch-id` in pstack), and a review finding needs evidence (a run, a static proof or a quoted rule) or it does not block (MulmoTerminal #3590; pstack's `interrogate`).
- **Build on observed failures, not anticipated ones.** gkms-contest-ai's tools each answer a failure seen more than once; the harness rule on measuring checking costs (`CLAUDE.md` § Quality Gates) comes from that project too.

## Decisions (user, 2026-12-12)

- **D1 A:** a merge into `develop` needs no go from the user when verify is green on the merged tree, every Codex finding is answered, and no job is open on the issue.
- **D2:** the user's go stays for: harness, permission, hook or `.claude/` changes; anything published (a push to a public repository, public issue text, external messages); secrets, auth or credentials handling; the `develop` → `main` release.
- **D3 A:** opt-in per project through its own configuration; gkms-contest-ai first, then each new project at scaffold. Projects that do not opt in keep today's rule, so the change to `CLAUDE.md` is additive.
- **D4 A, D5 A, D6 A (for the port, when it resumes):** the loop ships as a skill with scripts in this repository, symlinked like the rest, with `scaffold-project` writing the hook blocks; gkms-contest-ai keeps its own scripts until the harness copy has run in one new project; the coordinator is a queue-keeper (spawns, relays, runs scripts), approving no plans and answering no worker's question.
- **D7:** no trial of BDD-style acceptance scenarios yet; revisit when an agent-built feature misses what was asked more than once.
- **D8:** the first project to receive the port is not named yet.
- **Paused:** the port itself (#81, in Triage). gkms-contest-ai is adjusting its coordinator loop first; the port starts from the adjusted loop.

## Steps

1. #77 — pre-push hook: a protected remote branch takes only a fast-forward from the same local branch (#75 A).
2. #78 — `/codex-review` contract: evidence or non-blocking; all findings at once; a machine-readable verdict bound to the diff hash.
3. #79 — the opt-in merge rule (D1–D3), after #77 and #78; first used through gkms-contest-ai's merge script, then measured for two weeks: defects found after merge, reverts, branch wait.
4. #81 — the port (paused).
5. #80 — `scaffold-project` and `project-template` write the opt-in for new projects.
6. Ongoing: a rule a script now enforces keeps one pointer line in prose, not its paragraph.
7. When #77–#80 are done: hand the user a ready-to-paste prompt for gkms-contest-ai's coordinator that explains the situation — the new merge rule and how to opt in, the review contract's verdict format its merge script can check, and that the port (#81) waits for its loop update. The user asked for this on 2026-12-12, so that the D1 change lands in that update once rather than twice. The harness sessions do not edit gkms-contest-ai themselves.

## Not doing, and when to revisit

| Not now | Revisit when |
|---|---|
| A TLA+ spec of the loop, or trace validation against its logs | a coordination race recurs after a fix |
| Hash-locked acceptance scenarios (BDD) | an agent-built feature misses what was asked, more than once |
| Enforcing the merge conditions in the global `reference-transaction` hook | an agent merges around the project's merge script |
| An "Enforced by:" line on every ADR and lesson | never as an inventory; when a lesson recurs, move it into a check and show the check fails on the old mistake |
| A canary `CLAUDE.md` in `project-template` | never as the mechanism; the template gets the opt-in and a pointer (#80) |
| Claude Approvals | the account moves to a Team or Enterprise plan and projects merge by PR |
| MulmoTerminal's dispatcher and review-loop pipeline | it persists its loop state and enforces its merge condition |
| pstack as a whole | ideas only: evidence-required findings (#78), patch-bound verdicts, deleting prose that changes no behaviour |
| "Done unless vetoed" timers | — (they never fired in gkms-contest-ai) |

## Verification

This item changes no behaviour. Check: issues #77–#81 exist on the board with the statuses above, #79 is blocked by #77 and #78, #80 by #79, and #81 sits in Triage.
