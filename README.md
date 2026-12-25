# Calculation Storage

Reader-side tooling for a library of nuclear-calculation results. It turns a
folder of result bundles into a catalog and three views (static site, Excel
workbook, Datasette).

This repository does **not** hold the calculation data. Bundles live in a
Drive-synced folder (`G:\Shared drives\Calculation results\Calculation storage`). The ensemble
pipeline that *writes* those bundles lives in a separate repository. The two
share an on-disk schema (`schema_version` + `FIELDS.md`), not a Python import.

## The three layers

```
LOCAL DISK (heavy, prunable, not synced)
  ML output/<run>/            models, scalers, raw predictions

SHARED LIBRARY (light, synced, not git)
  bundles/{lineage}/{id}/     result.json + plot + plot data + config snapshot
                              lineage is modern (this pipeline) or legacy (old TensorFlow scripts)
  sources/<sha256[:16]>/      shared copies of original calculation file(s) and the prepared workbook
  annotations.toml            notes, status, tags (hand-edited) <- SOURCE OF TRUTH
  comparisons.toml            multi-result figures (hand-edited, never overwritten)
  comparisons/                figure files named by comparisons.toml
  catalog.parquet             GENERATED
  catalog.db                  GENERATED
  index.html                  GENERATED (modern catalogue; assets stay under site/)
  legacy.html                 GENERATED (legacy catalogue)
  site/index.html             GENERATED
  site/legacy.html            GENERATED
  calculation_results.xlsx    GENERATED
  README.txt                  COPIED from git when changed
  build-info.js               GENERATED footer dates and result counts
  .storage-*.json             GENERATED publication manifests
```

Bundles, `sources/`, `annotations.toml`, `comparisons.toml`, and the comparison
files are inputs. `README.txt` is copied from this repository
(`results_library/views/library_readme.txt`) so Drive users get a one-page
note without cloning git. Everything else is regenerated from the inputs, so
the generated files can be deleted at any time without losing anything.

`annotations.toml` is **never written** by any tool here. `comparisons.toml` is
the same: the pipeline never overwrites it. That is what makes the machine
layer safely disposable.

**Do not put the library data in git.** It is mostly binary plots that would
bloat history irreversibly, and a `.git` directory inside a synced folder risks
corruption because sync clients copy object files without understanding git's
consistency requirements. Bundles are immutable by construction, so versioning
them buys little.

## Installing

From this repository:

```bash
pip install -r requirements.txt
```

or, editable, with the optional Datasette extra:

```bash
pip install -e ".[serve,dev]"
```

Set the shared folder to mirrored / available-offline rather than streaming: the
catalog build reads thousands of small JSON files. Collaborators who only
browse the catalog need the same setting; see below.

## Opening the site from Drive

Open `index.html` in the **library** folder (next to `bundles/` and `site/`),
from Finder or File Explorer, not from drive.google.com. That is the modern
pipeline catalogue. Old-code results live on `legacy.html` in the same folder
(openable in a new tab from the header). The website preview does not load CSS
or follow bundle links. Do not open
`results_library/views/templates/index.html` in this git repository; that is a
template.

The library folder must be a real local copy, not a cloud placeholder.

**Windows and macOS.** In Drive for desktop prefer **Mirror files** over Stream
files. Right-click the library folder → **Available offline** / **Download
now**, and wait until cloud icons become checkmarks. Enable **Shared drives**
for the account in Drive preferences (easy to leave off on macOS).

**macOS and Chrome.** Chrome often opens the HTML but blocks sibling files on
the Drive File Provider volume (`~/Library/CloudStorage/…`): unstyled page,
Access denied on bundle links. Safari usually works with no extra settings.
For Chrome: System Settings → Privacy & Security → **Files and Folders** →
allow Google Chrome. If that is not enough: **Full Disk Access** → add Google
Chrome, quit Chrome fully (Cmd-Q), reopen, then File → Open File… and choose
`index.html`.

A one-page `README.txt` with the same instructions is copied into the library
folder on each site build.

## Explorer (new)

Each build also writes `explorer.html` in the library folder, next to
`index.html`, plus an `explorer/` folder it loads from. It is the same catalog
as one app, opened the same way (from the local library folder, no network):

- **Modern | Legacy | Papers** switch at the top. The two result libraries are
  never mixed.
- A chart of the nuclei in the library (Z up, N across) and a family tree on
  the left. Library counts and the status mix sit at the foot of the overview.
- **Nucleus:** one row per family (nucleus, state, observable) with its
  headline value and a strip showing where the other variants land.
- **Family:** the headline value, filters (selection set, Nmax start,
  potential, status, tags, and papers on a `--with-papers` build), a scan of
  value against the Nmax window or the run date, and an ensemble table with
  one row per trained ensemble and one column per selection set.
- **Result:** a side panel with the value, data selection, the other
  selection sets of the same ensemble, plots (click to enlarge, arrow keys
  between them), notes, statistics, provenance, files, and Copy LaTeX / TSV /
  annotation. A result printed in a paper lists where, and whether the paper
  agrees with the stored median.
- **Papers** (on a `--with-papers` build): every article with its tables and
  figures. A table cell that names a result opens it in the side panel, and is
  marked by its check: agrees, mismatch, derived, or missing. The checks from
  the paper build (citations, files, linked numbers) are listed on top.

Routes live in the URL hash (`explorer.html#legacy/n/2H`, `#papers/p/<id>`),
so the back button and bookmarks work. The classic site keeps building
alongside it for now. The look is a modern Bauhaus system; its rules and
colour tokens are in `results_library/views/explorer_assets/DESIGN.md`.

To refresh only the explorer from the existing catalog (no catalog, site,
workbook or `paper-site/` rewrite):

```bash
python -m results_library.cli explorer --with-papers --library "G:/Shared drives/Calculation results/Calculation storage" --bibliography "G:/My Drive/!ML/2026 rework/bibliography/my_publications.bib"
```

Which result heads a family: a result annotated `headline = true` wins;
otherwise published before working before probing, then the selection set in
this order: `final`, `19_convVP_loss_straight_ns`, `23_loss_straight_ns`,
`10_loss_vp_straight_nsigma`, `all_models` (others after, alphabetically),
then the newest run. The order is `HEADLINE_SELECTION_ORDER` in
`results_library/views/app.py`.

## Everyday use

```bash
python -m results_library.cli build --library "G:/Shared drives/Calculation results/Calculation storage"
```

Wait for pipeline capture to finish and check the **Result bundles** written
and skipped counts first. Capture does not rebuild the library. Don't start
a build during capture or another build: readers could see a partial run.
Use the [paper-enabled command](#paper-storage) to publish all views together.
For a quick Explorer refresh after capture, run `catalog` first, then
`explorer --with-papers` as above. This leaves the classic pages, workbook
and separate paper site untouched and skips full lint.

Every build renders the requested views, but only changed files are replaced.
The first run after this update changes all page footers. Subsequent runs
show stage times and counts of written, unchanged and removed outputs
(excluding internal manifests and temporary files). Open `index.html`
locally and check `legacy.html` and `explorer.html` too. A **result** in the
footer is one row on that lineage's main index before filters: per family,
prefer `final` and unnamed selections, otherwise `all_models`, otherwise all
rows. Explorer also reports all stored variants, including diagnostics.

Keep `build-info.js` beside the entry pages. Each view reads its own build
time there via a local script, without a server. The workbook keeps its last
content-change time. The `.storage-*.json` manifests cache generated hashes,
file sizes and modification times. Missing or changed files are checked
against rendered bytes. After interruption rerun the same command: pending
records help recover unfinished writes. Only obsolete generated files whose
contents still match a recorded hash are removed. If ownership records are
lost or corrupt, the build compares existing files directly and leaves
unrecognized files alone. Add `--force` to rewrite every requested output
if timestamps are unreliable, a restore preserved size and modification time,
or you need a clean verification pass. It does not clear folders.

To avoid retyping the path, set it once:

```bash
set RESULTS_LIBRARY=G:/Shared drives/Calculation results/Calculation storage     # Windows
export RESULTS_LIBRARY="G:/Shared drives/Calculation results/Calculation storage"  # POSIX
```

or point at the pipeline config, which already stores the same path:

```bash
python -m results_library.cli build --config "G:/My Drive/!ML/2026 rework/config/config.toml"
```

### Other commands

| Command | Does |
| --- | --- |
| `build` | catalog + classic site + Explorer + workbook + lint |
| `catalog` | just `catalog.parquet` and `catalog.db` |
| `site` | rescan bundles, publish the classic site and Explorer |
| `explorer` | just Explorer from the existing Parquet catalog |
| `excel` | just the workbook |
| `lint` | check the library for inconsistencies |
| `serve` | live filterable UI via Datasette (`pip install datasette`) |
| `migrate-selection-folders` | one-shot v1 → v2 folder rewrite |
| `migrate-lineage-folders` | one-shot move under `bundles/modern` or `bundles/legacy` |

`--library` / `--config` work before or after the subcommand.

## Curating results

Every captured result starts as `probing`. Promote the ones that matter by adding
a table to `annotations.toml` in the shared library, keyed by result id, then
rebuild.

Lineage (`modern` / `legacy`) is a second axis, orthogonal to status: it is the
**training-code path**, not the date and not whether the result is superseded.
`modern` is the current pipeline; `legacy` is the old TensorFlow cluster scripts
(including new runs of that code). Open `legacy.html` for old-code results.
Status (`probing` / `working` / `published` / `superseded`) is unchanged.

```toml
["16C/2p-T2-n2--to--2p-T2-n1/BE2/2026-08-18_15-02-11_a1b2c3d4"]
status  = "working"          # probing | working | published | superseded
title   = "16C B(E2) (2+,T=2)(2) -> (2+,T=2)"
tags    = ["hOmega-scan", "own-weights"]
note    = "Own sample weights; hOmega 13-40 MeV."
outcome = "Promising; filter kept 261 of 500 models."
headline = true              # optional: this result heads its family in the explorer
```

`outcome` is separate from `note` on purpose: it records *why* an exploratory
result was or was not interesting, which is the first thing forgotten and the
main reason keeping probing runs is worth anything.

The site shows `probing` results by default; check “hide probing” to hide them.
The workbook omits them unless you pass `--include-probing`.

When more than one selection set was captured for the same trained ensemble
(same run, family, potential, and training bounds), the **detail** and nucleus
pages show a tab bar. The default tab is `final`. The index table lists only
`final` (diagnostic sets such as `all_models` are omitted there). Comparing
filters means capturing them on purpose, for example
`selection_sets = ["all_models", "final", "conv_Ethr"]` in `[results_library]` /
`[postprocessing.summary]`; extra sets are not captured automatically.

The detail page's "How it was produced" table spells out those sets from the
stored selection definition: `all_models` is unfiltered; a set named after an
output (`Eexc`, `rp`, …) is the physics cuts before the boxplot outlier filter
and is not the accepted result; `final` is those cuts plus the outlier filter.
Co-trained outputs and how the selection combines outputs apply only to
`multi_output`. A `single` or `multi_configuration` run, and an older record
with no ensemble block, shows those fields as not applicable.

The main table's Date column is the calculation day (`25 Aug 2026`), taken from
the run stamp. Rows sort newest-first, using the hidden time of day as a
tie-breaker. Nucleus chips follow the periodic table: proton number, then mass
number (`⁶He` before `¹⁷C`). A name with no mass number sorts before that
element's isotopes. On the index, Nmax is the config window and ħΩ is the
**filter range** `[min, max]`. The detail page lists the ħΩ config filter and,
when the bundle stores it, the ħΩ range of the points kept for training.
`Nmax_final` (the readout) stays on the detail page, which also shows whether
the ħΩ-of-energy-minimum filter was on.

The LR schedule column (also in the Excel view) reads the record's `training`
block, for example `cosine restarts, η₀ = 0.005` or `constant, η = 0.0001`; the
detail page adds the schedule parameters. Modern records captured before that
block existed fall back to their `config_snapshot.toml`; legacy records show
nothing. The schedule is not part of `variant_hash`, so runs that differ only
in schedule share it. "Other Nmax windows" compares only runs with the same
schedule type and learning rate.

Selection sets of one trained ensemble share a parent folder:

```text
bundles/{lineage}/{nucleus}/{state}/{observable}/{YYYY-MM-DD_HH-MM-SS}_{cohort_hash}/{selection_set}_{variant_hash}/
```

Older four-segment bundles (`.../{stamp}_{variant_hash}/` with no selection
subfolder) need a one-shot rewrite:

```bash
python -m results_library.cli migrate-selection-folders --library "G:/Shared drives/Calculation results/Calculation storage"
```

That command also rewrites matching keys in `annotations.toml` and
`comparisons.toml`. Catalog/site builds never move files.

Bundles that still sit directly under `bundles/` (no `modern/` or `legacy/`
prefix) need a second one-shot rewrite. Classification is by tag, not by date:
`legacy-code` → `bundles/legacy/`, otherwise `bundles/modern/`. Ids do not
change.

```bash
python -m results_library.cli migrate-lineage-folders --library "G:/Shared drives/Calculation results/Calculation storage"
```

The nucleon-nucleon potential (`identity.potential`, stored on `variant`) appears
after Observable. Older bundles that lack it show as unspecified.

The detail page Files list links every original calculation file copied into
`sources/` (one or many collaborator dumps). If the extracted pivot is a
different file, it is listed separately from those dumps, ahead of the prepared
long workbook.

## Comparison figures

Figures that span several results live next to the annotations, not inside a
bundle. Create `comparisons.toml` in the library root and drop files under
`comparisons/`:

```toml
[[figure]]
title = "Isospin triplet"
file = "comparisons/isospin_triplet.png"
caption = "Daejeon16, same Nmax window."
results = [
  "6He/0p-T1-n2/Erel/2026-08-18_15-02-11_a1b2c3d4",
  "6Li/1p-T0-n1/Erel/2026-08-18_15-02-11_b2c3d4e5",
]
```

Rebuild the site. A Comparisons page is linked from the index; nucleus and
result pages list the figures that mention them. The pipeline never writes this
file.

## Changes

`changelog.json` at the library root is a short history of what was added. The
site build never writes it. Each entry is a sentence, for example "Legacy 2H
extrapolations are added." The catalogue header shows a **Changes** button when
the file has entries. Opening it marks them seen in this browser.

```json
{
  "changes": [
    {
      "id": "2026-10-05-legacy-2h",
      "date": "2026-10-05",
      "message": "Legacy 2H extrapolations are added.",
      "nucleus": "2H",
      "lineage": "legacy"
    }
  ]
}
```

Optional `nucleus`, `lineage`, `paper`, and `results` become links. A `paper`
link appears only after a build with `--with-papers`.

## Paper storage

Published articles are a separate reader, `paper_storage`. A plain calculation
build does not import it and does not link a paper site left over from an
earlier run.

```bash
python -m paper_storage build --library "G:/Shared drives/Calculation results/Calculation storage" --bibliography "G:/My Drive/!ML/2026 rework/bibliography/my_publications.bib"
python -m results_library.cli build --with-papers --library "G:/Shared drives/Calculation results/Calculation storage" --bibliography "G:/My Drive/!ML/2026 rework/bibliography/my_publications.bib"
```

`PAPER_BIBLIOGRAPHY` is accepted instead of `--bibliography`. Without a bib
file the paper site still builds. `--with-papers` stops before the calculation
site if `papers.json` is missing or the paper build fails.

`papers.json` is hand-edited. Bibliographic fields come from the matching key
in `my_publications.bib`. The JSON records the PDF, screenshots, a `.tex`
fragment, and optional links from a printed number to a bundle id. A project
skill, `.cursor/skills/parse-paper-table/`, reads an irregular table once and
writes `table1.parsed.json` beside the `.tex` file. The paper page shows that
grid next to the screenshot. The build does not parse LaTeX.

A link's `compare` is `direct` when the printed central value is the stored
result, or `derived` when the paper adjusted it first (for example an
extrapolated energy minus a threshold). A direct mismatch past the last printed
digit is a warning. A derived link is not required to match; it needs a `note`.
Neither warning stops the build.

On a `--with-papers` build the calculation header gains **Calculations | Papers**,
and a result page lists **Published in**. The paper pages link back to the
calculation catalogue.

## Typeset formulas

States, observables, values, and the axis names are typeset in the browser by
KaTeX, which is shipped inside the site under `assets/katex/`. Formulas use the
same Inter face as the surrounding page (Computer Modern is not loaded for
letters and digits). A collaborator opens `index.html` from the synced
library folder and gets real math: nothing to install, no network. Where the script
does not run, each formula falls back to its Unicode form (`Eᵣₑₗ`, `ħΩ`,
`Nₘₐₓ`), which is also what Excel, CSV, and TSV show.

## Copying tables into LaTeX

Every table on the site has **Copy LaTeX** and **Copy TSV** buttons plus CSV and
`.tex` downloads. These strings are generated from the catalog values, not
scraped from the rendered HTML, which is why pasting them is reliable. Typesetting
never touches them.

The asymmetric-uncertainty form is assembled for you:

```latex
\begin{tabular}{lllcccc}
\toprule
State & Observable & Potential & Value & $N_{\mathrm{models}}$ & $N_{\max}$ & $\hbar\Omega$ filter \\
\midrule
$(5/2^{+},\ T{=}5/2)$ & Erel & Daejeon16 & $2.639^{+0.002}_{-0.002}$ & 744 & [2, 6] & [13, 40] \\
\bottomrule
\end{tabular}
```

## Analysis

The catalog is one row per result:

```python
import pandas as pd
catalog = pd.read_parquet(r"G:/Shared drives/Calculation results/Calculation storage/catalog.parquet")

catalog[catalog.nucleus == "6He"].sort_values("run_stamp", ascending=False)

catalog.groupby("family")["median"].agg(["count", "min", "max"])
```

Or with SQL over `catalog.db`:

```sql
SELECT nucleus, state_label, observable, median, err_low, err_high, status
FROM results WHERE status = 'published' ORDER BY nucleus;
```

## Schema and compatibility

Records carry `schema_version`. Field meanings are documented in
`results_library/vendor/results_schema/FIELDS.md`.

Old records are upgraded **on read** by `results_library/migrations/`, never
rewritten on disk. Bundles stay immutable, so a failed build cannot corrupt the
library.

A byte-identical copy of the pipeline's `results_schema` package lives under
`vendor/`. Do not edit those files here. After changing the originals in the
pipeline repository, refresh the copy:

```bash
python -m results_library.sync_schema --source "G:/My Drive/!ML/2026 rework/results_schema"
python -m results_library.sync_schema --check --source "G:/My Drive/!ML/2026 rework/results_schema"
```

`RESULTS_SCHEMA_SOURCE` in the environment is accepted instead of `--source`.

## Tests

```bash
pytest
```

The explorer's browser test runs when Playwright and a Chromium are available
(`pip install playwright && playwright install chromium`, or set
`EXPLORER_TEST_CHROMIUM` to a Chromium binary); otherwise it is skipped.

## License

GNU GPL v3. See [LICENSE](LICENSE).
