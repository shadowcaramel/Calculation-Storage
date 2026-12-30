# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 section 7(b): see NOTICE.
"""Classic-site Extrapolation B overview: N–Z chart and per-potential schemes."""

from __future__ import annotations

from html import escape
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from results_schema.nuclides import nucleus_sort_key, parse_nuclide

_NMAX_COLORS = ("#1f4fa0", "#d52b1e", "#c99400", "#1f6f62", "#5f86d1", "#8a847a")


def chart_nuclei(
    catalog_rows: Iterable[Mapping[str, Any]],
    records: Iterable[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Nuclei that appear in the catalog or in Extrapolation B, with Z and N."""
    names = {
        str(row.get("nucleus") or "")
        for row in catalog_rows
        if row.get("nucleus")
    }
    names.update(
        str(record.get("nucleus") or "")
        for record in records
        if record.get("nucleus")
    )
    found: List[Dict[str, Any]] = []
    for name in names:
        try:
            nuclide = parse_nuclide(name)
        except ValueError:
            continue
        found.append(
            {
                "nucleus": name,
                "Z": nuclide.Z,
                "N": nuclide.N,
                "A": nuclide.A,
                "symbol": nuclide.element,
                "order": list(nucleus_sort_key(name)[:3]),
            }
        )
    found.sort(key=lambda item: (item["order"], item["nucleus"]))
    return found


def nz_chart_svg(
    nuclei: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
) -> str:
    """Z against N. Nuclei with Extrapolation B are inked; the rest are muted."""
    counts: Dict[str, int] = {}
    for record in records:
        name = str(record.get("nucleus") or "")
        if name:
            counts[name] = counts.get(name, 0) + 1
    cells = [item for item in nuclei if item.get("Z") and item.get("N")]
    if not cells:
        return ""
    max_z = max(int(item["Z"]) for item in cells)
    max_n = max(int(item["N"]) for item in cells)
    cell, pad, top, gap = 28, 18, 4, 1.5
    width = pad + max_n * cell + 8
    height = top + max_z * cell + pad + 6
    parts = [
        f'<svg class="exb-nz" viewBox="0 0 {width} {height}" role="img" '
        'aria-label="Chart of nuclei, proton number Z against neutron number N. '
        'Nuclei with Extrapolation B are colored.">'
    ]
    for z in range(1, max_z + 1):
        y = top + (max_z - z) * cell + cell / 2 + 4
        parts.append(
            f'<text class="nz-axis" x="{pad - 4}" y="{y}" text-anchor="end">{z}</text>'
        )
    for n in range(1, max_n + 1):
        x = pad + (n - 1) * cell + cell / 2
        parts.append(
            f'<text class="nz-axis" x="{x}" y="{top + max_z * cell + 14}" '
            f'text-anchor="middle">{n}</text>'
        )
    for item in cells:
        name = str(item["nucleus"])
        x = pad + (int(item["N"]) - 1) * cell
        y = top + (max_z - int(item["Z"])) * cell
        has = name in counts
        klass = "nz-cell has" if has else "nz-cell empty"
        inner = (
            f'<rect x="{x + gap}" y="{y + gap}" width="{cell - 2 * gap}" '
            f'height="{cell - 2 * gap}"/>'
            f'<text x="{x + cell / 2}" y="{y + cell * 0.69}" text-anchor="middle" '
            f'font-size="12" font-weight="700">'
            f'<tspan font-size="8" dy="-4">{int(item["A"])}</tspan>'
            f'<tspan dy="4">{escape(str(item["symbol"]))}</tspan></text>'
        )
        if has:
            href = f"#nucleus-{escape(name, quote=True)}"
            label = escape(f"{name}, {counts[name]} Extrapolation B results")
            parts.append(
                f'<a href="{href}" aria-label="{label}"><g class="{klass}">{inner}</g></a>'
            )
        else:
            parts.append(f'<g class="{klass}">{inner}</g>')
    parts.append("</svg>")
    return "".join(parts)


def scheme_groups(
    records: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """One scheme per nucleus and potential, nuclei in chart order."""
    grouped: Dict[Tuple[str, str], List[Mapping[str, Any]]] = {}
    for record in records:
        nucleus = str(record.get("nucleus") or "")
        potential = str(record.get("potential") or "unspecified")
        if not nucleus:
            continue
        grouped.setdefault((nucleus, potential), []).append(record)
    keys = sorted(
        grouped,
        key=lambda key: (nucleus_sort_key(key[0]), key[1], key[0]),
    )
    groups: List[Dict[str, Any]] = []
    for nucleus, potential in keys:
        items = grouped[(nucleus, potential)]
        groups.append(
            {
                "nucleus": nucleus,
                "nucleus_label": items[0].get("nucleus_label") or nucleus,
                "potential": potential,
                "svg": level_scheme_svg(items, nucleus, potential),
                "nmax_legend": _nmax_legend(items),
            }
        )
    return groups


def level_scheme_svg(
    records: Sequence[Mapping[str, Any]],
    nucleus: str,
    potential: str,
) -> str:
    """Absolute energy, one column per J^π. Variational minima and E∞."""
    levels = [record for record in records if _jp_key(record) is not None]
    if not levels:
        return ""
    cols = sorted({_jp_key(record) for record in levels if _jp_key(record) is not None})
    energies: List[float] = []
    for record in levels:
        energy = _float(record.get("quoted_E_inf"))
        variational = _float(record.get("variational_energy"))
        uncertainty = _float(record.get("uncertainty")) or 0.0
        if energy is not None:
            energies.extend((energy - uncertainty, energy + uncertainty))
        if variational is not None:
            energies.append(variational)
    if not energies:
        return ""
    lo, hi = min(energies), max(energies)
    span = (hi - lo) or 0.05
    hi += span * 0.08
    lo -= span * 0.08
    slots = 1
    for col in cols:
        by_state: Dict[str, int] = {}
        for record in levels:
            if _jp_key(record) != col:
                continue
            slug = str(record.get("state_slug") or "")
            by_state[slug] = by_state.get(slug, 0) + 1
        if by_state:
            slots = max(slots, max(by_state.values()))
    col_w, left, top, plot_h, bottom = max(92, 24 + slots * 52), 56, 28, 360, 36
    width = left + len(cols) * col_w + 10
    height = top + plot_h + bottom
    nmax_keys = _nmax_keys(levels)
    color_of = {key: _NMAX_COLORS[index % len(_NMAX_COLORS)] for index, key in enumerate(nmax_keys)}
    use_nmax_color = len(nmax_keys) > 1

    def y_of(energy: float) -> float:
        return top + (hi - energy) / (hi - lo) * plot_h

    parts = [
        f'<svg class="exb-scheme" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Extrapolation B scheme for {escape(nucleus)} {escape(potential)}: '
        'absolute energy, one column per spin and parity.">'
    ]
    ticks = _ticks(lo, hi, 6)
    for tick in ticks:
        y = y_of(tick)
        parts.append(
            f'<line class="grid" x1="{left}" x2="{width}" y1="{y:.2f}" y2="{y:.2f}"/>'
        )
        parts.append(
            f'<text class="ax" x="{left - 8}" y="{y + 4:.2f}" text-anchor="end">'
            f"{_tick_label(tick)}</text>"
        )
    parts.append(
        f'<line class="axis" x1="{left}" x2="{left}" y1="{top}" y2="{top + plot_h}"/>'
    )
    for index, col in enumerate(cols):
        parts.append(
            f'<text class="jp" x="{left + index * col_w + col_w / 2}" y="18" '
            f'text-anchor="middle">{_jp_label(col)}</text>'
        )
        here = [record for record in levels if _jp_key(record) == col]
        by_state: Dict[str, List[Mapping[str, Any]]] = {}
        state_order: List[str] = []
        for record in here:
            slug = str(record.get("state_slug") or "")
            if slug not in by_state:
                by_state[slug] = []
                state_order.append(slug)
            by_state[slug].append(record)
        placed: List[Tuple[float, float, float]] = []
        for slug in state_order:
            group = sorted(
                by_state[slug],
                key=lambda record: str(record.get("nmax_range") or ""),
            )
            slot = (col_w - 20) / max(len(group), 1)
            for offset, record in enumerate(group):
                x0 = left + index * col_w + 12 + offset * slot
                bar_w = max(22, slot - 8)
                x1 = x0 - 4
                x2 = x0 + bar_w + 4
                cx = (x1 + x2) / 2
                color = (
                    color_of.get(str(record.get("nmax_range") or ""), _NMAX_COLORS[0])
                    if use_nmax_color
                    else "#1f6f62"
                )
                href = escape(str(record.get("page_href") or ""), quote=True)
                title = escape(
                    f"{record.get('state_display') or record.get('state_label')}: "
                    f"var. min {record.get('variational_label') or 'n/a'}, "
                    f"E∞ {record.get('value_label') or 'n/a'} MeV, "
                    f"Nmax {record.get('nmax_range') or ''}"
                )
                open_a = f'<a href="{href}">' if href else "<g>"
                close_a = "</a>" if href else "</g>"
                parts.append(f"{open_a}<g class=\"lvl\"><title>{title}</title>")
                variational = _float(record.get("variational_energy"))
                if variational is not None:
                    yv = y_of(variational)
                    parts.append(
                        f'<line class="varmin" x1="{x1:.2f}" x2="{x2:.2f}" y1="{yv:.2f}" y2="{yv:.2f}"/>'
                    )
                energy = _float(record.get("quoted_E_inf"))
                if energy is not None:
                    uncertainty = _float(record.get("uncertainty"))
                    ye = y_of(energy)
                    if uncertainty:
                        y_hi = y_of(energy + uncertainty)
                        y_lo = y_of(energy - uncertainty)
                        parts.append(
                            f'<rect class="band" x="{x0}" y="{min(y_hi, y_lo):.2f}" '
                            f'width="{bar_w}" height="{max(1.0, abs(y_lo - y_hi)):.2f}" '
                            f'fill="{color}" fill-opacity="0.18"/>'
                        )
                    parts.append(
                        f'<line class="einf" x1="{x1:.2f}" x2="{x2:.2f}" '
                        f'y1="{ye:.2f}" y2="{ye:.2f}" stroke="{color}"/>'
                    )
                    label = f"{energy:.3f}"
                    ly = ye - 6
                    tw = len(label) * 6.4
                    label_x = cx - tw / 2
                    for prev_y, prev_x, prev_w in placed:
                        if abs(prev_y - ly) < 12 and label_x < prev_x + prev_w and prev_x < label_x + tw:
                            ly = ye + 14
                    placed.append((ly, label_x, tw))
                    parts.append(
                        f'<text class="eval" x="{cx:.2f}" y="{ly:.2f}" text-anchor="middle">{label}</text>'
                    )
                parts.append(f"</g>{close_a}")
    parts.append("</svg>")
    return "".join(parts)


def _nmax_legend(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    keys = _nmax_keys(records)
    if len(keys) < 2:
        return []
    return [
        {"nmax": key, "color": _NMAX_COLORS[index % len(_NMAX_COLORS)]}
        for index, key in enumerate(keys)
    ]


def _nmax_keys(records: Sequence[Mapping[str, Any]]) -> List[str]:
    keys: List[str] = []
    for record in records:
        key = str(record.get("nmax_range") or "")
        if key and key not in keys:
            keys.append(key)
    keys.sort()
    return keys


def _jp_key(record: Mapping[str, Any]) -> Optional[int]:
    try:
        j2 = int(record["J2"])
        parity = str(record.get("parity") or "")
    except (KeyError, TypeError, ValueError):
        return None
    if parity not in ("+", "-"):
        return None
    return j2 * 2 + (1 if parity == "-" else 0)


def _jp_label(key: int) -> str:
    j2 = key // 2
    spin = f"{j2}/2" if j2 % 2 else str(j2 // 2)
    sign = "−" if key % 2 else "+"
    return f"{spin}{sign}"


def _float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _ticks(lo: float, hi: float, count: int) -> List[float]:
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / max(count, 1)
    magnitude = 10 ** int(f"{raw:e}".split("e")[1])
    residual = raw / magnitude
    if residual >= 7.5:
        step = 10 * magnitude
    elif residual >= 3.5:
        step = 5 * magnitude
    elif residual >= 1.5:
        step = 2 * magnitude
    else:
        step = magnitude
    ticks: List[float] = []
    value = (int(lo / step) + (0 if lo % step == 0 else 1)) * step
    while value <= hi + step * 1e-9:
        ticks.append(value)
        value += step
    return ticks


def _tick_label(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text.replace("-", "−")
