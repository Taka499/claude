# Plan: one place for how a Worker's deploy token is made

Issue #98. 2026-12-19. Asked for by the user that day, after gkms-tops went live.

## Goal

Five projects each describe the Cloudflare deploy token in their own guide, and the texts differ: one says Workers
Routes "Edit", two say "Write", one deploys first by hand, one releases first and lets that run fail. The user looked
for the rules in `docs/cloudflare.md`, which had only R2 entries.

## Changes

- `docs/cloudflare.md` § The token that deploys a Worker from CI: the order, the policies as the token form names them,
  what to avoid, R2, expiry, renaming.
- `CLAUDE.md` § Stack Notes: the pointer says the note covers the token.

Existing projects need no change: a token that keeps Workers Routes works, and holds more than it needs.

## Evidence

- **The order.** gkms-tops' guide, adopted from a sibling, named the finished token first and then had a release that was
  meant to fail and a deployment by hand. The user: "The gkms-tops doesn't exist until we made the first push. Your
  order in readme is wrong". In the corrected order, run 50440192681 (push to `main`, 03:54Z) created the Worker and
  `gkms-tops.tia.run`, and run 50440605673 (by hand, 03:58Z), after the user reported the token narrowed, passed.
- **Editor alone.** The roles page (dated 2026-11-25) says it is enough while the domain is unchanged; the second run
  shows it. That the token held nothing else then is the user's report ("All steps done"); no session can read it.
- **Names.** The token page (dated 2026-12-18) lists Read and Edit for a domain scope, the roles page says Write.
- **R2.** From gakumas-supportcards' guide: the update of 2026-10-04 published its data and not its images.
- **Renaming.** From gkms-hif-final-stats, whose Worker was renamed on 2026-10-29. It moved a token by hand then; that the
  widened token does it in this order follows from the roles page and has not been tried.

- **The template** "Edit Cloudflare Workers" holds Workers Scripts Write, KV Storage Write and Tail Read for the account, and
  Workers Routes Write for the zone (Cloudflare's token template page, read 2026-12-19).

## Review

Codex round 1 (R23), the whole branch, SANDBOX HELD. Three points, all fixed: a deploy that changes the domain needs the wide
token again, not only Workers Routes; the narrowed token cannot delete a renamed Worker's old one; and some statements
had no source or date.

## Verification

Links opened; the checks this repository runs on a pull request; a Codex review of the branch.
