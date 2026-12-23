"""Readable labels for stored ensemble and selection codes.

The catalog keeps the stored codes. Views call these helpers so a single-output
run does not look as if its only output was co-trained with itself, and so
selection-set names say what filter actually produced the number.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from results_library.catalog import LIST_SEPARATOR

NOT_APPLICABLE_SINGLE_OUTPUT = "Not applicable (single-output run)"
V2_PIPELINE_MODE = "single-output run (ensemble block not stored)"

#: Fields that only make sense when one network has several outputs.
MULTI_OUTPUT_ONLY_FIELDS = frozenset({"cotrained_outputs", "selection_combines"})

_PIPELINE_MODE_LABELS = {
    "single": "single — one ensemble, one output",
    "multi_output": "multi_output — one ensemble, several co-trained outputs",
    "multi_configuration": (
        "multi_configuration — several ensembles, each with one output"
    ),
}

_SELECTION_COMBINES_LABELS = {
    "and_across_outputs": (
        "every co-trained output had to pass (and_across_outputs)"
    ),
    "this_output": "only this output had to pass (this_output)",
    "all_models": "unfiltered; no output cut was applied (all_models)",
    "custom": "custom combination of output cuts (custom)",
}


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and value != value:
        return True
    try:
        if value != value:  # NaT and similar
            return True
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return text == "" or text.lower() == "nan"


def _text(value: Any) -> str:
    return "" if _blank(value) else str(value).strip()


def _split(value: Any) -> list[str]:
    if _blank(value):
        return []
    if isinstance(value, (list, tuple)):
        return [str(part).strip() for part in value if not _blank(part)]
    return [part for part in str(value).split(LIST_SEPARATOR) if part]


def _optional_int(value: Any) -> Optional[int]:
    if _blank(value):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def has_ensemble_block(row: Mapping[str, Any]) -> bool:
    """True when the catalog row came from a record that stored ``ensemble``."""
    return not _blank(row.get("pipeline_mode")) or not _blank(row.get("ensemble_id"))


def is_single_output_run(row: Mapping[str, Any]) -> bool:
    """True for one-output ensembles, including older records with no block.

    Schema version 2 omitted ``ensemble``; that absence means one single-output
    ensemble. ``multi_configuration`` stores one output per ensemble.
    """
    n_outputs = _optional_int(row.get("n_outputs"))
    if n_outputs is not None:
        return n_outputs <= 1
    mode = _text(row.get("pipeline_mode"))
    if mode == "multi_output":
        return False
    if mode in ("single", "multi_configuration"):
        return True
    return not has_ensemble_block(row)


def selection_require_all(row: Mapping[str, Any]) -> list[str]:
    """Stored selection definition, preferring ``selection_require_all``.

    Version 2 records have no ensemble block, so the same cuts live on
    ``filter_criteria``. An empty list on a version 3 ``all_models`` row is
    kept empty: falling back to filter criteria would hide a real mismatch.
    """
    required = _split(row.get("selection_require_all"))
    if required:
        return required
    if has_ensemble_block(row):
        return []
    return _split(row.get("filter_criteria"))


def _criterion_meaning(code: str) -> Optional[str]:
    if code == "all_passed":
        return "physics cuts plus the boxplot outlier filter"
    if code.startswith("all_passed_") and len(code) > len("all_passed_"):
        output = code[len("all_passed_"):]
        return f"physics cuts for {output} before the outlier filter"
    return None


def selection_set_meaning(row: Mapping[str, Any]) -> str:
    """What the stored selection definition actually kept, or empty if unknown."""
    name = _text(row.get("selection_set"))
    required = selection_require_all(row)
    combines = _text(row.get("selection_combines"))

    if combines == "all_models" or (name == "all_models" and not required):
        if required:
            return ""
        return "unfiltered; every trained model"

    if required == ["all_passed"]:
        return "physics cuts plus the boxplot outlier filter; accepted result"

    if len(required) == 1:
        meaning = _criterion_meaning(required[0])
        if meaning and required[0] != "all_passed":
            return f"{meaning}; not the accepted result"

    if required:
        return "custom selection (" + ", ".join(required) + ")"
    return ""


def selection_set_label(row: Mapping[str, Any]) -> str:
    """Stored name plus the meaning of the stored selection definition."""
    name = _text(row.get("selection_set"))
    if not name:
        return ""
    meaning = selection_set_meaning(row)
    return f"{name} — {meaning}" if meaning else name


def selection_set_tab_label(row: Mapping[str, Any]) -> str:
    """Short tab text: stored name, plus a brief meaning when it is known."""
    name = _text(row.get("selection_set"))
    if not name:
        return ""
    required = selection_require_all(row)
    combines = _text(row.get("selection_combines"))
    if combines == "all_models" or (name == "all_models" and not required):
        if not required:
            return f"{name} · unfiltered"
    if required == ["all_passed"]:
        return f"{name} · accepted result"
    if len(required) == 1 and required[0].startswith("all_passed_"):
        return f"{name} · before outlier filter"
    return name


def pipeline_mode_label(row: Mapping[str, Any]) -> str:
    mode = _text(row.get("pipeline_mode"))
    if mode:
        return _PIPELINE_MODE_LABELS.get(mode, mode)
    if is_single_output_run(row) and not has_ensemble_block(row):
        return V2_PIPELINE_MODE
    return ""


def selection_combines_label(row: Mapping[str, Any]) -> str:
    if is_single_output_run(row):
        return NOT_APPLICABLE_SINGLE_OUTPUT
    code = _text(row.get("selection_combines"))
    if not code:
        return ""
    return _SELECTION_COMBINES_LABELS.get(code, code)


def cotrained_outputs_label(row: Mapping[str, Any]) -> str:
    if is_single_output_run(row):
        return NOT_APPLICABLE_SINGLE_OUTPUT
    return _text(row.get("cotrained_outputs"))


def filter_criteria_label(row: Mapping[str, Any]) -> str:
    parts = _split(row.get("filter_criteria"))
    if not parts:
        return ""
    labelled = []
    for code in parts:
        meaning = _criterion_meaning(code)
        labelled.append(f"{code} — {meaning}" if meaning else code)
    return "; ".join(labelled)


def provenance_display_value(row: Mapping[str, Any], key: str) -> str:
    """Value shown for one provenance field, or empty when the row should omit it."""
    if key == "selection_set":
        return selection_set_label(row)
    if key == "pipeline_mode":
        return pipeline_mode_label(row)
    if key == "cotrained_outputs":
        return cotrained_outputs_label(row)
    if key == "selection_combines":
        return selection_combines_label(row)
    if key == "filter_criteria":
        return filter_criteria_label(row)
    return _text(row.get(key))


def selection_labels_by_name(rows: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """First readable label for each stored selection-set name in ``rows``."""
    labels: dict[str, str] = {}
    for row in rows:
        name = _text(row.get("selection_set"))
        if name and name not in labels:
            labels[name] = selection_set_tab_label(row)
    return labels
