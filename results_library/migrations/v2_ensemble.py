"""v2 -> v3: optional ensemble block. Nothing in a v2 record changes meaning.

The upgrade runs in memory when the catalog is built. The file on disk stays
at schema version 2 and is still validated at that version. A v2 record has
no ensemble block; version 3 does not invent one.
"""

from __future__ import annotations

from typing import Any, Dict

from results_library.migrations import register


def rewrite_v2_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Return the same fields. The caller stores schema_version 3."""
    return dict(record)


@register(2)
def migrate_v2_to_v3(record: Dict[str, Any]) -> Dict[str, Any]:
    return rewrite_v2_record(record)
