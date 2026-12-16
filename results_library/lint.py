"""
Consistency checks over the whole library.

These run across bundles, which is the only place some problems are visible: a
duplicate id, an artifact that was pruned away, or the same state recorded with
two different isospins. None of them are fatal -- the catalog still builds -- but
each one silently degrades trust in the numbers, so they are reported.

Note the deliberate asymmetry with the pipeline's early config check: that one
validates a single declaration before a run, this one validates the accumulated
library afterwards.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

from results_library import SUPPORTED_SCHEMA_VERSION
from results_library.annotations import lint_annotations, load_annotations
from results_library.catalog import BUNDLES_DIRNAME, ScanResult
from results_library.state_extrapolations import lint_state_extrapolations
from results_schema.slugs import bundle_dir_segments, lineage_prefix, normalize_lineage

#: Ordered by how much they should worry you.
SEVERITIES = ("error", "warning", "info")


@dataclass(frozen=True)
class LintIssue:
    severity: str
    kind: str
    message: str

    def __str__(self) -> str:
        return f"[{self.severity}] {self.kind}: {self.message}"


def _check_unreadable(scan: ScanResult) -> List[LintIssue]:
    return [
        LintIssue("error", "unreadable", message)
        for message in scan.unreadable
    ]


def _check_duplicate_ids(scan: ScanResult) -> List[LintIssue]:
    """Two bundles claiming one id means one of them is unreachable."""
    seen: Dict[str, List[Path]] = {}
    for record in scan.records:
        seen.setdefault(record.result_id, []).append(record.path)

    issues: List[LintIssue] = []
    for result_id, paths in seen.items():
        if len(paths) > 1:
            locations = ", ".join(str(p) for p in paths)
            issues.append(
                LintIssue(
                    "error",
                    "duplicate-id",
                    f"{result_id or '<missing id>'} appears in {len(paths)} "
                    f"bundles: {locations}",
                )
            )
    return issues


def _check_id_matches_location(scan: ScanResult, library_root: Path) -> List[LintIssue]:
    """The bundle path is ``bundles/{lineage}/{id}``; a mismatch is a hand-edit."""
    issues: List[LintIssue] = []
    bundles_root = Path(library_root) / BUNDLES_DIRNAME
    for record in scan.records:
        if not record.result_id:
            issues.append(
                LintIssue("error", "missing-id", f"{record.path} has no 'id' field")
            )
            continue

        canonical_id = record.result_id.replace("\\", "/")
        try:
            relative = record.bundle_dir.relative_to(bundles_root).as_posix()
        except ValueError:
            relative = str(record.bundle_dir).replace("\\", "/")

        if not relative.endswith(canonical_id):
            issues.append(
                LintIssue(
                    "warning",
                    "path-mismatch",
                    f"{record.result_id} is stored at {record.bundle_dir}, which "
                    f"does not end with the id (expected .../{canonical_id})",
                )
            )
            continue

        field = normalize_lineage(record.data.get("lineage"))
        prefix = lineage_prefix(relative)
        if prefix is None:
            issues.append(
                LintIssue(
                    "warning",
                    "missing-lineage-prefix",
                    f"{record.result_id} sits at {record.bundle_dir}; expected "
                    f"bundles/{field}/{canonical_id}",
                )
            )
        elif prefix != field:
            issues.append(
                LintIssue(
                    "warning",
                    "lineage-mismatch",
                    f"{record.result_id} has lineage {field!r} but is stored under "
                    f"{prefix}/ (expected bundles/{field}/{canonical_id})",
                )
            )
        else:
            expected = "/".join(bundle_dir_segments(field, canonical_id))
            if relative != expected:
                issues.append(
                    LintIssue(
                        "warning",
                        "path-mismatch",
                        f"{record.result_id} is stored at {record.bundle_dir}, "
                        f"expected .../{expected}",
                    )
                )
    return issues


def _check_family(scan: ScanResult) -> List[LintIssue]:
    from results_schema.slugs import family_of

    issues: List[LintIssue] = []
    for record in scan.records:
        if not record.result_id:
            continue
        try:
            expected = family_of(record.result_id)
        except ValueError as exc:
            issues.append(
                LintIssue("error", "bad-id", f"{record.result_id}: {exc}")
            )
            continue
        actual = record.data.get("family")
        if actual != expected:
            issues.append(
                LintIssue(
                    "error",
                    "family-mismatch",
                    f"{record.result_id} has family {actual!r}, expected "
                    f"{expected!r}; grouping and comparison will be wrong",
                )
            )
    return issues


def _check_artifacts(scan: ScanResult) -> List[LintIssue]:
    """A declared artifact that is gone makes a download link dead."""
    issues: List[LintIssue] = []
    for record in scan.records:
        artifacts: Dict[str, str] = record.data.get("artifacts") or {}
        for key, filename in artifacts.items():
            if not (record.bundle_dir / filename).exists():
                issues.append(
                    LintIssue(
                        "warning",
                        "missing-artifact",
                        f"{record.result_id}: {key} points at {filename}, which "
                        f"is not in the bundle",
                    )
                )

        available = record.data.get("available") or []
        for stem in available:
            if not any(key.startswith(f"{stem}_") for key in artifacts):
                issues.append(
                    LintIssue(
                        "info",
                        "unbacked-availability",
                        f"{record.result_id}: '{stem}' is listed as available but "
                        f"has no artifact entry",
                    )
                )
    return issues


def _check_conflicting_isospin(scan: ScanResult) -> List[LintIssue]:
    """Same state, two isospins.

    ``(J, pi, n)`` already identifies a state, so isospin is redundant
    information carried for readability. That redundancy is useful precisely
    here: if one state has been recorded with two different ``T`` values, at
    least one declaration is wrong.
    """
    seen: Dict[tuple, Dict[int, List[str]]] = {}

    def visit(nucleus: Any, state: Any, result_id: str) -> None:
        if not isinstance(state, dict) or nucleus is None:
            return
        key = (str(nucleus), state.get("J2"), state.get("parity"), state.get("index"))
        isospin = state.get("T2")
        if isospin is None:
            return
        seen.setdefault(key, {}).setdefault(int(isospin), []).append(result_id)

    for record in scan.records:
        subject = record.data.get("subject") or {}
        if subject.get("kind") == "transition":
            for side in ("initial", "final"):
                endpoint = subject.get(side) or {}
                visit(endpoint.get("nucleus"), endpoint.get("state"), record.result_id)
        else:
            visit(subject.get("nucleus"), subject.get("state"), record.result_id)

    issues: List[LintIssue] = []
    for (nucleus, j2, parity, index), by_isospin in seen.items():
        if len(by_isospin) > 1:
            detail = "; ".join(
                f"T2={t2} in {len(ids)} result(s)" for t2, ids in sorted(by_isospin.items())
            )
            issues.append(
                LintIssue(
                    "error",
                    "conflicting-isospin",
                    f"{nucleus} state J2={j2} parity={parity} index={index} is "
                    f"recorded with more than one isospin: {detail}. At least one "
                    f"identity declaration is wrong.",
                )
            )
    return issues


def _check_schema_version(scan: ScanResult) -> List[LintIssue]:
    issues: List[LintIssue] = []
    for record in scan.records:
        version = int(record.data.get("schema_version", 1))
        if version > SUPPORTED_SCHEMA_VERSION:
            issues.append(
                LintIssue(
                    "warning",
                    "future-schema",
                    f"{record.result_id} has schema_version {version}, newer than "
                    f"the supported {SUPPORTED_SCHEMA_VERSION}; fields may be "
                    f"missing from the catalog. Update this tooling.",
                )
            )
    return issues


def _check_model_validity(scan: ScanResult) -> List[LintIssue]:
    """Strict validation, when pydantic is available.

    Optional on purpose: the catalog must still build in a bare environment.
    """
    try:
        from results_schema.models import ResultRecord
    except ImportError:
        return [
            LintIssue(
                "info",
                "validation-skipped",
                "pydantic is not installed, so records were not strictly validated",
            )
        ]

    issues: List[LintIssue] = []
    for record in scan.records:
        try:
            ResultRecord.model_validate(record.data)
        except Exception as exc:
            issues.append(
                LintIssue(
                    "error",
                    "invalid-record",
                    f"{record.result_id or record.path}: {exc}",
                )
            )
    return issues


def _check_joint_ensemble(scan: ScanResult) -> List[LintIssue]:
    """Sibling outputs of one joint network must agree, and name themselves."""
    issues: List[LintIssue] = []
    groups: Dict[str, List[tuple]] = {}
    for record in scan.records:
        ensemble = record.data.get("ensemble") or {}
        if ensemble.get("pipeline_mode") != "multi_output":
            continue
        observable = (record.data.get("observable") or {})
        name = observable.get("name") or observable.get("slug")
        columns = tuple(ensemble.get("output_columns") or [])
        if name and columns and name not in columns:
            issues.append(
                LintIssue(
                    "error",
                    "ensemble-output",
                    f"{record.result_id} is a joint output {name!r} but the "
                    f"co-trained columns are {list(columns)}.",
                )
            )
        ensemble_id = ensemble.get("ensemble_id")
        if not ensemble_id:
            issues.append(
                LintIssue(
                    "warning",
                    "ensemble-id",
                    f"{record.result_id} is multi_output but has no ensemble id, "
                    "so a reader cannot keep its co-trained outputs together.",
                )
            )
            continue
        groups.setdefault(str(ensemble_id), []).append(
            (record.result_id, columns, tuple(ensemble.get("topology") or []))
        )
    for ensemble_id, members in groups.items():
        column_sets = {item[1] for item in members}
        topologies = {item[2] for item in members}
        if len(column_sets) > 1 or len(topologies) > 1:
            issues.append(
                LintIssue(
                    "error",
                    "ensemble-mismatch",
                    f"Joint ensemble {ensemble_id} disagrees on co-trained "
                    f"columns or topology across {len(members)} bundles.",
                )
            )
    return issues


def _check_written_schema(scan: ScanResult) -> List[LintIssue]:
    """Validate version 2 and 3 files at the version stored on disk."""
    from results_schema.models import validate_written_record

    issues: List[LintIssue] = []
    for record in scan.records:
        written = record.written_schema_version
        if written not in (2, 3):
            continue
        try:
            raw = json.loads(record.path.read_text(encoding="utf-8"))
            checked = validate_written_record(raw)
        except Exception as exc:
            issues.append(
                LintIssue(
                    "error",
                    "written-schema",
                    f"{record.path}: stored schema_version {written} did not validate: {exc}",
                )
            )
            continue
        if int(checked.schema_version) != written:
            issues.append(
                LintIssue(
                    "error",
                    "written-schema",
                    f"{record.result_id} was stored as schema_version {written} "
                    f"but validation read it as {checked.schema_version}.",
                )
            )
    return issues


def _launch_key(ensemble_id: str) -> str:
    """Timestamp shared by every ensemble id from one launch.

    ``provenance.run_dir`` is only a directory name and can collide across
    launches. The run-stamp base cannot.
    """
    from results_schema.slugs import split_run_stamp

    base, digest = split_run_stamp(ensemble_id)
    return base if digest else ensemble_id


def _check_listed_siblings(scan: ScanResult) -> List[LintIssue]:
    """A multi-configuration launch must name its other ensembles."""
    grouped: Dict[str, List[Any]] = {}
    for record in scan.records:
        ensemble = record.data.get("ensemble") or {}
        if ensemble.get("pipeline_mode") != "multi_configuration":
            continue
        ensemble_id = ensemble.get("ensemble_id")
        if not ensemble_id:
            continue
        grouped.setdefault(_launch_key(str(ensemble_id)), []).append(record)
    issues: List[LintIssue] = []
    for launch, records in grouped.items():
        ids = {
            (record.data.get("ensemble") or {}).get("ensemble_id")
            for record in records
        }
        ids.discard(None)
        if len(ids) < 2:
            continue
        for record in records:
            ensemble = record.data.get("ensemble") or {}
            own = ensemble.get("ensemble_id")
            listed = {
                item.get("ensemble_id")
                for item in (ensemble.get("sibling_ensembles") or [])
                if isinstance(item, dict)
            }
            missing = (ids - {own}) - listed
            if missing:
                issues.append(
                    LintIssue(
                        "error",
                        "ensemble-siblings",
                        f"{record.result_id} does not list the other ensembles "
                        f"from launch {launch}.",
                    )
                )
    return issues


def lint_library(library_root: Path, scan: ScanResult) -> List[LintIssue]:
    """Run every check and return the issues found, worst first."""
    issues: List[LintIssue] = []
    issues.extend(_check_unreadable(scan))
    issues.extend(_check_duplicate_ids(scan))
    issues.extend(_check_id_matches_location(scan, library_root))
    issues.extend(_check_family(scan))
    issues.extend(_check_artifacts(scan))
    issues.extend(_check_conflicting_isospin(scan))
    issues.extend(_check_schema_version(scan))
    issues.extend(_check_model_validity(scan))
    issues.extend(_check_joint_ensemble(scan))
    issues.extend(_check_listed_siblings(scan))
    issues.extend(_check_written_schema(scan))

    issues.extend(
        LintIssue("warning", "state-extrapolation", message)
        for message in lint_state_extrapolations(library_root)
    )

    known_ids = {record.result_id for record in scan.records}
    issues.extend(
        LintIssue("warning", "annotation", message)
        for message in lint_annotations(load_annotations(library_root), known_ids)
    )

    order = {severity: rank for rank, severity in enumerate(SEVERITIES)}
    return sorted(issues, key=lambda issue: (order.get(issue.severity, 9), issue.kind))


def summarise(issues: List[LintIssue]) -> Dict[str, int]:
    counts = {severity: 0 for severity in SEVERITIES}
    for issue in issues:
        counts[issue.severity] = counts.get(issue.severity, 0) + 1
    return counts
