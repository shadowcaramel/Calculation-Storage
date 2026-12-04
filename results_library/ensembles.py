# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 section 7(b): see NOTICE.
"""Tell co-trained outputs of one network from independent ensembles."""

from __future__ import annotations

from typing import Mapping


def same_trained_network(left: Mapping, right: Mapping) -> bool:
    """True when both rows are columns of one joint network.

    A missing ensemble block, a single-output bundle, or a different
    ``ensemble_id`` means the rows are not that pair. Two selection sets of
    the same joint network also match: they are not independent runs.
    """
    if left.get("pipeline_mode") != "multi_output":
        return False
    if right.get("pipeline_mode") != "multi_output":
        return False
    ensemble_id = left.get("ensemble_id")
    return bool(ensemble_id) and ensemble_id == right.get("ensemble_id")
