---
name: build-storage
description: >-
  Refresh Calculation Storage after a pipeline run or publish the full library.
  Use when asked to build the catalog, Explorer, classic site or paper pages.
---

# Build Calculation Storage

Run from the storage checkout. Wait until capture and any other build finish.
Check the pipeline's **Result bundles** written/skipped counts against the
expected selections. Resolve unexpected skips before publishing: rebuilding
cannot recover an uncaptured result.

## Quick refresh

For browsing new results in Explorer only, refresh the catalog first.

```bash
python -m results_library.cli catalog --library "G:/Shared drives/Calculation results/Calculation storage"
python -m results_library.cli explorer --with-papers --library "G:/Shared drives/Calculation results/Calculation storage" --bibliography "G:/My Drive/!ML/2026 rework/bibliography/my_publications.bib"
```

## Full publication

Use this for shared links, classic pages, paper changes, Excel and lint.

```bash
python -m results_library.cli build --with-papers --library "G:/Shared drives/Calculation results/Calculation storage" --bibliography "G:/My Drive/!ML/2026 rework/bibliography/my_publications.bib"
```

Check stage times, file counts, lint, paper warnings and any skipped workbook.
Open the local Explorer and verify a new result. After a full build, check
both classic footers against unfiltered index rows and follow a paper link.
Retry normally after interruption. Use `--force` for suspect file timestamps
or a deliberate full rewrite. See [Everyday use](../../../README.md#everyday-use).
