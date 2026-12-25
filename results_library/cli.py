"""
Command line interface for the results library.

    python -m results_library.cli build   --library "G:/Shared drives/Calculation results/Calculation storage"
    python -m results_library.cli build --with-papers --bibliography path/to/my_publications.bib
    python -m results_library.cli catalog --library ...
    python -m results_library.cli site    --library ...
    python -m results_library.cli explorer --with-papers --library ...
    python -m results_library.cli excel   --library ...
    python -m results_library.cli lint    --library ...
    python -m results_library.cli serve   --library ...
    python -m results_library.cli migrate-selection-folders --library ...
    python -m results_library.cli migrate-lineage-folders --library ...

``build`` renders the catalog, sites and workbook, publishing only changes.
Use ``--force`` to replace even matching outputs.

The library path can also come from ``RESULTS_LIBRARY`` in the environment, or
from a pipeline ``config.toml`` via ``--config``, so it need not be retyped.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tomllib
from pathlib import Path
from typing import Optional

from storage_publish import Build

logger = logging.getLogger(__name__)

ENV_VAR = "RESULTS_LIBRARY"


# ---------------------------------------------------------------------------
# Library location
# ---------------------------------------------------------------------------

def _library_from_config(config_path: Path) -> Optional[str]:
    try:
        with open(config_path, "rb") as handle:
            config = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"Cannot read {config_path}: {exc}", file=sys.stderr)
        return None
    return (config.get("results_library") or {}).get("path")


def resolve_library(args: argparse.Namespace) -> Path:
    """Find the library root, or exit with an actionable message."""
    candidate = getattr(args, "library", None)

    if not candidate and getattr(args, "config", None):
        candidate = _library_from_config(Path(args.config))

    if not candidate:
        candidate = os.environ.get(ENV_VAR)

    if not candidate:
        print(
            "No library path given. Use one of:\n"
            "  --library \"G:/Shared drives/Calculation results/Calculation storage\"\n"
            "  --config path/to/config.toml   (reads [results_library].path)\n"
            f"  set {ENV_VAR} in the environment",
            file=sys.stderr,
        )
        raise SystemExit(2)

    path = Path(candidate)
    if not path.exists():
        print(f"Library path does not exist: {path}", file=sys.stderr)
        raise SystemExit(2)
    return path


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def command_catalog(args: argparse.Namespace) -> int:
    from results_library.catalog import build_catalog, write_catalog

    library = resolve_library(args)
    output = Build(library, force=args.force)
    frame, scan = build_catalog(library)
    paths = write_catalog(frame, library, output=output)

    print(f"Scanned {len(scan.records)} bundle(s) under {library / 'bundles'}")
    if scan.unreadable:
        print(f"  {len(scan.unreadable)} unreadable; run 'lint' for details")
    migrated = sum(1 for r in scan.records if r.migrations_applied)
    if migrated:
        print(f"  {migrated} record(s) upgraded on read")
    if scan.omitted_pre_outlier:
        print(
            f"  {len(scan.omitted_pre_outlier)} leftover pre-outlier "
            "selection set(s) omitted from the catalog"
        )
    print(f"Catalog: {paths['parquet']}")
    print(f"Catalog: {paths['sqlite']}")
    output.finish()
    return 0


def command_explorer(args: argparse.Namespace) -> int:
    """Rewrite only explorer.html and explorer/ from the existing catalog.

    The catalog, the classic site, the workbook and paper-site/ are left as
    they are, so this is safe to run while trying out the explorer.
    """
    from results_library.catalog import load_catalog
    from results_library.views.app import build_explorer

    library = resolve_library(args)
    output = Build(library, force=args.force)
    ready, _include, paper_links, papers = _papers_for_build(args, library, output)
    if not ready:
        return 1
    frame = load_catalog(library)
    page = build_explorer(library, frame, paper_links=paper_links, papers=papers, output=output)
    output.finish()
    print(f"Explorer: {page}")
    return 0


def command_excel(args: argparse.Namespace) -> int:
    from results_library.catalog import build_catalog
    from results_library.views.excel import build_workbook

    library = resolve_library(args)
    output = Build(library, force=args.force)
    frame, _ = build_catalog(library)
    try:
        path = build_workbook(library, frame, include_probing=args.include_probing, output=output)
    except PermissionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Workbook: {path}")
    output.finish()
    return 0


def command_lint(args: argparse.Namespace) -> int:
    from results_library.catalog import scan_bundles
    from results_library.lint import lint_library, summarise

    library = resolve_library(args)
    scan = scan_bundles(library)
    issues = lint_library(library, scan)
    counts = summarise(issues)

    print(f"Checked {len(scan.records)} bundle(s) in {library}")
    for issue in issues:
        print(f"  {issue}")

    print(
        f"{counts.get('error', 0)} error(s), "
        f"{counts.get('warning', 0)} warning(s), "
        f"{counts.get('info', 0)} note(s)"
    )
    # Errors mean something in the library is wrong, which is worth a non-zero
    # exit so this can be used in a check script.
    return 1 if counts.get("error", 0) else 0


def command_build(args: argparse.Namespace) -> int:
    from results_library.catalog import build_catalog, write_catalog
    from results_library.lint import lint_library, summarise
    from results_library.views.app import build_explorer
    from results_library.views.excel import build_workbook
    from results_library.views.site import build_site

    library = resolve_library(args)
    output = Build(library, force=args.force)
    ready, include_papers, paper_links, papers = _papers_for_build(args, library, output)
    if not ready:
        return 1

    frame, scan = build_catalog(library)
    if args.command == "build":
        paths = write_catalog(frame, library, output=output)
        print(f"Catalog: {len(frame)} variant(s) -> {paths['parquet'].name}, {paths['sqlite'].name}")
    else:
        output.report("Catalog scan")

    build_site(
        library,
        frame,
        include_papers=include_papers,
        paper_links=paper_links,
        output=output,
    )
    print(f"Site:    {library / 'index.html'}  (legacy: {library / 'legacy.html'})")
    page = build_explorer(library, frame, paper_links=paper_links, papers=papers, output=output)
    print(f"Explorer: {page}")
    if args.command == "site":
        output.finish()
        return 0

    if not args.no_excel:
        try:
            workbook = build_workbook(
                library, frame, include_probing=args.include_probing, output=output
            )
            print(f"Excel:   {workbook.name}")
        except PermissionError as exc:
            print(f"Excel:   skipped ({exc})", file=sys.stderr)
            output.report("Excel skipped")

    issues = lint_library(library, scan)
    output.report("Lint")
    output.finish()
    counts = summarise(issues)
    if counts.get("error") or counts.get("warning"):
        print(
            f"Lint:    {counts.get('error', 0)} error(s), "
            f"{counts.get('warning', 0)} warning(s) "
            f"-- run 'lint' for details"
        )
    else:
        print("Lint:    clean")
    return 0


def command_migrate_selection_folders(args: argparse.Namespace) -> int:
    from results_library.migrate_paths import migrate_selection_folders

    library = resolve_library(args)
    report = migrate_selection_folders(library, dry_run=args.dry_run)
    verb = "Would move" if args.dry_run else "Moved"
    print(f"{verb} {len(report.moved)} bundle(s) under {library / 'bundles'}")
    for item in report.moved:
        print(f"  {item.old_id}")
        print(f"    -> {item.new_id}")
    if report.rewritten_files:
        action = "Would update" if args.dry_run else "Updated"
        print(f"{action}: {', '.join(report.rewritten_files)}")
    if report.skipped:
        print(f"Skipped {len(report.skipped)}")
        if getattr(args, "verbose", False):
            for message in report.skipped:
                print(f"  {message}")
    if report.errors:
        print(f"{len(report.errors)} error(s)")
        for message in report.errors:
            print(f"  {message}")
        return 1
    return 0


def command_migrate_lineage_folders(args: argparse.Namespace) -> int:
    from results_library.migrate_lineage import migrate_lineage_folders

    library = resolve_library(args)
    report = migrate_lineage_folders(library, dry_run=args.dry_run)
    verb = "Would move" if args.dry_run else "Moved"
    print(f"{verb} {len(report.moved)} bundle(s) under {library / 'bundles'}")
    for item in report.moved:
        print(f"  {item.result_id}")
        print(f"    -> {item.new_dir.relative_to(library)}")
    if report.skipped:
        print(f"Skipped {len(report.skipped)}")
        if getattr(args, "verbose", False):
            for message in report.skipped:
                print(f"  {message}")
    if report.errors:
        print(f"{len(report.errors)} error(s)")
        for message in report.errors:
            print(f"  {message}")
        return 1
    return 0


def command_serve(args: argparse.Namespace) -> int:
    """Hand off to Datasette for a live, queryable view of the catalog."""
    from results_library.catalog import CATALOG_DB

    library = resolve_library(args)
    database = library / CATALOG_DB
    if not database.exists():
        print(
            f"No catalog database at {database}. Build it first:\n"
            f"  python -m results_library.cli catalog --library \"{library}\"",
            file=sys.stderr,
        )
        return 1

    try:
        from datasette.cli import cli as datasette_cli
    except ImportError:
        print(
            "Datasette is not installed. It gives an instant browsable, "
            "filterable view of the catalog with CSV/JSON export:\n"
            "  pip install datasette\n"
            f"then:\n  datasette \"{database}\"",
            file=sys.stderr,
        )
        return 1

    print(f"Serving {database} with Datasette on port {args.port}...")
    datasette_cli(
        ["serve", str(database), "--port", str(args.port)],
        standalone_mode=False,
    )
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _bibliography_path(args: argparse.Namespace) -> Optional[Path]:
    """Forwarded to paper storage only when ``--with-papers`` is set."""
    candidate = getattr(args, "bibliography", None) or os.environ.get("PAPER_BIBLIOGRAPHY")
    if not candidate:
        return None
    path = Path(candidate)
    if not path.is_file():
        print(f"Bibliography not found, continuing without it: {path}", file=sys.stderr)
        return None
    return path


def _papers_for_build(args: argparse.Namespace, library: Path, output: Build):
    """Build the paper site first when requested.

    Returns ``(ready, include_papers, paper_links, papers)``; ``papers`` is the
    explorer's Papers view. ``ready`` is false when
    ``--with-papers`` was asked for and the paper build did not succeed, so the
    caller must not write the calculation site. A plain build never imports
    ``paper_storage``.
    """
    if not getattr(args, "with_papers", False):
        return True, False, None, None
    if not (library / "papers.json").is_file():
        print(
            f"papers.json is missing in {library}. "
            "A --with-papers build needs that file.",
            file=sys.stderr,
        )
        return False, False, None, None
    from paper_storage.build import build_papers, read_papers

    # Refreshing only the explorer reads papers but leaves paper-site/ alone.
    if args.command == "explorer":
        result = read_papers(library, bibliography=_bibliography_path(args))
        output.report("Paper data")
    else:
        result = build_papers(
            library, bibliography=_bibliography_path(args), output=output, with_calculations=True
        )
    for issue in result.issues:
        print(f"  {issue}")
    if not result.ok:
        print(
            "Paper storage build failed; the calculation site was not written.",
            file=sys.stderr,
        )
        return False, False, None, None
    if args.command != "explorer":
        print(f"Papers:  {result.site / 'index.html'}")
    return True, True, result.links, result.explorer


def _add_paper_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--with-papers",
        action="store_true",
        help="also build the paper site and link it from the calculation pages",
    )
    parser.add_argument(
        "--bibliography",
        default=None,
        help="my_publications.bib, used only with --with-papers",
    )


def build_parser() -> argparse.ArgumentParser:
    # Shared flags are attached to the top-level parser *and* every
    # subparser so both of these work:
    #   python -m results_library.cli --library PATH build
    #   python -m results_library.cli build --library PATH
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--library",
        default=argparse.SUPPRESS,
        help="path to the results library root",
    )
    shared.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="pipeline config.toml to read [results_library].path from",
    )
    shared.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=argparse.SUPPRESS,
        help="show debug logging",
    )

    parser = argparse.ArgumentParser(
        prog="results_library",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[shared],
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    everything = subparsers.add_parser(
        "build",
        help="rebuild catalog, site, and workbook (the everyday command)",
        parents=[shared],
    )
    _add_paper_flags(everything)
    everything.add_argument("--no-excel", action="store_true", help="skip the workbook")
    everything.add_argument(
        "--include-probing",
        action="store_true",
        help="include exploratory results in the workbook",
    )
    everything.set_defaults(func=command_build)

    catalog = subparsers.add_parser(
        "catalog", help="rebuild catalog.parquet and catalog.db", parents=[shared]
    )
    catalog.set_defaults(func=command_catalog)

    site = subparsers.add_parser(
        "site", help="rebuild the static HTML site and the explorer", parents=[shared]
    )
    _add_paper_flags(site)
    site.set_defaults(func=command_build)

    explorer = subparsers.add_parser(
        "explorer",
        help="rewrite only the explorer from the existing catalog",
        parents=[shared],
    )
    _add_paper_flags(explorer)
    explorer.set_defaults(func=command_explorer)

    excel = subparsers.add_parser(
        "excel", help="rebuild the Excel workbook", parents=[shared]
    )
    excel.add_argument(
        "--include-probing",
        action="store_true",
        help="include exploratory results",
    )
    excel.set_defaults(func=command_excel)

    for command in (everything, catalog, site, explorer, excel):
        command.add_argument("--force", action="store_true", help="rewrite even unchanged outputs")

    lint = subparsers.add_parser(
        "lint", help="check the library for inconsistencies", parents=[shared]
    )
    lint.set_defaults(func=command_lint)

    serve = subparsers.add_parser(
        "serve", help="serve the catalog with Datasette", parents=[shared]
    )
    serve.add_argument("--port", type=int, default=8001)
    serve.set_defaults(func=command_serve)

    migrate = subparsers.add_parser(
        "migrate-selection-folders",
        help="rewrite v1 four-segment bundles into v2 selection-set folders",
        parents=[shared],
    )
    migrate.add_argument(
        "--dry-run",
        action="store_true",
        help="print the planned moves without touching the library",
    )
    migrate.set_defaults(func=command_migrate_selection_folders)

    migrate_lineage = subparsers.add_parser(
        "migrate-lineage-folders",
        help="move unprefixed bundles under bundles/modern or bundles/legacy",
        parents=[shared],
    )
    migrate_lineage.add_argument(
        "--dry-run",
        action="store_true",
        help="print the planned moves without touching the library",
    )
    migrate_lineage.set_defaults(func=command_migrate_lineage_folders)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
