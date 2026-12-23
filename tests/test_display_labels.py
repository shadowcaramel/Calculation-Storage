"""Display labels for single-output provenance and selection-set meaning."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from results_library.catalog import build_catalog
from results_library.views.app import build_explorer
from results_library.views.display_labels import (
    NOT_APPLICABLE_SINGLE_OUTPUT,
    V2_PIPELINE_MODE,
    is_single_output_run,
    provenance_display_value,
    selection_set_label,
)
from results_library.views.site import build_site
from results_schema.models import (
    EnsembleInfo,
    Observable,
    ResultRecord,
    StateRecord,
    Subject,
    Variant,
)

from tests.test_explorer import _read_catalog
from tests.test_results_library import _computed, _place


def _radii_record(
    run_stamp: str,
    *,
    observable: str = "rp",
    selection_set: str = "final",
    filter_criteria: list[str] | None = None,
    ensemble: EnsembleInfo | None = None,
) -> ResultRecord:
    return ResultRecord.build(
        subject=Subject.single("6Li", StateRecord(J2=2, parity="+", T2=0, index=1)),
        observable=Observable(slug=observable, name=observable, units="fm"),
        computed=_computed(median=2.43),
        run_stamp=run_stamp,
        variant=Variant(
            selection_set=selection_set,
            filter_criteria=filter_criteria or [],
            bounds={"Nmax": [4, 18], "hOmega": [8, 40]},
            potential="Daejeon16",
        ),
        ensemble=ensemble,
    )


def _single_ensemble(**overrides) -> EnsembleInfo:
    payload = dict(
        pipeline_mode="single",
        ensemble_id="2026-12-21_10-53-48_4cfc58bc",
        n_ensembles=1,
        n_outputs=1,
        output_columns=["Eexc"],
        selection_name="final",
        selection_require_all=["all_passed"],
        selection_combines="this_output",
    )
    payload.update(overrides)
    return EnsembleInfo(**payload)


def _page(site: Path, result_id: str) -> str:
    return (site / "results" / (result_id.replace("/", "__") + ".html")).read_text(
        encoding="utf-8"
    )


def _provenance_map(html: str) -> dict[str, str]:
    start = html.index("How it was produced")
    block = html[start:]
    rows = {}
    for chunk in block.split("<tr>")[1:]:
        if "</table>" in chunk.split("</tr>")[0] and "<th>" not in chunk:
            break
        if "<th>" not in chunk or "<td>" not in chunk:
            continue
        label = chunk.split("<th>", 1)[1].split("<", 1)[0].strip()
        value = chunk.split("<td>", 1)[1].split("</td>", 1)[0]
        if "<a " in value:
            value = value.split(">", 1)[1].split("</a>", 1)[0]
        rows[label] = value.strip()
        if label == "Schema version":
            break
    return rows


class TestDisplayLabels:
    def test_selection_meaning_follows_the_stored_definition(self):
        unfiltered = {
            "selection_set": "all_models",
            "selection_require_all": "",
            "selection_combines": "all_models",
            "pipeline_mode": "single",
            "filter_criteria": "",
        }
        accepted = {
            "selection_set": "final",
            "selection_require_all": "all_passed",
            "pipeline_mode": "single",
            "filter_criteria": "all_passed",
        }
        before_outlier = {
            "selection_set": "Eexc",
            "selection_require_all": "all_passed_Eexc",
            "pipeline_mode": "single",
            "filter_criteria": "all_passed_Eexc",
        }
        custom = {
            "selection_set": "23_loss_straight_ns",
            "filter_criteria": "loss_quantile; hOmega_straightness; boxplot",
        }
        misnamed = {
            "selection_set": "Eexc",
            "selection_require_all": "loss_quantile",
            "pipeline_mode": "single",
            "filter_criteria": "loss_quantile",
        }
        unnamed_final = {"selection_set": "final", "filter_criteria": ""}

        assert "unfiltered" in selection_set_label(unfiltered)
        assert "accepted result" in selection_set_label(accepted)
        assert "before the outlier filter" in selection_set_label(before_outlier)
        assert "not the accepted result" in selection_set_label(before_outlier)
        assert selection_set_label(custom).startswith("23_loss_straight_ns")
        assert "custom selection" in selection_set_label(custom)
        assert "before the outlier filter" not in selection_set_label(misnamed)
        assert selection_set_label(unnamed_final) == "final"

    def test_v2_final_uses_filter_criteria_when_ensemble_is_absent(self):
        row = {
            "selection_set": "final",
            "filter_criteria": "all_passed",
            "pipeline_mode": None,
            "ensemble_id": None,
        }
        assert is_single_output_run(row)
        assert "accepted result" in selection_set_label(row)
        assert provenance_display_value(row, "pipeline_mode") == V2_PIPELINE_MODE
        assert (
            provenance_display_value(row, "cotrained_outputs")
            == NOT_APPLICABLE_SINGLE_OUTPUT
        )


class TestProvenancePages:
    def test_single_output_hides_joint_fields_and_keeps_catalog_codes(self, tmp_path):
        pytest.importorskip("jinja2")
        library = tmp_path / "single"
        library.mkdir()
        record = _radii_record(
            "2026-12-21_10-53-48_4cfc58bc",
            observable="Eexc",
            selection_set="final",
            filter_criteria=["all_passed"],
            ensemble=_single_ensemble(),
        )
        sibling = _radii_record(
            "2026-12-21_10-53-48_4cfc58bc",
            observable="Eexc",
            selection_set="Eexc",
            filter_criteria=["all_passed_Eexc"],
            ensemble=_single_ensemble(
                selection_name="Eexc",
                selection_require_all=["all_passed_Eexc"],
            ),
        )
        _place(library, record)
        _place(library, sibling)
        frame, _ = build_catalog(library)
        stored = frame[frame["selection_set"] == "final"].iloc[0]
        assert stored["pipeline_mode"] == "single"
        assert stored["cotrained_outputs"] == "Eexc"
        assert stored["selection_combines"] == "this_output"

        site = build_site(library, frame)
        html = _page(site, record.id)
        fields = _provenance_map(html)
        assert fields["Co-trained outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert fields["How the selection combines outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert "this_output" not in html
        assert "accepted result" in fields["Selection set"]
        assert "single — one ensemble, one output" in fields["Pipeline mode"]
        sibling_html = _page(site, sibling.id)
        sibling_fields = _provenance_map(sibling_html)
        assert "before the outlier filter" in sibling_fields["Selection set"]
        assert "not the accepted result" in sibling_fields["Selection set"]

        build_explorer(library, frame)
        explorer = _read_catalog(library)
        row = next(item for item in explorer["rows"] if item["id"] == record.id)
        provenance = {item[0]: item[1] for item in row["provenance"]}
        assert provenance["Co-trained outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert "this_output" not in str(row["provenance"])
        assert "accepted result" in row["selection_set_label"]

    def test_multi_configuration_is_also_single_output(self, tmp_path):
        pytest.importorskip("jinja2")
        library = tmp_path / "multi-config"
        library.mkdir()
        record = _radii_record(
            "2026-12-07_08-14-49_4cf899b8",
            selection_set="final",
            filter_criteria=["all_passed"],
            ensemble=EnsembleInfo(
                pipeline_mode="multi_configuration",
                ensemble_id="2026-12-07_08-14-49_4cf899b8",
                n_ensembles=3,
                n_outputs=1,
                output_columns=["rp"],
                selection_name="final",
                selection_require_all=["all_passed"],
                selection_combines="this_output",
                sibling_ensembles=[
                    {
                        "config_name": "rn/Nmax=[4,18]",
                        "output_column": "rn",
                        "ensemble_id": "2026-12-07_08-14-49_7386d505",
                    }
                ],
            ),
        )
        _place(library, record)
        frame, _ = build_catalog(library)
        html = _page(build_site(library, frame), record.id)
        fields = _provenance_map(html)
        assert fields["Co-trained outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert fields["How the selection combines outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert "several ensembles, each with one output" in fields["Pipeline mode"]
        assert fields["Sibling ensembles"] == "rn/Nmax=[4,18]"
        assert "this_output" not in html

    def test_multi_output_keeps_joint_fields_with_readable_codes(self, tmp_path):
        pytest.importorskip("jinja2")
        library = tmp_path / "joint"
        library.mkdir()
        joint = EnsembleInfo(
            pipeline_mode="multi_output",
            ensemble_id="2026-12-07_08-15-59_d83011fc",
            n_ensembles=1,
            n_outputs=3,
            output_columns=["rp", "rn", "rm"],
            selection_name="final",
            selection_require_all=["all_passed"],
            selection_combines="and_across_outputs",
        )
        final = _radii_record(
            joint.ensemble_id,
            selection_set="final",
            filter_criteria=["all_passed"],
            ensemble=joint,
        )
        per_output = _radii_record(
            joint.ensemble_id,
            selection_set="rp",
            filter_criteria=["all_passed_rp"],
            ensemble=EnsembleInfo(
                pipeline_mode="multi_output",
                ensemble_id=joint.ensemble_id,
                n_ensembles=1,
                n_outputs=3,
                output_columns=["rp", "rn", "rm"],
                selection_name="rp",
                selection_require_all=["all_passed_rp"],
                selection_combines="this_output",
            ),
        )
        _place(library, final)
        _place(library, per_output)
        frame, _ = build_catalog(library)
        assert set(frame["cotrained_outputs"]) == {"rp; rn; rm"}
        site = build_site(library, frame)
        final_fields = _provenance_map(_page(site, final.id))
        assert final_fields["Co-trained outputs"] == "rp; rn; rm"
        assert "every co-trained output had to pass" in final_fields[
            "How the selection combines outputs"
        ]
        assert "and_across_outputs" in final_fields["How the selection combines outputs"]
        rp_fields = _provenance_map(_page(site, per_output.id))
        assert "only this output had to pass" in rp_fields[
            "How the selection combines outputs"
        ]
        assert "before the outlier filter" in rp_fields["Selection set"]

    def test_v2_record_without_ensemble_is_treated_as_single_output(self, tmp_path):
        pytest.importorskip("jinja2")
        library = tmp_path / "v2"
        library.mkdir()
        record = _radii_record(
            "2026-10-20_11-29-23_4cf899b8",
            selection_set="final",
            filter_criteria=["all_passed"],
        )
        assert record.ensemble is None
        _place(library, record)
        frame, _ = build_catalog(library)
        row = frame.iloc[0]
        assert row["pipeline_mode"] is None or pd.isna(row["pipeline_mode"])
        fields = _provenance_map(_page(build_site(library, frame), record.id))
        assert fields["Pipeline mode"] == V2_PIPELINE_MODE
        assert fields["Co-trained outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert fields["How the selection combines outputs"] == NOT_APPLICABLE_SINGLE_OUTPUT
        assert "accepted result" in fields["Selection set"]
