# Plan: an R2 bulk upload retries a failed put

A lesson from the gakumas-supportcards plan that published skill card icons and sprite sheets for gkms-memomemo (2026-10-31), chosen by the user for capture at that plan's close-out.

## Goal

A bulk upload through `wrangler r2 object put` stopped on one transient API error, and the stack note on R2 had nothing about it.

## Change

`docs/cloudflare.md` § R2 object storage gets a new entry beside the two existing ones:
- **What:** a single put can fail with `500`, code 10500 "Internal authentication error", among good puts with the same login. It is not a login problem.
- **What to do:** retry the same put after short waits, which is safe because the put is idempotent and synchronous, and keep the upload order that makes a stop harmless.

## Evidence

In gakumas-supportcards, `docs/plans/EXECPLAN_SKILLCARD_DATA_AND_ICONS.md`:
- § Surprises & Discoveries: the failure and the consistent bucket.
- Decision K20: the retry, in `scripts/images/r2.py`, PR #72 there.
- Progress, 2026-10-31 17:21Z: the rerun with the retry finished all about 3,400 puts and the 39 sheets.

## Dropped from this plan (2026-12-22)

It was first written as plan 0036, with a second change: the `codex-review` skill's snapshot took its base from the local base branch, which can be behind its remote. The skill was rewritten before this merged. Its snapshot no longer fetches a base, and § 1 names `origin/develop`, after `git fetch`, as the base of a merge on GitHub. So that change is gone, and the number is new because 0036 was taken meanwhile.

## Verification

- Codex reviewed the first version on 2026-11-01. Its one finding was about the dropped change; it found that the Cloudflare entry stays within the evidence.
- `git diff origin/master...HEAD` shows the new entry and this file only.
