# TypeScript / React / web frontend — distilled cross-project lessons

Extracted from `Taka499/ss-assist` on 2026-08-05. Rules here apply to any TS/web project unless the project's own `CLAUDE.md` overrides them.

## Data pipelines: treat generated data like compiled code

**Keep the human-editable source in version control and gitignore the machine-readable artifact.** A pipeline of `data-sources/*.csv` (committed) → `npm run build:data` → `data/*.json` (gitignored) → app code means data edits produce readable diffs, never merge-conflict on regenerated output, and CI regenerates the artifact before every build. Generated JSON is to CSV what `dist/` is to `src/` (ss-assist).

**Never let humans hand-author IDs in a spreadsheet if they can author labels instead.** The converter builds a reverse map from human labels to stable IDs, keyed as `"category:label"` (not just `label`) so the same word in two categories cannot collide. This keeps the CSV editable by a non-programmer while the runtime uses language-neutral IDs (ss-assist).

**Prefer opaque sequential IDs (`role-001`, `style-002`) over "meaningful" English slugs derived from another language.** Auto-romanization produces garbage, and inventing English names risks colliding with a future official localization. Sequential IDs are language-neutral and let you delete a whole transliteration dependency (ss-assist — this removed an entire planned milestone).

**Run schema validation as a separate pipeline step, not inside the converter.** `build:data` then `validate:data` (AJV + cross-file referential-integrity checks on IDs) means a bad row fails loudly in CI before the app builds, and the error message names the offending row. Investing in error message quality pays off every time a non-developer edits the data.

**Match your source filenames to whatever the upstream export tool produces.** Google Sheets exports as `"spreadsheet - sheet.csv"`; keeping inputs named exactly that lets a maintainer drag the download straight in without renaming. Removing a manual rename step removes a class of "why is my data stale" bugs (ss-assist).

**Watch out for `.gitignore` negation ordering when ignoring generated files by extension.** `data/*.json` also matches a committed source like `data/tags.src.json`, so an explicit `!data/tags.src.json` re-inclusion line is required. Ignore-by-glob plus one committed exception is a common and easy-to-miss trap.

**When adding an automated upstream sync, generate the committed intermediate format rather than the final artifact.** A scheduled job that regenerates the CSVs (and opens a PR) leaves the existing CSV→JSON pipeline untouched, keeps PR diffs human-reviewable, and requires zero app changes — the CSV just shifts from "hand-authored source of truth" to "generated, human-reviewed" (ss-assist).

## Bitmasks as a performance pattern

**Encode set membership as bit positions in a 32-bit int to make "does this set intersect that set" an O(1) `&`.** Build a lookup assigning each tag in a category a bit (0..31), then `(itemMask & requirementMask) !== 0` replaces array/Set scanning. In a combinatorial search over 20 items (1,140 3-item combinations) or 50 items (19,600), this is what makes the search interactive (ss-assist).

**Give each category its own independent 32-bit namespace and assert the 32-tag ceiling at build time.** JavaScript bitwise ops coerce to signed 32-bit; exceeding 32 members per namespace silently corrupts results. The lookup builder throws instead. Per-category namespaces also mean adding a tag to one category never renumbers another.

**Bitmasks cannot count — OR collapses duplicates — so use them only for pruning, never for final correctness.** A requirement like "2 Attackers and 1 Balancer" is invisible to a mask: two Attackers OR'd together are indistinguishable from one. The fix is a hybrid: bitmask pruning to shrink the candidate pool (measured at 50–75% reduction), then exact count-based validation on the surviving small combinations (ss-assist — this discovery forced a mid-project redesign).

**Validate your data model against *real* data before committing to a clever representation.** The counting requirement was found by reading the actual source CSV, not the spec; ~9 of 36 records needed it. Reading real data early was the difference between a design tweak and a rewrite (ss-assist).

**When pruning across multiple independent requirement sets, use union pruning, not intersection.** Keep any candidate relevant to *any* requirement; intersection pruning ("relevant to all") silently discards valid partial-coverage solutions. Correctness beats maximal pruning when the pruning check is already O(1) (ss-assist).

## Search, scoring, and optimization heuristics

**Prefer simulation over analytical calculation for "what is the impact of change X" scoring.** Rather than deriving impact formulas, run the real search before and after a hypothetical change and diff the results. It is slower but far more likely to be correct, and it stays correct when the underlying rules change (ss-assist).

**Lexicographic objectives with 100:1 weight gaps beat true multi-objective solvers for ranking UIs.** Weighting tier 1 at 1000×, tier 2 at 10×, tier 3 at 1× guarantees a lower tier can never override a higher one, gives explainable rankings, and needs no solver library. Verify the gap in tests by asserting the score of a tier-1 hit dwarfs any accumulation of tier-3 hits (ss-assist).

**Sort the most-constrained sub-problem first when doing DFS over assignments.** Assigning the hardest-to-satisfy item first prunes dead ends early; assigning easy ones first burns shared resources that the hard ones needed. The classic most-constrained-variable heuristic, and cheap to add.

**Skip exhaustive-search optimizations until profiling proves you need them.** The DFS shipped with no alpha-beta or branch-and-bound because realistic inputs stayed under ~10,000 nodes; a Top-K heap and greedy approximation were explicitly deferred until the UI revealed actual input sizes. Correctness before speed, and let the UI tell you where the bottleneck is (ss-assist).

**Return a flat result array with per-item metadata rather than pre-grouped structures.** Pre-grouping in the algorithm layer locks the UI into one layout; a flat list plus coverage metadata lets the view group, filter, or re-sort however it wants without touching the algorithm or its tests (ss-assist).

**Name your states precisely; ambiguous vocabulary becomes a bug.** Conflating "satisfiable" (requirements *can* be met) with "completable" (requirements *are* met right now, including gating conditions) produced wrong recommendations until the two were split. Define the distinction in a type or JSDoc comment, not just in your head (ss-assist).

**Separate what you *display* from what you *compute over*.** The UI showed disjoint, non-overlapping assignments for clarity, but the recommendation engine needed to consider *all* candidate assignments — feeding the display-filtered set into the engine silently truncated recommendations. Design this split up front (ss-assist).

**Only enumerate the thresholds that actually matter.** Iterating every milestone (10, 20, …, 90) and keeping the highest-scoring one recommended "level 90" when 70 sufficed. Restricting the candidate set to real thresholds and deduplicating to the *minimum* value achieving each outcome fixed both the correctness and the cost (ss-assist).

## Zustand + localStorage persistence

**One `persist` key per store, not one per state slice.** A design calling for four localStorage keys collapsed to two because Zustand's `persist` middleware assumes one key per store; this gave atomic writes and needed zero custom serialization. Namespace-prefix the keys (`ss-`) so multiple apps on the same origin don't collide (ss-assist).

**Always set `version` and a `migrate` function before you ever rename a persisted field.** Renaming a persisted key across a large refactor was safe purely because a `version: 0 → 1` migrate hook rewrote the key on load. Without it, every existing user silently loses their saved state (ss-assist).

**Use `partialize` to persist only data, never functions or derived state.** The language store persists `{ lang }` only, excluding the `t()` helper it also exposes. Serializing functions is at best wasted bytes and at worst a stale-closure bug after a deploy.

**Persisted state is a long-lived compatibility surface — build an escape hatch early.** A user hit a state where stale localStorage data from testing blocked normal interaction; the fix was shipping a visible "Clear selection" button. Assume some fraction of users are stuck on state written by an older build (ss-assist).

**Expose stores on `window` in development, gated on `import.meta.env.DEV`.** Being able to poke state from the DevTools console during manual testing is disproportionately useful. The env gate keeps it out of the production bundle (ss-assist).

## Routing and static hosting

**For a small SPA on a static host, hash routing in ~15 lines beats a router dependency.** Listen for `hashchange`, derive a page key from `location.hash.slice(1)`, and `switch` on it; navigate by assigning `window.location.hash`. Zero bundle cost, zero server rewrite rules, works offline, and there is no 404 on deep links because the server never sees the path (ss-assist).

**Call the hash handler once on mount, not just on the `hashchange` event.** `hashchange` does not fire for the initial page load, so a user landing directly on `#/results` gets the default page unless you invoke the handler immediately inside the same `useEffect` (ss-assist).

**Reset scroll position manually on navigation.** Hash navigation without a router does not scroll to top; pair each hash assignment with `window.scrollTo(0, 0)`. Routers do this for you, so it's a common regression when you drop one.

**Set Vite's `base` to the repo subpath when deploying to project-scoped GitHub Pages.** `base: '/<repo>/'` in `vite.config.ts` is required for asset URLs to resolve under `user.github.io/<repo>/`; forgetting it produces a blank page with 404s on the JS bundle.

**Where the page's state is worth sharing, keep it in the address, not only behind a share button.** People copy the address bar. Write the state there as it is edited with `history.replaceState`, which adds no step to Back. Browsers limit how often it may be called, as while typing or dragging: some throw a `SecurityError`, Chromium drops the call without one. So group rapid edits, catch the error, and after the last one compare `location` with what was written, and write it again if it differs. Three things follow (gkms-tops, 2026-12-19):
- *After `#`, the state is not sent to the server.*
- *A link already sent cannot be called back.* Put a version number first in the text and keep reading every older version. Leave out what the page can work out itself, so that a corrected rule also corrects old links.
- *If the page also saves such states in the browser,* a reload looks like someone else's link and saves a copy each time. Keep the saved entry's id in `history.state`: a reload or Back has it, a pasted link does not.

**A picture the page exports travels without the page, so put on it what the page around it said:** the item's own name, and `Created via <address>`. Show that line only in the picture. With `html2canvas`, `onclone` can set an attribute on the copied document, and the CSS keys on it; the same attribute can hold the picture to the light theme. The default renderer of version 1.4.1 (without `foreignObjectRendering`) ignores CSS `filter`, so dim an image with `opacity` over black instead. Look at a picture made at 320 px too: a long name beside the address was squeezed into a column until the line could wrap (gkms-tops, 2026-12-20).

## TypeScript strict-mode practices

**Turn on `noUnusedLocals` and `noUnusedParameters` alongside `strict`, and prefix intentionally-unused params with `_`.** The underscore convention preserves a public signature you want to keep, and is self-documenting — strictly better than an `eslint-disable` comment (ss-assist).

**Run `type-check` in CI from day one, or errors accumulate invisibly.** A pre-existing unused-parameter error survived an entire implementation phase because nothing ever ran `tsc --noEmit`. Keep `"type-check": "tsc --noEmit"` separate from the build so it can run fast and independently (ss-assist).

**When a hand-written type in a shared `types/` file diverges from a working implementation's type, change the type to match the implementation.** The implementation is tested and running; the declaration was a draft. Forcing the implementation to fit a stale contract is more expensive than editing the declaration (ss-assist).

**But keep two intentionally different shapes when each is right for its layer — bridge with a small adapter.** The algorithm layer used ID arrays for speed; the view layer wanted hydrated objects for rendering. A ~15-line `transformCombination()` preserved both designs. The judgment call vs. the previous item: unify when one shape is simply stale, adapt when both are genuinely correct for their context (ss-assist).

**Import complex types from the module that implements them, not from a central spec file.** A `BitmaskLookup` declared as `Record<string, number>` in `types/index.ts` conflicted with the real `Map<string, BitPosition>` in `bitmask.ts`. The implementation's type is the one that is actually exercised (ss-assist).

**Inline `import("./types").Foo` type references break circular-import cycles between a module and its type file.** Works cleanly with TypeScript's module resolution and costs nothing at runtime (ss-assist).

**`Object.values()` over a dictionary-typed object frequently loses its element type — annotate the callback parameter explicitly.** `Object.values(tags).forEach((arr: TagEntry[]) => …)` is both a fix for implicit-`any` errors and clearer to read.

**Pass dependencies as function parameters instead of importing module-level singletons.** Refactoring scoring functions to take a `bitmaskLookup` argument rather than calling a global getter made unit tests fast and independent — tests build a tiny fixture instead of booting the whole data-loading layer. The single highest-leverage testability change in the source repo (ss-assist, 2025-11-07).

## Vite + Vitest configuration

**Import `defineConfig` from `vitest/config`, not `vite`, when putting `test` config in `vite.config.ts`.** Vite's `UserConfig` type has no `test` property, producing TS2769; `vitest/config` re-exports everything Vite does with the type extended. Vite ignores the `test` block during production builds, so one file serves both (ss-assist).

**Create `src/vite-env.d.ts` with `/// <reference types="vite/client" />` or `import.meta.env` won't type-check.** Standard scaffolding that's easy to lose when a project is set up by hand rather than via `npm create vite`.

**Choose `jsdom` over `node` as the Vitest environment as soon as any code touches browser APIs.** Store code using `localStorage` needs it even before you write a single component test, and it avoids a migration later (ss-assist).

**Keep path aliases defined in both `tsconfig.json` `paths` and `vite.config.ts` `resolve.alias`.** TypeScript uses the former for type resolution and Vite uses the latter for bundling; defining only one gives you either red squiggles or a runtime module-not-found. Vitest inherits the Vite aliases automatically.

**Use a separate `tsconfig.node.json` (with `composite: true`, referenced from the root config) for build scripts and config files.** App code compiles with DOM libs and `noEmit`; `vite.config.ts` and `scripts/**` run in Node and need different settings. `"references"` keeps them as one project graph.

**In a `"type": "module"` package, detect direct execution with `` import.meta.url === `file://${process.argv[1]}` ``.** The CommonJS `require.main === module` idiom is unavailable, and this bites every time a script needs to be both importable and runnable (ss-assist).

**`tsx` is enough to run TypeScript build scripts — you don't need a second language runtime.** The source project deliberately wrote its scraping/image pipeline in TypeScript (native `fetch`, `cheerio`, `sharp`) rather than Python, to avoid forcing contributors onto two runtimes and two package managers (ss-assist).

## Testing strategy

**Co-locate unit tests as `foo.test.ts` next to `foo.ts`.** Tests move and get deleted with the code they cover, imports stay relative and short, and coverage gaps are visible in the file listing (ss-assist).

**Load the real data files in integration tests, not just mocks.** Doing so caught data-structure mismatches that fixture-only tests would have missed, and validated the full load→index→query pipeline. Pair with a `resetData()` helper in `beforeEach`/`afterEach` so module-level singleton caches don't leak between tests (ss-assist).

**If a module caches state in module scope, export a reset function purely for tests.** Singleton loaders are convenient and fine — but untestable without an explicit escape hatch.

**Keep a small set of runnable integration scripts alongside the unit tests.** Scripts run via `tsx` against real data, printing scenario results and timings — cheap end-to-end smoke tests and a benchmark harness in one, without a heavyweight e2e framework (ss-assist).

**Test the explicitly-adversarial cases for any counting or set logic: all-same, all-different, empty input, and "just barely insufficient."** These four shapes caught real bugs in count validation; happy-path tests found none of them (ss-assist).

**For generated data, commit a snapshot of the published outputs and gate updates on it — don't recompute both sides.** A data-update gate that scores the old and the new generated records with the current engine and config can never fail for an unchanged record (see `docs/testing.md` § Verify the test actually fails). Have the generator also write what the app publishes per record — a hash of the record plus its derived numbers, one record per line so the diff reads as the list of what moved — commit it, and let the check compare a fresh computation with the snapshot at a git ref: unchanged hash must mean unchanged numbers; new, removed and withheld records are free. A deliberate engine or config change fails it by design and is resolved by reviewing the listed moves and committing the regenerated snapshot. Blind spot to cover with unit tests and goldens over frozen inputs: a parser change alters the record, hence the hash, and passes (gakumas-supportcards).

**Automated tests will not find your UX bugs — schedule manual testing as a distinct step.** Five significant usability defects shipped past a green 156-test suite and were only found by a human using the app (ss-assist).

**Build and visually verify components in an isolated scratch page before wiring them into real pages.** A throwaway page rendering every component in every state (normal/highlighted/dimmed/error, each language) makes iteration much faster than testing inside page context — a poor-man's Storybook worth the ~70 lines. Move such pages to an `_examples/` folder with a README rather than deleting them (ss-assist).

## GitHub Pages deployment via Actions

**Deploy with the official `actions/upload-pages-artifact` + `actions/deploy-pages` pair and OIDC, not by pushing to a `gh-pages` branch.** Required job permissions are `contents: read`, `pages: write`, `id-token: write`, with a two-job build→deploy split and the deploy job declaring `environment: github-pages`. No deploy keys or PATs to rotate (ss-assist).

**Add `concurrency: { group: 'pages', cancel-in-progress: true }`.** Pages allows one deployment at a time; without this, rapid merges queue up and can deploy out of order.

**Put the data-generation step in the deploy workflow, before the build.** `npm ci` → `build:data` → `validate:data` → `vite build` → upload. This is what makes gitignoring generated data safe: the artifact provably exists at deploy time and a schema violation fails the deploy rather than shipping broken data.

**Always include `workflow_dispatch` alongside your push/tag triggers.** Being able to redeploy from the Actions tab without inventing a commit or tag is worth the one line, especially when the real trigger is narrow.

**Use `paths:` filters so a docs-only or refactor-only commit doesn't burn a deploy.** Only redeploy when build inputs (package.json, data sources, i18n, public assets) change.

**`actions/checkout` needs `lfs: true` when any build input is stored in Git LFS.** Without it you get LFS pointer text files instead of the real binaries, and the failure mode is broken images in production rather than a build error (ss-assist tracks PNGs via `.gitattributes`).

**Automate the release chore with a one-line npm script.** `"release": "git push origin develop --tags && gh pr create --base main --head develop --fill"` combined with `npm version patch|minor|major` removes every manual step between "I'm done" and "there's a reviewable release PR."

**For bot-authored data updates, open a PR — don't push directly.** `peter-evans/create-pull-request` with a fixed `branch:` and `delete-branch: true` keeps re-runs idempotent (it updates the existing PR instead of opening a new one each week). Constrain `add-paths:` so the bot can only touch data directories (ss-assist). With the default `GITHUB_TOKEN` that PR runs no checks — run the gates in the job instead (`docs/github-actions.md` § Automated jobs: the built-in token and the schedule).

**Encode "nothing changed" as a distinct exit code from your sync script and branch on it in the workflow.** Exit 2 for no-changes, 0 for changes, anything else for real failure; the workflow maps that to a `has_changes` output guarding every later step. This distinguishes "quiet week" from "the scraper broke," which a boolean or an empty diff cannot (ss-assist).

**Write multi-line PR bodies to a file and use `--body-file` / `body-path`.** Interpolating multi-line strings through `$GITHUB_OUTPUT` is fragile; a temp file is not. Include a human review checklist in generated PR bodies so the reviewer knows what a bot cannot verify.

**Chain workflows on `pull_request: types: [closed]` with a `merged == true` guard for automated promotion.** A `closed` event fires on both merge and abandon; `if: github.event.pull_request.merged == true` is mandatory. Also check whether the target PR already exists before creating it, so repeated triggers are idempotent (ss-assist). This never fires when the merge was made with `GITHUB_TOKEN` — call the next workflow with `workflow_call` instead (`docs/github-actions.md` § Automated jobs: the built-in token and the schedule).

## Cloudflare Workers deployment

**A wrangler environment inherits the top-level `routes`, custom domains included.** An `[env.<name>]` without its own `routes` line, deployed, offers to move the production hostname onto the new Worker ("Update them to point to this script instead? (Y/n)") — Y takes production down. `wrangler deploy --dry-run` warns about it ("inherits the top-level `routes` configuration"), which is only useful if the warning is read (global `CLAUDE.md` § Debugging). Give every non-production environment `routes = []` (or its own routes), and pin it with a test that parses `wrangler.toml` with `Bun.TOML.parse` and requires every `env.*` table to declare `routes` (nudge, 2026-09-24; `vars` are not inherited, `routes` are).

## Package manager for a repository worked on from several worktrees

**npm stays the default. Start a new repository on pnpm when it will be worked on from several git worktrees at once.** npm keeps a separate copy of every package in each checkout's `node_modules`, so every worktree pays for the whole tree again. In pnpm's words: "When using npm, if you have 100 projects using a dependency, you will have 100 copies of that dependency saved on disk." pnpm keeps one content-addressable store. On macOS its default import method clones each package from that store into the project (per pnpm's docs: clone, then hardlink, then copy). A clone is copy-on-write: it takes no disk space until a file changes, and changing one copy leaves the others alone. Measured: pnpm 12.15.0 printed "Packages are cloned from the content-addressable store to the virtual store", and the same file in two projects had separate inodes with a link count of 1, so they were clones, not hard links. Bun's docs give `clonefile` from its global cache as its default backend on macOS, so Bun suits a project that runs on Bun anyway (§ Bun install and tooling traps). Existing npm projects need not move: the saving matters for a large dependency tree, not for a handful of dev tools (raised by gkms-contest-ai, 2026-10-26, which runs up to three sessions in worktrees of one repository).

**Under the Claude Code sandbox, pnpm needs `XDG_RUNTIME_DIR` to install at all, and an explicit `storeDir` to share its store reliably.** pnpm keeps its store locks in `$XDG_RUNTIME_DIR`, or in `/tmp` when that is unset, and the sandbox does not let commands write `/tmp`. Measured with pnpm 12.15.0 in Claude Code 2.1.310: with default settings, and again with only the store set, the install stopped with `ERR_PNPM_STORE_DIR_OPEN_OPERATION_LOCK` ("Failed to open the store operation lock … Operation not permitted"). Its default store, `~/Library/pnpm/store`, is outside what sandboxed commands may write too. pnpm then picks the store itself: in the measurement a writable directory above the project (`$TMPDIR`, for a project inside it). For a project with no writable directory above it, pnpm's docs give a store inside the project, `node_modules/.pnpm-store`, which means one store per worktree and nothing shared. Set:
- `XDG_RUNTIME_DIR`, a directory you own (mode 700) that sandboxed commands may write. Every process that shares the store must see the same value: pnpm processes wait for each other only when they share the lock directory.
- `storeDir` (recommended), in the global `~/Library/Preferences/pnpm/config.yaml` or as the `pnpm_config_store_dir` environment variable. Give it one persistent absolute path that sandboxed commands may write (`sandbox.filesystem.allowWrite`), on the same volume as the checkouts; on another volume pnpm copies instead of cloning. Do not set it in the project's `pnpm-workspace.yaml`, since it is a machine path. Do not build it from `$TMPDIR` either: sandboxed and unsandboxed commands get different values of it, so they would use two stores.

Measured with both set: installs in two directories were cloned from one store, and `pnpm_config_store_dir` worked the same as `--store-dir`. The measurement covers one small dependency, so the disk saved on a real tree is not measured.

**Leave pnpm's global virtual store off.** `virtualStoreType: global` (spelled `enableGlobalVirtualStore: true` before v11.23.0) is what pnpm's git-worktrees guide offers for parallel agents: each worktree's `node_modules` holds only symlinks into one shared directory. It is experimental and off by default, and pnpm warns: "Do not use one writable pnpm store for mutually untrusted agents or users." Under this harness every sandboxed session could write that directory, while a dev server or any other command run outside the sandbox executes its code there, which `docs/claude-code.md` § Code that runs outside the sandbox rules out. The default layout instead clones each package into the worktree at install, so a change to the store afterwards leaves the worktree's existing files as they are. The store is still shared, though, so every later install trusts it.

**pnpm 11 and later refuse unreviewed dependency build scripts.** `strictDepBuilds` is on by default: an install exits non-zero while any dependency has a build (postinstall) script that `allowBuilds` in `pnpm-workspace.yaml` does not list. pnpm adds a placeholder entry for each one; set it to `true` or `false`, or use `pnpm approve-builds`, and commit the decision. A second guard is on by default too, `minimumReleaseAge` of 1440 minutes: pnpm prefers versions at least a day old and, unless you set the value yourself, falls back to a newer one when nothing in the range qualifies. Keep both on (pnpm docs, read 2026-10-26).

## Bun install and tooling traps

**`bun install`/`bun add` can hang forever at "Resolving dependencies" after an earlier install was interrupted.** Verbose output shows `304 Not Modified` for the first manifest and then no further request. Pointing `BUN_INSTALL_CACHE_DIR` at an empty directory fixes it; the same run then completes in about a second (bun 1.3.5, three occurrences, nudge 2026-09-23).

**macOS ships no `timeout` command** (GNU coreutils provides one if installed, as `gtimeout` or as `timeout` on a `gnubin` PATH — so do not rely on either its absence or its presence). `timeout 90 bun …` fails with "command not found", and in a chained or silenced command that looks like the guarded command simply did nothing. Use `perl -e 'alarm 90; exec @ARGV' bun …` (exit status 142 when the alarm fires).

**`new Bun.Glob(pattern).scan()` skips hidden directories such as `.github` unless you pass `dot: true`.** A test that scanned `.github/workflows/*.yml` without it found zero files; its loop body never ran, so without a guard it would have passed while checking nothing. Any test that iterates over scanned files should first assert the set is non-empty (`expect(files.length).toBeGreaterThan(0)`) — that assertion is what caught this. Match `*.{yml,yaml}` too: GitHub accepts both extensions for workflows and `action.yml`. `Bun.YAML.parse` and `Bun.TOML.parse` are both built in, so such checks need no dependency (bun 1.3.5, nudge, 2026-09-24).

## Internationalization

**Resolve translations with a per-key fallback to a single designated base locale, and log a warning when even that misses.** Traversing the dotted key path and, on any `undefined`, re-traversing against the base locale keeps a partially-translated locale usable instead of rendering blank UI; returning the raw key as a last resort makes gaps visible in the running app (ss-assist).

**Store display strings as a `Record<Language, string>` on the entity and read it as `entity.name[lang] ?? entity.name[baseLang]`.** For a bounded dataset this beats maintaining a parallel key→string translation table, because a new entity cannot be added without its names, and there is no key to typo.

**Keep the base locale's strings inline in the data and only ship override files for other locales.** This halves the translation surface and makes "which strings are actually translated" answerable by file size.

**A homegrown `t()` with `{{param}}` regex interpolation is ~40 lines and often enough.** Full i18n libraries buy pluralization rules, ICU message format, and lazy locale loading — if you need none of those, the dependency is not worth it. Migrate only when a real requirement appears.

**Update `document.documentElement.lang` and `document.title` in an effect keyed on the language.** Easy to forget in a client-rendered SPA, and it affects screen readers, browser translation prompts, and font fallback selection.

**Declare per-script font stacks and select them by language.** Japanese, Simplified Chinese, and Traditional Chinese need *different* fonts for the same Unicode codepoints (Noto Sans JP / SC / TC); a single CJK font renders some glyphs in the wrong regional form. Configure them as named Tailwind `fontFamily` entries and apply by active language.

**Verify UTF-8 encoding explicitly when tooling writes CJK or emoji source files.** Repeated across three phases of the source project: files written programmatically came out mis-encoded (mojibake in Japanese strings, mangled emoji literals), and iconv round-tripping failed to recover them. Check with `file -I` and rewrite via a heredoc if wrong (ss-assist).

## Refactoring at scale

**Refactor in dependency order: types → data → algorithms → state → components → tests → docs.** Starting from type definitions means the compiler enumerates the remaining work for you; a ~900-occurrence rename across 29 files stayed tractable because each step's errors pointed at the next step (ss-assist).

**Expect the true scope of a rename to exceed your grep-based estimate by ~30%.** The estimate was "700+", the reality "~900+", and several files were only discovered when type errors surfaced them. Rely on the type checker rather than the initial search to define "done."

**Prefer an AST-aware or reviewed edit over `sed` for identifier renames.** Bulk `sed` produced `comcommission` from overlapping patterns. Type-checking caught it, but nothing would have caught the same class of error inside a string literal or comment.

**Use `git mv` for file renames so `git log --follow` still works.** Free to do, impossible to retrofit, and it's what lets you bisect through a rename six months later.

**Ship user-visible fixes separately from and ahead of the internal refactor.** Translation/label files are leaf nodes with no dependents — they can go out immediately while the risky internal rename is planned carefully. Two commits, two rollback points (ss-assist).

**Land a placeholder to unblock the layer above you while you resolve a hard problem below.** Shipping a stub page let the entire navigation shell be built and validated while type conflicts in the analysis library were worked out separately (ss-assist).

**Keep the old implementation alongside the new one during a migration, and prove equivalence with a test.** A new multi-input search function was validated by asserting it returns identical results to the old single-input function when given one input — turning "is this a safe superset?" from a hope into a test (ss-assist).

## React specifics

**Gate expensive analysis effects on a cheap precondition instead of running them every render.** Check `selectedIds.length > 0` before invoking a search and wrap the analysis in `useCallback` with an explicit dependency list; running it unconditionally in `useEffect` causes re-render churn (ss-assist).

**Load async app data once at the root behind an explicit loading state, with an `isDataLoaded()` guard for re-entry.** Every page can then assume data exists, and remounting a page after client-side navigation doesn't re-fetch. Handle the rejection path — a caught error that leaves `isLoading` true forever is an invisible white screen.

**Build small stateless presentational components (badge, chip, avatar) first, then compose feature components from them.** Three atomic components (~40 lines each) were reused across six feature components and five pages with zero modifications during integration — the clearest signal that the seam was drawn in the right place (ss-assist).

**Split a many-control workflow into separate pages rather than one page with tabs.** A clearer linear flow, and with hash routing this costs nothing (ss-assist).

**Give analytics a typed wrapper module that fails silently.** A single `trackEvent()` that checks `typeof window !== 'undefined'`, checks the vendor global exists, and swallows exceptions means a blocked analytics script can never break the app; `declare global { interface Window { … } }` keeps call sites type-checked (ss-assist).

**Give strategic-decision UIs grouping + visual tags + a grid, not a flat ranked list.** Users could not tell which recommendations were interchangeable until the list was grouped by category with color-coded attribute pills. A ranked list answers "what's best"; users also need "what are my equivalent options" (ss-assist).

## Lint & static-analysis policy

Adopted from the article's reference configs (isamu/claude + receptron/MulmoTerminal `eslint.config.js` + receptron/MulmoClaude `eslint.config.mjs`, pinned 2026-07-26), which the whole no-human-review workflow rests on. Tune numbers per project, keep the structure.

**Pick the linter by the project's TypeScript major version; both paths enforce the same policy.** On TypeScript ≤ 6, use ESLint with typescript-eslint as described below — existing projects stay there, and nothing here asks them to migrate. On TypeScript 7, use Oxlint with tsgolint (§ Oxlint path, at the end of this section): the `typescript@7` npm package is the native compiler and ships no JavaScript API, so typescript-eslint (peer range `<6.1.0` as of typescript-eslint 8.70) and `eslint-plugin-sonarjs` crash on load with `Cannot read properties of undefined (reading 'Intrinsic')` from `ts-api-utils`. TypeScript 6.0 is the last release with that API, so a project that needs the full ESLint gate today pins `typescript@~6.0` (tilde: a 6.1 would fall outside typescript-eslint's range). Everything in this section except the tool names applies to both paths (nudge, 2026-09-23).

**Size and complexity limits are lint errors, not review comments.** Baseline: `max-lines-per-function` 60 (50 when stricter), `complexity` 20 (15 when stricter), `max-depth` 4, `max-nested-callbacks` 4, `max-params` warn 6. Add `eslint-plugin-sonarjs` with `cognitive-complexity` at error (threshold 15) — closer to human readability than cyclomatic complexity. An agent doesn't argue with strictness; it just fixes the finding, so the social cost that used to cap lint severity is gone.

**Preset stack: `tseslint.configs.strict` (not `recommended`), plus `sonarjs.configs.recommended` and `security.configs.recommended` — for sonarjs/security, recommended IS the maximum; there is no strict tier.** The tseslint strict-vs-recommended delta is exactly the "works now, hurts later" class: `any`, non-null assertions.

**Close the type escape hatches as errors: `no-explicit-any`, `no-non-null-assertion`, `consistent-type-assertions`.** Pair with the conduct rules: no `as` casts (write type guards `const isXxx = (x: unknown): x is T => …`), derive types via `z.infer<typeof schema>` instead of duplicating them, and never silence errors with `eslint-disable`/`@ts-ignore` (see global CLAUDE.md § Quality Gates). Agents take the shortest path to a green build, and `@ts-ignore` is the shortest path — leaving it open silently shrinks what the type system guards.

**Exceptions live in the config file with a reason per entry and a removal condition, never inline.** e.g. a scoped-CSS allowlist where each file has a one-line justification (`// @keyframes — spinner ring`) and the header says "delete the entry when the reason goes away"; a `max-params` kept at warn with a comment naming its one intentional offender and the condition for flipping to error. Six months later you can re-judge every exception; inline disables make that impossible.

**Type-aware linting (`projectService`) is priced by the program build, not the rule count — measured: 5 rules cost the same as all 44 (~26s).** Don't enable all of `strictTypeChecked`: its findings are dominated by style (one rule, `restrict-template-expressions`, was 439 of 1213 findings) which buries the bugs. Run only what syntax rules cannot catch: `no-floating-promises`, `no-misused-promises`, `await-thenable`, `no-base-to-string` — dropped `await`s, async callbacks handed to sync-only APIs, `"[object Object]"` stringifications, structurally invisible `any`. Drain each to zero, then set to error.

**Sonarjs rules that replace a human reviewer's eye:** `no-ignored-exceptions` (swallowed catch blocks) and `assertions-in-tests` (assertion-less tests can no longer slip in — reviewers used to catch these by eye; CI enforces it now).

**Duplication and dead code are counted by machines, run as reports, not gates.** `jscpd` (copy-paste) and `knip` (orphaned exports — which neither `no-unused-vars` nor a duplication scan can see) run in CI with `continue-on-error`/SARIF upload. They stay non-blocking because knip can't infer every entry point and has no base-branch diffing — the report is a review aid over the full inventory, not a PR delta. Blocking on day one just trains reflexive `// knip-ignore`. These earn their keep only once the codebase is large; don't install them on day one.

### Oxlint path (TypeScript 7)

**Oxlint with `oxlint-tsgolint` covers the policy above except two sonarjs rules.** Measured on a small Worker repo (nudge, 2026-09-23; Oxlint 1.85, oxlint-tsgolint 7.0.2002, TypeScript 7.0.2) with injected violations: the size and nesting limits, `no-explicit-any`, `no-non-null-assertion`, `consistent-type-assertions` (`assertionStyle: "never"`), the four type-aware rules (`no-floating-promises`, `no-misused-promises`, `await-thenable`, `no-base-to-string`), and `no-empty` for swallowed catch blocks all fire; `eslint-plugin-security` loads as a JS plugin (`jsPlugins`). Lint time went from 1.9 s (ESLint) to 0.18 s. It also caught a `Promise<unknown | Response>` return type (`no-redundant-type-constituents`) that the ESLint gate missed.

**What does not come along, and the compensation.** `eslint-plugin-sonarjs` cannot load as an Oxlint JS plugin either (same `ts-api-utils` crash), and Oxlint has no built-in cognitive-complexity rule: lower cyclomatic `complexity` to 15 instead. Oxlint's `jest/expect-expect` does not recognise `bun:test`, so `assertions-in-tests` has no replacement on Bun projects: the testing doctrine's "watch every new test fail" (`docs/testing.md`) is the remaining guard. Re-check both when a sonarjs release supports TypeScript 7.

**Configure in `oxlint.config.ts` (`defineConfig` from `oxlint`), not `.oxlintrc.json`.** The JSON config rejects unknown keys, so it cannot carry the per-exception reason and removal condition the policy requires; the TypeScript config can. Set `options.typeAware: true`, `ignorePatterns: ["node_modules/**"]` (without it a nested `node_modules` was linted: 16,000 findings and 200 s), and run `oxlint --deny-warnings` so a warning fails CI the same way it would under the ESLint gate's error level. Prove the config is loaded by injecting an `any` and seeing exit status 1 — a config that fails to load and a clean run can both print nothing.

**Two Oxlint 1.85 behaviours a plan must not assume otherwise** (measured on gakumas-supportcards, 2026-09-27). A clean run prints nothing at all: the `Found N warnings and M errors` line appears only when there is something to report, so an acceptance criterion reads exit status 0, never that line, and the injected-`any` probe above stays the proof of loading. And `security/detect-unsafe-regex` (`safe-regex` underneath) rejects any quantifier inside an optional or repeated group, not only large bounds: `^(\?[a-z]+)?$` is flagged exactly like `^(\?[a-z]{1,2000})?$`, both being star height 2. The shape it accepts is one repetition with no group around it — decide the empty case and the length bound in code beside the pattern, `view === "" || (view.length <= MAX && /^\?[a-z]+$/.test(view))`, which also reads as a rule rather than a quantifier.
