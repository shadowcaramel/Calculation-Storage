# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 section 7(b): see NOTICE.
"""
State-level Extrapolation B records.

One record per physical state, interaction, and run. It is not a result:
the result scanner only reads ``result.json``, and this file is
``extrapolation_b.json``. Eabs is the fitted energy, recorded as provenance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from results_schema.labels import nuclide_unicode, state_latex, state_unicode
from results_schema.slugs import state_slug

RECORD_KIND = "state_extrapolation_b"
FILENAME = "extrapolation_b.json"
DIRECTORY = "extrapolation_b"

_ARTIFACT_PLOT = "extrapolation_b_plot"
_ARTIFACT_DATA = "extrapolation_b_data"
_ARTIFACT_CSV = "extrapolation_b_curve_csv"


def _state_slug_of(state: Mapping[str, Any]) -> str:
    return state_slug(
        int(state["J2"]),
        state["parity"],
        int(state["T2"]),
        int(state.get("index") or 1),
    )


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def load_state_extrapolations(library_root: Path) -> List[Dict[str, Any]]:
    """Read every well-formed state record. Unreadable files are omitted."""
    records, _problems = _scan(Path(library_root))
    return records


def lint_state_extrapolations(library_root: Path) -> List[str]:
    """Problems a producer should fix before the records are shown."""
    _records, problems = _scan(Path(library_root))
    return problems


def matching_state(
    records: List[Mapping[str, Any]],
    *,
    nucleus: str,
    state_slug_value: str,
    potential: Any,
    lineage: Any = None,
) -> List[Dict[str, Any]]:
    """Records for one physical state and interaction, newest run first.

    ``lineage`` keeps a modern result on the modern copy and a legacy result
    on the legacy copy.
    """
    wanted = str(potential or "")
    wanted_lineage = str(lineage or "")
    if not nucleus or not state_slug_value or not wanted:
        return []
    found = [
        dict(record)
        for record in records
        if record.get("nucleus") == nucleus
        and record.get("state_slug") == state_slug_value
        and record.get("potential") == wanted
        and (not wanted_lineage or record.get("lineage") == wanted_lineage)
    ]
    found.sort(key=lambda record: str(record.get("run_stamp") or ""), reverse=True)
    return found


def _scan(library_root: Path) -> tuple[List[Dict[str, Any]], List[str]]:
    root = library_root / "bundles"
    records: List[Dict[str, Any]] = []
    problems: List[str] = []
    if not root.is_dir():
        return records, problems

    for path in sorted(root.rglob(FILENAME)):
        rel = path.relative_to(root)
        parts = rel.parts
        if len(parts) != 6 or parts[3] != DIRECTORY:
            problems.append(
                f"{path}: {FILENAME} is not under "
                "bundles/{lineage}/{nucleus}/{state}/extrapolation_b/{run}/"
            )
            continue
        lineage, nucleus, slug, _directory, run_stamp, _name = parts
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"{path}: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{path}: expected a JSON object")
            continue
        problems.extend(_check(path, data, lineage, nucleus, slug, run_stamp))
        if str(data.get("record_kind") or "") != RECORD_KIND:
            continue
        view = _view(library_root, path, data, lineage, nucleus, slug, run_stamp)
        if view is not None:
            records.append(view)
    return records, problems


def _check(
    path: Path,
    data: Mapping[str, Any],
    lineage: str,
    nucleus: str,
    slug: str,
    run_stamp: str,
) -> List[str]:
    issues: List[str] = []
    if data.get("record_kind") != RECORD_KIND:
        issues.append(f"{path}: record_kind must be {RECORD_KIND}")
        return issues
    if data.get("nucleus") != nucleus:
        issues.append(f"{path}: nucleus {data.get('nucleus')!r} does not match {nucleus}")
    if data.get("lineage") not in (None, lineage):
        issues.append(f"{path}: lineage {data.get('lineage')!r} does not match {lineage}")
    if data.get("run_stamp") not in (None, run_stamp):
        issues.append(f"{path}: run_stamp does not match the directory {run_stamp}")
    if not str(data.get("potential") or "").strip():
        issues.append(f"{path}: potential is required")
    state = data.get("state")
    if not isinstance(state, Mapping):
        issues.append(f"{path}: state is required")
    else:
        try:
            expected = _state_slug_of(state)
        except (KeyError, TypeError, ValueError) as exc:
            issues.append(f"{path}: state is not a J, parity, T, index record ({exc})")
        else:
            if expected != slug:
                issues.append(f"{path}: state slug {expected} does not match directory {slug}")
    provenance = data.get("provenance") if isinstance(data.get("provenance"), Mapping) else {}
    if provenance.get("energy_column") not in (None, "Eabs"):
        issues.append(f"{path}: provenance.energy_column must be Eabs when set")
    block = data.get("extrapolation_b")
    if not isinstance(block, Mapping):
        issues.append(f"{path}: extrapolation_b object is required")
    artifacts = data.get("artifacts") if isinstance(data.get("artifacts"), Mapping) else {}
    for key, filename in artifacts.items():
        if not (path.parent / str(filename)).is_file():
            issues.append(f"{path}: {key} points at {filename}, which is not in the directory")
    return issues


def _view(
    library_root: Path,
    path: Path,
    data: Mapping[str, Any],
    lineage: str,
    nucleus: str,
    slug: str,
    run_stamp: str,
) -> Optional[Dict[str, Any]]:
    state = data.get("state")
    if not isinstance(state, Mapping):
        return None
    try:
        label = state_unicode(state)
        latex = state_latex(state)
    except (KeyError, TypeError, ValueError):
        return None
    block = data.get("extrapolation_b") if isinstance(data.get("extrapolation_b"), Mapping) else {}
    provenance = data.get("provenance") if isinstance(data.get("provenance"), Mapping) else {}
    artifacts = data.get("artifacts") if isinstance(data.get("artifacts"), Mapping) else {}
    directory = path.parent.relative_to(library_root).as_posix()

    def artifact(key: str) -> Optional[str]:
        filename = artifacts.get(key)
        if not filename:
            return None
        return f"{directory}/{filename}"

    try:
        nucleus_label = nuclide_unicode(nucleus)
    except (TypeError, ValueError):
        nucleus_label = nucleus

    return {
        "nucleus": nucleus,
        "nucleus_label": nucleus_label,
        "state_slug": slug,
        "state_label": label,
        "state_latex": latex,
        "potential": str(data.get("potential") or ""),
        "run_stamp": str(data.get("run_stamp") or run_stamp),
        "lineage": str(data.get("lineage") or lineage),
        "energy_column": str(provenance.get("energy_column") or "Eabs"),
        "source_sheet": provenance.get("source_sheet"),
        "source_workbook": provenance.get("source_workbook"),
        "quoted_hOmega": _optional_float(block.get("quoted_hOmega")),
        "quoted_E_inf": _optional_float(block.get("quoted_E_inf")),
        "selection_rule": block.get("selection_rule"),
        "signed_delta": _optional_float(block.get("signed_delta")),
        "fit_valid": block.get("fit_valid"),
        "plot": artifact(_ARTIFACT_PLOT),
        "data": artifact(_ARTIFACT_DATA),
        "csv": artifact(_ARTIFACT_CSV),
        "directory": directory,
    }
