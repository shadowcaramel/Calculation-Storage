"""Check published bytes, not a list of inferred dependencies."""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

import storage_publish
from paper_storage.cli import main as papers
from results_library.cli import main
from results_library.views import excel
from results_schema.models import Variant
from tests.test_results_library import _he6_record, _place, library


def _build(root, *flags):
    assert main(["build", "--with-papers", "--library", str(root), *flags]) == 0


def _info(root):
    script = (root / "build-info.js").read_text(encoding="utf-8")
    return json.loads(script.removeprefix("window.STORAGE_BUILD = ").rstrip(";\n"))


def _page(record):
    return "site/results/" + record.id.replace("/", "__") + ".html"


def _writes(monkeypatch, root):
    original = storage_publish._replace
    written = set()

    def spy(path, data):
        written.add(path.relative_to(root).as_posix())
        original(path, data)

    monkeypatch.setattr(storage_publish, "_replace", spy)
    return written


def test_repeat_and_force_across_clock_change(library, monkeypatch, capsys):
    (library / "papers.json").write_text('{"papers":[{"id":"first","title":"Example"}]}')
    _build(library)
    first = {
        path.relative_to(library).as_posix(): path.read_bytes()
        for tree in ("site", "explorer", "paper-site")
        for path in (library / tree).rglob("*") if path.is_file()
    }
    written = _writes(monkeypatch, library)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2040, 1, 1, tzinfo=tz)

    monkeypatch.setattr(storage_publish, "datetime", Later)
    monkeypatch.setattr(excel, "datetime", Later)
    capsys.readouterr()
    _build(library)
    assert written == {"build-info.js"}
    assert "1 written," in capsys.readouterr().out
    assert _info(library)["site"]["generated"] == "2040-01-01 00:00"
    written.clear()
    _build(library, "--force")
    assert first.keys() <= written
    assert {"catalog.db", "catalog.parquet", "calculation_results.xlsx", "index.html"} <= written
    for name, data in first.items():
        assert (library / name).read_bytes() == data


def test_only_dependent_pages_change_then_remove(library, monkeypatch):
    (library / "papers.json").write_text('{"papers":[]}')
    _build(library)
    first = _he6_record("2026-08-18_a")
    sibling = _he6_record("2026-08-18_b")
    path = library / "bundles" / "modern" / first.id / "result.json"
    data = json.loads(path.read_bytes())
    data["computed"]["median"] = 3.45
    path.write_text(json.dumps(data))
    written = _writes(monkeypatch, library)
    _build(library)
    assert {p for p in written if p.endswith(".html")} == {
        "index.html", "site/index.html", "site/nucleus/6He.html", _page(first), _page(sibling),
    }
    assert "explorer/catalog.js" in written
    assert {p for p in written if p.startswith("site/exports/")} == {
        f"site/exports/{name}.{ext}" for name in ("all", "nucleus-6He") for ext in ("tex", "csv")
    }
    path.unlink()
    stray = library / "site/results/notes.html"
    stray.write_text("mine")
    _build(library)
    assert not (library / _page(first)).exists()
    assert (library / _page(sibling)).is_file()
    assert stray.read_text() == "mine"


def test_mixed_family_counts_and_siblings(tmp_path):
    modern = _he6_record("2026-01-01_mod")
    legacy = _he6_record(
        "2025-01-01_leg", lineage="legacy",
        variant=Variant(selection_set="all_models", potential="Daejeon16",
                        bounds={"Nmax": [2, 6], "hOmega": [13, 40]}),
    )
    for record in (modern, legacy):
        _place(tmp_path, record)
    assert main(["site", "--library", str(tmp_path)]) == 0
    for view in ("site", "explorer"):
        assert _info(tmp_path)[view]["counts"] == {"modern": 1, "legacy": 1}
    for index in ("index.html", "legacy.html"):
        assert (tmp_path / index).read_bytes().count(b"data-href=") == 1
    for record, other in ((legacy, modern), (modern, legacy)):
        page = (tmp_path / _page(record)).read_text(encoding="utf-8")
        assert Path(_page(other)).name not in page
        assert 'src="../../build-info.js"' in page


def test_recover_interrupted_publish_and_preserve_edits(tmp_path, monkeypatch):
    root = tmp_path / "site"
    one, two = root / "one", root / "two"
    original = storage_publish._replace

    def interrupt(path, data):
        if path == two:
            raise OSError("interrupted")
        original(path, data)

    build = storage_publish.Build(tmp_path)
    build.files.update({one: b"one", two: b"two"})
    monkeypatch.setattr(storage_publish, "_replace", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        build.publish("Site", tree="site")
    assert not (tmp_path / ".storage-site.json").exists()
    assert one.exists() and not two.exists()
    monkeypatch.setattr(storage_publish, "_replace", original)
    retry = storage_publish.Build(tmp_path)
    retry.files[two] = b"two"
    retry.publish("Site", tree="site")
    assert not one.exists()
    assert two.read_bytes() == b"two"
    two.write_bytes(b"hand edit")
    storage_publish.Build(tmp_path).publish("Site", tree="site")
    assert two.read_bytes() == b"hand edit"


def test_warm_hit_does_not_read_and_repairs_missing_or_edited_files(tmp_path, monkeypatch):
    build = storage_publish.Build(tmp_path)
    output = tmp_path / "site" / "page.html"
    original = Path.read_bytes

    def checked_read(path):
        assert path != output
        return original(path)

    def publish():
        build.files[output] = b"page"
        build.publish("Site", tree="site")

    publish()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", checked_read)
        publish()
    assert build.total == storage_publish.Counts(written=1, unchanged=1)
    output.write_bytes(b"edit")
    os.utime(output, (1000000000, 1000000000))
    publish()
    assert output.read_bytes() == b"page"
    output.unlink()
    publish()
    assert output.read_bytes() == b"page"
    build.publish("Site", tree="site")
    assert build.total == storage_publish.Counts(written=3, unchanged=1, removed=1)


def test_failed_replacement_does_not_commit_new_manifest(tmp_path, monkeypatch):
    output = tmp_path / "site" / "page.html"
    manifest = tmp_path / ".storage-site.json"
    build = storage_publish.Build(tmp_path)
    build.files[output] = b"old"
    build.publish("Site", tree="site")
    before = manifest.read_bytes()
    replace = Path.replace

    def fail(path, target):
        if target == output:
            raise PermissionError("busy")
        return replace(path, target)

    build.files[output] = b"new"
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        with pytest.raises(PermissionError, match="busy"):
            build.publish("Site", tree="site")
    assert manifest.read_bytes() == before
    assert output.read_bytes() == b"old"
    build.publish("Site", tree="site")
    assert output.read_bytes() == b"new"
    assert not manifest.with_suffix(".pending").exists()


@pytest.mark.parametrize("damage", [None, b"not json", b'{"files":{"../input":"oops"}}'])
def test_missing_or_damaged_manifest(library, damage):
    args = ["site", "--library", str(library)]
    assert main(args) == 0
    manifest = library / ".storage-site.json"
    if damage is None:
        manifest.unlink()
    else:
        manifest.write_bytes(damage)
    page = library / "site/index.html"
    expected = page.read_bytes()
    page.write_bytes(b"?" * len(expected))
    (library / "site/legacy.html").unlink()
    unknown = library / "site/mine.txt"
    unknown.write_bytes(b"private")
    assert main(args) == 0
    assert page.read_bytes() == expected
    assert unknown.read_bytes() == b"private"
    assert (library / "site/legacy.html").is_file()
    assert "site/index.html" in json.loads(manifest.read_bytes())["files"]


def test_standalone_papers_and_explorer_do_not_prune_other_views(library, monkeypatch):
    (library / "papers.json").write_text('{"papers":[]}')
    _build(library)
    previous = _info(library)["site"]
    written = _writes(monkeypatch, library)
    assert papers(["build", "--library", str(library)]) == 0
    assert main(["explorer", "--with-papers", "--library", str(library)]) == 0
    assert written <= {"build-info.js"}
    assert _info(library)["site"] == previous
    assert papers(["build", "--force", "--library", str(library)]) == 0
    assert "paper-site/index.html" in written
    assert "site/index.html" not in written


def test_paper_removal_keeps_manual_files_and_does_not_mark_classic_current(tmp_path):
    manifest = tmp_path / "papers.json"
    manifest.write_text('{"papers":[{"id":"gone","title":"A study"}]}')
    assert main(["site", "--with-papers", "--library", str(tmp_path)]) == 0
    paper = tmp_path / "paper-site/gone.html"
    assert 'href="../index.html"' in paper.read_text(encoding="utf-8")
    extra = paper.with_name("private.html")
    extra.write_text("manual")
    before = _info(tmp_path)
    manifest.write_text('{"papers":[]}')
    assert papers(["build", "--library", str(tmp_path)]) == 0
    assert not paper.exists()
    assert extra.read_text() == "manual"
    assert _info(tmp_path)["site"] == before["site"]
