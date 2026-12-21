# Plan: interface design lessons from gkms-tops

## Goal

gkms-tops, a deck editor whose look is ported from the public `surisuririsu/gakumas-tools`, went live on 2026-12-19 and was finished on 2026-12-20. The user corrected its interface several times and asked on 2026-12-22 for the design lessons to go into this repository (#104).

## Changes

- `CLAUDE.md` § UI Design, since these hold for any interface:
  - UI copy: never the request, the reasons or the workings on the page. The rule there covered only text that repeats the layout.
  - A reference app: port from it, and name the parts that are one's own.
  - A value that something changed: the original, with each change behind it.
  - What to look at before calling UI work done.
- `docs/typescript.md` § Routing and static hosting, since these are about web pages:
  - state in the address;
  - what an exported picture has to carry.

Nothing is replaced: the first point narrows the existing copy rule, and the others are new.

## Evidence

All from gkms-tops, its plan's decision log and issues:

- **Copy** (2026-12-19): the user sent back a footnote as too wordy, a translation of their own request, and set the reference app's own short labels as the standard for all the texts. Every text written for the project was then cut.
- **Reference app** (2026-12-19): an idol filter of the session's own design was replaced by the reference's. Cards and pictures had been taken from another source, after a question to the user that rested on a wrong claim about it; they were replaced too.
- **Changed values** (2026-12-20): the text first marked changed words in blue. The user asked for a second colour for a second cause, then for the original value with signed changes behind it.
- **Address** (2026-12-19): the user noticed that the link could be had only from the share button, while the reference's address bar can be copied. The first version cleared the address after opening a link, to avoid the copies described in the note.
- **Picture** (2026-12-20): the user asked for a line naming the website, then for the deck's name and "Created via" with the address. A name of nearly 40 characters at 320 px was squeezed to a few characters a line in the first version, seen only in a picture made at that width.
- **`html2canvas`**: version 1.4.1's default canvas renderer implements no `filter` (its source, checked 2026-12-22); the one behind `foreignObjectRendering` leaves the styles to the browser. The default one does handle `box-shadow`.

Not included: lessons that are not about design (how rules taken from a request were misread, checks over all generated data, a browser with an empty profile for acceptance on a live page). They can be harvested separately.

## Verification

Read the diff: each entry stands on its own, names its source project only by its bare name, and contradicts no existing entry. `git diff --check` is clean.
