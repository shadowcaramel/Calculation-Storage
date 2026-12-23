"""Dry-run backfill counts, using a temporary library only."""

import json
from pathlib import Path

import pandas as pd

from results_library.backfill_homega import survey, write_selected_homega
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
