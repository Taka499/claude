# Plan: interface and chart lessons from the gakumas share card

Issue #105.

## Goal

`Taka499/gakumas-rehearsal-automation` completed `docs/EXECPLAN_SHARE_COLUMN_CARD.md` on 2026-12-21: a statistics table that is always whole, and a click on one column of a live chart that copies a self-explanatory card of it (shipped in its v0.13.0). The user asked on 2026-12-22 to feed the design lessons back here.

## Changes

- `CLAUDE.md` § UI Design, four rules beside the one on UI copy: an action shows itself; a summary is whole without scrolling; a result that leaves the app explains itself; settle a look with rendered options. They are not tied to one stack, so they go in the file every project loads, one bullet each. Each says where it does not apply (long content, photographs, devices without hover).
- `docs/rust.md` § GUI: egui panics on unreadable fonts; labels and overlays take pointer events; a `SidePanel` shrinks without a `ScrollArea`.
- `docs/rust.md` § Testing: laying out egui without a window; comparing rendered text pixel by pixel.
- `docs/rust.md` § Library-specific lessons: fonts in `plotters`; equally wide digits; asking the library for its plotting area.

All are additions. No existing rule changes.

Issue #104 (pull request #106, `plans/0054-harvest-gkms-tops-ui.md`) adds lessons from another project to the same section of `CLAUDE.md`. They do not contradict or repeat these; whichever merges second keeps both sets of bullets.

## Evidence

All from the public repository `Taka499/gakumas-rehearsal-automation` at its tag `v0.13.0`, `docs/EXECPLAN_SHARE_COLUMN_CARD.md`:

- **An action shows itself:** the user reported that nobody found the right-click copy, and rejected a line of text explaining it: "a good UI should express by themselves how to use that". The accepted form is a copy mark, a column highlight and a thumbnail of the copied card.
- **Whole without scrolling:** users cropped screenshots without the last table row because they never noticed that the panel scrolled.
- **Leaves the app:** a cropped column did not say which line was the median, or what the numbers were.
- **Rendered options:** the card's layout was changed twice from descriptions and put back, then settled in one answer from mock-ups drawn with a real 770-run session, where the box covered only 18 to 26 % of the range.
- **Fonts:** milestones M1 and M1b, `docs/adr/0017`; the feature selection and the replacement glyph read in the `plotters` 0.3.7 source (`Cargo.toml`, `src/style/font/`); the startup panic came from Codex review round R6 and was confirmed in the `epaint` 0.29.1 source.
- **egui events, panel width, plotting area:** Surprises & Discoveries, each with the test that fails without the fix.
- **Pixel comparison:** Codex review finding F3, and the letter "g" cut off at heading size 40.

## Verification

- Read the diff: every new paragraph names its source by bare project name and date, sits in the matching section and repeats no existing entry.
- `/codex-review` on the branch.
