"""Compact SVG of the config ħΩ filter and the selected-data ħΩ range.

The line is the union of the known endpoints: it starts at the outermost
left triangle and ends at the outermost right one. Red downward triangles
mark the data range; blue upward triangles mark the filter range.

The viewBox is drawn 1:1 with the CSS box so a 12 px label stays 12 px
on the page, and the leftmost triangle sits on the left edge of that box.
"""

from __future__ import annotations

import html
from typing import Any, List, Mapping, Optional, Tuple

Number = Optional[float]
Mark = Tuple[str, float]  # kind, value

VIEW_W = 220.0
VIEW_H = 44.0
TRI_HALF = 5.5
FONT_PX = 12
AXIS_LEFT = TRI_HALF
AXIS_RIGHT = VIEW_W - TRI_HALF
LINE_Y = 22.0
LABEL_GAP = 18.0


def _number(value: Any) -> Number:
    if value is None or value == "":
        return None
    try:
        if value != value:  # NaN
            return None
    except Exception:
        pass
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_homega(value: Any) -> str:
    number = _number(value)
    if number is None:
        return ""
    if float(number).is_integer():
        return str(int(number))
    return f"{number:.4f}".rstrip("0").rstrip(".")


def _range_text(low: Number, high: Number) -> Optional[str]:
    if low is None and high is None:
        return None
    return f"[{format_homega(low)}, {format_homega(high)}]"


def homega_ranges_from_row(row: Mapping[str, Any]) -> dict:
    """Filter and data endpoints plus display strings for one catalog row."""
    filter_min = _number(row.get("bounds_hOmega_min"))
    filter_max = _number(row.get("bounds_hOmega_max"))
    data_min = _number(row.get("selected_homega_min"))
    data_max = _number(row.get("selected_homega_max"))
    data_known = data_min is not None or data_max is not None
    return {
        "filter_min": filter_min,
        "filter_max": filter_max,
        "data_min": data_min,
        "data_max": data_max,
        "filter_range": _range_text(filter_min, filter_max),
        "data_range": _range_text(data_min, data_max) if data_known else None,
        "data_known": data_known,
        "filter_known": filter_min is not None or filter_max is not None,
    }


def _marks(ranges: Mapping[str, Any]) -> List[Mark]:
    marks: List[Mark] = []
    seen = set()
    for kind, key in (
        ("data", "data_min"),
        ("data", "data_max"),
        ("filter", "filter_min"),
        ("filter", "filter_max"),
    ):
        value = ranges.get(key)
        if value is None:
            continue
        token = (kind, float(value))
        if token in seen:
            continue
        seen.add(token)
        marks.append((kind, float(value)))
    return marks


def _x_of(value: float, low: float, high: float, left: float, right: float) -> float:
    if high <= low:
        return (left + right) / 2
    return left + (value - low) / (high - low) * (right - left)


def _label_half_width(text: str) -> float:
    # Inter 12 px / 600 is a little over 7 px per digit; pad so edge labels
    # can switch to start/end anchors before they clip.
    width = 0.0
    for char in text:
        width += 4.0 if char == "." else 7.4
    return max(width, 8.0) / 2


def _spread(xs: List[float], gap: float, left: float, right: float) -> List[float]:
    if not xs:
        return xs
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    placed = [xs[i] for i in order]
    for i in range(1, len(placed)):
        if placed[i] < placed[i - 1] + gap:
            placed[i] = placed[i - 1] + gap
    overflow = placed[-1] - right
    if overflow > 0:
        placed = [x - overflow for x in placed]
    if placed[0] < left:
        shift = left - placed[0]
        placed = [min(right, x + shift) for x in placed]
    out = [0.0] * len(xs)
    for i, x in zip(order, placed):
        out[i] = x
    return out


def _label_layout(x: float, text: str) -> Tuple[float, str]:
    """Keep an edge label inside the viewBox; otherwise centre it on the mark."""
    half = _label_half_width(text)
    if x - half < 0.5:
        return 0.0, "start"
    if x + half > VIEW_W - 0.5:
        return VIEW_W, "end"
    return x, "middle"


def _caption(ranges: Mapping[str, Any]) -> str:
    bits = []
    if ranges["data_known"]:
        bits.append(
            f"Data ħΩ {format_homega(ranges['data_min'])} to "
            f"{format_homega(ranges['data_max'])} MeV"
        )
    else:
        bits.append("Data ħΩ range not stored")
    if ranges["filter_known"]:
        low = format_homega(ranges["filter_min"]) or "open"
        high = format_homega(ranges["filter_max"]) or "open"
        bits.append(f"filter ħΩ {low} to {high} MeV")
    return ". ".join(bits) + "."


def homega_range_svg(
    row: Mapping[str, Any],
    *,
    data_fill: str = "#b91c1c",
    filter_fill: str = "#4a63d8",
    ink: str = "currentColor",
) -> str:
    """Return a compact accessible graphic, or ``""`` when nothing can be drawn."""
    ranges = homega_ranges_from_row(row)
    marks = _marks(ranges)
    if not marks:
        return ""

    values = [value for _kind, value in marks]
    low, high = min(values), max(values)
    caption = _caption(ranges)

    placed = []
    for kind, value in marks:
        placed.append((kind, value, _x_of(value, low, high, AXIS_LEFT, AXIS_RIGHT)))

    data_items = [item for item in placed if item[0] == "data"]
    filter_items = [item for item in placed if item[0] == "filter"]
    data_labels = _spread(
        [item[2] for item in data_items], LABEL_GAP, AXIS_LEFT, AXIS_RIGHT
    )
    filter_labels = _spread(
        [item[2] for item in filter_items], LABEL_GAP, AXIS_LEFT, AXIS_RIGHT
    )

    xs = [item[2] for item in placed]
    line_left, line_right = min(xs), max(xs)

    parts = [
        f'<span class="homega-ranges" title="{html.escape(caption)}">',
        f'<svg class="homega-ranges-svg" viewBox="0 0 {VIEW_W:.0f} {VIEW_H:.0f}" '
        'preserveAspectRatio="xMinYMid meet" role="img" '
        f'aria-label="{html.escape(caption)}">',
        f'<line x1="{line_left:.1f}" y1="{LINE_Y}" x2="{line_right:.1f}" y2="{LINE_Y}" '
        f'stroke="{ink}" stroke-width="1.6"/>',
    ]

    for (kind, value, x), label_x in zip(data_items, data_labels):
        points = (
            f"{x:.1f},{LINE_Y - 1.6:.1f} {x - TRI_HALF:.1f},{LINE_Y - 8.6:.1f} "
            f"{x + TRI_HALF:.1f},{LINE_Y - 8.6:.1f}"
        )
        text = format_homega(value)
        tx, anchor = _label_layout(label_x, text)
        parts.append(f'<polygon class="homega-data" points="{points}" fill="{data_fill}"/>')
        parts.append(
            f'<text class="homega-data" x="{tx:.1f}" y="12.0" text-anchor="{anchor}" '
            f'fill="{data_fill}" font-size="{FONT_PX}" font-weight="600">'
            f"{html.escape(text)}</text>"
        )

    for (kind, value, x), label_x in zip(filter_items, filter_labels):
        points = (
            f"{x:.1f},{LINE_Y + 1.6:.1f} {x - TRI_HALF:.1f},{LINE_Y + 8.6:.1f} "
            f"{x + TRI_HALF:.1f},{LINE_Y + 8.6:.1f}"
        )
        text = format_homega(value)
        tx, anchor = _label_layout(label_x, text)
        parts.append(
            f'<polygon class="homega-filter" points="{points}" fill="{filter_fill}"/>'
        )
        parts.append(
            f'<text class="homega-filter" x="{tx:.1f}" y="41.0" text-anchor="{anchor}" '
            f'fill="{filter_fill}" font-size="{FONT_PX}" font-weight="600">'
            f"{html.escape(text)}</text>"
        )

    parts.append("</svg>")
    parts.append('<span class="homega-keys">')
    if data_items:
        parts.append('<span class="homega-key-data">data</span>')
    if filter_items:
        parts.append('<span class="homega-key-filter">filter</span>')
    parts.append("</span>")
    if data_items:
        parts.append('<span class="homega-unit">MeV</span>')
    else:
        parts.append('<span class="homega-unit">, MeV</span>')
        parts.append('<span class="homega-missing">data range not stored</span>')
    parts.append("</span>")
    return "".join(parts)
