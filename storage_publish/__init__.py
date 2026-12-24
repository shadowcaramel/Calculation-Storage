"""Content-based publication shared by the calculation and paper readers."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _replace(path: Path, data: bytes) -> None:
    """A failed write must leave the previous file (especially the manifest) intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".storage-", delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(data)
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _load(path: Path) -> dict:
    """A damaged ownership list must never authorize deletion."""
    try:
        envelope = json.loads(path.read_bytes())
        entries = envelope["files"]
        if not isinstance(entries, dict) or envelope["sha256"] != _digest(_encode(entries)):
            return {}
        if all(
            isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)
            for v in entries.values()
        ):
            return entries
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        pass
    return {}


def _encode(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def _save(path: Path, entries: dict) -> None:
    _replace(path, _encode({"files": entries, "sha256": _digest(_encode(entries))}))


def _signature(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


@dataclass
class Counts:
    written: int = 0
    unchanged: int = 0
    removed: int = 0

    def __str__(self) -> str:
        return f"{self.written} written, {self.unchanged} unchanged, {self.removed} removed"


class Build:
    """Render a stage completely before replacing any of its outputs.

    Only the three generated subtrees need ownership records. Fixed root
    outputs are compared directly; no manifest can authorize their removal.
    """

    def __init__(self, root: Path, *, force: bool = False):
        self.root = Path(root)
        self.force = force
        self.files: dict[Path, bytes] = {}
        self.info: dict = {}
        self.generated = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.start = self.started = perf_counter()
        self.total = Counts()

    def text(self, path: Path, text: str) -> None:
        self.files[path] = text.replace("\n", os.linesep).encode("utf-8")

    def assets(self, source: Path, target: Path) -> None:
        for asset in sorted(source.rglob("*")):
            if asset.is_file():
                self.files[target / asset.relative_to(source)] = asset.read_bytes()

    def _compare(self, tree: str | None, previous: dict) -> tuple[dict, dict]:
        """Trust a cached hash only while the recorded file still matches."""
        current = {}
        writes = {}
        checked_dirs = set()
        for path, data in self.files.items():
            name = path.relative_to(self.root).as_posix()
            in_tree = tree and path.parent != self.root
            if ".." in Path(name).parts or (in_tree and not path.is_relative_to(self.root / tree)):
                raise ValueError(f"Invalid output path: {name}")
            if in_tree and path.parent not in checked_dirs:
                if not path.parent.resolve().is_relative_to(self.root.resolve() / tree):
                    raise ValueError(f"Output escapes {tree}: {name}")
                checked_dirs.add(path.parent)
            signature = _signature(path)
            digest = _digest(data)
            if in_tree:
                current[name] = [digest, signature]
            if not self.force and signature is not None:
                if previous.get(name) == [digest, signature]:
                    continue
                if signature[0] == len(data) and path.read_bytes() == data:
                    continue
            writes[path] = data
        return current, writes

    def _prune(self, tree: str, previous: dict, pending: dict) -> int:
        """Remove only obsolete, still-identical outputs within this view."""
        removed = 0
        for name in previous.keys() | pending.keys():
            path = self.root / name
            if path in self.files or not path.is_relative_to(self.root / tree):
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(self.root.resolve() / tree):
                continue
            hashes = {entries[name][0] for entries in (previous, pending) if name in entries}
            if path.is_file() and _digest(path.read_bytes()) in hashes:
                path.unlink()
                removed += 1
        return removed

    def publish(self, stage: str, *, tree: str | None = None, **metadata) -> None:
        manifest = self.root / f".storage-{tree}.json"
        journal = manifest.with_suffix(".pending")
        previous = _load(manifest) if tree else {}
        current, writes = self._compare(tree, previous)

        # Intent is separate from the committed manifest. If the inputs change
        # after interruption, we can still recognize stranded generated files.
        pending = _load(journal) if tree else {}
        changes = {
            name: entry for name, entry in current.items()
            if self.root / name in writes and entry != previous.get(name)
        }
        if changes:
            pending.update(changes)
            _save(journal, pending)
        for path, data in writes.items():
            _replace(path, data)
            name = path.relative_to(self.root).as_posix()
            if name in current:
                current[name][1] = _signature(path)

        removed = 0
        if tree:
            removed = self._prune(tree, previous, pending)
            if current != previous:
                _save(manifest, current)
            if pending:
                journal.unlink(missing_ok=True)
            self.info[tree] = {"generated": self.generated, **metadata}
        self.report(stage, len(writes), len(self.files) - len(writes), removed)
        self.files.clear()

    def report(self, stage: str, written: int = 0, unchanged: int = 0, removed: int = 0) -> None:
        elapsed = perf_counter() - self.started
        self.total.written += written
        self.total.unchanged += unchanged
        self.total.removed += removed
        print(f"{stage}: {elapsed:.2f}s - {Counts(written, unchanged, removed)}")
        self.started = perf_counter()

    def finish(self) -> None:
        """Publish one file://-compatible clock, preserving untouched views."""
        if self.info:
            path = self.root / "build-info.js"
            prefix = b"window.STORAGE_BUILD = "
            try:
                old = json.loads(path.read_bytes().removeprefix(prefix).rstrip(b";\r\n"))
            except (FileNotFoundError, ValueError):
                old = {}
            info = old | self.info if isinstance(old, dict) else self.info
            self.files[path] = prefix + _encode(info) + b";\n"
            self.publish("Build info")
        print(f"Total: {perf_counter() - self.start:.2f}s - {self.total}")
