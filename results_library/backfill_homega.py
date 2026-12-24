"""
Survey and, when asked, write ``selected_homega`` on stored modern results.

The default is a dry run: nothing in the library or on the pipeline output
drive is written. ``--write`` adds only that field, and only after the
caller has a backup.

``--run-stamp`` limits both the scan and the write to records whose id,
path, or ``provenance.run_dir`` contains that stamp. Repeat the flag to
select more than one stamp. A limited ``--write`` still uses the count
guard, applied to the selection: pass ``--expect-modern`` and
``--expect-legacy`` for that selection. With no stamp, the guard stays
229 modern recoverable and 549 legacy unchanged.

Sources, in order:
1. ``selected_data.parquet`` (or train/validation tables) under a matching
   run directory on the pipeline output drive.
2. Replay of modern data selection from the bundle snapshot and the library
   copy of the prepared workbook, using the pipeline ``DataSelector``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import pandas as pd

DEFAULT_LIBRARY = Path(r"G:/Shared drives/Calculation results/Calculation storage")
DEFAULT_OUTPUTS = Path(r"T:/ML output 2026 rework")
DEFAULT_PIPELINE = Path(r"G:/My Drive/!ML/2026 rework")
DEFAULT_EXPECT_MODERN = 229
DEFAULT_EXPECT_LEGACY = 549


def _matches_run_stamps(
    record: Dict[str, Any],
    path: Path,
    run_stamps: Optional[Sequence[str]],
) -> bool:
    """Return True when no stamp filter is set, or the record matches one."""
    if not run_stamps:
        return True
    provenance = record.get("provenance") or {}
    haystacks = (
        str(record.get("id") or ""),
        str(path),
        str(provenance.get("run_dir") or ""),
    )
    return any(stamp in text for stamp in run_stamps for text in haystacks)


def _index_runs(outputs: Path) -> Dict[str, list[Path]]:
    found: Dict[str, list[Path]] = {}
    if not outputs.is_dir():
        return found
    for snap in outputs.rglob("config_snapshot.toml"):
        found.setdefault(snap.parent.name, []).append(snap.parent)
    return found


def _load_pipeline_selector(pipeline_root: Path):
    root = str(pipeline_root)
    if root not in sys.path:
        sys.path.insert(0, root)
    from preprocessing.data_selecting import DataSelector
    from preprocessing.homega_range import selected_homega_range

    return DataSelector, selected_homega_range


def _range_from_run(
    run_dir: Path,
    config_name: str,
    selected_homega_range,
) -> Optional[Dict[str, float]]:
    from preprocessing.homega_range import load_selection_table

    table = load_selection_table(run_dir, config_name)
    return selected_homega_range(table)


def _replay_modern(
    bundle_dir: Path,
    library: Path,
    record: MappingLike,
    DataSelector,
    selected_homega_range,
) -> Optional[Dict[str, float]]:
    snap_path = bundle_dir / "config_snapshot.toml"
    if not snap_path.is_file():
        return None
    snapshot = tomllib.loads(snap_path.read_text(encoding="utf-8"))
    prepared = ((record.get("provenance") or {}).get("prepared_file") or {}).get("path")
    sheet = (record.get("provenance") or {}).get("source_sheet")
    if not prepared or not sheet:
        return None
    workbook = library / prepared
    if not workbook.is_file():
        return None
    data_cfg = snapshot.get("data") or {}
    input_columns = list(data_cfg.get("input_columns") or ["Nmax", "hOmega"])
    output_column = data_cfg.get("output_column") or "Eabs"
    selecting = ((snapshot.get("preprocessing") or {}).get("data_selecting") or {})
    frame = pd.read_excel(workbook, sheet_name=sheet)
    selector = DataSelector(input_columns, output_column)
    if selecting.get("enabled", False):
        # Batch bounds in the snapshot may still be lists; use the stored
        # variant bounds for this result instead.
        bounds = (record.get("variant") or {}).get("bounds") or {}
        replay = dict(selecting)
        replay["bounds"] = {
            column: {"min": limits[0], "max": limits[1]}
            for column, limits in bounds.items()
            if isinstance(limits, (list, tuple)) and len(limits) == 2
        }
        frame, _ = selector.select_data(frame, replay)
    return selected_homega_range(frame)


MappingLike = Dict[str, Any]


def survey(
    library: Path,
    outputs: Path,
    pipeline_root: Path,
    run_stamps: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    DataSelector, selected_homega_range = _load_pipeline_selector(pipeline_root)
    runs = _index_runs(outputs)
    counts: Counter[str] = Counter()
    examples: Dict[str, list] = {
        "from_run": [],
        "from_replay": [],
        "unresolved": [],
    }

    records = []
    for path in (library / "bundles").rglob("result.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if _matches_run_stamps(record, path, run_stamps):
            records.append((path, record))
    for path, record in records:
        lineage = str(record.get("lineage") or "modern")
        counts[f"{lineage}_total"] += 1
        if record.get("selected_homega"):
            counts["already_stored"] += 1
            continue
        provenance = record.get("provenance") or {}
        variant = record.get("variant") or {}
        run_name = str(provenance.get("run_dir") or "")
        config_name = str(variant.get("config_name") or "")
        measured = None
        source = None
        hits = runs.get(run_name) or []
        if lineage == "modern" and len(hits) == 1:
            measured = _range_from_run(hits[0], config_name, selected_homega_range)
            if measured:
                source = "from_run"
        if measured is None and lineage == "modern":
            try:
                measured = _replay_modern(
                    path.parent, library, record, DataSelector, selected_homega_range
                )
            except Exception as exc:
                counts["replay_error"] += 1
                measured = None
                if len(examples["unresolved"]) < 8:
                    examples["unresolved"].append(
                        {"id": record.get("id"), "reason": f"replay failed: {exc}"}
                    )
            if measured:
                source = "from_replay"
        if measured is None:
            counts[f"{lineage}_unresolved"] += 1
            if len(examples["unresolved"]) < 8:
                examples["unresolved"].append(
                    {
                        "id": record.get("id"),
                        "lineage": lineage,
                        "run_dir": run_name,
                        "reason": "no selected table and no reliable replay",
                    }
                )
            continue
        counts[source] += 1
        counts[f"{lineage}_recoverable"] += 1
        filt = (variant.get("bounds") or {}).get("hOmega")
        if _outside_bounds(measured, filt):
            counts["outside_filter"] += 1
        elif _narrower_than_filter(measured, filt):
            counts["narrower_than_filter"] += 1
        if len(examples[source]) < 5:
            examples[source].append(
                {
                    "id": record.get("id"),
                    "selected_homega": measured,
                    "filter": filt,
                }
            )

    return {
        "library": str(library),
        "outputs": str(outputs),
        "run_stamps": list(run_stamps) if run_stamps else [],
        "records": len(records),
        "counts": dict(counts),
        "examples": examples,
        "wrote": False,
    }


TOLERANCE = 1e-6


def _filter_sides(filt: Any) -> tuple[Optional[float], Optional[float]]:
    if isinstance(filt, (list, tuple)) and len(filt) == 2:
        low = None if filt[0] is None else float(filt[0])
        high = None if filt[1] is None else float(filt[1])
        return low, high
    return None, None


def _outside_bounds(measured: Dict[str, float], filt: Any) -> bool:
    low, high = _filter_sides(filt)
    if low is not None and measured["min"] < low - TOLERANCE:
        return True
    if high is not None and measured["max"] > high + TOLERANCE:
        return True
    return False


def _narrower_than_filter(measured: Dict[str, float], filt: Any) -> bool:
    low, high = _filter_sides(filt)
    if low is None or high is None:
        return False
    return measured["min"] > low + TOLERANCE or measured["max"] < high - TOLERANCE


def _ranges_equal(left: Dict[str, float], right: Dict[str, float]) -> bool:
    return (
        abs(left["min"] - right["min"]) <= TOLERANCE
        and abs(left["max"] - right["max"]) <= TOLERANCE
    )


def plan(
    library: Path,
    outputs: Path,
    pipeline_root: Path,
    run_stamps: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Measure selected modern records and compare replay with the T:\\ tables."""
    DataSelector, selected_homega_range = _load_pipeline_selector(pipeline_root)
    runs = _index_runs(outputs)
    items: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    replay_mismatches: List[Dict[str, Any]] = []
    outside: List[Dict[str, Any]] = []

    for path in sorted((library / "bundles").rglob("result.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not _matches_run_stamps(record, path, run_stamps):
            continue
        lineage = str(record.get("lineage") or "modern")
        counts[f"{lineage}_total"] += 1
        if lineage != "modern":
            counts["legacy_unchanged"] += 1
            continue
        provenance = record.get("provenance") or {}
        variant = record.get("variant") or {}
        run_name = str(provenance.get("run_dir") or "")
        config_name = str(variant.get("config_name") or "")
        hits = runs.get(run_name) or []
        from_run = None
        if len(hits) == 1:
            from_run = _range_from_run(hits[0], config_name, selected_homega_range)
        replayed = None
        replay_error = None
        try:
            replayed = _replay_modern(
                path.parent, library, record, DataSelector, selected_homega_range
            )
        except Exception as exc:
            replay_error = str(exc)
        if from_run is not None:
            source = "from_run"
            measured = from_run
            counts["from_run"] += 1
            if replayed is None:
                # The T:\ table is the source for this record. A replay that
                # cannot run is not a value mismatch.
                counts["replay_unavailable"] += 1
            elif not _ranges_equal(from_run, replayed):
                replay_mismatches.append(
                    {
                        "id": record.get("id"),
                        "from_run": from_run,
                        "replay": replayed,
                    }
                )
            else:
                counts["replay_agrees"] += 1
        elif replayed is not None:
            source = "from_replay"
            measured = replayed
            counts["from_replay"] += 1
        else:
            counts["modern_unresolved"] += 1
            items.append(
                {
                    "path": str(path),
                    "id": record.get("id"),
                    "source": None,
                    "measured": None,
                    "error": replay_error,
                }
            )
            continue
        filt = (variant.get("bounds") or {}).get("hOmega")
        if _outside_bounds(measured, filt):
            counts["outside_filter"] += 1
            outside.append({"id": record.get("id"), "measured": measured, "filter": filt})
        counts["modern_recoverable"] += 1
        items.append(
            {
                "path": str(path),
                "id": record.get("id"),
                "source": source,
                "measured": measured,
                "existing": record.get("selected_homega"),
                "variant_hash": variant.get("variant_hash"),
                "cohort_hash": variant.get("cohort_hash"),
            }
        )

    return {
        "counts": dict(counts),
        "items": items,
        "replay_mismatches": replay_mismatches,
        "outside": outside,
        "run_stamps": list(run_stamps) if run_stamps else [],
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def write_selected_homega(path: Path, measured: Dict[str, float]) -> str:
    """Add ``selected_homega`` and leave every other field unchanged.

    Returns ``written``, ``unchanged``, or raises if the stored field differs.
    """
    original = json.loads(path.read_text(encoding="utf-8"))
    payload = {"min": float(measured["min"]), "max": float(measured["max"])}
    existing = original.get("selected_homega")
    if existing is not None:
        if (
            abs(float(existing["min"]) - payload["min"]) <= TOLERANCE
            and abs(float(existing["max"]) - payload["max"]) <= TOLERANCE
        ):
            return "unchanged"
        raise ValueError(f"{path} already has a different selected_homega")
    text = path.read_text(encoding="utf-8")
    stripped = text.rstrip()
    if not stripped.endswith("}"):
        raise ValueError(f"{path} is not a JSON object")
    body = stripped[:-1].rstrip()
    addition = (
        ',\n  "selected_homega": {\n'
        f'    "min": {payload["min"]},\n'
        f'    "max": {payload["max"]}\n'
        "  }\n}"
    )
    new_text = body + addition
    if text.endswith("\n"):
        new_text += "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(new_text, encoding="utf-8")
    os.replace(tmp, path)
    again = json.loads(path.read_text(encoding="utf-8"))
    check = dict(again)
    stored = check.pop("selected_homega")
    if check != original:
        raise RuntimeError(f"{path} changed fields other than selected_homega")
    if stored != payload:
        raise RuntimeError(f"{path} did not store the measured range")
    if again.get("variant", {}).get("variant_hash") != original.get("variant", {}).get(
        "variant_hash"
    ):
        raise RuntimeError(f"{path} variant_hash changed")
    if again.get("variant", {}).get("cohort_hash") != original.get("variant", {}).get(
        "cohort_hash"
    ):
        raise RuntimeError(f"{path} cohort_hash changed")
    return "written"


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=DEFAULT_LIBRARY)
    parser.add_argument("--outputs", type=Path, default=DEFAULT_OUTPUTS)
    parser.add_argument("--pipeline", type=Path, default=DEFAULT_PIPELINE)
    parser.add_argument(
        "--write",
        action="store_true",
        help="write selected_homega into modern result.json files",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="compare T: tables with replay and check bounds",
    )
    parser.add_argument(
        "--run-stamp",
        action="append",
        default=[],
        dest="run_stamps",
        help="limit the scan and write to records matching this stamp; repeatable",
    )
    parser.add_argument(
        "--expect-modern",
        type=int,
        default=None,
        help="required with --write and --run-stamp: recoverable modern count for the selection",
    )
    parser.add_argument(
        "--expect-legacy",
        type=int,
        default=None,
        help="required with --write and --run-stamp: legacy count for the selection",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    run_stamps = args.run_stamps or None
    if args.plan or args.write:
        report = plan(args.library, args.outputs, args.pipeline, run_stamps=run_stamps)
        summary = {
            "counts": report["counts"],
            "run_stamps": report["run_stamps"],
            "replay_mismatches": report["replay_mismatches"][:10],
            "outside": report["outside"][:10],
            "n_replay_mismatches": len(report["replay_mismatches"]),
            "n_outside": len(report["outside"]),
            "n_items": len(report["items"]),
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        if not args.write:
            return 0
        counts = report["counts"]
        if run_stamps:
            if args.expect_modern is None or args.expect_legacy is None:
                print(
                    "Refusing to write: a limited selection needs "
                    "--expect-modern and --expect-legacy.",
                    file=sys.stderr,
                )
                return 2
            expect_modern = args.expect_modern
            expect_legacy = args.expect_legacy
        else:
            expect_modern = DEFAULT_EXPECT_MODERN
            expect_legacy = DEFAULT_EXPECT_LEGACY
        if (
            counts.get("modern_recoverable", 0) != expect_modern
            or counts.get("legacy_unchanged", 0) != expect_legacy
        ):
            print(
                "Refusing to write: counts are not "
                f"{expect_modern} modern / {expect_legacy} legacy.",
                file=sys.stderr,
            )
            return 2
        if report["replay_mismatches"] or report["outside"] or counts.get("modern_unresolved"):
            print("Refusing to write: replay mismatch, outside bounds, or unresolved modern.", file=sys.stderr)
            return 2
        written = 0
        unchanged = 0
        for item in report["items"]:
            if not item.get("measured"):
                continue
            status = write_selected_homega(Path(item["path"]), item["measured"])
            if status == "written":
                written += 1
            else:
                unchanged += 1
        print(json.dumps({"written": written, "unchanged": unchanged}, indent=2))
        return 0
    report = survey(
        args.library, args.outputs, args.pipeline, run_stamps=run_stamps
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
