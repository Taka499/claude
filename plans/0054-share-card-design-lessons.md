# Plan: interface and chart lessons from the gakumas share card

Issue #105.

## Goal

`Taka499/gakumas-rehearsal-automation` completed `docs/EXECPLAN_SHARE_COLUMN_CARD.md` on 2026-12-21: a statistics table that is always whole, and a click on one column of a live chart that copies a self-explanatory card of it (shipped in its v0.13.0). The user asked on 2026-12-22 to feed the design lessons back here.

## Changes

- `CLAUDE.md` § UI Design, four rules beside the one on UI copy: an action shows itself; what a view is for is visible without scrolling; whatever leaves the app explains itself; settle a look with rendered options. They hold for any interface, so they go in the file every project loads, one bullet each.
- `docs/rust.md` § GUI: egui panics on unreadable fonts; labels and overlays take pointer events; a `SidePanel` shrinks without a `ScrollArea`.
- `docs/rust.md` § Testing: laying out egui without a window; comparing rendered text pixel by pixel.
- `docs/rust.md` § Library-specific lessons: fonts in `plotters`; equally wide digits; asking the library for its plotting area.

All are additions. No existing rule changes.

Issue #104 collects lessons from another project for the same section of `CLAUDE.md`. Whichever merges second combines the two, and drops what says the same thing twice.

## Evidence

All from the gakumas repository, `docs/EXECPLAN_SHARE_COLUMN_CARD.md`:

- **An action shows itself:** the user reported that nobody found the right-click copy, and rejected a line of text explaining it: "a good UI should express by themselves how to use that". The accepted form is a copy mark, a column highlight and a thumbnail of the copied card.
- **Visible without scrolling:** users cropped screenshots without the last table row because they never noticed that the panel scrolled.
- **Leaves the app:** a cropped column did not say which line was the median, or what the numbers were.
- **Rendered options:** the card's layout was changed and undone twice from descriptions, then settled in one answer from mock-ups drawn with a real 770-run session, where the box covered only 18 to 26 % of the range.
- **Fonts:** milestones M1 and M1b, `docs/adr/0017`; the startup panic came from Codex review round R6 and was confirmed in the `epaint` 0.29.1 source.
- **egui events, panel width, plotting area:** Surprises & Discoveries, each with the test that fails without the fix.
- **Pixel comparison:** Codex review finding F3, and the letter "g" cut off at heading size 40.

## Verification

- Read the diff: every new paragraph names its source by bare project name and date, sits in the matching section and repeats no existing entry.
- `/codex-review` on the branch.
