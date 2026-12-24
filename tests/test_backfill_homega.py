"""Dry-run backfill counts, using a temporary library only."""

import json
from pathlib import Path

import pandas as pd

from results_library.backfill_homega import main, plan, survey, write_selected_homega
from results_schema.models import SelectedHomega
from tests.test_results_library import _he6_record, _place


PIPELINE = Path(r"G:/My Drive/!ML/2026 rework")


def test_survey_reads_run_output_and_does_not_write(tmp_path):
    library = tmp_path / "library"
    outputs = tmp_path / "outputs"
    library.mkdir()
    record = _he6_record("2026-08-18_backfill")
    bundle = _place(library, record)
    run_dir = outputs / "run_2026-08-18_backfill"
    data_dir = run_dir / "data_configs" / "Nmax=[2,6]_hOmega=[13,40]" / "data"
    data_dir.mkdir(parents=True)
    (run_dir / "config_snapshot.toml").write_text("# frozen\n", encoding="utf-8")
    pd.DataFrame({"hOmega": [17.0, 40.0]}).to_parquet(
        data_dir / "selected_data.parquet", index=False
    )

    # Point the stored provenance at the synthetic run and config name.
    payload = json.loads((bundle / "result.json").read_text(encoding="utf-8"))
    payload["provenance"]["run_dir"] = run_dir.name
    payload["variant"]["config_name"] = "Nmax=[2,6]_hOmega=[13,40]"
    (bundle / "result.json").write_text(json.dumps(payload), encoding="utf-8")

    before = (bundle / "result.json").read_text(encoding="utf-8")
    report = survey(library, outputs, PIPELINE)
    after = (bundle / "result.json").read_text(encoding="utf-8")
    assert before == after
    assert report["wrote"] is False
    assert report["counts"]["from_run"] == 1
    assert report["counts"]["modern_recoverable"] == 1
    assert report["examples"]["from_run"][0]["selected_homega"] == {
        "min": 17.0,
        "max": 40.0,
    }


def test_survey_counts_already_stored(tmp_path):
    library = tmp_path / "library"
    library.mkdir()
    record = _he6_record(
        "2026-08-18_already",
        selected_homega=SelectedHomega(min=13.0, max=40.0),
    )
    _place(library, record)
    report = survey(library, tmp_path / "missing-outputs", PIPELINE)
    assert report["counts"]["already_stored"] == 1


def test_write_adds_only_selected_homega(tmp_path):
    library = tmp_path / "library"
    library.mkdir()
    record = _he6_record("2026-08-18_write")
    bundle = _place(library, record)
    path = bundle / "result.json"
    before = json.loads(path.read_text(encoding="utf-8"))
    assert write_selected_homega(path, {"min": 17.0, "max": 40.0}) == "written"
    after = json.loads(path.read_text(encoding="utf-8"))
    stored = after.pop("selected_homega")
    assert stored == {"min": 17.0, "max": 40.0}
    assert after == before
    assert write_selected_homega(path, {"min": 17.0, "max": 40.0}) == "unchanged"


def _point_at_run(bundle, run_dir, config_name):
    payload = json.loads((bundle / "result.json").read_text(encoding="utf-8"))
    payload["provenance"]["run_dir"] = run_dir.name
    payload["variant"]["config_name"] = config_name
    (bundle / "result.json").write_text(json.dumps(payload), encoding="utf-8")
    return payload


def _write_run_table(outputs, run_name, config_name, values):
    run_dir = outputs / run_name
    data_dir = run_dir / "data_configs" / config_name / "data"
    data_dir.mkdir(parents=True)
    (run_dir / "config_snapshot.toml").write_text("# frozen\n", encoding="utf-8")
    pd.DataFrame({"hOmega": values}).to_parquet(
        data_dir / "selected_data.parquet", index=False
    )
    return run_dir


def test_run_stamp_limits_scan_and_write_to_the_selection(tmp_path):
    library = tmp_path / "library"
    outputs = tmp_path / "outputs"
    library.mkdir()
    config_name = "Nmax=[2,6]_hOmega=[13,40]"
    chosen = _he6_record("2026-12-22_06-30-17")
    other = _he6_record("2026-12-22_06-51-58")
    chosen_bundle = _place(library, chosen)
    other_bundle = _place(library, other)
    chosen_run = _write_run_table(
        outputs, "run_2026-12-22_06-30-17", config_name, [13.0, 40.0]
    )
    other_run = _write_run_table(
        outputs, "run_2026-12-22_06-51-58", config_name, [17.0, 40.0]
    )
    _point_at_run(chosen_bundle, chosen_run, config_name)
    _point_at_run(other_bundle, other_run, config_name)

    full = survey(library, outputs, PIPELINE)
    limited = survey(
        library, outputs, PIPELINE, run_stamps=["2026-12-22_06-30-17"]
    )
    assert full["records"] == 2
    assert full["counts"]["modern_recoverable"] == 2
    assert limited["records"] == 1
    assert limited["counts"]["modern_recoverable"] == 1
    assert limited["examples"]["from_run"][0]["selected_homega"] == {
        "min": 13.0,
        "max": 40.0,
    }

    limited_plan = plan(
        library, outputs, PIPELINE, run_stamps=["2026-12-22_06-30-17"]
    )
    assert limited_plan["counts"]["modern_recoverable"] == 1
    assert limited_plan["counts"].get("legacy_unchanged", 0) == 0
    assert len(limited_plan["items"]) == 1

    other_before = (other_bundle / "result.json").read_text(encoding="utf-8")
    refused = main(
        [
            "--library",
            str(library),
            "--outputs",
            str(outputs),
            "--pipeline",
            str(PIPELINE),
            "--write",
            "--run-stamp",
            "2026-12-22_06-30-17",
            "--expect-modern",
            "2",
            "--expect-legacy",
            "0",
        ]
    )
    assert refused == 2
    assert "selected_homega" not in json.loads(
        (chosen_bundle / "result.json").read_text(encoding="utf-8")
    )

    missing_expect = main(
        [
            "--library",
            str(library),
            "--outputs",
            str(outputs),
            "--pipeline",
            str(PIPELINE),
            "--write",
            "--run-stamp",
            "2026-12-22_06-30-17",
        ]
    )
    assert missing_expect == 2

    written = main(
        [
            "--library",
            str(library),
            "--outputs",
            str(outputs),
            "--pipeline",
            str(PIPELINE),
            "--write",
            "--run-stamp",
            "2026-12-22_06-30-17",
            "--expect-modern",
            "1",
            "--expect-legacy",
            "0",
        ]
    )
    assert written == 0
    chosen_after = json.loads((chosen_bundle / "result.json").read_text(encoding="utf-8"))
    assert chosen_after["selected_homega"] == {"min": 13.0, "max": 40.0}
    assert (other_bundle / "result.json").read_text(encoding="utf-8") == other_before


def test_default_write_still_requires_full_library_counts(tmp_path):
    library = tmp_path / "library"
    outputs = tmp_path / "outputs"
    library.mkdir()
    config_name = "Nmax=[2,6]_hOmega=[13,40]"
    record = _he6_record("2026-08-18_default_guard")
    bundle = _place(library, record)
    run_dir = _write_run_table(
        outputs, "run_2026-08-18_default_guard", config_name, [17.0, 40.0]
    )
    _point_at_run(bundle, run_dir, config_name)
    before = (bundle / "result.json").read_text(encoding="utf-8")
    status = main(
        [
            "--library",
            str(library),
            "--outputs",
            str(outputs),
            "--pipeline",
            str(PIPELINE),
            "--write",
        ]
    )
    assert status == 2
    assert (bundle / "result.json").read_text(encoding="utf-8") == before
