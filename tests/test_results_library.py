"""
Tests for the results-library reader: catalog, annotations, migrations, lint, views, CLI.

Run with:
    pytest tests/test_results_library.py
"""

from __future__ import annotations

import csv
import json
import sqlite3
import sys
import tomllib
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from results_library.annotations import (  # noqa: E402
    lint_annotations,
    load_annotations,
    merge_annotation,
)
from results_library.catalog import (  # noqa: E402
    build_catalog,
    load_catalog,
    scan_bundles,
    write_catalog,
)
from results_library.cli import main as cli_main  # noqa: E402
from results_library.lint import lint_library  # noqa: E402
from results_library.migrations import apply_migrations, latest_version  # noqa: E402
from results_library.sync_schema import (  # noqa: E402
    FILES as SCHEMA_FILES,
    source_dir,
    sync as sync_schema,
)
from results_library.views.latex import csv_table, latex_table, tsv_table  # noqa: E402
from results_schema.models import (  # noqa: E402
    Computed,
    EnsembleInfo,
    Observable,
    Provenance,
    Reference,
    ResultRecord,
    SelectedHomega,
    StateRecord,
    StoredFile,
    Subject,
    Training,
    Variant,
)
from results_schema.slugs import bundle_dir_segments  # noqa: E402
from results_schema.training import training_from_config  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PLOT = b"fake-png-bytes"
_CSV = "x,y\n1,2\n"


def _min_filter_snapshot(*, enabled: bool, selecting: bool = True) -> str:
    flag = "true" if enabled else "false"
    master = "true" if selecting else "false"
    return (
        "[preprocessing.data_selecting]\n"
        f"enabled = {master}\n"
        "[preprocessing.data_selecting.minimum_filter]\n"
        f"enabled = {flag}\n"
        'output_column = "Eabs"\n'
        'group_by = "Nmax"\n'
        'independent_var = "hOmega"\n'
        'keep_direction = "right"\n'
    )


def _training_snapshot(*, learning_rate: float, schedule: str | None) -> str:
    """``[training]`` as a diversity-comparison arm writes it; ``None`` is constant."""
    enabled = "true" if schedule else "false"
    return (
        "[training]\n"
        f"learning_rate = {learning_rate}\n"
        "[training.lr_schedule]\n"
        f"enabled = {enabled}\n"
        f'type = "{schedule or "cosine_decay_restarts"}"\n'
        'decay_steps = "None"\n'
        "first_decay_steps = 40000\n"
        "m_mul = 0.85\n"
    )


#: (run stamp, learning rate, schedule type) for the three comparison arms.
_ARMS = (
    ("2026-10-13_clr", 5e-3, "cosine_decay_restarts"),
    ("2026-10-13_envelope", 5e-3, "peak_envelope"),
    ("2026-10-13_constant", 1e-4, None),
)


def _arm_record(run_stamp: str, learning_rate: float, schedule: str | None, *, nmax_max: int = 6):
    snapshot = tomllib.loads(_training_snapshot(learning_rate=learning_rate, schedule=schedule))
    return _he6_record(
        run_stamp,
        variant=Variant(
            selection_set="final",
            bounds={"Nmax": [2, nmax_max], "hOmega": [13, 40]},
            potential="Daejeon16",
        ),
        provenance=Provenance(run_dir=f"run_{run_stamp}", source_sheet="0p2"),
        training=Training(**training_from_config(snapshot)),
    )


def _computed(**overrides) -> Computed:
    base = dict(
        median=2.639,
        Q1=2.637,
        Q3=2.641,
        err_low=0.002,
        err_high=0.002,
        IQR=0.004,
        N_models=12,
        Nmax_final=8,
        uncertainty_method="IQR",
        homega_aggregation="min",
    )
    base.update(overrides)
    return Computed(**base)


def _he6_record(run_stamp: str, **kwargs) -> ResultRecord:
    artifacts = kwargs.pop(
        "artifacts",
        {
            "histogram_plot": "histogram.png",
            "histogram_data": "histogram.parquet",
            "histogram_data_csv": "histogram.csv",
        },
    )
    available = kwargs.pop("available", ["histogram"])
    return ResultRecord.build(
        subject=Subject.single(
            "6He", StateRecord(J2=0, parity="+", T2=2, index=2)
        ),
        observable=Observable(
            slug="Erel", name="Erel", latex="$E_{rel}$", units="MeV"
        ),
        computed=kwargs.pop("computed", _computed()),
        run_stamp=run_stamp,
        variant=kwargs.pop(
            "variant",
            Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        ),
        provenance=kwargs.pop(
            "provenance",
            Provenance(source_workbook="6He.xlsx", source_sheet="0p2"),
        ),
        available=available,
        artifacts=artifacts,
        **kwargs,
    )


def _c16_transition(run_stamp: str = "2026-08-18_be2") -> ResultRecord:
    initial = StateRecord(J2=4, parity="+", T2=4, index=2)
    final = StateRecord(J2=4, parity="+", T2=4, index=1)
    return ResultRecord.build(
        subject=Subject.transition("16C", initial, final),
        observable=Observable(
            slug="BE2", name="B(E2)", latex="B(E2)", units="e^2 fm^4", direction="down"
        ),
        computed=_computed(median=8.492, err_low=0.749, err_high=0.543, N_models=261),
        run_stamp=run_stamp,
        artifacts={"histogram_plot": "histogram.png"},
        available=["histogram"],
    )


def _c17_relative(run_stamp: str = "2026-08-18_erel") -> ResultRecord:
    return ResultRecord.build(
        subject=Subject.single(
            "17C", StateRecord(J2=5, parity="+", T2=5, index=1)
        ),
        observable=Observable(slug="Erel", name="Erel", units="MeV"),
        computed=_computed(median=0.331, N_models=40),
        run_stamp=run_stamp,
        observable_path_slug="Erel_vs_16C_gs",
        reference=Reference(nucleus="16C", alias="gs"),
        artifacts={"histogram_plot": "histogram.png"},
        available=["histogram"],
    )


_EXB_BLOCK = {
    "energy_column": "Eabs",
    "quoted_hOmega": 18.0,
    "quoted_E_inf": -112.34924828446657,
    "selection_rule": "at_or_above_variational_minimum",
    "at_or_above_variational_minimum": True,
    "relation_to_variational_minimum": "above",
    "nmax": [2, 4, 6],
    "equal_spacing": True,
    "spacing": 2,
    "same_parity": True,
    "fit_valid": True,
    "common_hOmega": 21,
    "omitted_hOmega": 0,
}


def _with_extrapolation_b(record: ResultRecord) -> ResultRecord:
    data = json.loads(record.to_json())
    data["extrapolation_b"] = dict(_EXB_BLOCK)
    return ResultRecord.model_validate(data)


def _mixed_ann_with_b(run_stamp: str = "2026-08-18_15-02-11") -> ResultRecord:
    """ANN result that also carries Extrapolation B files. The median stays the ensemble median."""
    record = _he6_record(
        run_stamp,
        status="working",
        variant=Variant(
            selection_set="23_loss_straight_ns",
            bounds={"Nmax": [2, 6], "hOmega": [10, 40]},
            potential="Daejeon16",
            config_name="ann",
        ),
        provenance=Provenance(run_dir="shared-run", source_sheet="0p2"),
        ensemble=EnsembleInfo(
            pipeline_mode="single",
            ensemble_id=f"{run_stamp}_ann",
            n_outputs=1,
            output_columns=["Erel"],
            selection_name="23_loss_straight_ns",
            selection_combines="this_output",
        ),
        artifacts={
            "histogram_plot": "histogram.png",
            "histogram_data": "histogram.parquet",
            "histogram_data_csv": "histogram.csv",
            "extrapolation_b_plot": "extrapolation_b_Eabs.jpg",
            "extrapolation_b_data": "extrapolation_b_Eabs.parquet",
            "extrapolation_b_curve_csv": "extrapolation_b_Eabs_curve.csv",
            "extrapolation_b_record": "extrapolation_b_record.json",
        },
        available=["histogram", "extrapolation_b"],
    )
    return _with_extrapolation_b(record)


def _standalone_b(run_stamp: str = "2026-12-16_09-00-00") -> ResultRecord:
    """Extrapolation B with no ensemble. median holds E∞ only because the field is required."""
    record = ResultRecord.build(
        subject=Subject.single("6He", StateRecord(J2=0, parity="+", T2=2, index=2)),
        observable=Observable(slug="Erel", name="Erel", units="MeV"),
        computed=Computed(
            median=_EXB_BLOCK["quoted_E_inf"],
            Nmax_final=6,
            uncertainty_method="extrapolation_b_uncertainty_unavailable",
        ),
        run_stamp=run_stamp,
        variant=Variant(
            selection_set="extrapolation_b",
            bounds={"Nmax": [2, 6], "hOmega": [10, 40]},
            potential="Daejeon16",
            config_name="extrapolation_b",
            filter_criteria=["extrapolation_b", "gap_minimum"],
        ),
        provenance=Provenance(run_dir="shared-run", source_sheet="0p2"),
        status="probing",
        available=["extrapolation_b"],
        artifacts={
            "extrapolation_b_plot": "extrapolation_b_Eabs.jpg",
            "extrapolation_b_data": "extrapolation_b_Eabs.parquet",
            "extrapolation_b_curve_csv": "extrapolation_b_Eabs_curve.csv",
        },
    )
    stored = json.loads(record.to_json())
    assert "ensemble" not in stored
    assert "training" not in stored
    return _with_extrapolation_b(record)


def _b_files() -> dict:
    curve = "hOmega,E_inf,selected\n18,-112.34924828446657,true\n"
    return {
        "histogram.png": _PLOT,
        "histogram.parquet": b"pq",
        "histogram.csv": _CSV,
        "extrapolation_b_Eabs.jpg": b"\xff\xd8",
        "extrapolation_b_Eabs.parquet": b"pq",
        "extrapolation_b_Eabs_curve.csv": curve,
        "extrapolation_b_record.json": b"{}",
    }


def _place(
    library: Path,
    record: ResultRecord,
    *,
    files: dict | None = None,
    path_id: str | None = None,
) -> Path:
    """Write a bundle at ``bundles/{lineage}/{id}/``, plus any extra artifact files."""
    if path_id is not None:
        bundle = library / "bundles" / Path(*path_id.split("/"))
    else:
        bundle = library / "bundles" / Path(
            *bundle_dir_segments(record.lineage, record.id)
        )
    bundle.mkdir(parents=True, exist_ok=True)
    record.write_json(bundle / "result.json")
    extras = files if files is not None else {
        "histogram.png": _PLOT,
        "histogram.parquet": b"pq",
        "histogram.csv": _CSV,
    }
    for name, content in extras.items():
        payload = content if isinstance(content, bytes) else str(content).encode("utf-8")
        (bundle / name).write_bytes(payload)
    return bundle


@pytest.fixture
def library(tmp_path: Path) -> Path:
    """A small library: two 6He variants (one curated) plus a 16C transition."""
    root = tmp_path / "library"
    root.mkdir()
    first = _he6_record("2026-08-18_a")
    second = _he6_record("2026-08-18_b", computed=_computed(median=2.650, N_models=8))
    _place(root, first)
    _place(root, second)
    _place(root, _c16_transition(), files={"histogram.png": _PLOT})
    root.joinpath("annotations.toml").write_text(
        f'''["{first.id}"]
status  = "working"
title   = "6He Erel (0+, T=1)(2)"
tags    = ["hOmega-scan"]
note    = "Own sample weights."
outcome = "Promising."
''',
        encoding="utf-8",
    )
    return root


# ---------------------------------------------------------------------------
# Annotations
# ---------------------------------------------------------------------------

class TestAnnotations:
    def test_missing_file_is_empty(self, tmp_path):
        assert load_annotations(tmp_path) == {}

    def test_malformed_file_does_not_abort(self, tmp_path):
        (tmp_path / "annotations.toml").write_text("this is = not { toml", encoding="utf-8")
        assert load_annotations(tmp_path) == {}

    def test_overlay_wins_over_record_status(self):
        merged = merge_annotation(
            {"status": "probing"},
            {"status": "published", "note": "in the paper", "tags": ["v1"]},
        )
        assert merged["status"] == "published"
        assert merged["note"] == "in the paper"
        assert merged["tags"] == ["v1"]

    def test_lint_reports_orphan_unknown_key_and_bad_status(self):
        overlay = {
            "missing/id": {"status": "done", "typo_note": "oops"},
        }
        problems = lint_annotations(overlay, known_ids={"real/id"})
        joined = "\n".join(problems)
        assert "does not match any stored result" in joined
        assert "unknown annotation key" in joined
        assert "status 'done'" in joined


# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------

class TestMigrations:
    def test_current_records_need_no_upgrade(self):
        record = json.loads(_he6_record("stamp").to_json())
        upgraded, applied = apply_migrations(record)
        assert applied == []
        assert upgraded["schema_version"] == 3
        assert latest_version() == 3

    def test_v1_four_segment_id_gains_selection_folder(self):
        record = json.loads(_he6_record("2026-08-18_15-02-11").to_json())
        variant_hash = record["variant"]["variant_hash"]
        record["id"] = f"6He/0p-T1-n2/Erel/2026-08-18_15-02-11_{variant_hash}"
        record["schema_version"] = 1
        record["variant"].pop("cohort_hash", None)
        upgraded, applied = apply_migrations(record)
        assert applied == ["v1->v2", "v2->v3"]
        assert upgraded["schema_version"] == 3
        parts = upgraded["id"].split("/")
        assert len(parts) == 5
        assert parts[4].startswith("final_")
        assert parts[4].endswith(variant_hash)
        assert upgraded["variant"]["cohort_hash"]
        assert parts[3].endswith(upgraded["variant"]["cohort_hash"])

    def test_registered_migration_runs_on_read(self):
        from results_library import migrations

        original = dict(migrations.MIGRATIONS)
        try:
            migrations.MIGRATIONS.clear()

            @migrations.register(1)
            def _v1_to_v2(record):
                computed = dict(record.get("computed") or {})
                computed.setdefault("uncertainty_method", "IQR")
                record["computed"] = computed
                return record

            record = {"schema_version": 1, "id": "x", "computed": {}}
            upgraded, applied = apply_migrations(record)
            assert applied == ["v1->v2"]
            assert upgraded["schema_version"] == 2
            assert upgraded["computed"]["uncertainty_method"] == "IQR"
        finally:
            migrations.MIGRATIONS.clear()
            migrations.MIGRATIONS.update(original)

    def test_future_schema_is_left_untouched(self):
        record = {"schema_version": 99, "id": "future"}
        upgraded, applied = apply_migrations(record)
        assert applied == []
        assert upgraded["schema_version"] == 99

    def test_v2_file_stays_v2_and_validates_as_v2(self, tmp_path):
        from results_schema.models import validate_written_record

        library = tmp_path / "v2"
        record = _he6_record("2026-08-18_v2")
        data = json.loads(record.to_json())
        data["schema_version"] = 2
        data.pop("ensemble", None)
        checked = validate_written_record(data)
        assert checked.schema_version == 2
        assert checked.ensemble is None
        _place(library, record)
        path = next((library / "bundles").rglob("result.json"))
        path.write_text(json.dumps(data), encoding="utf-8")
        raw_before = path.read_text(encoding="utf-8")
        frame, scan = build_catalog(library)
        assert path.read_text(encoding="utf-8") == raw_before
        assert scan.records[0].written_schema_version == 2
        assert scan.records[0].migrations_applied == ["v2->v3"]
        assert scan.records[0].data["schema_version"] == 3
        assert "ensemble" not in scan.records[0].data
        assert int(frame.iloc[0]["schema_version"]) == 3
        issues = lint_library(library, scan)
        assert not any(issue.kind == "written-schema" for issue in issues)


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

class TestCatalog:
    def test_empty_library_writes_both_catalog_forms(self, tmp_path):
        library = tmp_path / "empty"
        library.mkdir()
        frame, scan = build_catalog(library)
        assert frame.empty
        assert scan.records == []
        paths = write_catalog(frame, library)
        assert paths["parquet"].exists()
        loaded = load_catalog(library)
        assert loaded.empty
        with sqlite3.connect(paths["sqlite"]) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        assert "results" in tables

    def test_scan_skips_unreadable_json(self, tmp_path):
        bundle = tmp_path / "bundles" / "bad"
        bundle.mkdir(parents=True)
        (bundle / "result.json").write_text("{not json", encoding="utf-8")
        scan = scan_bundles(tmp_path)
        assert scan.records == []
        assert scan.unreadable

    def test_catalog_omits_leftover_single_output_pre_outlier_sets(self, tmp_path):
        library = tmp_path / "pre-outlier"
        library.mkdir()
        stamp = "2026-12-22_06-51-58"

        def c17(selection_set: str, require_all: list[str], **ensemble):
            payload = dict(
                pipeline_mode="multi_configuration",
                ensemble_id=stamp + "_abcd1234",
                n_ensembles=2,
                n_outputs=1,
                output_columns=["Eabs"],
                selection_name=selection_set,
                selection_require_all=require_all,
                selection_combines="this_output",
            )
            payload.update(ensemble)
            return ResultRecord.build(
                subject=Subject.single(
                    "17C", StateRecord(J2=1, parity="+", T2=5, index=1)
                ),
                observable=Observable(slug="Eabs", name="Eabs", units="MeV"),
                computed=_computed(median=-113.15),
                run_stamp=stamp,
                variant=Variant(
                    selection_set=selection_set,
                    filter_criteria=require_all,
                    bounds={"Nmax": [2, 6], "hOmega": [17, 40]},
                    potential="Daejeon16",
                ),
                provenance=Provenance(source_workbook="17C.xlsx", source_sheet="12p_1"),
                ensemble=EnsembleInfo(**payload),
            )

        final = c17("final", ["all_passed"])
        leftover = c17("Eabs", ["all_passed_Eabs"])
        kept_diag = c17("conv_Eabs", ["convergence_Eabs"])
        legacy = _he6_record(
            "2024-03-05_15-02-00",
            variant=Variant(
                selection_set="final_no_outlier",
                filter_criteria=["all_passed_Eabs"],
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        )
        for record in (final, leftover, kept_diag, legacy):
            _place(library, record)
        leftover_path = next(
            path for path in (library / "bundles").rglob("result.json")
            if json.loads(path.read_text(encoding="utf-8"))["id"] == leftover.id
        )
        raw_before = leftover_path.read_text(encoding="utf-8")
        frame, scan = build_catalog(library)
        names = set(frame["selection_set"])
        assert names == {"final", "conv_Eabs", "final_no_outlier"}
        assert leftover.id in scan.omitted_pre_outlier
        assert leftover_path.read_text(encoding="utf-8") == raw_before
        assert leftover_path.is_file()

    def test_flatten_merges_annotations_and_labels(self, library):
        frame, scan = build_catalog(library)
        assert len(scan.records) == 3
        assert len(frame) == 3

        working = frame[frame["status"] == "working"].iloc[0]
        probing = frame[frame["status"] == "probing"]
        assert working["note"] == "Own sample weights."
        assert working["outcome"] == "Promising."
        assert working["tags"] == "hOmega-scan"
        assert working["nucleus"] == "6He"
        assert working["state_slug"] == "0p-T1-n2"
        assert len(str(working["id"]).split("/")) == 5
        assert str(working["selection_stamp"]).startswith("final_")
        assert "(2)" in working["state_label"]  # n>1 is shown
        assert working["median"] == pytest.approx(2.639)
        assert "2.639" in working["value_label"]
        assert working["artifact_histogram_plot"].endswith("histogram.png")
        assert probing["status"].eq("probing").all()
        assert working["observable_label"] == "E\u1d63\u2091\u2097"
        assert working["potential"] == "Daejeon16"
        assert working["nmax_range"] == "[2, 6]"
        assert working["homega_range"] == "[13, 40]"
        assert pd.isna(working["minimum_filter_enabled"]) or working["minimum_filter_enabled"] is None
        assert working["setup_label"].startswith("Daejeon16")
        assert "\u0127\u03a9" in working["setup_label"]
        assert working["lineage"] == "modern"
        assert str(working["bundle_path"]).startswith("bundles/modern/")

        transition = frame[frame["nucleus"] == "16C"].iloc[0]
        assert transition["subject_kind"] == "transition"
        assert transition["direction"] == "down"
        assert "\u2192" in transition["state_label"]

    def test_shared_source_paths_and_provenance_check_flatten(self, tmp_path):
        library = tmp_path / "sources"
        library.mkdir()
        record = _he6_record(
            "src",
            provenance=Provenance(
                source_workbook="6He.xlsx",
                source_sheet="0p2",
                source_file=StoredFile(
                    name="raw.xlsx",
                    sha256="ab" * 32,
                    path="sources/abcd1234abcd1234/raw.xlsx",
                ),
                prepared_file=StoredFile(
                    name="long.xlsx",
                    sha256="cd" * 32,
                    path="sources/cdef5678cdef5678/long.xlsx",
                ),
                provenance_check={
                    "verdict": "pass",
                    "detail": "4/4 rows",
                    "n_rows": 4,
                    "n_rows_matched": 4,
                },
            ),
        )
        _place(library, record, files={})
        frame, _ = build_catalog(library)
        row = frame.iloc[0]
        assert row["source_file_path"] == "sources/abcd1234abcd1234/raw.xlsx"
        assert row["prepared_file_name"] == "long.xlsx"
        assert row["source_files_name"] == "raw.xlsx"
        assert row["provenance_check_verdict"] == "pass"
        assert row["provenance_check_n_rows_matched"] == 4

    def test_lineage_from_field_prefix_and_default(self, tmp_path):
        library = tmp_path / "lineage"
        library.mkdir()

        unprefixed = _he6_record("unprefixed")
        data = json.loads(unprefixed.to_json())
        data.pop("lineage", None)
        bundle = library / "bundles" / Path(*unprefixed.id.split("/"))
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "result.json").write_text(json.dumps(data), encoding="utf-8")

        prefixed = _he6_record("prefixed", lineage="legacy")
        data = json.loads(prefixed.to_json())
        data.pop("lineage", None)
        bundle = library / "bundles" / "legacy" / Path(*prefixed.id.split("/"))
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "result.json").write_text(json.dumps(data), encoding="utf-8")

        fielded = _he6_record("fielded", lineage="legacy")
        _place(library, fielded, files={})

        frame, _ = build_catalog(library)
        by_stamp = {
            str(row["run_stamp"]): row["lineage"]
            for _, row in frame.iterrows()
        }
        assert by_stamp["unprefixed"] == "modern"
        assert by_stamp["prefixed"] == "legacy"
        assert by_stamp["fielded"] == "legacy"

    def test_training_columns_from_record_or_snapshot(self, tmp_path):
        library = tmp_path / "training"
        library.mkdir()
        constant_snapshot = _training_snapshot(learning_rate=1e-4, schedule=None)
        with_snapshot = {"histogram.png": _PLOT, "config_snapshot.toml": constant_snapshot}
        _place(library, _arm_record(*_ARMS[1]), files=with_snapshot)
        _place(library, _he6_record("2026-08-18_older"), files=with_snapshot)
        _place(library, _he6_record("2026-08-18_legacy", lineage="legacy"), files=with_snapshot)
        _place(library, _he6_record("2026-08-18_bare"), files={"histogram.png": _PLOT})

        frame, _ = build_catalog(library)
        rows = {str(row["run_stamp"]): row for _, row in frame.iterrows()}

        # The record's own block wins over its snapshot.
        envelope = rows["2026-10-13_envelope"]
        assert envelope["lr_schedule"] == "peak_envelope"
        assert envelope["learning_rate"] == pytest.approx(5e-3)
        assert envelope["lr_schedule_label"] == "peak envelope, η₀ = 0.005"
        assert envelope["lr_schedule_detail"] == (
            "peak envelope, η₀ = 0.005 (first_decay_steps = 40000, m_mul = 0.85)"
        )
        # A modern record written before the block existed reads its snapshot.
        older = rows["2026-08-18_older"]
        assert older["lr_schedule"] == "constant"
        assert older["lr_schedule_label"] == "constant, η = 0.0001"
        # Legacy snapshots are this pipeline's config, so they are not trusted.
        for stamp in ("2026-08-18_legacy", "2026-08-18_bare"):
            assert pd.isna(rows[stamp]["lr_schedule"])
            assert pd.isna(rows[stamp]["learning_rate"])

    def test_rebuild_is_from_scratch(self, library):
        frame, _ = build_catalog(library)
        write_catalog(frame, library)
        first = load_catalog(library)
        write_catalog(frame, library)
        second = load_catalog(library)
        pd.testing.assert_frame_equal(first, second)

    def test_sqlite_is_queryable(self, library):
        frame, _ = build_catalog(library)
        paths = write_catalog(frame, library)
        with sqlite3.connect(paths["sqlite"]) as connection:
            rows = connection.execute(
                "SELECT nucleus, COUNT(*) FROM results GROUP BY nucleus ORDER BY nucleus"
            ).fetchall()
        assert rows == [("16C", 1), ("6He", 2)]

    def test_load_catalog_without_build_explains_how(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="Build it first"):
            load_catalog(tmp_path)


# ---------------------------------------------------------------------------
# Lint
# ---------------------------------------------------------------------------

class TestLint:
    def test_clean_library_has_no_errors(self, library):
        scan = scan_bundles(library)
        issues = lint_library(library, scan)
        errors = [i for i in issues if i.severity == "error"]
        assert errors == []

    def test_duplicate_ids(self, tmp_path):
        library = tmp_path / "dup"
        library.mkdir()
        record = _he6_record("same")
        _place(library, record)
        _place(library, record, path_id="other/copy/of/same", files={})
        issues = lint_library(library, scan_bundles(library))
        kinds = {i.kind for i in issues}
        assert "duplicate-id" in kinds

    def test_missing_artifact(self, tmp_path):
        library = tmp_path / "missing"
        library.mkdir()
        record = _he6_record("gone")
        _place(library, record, files={})  # declare artifacts, write none
        issues = lint_library(library, scan_bundles(library))
        kinds = {i.kind for i in issues}
        assert "missing-artifact" in kinds

    def test_conflicting_isospin(self, tmp_path):
        library = tmp_path / "t"
        library.mkdir()
        a = _he6_record("t-a")
        # Same (J, pi, n), different T. T2=4 is T=2, still allowed for 6He.
        b = ResultRecord.build(
            subject=Subject.single(
                "6He", StateRecord(J2=0, parity="+", T2=4, index=2)
            ),
            observable=Observable(slug="Erel", name="Erel", units="MeV"),
            computed=_computed(),
            run_stamp="t-b",
            artifacts={},
            available=[],
        )
        _place(library, a, files={})
        _place(library, b, files={})
        issues = lint_library(library, scan_bundles(library))
        kinds = {i.kind for i in issues}
        assert "conflicting-isospin" in kinds

    def test_path_mismatch_and_orphan_annotation(self, tmp_path):
        library = tmp_path / "mismatch"
        library.mkdir()
        record = _he6_record("here")
        _place(library, record, path_id="not/the/id/path", files={})
        library.joinpath("annotations.toml").write_text(
            '["ghost/id"]\nnote = "orphan"\n',
            encoding="utf-8",
        )
        issues = lint_library(library, scan_bundles(library))
        kinds = {i.kind for i in issues}
        assert "path-mismatch" in kinds
        assert "annotation" in kinds

    def test_missing_lineage_prefix_and_mismatch(self, tmp_path):
        library = tmp_path / "lin-lint"
        library.mkdir()
        unprefixed = _he6_record("bare")
        data = json.loads(unprefixed.to_json())
        data.pop("lineage", None)
        bundle = library / "bundles" / Path(*unprefixed.id.split("/"))
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "result.json").write_text(json.dumps(data), encoding="utf-8")

        mismatched = _he6_record("mismatch", lineage="modern")
        _place(
            library,
            mismatched,
            path_id="legacy/" + mismatched.id,
            files={},
        )
        issues = lint_library(library, scan_bundles(library))
        kinds = {i.kind for i in issues}
        assert "missing-lineage-prefix" in kinds
        assert "lineage-mismatch" in kinds

    def test_duplicate_ids_do_not_abort_catalog_write(self, tmp_path):
        library = tmp_path / "dupwrite"
        library.mkdir()
        record = _he6_record("same")
        _place(library, record)
        _place(library, record, path_id="other/copy/of/same", files={})
        frame, _ = build_catalog(library)
        paths = write_catalog(frame, library)
        assert paths["sqlite"].exists()
        with sqlite3.connect(paths["sqlite"]) as connection:
            count = connection.execute("SELECT COUNT(*) FROM results").fetchone()[0]
        assert count == 2


# ---------------------------------------------------------------------------
# LaTeX / TSV / CSV
# ---------------------------------------------------------------------------

class TestLatex:
    def test_booktabs_uses_catalog_values_not_html(self):
        rows = [
            {
                "state_latex": "$(0^{+},\\ T{=}1)(2)$",
                "state_label": "(0⁺, T=1)(2)",
                "observable": "Erel",
                "observable_latex": "$E_{rel}$",
                "value_latex": "2.639^{+0.002}_{-0.002}",
                "value_label": "2.639 +0.002 / -0.002",
                "N_models": 12.0,
                "Nmax_final": 8.0,
            }
        ]
        tex = latex_table(rows)
        assert "\\begin{tabular}" in tex
        assert "\\toprule" in tex
        assert "$(0^{+},\\ T{=}1)(2)$" in tex
        assert "$2.639^{+0.002}_{-0.002}$" in tex
        assert "$E_{rel}$" in tex
        assert "12" in tex

        tsv = tsv_table(rows)
        assert "Erel" in tsv
        assert "2.639 +0.002 / -0.002" in tsv
        assert "\\toprule" not in tsv

        csv_text = csv_table(rows)
        assert csv_text.splitlines()[0].startswith("Date")
        assert "State" in csv_text.splitlines()[0]
        assert "Erel" in csv_text
        assert "Potential" in tex
        assert "$N_{\\max}$" in tex
        assert "$\\hbar\\Omega$ filter" in tex

    def test_latex_escapes_plain_text_but_not_math(self):
        rows = [{"observable": "A_b", "state_latex": "$(2^{+})$", "value_latex": "1"}]
        tex = latex_table(rows, columns=("state", "observable", "value"))
        assert "A\\_b" in tex
        assert "$(2^{+})$" in tex


# ---------------------------------------------------------------------------
# Site
# ---------------------------------------------------------------------------

class TestSite:
    def test_build_writes_index_nucleus_and_detail_pages(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        site = build_site(library, frame)

        index = (site / "index.html").read_text(encoding="utf-8")
        assert "hide probing" in index
        # Probing rows stay visible by default, even when some results are curated.
        assert 'id="hide-probing"' in index
        assert 'id="hide-probing" checked' not in index
        assert "Copy LaTeX" in index
        assert "Copy TSV" in index
        assert "\u0127\u03a9 filter" in index or "filter" in index
        tex_export = (site / "exports" / "all.tex").read_text(encoding="utf-8")
        csv_export = (site / "exports" / "all.csv").read_text(encoding="utf-8")
        assert "$\\hbar\\Omega$ filter" in tex_export
        assert "hOmega filter" in csv_export
        assert (site / "assets" / "app.js").exists()
        assert (site / "exports" / "all.tex").exists()
        assert (site / "exports" / "all.csv").exists()

        readme = (library / "README.txt").read_bytes()
        assert readme == (Path(__file__).parent.parent / "results_library" / "views" / "library_readme.txt").read_bytes()
        assert b"Full Disk Access" in readme
        assert b"index.html" in readme

        root_index = (library / "index.html").read_text(encoding="utf-8")
        assert 'href="site/assets/style.css"' in root_index
        assert 'src="site/assets/app.js"' in root_index
        assert 'href="site/nucleus/6He.html"' in root_index
        assert 'href="site/exports/all.csv"' in root_index
        assert 'href="site/results/' in root_index
        assert 'href="assets/style.css"' in index
        assert 'href="site/assets/style.css"' not in index

        assert (site / "nucleus" / "6He.html").exists()
        assert (site / "nucleus" / "16C.html").exists()
        assert index.find("nucleus/6He.html") < index.find("nucleus/16C.html")

        working = frame[frame["status"] == "working"].iloc[0]
        page = site / "results" / (working["id"].replace("/", "__") + ".html")
        html = page.read_text(encoding="utf-8")
        assert "Own sample weights." in html
        assert "Promising." in html
        # From site/results/*.html the library root is two levels up, not three.
        assert 'src="../../bundles/' in html
        assert "../../../bundles/" not in html
        assert "E\u1d63\u2091\u2097" in html
        assert "\u0127\u03a9 aggregation" in html
        assert "Fingerprint of the setup" in html
        assert "help-mark" in html
        assert "Nmax at which the extrapolated value is read off" in html
        assert "Daejeon16" in html
        assert "Data selection" in html
        assert "[2, 6]" in html
        assert "[13, 40]" in html
        assert "\u0127\u03a9 filter" in html
        assert "\u0127\u03a9 data" in html
        assert "not stored" in html
        assert "Minimum filter" not in html
        assert (library / "legacy.html").exists()
        assert (site / "legacy.html").exists()
        assert 'href="legacy.html"' in index
        assert "modern" in (library / "index.html").read_text(encoding="utf-8")

    def test_modern_and_legacy_catalogues_are_split(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "split"
        library.mkdir()
        modern = _he6_record("2026-08-18_mod")
        legacy = ResultRecord.build(
            subject=Subject.single(
                "6Li", StateRecord(J2=2, parity="+", T2=0, index=1)
            ),
            observable=Observable(slug="Eabs", name="Eabs", units="MeV"),
            computed=_computed(),
            run_stamp="2024-03-05_leg",
            lineage="legacy",
            artifacts={"histogram_plot": "histogram.png"},
            available=["histogram"],
        )
        _place(library, modern, files={"histogram.png": _PLOT})
        _place(library, legacy, files={"histogram.png": _PLOT})
        frame, _ = build_catalog(library)
        site = build_site(library, frame)

        index = (site / "index.html").read_text(encoding="utf-8")
        legacy_page = (site / "legacy.html").read_text(encoding="utf-8")
        assert "nucleus/6He.html" in index
        assert "nucleus/6Li" not in index
        assert "nucleus/6Li-legacy.html" in legacy_page
        assert "nucleus/6He.html" not in legacy_page
        assert 'href="legacy.html"' in index
        assert 'href="index.html"' in legacy_page
        assert "mode-switch" in index
        assert 'src="../build-info.js"' in index
        assert '"counts":{"legacy":1,"modern":1}' in (library / "build-info.js").read_text()
        assert (site / "nucleus" / "6He.html").exists()
        assert not (site / "nucleus" / "6He-legacy.html").exists()
        assert (site / "nucleus" / "6Li-legacy.html").exists()
        assert not (site / "nucleus" / "6Li.html").exists()

        root_legacy = (library / "legacy.html").read_text(encoding="utf-8")
        assert 'href="site/assets/style.css"' in root_legacy
        assert 'href="site/nucleus/6Li-legacy.html"' in root_legacy

        detail = (
            site / "results" / (legacy.id.replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert 'href="../legacy.html"' in detail
        assert 'href="../nucleus/6Li-legacy.html"' in detail

        modern_detail = (
            site / "results" / (modern.id.replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert 'href="../index.html"' in modern_detail
        assert 'href="../nucleus/6He.html"' in modern_detail

    def test_detail_page_shows_selected_data_plot_first(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "plots-order"
        library.mkdir()
        record = _he6_record(
            "2026-08-18_plots",
            artifacts={
                "histogram_plot": "histogram.png",
                "ensemble_curves_plot": "ensemble_curves.png",
                "selected_data_plot": "selected_data_Erel.jpg",
                "ensemble_validation_loss_plot": "ensemble_validation_loss.jpg",
            },
            available=[
                "histogram",
                "ensemble_curves",
                "selected_data",
                "ensemble_validation_loss",
            ],
        )
        _place(
            library,
            record,
            files={
                "histogram.png": _PLOT,
                "ensemble_curves.png": _PLOT,
                "selected_data_Erel.jpg": _PLOT,
                "ensemble_validation_loss.jpg": _PLOT,
            },
        )
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        page = (
            site / "results" / (record.id.replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        selected = page.find("Selected data")
        histogram = page.find("Histogram")
        ensemble = page.find("Ensemble curves")
        loss = page.find("Ensemble validation loss")
        assert selected != -1
        assert histogram != -1
        assert ensemble != -1
        assert loss != -1
        assert selected < histogram < ensemble < loss
        assert "selected_data_Erel.jpg" in page
        assert "ensemble_validation_loss.jpg" in page

    def test_detail_page_reports_minimum_filter_from_snapshot(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        def _page_for(*, enabled: bool, selecting: bool = True) -> str:
            library = tmp_path / f"minfilt-{enabled}-{selecting}"
            library.mkdir()
            record = _he6_record(f"2026-08-18_filt_{int(enabled)}")
            _place(
                library,
                record,
                files={
                    "histogram.png": _PLOT,
                    "config_snapshot.toml": _min_filter_snapshot(
                        enabled=enabled, selecting=selecting
                    ),
                },
            )
            frame, _ = build_catalog(library)
            row = frame.iloc[0]
            expected = bool(enabled and selecting)
            assert bool(row["minimum_filter_enabled"]) is expected
            assert row["minimum_filter_output"] == "Eabs"
            site = build_site(library, frame)
            page = site / "results" / (row["id"].replace("/", "__") + ".html")
            return page.read_text(encoding="utf-8")

        on = _page_for(enabled=True)
        assert "Data selection" in on
        assert "Minimum filter" in on
        assert ">On</td>" in on
        assert "On — keep" not in on
        assert "Usually on for" in on

        off = _page_for(enabled=False)
        assert "Minimum filter" in off
        assert ">Off<" in off or "\nOff\n" in off or ">Off</td>" in off

        skipped = _page_for(enabled=True, selecting=False)
        assert "Minimum filter" in skipped
        assert ">On</td>" not in skipped

    def test_legacy_cut_on_min_sets_minimum_filter(self, tmp_path):
        """Pinned legacy ini, not the modern snapshot block, decides the row.

        ``cut_on_min`` is read from ``[Data pre-processing parameters for E]``
        and drops energy points to the left of the Eabs minimum. The same flag
        does not filter a radius result. A legacy capture with no ini still
        uses its modern-style snapshot.
        """
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "legacy-cut"
        library.mkdir()

        def _ini(*, enabled: bool) -> str:
            flag = "True" if enabled else "False"
            return (
                "[Data pre-processing parameters for E]\n"
                f"cut_on_min = {flag}\n"
                "[Data pre-processing parameters for R]\n"
                "min_nmax = 0\n"
            )

        def _legacy(stamp: str, *, slot: str | None, slug: str = "Erel"):
            provenance = Provenance(source_workbook="legacy.xlsx")
            if slot:
                provenance = Provenance(provenance_check={"legacy_slot": slot})
            return ResultRecord.build(
                subject=Subject.single(
                    "6He", StateRecord(J2=0, parity="+", T2=2, index=2)
                ),
                observable=Observable(slug=slug, name=slug, units="MeV"),
                computed=_computed(),
                run_stamp=stamp,
                lineage="legacy",
                provenance=provenance,
                available=["histogram"],
                artifacts={"histogram_plot": "histogram.png"},
            )

        cases = {
            "energy-on": (_legacy("energy-on", slot="energy"), _ini(enabled=True), True),
            "energy-off": (_legacy("energy-off", slot="energy"), _ini(enabled=False), False),
            "radius-on": (_legacy("radius-on", slot="radius"), _ini(enabled=True), False),
            "eabs-on": (_legacy("eabs-on", slot=None, slug="Eabs"), _ini(enabled=True), True),
        }
        for _name, (record, ini, _expected) in cases.items():
            _place(
                library,
                record,
                files={
                    "histogram.png": _PLOT,
                    "config.ini": ini,
                    "config_snapshot.toml": 'lineage = "legacy"\n',
                },
            )
        snapshot_only = _he6_record("snapshot-on", lineage="legacy")
        _place(
            library,
            snapshot_only,
            files={
                "histogram.png": _PLOT,
                "config_snapshot.toml": _min_filter_snapshot(enabled=True),
            },
        )

        frame, _ = build_catalog(library)
        by_stamp = {str(row["run_stamp"]): row for _, row in frame.iterrows()}

        def _page(row) -> str:
            site = build_site(library, frame)
            path = site / "results" / (str(row["id"]).replace("/", "__") + ".html")
            return path.read_text(encoding="utf-8")

        energy_on = by_stamp["energy-on"]
        assert bool(energy_on["minimum_filter_enabled"]) is True
        assert energy_on["minimum_filter_output"] == "Eabs"
        assert energy_on["minimum_filter_keep_direction"] == "right"
        page = _page(energy_on)
        assert "Minimum filter" in page
        assert ">On</td>" in page
        assert "On — keep" not in page
        assert ">Off</td>" not in page

        assert bool(by_stamp["energy-off"]["minimum_filter_enabled"]) is False
        assert ">Off</td>" in _page(by_stamp["energy-off"])

        assert bool(by_stamp["radius-on"]["minimum_filter_enabled"]) is False
        radius_page = _page(by_stamp["radius-on"])
        assert "Minimum filter" in radius_page
        assert ">On</td>" not in radius_page

        assert bool(by_stamp["eabs-on"]["minimum_filter_enabled"]) is True
        assert ">On</td>" in _page(by_stamp["eabs-on"])

        assert bool(by_stamp["snapshot-on"]["minimum_filter_enabled"]) is True

    def test_detail_page_separates_filter_and_data_homega(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site
        from results_schema.models import SelectedHomega

        library = tmp_path / "homega-ranges"
        library.mkdir()
        stored = _he6_record(
            "2026-08-18_data_range",
            selected_homega=SelectedHomega(min=17.0, max=40.0),
            variant=Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [10, 40]},
                potential="Daejeon16",
            ),
        )
        legacy = _he6_record("2026-08-18_legacy_range")
        _place(library, stored)
        _place(library, legacy)
        frame, _ = build_catalog(library)
        site = build_site(library, frame)

        stored_row = frame[frame["run_stamp"] == "2026-08-18_data_range"].iloc[0]
        stored_html = (
            site / "results" / (stored_row["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        selection = stored_html.split("Data selection", 1)[1].split("<h2>Value</h2>", 1)[0]
        assert "\u0127\u03a9 filter" not in selection
        assert "\u0127\u03a9 data" not in selection
        assert 'class="homega-ranges"' in selection
        assert ">17<" in selection
        assert ">10<" in selection
        assert ">40<" in selection
        assert ">data<" in selection
        assert ">filter<" in selection
        value = stored_html.split("<h2>Value</h2>", 1)[1]
        assert "\u0127\u03a9 filter" in value
        assert "\u0127\u03a9 data" in value
        assert "[10, 40]" in value
        assert "[17, 40]" in value

        legacy_row = frame[frame["run_stamp"] == "2026-08-18_legacy_range"].iloc[0]
        legacy_html = (
            site / "results" / (legacy_row["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        legacy_selection = legacy_html.split("Data selection", 1)[1].split("<h2>Value</h2>", 1)[0]
        assert 'class="homega-ranges"' in legacy_selection
        assert "data range not stored" in legacy_selection
        assert ">, MeV<" in legacy_selection
        legacy_value = legacy_html.split("<h2>Value</h2>", 1)[1]
        assert "\u0127\u03a9 filter" in legacy_value
        assert "[13, 40]" in legacy_value
        data_row = legacy_value.split("\u0127\u03a9 data", 1)[1]
        assert "not stored" in data_row.split("</tr>", 1)[0]

    def test_schedule_arms_are_labelled_and_kept_apart(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "arms"
        library.mkdir()
        for arm in _ARMS:
            _place(library, _arm_record(*arm), files={"histogram.png": _PLOT})
        # A second CLR window and a constant one at the same window.
        clr_wide = _arm_record("2026-10-14_clr_wide", 5e-3, "cosine_decay_restarts", nmax_max=8)
        constant_wide = _arm_record("2026-10-14_constant_wide", 1e-4, None, nmax_max=8)
        _place(library, clr_wide, files={"histogram.png": _PLOT})
        _place(library, constant_wide, files={"histogram.png": _PLOT})

        frame, _ = build_catalog(library)
        narrow = frame[frame["bounds_Nmax_max"] == 6]
        # Same physics setup: one variant hash for all three arms.
        assert narrow["variant_hash"].nunique() == 1

        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "LR schedule" in index
        for label in (
            "cosine restarts, η₀ = 0.005",
            "peak envelope, η₀ = 0.005",
            "constant, η = 0.0001",
        ):
            assert label in index

        clr = frame[frame["run_stamp"] == "2026-10-13_clr"].iloc[0]
        detail = (
            site / "results" / (clr["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert "Learning-rate schedule" in detail
        assert "first_decay_steps = 40000" in detail
        start = detail.index("Other Nmax windows")
        windows = detail[start:detail.index("</section>", start)]
        assert "2026-10-14_clr_wide" in windows
        assert "2026-10-14_constant_wide" not in windows
        assert "2026-10-13_constant" not in windows

    def test_date_column_sorts_newest_first(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "dates"
        library.mkdir()
        older = _he6_record(
            "2026-08-18_09-59-21_aaaaaaaa",
            variant=Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        )
        newer = _he6_record(
            "2026-08-25_11-10-27_bbbbbbbb",
            computed=_computed(median=3.0, N_models=8),
            variant=Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        )
        _place(library, older, files={})
        _place(library, newer, files={})
        frame, _ = build_catalog(library)
        labels = list(frame["run_date_label"])
        assert labels[0] == "25 Aug 2026"
        assert labels[1] == "18 Aug 2026"
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "25 Aug 2026" in index
        assert index.index("25 Aug 2026") < index.index("18 Aug 2026")
        assert "sorted-desc" in index
        assert 'data-value="2026-08-25T11:10:27"' in index

    def test_index_keeps_newest_first_across_families(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "interleaved-dates"
        library.mkdir()
        newest = _he6_record(
            "2026-12-22_10-00-00_aaaaaaaa",
            variant=Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        )
        middle = _c17_relative("2026-12-21_10-53-48_bbbbbbbb")
        oldest = _he6_record(
            "2026-09-07_05-58-50_cccccccc",
            computed=_computed(median=3.0, N_models=8),
            variant=Variant(
                selection_set="final",
                bounds={"Nmax": [2, 6], "hOmega": [13, 40]},
                potential="Daejeon16",
            ),
        )
        _place(library, newest, files={})
        _place(library, middle, files={})
        _place(library, oldest, files={})
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        newest_at = index.index('data-value="2026-12-22T10:00:00"')
        middle_at = index.index('data-value="2026-12-21T10:53:48"')
        oldest_at = index.index('data-value="2026-09-07T05:58:50"')
        assert newest_at < middle_at < oldest_at

        csv_text = (site / "exports" / "all.csv").read_text(encoding="utf-8")
        csv_rows = list(csv.reader(csv_text.splitlines()))
        assert [row[0] for row in csv_rows[1:]] == [
            "22 Dec 2026",
            "21 Dec 2026",
            "7 Sep 2026",
        ]

    def test_math_is_typeset_from_stored_latex(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        site = build_site(library, frame)

        # Vendored, so a collaborator opening the folder needs nothing installed.
        assert (site / "assets" / "katex" / "katex.min.js").exists()
        assert (site / "assets" / "katex" / "katex.min.css").exists()
        assert (site / "assets" / "katex" / "fonts" / "KaTeX_Main-Regular.woff2").exists()
        css = (site / "assets" / "katex" / "katex.min.css").read_text(encoding="utf-8")
        assert "0.18.4" in css
        assert (site / "assets" / "InterVariable-Italic.woff2").exists()

        index = (site / "index.html").read_text(encoding="utf-8")
        assert 'class="tex"' in index
        assert 'data-tex="E_{rel}"' in index  # $...$ belongs to the exports
        # The Unicode form stays in the span as the no-script fallback.
        assert "E\u1d63\u2091\u2097" in index
        # Copy LaTeX is untouched: still math mode, still from catalog values.
        assert "$E_{rel}$" in index
        assert "$2.639^{+0.002}_{-0.002}$" in index

        working = frame[frame["status"] == "working"].iloc[0]
        page = (site / "results" / (working["id"].replace("/", "__") + ".html")).read_text(
            encoding="utf-8"
        )
        assert 'data-tex="2.639^{+0.002}_{-0.002}"' in page
        assert 'data-tex="\\hbar\\Omega\\ \\text{aggregation}"' in page

    def test_site_ships_motion_tokens_and_mobile_baseline(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "viewport-fit=cover" in index
        assert 'name="theme-color"' in index
        assert 'name="color-scheme"' in index
        assert 'enterkeyhint="search"' in index
        css = (site / "assets" / "style.css").read_text(encoding="utf-8")
        assert "--ease-out: cubic-bezier(0.23, 1, 0.32, 1)" in css
        assert "(hover: hover) and (pointer: fine)" in css
        assert "-webkit-tap-highlight-color: transparent" in css
        assert "scale(0.97)" in css
        js = (site / "assets" / "app.js").read_text(encoding="utf-8")
        assert "is-instant" in js
        assert 'meta[name="theme-color"]' in js

    def test_empty_catalog_still_renders_index(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "empty"
        library.mkdir()
        site = build_site(library, pd.DataFrame())
        html = (site / "index.html").read_text(encoding="utf-8")
        assert "No results yet" in html

    def test_all_probing_library_shows_rows_by_default(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "probing-only"
        library.mkdir()
        _place(library, _he6_record("only"))
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        html = (site / "index.html").read_text(encoding="utf-8")
        assert 'id="hide-probing"' in html
        assert 'id="hide-probing" checked' not in html
        assert "(0⁺, T=1)(2)" in html or "(0" in html
        assert "E\u1d63\u2091\u2097" in html

    def test_legacy_catalogue_shows_probing_by_default(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "legacy-probing"
        library.mkdir()
        legacy = ResultRecord.build(
            subject=Subject.single(
                "6Li", StateRecord(J2=2, parity="+", T2=0, index=1)
            ),
            observable=Observable(slug="Eabs", name="Eabs", units="MeV"),
            computed=_computed(),
            run_stamp="2024-03-05_leg",
            lineage="legacy",
            artifacts={"histogram_plot": "histogram.png"},
            available=["histogram"],
        )
        _place(library, legacy, files={"histogram.png": _PLOT})
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        html = (site / "legacy.html").read_text(encoding="utf-8")
        assert 'id="hide-probing"' in html
        assert 'id="hide-probing" checked' not in html

    def test_multiple_source_files_listed_on_detail_page(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "multi-source"
        library.mkdir()
        record = _he6_record(
            "src",
            provenance=Provenance(
                source_file=StoredFile(
                    name="extract.xlsx",
                    sha256="ee" * 32,
                    path="sources/eeeeeeeeeeeeeeee/extract.xlsx",
                ),
                source_files=[
                    StoredFile(
                        name="dump_a.xlsx",
                        sha256="aa" * 32,
                        path="sources/aaaaaaaaaaaaaaaa/dump_a.xlsx",
                    ),
                    StoredFile(
                        name="dump_b.xlsx",
                        sha256="bb" * 32,
                        path="sources/bbbbbbbbbbbbbbbb/dump_b.xlsx",
                    ),
                ],
                prepared_file=StoredFile(
                    name="long.xlsx",
                    sha256="cc" * 32,
                    path="sources/cccccccccccccccc/long.xlsx",
                ),
            ),
        )
        _place(library, record, files={})
        frame, _ = build_catalog(library)
        row = frame.iloc[0]
        assert "dump_a.xlsx" in row["source_files_name"]
        assert "dump_b.xlsx" in row["source_files_name"]
        site = build_site(library, frame)
        html = (site / "results" / (row["id"].replace("/", "__") + ".html")).read_text(
            encoding="utf-8"
        )
        assert "dump_a.xlsx" in html
        assert "dump_b.xlsx" in html
        assert "original calculation file" in html
        assert "extract.xlsx" in html
        assert "extracted pivot" in html
        assert "long.xlsx" in html

    def test_selection_set_tabs_default_to_final(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "tabs"
        library.mkdir()
        bounds = {"Nmax": [2, 6], "hOmega": [13, 40]}
        provenance = Provenance(run_dir="run-one", source_sheet="0p2")
        _place(
            library,
            _he6_record(
                "2026-08-18_final",
                variant=Variant(
                    selection_set="final", bounds=bounds, potential="Daejeon16"
                ),
                provenance=provenance,
            ),
        )
        _place(
            library,
            _he6_record(
                "2026-08-18_all",
                variant=Variant(
                    selection_set="all_models", bounds=bounds, potential="Daejeon16"
                ),
                provenance=provenance,
            ),
        )
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "data-selection-tabs" not in index
        assert 'data-selection="all_models"' not in index
        assert 'data-selection="final"' in index
        assert 'data-selection-tab="all_models"' not in index
        all_csv = (site / "exports" / "all.csv").read_text(encoding="utf-8")
        nucleus_csv = (site / "exports" / "nucleus-6He.csv").read_text(encoding="utf-8")
        assert all_csv.count("\n") == 2  # header + final row
        assert nucleus_csv.count("\n") == 3  # header + both selection sets
        assert '"counts":{"legacy":0,"modern":1}' in (library / "build-info.js").read_text()

        nucleus = (site / "nucleus" / "6He.html").read_text(encoding="utf-8")
        assert "data-selection-tabs" in nucleus
        assert 'data-selection-tab="all_models"' in nucleus

        final_row = frame[frame["selection_set"] == "final"].iloc[0]
        page = (
            site / "results" / (final_row["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert "all_models" in page
        assert ">final<" in page

    def test_main_table_falls_back_to_all_models_when_no_final(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "no-final"
        library.mkdir()
        bounds = {"Nmax": [2, 12], "hOmega": [13, 40]}
        provenance = Provenance(run_dir="run-be", source_sheet="10Be")
        _place(
            library,
            _he6_record(
                "2025-06-11_all",
                variant=Variant(
                    selection_set="all_models", bounds=bounds, potential="Daejeon16"
                ),
                provenance=provenance,
            ),
        )
        _place(
            library,
            _he6_record(
                "2025-06-11_filt",
                variant=Variant(
                    selection_set="23_loss_straight_ns",
                    bounds=bounds,
                    potential="Daejeon16",
                ),
                provenance=provenance,
            ),
        )
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert 'data-selection="all_models"' in index
        assert 'data-selection="23_loss_straight_ns"' not in index
        all_csv = (site / "exports" / "all.csv").read_text(encoding="utf-8")
        nucleus_csv = (site / "exports" / "nucleus-6He.csv").read_text(encoding="utf-8")
        assert all_csv.count("\n") == 2  # header + all_models
        assert nucleus_csv.count("\n") == 3  # header + both sets
        nucleus = (site / "nucleus" / "6He.html").read_text(encoding="utf-8")
        assert 'data-selection-tab="all_models"' in nucleus
        assert 'data-selection-tab="23_loss_straight_ns"' in nucleus
        assert 'data-selection-tab="all_models"' in nucleus.split("23_loss")[0]

    def test_nmax_windows_section_groups_training_ranges(self, tmp_path):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        library = tmp_path / "nmax"
        library.mkdir()
        shared = dict(
            selection_set="final",
            potential="Daejeon16",
            filter_criteria=["all_passed"],
        )
        _place(
            library,
            _he6_record(
                "2026-08-18_n6",
                variant=Variant(bounds={"Nmax": [2, 6], "hOmega": [13, 40]}, **shared),
            ),
        )
        _place(
            library,
            _he6_record(
                "2026-08-18_n18",
                variant=Variant(bounds={"Nmax": [2, 18], "hOmega": [13, 40]}, **shared),
            ),
        )
        frame, _ = build_catalog(library)
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "[2, 6]" in index
        assert "[2, 18]" in index
        page = (
            site / "results" / (frame.iloc[0]["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert "Other Nmax windows" in page
        assert "[2, 6]" in page
        assert "[2, 18]" in page

    def test_comparisons_page_and_cross_links(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        working = frame[frame["status"] == "working"].iloc[0]
        (library / "comparisons").mkdir()
        (library / "comparisons" / "triplet.png").write_bytes(_PLOT)
        (library / "comparisons.toml").write_text(
            f'''[[figure]]
title = "Isospin triplet"
file = "comparisons/triplet.png"
caption = "A hand-made comparison."
results = ["{working["id"]}"]
''',
            encoding="utf-8",
        )
        site = build_site(library, frame)
        comparisons = (site / "comparisons.html").read_text(encoding="utf-8")
        assert "Isospin triplet" in comparisons
        assert "A hand-made comparison." in comparisons
        assert "../comparisons/triplet.png" in comparisons
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "Comparisons" in index
        nucleus = (site / "nucleus" / "6He.html").read_text(encoding="utf-8")
        assert "Isospin triplet" in nucleus
        detail = (
            site / "results" / (working["id"].replace("/", "__") + ".html")
        ).read_text(encoding="utf-8")
        assert "Isospin triplet" in detail


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

class TestExcel:
    def test_probing_omitted_unless_requested(self, library):
        pytest.importorskip("openpyxl")
        from openpyxl import load_workbook
        from results_library.views.excel import build_workbook

        frame, _ = build_catalog(library)
        path = build_workbook(library, frame, include_probing=False)
        workbook = load_workbook(path)
        assert "6He" in workbook.sheetnames
        he6 = workbook["6He"]
        # Header + the one curated row (the other 6He result is probing).
        assert he6.max_row == 2
        assert he6.cell(row=1, column=1).value == "Date"
        assert he6.cell(row=2, column=4).value == "Daejeon16"
        assert he6.cell(row=1, column=5).value == "LR schedule"
        assert he6.cell(row=1, column=12).value == "\u0127\u03a9 filter [min, max]"
        assert he6.cell(row=2, column=11).value == "[2, 6]"
        assert he6.cell(row=2, column=12).value == "[13, 40]"
        assert he6.cell(row=2, column=14).value == "working"
        assert he6.cell(row=2, column=15).value == "modern"
        assert he6.cell(row=2, column=16).value == "Own sample weights."

        # 16C transition is still probing, so it is not shown.
        assert "16C" not in workbook.sheetnames

        full = build_workbook(library, frame, include_probing=True)
        shown = load_workbook(full)
        assert "16C" in shown.sheetnames
        assert shown["6He"].max_row == 3
        # Periodic-table order: He (Z=2) before C (Z=6). "about" is first.
        assert shown.sheetnames.index("6He") < shown.sheetnames.index("16C")

    def test_hyperlinks_point_at_plot_and_detail_page(self, library):
        pytest.importorskip("openpyxl")
        from openpyxl import load_workbook
        from results_library.views.excel import build_workbook

        frame, _ = build_catalog(library)
        path = build_workbook(library, frame, include_probing=False)
        sheet = load_workbook(path)["6He"]
        plot_cell = sheet.cell(row=2, column=21)  # Plot
        details = sheet.cell(row=2, column=24)  # Details
        assert plot_cell.hyperlink is not None
        assert "histogram.png" in str(plot_cell.hyperlink.target)
        assert details.hyperlink is not None
        assert str(details.hyperlink.target).endswith(".html")

    def test_empty_probing_only_library_explains_itself(self, tmp_path):
        pytest.importorskip("openpyxl")
        from openpyxl import load_workbook
        from results_library.views.excel import build_workbook

        library = tmp_path / "probing-only"
        library.mkdir()
        _place(library, _he6_record("only"), files={})
        frame, _ = build_catalog(library)
        path = build_workbook(library, frame, include_probing=False)
        sheet = load_workbook(path).worksheets[1]  # after the 'about' sheet
        assert "exploratory" in str(sheet.cell(row=2, column=1).value).lower()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

class TestCLI:
    def test_build_writes_catalog_site_and_workbook(self, library):
        pytest.importorskip("jinja2")
        pytest.importorskip("openpyxl")
        assert cli_main(["build", "--library", str(library)]) == 0
        assert (library / "catalog.parquet").exists()
        assert (library / "catalog.db").exists()
        assert (library / "site" / "index.html").exists()
        assert (library / "site" / "legacy.html").exists()
        assert (library / "index.html").exists()
        assert (library / "legacy.html").exists()
        assert (library / "README.txt").exists()
        assert (library / "legacy.html").exists()
        assert (library / "calculation_results.xlsx").exists()
        # The human layer is never overwritten.
        text = (library / "annotations.toml").read_text(encoding="utf-8")
        assert "Own sample weights." in text

    def test_lint_exits_nonzero_on_errors(self, tmp_path):
        library = tmp_path / "bad"
        library.mkdir()
        record = _he6_record("same")
        _place(library, record, files={})
        _place(library, record, path_id="other/copy/of/same", files={})
        assert cli_main(["lint", "--library", str(library)]) == 1

    def test_missing_library_path_exits_2(self, tmp_path, monkeypatch):
        monkeypatch.delenv("RESULTS_LIBRARY", raising=False)
        with pytest.raises(SystemExit) as caught:
            cli_main(["build"])
        assert caught.value.code == 2

    def test_config_supplies_library_path(self, library, tmp_path):
        pytest.importorskip("jinja2")
        config = tmp_path / "config.toml"
        escaped = str(library).replace("\\", "/")
        config.write_text(
            f'[results_library]\npath = "{escaped}"\n',
            encoding="utf-8",
        )
        assert cli_main(["catalog", "--config", str(config)]) == 0
        assert (library / "catalog.parquet").exists()

    def test_annotations_file_untouched_by_build(self, library):
        pytest.importorskip("jinja2")
        original = (library / "annotations.toml").read_bytes()
        assert cli_main(["build", "--library", str(library), "--no-excel"]) == 0
        assert (library / "annotations.toml").read_bytes() == original

    def test_migrate_selection_folders_rewrites_v1_layout(self, tmp_path):
        library = tmp_path / "legacy"
        library.mkdir()
        record = _he6_record("2026-08-18_15-02-11")
        data = json.loads(record.to_json())
        variant_hash = data["variant"]["variant_hash"]
        old_id = f"6He/0p-T1-n2/Erel/2026-08-18_15-02-11_{variant_hash}"
        data["id"] = old_id
        data["schema_version"] = 1
        data["variant"].pop("cohort_hash", None)
        bundle = library / "bundles" / Path(*old_id.split("/"))
        bundle.mkdir(parents=True)
        (bundle / "result.json").write_text(json.dumps(data), encoding="utf-8")
        (library / "annotations.toml").write_text(
            f'["{old_id}"]\nnote = "keep"\n',
            encoding="utf-8",
        )

        assert cli_main(["migrate-selection-folders", "--library", str(library)]) == 0
        remaining = list((library / "bundles").rglob("result.json"))
        assert len(remaining) == 1
        moved = json.loads(remaining[0].read_text(encoding="utf-8"))
        parts = moved["id"].split("/")
        assert len(parts) == 5
        assert parts[4].startswith("final_")
        assert remaining[0].parent.name.startswith("final_")
        assert remaining[0].parent.parent.name.endswith(moved["variant"]["cohort_hash"])
        assert old_id not in (library / "annotations.toml").read_text(encoding="utf-8")
        assert moved["id"] in (library / "annotations.toml").read_text(encoding="utf-8")

    def test_migrate_lineage_folders_uses_legacy_code_tag(self, tmp_path):
        library = tmp_path / "lin-mig"
        library.mkdir()
        modern = _he6_record("mod")
        tagged = ResultRecord.build(
            subject=Subject.single(
                "6Li", StateRecord(J2=2, parity="+", T2=0, index=1)
            ),
            observable=Observable(slug="Eabs", name="Eabs", units="MeV"),
            computed=_computed(),
            run_stamp="leg",
            artifacts={},
            available=[],
        )
        already = _he6_record("already")

        for record in (modern, tagged):
            data = json.loads(record.to_json())
            data.pop("lineage", None)
            bundle = library / "bundles" / Path(*record.id.split("/"))
            bundle.mkdir(parents=True, exist_ok=True)
            (bundle / "result.json").write_text(
                json.dumps(data), encoding="utf-8"
            )
        _place(library, already, files={})
        library.joinpath("annotations.toml").write_text(
            f'["{tagged.id}"]\ntags = ["legacy-code"]\n',
            encoding="utf-8",
        )

        assert cli_main(
            ["migrate-lineage-folders", "--library", str(library), "--dry-run"]
        ) == 0
        still_unprefixed = [
            p for p in (library / "bundles").rglob("result.json")
            if "modern" not in p.parts and "legacy" not in p.parts
        ]
        assert len(still_unprefixed) == 2

        assert cli_main(["migrate-lineage-folders", "--library", str(library)]) == 0
        modern_path = library / "bundles" / "modern" / Path(*modern.id.split("/")) / "result.json"
        legacy_path = library / "bundles" / "legacy" / Path(*tagged.id.split("/")) / "result.json"
        already_path = library / "bundles" / "modern" / Path(*already.id.split("/")) / "result.json"
        assert modern_path.is_file()
        assert legacy_path.is_file()
        assert already_path.is_file()
        assert json.loads(modern_path.read_text(encoding="utf-8"))["lineage"] == "modern"
        assert json.loads(legacy_path.read_text(encoding="utf-8"))["lineage"] == "legacy"
        assert not (library / "bundles" / Path(*modern.id.split("/")) / "result.json").exists()

    def test_library_flag_works_before_or_after_subcommand(self, library):
        assert cli_main(["--library", str(library), "catalog"]) == 0
        assert cli_main(["catalog", "--library", str(library)]) == 0


# ---------------------------------------------------------------------------
# Vendor copy
# ---------------------------------------------------------------------------

class TestVendorSync:
    def test_vendor_schema_is_complete_and_importable(self):
        vendor = ROOT / "results_library" / "vendor" / "results_schema"
        for name in SCHEMA_FILES:
            assert (vendor / name).exists(), name
        from results_schema.models import SCHEMA_VERSION

        assert SCHEMA_VERSION == 3

    def test_vendor_matches_pipeline_when_source_is_available(self):
        source = source_dir()
        if source is None or not source.is_dir():
            sibling = ROOT.parent / "2026 rework" / "results_schema"
            source = sibling if sibling.is_dir() else None
        if source is None:
            pytest.skip("pipeline results_schema not checked out next to this repo")
        stale = sync_schema(check_only=True, source=source)
        assert stale == 0, "run: python -m results_library.sync_schema --source <pipeline>/results_schema"

    def test_sync_without_source_exits_2(self, monkeypatch):
        from results_library.sync_schema import main as sync_main

        monkeypatch.delenv("RESULTS_SCHEMA_SOURCE", raising=False)
        assert sync_main(["--check"]) == 2


# ---------------------------------------------------------------------------
# Cross-nucleus identity in the catalog
# ---------------------------------------------------------------------------

class TestCrossNucleus:
    def test_primary_subject_plus_reference(self, tmp_path):
        library = tmp_path / "xref"
        library.mkdir()
        record = _c17_relative()
        _place(library, record, files={"histogram.png": _PLOT})
        frame, _ = build_catalog(library)
        row = frame.iloc[0]
        assert row["nucleus"] == "17C"
        assert row["observable_slug"] == "Erel_vs_16C_gs"
        assert row["reference_nucleus"] == "16C"
        assert row["reference_alias"] == "gs"
        assert "--to--" not in row["id"]


# ---------------------------------------------------------------------------
# Changes, and the optional paper-site hook
# ---------------------------------------------------------------------------

class TestChangesAndPapers:
    def test_changelog_sentence_is_in_the_header(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        working = frame[frame["status"] == "working"].iloc[0]
        (library / "changelog.json").write_text(
            json.dumps(
                {
                    "changes": [
                        {
                            "id": "2026-10-02-note",
                            "date": "2026-10-02",
                            "message": "Legacy 2H extrapolations are added.",
                            "nucleus": "6He",
                            "paper": "mazur2024machine",
                            "results": [working["id"]],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        site = build_site(library, frame)
        index = (site / "index.html").read_text(encoding="utf-8")
        assert "Legacy 2H extrapolations are added." in index
        assert 'id="changes-toggle"' in index
        assert "storage-toggle" in index
        assert "Extrapolation B" in index
        assert ">Papers<" not in index
        assert "mazur2024machine" not in index
        assert "6He" in index

    def test_paper_link_in_changelog_requires_the_flag(self, library):
        pytest.importorskip("jinja2")
        from results_library.views.site import build_site

        frame, _ = build_catalog(library)
        (library / "changelog.json").write_text(
            json.dumps(
                {
                    "changes": [
                        {
                            "id": "2026-10-02-paper",
                            "date": "2026-10-02",
                            "message": "A paper was linked.",
                            "paper": "mazur2024machine",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (library / "paper-site").mkdir()
        (library / "paper-site" / "index.html").write_text("<p>leftover</p>", encoding="utf-8")
        plain = build_site(library, frame)
        plain_html = (plain / "index.html").read_text(encoding="utf-8")
        assert "Extrapolation B" in plain_html
        assert ">Papers<" not in plain_html
        assert "mazur2024machine" not in plain_html

        linked = build_site(
            library,
            frame,
            include_papers=True,
            paper_links={
                frame.iloc[0]["id"]: [
                    {
                        "id": "mazur2024machine",
                        "title": "Machine Learning in the Problem of Extrapolating Variational Calculations in Nuclear Physics",
                        "href": "paper-site/mazur2024machine.html",
                    }
                ]
            },
        )
        html = (linked / "index.html").read_text(encoding="utf-8")
        assert "storage-toggle" in html
        assert ">Papers<" in html
        assert "paper-site/mazur2024machine.html" in html
        result_page = linked / "results" / (frame.iloc[0]["id"].replace("/", "__") + ".html")
        result_html = result_page.read_text(encoding="utf-8")
        assert "Published in" in result_html
        assert "Machine Learning in the Problem of Extrapolating" in result_html

    def test_plain_build_does_not_import_paper_storage(self, tmp_path):
        pytest.importorskip("jinja2")
        library = tmp_path / "empty"
        library.mkdir()
        (library / "bundles").mkdir()
        for name in list(sys.modules):
            if name == "paper_storage" or name.startswith("paper_storage."):
                del sys.modules[name]
        assert cli_main(["build", "--library", str(library), "--no-excel"]) == 0
        assert not any(
            name == "paper_storage" or name.startswith("paper_storage.")
            for name in sys.modules
        )

    def test_with_papers_stops_before_the_calculation_site(self, tmp_path):
        library = tmp_path / "empty"
        library.mkdir()
        (library / "bundles").mkdir()
        assert cli_main(["build", "--library", str(library), "--with-papers", "--no-excel"]) == 1
        assert not (library / "site" / "index.html").exists()
        assert not (library / "index.html").exists()
        assert not (library / "catalog.parquet").exists()


class TestJointEnsemble:
    def test_old_records_stay_valid_and_joint_outputs_share_one_network(self, tmp_path):
        from results_library.ensembles import same_trained_network
        from results_schema.models import EnsembleInfo

        library = tmp_path / "library"
        old = _he6_record("2026-08-18_old")
        assert old.ensemble is None
        _place(library, old)
        joint = EnsembleInfo(
            pipeline_mode="multi_output",
            ensemble_id="2026-12-03_10-06-12_abcd1234",
            n_ensembles=1,
            n_outputs=3,
            output_columns=["rp", "rn", "rm"],
            topology=[2, 10, 10, 10, 3],
            selection_name="final",
            selection_require_all=["all_passed"],
            selection_combines="and_across_outputs",
        )
        rp = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rp", name="rp", units="fm"),
            computed=_computed(median=2.43),
            run_stamp=joint.ensemble_id,
            ensemble=joint,
        )
        rn = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rn", name="rn", units="fm"),
            computed=_computed(median=2.42),
            run_stamp=joint.ensemble_id,
            ensemble=joint,
        )
        baseline = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rp", name="rp", units="fm"),
            computed=_computed(median=2.40),
            run_stamp="2026-12-04_baseline_ffff0000",
            ensemble=EnsembleInfo(
                pipeline_mode="single",
                ensemble_id="2026-12-04_baseline_ffff0000",
                n_ensembles=1,
                n_outputs=1,
                output_columns=["rp"],
                topology=[2, 10, 10, 10, 1],
                selection_name="final",
                selection_combines="this_output",
            ),
        )
        _place(library, rp)
        _place(library, rn)
        _place(library, baseline)
        frame, _scan = build_catalog(library)
        modes = dict(zip(frame["observable"], frame["pipeline_mode"]))
        assert modes["Erel"] is None or pd.isna(modes["Erel"])
        joint_rows = frame[frame["pipeline_mode"] == "multi_output"]
        assert set(joint_rows["cotrained_outputs"]) == {"rp; rn; rm"}
        assert joint_rows["ensemble_id"].nunique() == 1
        assert same_trained_network(joint_rows.iloc[0], joint_rows.iloc[1])
        rp_rows = frame[frame["observable"] == "rp"]
        assert not same_trained_network(rp_rows.iloc[0], rp_rows.iloc[1])
        issues = lint_library(library, scan_bundles(library))
        assert not any(issue.kind.startswith("ensemble") for issue in issues)

    def test_lint_rejects_a_joint_bundle_that_drops_its_column(self, tmp_path):
        from results_schema.models import EnsembleInfo

        library = tmp_path / "library"
        record = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rm", name="rm", units="fm"),
            computed=_computed(median=2.41),
            run_stamp="2026-12-03_joint",
            ensemble=EnsembleInfo(
                pipeline_mode="multi_output",
                ensemble_id="2026-12-03_joint",
                n_ensembles=1,
                n_outputs=2,
                output_columns=["rp", "rn"],
                selection_combines="and_across_outputs",
            ),
        )
        _place(library, record)
        issues = lint_library(library, scan_bundles(library))
        assert any(issue.kind == "ensemble-output" for issue in issues)

    def test_multi_configuration_bundles_list_their_siblings(self, tmp_path):
        from results_library.ensembles import same_trained_network
        from results_schema.models import EnsembleInfo, Provenance, SiblingEnsemble

        library = tmp_path / "library"
        shared = dict(
            pipeline_mode="multi_configuration",
            n_ensembles=2,
            n_outputs=1,
            topology=[2, 1],
            selection_name="final",
            selection_combines="this_output",
        )
        rp = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rp", name="rp", units="fm"),
            computed=_computed(median=2.43),
            run_stamp="2026-12-04_rp",
            provenance=Provenance(run_dir="one-run"),
            ensemble=EnsembleInfo(
                ensemble_id="2026-12-04_rp",
                output_columns=["rp"],
                sibling_ensembles=[
                    SiblingEnsemble(
                        config_name="rn/Nmax=[4,18]_hOmega=[8,40]",
                        output_column="rn",
                        ensemble_id="2026-12-04_rn",
                        sheet="rn",
                    )
                ],
                **shared,
            ),
        )
        rn = ResultRecord.build(
            subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
            observable=Observable(slug="rn", name="rn", units="fm"),
            computed=_computed(median=2.42),
            run_stamp="2026-12-04_rn",
            provenance=Provenance(run_dir="one-run"),
            ensemble=EnsembleInfo(
                ensemble_id="2026-12-04_rn",
                output_columns=["rn"],
                sibling_ensembles=[
                    SiblingEnsemble(
                        config_name="rp/Nmax=[4,18]_hOmega=[8,40]",
                        output_column="rp",
                        ensemble_id="2026-12-04_rp",
                        sheet="rp",
                    )
                ],
                **shared,
            ),
        )
        _place(library, rp)
        _place(library, rn)
        frame, _scan = build_catalog(library)
        assert set(frame["sibling_ensembles"]) == {
            "rn/Nmax=[4,18]_hOmega=[8,40]",
            "rp/Nmax=[4,18]_hOmega=[8,40]",
        }
        assert not same_trained_network(frame.iloc[0], frame.iloc[1])
        assert not any(
            issue.kind == "ensemble-siblings"
            for issue in lint_library(library, scan_bundles(library))
        )

    def test_same_directory_name_does_not_merge_two_launches(self, tmp_path):
        from results_schema.models import EnsembleInfo, Provenance, SiblingEnsemble

        library = tmp_path / "library"

        def _pair(stamp: str, left: str, right: str):
            shared = dict(
                pipeline_mode="multi_configuration",
                n_ensembles=2,
                n_outputs=1,
                selection_combines="this_output",
            )
            first_id = f"{stamp}_{left}"
            second_id = f"{stamp}_{right}"
            return (
                ResultRecord.build(
                    subject=Subject.single(
                        "6Li", StateRecord(J2=2, parity="+", T2=0, index=1)
                    ),
                    observable=Observable(slug="rp", name="rp", units="fm"),
                    computed=_computed(median=2.4),
                    run_stamp=first_id,
                    provenance=Provenance(run_dir="run"),
                    ensemble=EnsembleInfo(
                        ensemble_id=first_id,
                        output_columns=["rp"],
                        sibling_ensembles=[
                            SiblingEnsemble(
                                config_name="rn/bounds",
                                output_column="rn",
                                ensemble_id=second_id,
                                sheet="rn",
                            )
                        ],
                        **shared,
                    ),
                ),
                ResultRecord.build(
                    subject=Subject.single(
                        "6Li", StateRecord(J2=2, parity="+", T2=0, index=1)
                    ),
                    observable=Observable(slug="rn", name="rn", units="fm"),
                    computed=_computed(median=2.4),
                    run_stamp=second_id,
                    provenance=Provenance(run_dir="run"),
                    ensemble=EnsembleInfo(
                        ensemble_id=second_id,
                        output_columns=["rn"],
                        sibling_ensembles=[
                            SiblingEnsemble(
                                config_name="rp/bounds",
                                output_column="rp",
                                ensemble_id=first_id,
                                sheet="rp",
                            )
                        ],
                        **shared,
                    ),
                ),
            )

        for record in _pair("2026-12-04_12-00-00", "aaaaaaa1", "bbbbbbb2"):
            _place(library, record)
        for record in _pair("2026-12-05_12-00-00", "ccccccc3", "ddddddd4"):
            _place(library, record)
        issues = lint_library(library, scan_bundles(library))
        assert not any(issue.kind == "ensemble-siblings" for issue in issues)


# ---------------------------------------------------------------------------
# Extrapolation B: mixed attachment vs standalone
# ---------------------------------------------------------------------------

def _c17_result(observable: str, median: float, run_stamp: str) -> ResultRecord:
    return ResultRecord.build(
        subject=Subject.single(
            "17C", StateRecord(J2=3, parity="+", T2=5, index=1)
        ),
        observable=Observable(slug=observable, name=observable, units="MeV"),
        computed=_computed(median=median),
        run_stamp=run_stamp,
        variant=Variant(
            selection_set="final",
            bounds={"Nmax": [2, 6], "hOmega": [10, 40]},
            potential="Daejeon16",
        ),
        provenance=Provenance(run_dir="ann-run", source_sheet="(3_2+,5_2)(1)"),
        status="working",
    )


def _write_state_record(
    library: Path,
    *,
    j2: int,
    index: int,
    slug: str,
    lineage: str = "modern",
    parity: str = "+",
) -> None:
    directory = (
        library / "bundles" / lineage / "17C" / slug / "extrapolation_b" / "2026-12-16_09-00-00"
    )
    directory.mkdir(parents=True)
    payload = {
        "schema_version": 3,
        "record_kind": "state_extrapolation_b",
        "nucleus": "17C",
        "state": {"J2": j2, "parity": parity, "T2": 5, "index": index},
        "potential": "Daejeon16",
        "run_stamp": "2026-12-16_09-00-00",
        "lineage": lineage,
        "provenance": {
            "energy_column": "Eabs",
            "source_workbook": "17C Dj16 Eabs long.xlsx",
            "source_sheet": f"({j2}/2+,5/2)({index})",
            "run_dir": "17C-exb",
        },
        "extrapolation_b": dict(_EXB_BLOCK),
        "available": ["extrapolation_b"],
        "artifacts": {
            "extrapolation_b_plot": "extrapolation_b_Eabs.jpg",
            "extrapolation_b_data": "extrapolation_b_Eabs.parquet",
            "extrapolation_b_curve_csv": "extrapolation_b_Eabs_curve.csv",
        },
    }
    (directory / "extrapolation_b.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    (directory / "extrapolation_b_Eabs.jpg").write_bytes(b"\xff\xd8")
    (directory / "extrapolation_b_Eabs.parquet").write_bytes(b"pq")
    (directory / "extrapolation_b_Eabs_curve.csv").write_text(
        "hOmega,E_inf,selected\n18,-112.34924828446657,true\n",
        encoding="utf-8",
    )


class TestExtrapolationB:
    def test_state_record_is_not_a_result_and_is_shared_by_observables(self, tmp_path):
        pytest.importorskip("jinja2")
        pytest.importorskip("openpyxl")
        from openpyxl import load_workbook

        from results_library.views.app import build_explorer, headline_ids
        from results_library.views.excel import build_workbook
        from results_library.views.site import build_site

        library = tmp_path / "state-exb"
        library.mkdir()
        source_rel = "sources/aaaaaaaaaaaaaaaa/17C_Dj16_poz_upd.xlsx"
        source_path = library / source_rel
        source_path.parent.mkdir(parents=True)
        source_path.write_bytes(b"xlsx")
        eabs = _with_extrapolation_b(_c17_result("Eabs", 1.5, "2026-08-18_15-02-11"))
        eabs.provenance.source_files = [
            StoredFile(
                name="17C_Dj16_poz_upd.xlsx",
                sha256="a" * 64,
                path=source_rel,
            )
        ]
        ethr = _c17_result("Ethr", 4.25, "2026-08-18_16-00-00")
        _place(library, eabs, files=_b_files())
        _place(library, ethr, files={"histogram.png": _PLOT, "histogram.parquet": b"pq", "histogram.csv": _CSV})
        _write_state_record(library, j2=3, index=1, slug="3_2p-T5_2-n1")
        _write_state_record(library, j2=3, index=1, slug="3_2p-T5_2-n1", lineage="legacy")
        _write_state_record(library, j2=5, index=1, slug="5_2p-T5_2-n1")
        _write_state_record(
            library, j2=1, index=1, slug="1_2m-T5_2-n1", lineage="legacy", parity="-"
        )

        frame, scan = build_catalog(library)
        assert set(frame["observable"]) == {"Eabs", "Ethr"}
        assert set(frame["selection_set"]) == {"final"}
        eabs_row = frame.loc[frame["observable"] == "Eabs"].iloc[0]
        assert eabs_row["median"] == pytest.approx(1.5)
        assert eabs_row["exb_quoted_E_inf"] == pytest.approx(_EXB_BLOCK["quoted_E_inf"])
        assert eabs_row["median"] != pytest.approx(eabs_row["exb_quoted_E_inf"])
        assert "extrapolation_b" not in set(frame["id"].str.split("/").str[2])
        assert headline_ids(frame.to_dict(orient="records")) == {eabs.id, ethr.id}
        issues = lint_library(library, scan)
        assert not any(issue.kind == "state-extrapolation" for issue in issues)

        build_site(library, frame)
        eabs_page = (library / "site" / "results" / (eabs.id.replace("/", "__") + ".html")).read_text(encoding="utf-8")
        assert "Median (central value)" in eabs_page
        assert 'class="exb-row' not in eabs_page
        assert "One E∞ value per state" not in eabs_page
        assert "1.500" in eabs_page or "1.5" in eabs_page
        nucleus = (library / "site" / "nucleus" / "17C.html").read_text(encoding="utf-8")
        assert "5/2" in nucleus
        assert 'data-nucleus-tab="exb"' not in nucleus
        assert 'class="exb-row' not in nucleus
        assert "Extrapolation B" in nucleus  # top-level nav link
        index = (library / "site" / "index.html").read_text(encoding="utf-8")
        assert "Extrapolation B" in index
        assert 'href="extrapolation-b.html"' in index
        catalogue = (library / "site" / "extrapolation-b.html").read_text(encoding="utf-8")
        assert 'class="exb-row' in catalogue
        assert catalogue.count('class="exb-row') == 3
        assert "16 Dec 2026" in catalogue
        assert "-112.349" in catalogue
        assert "[2, 4, 6]" in catalogue
        assert "var. minimum" in catalogue
        assert "Z against N" in catalogue
        assert "exb-scheme" in catalogue
        assert "(3/2" in catalogue and "(1)" in catalogue
        assert "Curve CSV" not in catalogue
        assert 'data-tex="E_{\\mathrm{abs}}"' in catalogue
        assert 'class="unit">(MeV)</span>' in catalogue
        assert " · [" not in catalogue  # selected ħΩ only in the table
        assert 'data-sort="text"' in catalogue
        assert 'data-sort="number"' in catalogue
        assert 'aria-label="Training-code path"' not in catalogue
        assert 'class="row-open"' in catalogue
        exb_head = catalogue.split("<thead>", 1)[1].split("</thead>", 1)[0]
        assert ">Status<" not in exb_head
        assert "status-exb" not in catalogue
        calc_head = index.split("<thead>", 1)[1].split("</thead>", 1)[0]
        assert ">Status<" in calc_head
        detail_name = "17C__3_2p-T5_2-n1__modern__2026-12-16_09-00-00.html"
        assert f"results/{detail_name}" in catalogue
        detail = (library / "site" / "results" / detail_name).read_text(encoding="utf-8")
        assert 'data-tex="E_{\\infty}"' in detail
        assert "Median (central value)" not in detail
        assert "<li><a " in detail and "Plot</a></li>" in detail
        assert "Parquet</a></li>" in detail
        assert "Curve CSV</a></li>" in detail
        assert "extrapolation_b_Eabs.jpg" in detail
        assert "extrapolation-b.html" in detail
        assert "plots-single" in detail
        assert "17C_Dj16_poz_upd.xlsx" in detail
        assert "original calculation file" in detail
        assert detail.count("original calculation file") == 1
        assert "17C_Daej16_NCSM_poz.xlsx" not in detail
        assert 'aria-label="Training-code path"' not in detail

        build_explorer(library, frame)
        text = (library / "explorer" / "catalog.js").read_text(encoding="utf-8")
        payload = json.loads(text[len("window.CATALOG = "):-2])
        assert {row["observable"] for row in payload["rows"]} == {"Eabs", "Ethr"}
        assert {row["id"] for row in payload["rows"] if row["headline"]} == {eabs.id, ethr.id}
        assert {item["state_slug"] for item in payload["state_extrapolations"]} == {
            "3_2p-T5_2-n1",
            "5_2p-T5_2-n1",
            "1_2m-T5_2-n1",
        }
        assert len(payload["state_extrapolations"]) == 3
        first = payload["state_extrapolations"][0]
        assert first["run_date_label"] == "16 Dec 2026"
        assert first["value_label"] == "-112.349"
        assert first["nmax_range"] == "[2, 4, 6]"
        assert first["uncertainty"] is None
        assert not str(first.get("state_display_latex") or "").startswith("$")
        assert not str(first.get("state_latex") or "").startswith("$")
        assert {row["state_slug"] for row in payload["rows"]} == {"3_2p-T5_2-n1"}
        explorer_js = (library / "explorer" / "explorer.js").read_text(encoding="utf-8")
        assert 'nucleiMap("exb")' in explorer_js
        assert "exbLevelScheme" in explorer_js
        assert "var. minimum" in explorer_js
        assert "stroke-dasharray" not in (library / "explorer" / "explorer.css").read_text(encoding="utf-8")
        assert 'style="stroke:' in explorer_js
        assert "For this state and interaction" not in explorer_js
        assert "stateExbPanel" not in explorer_js
        assert "stateExbRef" not in explorer_js
        assert "data-open-exb" in explorer_js
        assert 'data-nview="exb"' not in explorer_js
        assert 'data-lib="exb"' in (library / "explorer.html").read_text(encoding="utf-8")
        assert "exbCatalogueRoute" in explorer_js
        assert ">All results</a>" in explorer_js
        assert ">All states</a>" not in explorer_js
        assert "#exb/n/" in explorer_js
        assert "state.exbNuc" in explorer_js and "state.exbState" in explorer_js
        assert "data-exb-sort" in explorer_js
        assert 'exbSortTh("status"' not in explorer_js
        assert "data-exb-lib" not in explorer_js
        assert "library_files" in explorer_js
        assert "eInfTex" in explorer_js and "eAbsObs" in explorer_js
        assert "E_{\\\\infty}" in explorer_js
        assert "E_{\\\\mathrm{abs}}" in explorer_js
        assert ">Plot</a></li>" in explorer_js
        assert ">Parquet</a></li>" in explorer_js
        assert ">Curve CSV</a></li>" in explorer_js
        assert "&gt;</button>" not in explorer_js
        assert "One E∞ value per state" not in explorer_js
        assert "State supplement. E∞ is not" not in explorer_js
        assert "One E∞ value per state" not in catalogue

        book = load_workbook(build_workbook(library, frame, include_probing=True))
        headers = [book["17C"].cell(1, column).value for column in range(1, book["17C"].max_column + 1)]
        assert "Extrapolation B E∞" not in headers
        medians = [
            book["17C"].cell(row, headers.index("median") + 1).value
            for row in range(2, book["17C"].max_row + 1)
        ]
        assert sorted(medians) == pytest.approx([1.5, 4.25])
        extra = book["Extrapolation B"]
        assert extra.max_row == 4
        assert {extra.cell(row, 2).value for row in range(2, 4)}
        energies = [extra.cell(row, 5).value for row in range(2, 4)]
        assert energies == pytest.approx([_EXB_BLOCK["quoted_E_inf"], _EXB_BLOCK["quoted_E_inf"]])


def test_distinct_nmax_triplets_stay_separate_for_one_state():
    from results_library.state_extrapolations import unique_state_extrapolations

    records = [
        {
            "nucleus": "2H",
            "state_slug": "1p-T0-n1",
            "potential": "NijmegenII",
            "lineage": "modern",
            "run_stamp": "2026-12-29_22-47-37",
            "run_datetime": "2026-12-29T22:47:37",
            "nmax_range": "[58, 66]",
        },
        {
            "nucleus": "2H",
            "state_slug": "1p-T0-n1",
            "potential": "NijmegenII",
            "lineage": "legacy",
            "run_stamp": "2026-12-29_22-47-37",
            "run_datetime": "2026-12-29T22:47:37",
            "nmax_range": "[58, 66]",
        },
        {
            "nucleus": "2H",
            "state_slug": "1p-T0-n1",
            "potential": "NijmegenII",
            "lineage": "modern",
            "run_stamp": "2026-12-29_22-47-38",
            "run_datetime": "2026-12-29T22:47:38",
            "nmax_range": "[60, 68]",
        },
    ]
    chosen = unique_state_extrapolations(records)
    assert [item["nmax_range"] for item in chosen] == ["[60, 68]", "[58, 66]"]
    assert {item["lineage"] for item in chosen} == {"modern"}


def test_each_lineage_sees_its_own_extrapolation_copy():
    from results_library.state_extrapolations import matching_state

    records = [
        {
            "nucleus": "17C",
            "state_slug": "3_2p-T5_2-n1",
            "potential": "Daejeon16",
            "lineage": "modern",
            "run_stamp": "2026-12-16_00-43-20",
            "plot": "bundles/modern/17C/3_2p-T5_2-n1/extrapolation_b/plot.jpg",
        },
        {
            "nucleus": "17C",
            "state_slug": "3_2p-T5_2-n1",
            "potential": "Daejeon16",
            "lineage": "legacy",
            "run_stamp": "2026-12-16_00-43-20",
            "plot": "bundles/legacy/17C/3_2p-T5_2-n1/extrapolation_b/plot.jpg",
        },
    ]
    modern = matching_state(
        records,
        nucleus="17C",
        state_slug_value="3_2p-T5_2-n1",
        potential="Daejeon16",
        lineage="modern",
    )
    legacy = matching_state(
        records,
        nucleus="17C",
        state_slug_value="3_2p-T5_2-n1",
        potential="Daejeon16",
        lineage="legacy",
    )
    assert [item["plot"] for item in modern] == [
        "bundles/modern/17C/3_2p-T5_2-n1/extrapolation_b/plot.jpg"
    ]
    assert [item["plot"] for item in legacy] == [
        "bundles/legacy/17C/3_2p-T5_2-n1/extrapolation_b/plot.jpg"
    ]


def test_extrapolation_view_reads_triplet_variational_minimum_and_uncertainty(tmp_path):
    from results_library.state_extrapolations import (
        attach_source_files,
        load_state_extrapolations,
    )

    directory = (
        tmp_path / "bundles" / "modern" / "2H" / "1p-T0-n1" / "extrapolation_b" / "2026-12-30_00-10-00"
    )
    directory.mkdir(parents=True)
    payload = {
        "schema_version": 3,
        "record_kind": "state_extrapolation_b",
        "nucleus": "2H",
        "state": {"J2": 2, "parity": "+", "T2": 0, "index": 1},
        "potential": "Daejeon16",
        "run_stamp": "2026-12-30_00-10-00",
        "lineage": "modern",
        "provenance": {"energy_column": "Eabs"},
        "extrapolation_b": {
            "quoted_hOmega": 9.0,
            "quoted_E_inf": -2.223310027624243,
            "variational_hOmega": 9.0,
            "broader_uncertainty": 0.005177439388734939,
            "fit_valid": True,
            "supported": True,
            "nmax": [16.0, 18.0, 20.0],
        },
        "available": ["extrapolation_b"],
        "artifacts": {
            "extrapolation_b_plot": "extrapolation_b_Eabs.jpg",
            "extrapolation_b_record": "extrapolation_b_record.json",
        },
    }
    (directory / "extrapolation_b.json").write_text(json.dumps(payload), encoding="utf-8")
    (directory / "extrapolation_b_record.json").write_text(
        json.dumps(
            {
                "quoted_E_inf": -2.223310027624243,
                "variational_energy": -2.22331,
                "variational_hOmega": 9.0,
                "broader_uncertainty": 0.005177439388734939,
                "fit_valid": True,
                "nmax": [16.0, 18.0, 20.0],
            }
        ),
        encoding="utf-8",
    )
    (directory / "extrapolation_b_Eabs.jpg").write_bytes(b"\xff\xd8")

    records = load_state_extrapolations(tmp_path)
    assert len(records) == 1
    item = records[0]
    assert item["nmax_range"] == "[16, 18, 20]"
    assert item["variational_energy"] == pytest.approx(-2.22331)
    assert item["variational_label"] == "-2.223"
    assert item["uncertainty"] == pytest.approx(0.005177439388734939)
    assert item["value_label"] == "-2.223 ± 0.005"

    nijmegen = tmp_path / "sources" / "nijmegen" / "example train data deuteron NijmegenII.xlsx"
    nijmegen.parent.mkdir(parents=True)
    nijmegen.write_bytes(b"xlsx")
    attached = attach_source_files(
        records,
        [
            {
                "nucleus": "2H",
                "state_slug": "1p-T0-n1",
                "potential": "NijmegenII",
                "source_files_path": "sources/nijmegen/example train data deuteron NijmegenII.xlsx",
                "source_files_name": "example train data deuteron NijmegenII.xlsx",
                "source_files_sha256": "",
            }
        ],
        tmp_path,
    )
    assert attached[0]["source_files"] == []

