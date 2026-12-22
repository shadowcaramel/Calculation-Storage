# `result.json` field registry

Every field ever stored in a result bundle, with the schema version it appeared
in and the version it was retired in (if any). This file is the reason an old
record stays interpretable: when a field's meaning is unclear a year from now,
look it up here.

**Rules for changing the schema**

1. **Additive only.** New fields are optional. Old records simply lack them and
   views render the union of all fields, showing a blank where a record has none.
   No existing record may become invalid because the schema grew.
2. **Deprecate, never delete.** When a feature is retired, stop *writing* the
   field but keep reading it, and record the retirement version here.
3. **Bump `schema_version` only when meaning changes**, not when a field is
   added. A meaning change also needs a migration in the reader repo
   (`Calculation-Storage`, `results_library/migrations/`).
4. **Store the method next to the value.** Anything that changes how a number
   was computed (uncertainty definition, aggregation, transition direction) is
   itself a field, so values from different months are never silently compared.

Current version: **3**

Version 2 bundles stay on disk as version 2. They are validated at that version
and do not need an ``ensemble`` block. The results library upgrades them in
memory to version 3 when it builds a catalog (``v2->v3`` adds no fields and
does not rewrite the file). Version 1 is still rewritten to the selection-folder
layout by ``v1->v2``, then follows the same in-memory step to version 3.

---

## Top level

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `schema_version` | 1 | | int | Version of this record's layout. |
| `id` | 1 | | str | `{nucleus}/{state}/{observable}/{run_stamp}` in v1. From v2: `{nucleus}/{state}/{observable}/{run_stamp}/{selection_stamp}`. Stable forever; notes and links hang off it. |
| `family` | 1 | | str | First three id segments. Groups all variants of one physics question. |
| `subject` | 1 | | table | What the result is about. See below. |
| `reference` | 1 | | table | What a relative quantity is measured against. Absent for absolute quantities. |
| `observable` | 1 | | table | The measured quantity and its display forms. |
| `computed` | 1 | | table | The number and its uncertainty. |
| `variant` | 1 | | table | The setup that produced the number. |
| `provenance` | 1 | | table | Where the number came from. |
| `status` | 1 | | str | `probing` \| `working` \| `published` \| `superseded`. Written as `probing`; promotion happens in `annotations.toml`, which wins on conflict. |
| `lineage` | 2 | | str | `modern` \| `legacy`. Training-code path, not date and not the physics method. `modern` is the current pipeline; `legacy` is the old TensorFlow cluster scripts (including new runs of that code). Default `modern`. Not on `variant`, so it does not change hashes. Bundle path is `bundles/{lineage}/{id}`. Older records omit the field; readers infer it from the path prefix or default to `modern`. |
| `training` | 2 | | table | How the ensemble was trained: learning rate and schedule. See below. Not on `variant`, so it does not change hashes. Written for `modern` lineage only. Older records lack it; readers may derive it from the bundle's `config_snapshot.toml`. |
| `available` | 1 | | list[str] | Which artifact kinds actually exist, so views only offer real downloads. |
| `artifacts` | 1 | | table | Artifact key to filename, relative to the bundle directory. |
| `column_labels` | 1 | | table | Display forms for input columns and observables, copied from `[postprocessing.prediction_plots.labels]` at capture. Each entry has `display`, `unicode`, optional `latex` and `unit`. Views use these so HTML shows `ħΩ` rather than `hOmega`. Older records lack this table; the catalog then applies the schema defaults. |
| `extrapolation_b` | 3 | | table | Optional companion on an absolute-energy `result.json` when Extrapolation B ran for that capture. Same object as the state supplement below. It does not replace `computed.median`, `uncertainty_method`, or `variant.selection_set`. Absent when B did not run, and never written onto a threshold, excitation energy, relative energy, or radius bundle. |
| `selected_homega` | 3 | | table | Overall ħΩ interval of the rows kept for training. See below. Absent on older records; readers must not treat `variant.bounds.hOmega` as this range. |

## `subject`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `kind` | 1 | | str | `state` or `transition`. |
| `nucleus` | 1 | | str | `{A}{Element}`, e.g. `16C`. Present when `kind = "state"`. |
| `state` | 1 | | table | State record. Present when `kind = "state"`. |
| `initial` | 1 | | table | `{nucleus, state}`. Present when `kind = "transition"`. |
| `final` | 1 | | table | `{nucleus, state}`. Present when `kind = "transition"`. |

Cross-nucleus quantities are **not** transitions. A relative energy is
asymmetric (one primary subject, one reference), so both transition endpoints
must share a nucleus and cross-nucleus cases use `reference` instead.

## State record (`subject.state`, `subject.initial.state`, `reference.state`)

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `J2` | 1 | | int | **Twice** the total angular momentum. `J2 = 5` means J = 5/2. |
| `parity` | 1 | | str | `+` or `-`. |
| `T2` | 1 | | int | **Twice** the isospin. Always declared explicitly, never derived from the nucleus. |
| `index` | 1 | | int | `n`, ordinal among states of the same `J^pi`, counted by increasing energy from 1. |

Spin and isospin are stored doubled so they remain integers and no float
rounding can enter an identity.

`index` is always stored and always appears in the slug, even at `n = 1`.
Whether a second state with the same quantum numbers exists is a property of the
dataset, not of the state, so omitting the index would let a later calculation
retroactively change an existing id and break every note hanging off it. Display
labels omit it at `n = 1`, which is a dataset-independent rule.

## `reference`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `nucleus` | 1 | | str | Reference nucleus. Omitted from slugs and labels when equal to the subject's. |
| `state` | 1 | | table | Reference state record. |
| `alias` | 1 | | str | Short name used in the slug instead of a full state slug, e.g. `gs`. |
| `convention` | 1 | | table | Anything that changes the reference value, e.g. `evaluated_at_hOmega = 16`. |

`convention` exists because the same state referenced to the ground state
evaluated at one hOmega or another yields different numbers. Those must not
collide, so the reference feeds both the observable slug and `variant_hash`.

## `observable`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `slug` | 1 | | str | Path-safe name. `B(E2)` becomes `BE2`, `Mn/Mp` becomes `Mn_over_Mp`. |
| `name` | 1 | | str | Name as used in the data, e.g. `Erel`. |
| `latex` | 1 | | str | Math-mode label for tables and figures. |
| `unicode` | 1 | | str | Plain-text display form for HTML and Excel, e.g. `Eᵣₑₗ`. Derived from `mathtext` / `latex` at capture. An explicit value is an optional override. |
| `units` | 1 | | str | Physical units, empty string for dimensionless. |
| `direction` | 1 | | str | `up` or `down` for transition strengths. B(E2) up and down differ by `(2J_f+1)/(2J_i+1)`, so an unlabelled value is ambiguous. |

## `computed`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `median` | 1 | | float | Central value: ensemble median at `Nmax_final`. |
| `Q1`, `Q3` | 1 | | float | First and third quartiles across models. |
| `err_low`, `err_high` | 1 | | float | Asymmetric uncertainty, `median - Q1` and `Q3 - median`. |
| `IQR` | 1 | | float | `Q3 - Q1`. |
| `N_models` | 1 | | int | Models surviving filtering and contributing to the statistics. |
| `Nmax_final` | 1 | | float | Nmax at which the extrapolated value is read off. |
| `uncertainty_method` | 1 | | str | How the uncertainty was defined, e.g. `IQR`. |
| `homega_aggregation` | 1 | | str | How each model's ħΩ dependence was collapsed, e.g. `min`, `median`. |
| `KDE_mode` | 1 | | float | Mode of the kernel density estimate, when KDE is enabled. |
| `HDR_low`, `HDR_high` | 1 | | float | Highest-density region bounds, when enabled. |

## `variant`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `bounds` | 1 | | table | Data-selection bounds per input column, e.g. `Nmax = [4, 18]`. |
| `selection_set` | 1 | | str | Which filtered model subset the statistics used, e.g. `final`. |
| `filter_criteria` | 1 | | list[str] | Filtering criteria applied. |
| `reference_convention` | 1 | | table | Echo of `reference.convention`, so the hash covers it. |
| `config_name` | 1 | | str | Pipeline configuration name, e.g. `0p2/Nmax=[4,18]_hOmega=[8,50]`. |
| `potential` | 1 | | str | Nucleon-nucleon interaction of the source data, e.g. `Daejeon16`. Declared in `[identity].potential`; hashed with the rest of this block so two identical extrapolations on different potentials never share a fingerprint. Not an id path segment of its own. Older records lack it. |
| `variant_hash` | 1 | | str | First 8 hex chars of a SHA-256 over the rest of this block except `cohort_hash`. Identical setups across runs share a hash. Training settings (`training`) are not hashed. In v1 this was also the suffix of the fourth id segment. |
| `cohort_hash` | 2 | | str | First 8 hex chars of a SHA-256 over `bounds`, `reference_convention`, `config_name`, and `potential`. Shared by every selection set of the same trained ensemble, so they share a parent folder. The fourth id segment is `{YYYY-MM-DD_HH-MM-SS}_{cohort_hash}`; the fifth is `{selection_set}_{variant_hash}`. |

## `training`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `learning_rate` | 2 | | float | `[training].learning_rate`: the constant rate, or the initial rate of a schedule. |
| `lr_schedule` | 2 | | table | `type` is `constant` when `[training.lr_schedule]` is disabled or `type = "none"`, otherwise that `type` (`cosine_decay`, `cosine_decay_warmup`, `cosine_decay_restarts`, `peak_envelope`, `exact_peak_envelope`). The remaining keys are the parameters that type reads, copied from the config (`decay_steps`, `warmup_steps`, `first_decay_steps`, `t_mul`, `m_mul`, `alpha`). A parameter left to the pipeline default is omitted. |

Two runs that differ only in learning-rate schedule share `variant_hash` and
`cohort_hash`; this block is what tells them apart. It is kept off `variant`
for the same reason as `lineage`: identical physics setups keep one
fingerprint across runs. Not written for `legacy` lineage, whose config
snapshot does not describe how the old scripts trained.

## `ensemble`

Introduced in schema version 3. A version 2 record has no ``ensemble`` block.
That absence means one single-output ensemble. The in-memory upgrade to
version 3 does not invent the block.

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `pipeline_mode` | 3 | | str | `single`, `multi_output`, or `multi_configuration`. |
| `ensemble_id` | 3 | | str | New for every launch. The run stamp (`{time}_{cohort_hash}`). Shared by every output column and selection set of one trained network. Joint outputs share it. Separate ensembles do not, even in one run directory. |
| `n_ensembles` | 3 | | int | How many ensembles this pipeline run started. `1` for a joint network. |
| `n_outputs` | 3 | | int | Output columns of this ensemble. `3` for a joint radii network, `1` for each ensemble of a multi-configuration run. |
| `output_columns` | 3 | | list[str] | Columns co-trained in this network. The full list for `multi_output`. Only this bundle's column otherwise. |
| `topology` | 3 | | list[int] | `[neural_network].topology`, including the output width. |
| `selection_name` | 3 | | str | Selection set of this bundle, e.g. `final` or `rp`. |
| `selection_require_all` | 3 | | list[str] | Columns that set required to be true together, copied from the selection spec. |
| `selection_combines` | 3 | | str | `and_across_outputs` when the set required every co-trained output (`all_passed`). `this_output` when it required only this column (`all_passed_rp`, or the only output of a single ensemble). `all_models` for the unfiltered set. `custom` otherwise. |
| `sibling_ensembles` | 3 | | list[table] | The other ensembles of a `multi_configuration` run. Each entry has `config_name`, `output_column`, `ensemble_id`, and `sheet`. Empty for `single` and `multi_output`: joint columns are the same ensemble, not siblings. |

This block is not part of `variant`, so it does not change `variant_hash` or
`cohort_hash`. A reader must not treat two records with the same
`ensemble_id` and `pipeline_mode = multi_output` as independent calculations:
they are columns of one network. A `single` or `multi_configuration` record
is one output of its own network.

## `selected_homega`

Optional. Written for `single`, `multi_output`, and `multi_configuration`
captures when the run directory still holds the selection table. Not part of
`variant`, so it does not change `variant_hash` or `cohort_hash`. Joint
outputs of one `multi_output` network share the same interval. Each ensemble
of a `multi_configuration` run stores the interval of its own selected table.

The interval is one pair: the minimum and maximum `hOmega` over every
selected row, across all Nmax. Per-Nmax windows are not stored.

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `min` | 3 | | float | Lowest selected ħΩ, in MeV. |
| `max` | 3 | | float | Highest selected ħΩ, in MeV. |

Measured from `selected_data.parquet` after bounds and the minimum filter,
before interpolation. When data selection is off that file is absent, and
the writer uses the unscaled train and validation tables instead.
`variant.bounds.hOmega` remains the config filter. When bounds selection is
enabled, the stored interval must lie inside that filter (one-sided or
missing bounds leave that side open; a tolerance of `1e-6` MeV is allowed).

## `provenance`

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `code_version` | 1 | | str | Git commit or tag of the pipeline that produced the result. |
| `created_at` | 1 | | str | ISO-8601 UTC timestamp. |
| `run_dir` | 1 | | str | Name of the Tier 1 run directory, which may later be pruned. |
| `config_snapshot` | 1 | | str | Filename of the frozen config **inside this bundle** (`config_snapshot.toml`). Copied from the run directory at capture so a result can be re-run after the run dir is pruned. Older records may name a file that existed only in the run dir. |
| `source_workbook` | 1 | | str | Prepared workbook basename, taken from config paths. |
| `source_sheet` | 1 | | str | Sheet within that workbook. |
| `source_file` | 1 | | table | Shared library copy of the extracted pivot (`paths.pivot_source`): `{name, sha256, path}` under `sources/<sha256[:16]>/`. Older records used this for the only original workbook they stored. |
| `source_files` | 1 | | list[table] | Shared library copies of the collaborator MFDn/NCSM dumps (`paths.source_files`), each the same shape as `source_file`. When the config omits `source_files`, writers store `[source_file]` so readers always see a list. Older records lack this field; fall back to `[source_file]`. |
| `prepared_file` | 1 | | table | Shared library copy of the prepared long workbook, same shape as `source_file`. |
| `provenance_check` | 1 | | table | Summary of the optional S→P numerical gate (`verdict`, distinctive/row counts). `source` is the first dump checked; `sources` lists every dump. Absent when the check was off. |

Nothing in `provenance` is scraped from inside a workbook; these come from the
config the pipeline already reads. Attaching Extrapolation B does not change
this block, the ensemble median, or the selection set.

## `extrapolation_b` (optional object on an ANN `result.json`)

Present only when `[extrapolation_b].enabled` is true and the captured column
is an absolute energy (`Eabs`). The ANN `computed` table, including `median`
and `uncertainty_method`, stays the ensemble result. `variant.selection_set`
stays the ANN selection (`final`, `all_models`, or that run's filter name).
`quoted_E_inf` is not copied into `median`, and `uncertainty_method` is not
rewritten to a name that starts with `extrapolation_b`.

The same artifact keys are added beside the existing ANN plots. `available`
gains the stem `extrapolation_b`, and `extrapolation_b_successive` only when
the successive figure exists. This attachment is one row's extra files. It is
not the state supplement, and it is not copied onto the other observables of
that state.

| Field | Since | Retired | Type | Meaning |
| --- | --- | --- | --- | --- |
| `method` | 3 | | str | `three_point_exponential`. |
| `quoted_hOmega` | 3 | | float | Selected frequency, in MeV. |
| `quoted_E_inf` | 3 | | float | \(E_\infty\) at that frequency, in MeV. Not an ensemble median. |
| `selection_rule` | 3 | | str | Which rule produced the quote: `at_or_above_variational_minimum`, `gap_minimum`, or `selected_homega`. |
| `at_or_above_variational_minimum` | 3 | | bool | Whether the at-or-above cut was on. This does not rename `selection_rule`. |
| `homega_min`, `homega_max` | 3 | | float | Inclusive selection bounds, in MeV. Omitted when that side is the full solved grid. |
| `variational_hOmega` | 3 | | float | Minimum of the full largest-space curve, in MeV. Found before the selection bounds are applied. |
| `signed_delta` | 3 | | float | \(E_\infty\)(lower) − \(E_\infty\)(upper) at `quoted_hOmega`, in MeV. Omitted when there is no second triplet or the selected fit is not valid. |
| `absolute_delta` | 3 | | float | Magnitude of `signed_delta`, in MeV. Omitted in the same cases. |
| `window_mev` | 3 | | float | Full width of the \(E_\infty\) window, in MeV. Default 8. Centered on the variational minimum, not on the selected frequency. |
| `window_center` | 3 | | str | `variational_minimum`. |
| `window_half_range` | 3 | | float | Half the spread of finite \(E_\infty\) inside that window, in MeV. Null when fewer than two points fall inside it. |
| `gap_fraction` | 3 | | float | Dimensionless fraction. Default 0.2. |
| `gap_fraction_term` | 3 | | float | `gap_fraction` times \(\|E(N_{\max})-E_\infty\|\) at the selected frequency, in MeV. |
| `broader_uncertainty` | 3 | | float | Maximum of \(\|\Delta\|\), `window_half_range`, and `gap_fraction_term`, in MeV. Null unless all three exist. |
| `fit_valid` | 3 | | bool | Whether the selected three-point fit is valid. |
| `supported` | 3 | | bool | Whether the method checks all passed. False when the largest \(N_{\max}\) is below 8 or the second triplet is missing; that does not erase a valid fit. |
| `nmax` | 3 | | list[float] | Upper triplet. |
| `lower_nmax` | 3 | | list[float] | Previous triplet. Omitted when there is none. |

`selection_rule` for the default search is `at_or_above_variational_minimum`
when that boolean is true. `gap_minimum` is the other automatic rule, the 2009
minimum of \(\|E_\infty-E(N_{\max})\|\) on the whole candidate grid. It is
stored only when that rule is the one that was run. A manual pin is
`selected_homega`. Setting `selection = "gap_minimum"` together with
`at_or_above_variational_minimum = true` is rejected.

Artifact keys, relative to the bundle directory. The filename contains the
fitted column. For absolute energy that column is `Eabs`. One image is
registered; the PNG beside the JPEG is not.

| Key | Filename | `available` stem |
| --- | --- | --- |
| `extrapolation_b_plot` | `extrapolation_b_Eabs.jpg` | `extrapolation_b` |
| `extrapolation_b_data` | `extrapolation_b_Eabs.parquet` | same stem |
| `extrapolation_b_curve_csv` | `extrapolation_b_Eabs_curve.csv` | same stem |
| `extrapolation_b_successive_plot` | `extrapolation_b_Eabs_successive.jpg` | `extrapolation_b_successive`, only if the file exists |
| `extrapolation_b_record` | `extrapolation_b_record.json` | not a stem |

`extrapolation_b_Eabs_curve.csv` is the upper curve only. Header exactly
`hOmega,E_inf,selected`. `selected` is the lowercase text `true` or `false`,
with one `true` when a quote exists. Solved frequencies only, sorted by
`hOmega`. The Parquet file is the plot backing table, columns in order:
`series`, `triplet`, `Nmax`, `hOmega`, `energy`, `distance`, `selected`,
`signed_delta`, `absolute_delta`, `fit_valid`. `distance` is null on raw rows
and \(\|E(N_{\max})-E_\infty\|\) on extrapolation rows. Do not use the key
`extrapolation_b_data_csv`; that name would mean a CSV copy of the Parquet.

## State supplement (`extrapolation_b.json`)

Not a `result.json`, not a catalog row, and not a headline. One file per
nucleus, state, potential, and run:

```
bundles/{lineage}/{nucleus}/{state_slug}/extrapolation_b/{run_stamp}/extrapolation_b.json
```

`state_slug` has no observable in it. The 17C ground state is
`17C/3_2p-T5_2-n1`. `run_stamp` is `YYYY-MM-DD_HH-MM-SS`. `lineage` for this
code is `modern`. A later run is another directory under `extrapolation_b/`.
The result scanner ignores this file. Views may show the same record beside
every observable of that nucleus, state, and potential, including a legacy
absolute energy and a modern threshold. A state with no result bundles still
gets the directory.

The file carries `schema_version` 3, `record_kind` = `state_extrapolation_b`,
`nucleus`, `state` (`J2`, `parity`, `T2`, `index`, matching the directory
slug), `potential`, `run_stamp`, `lineage`, `provenance`, the
`extrapolation_b` object above, `available`, and `artifacts`. It does not
carry `computed`, `observable`, `selection_set`, `variant`, `ensemble`,
`training`, a result `id`, or a median.

`provenance` here is only the fit's origin, not the ANN provenance table:

| Field | Since | Type | Meaning |
| --- | --- | --- | --- |
| `energy_column` | 3 | str | Fitted input. `Eabs` for this absolute-energy method. The column name in the artifact filenames. |
| `source_workbook` | 3 | str | Prepared workbook basename. |
| `source_sheet` | 3 | str | Long-workbook sheet, `(J^π,T)(n)`. |
| `run_dir` | 3 | str | Name of the Extrapolation B run directory, not an ANN run directory and not a full private path. |
| `code_version` | 3 | str | Git commit or tag that wrote the file. |
| `created_at` | 3 | str | ISO-8601 UTC timestamp. |

`extrapolation_b_record.json` repeats the solve summary. It is not a second
identity. The catalog does not parse it.

## `annotations.toml` (human layer, not part of `result.json`)

| Field | Since | Type | Meaning |
| --- | --- | --- | --- |
| `status` | 1 | str | Overrides the record's `status`. |
| `title` | 1 | str | Human title for views. |
| `tags` | 1 | list[str] | Free tags, e.g. `hOmega-scan`. |
| `note` | 1 | str | Free-form note about the calculation. |
| `outcome` | 1 | str | Why the result was or was not interesting. Deliberately separate from `note`: this is the first thing forgotten and the main reason to keep exploratory runs. |

This file is hand-edited and **never** auto-overwritten. The catalog build only
merges it in, keyed by result id.
