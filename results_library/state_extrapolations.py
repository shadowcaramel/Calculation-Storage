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
from typing import Any, Dict, Iterable, List, Mapping, Optional

from results_library.catalog import LIST_SEPARATOR
from results_schema.labels import nuclide_unicode, state_latex, state_unicode
from results_schema.slugs import format_run_date_label, run_datetime_sort_key, state_slug

RECORD_KIND = "state_extrapolation_b"
FILENAME = "extrapolation_b.json"
DIRECTORY = "extrapolation_b"

_ARTIFACT_PLOT = "extrapolation_b_plot"
_ARTIFACT_DATA = "extrapolation_b_data"
_ARTIFACT_CSV = "extrapolation_b_curve_csv"


def _state_display(
    state: Mapping[str, Any], label: str, latex: str
) -> tuple[str, str]:
    """Always show the state index, including ``(1)``."""
    index = int(state.get("index") or 1)
    if index != 1:
        return label, latex
    display = f"{label}({index})"
    body = latex[1:-1] if latex.startswith("$") and latex.endswith("$") else latex
    return display, f"${body}({index})$"


def _state_slug_of(state: Mapping[str, Any]) -> str:
    return state_slug(
        int(state["J2"]),
        state["parity"],
        int(state["T2"]),
        int(state.get("index") or 1),
    )


def _endpoint(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"


def _span(low: Optional[float], high: Optional[float]) -> str:
    if low is None or high is None:
        return ""
    return f"[{_endpoint(low)}, {_endpoint(high)}]"


def _curve_homega_span(directory: Path, artifacts: Mapping[str, Any]) -> str:
    name = artifacts.get("extrapolation_b_curve_csv")
    if not name:
        return ""
    path = directory / str(name)
    if not path.is_file():
        return ""
    values: List[float] = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        head = line.split(",", 1)[0]
        try:
            values.append(float(head))
        except ValueError:
            continue
    if not values:
        return ""
    return _span(min(values), max(values))


def _nmax_sort(nmax: Any) -> Optional[float]:
    if not isinstance(nmax, (list, tuple)) or not nmax:
        return None
    numbers: List[float] = []
    for item in nmax:
        try:
            numbers.append(float(item))
        except (TypeError, ValueError):
            return None
    return max(numbers) if numbers else None


def _nmax_numbers(nmax: Any) -> List[float]:
    if not isinstance(nmax, (list, tuple)) or not nmax:
        return []
    numbers: List[float] = []
    for item in nmax:
        try:
            numbers.append(float(item))
        except (TypeError, ValueError):
            return []
    return numbers


def _nmax_span(nmax: Any) -> str:
    numbers = _nmax_numbers(nmax)
    if not numbers:
        return ""
    return _span(min(numbers), max(numbers))


def _nmax_triplet(nmax: Any) -> str:
    """The fitted Nmax values, for example ``[14, 16, 18]``."""
    numbers = _nmax_numbers(nmax)
    if not numbers:
        return ""
    return "[" + ", ".join(_endpoint(value) for value in numbers) + "]"


def _value_label(energy: Optional[float], uncertainty: Optional[float]) -> str:
    if energy is None:
        return ""
    text = f"{energy:.3f}"
    if uncertainty is not None:
        text = f"{text} ± {abs(uncertainty):.3f}"
    return text


def extrapolation_page_name(nucleus: str, slug: str, lineage: str, run_stamp: str) -> str:
    return f"{nucleus}__{slug}__{lineage}__{run_stamp}.html"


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


def _energy_label(energy: Optional[float]) -> str:
    if energy is None:
        return ""
    return f"{energy:.3f}"


def _record_payload(directory: Path, artifacts: Mapping[str, Any]) -> Dict[str, Any]:
    """The producer's full Extrapolation B record, when it was stored."""
    name = artifacts.get("extrapolation_b_record") or "extrapolation_b_record.json"
    path = directory / str(name)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _quoted_uncertainty(
    block: Mapping[str, Any], record: Mapping[str, Any]
) -> Optional[float]:
    """Calculated uncertainty for a valid fit, or ``None`` when none was formed."""
    fit_valid = block.get("fit_valid")
    if fit_valid is None:
        fit_valid = record.get("fit_valid")
    if fit_valid is False:
        return None
    for source in (block, record):
        broader = _optional_float(source.get("broader_uncertainty"))
        if broader is not None:
            return abs(broader)
    for source in (block, record):
        absolute = _optional_float(source.get("absolute_delta"))
        if absolute is not None:
            return abs(absolute)
    for source in (block, record):
        signed = _optional_float(source.get("signed_delta"))
        if signed is not None:
            return abs(signed)
    return None


def load_state_extrapolations(library_root: Path) -> List[Dict[str, Any]]:
    """Read every well-formed state record. Unreadable files are omitted."""
    records, _problems = _scan(Path(library_root))
    return records


def lint_state_extrapolations(library_root: Path) -> List[str]:
    """Problems a producer should fix before the records are shown."""
    _records, problems = _scan(Path(library_root))
    return problems


def _stored_source_files(value: Any) -> List[Dict[str, str]]:
    """``{name, path, sha256}`` entries already stored on the record, if any."""
    if not value:
        return []
    items = value if isinstance(value, list) else [value]
    files: List[Dict[str, str]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        path = str(item.get("path") or "").strip()
        name = str(item.get("name") or Path(path).name).strip()
        if not path and not name:
            continue
        files.append(
            {
                "name": name,
                "path": path,
                "sha256": str(item.get("sha256") or ""),
            }
        )
    return files


def _split_joined(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if item not in (None, "")]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(LIST_SEPARATOR) if part.strip()]


def _prefer_parity_dumps(
    files: List[Dict[str, str]], parity: str
) -> List[Dict[str, str]]:
    """Keep the parity dump Roman named when several ANN sources share a state."""
    if not files or not parity:
        return files
    needles = ("poz", "pos", "_p_") if parity == "+" else ("neg", "_m_")
    matched = [
        item
        for item in files
        if any(needle in str(item.get("name") or "").lower() for needle in needles)
    ]
    updated = [
        item
        for item in matched
        if "upd" in str(item.get("name") or "").lower()
    ]
    return updated or matched or files


def _parity_of(record: Mapping[str, Any]) -> str:
    slug = str(record.get("state_slug") or "")
    if "m-" in slug or slug.endswith("m"):
        return "-"
    if "p-" in slug or slug.endswith("p"):
        return "+"
    return ""


def _source_index(library_root: Path) -> Dict[str, List[str]]:
    """Basename -> library-relative paths already stored under ``sources/``."""
    found: Dict[str, List[str]] = {}
    root = Path(library_root) / "sources"
    if not root.is_dir():
        return found
    for path in root.glob("*/*"):
        if path.is_file():
            found.setdefault(path.name, []).append(
                path.relative_to(library_root).as_posix()
            )
    return found


def _catalog_source_files(row: Mapping[str, Any]) -> List[Dict[str, str]]:
    paths = _split_joined(row.get("source_files_path"))
    names = _split_joined(row.get("source_files_name"))
    hashes = _split_joined(row.get("source_files_sha256"))
    files: List[Dict[str, str]] = []
    for index, path in enumerate(paths):
        name = names[index] if index < len(names) else Path(path).name
        files.append(
            {
                "name": name,
                "path": path,
                "sha256": hashes[index] if index < len(hashes) else "",
            }
        )
    return files


def unique_state_extrapolations(
    records: Iterable[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """One record per nucleus, state, potential, and Nmax triplet.

    Extrapolation B is deterministic, so a modern copy and a legacy copy of
    the same fit are the same record. Prefer the newest run, then the modern
    copy when both exist, and keep a state that only has a legacy copy.
    Distinct triplets for the same state, such as odd and even Nmax sets,
    stay as separate rows.
    """
    best: Dict[tuple[str, str, str, str], Dict[str, Any]] = {}
    for record in records:
        key = (
            str(record.get("nucleus") or ""),
            str(record.get("state_slug") or ""),
            str(record.get("potential") or ""),
            str(record.get("nmax_range") or record.get("run_stamp") or ""),
        )
        if not key[0] or not key[1]:
            continue
        current = best.get(key)
        if current is None or _better_copy(record, current):
            best[key] = dict(record)
    chosen = list(best.values())
    chosen.sort(
        key=lambda record: (
            str(record.get("run_datetime") or ""),
            str(record.get("nucleus") or ""),
            str(record.get("state_slug") or ""),
            str(record.get("potential") or ""),
            str(record.get("nmax_range") or ""),
        ),
        reverse=True,
    )
    return chosen


def _better_copy(candidate: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
    left = str(candidate.get("run_stamp") or "")
    right = str(current.get("run_stamp") or "")
    if left != right:
        return left > right
    return candidate.get("lineage") == "modern" and current.get("lineage") != "modern"


def attach_source_files(
    records: Iterable[Mapping[str, Any]],
    catalog_rows: Iterable[Mapping[str, Any]],
    library_root: Path,
) -> List[Dict[str, Any]]:
    """Link each record to source dumps already stored for ANN results.

    Uses ``source_files`` on the Extrapolation B record when present. Otherwise
    reuses the ANN catalog's ``source_files`` for the same nucleus and state,
    then any same-nucleus, same-parity dump. Paths stay the existing
    ``sources/<hash>/`` copies; nothing is duplicated.
    """
    rows = [dict(row) for row in catalog_rows]
    by_state: Dict[tuple[str, str, str], List[Dict[str, str]]] = {}
    by_state_any: Dict[tuple[str, str], List[Dict[str, str]]] = {}
    by_parity: Dict[tuple[str, str, str], List[Dict[str, str]]] = {}
    by_parity_any: Dict[tuple[str, str], List[Dict[str, str]]] = {}
    for row in rows:
        files = _catalog_source_files(row)
        if not files:
            continue
        nucleus = str(row.get("nucleus") or "")
        slug = str(row.get("state_slug") or "")
        potential = str(row.get("potential") or "")
        if nucleus and slug:
            key = (nucleus, slug, potential)
            by_state.setdefault(key, [])
            any_key = (nucleus, slug)
            by_state_any.setdefault(any_key, [])
            for item in files:
                if item not in by_state[key]:
                    by_state[key].append(item)
                if item not in by_state_any[any_key]:
                    by_state_any[any_key].append(item)
            parity = _parity_of(row)
            if parity:
                parity_key = (nucleus, parity, potential)
                by_parity.setdefault(parity_key, [])
                any_parity = (nucleus, parity)
                by_parity_any.setdefault(any_parity, [])
                for item in files:
                    if item not in by_parity[parity_key]:
                        by_parity[parity_key].append(item)
                    if item not in by_parity_any[any_parity]:
                        by_parity_any[any_parity].append(item)

    on_disk = _source_index(library_root)
    attached: List[Dict[str, Any]] = []
    for record in records:
        item = dict(record)
        files = list(item.get("source_files") or [])
        nucleus = str(item.get("nucleus") or "")
        slug = str(item.get("state_slug") or "")
        potential = str(item.get("potential") or "")
        if not files:
            files = list(by_state.get((nucleus, slug, potential)) or [])
        # A named potential must not inherit another interaction's workbook.
        if not files and not potential:
            files = list(by_state_any.get((nucleus, slug)) or [])
        if not files:
            parity = _parity_of(item)
            if potential:
                files = list(by_parity.get((nucleus, parity, potential)) or [])
            else:
                files = list(by_parity_any.get((nucleus, parity)) or [])
        resolved: List[Dict[str, str]] = []
        for entry in files:
            path = str(entry.get("path") or "")
            name = str(entry.get("name") or Path(path).name)
            if path and (Path(library_root) / path).is_file():
                resolved.append({"name": name, "path": path, "sha256": str(entry.get("sha256") or "")})
                continue
            matches = on_disk.get(name) or []
            if matches:
                resolved.append({"name": name, "path": matches[0], "sha256": ""})
        item["source_files"] = _prefer_parity_dumps(resolved, _parity_of(item))
        workbook = str(item.get("source_workbook") or "")
        prepared = on_disk.get(workbook) or []
        item["prepared_file"] = (
            {"name": workbook, "path": prepared[0]} if workbook and prepared else None
        )
        attached.append(item)
    return attached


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
        display, display_latex = _state_display(state, label, latex)
    except (KeyError, TypeError, ValueError):
        return None
    block = data.get("extrapolation_b") if isinstance(data.get("extrapolation_b"), Mapping) else {}
    provenance = data.get("provenance") if isinstance(data.get("provenance"), Mapping) else {}
    artifacts = data.get("artifacts") if isinstance(data.get("artifacts"), Mapping) else {}
    record = _record_payload(path.parent, artifacts)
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

    quoted_h = _optional_float(block.get("quoted_hOmega"))
    quoted_e = _optional_float(block.get("quoted_E_inf"))
    signed = _optional_float(block.get("signed_delta"))
    if signed is None:
        signed = _optional_float(record.get("signed_delta"))
    uncertainty = _quoted_uncertainty(block, record)
    variational_energy = _optional_float(block.get("variational_energy"))
    if variational_energy is None:
        variational_energy = _optional_float(record.get("variational_energy"))
    variational_h = _optional_float(block.get("variational_hOmega"))
    if variational_h is None:
        variational_h = _optional_float(record.get("variational_hOmega"))
    nmax = block.get("nmax") if block.get("nmax") is not None else record.get("nmax")
    stamp = str(data.get("run_stamp") or run_stamp)
    stored_lineage = str(data.get("lineage") or lineage)
    fit_valid = block.get("fit_valid")
    if fit_valid is None:
        fit_valid = record.get("fit_valid")
    supported = block.get("supported")
    if supported is None:
        supported = record.get("supported")

    try:
        j2 = int(state["J2"])
        t2 = int(state["T2"])
        index = int(state.get("index") or 1)
        parity = str(state["parity"])
    except (KeyError, TypeError, ValueError):
        j2 = t2 = index = None
        parity = ""

    return {
        "nucleus": nucleus,
        "nucleus_label": nucleus_label,
        "state_slug": slug,
        "state_label": label,
        "state_latex": latex,
        "state_display": display,
        "state_display_latex": display_latex,
        "J2": j2,
        "parity": parity,
        "T2": t2,
        "index": index,
        "potential": str(data.get("potential") or ""),
        "run_stamp": stamp,
        "run_date_label": format_run_date_label(stamp),
        "run_datetime": run_datetime_sort_key(stamp),
        "lineage": stored_lineage,
        "page": extrapolation_page_name(nucleus, slug, stored_lineage, stamp),
        "energy_column": str(provenance.get("energy_column") or "Eabs"),
        "source_sheet": provenance.get("source_sheet"),
        "source_workbook": provenance.get("source_workbook"),
        "source_files": _stored_source_files(provenance.get("source_files")),
        "quoted_hOmega": quoted_h,
        "quoted_E_inf": quoted_e,
        "uncertainty": uncertainty,
        "value_label": _value_label(quoted_e, uncertainty),
        "variational_energy": variational_energy,
        "variational_label": _energy_label(variational_energy),
        "variational_hOmega": variational_h,
        "nmax": _nmax_numbers(nmax),
        "nmax_range": _nmax_triplet(nmax),
        "nmax_sort": _nmax_sort(nmax),
        "homega_range": _curve_homega_span(path.parent, artifacts),
        "selection_rule": block.get("selection_rule") or record.get("selection_rule"),
        "signed_delta": signed,
        "fit_valid": fit_valid,
        "supported": supported,
        "plot": artifact(_ARTIFACT_PLOT),
        "data": artifact(_ARTIFACT_DATA),
        "csv": artifact(_ARTIFACT_CSV),
        "directory": directory,
    }
