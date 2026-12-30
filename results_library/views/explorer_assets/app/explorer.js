/* Explorer: groups, filters, and draws the catalog that catalog.js carries.
 *
 * Plain JS, no dependencies besides the vendored KaTeX, because the page opens
 * from a synced folder over file://. Every decision that needs a rule (which
 * result heads a family, link targets, LaTeX strings, paper checks) is made by
 * the Python build; this file only reads them.
 *
 * Routes live in the hash so the back button and bookmarks work:
 *   #modern                      library overview
 *   #legacy/n/6He                one nucleus
 *   #legacy/f/<family>           one family
 *   #legacy/r/<result id>        one family, with that result in the side panel
 *   #legacy/search/<query>       search one library (q=words&nuc=6He&col=rp&sort=-val)
 *   #papers                      the papers and their checks
 *   #papers/p/<paper>            one paper
 *   #papers/p/<paper>/r/<id>     one paper, with a result in the side panel
 *   #exb                         Extrapolation B catalogue
 *   #exb/n/<nucleus>             Extrapolation B for one nucleus
 *   #exb/n/<nucleus>/<state>     Extrapolation B for one state, every Nmax triplet
 *   #exb/x/<exb key>             Extrapolation B, with that record in the side panel
 */

(function () {
  "use strict";

  var CAT = window.CATALOG;
  if (!CAT) {
    document.getElementById("main").innerHTML =
      '<p class="empty">explorer/catalog.js did not load. Rebuild with <code>python -m results_library.cli explorer --with-papers</code>, and open explorer.html from a local copy of the library folder.</p>';
    return;
  }

  var ROWS = CAT.rows;
  var BY_ID = {};
  ROWS.forEach(function (r) { BY_ID[r.id] = r; });
  function setLabel(r) { return (r && (r.selection_set_label || r.selection_set)) || ""; }
  function setShort(r) { return (r && r.selection_set) || ""; }
  function setNameLabel(rows, name) {
    var row = (rows || []).filter(function (r) { return r.selection_set === name; })[0];
    return row ? setLabel(row) : (name || "");
  }
  function setNameShort(rows, name) {
    var row = (rows || []).filter(function (r) { return r.selection_set === name; })[0];
    return row ? (setShort(row) || name || "") : (name || "");
  }
  var EXB = {};
  (CAT.state_extrapolations || []).forEach(function (s) { EXB[exbKey(s)] = s; });
  var LIBS = ["modern", "legacy"];
  var STATUS_ORDER = ["published", "working", "probing", "superseded"];
  var THEME_KEY = "results-theme";

  var PAPERS = CAT.papers ? CAT.papers.papers : [];
  var ISSUES = CAT.papers ? CAT.papers.issues : [];
  var PAPER_BY_ID = {};
  // Every printed number that names a result, so the side panel can show
  // where a result was published and whether the paper agrees with it.
  var CHECKS_BY_RESULT = {};
  PAPERS.forEach(function (p) {
    PAPER_BY_ID[p.id] = p;
    p.materials.forEach(function (m) {
      m.checks.forEach(function (c) { (CHECKS_BY_RESULT[c.result] = CHECKS_BY_RESULT[c.result] || []).push({ paper: p, material: m, check: c }); });
    });
    p.loose.forEach(function (c) { (CHECKS_BY_RESULT[c.result] = CHECKS_BY_RESULT[c.result] || []).push({ paper: p, material: null, check: c }); });
  });

  var state = { lib: "modern", view: null, search: null, nuc: null, jumpState: null, fam: null, sel: null, exb: null, exbNuc: null, exbState: null, paper: null, pot: null, nview: "scheme", facets: {}, facetFam: null, xaxis: null, zoom: true, sort: { key: "date", dir: -1 }, exbSort: { key: "date", dir: -1 } };

  // ---- helpers ---------------------------------------------------------

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function uniq(list) { var out = []; list.forEach(function (x) { if (x != null && x !== "" && out.indexOf(x) < 0) out.push(x); }); return out; }
  function countBy(list, fn) { var m = {}; list.forEach(function (x) { var k = fn(x); if (k == null) return; m[k] = (m[k] || 0) + 1; }); return m; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function libRows(lib) { return ROWS.filter(function (r) { return r.lineage === lib; }); }
  function libName(lib) {
    if (lib === "legacy") return "Legacy";
    if (lib === "papers") return "Papers";
    if (lib === "exb") return "Extrapolation B";
    return "Modern";
  }
  function nucInfo(n) { return CAT.nuclei[n] || { label: n, order: [9, 999, 999] }; }
  function nucOrder(a, b) {
    var A = nucInfo(a).order, B = nucInfo(b).order;
    return (A[0] - B[0]) || (A[1] - B[1]) || (A[2] - B[2]) || String(a).localeCompare(String(b));
  }
  // The mass number as real markup. The display face has ¹²³ but not ⁴–⁹, so
  // Unicode superscripts would set ¹⁷C in two fonts.
  function nucHtml(n) {
    var c = CAT.nuclei[n] && CAT.nuclei[n].chart, m = c ? [n, c.A, c.symbol] : /^(\d+)([A-Z][a-z]?)$/.exec(String(n));
    return m ? '<span class="nuclide"><sup>' + m[1] + "</sup>" + esc(m[2]) + "</span>" : esc(nucInfo(n).label);
  }
  function units(u) { return u ? String(u).replace(/\^2/g, "²").replace(/\^4/g, "⁴").replace(/\^-1/g, "⁻¹") : ""; }
  // Nmax and ħΩ windows are integers in the catalog; print them as such.
  function num(v) { return v == null ? "" : (Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : String(v)); }
  function win(pair) { return pair && pair[0] != null ? "[" + num(pair[0]) + ", " + num(pair[1]) + "]" : "–"; }
  // Paths in the catalog are library-root relative, and this page sits at the
  // root, so they are used as they are, with each segment escaped.
  function href(path, r) {
    var text = String(path || "");
    if (text.indexOf("@/") === 0) text = r.bundle + text.slice(1);
    return text.split("/").map(encodeURIComponent).join("/");
  }
  function hint(label) { var h = CAT.hints[label]; return h ? '<span class="hint">' + esc(h) + "</span>" : ""; }
  function route(lib, kind, key) { return "#" + lib + (kind ? "/" + kind + "/" + encodeURIComponent(key) : ""); }
  function nucleusStateRoute(lib, nucleus, slug) {
    return route(lib, "n", nucleus) + (slug ? "/" + encodeURIComponent(slug) : "");
  }
  function paperRoute(pid, rid) { return "#papers/p/" + encodeURIComponent(pid) + (rid ? "/r/" + encodeURIComponent(rid) : ""); }
  // Opening a result keeps the reader where they are: on a paper it opens
  // beside the paper, elsewhere it opens beside its family.
  function resultRoute(id) {
    if (state.lib === "papers" && state.paper) return paperRoute(state.paper, id);
    var r = BY_ID[id];
    return route(r ? r.lineage : state.lib, "r", id);
  }
  function exbKey(s) {
    return [s.nucleus, s.state_slug, s.lineage, s.run_stamp].join("/");
  }
  function exbRoute(key) {
    return "#exb/x/" + encodeURIComponent(key);
  }
  function exbCatalogueRoute(nucleus, stateSlug) {
    if (!nucleus) return "#exb";
    var hash = "#exb/n/" + encodeURIComponent(nucleus);
    if (stateSlug) hash += "/" + encodeURIComponent(stateSlug);
    return hash;
  }
  function eInfTex() { return tex("E_{\\infty}", "E\u221e"); }
  function eAbsObs() { return tex("E_{\\mathrm{abs}}", "Eabs") + ' <span class="u">(MeV)</span>'; }
  function paperChip(p) {
    return CAT.papers && PAPER_BY_ID[p.id]
      ? '<a class="pap" href="' + paperRoute(p.id) + '" title="' + esc(p.title) + '">' + esc(p.title) + "</a>"
      : p.href ? '<a class="pap" href="' + href(p.href) + '" title="' + esc(p.title) + '">' + esc(p.title) + "</a>" : '<span class="pap">' + esc(p.title) + "</span>";
  }

  function tex(latex, fallback) {
    var plain = fallback || latex || "";
    if (!latex) return esc(plain);
    return '<span class="tex" data-tex="' + esc(latex) + '">' + esc(plain) + "</span>";
  }
  function typeset(root) {
    if (typeof window.katex === "undefined") return;
    root.querySelectorAll("span.tex[data-tex]").forEach(function (node) {
      try { window.katex.render(node.getAttribute("data-tex"), node, { throwOnError: false }); }
      catch (err) { /* keep the Unicode fallback */ }
    });
  }
  function stateTex(r) { return tex(r.state_latex, r.state_label); }
  function obsTex(r) { return tex(r.observable_latex, r.observable_label); }
  // Values are typeset by KaTeX in the display face with tabular figures
  // (.fig, see DESIGN.md), so the asymmetric errors stack properly.
  function valTex(r) { return '<span class="fig">' + tex(r.value_latex, r.value_label) + "</span>"; }
  var AXES = CAT.axes || { Nmax: { latex: "N_{\\max}", label: "N\u2098\u2090\u2093" }, hOmega: { latex: "\\hbar\\Omega", label: "\u0127\u03a9" } };
  function nmaxTex() { return tex(AXES.Nmax.latex, AXES.Nmax.label); }
  // KaTeX draws \hbar as U+210F, which none of the page faces has, so ħΩ is
  // set as plain text (U+0127 U+03A9) in whatever face surrounds it.
  // .sym keeps it out of uppercase headings, which would turn ħ into Ħ.
  function hwTex() { return '<span class="sym">' + esc(AXES.hOmega.label) + "</span>"; }
  function labelTex(label) { var t = (CAT.label_tex || {})[label]; return t && t.indexOf("\\hbar") < 0 ? tex(t, label) : t ? '<span class="sym">' + esc(label) + "</span>" : esc(label); }
  // Paper tables keep the text as typed; show a typed hyphen before a digit
  // as a true minus sign, as KaTeX does for the stored values.
  function minus(text) { return String(text == null ? "" : text).replace(/(^|[\s(\[\/=])-(?=\.?\d)/g, "$1\u2212"); }

  // ---- geometric marks ---------------------------------------------------
  // Series i: colour --s(i+1), shape i mod 4 (circle, square, triangle,
  // diamond). See DESIGN.md.

  function seriesColor(i) { return "var(--s" + (i % 6 + 1) + ")"; }
  function marker(i, x, y, r, fill, extra) {
    extra = extra || "";
    switch (i % 4) {
      case 1: return '<rect x="' + (x - r * 0.9) + '" y="' + (y - r * 0.9) + '" width="' + (r * 1.8) + '" height="' + (r * 1.8) + '" fill="' + fill + '"' + extra + "/>";
      case 2: return '<path d="M' + x + " " + (y - r * 1.1) + "L" + (x + r * 1.05) + " " + (y + r * 0.8) + "L" + (x - r * 1.05) + " " + (y + r * 0.8) + 'Z" fill="' + fill + '"' + extra + "/>";
      case 3: return '<path d="M' + x + " " + (y - r * 1.2) + "L" + (x + r * 1.2) + " " + y + "L" + x + " " + (y + r * 1.2) + "L" + (x - r * 1.2) + " " + y + 'Z" fill="' + fill + '"' + extra + "/>";
      default: return '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + fill + '"' + extra + "/>";
    }
  }
  function glyph(i) { return '<svg class="glyph" viewBox="0 0 12 12" aria-hidden="true">' + marker(i, 6, 6.4, 4.6, seriesColor(i)) + "</svg>"; }

  // ---- families --------------------------------------------------------

  var FAMILIES = {};
  function families(lib) {
    if (FAMILIES[lib]) return FAMILIES[lib];
    var by = {};
    libRows(lib).forEach(function (r) { (by[r.family] = by[r.family] || []).push(r); });
    var list = Object.keys(by).map(function (key) {
      var rows = by[key];
      var head = rows.filter(function (r) { return r.headline; })[0] || rows[0];
      return {
        key: key, nucleus: head.nucleus, head: head, rows: rows,
        potentials: uniq(rows.map(function (r) { return r.potential; })),
        ensembles: uniq(rows.map(function (r) { return r.ensemble; })).length,
        latest: rows.reduce(function (m, r) { return (r.run_datetime || "") > m ? r.run_datetime : m; }, "")
      };
    });
    list.sort(function (a, b) {
      return nucOrder(a.nucleus, b.nucleus) || String(a.head.state_label).localeCompare(String(b.head.state_label)) || String(a.head.observable_label).localeCompare(String(b.head.observable_label));
    });
    FAMILIES[lib] = list;
    return list;
  }
  function family(lib, key) { return families(lib).filter(function (f) { return f.key === key; })[0]; }

  // ---- small charts ----------------------------------------------------

  function extent(rows) {
    var lo = Infinity, hi = -Infinity;
    rows.forEach(function (r) {
      if (r.median == null) return;
      lo = Math.min(lo, r.median - (r.err_low || 0));
      hi = Math.max(hi, r.median + (r.err_high || 0));
    });
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    if (hi - lo < 1e-12) { var d = Math.abs(lo) * 0.01 || 0.5; lo -= d; hi += d; }
    var pad = (hi - lo) * 0.06;
    return [lo - pad, hi + pad];
  }

  function strip(f) {
    var e = extent(f.rows), W = 200;
    var x = function (v) { return 4 + (v - e[0]) / (e[1] - e[0]) * (W - 8); };
    var s = '<svg class="strip" viewBox="0 0 ' + W + ' 26" preserveAspectRatio="none" aria-hidden="true"><line x1="0" x2="' + W + '" y1="13" y2="13" stroke="var(--hair)" stroke-width="2"/>';
    f.rows.forEach(function (r) {
      if (r.median == null || r === f.head) return;
      s += '<line x1="' + x(r.median - (r.err_low || 0)) + '" x2="' + x(r.median + (r.err_high || 0)) + '" y1="13" y2="13" stroke="var(--muted)" stroke-opacity=".35" stroke-width="6"/>';
    });
    var h = f.head;
    if (h.median != null) {
      s += '<line x1="' + x(h.median - (h.err_low || 0)) + '" x2="' + x(h.median + (h.err_high || 0)) + '" y1="13" y2="13" stroke="var(--acc)" stroke-width="4"/>';
      s += '<rect x="' + (x(h.median) - 2) + '" y="3" width="4" height="20" fill="var(--ink)"/>';
    }
    return s + "</svg>";
  }

  function niceTicks(a, b, n) {
    var span = b - a, step = Math.pow(10, Math.floor(Math.log10(span / n))), err = span / n / step;
    if (err >= 7.5) step *= 10; else if (err >= 3.5) step *= 5; else if (err >= 1.5) step *= 2;
    var ticks = [];
    for (var v = Math.ceil(a / step) * step; v <= b + step * 1e-6; v += step) ticks.push(+v.toFixed(10));
    return { ticks: ticks, step: step };
  }
  // Integer ticks for an integer axis (Nmax). When every value is even, as in
  // a parity-restricted basis, the ticks are even too.
  function intTicks(a, b, n, even) {
    var step = Math.max(1, Math.round(niceTicks(a, b, n).step));
    if (even && step % 2) step = step === 1 ? 2 : step + 1;
    var ticks = [];
    for (var v = Math.ceil(a / step) * step; v <= b; v += step) ticks.push(v);
    return { ticks: ticks, step: step };
  }
  function tickLabel(v, step) { return v.toFixed(Math.min(Math.max(0, -Math.floor(Math.log10(step))), 5)).replace("-", "\u2212"); }
  // "E_abs" as SVG text, with the subscript lowered (KaTeX cannot draw in SVG).
  function svgLabel(text) {
    var m = /^([^_]*)_([A-Za-z0-9]+)(.*)$/.exec(String(text || ""));
    if (!m) return esc(text);
    return esc(m[1]) + '<tspan font-size="8.5" dy="3">' + esc(m[2]) + '</tspan><tspan dy="-3">' + esc(m[3]) + "</tspan>";
  }

  // The rail's Z-N chart. Each nucleus with results links to its page; with
  // `pick` (the search page) it toggles a filter instead and shows how many
  // families match.
  function nucleiMap(lib, pick) {
    var counts = pick ? pick.counts : lib === "exb"
      ? countBy(CAT.state_extrapolations || [], function (r) { return r.nucleus; })
      : countBy(libRows(lib), function (r) { return r.nucleus; });
    var cells = Object.keys(CAT.nuclei).filter(function (n) { return CAT.nuclei[n].chart; });
    if (!cells.length) return "";
    var maxZ = 1, maxN = 1;
    cells.forEach(function (n) { var c = CAT.nuclei[n].chart; maxZ = Math.max(maxZ, c.Z); maxN = Math.max(maxN, c.N); });
    // Labels stay near the rail's text size, so the cells fill the rail with
    // thin gaps.
    var cell = 30, pad = 15, top = 2, gap = 1.5;
    var W = pad + maxN * cell + 6, H = top + maxZ * cell + pad + 4;
    var chartLabel = pick ? "Filter by nucleus" : lib === "exb"
      ? "Chart of the nuclei in the library, proton number Z against neutron number N. Nuclei with Extrapolation B are colored."
      : "Chart of the nuclei in the library, proton number Z against neutron number N";
    var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="' + (pick ? "group" : "img") + '" aria-label="' + chartLabel + '">';
    for (var z = 1; z <= maxZ; z++) s += '<text class="nz-axis" font-size="11" x="' + (pad - 4) + '" y="' + (top + (maxZ - z) * cell + cell / 2 + 4) + '" text-anchor="end">' + z + "</text>";
    for (var n = 1; n <= maxN; n++) s += '<text class="nz-axis" font-size="11" x="' + (pad + (n - 1) * cell + cell / 2) + '" y="' + (top + maxZ * cell + 13) + '" text-anchor="middle">' + n + "</text>";
    cells.forEach(function (name) {
      var c = CAT.nuclei[name].chart, x = pad + (c.N - 1) * cell, y = top + (maxZ - c.Z) * cell;
      var has = !!counts[name], cur = pick ? pick.on.indexOf(name) >= 0 : lib === "exb" ? state.exbNuc === name : state.nuc === name && state.lib === lib;
      var label = esc(name) + ", " + (pick ? plural(counts[name] || 0, "matching family", "matching families") : lib === "exb" ? plural(counts[name], "Extrapolation B result", "Extrapolation B results") : plural(counts[name], "variant", "variants"));
      var href = lib === "exb" ? exbCatalogueRoute(name) : route(lib, "n", name);
      var open = !has ? "" : pick ? '<g role="button" tabindex="0" data-snuc="' + esc(name) + '" aria-pressed="' + cur + '" aria-label="' + label + '">' : '<a href="' + href + '" aria-label="' + label + '">';
      s += open + '<g class="nz-cell' + (has ? " has" : " empty") + (cur ? " cur" : "") + '">';
      s += '<rect x="' + (x + gap) + '" y="' + (y + gap) + '" width="' + (cell - 2 * gap) + '" height="' + (cell - 2 * gap) + '"/>';
      if (has && !cur && !pick) s += '<rect class="flag" x="' + (x + gap) + '" y="' + (y + gap) + '" width="5" height="5"/>';
      s += '<text x="' + (x + cell / 2) + '" y="' + (y + cell * (pick ? 0.5 : 0.69)) + '" text-anchor="middle" font-size="' + (pick ? 12 : 13.5) + '" font-weight="700">';
      s += '<tspan font-size="' + (pick ? 7.5 : 8.5) + '" dy="-4.5">' + c.A + '</tspan><tspan dy="4.5">' + esc(c.symbol) + "</tspan></text>";
      if (pick && has) s += '<text class="cnt" x="' + (x + cell / 2) + '" y="' + (y + cell * 0.9) + '" text-anchor="middle" font-size="10.5">' + counts[name] + "</text>";
      s += "</g>" + (!has ? "" : pick ? "</g>" : "</a>");
    });
    return s + "</svg>";
  }

  // ---- rail ------------------------------------------------------------

  function renderRail() {
    if (state.lib === "papers") return renderPaperRail();
    if (state.lib === "exb") return renderExbRail();
    var fams = families(state.lib), byNuc = {};
    fams.forEach(function (f) { (byNuc[f.nucleus] = byNuc[f.nucleus] || []).push(f); });
    var h = '<div class="eyebrow">Nuclei · Z against N</div><div class="nzmap">' + nucleiMap(state.lib) + "</div>";
    h += '<div class="eyebrow">' + libName(state.lib) + ' families</div><nav class="tree" aria-label="Families">';
    h += '<a href="' + route(state.lib) + '"' + (!state.nuc ? ' aria-current="page"' : "") + ">Overview</a>";
    Object.keys(byNuc).sort(nucOrder).forEach(function (n) {
      var list = byNuc[n], total = list.reduce(function (a, f) { return a + f.rows.length; }, 0);
      h += '<a href="' + route(state.lib, "n", n) + '"' + (state.nuc === n && !state.fam ? ' aria-current="page"' : "") + '><span class="nuc">' + nucHtml(n) + '</span><span class="hint">' + plural(list.length, "family", "families") + '</span><span class="c">' + total + "</span></a>";
      if (state.nuc !== n) return;
      list.forEach(function (f) {
        h += '<a class="fam" href="' + route(state.lib, "f", f.key) + '"' + (state.fam === f.key ? ' aria-current="page"' : "") + "><span>" + obsTex(f.head) + ' <span class="hint">' + stateTex(f.head) + '</span></span><span class="c">' + f.rows.length + "</span></a>";
      });
    });
    $("rail").innerHTML = h + "</nav>";
    typeset($("rail"));
  }

  function renderPaperRail() {
    var h = '<div class="eyebrow">Papers</div><nav class="tree" aria-label="Papers">';
    h += '<a href="#papers"' + (!state.paper ? ' aria-current="page"' : "") + ">All papers</a>";
    PAPERS.forEach(function (p) {
      h += '<a href="' + paperRoute(p.id) + '"' + (state.paper === p.id ? ' aria-current="page"' : "") + '><span class="nuc">' + esc(p.year || "") + '</span><span>' + esc(shortTitle(p.title)) + "</span></a>";
      if (state.paper !== p.id) return;
      p.materials.forEach(function (m) {
        h += '<a class="sub" href="' + paperRoute(p.id) + '" data-scroll="mat-' + esc(m.id) + '"><span>' + esc(m.title) + '</span><span class="c">' + (m.kind === "plot" ? "fig" : "tab") + "</span></a>";
      });
    });
    $("rail").innerHTML = h + "</nav>";
  }
  function shortTitle(t) { t = String(t || ""); return t.length > 64 ? t.slice(0, 62).replace(/\s+\S*$/, "") + "…" : t; }

  // ---- library statistics (page foot) -----------------------------------

  var buildInfo = (window.STORAGE_BUILD || {}).explorer || {};

  function libFooter(lib) {
    var rows = libRows(lib);
    if (!rows.length) return "";
    var c = countBy(rows, function (r) { return r.status; });
    var present = STATUS_ORDER.filter(function (s) { return c[s]; });
    return '<footer class="foot" aria-label="Library statistics">' +
      (buildInfo.counts ? "<span><b>" + esc(buildInfo.counts[lib]) + "</b> results</span>" : "") +
      "<span><b>" + rows.length + "</b> variants</span>" +
      "<span><b>" + families(lib).length + "</b> families</span>" +
      "<span><b>" + uniq(rows.map(function (r) { return r.ensemble; })).length + "</b> trained ensembles</span>" +
      '<span class="statusbar" title="Curation status">' + present.map(function (s) { return '<span class="st-' + s + '" style="width:' + (c[s] / rows.length * 100) + '%"></span>'; }).join("") + "</span>" +
      '<span class="legend">' + present.map(function (s) { return '<span class="inline"><span class="dot st-' + s + '"></span>' + s + " <b>" + c[s] + "</b></span>"; }).join("") + "</span>" +
      '<span class="spacer"></span><span>Built ' + esc(buildInfo.generated || CAT.generated) + "</span></footer>";
  }

  // ---- overview --------------------------------------------------------

  function famRow(f) {
    var h = f.head;
    var picked = state.jumpState && h.state_slug === state.jumpState ? " picked" : "";
    return '<a class="famrow' + picked + '" data-state-slug="' + esc(h.state_slug || "") + '" href="' + route(state.lib, "f", f.key) + '">' +
      '<div><div class="obs">' + nucHtml(f.nucleus) + " " + obsTex(h) + (h.units ? ' <span class="hint">' + esc(units(h.units)) + "</span>" : "") + '</div><div class="meta">' + stateTex(h) + (h.reference_nucleus ? " · vs " + nucHtml(h.reference_nucleus) : "") + "</div></div>" +
      '<div class="chips">' + f.potentials.map(function (p) { return '<span class="tag">' + esc(p) + "</span>"; }).join("") + "</div>" +
      '<div><div class="val">' + valTex(h) + '</div><div class="meta"><span class="dot st-' + h.status + '"></span> ' + esc(setLabel(h)) + " · " + nmaxTex() + " " + win(h.nmax) + "</div></div>" +
      "<div>" + strip(f) + "</div>" +
      '<div class="n">' + plural(f.rows.length, "variant", "variants") + "<br>" + f.ensembles + " ens.</div></a>";
  }

  // ---- results matrix (overview) ----------------------------------------
  // One row per nucleus, one column per observable group (CAT.matrix, set by
  // the build). A cell holds that nucleus's families whose observable the
  // column lists: one value, a small level scheme, or a count and range.

  // Under a potential filter, a family is headed by its best result with that
  // potential (the build marks it), and counts only those results.
  function headOf(f) {
    if (!state.pot) return f.head;
    return f.rows.filter(function (r) { return r.potential === state.pot && r.potential_headline; })[0] || null;
  }
  function shownRows(f) { return state.pot ? f.rows.filter(function (r) { return r.potential === state.pot; }) : f.rows; }
  function statusRank(r) { var i = STATUS_ORDER.indexOf(r.status); return i < 0 ? 9 : i; }
  // Within one state, the family shown first: best headline status, then the
  // plain name before its _selection variants. Filters do not change it.
  function primaryOrder(a, b) { return (statusRank(a.head) - statusRank(b.head)) || String(a.key).localeCompare(String(b.key)); }
  function jpKey(lv) { return lv.J2 * 2 + (lv.parity === "-" ? 1 : 0); }
  function jLabel(lv) { return (lv.J2 % 2 ? lv.J2 + "/2" : String(lv.J2 / 2)); }
  function levelHtml(lv) { return jLabel(lv) + "<sup>" + (lv.parity === "-" ? "−" : "+") + "</sup>" + (lv.n > 1 ? " (" + lv.n + ")" : ""); }
  function levelText(lv) { return jLabel(lv) + (lv.parity === "-" ? "−" : "+") + (lv.n > 1 ? " (" + lv.n + ")" : ""); }
  function stateHtml(r) { return r.level ? levelHtml(r.level) : stateTex(r); }
  // The value as printed (its own rounding), with a true minus sign.
  function printed(r) { var m = /^\s*(-?[\d.]+)/.exec(String(r.value_label || "")); return m ? minus(m[1]) : num(r.median); }
  function statusDot(r) { return '<span class="dot st-' + esc(r.status) + '" title="' + esc(r.status) + '"></span>'; }

  // Energy up, one column per spin and parity, the ground state as the
  // baseline. Only the shape: the values are one click away.
  function miniScheme(heads) {
    var cols = uniq(heads.map(function (r) { return jpKey(r.level); })).sort(function (a, b) { return a - b; });
    var vals = heads.map(function (r) { return r.median; });
    var lo = Math.min(0, Math.min.apply(null, vals)), hi = Math.max.apply(null, vals);
    if (hi - lo < 1e-9) hi = lo + 1;
    // About as wide as a cell, so the labels print near their own size.
    var W = 150, T = 4, B = 44, step = (W - 4) / cols.length, w = step * 0.7;
    var y = function (e) { return B - (e - lo) / (hi - lo) * (B - T); };
    var s = '<svg class="scheme" viewBox="0 0 ' + W + ' 60" aria-hidden="true"><rect class="bg" x="0" y="0" width="' + W + '" height="' + (B + 4) + '"/>';
    s += '<line class="gs" x1="0" x2="' + W + '" y1="' + y(0) + '" y2="' + y(0) + '"/>';
    heads.forEach(function (r) {
      var i = cols.indexOf(jpKey(r.level)), x = 2 + i * step + (step - w) / 2;
      s += '<line class="lv" x1="' + x + '" x2="' + (x + w) + '" y1="' + y(r.median) + '" y2="' + y(r.median) + '"/>';
    });
    cols.forEach(function (c, i) {
      var J2 = Math.floor(c / 2), par = c % 2 ? "−" : "+";
      s += '<text x="' + (2 + i * step + step / 2) + '" y="58" text-anchor="middle">' + jLabel({ J2: J2 }) + '<tspan dy="-4" font-size="8">' + par + "</tspan></text>";
    });
    return s + "</svg>";
  }

  function matrixCell(col, fams, nuc) {
    if (!fams.length) return '<td><span class="mx-none">–</span></td>';
    var byState = {}, keys = [];
    fams.forEach(function (f) { var k = f.head.state_label; if (!byState[k]) { byState[k] = []; keys.push(k); } byState[k].push(f); });
    var prim = keys.map(function (k) { return byState[k].slice().sort(primaryOrder)[0]; });
    var count = fams.reduce(function (a, f) { return a + shownRows(f).length; }, 0);
    var heads = prim.map(headOf);
    var pots = uniq(heads.map(function (r) { return r.potential; }));
    var meta = function (r) {
      return '<span class="m">' + (r ? statusDot(r) : "") + esc(pots.length === 1 ? pots[0] : plural(pots.length, "potential", "potentials")) + " · " + plural(count, "variant", "variants") + "</span>";
    };
    var nucRoute = route(state.lib, "n", nuc);
    // The catch-all column shows its first observable, the others behind it.
    if (col.key === "other" || prim.length === 1) {
      var lead = prim[0];
      if (col.key === "other") {
        lead = fams.slice().sort(function (a, b) { return (col.observables.indexOf(a.head.observable) - col.observables.indexOf(b.head.observable)) || primaryOrder(a, b); })[0];
        pots = uniq([headOf(lead).potential]);
      }
      var r = headOf(lead), more = fams.length - 1;
      count = shownRows(lead).length;
      var o = '<td><a class="mx" href="' + route(state.lib, "f", lead.key) + '" title="' + esc(r.state_label) + '">';
      if (col.key === "other") o += '<span class="l"><span>' + obsTex(r) + ' <span class="hint">' + esc(units(r.units)) + "</span></span></span>";
      o += '<span class="v">' + valTex(r) + "</span>" + meta(r) + "</a>";
      if (more) o += '<a class="mx-more" href="' + nucRoute + '">+' + more + " " + (col.key === "other" ? "more" : more === 1 ? "variant" : "variants") + "</a>";
      return o + "</td>";
    }
    var sorted = heads.slice().sort(function (a, b) { return a.median - b.median; });
    var range = printed(sorted[0]) + " to " + printed(sorted[sorted.length - 1]);
    var st = uniq(heads.map(function (r) { return r.status; }));
    var dot = st.length === 1 ? heads[0] : null;
    var o2 = '<td><a class="mx" href="' + nucRoute + '" title="' + esc(heads.map(function (r) { return (r.level ? levelText(r.level) : r.state_label) + ": " + r.value_label; }).join("\n")) + '">';
    o2 += '<span class="l"><b>' + plural(prim.length, "state", "states") + "</b>";
    if (col.key === "Eexc" && heads.every(function (r) { return r.level && r.median != null; })) {
      o2 += '<span class="hint">' + range + "</span></span>" + miniScheme(heads);
    } else if (prim.length === 2) {
      o2 += "</span>" + heads.map(function (r) { return '<span class="it"><span class="hint">' + stateHtml(r) + "</span>" + valTex(r) + "</span>"; }).join("");
    } else {
      o2 += "</span>" + '<span class="rng">' + range + "</span>";
    }
    return o2 + meta(dot) + "</a></td>";
  }

  // "2 states, 1 transition", or the state itself when there is only one.
  function nucStates(fams) {
    var states = uniq(fams.filter(function (f) { return f.head.subject_kind !== "transition"; }).map(function (f) { return f.head.state_label; }));
    var trans = uniq(fams.filter(function (f) { return f.head.subject_kind === "transition"; }).map(function (f) { return f.head.state_label; }));
    if (states.length + trans.length === 1) return stateTex(fams[0].head);
    return [states.length ? plural(states.length, "state", "states") : "", trans.length ? plural(trans.length, "transition", "transitions") : ""].filter(Boolean).join(", ");
  }

  function matrix(lib) {
    var cols = (CAT.matrix || {})[lib] || [];
    var fams = families(lib).filter(function (f) { return headOf(f); });
    var byNuc = {};
    fams.forEach(function (f) { (byNuc[f.nucleus] = byNuc[f.nucleus] || []).push(f); });
    var colOf = function (f) { for (var i = 0; i < cols.length; i++) if (cols[i].observables.indexOf(f.head.observable) >= 0) return i; return -1; };
    var groups = [];
    cols.forEach(function (c) { var g = groups[groups.length - 1]; if (g && g.name === c.group) g.span++; else groups.push({ name: c.group, span: 1 }); });
    var h = '<div class="tablewrap"><table class="matrix"><colgroup><col class="nuccol">' + cols.map(function () { return "<col>"; }).join("") + "</colgroup><thead>";
    h += '<tr class="grp"><th></th>' + groups.map(function (g) { return '<th colspan="' + g.span + '"><span>' + esc(g.name) + "</span></th>"; }).join("") + "</tr>";
    h += '<tr class="obs"><th scope="col">Nucleus</th>' + cols.map(function (c) { return '<th scope="col">' + (c.latex ? tex(c.latex, c.label) : esc(c.label)) + (c.units ? ' <span class="u">' + esc(units(c.units)) + "</span>" : "") + "</th>"; }).join("") + "</tr></thead><tbody>";
    Object.keys(byNuc).sort(nucOrder).forEach(function (n) {
      var list = byNuc[n], cells = cols.map(function () { return []; });
      list.forEach(function (f) { var i = colOf(f); if (i >= 0) cells[i].push(f); });
      h += '<tr><th scope="row"><a class="nuc" href="' + route(lib, "n", n) + '">' + nucHtml(n) + '</a><span class="hint">' + nucStates(list) + "</span></th>";
      h += cols.map(function (c, i) { return matrixCell(c, cells[i], n); }).join("") + "</tr>";
    });
    return h + "</tbody></table></div>";
  }

  function stateRunTarget(lib, g, head) {
    var fams = g.fams.filter(function (key) {
      var f = family(lib, key);
      return f && f.head.state_slug === head.state_slug;
    });
    if (fams.length === 1) return route(lib, "f", fams[0]);
    return nucleusStateRoute(lib, g.nucleus, head.state_slug);
  }

  // One line per day and nucleus: what was run, and how many families it touched.
  function recentRuns(lib, limit) {
    var by = {}, list = [];
    libRows(lib).forEach(function (r) {
      var day = String(r.run_datetime || "").slice(0, 10), k = day + "|" + r.nucleus;
      if (!by[k]) { by[k] = { day: day, label: r.run_date_label || day, nucleus: r.nucleus, fams: [] }; list.push(by[k]); }
      if (by[k].fams.indexOf(r.family) < 0) by[k].fams.push(r.family);
    });
    list.sort(function (a, b) { return b.day.localeCompare(a.day) || nucOrder(a.nucleus, b.nucleus); });
    var cols = (CAT.matrix || {})[lib] || [];
    var rank = function (r) { for (var i = 0; i < cols.length; i++) { var j = cols[i].observables.indexOf(r.observable); if (j >= 0) return i * 100 + j; } return 9999; };
    return list.slice(0, limit).map(function (g) {
      var heads = g.fams.map(function (key) { return family(lib, key).head; });
      var obs = [], seen = {};
      heads.slice().sort(function (a, b) { return rank(a) - rank(b); }).forEach(function (r) { if (!seen[r.observable]) { seen[r.observable] = 1; obs.push(obsTex(r)); } });
      var states = [], seenS = {};
      heads.forEach(function (r) { if (!seenS[r.state_label]) { seenS[r.state_label] = 1; states.push(r); } });
      states.sort(function (a, b) { return a.level && b.level ? (a.level.J2 - b.level.J2) || (a.level.n - b.level.n) : 0; });
      var target = g.fams.length === 1 ? route(lib, "f", g.fams[0]) : route(lib, "n", g.nucleus);
      var stateBits = states.map(function (r) {
        return '<a class="run-state" data-state-slug="' + esc(r.state_slug || "") + '" href="' + stateRunTarget(lib, g, r) + '" title="' + esc(r.state_label) + '">' + stateHtml(r) + "</a>";
      }).join(", ");
      return '<div class="run"><a class="d" href="' + target + '">' + esc(g.label) + '</a><a class="nuc" href="' + target + '">' + nucHtml(g.nucleus) + '</a><span class="w">' + obs.join(", ") + ' <span class="hint">· ' + stateBits + '</span></span><a class="c" href="' + target + '">' + plural(g.fams.length, "family", "families") + "</a></div>";
    }).join("");
  }

  function renderOverview() {
    var rows = libRows(state.lib);
    var lede = state.lib === "legacy"
      ? "Results from the old TensorFlow cluster scripts, kept apart from the current pipeline."
      : "Results from the current ensemble pipeline.";
    var h = '<div class="stack"><div class="intro"><div class="eyebrow">Library</div><h1 class="caps" style="margin-top:8px">' + libName(state.lib) + ' library</h1><p class="lede">' + lede + "</p></div>";
    if (!rows.length) return ($("main").innerHTML = h + '<p class="empty">No ' + state.lib + " results yet.</p></div>");
    var pots = uniq(rows.map(function (r) { return r.potential; })).sort();
    if (pots.indexOf(state.pot) < 0) state.pot = null;
    h += '<section class="panel"><div class="panel-h"><h2>Most recent runs</h2><span class="hint">One line per day and nucleus.</span></div><div class="runs">' + recentRuns(state.lib, 8) + "</div></section>";
    h += '<section class="panel"><div class="panel-h"><h2>Results at a glance</h2><span class="hint">The headline value of each family. Where a nucleus has several states, the cell shows them together.</span>';
    if (pots.length > 1) {
      h += '<span class="spacer"></span><div class="chips" role="group" aria-label="Potential"><span class="eyebrow">Potential</span>';
      h += '<button type="button" class="chip" data-pot=""' + ' aria-pressed="' + !state.pot + '">All</button>';
      h += pots.map(function (p) { return '<button type="button" class="chip" data-pot="' + esc(p) + '" aria-pressed="' + (state.pot === p) + '">' + esc(p) + "</button>"; }).join("") + "</div>";
    }
    h += "</div>" + matrix(state.lib) + "</section></div>";
    $("main").innerHTML = h + libFooter(state.lib);
  }

  // ---- nucleus ---------------------------------------------------------

  // ---- search --------------------------------------------------------------
  // One library at a time, families as rows. Facets in the rail narrow the
  // list (several values in one facet widen it); counts are what each value
  // would leave. The whole view lives in the hash, so a link reopens it.

  var SEARCH_SORTS = ["nuc", "obs", "val", "pot", "n", "date"];
  function emptySearch() { return { q: "", on: {}, sort: { key: "nuc", dir: 1 } }; }
  function colKey(lib, f) {
    var cols = (CAT.matrix || {})[lib] || [];
    for (var i = 0; i < cols.length; i++) if (cols[i].observables.indexOf(f.head.observable) >= 0) return cols[i].key;
    return null;
  }
  function searchDefs(lib) {
    var fams = families(lib), order = CAT.headline_order;
    var defs = [
      { key: "nuc", label: "Nucleus", get: function (f) { return f.nucleus; }, show: function (v) { return nucHtml(v); } },
      { key: "col", label: "Observable", get: function (f) { return colKey(lib, f); }, show: function (v) { var c = ((CAT.matrix || {})[lib] || []).filter(function (x) { return x.key === v; })[0]; return c ? (c.latex ? tex(c.latex, c.label) : esc(c.label)) : esc(v); } },
      { key: "status", label: "Status", vals: STATUS_ORDER.filter(function (x) { return fams.some(function (f) { return f.head.status === x; }); }), get: function (f) { return f.head.status; } },
      { key: "pot", label: "Potential", get: function (f) { return f.potentials; } },
      { key: "set", label: "Selection set", get: function (f) { return f.head.selection_set; }, show: function (v) { return setNameLabel([].concat.apply([], fams.map(function (f) { return f.rows; })), v); }, mono: true,
        order: function (a, b) { var ia = order.indexOf(a), ib = order.indexOf(b); return ((ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)) || String(a).localeCompare(String(b)); } },
      { key: "year", label: "Last run", get: function (f) { return String(f.latest || "").slice(0, 4) || null; } }
    ];
    if (CAT.with_papers) defs.splice(5, 0, { key: "paper", label: "Paper", vals: ["yes", "no"], get: function (f) { return f.rows.some(function (r) { return r.papers.length; }) ? "yes" : "no"; }, show: function (v) { return v === "yes" ? "Used in a paper" : "Not in a paper yet"; } });
    defs.forEach(function (d) {
      if (d.vals) return;
      var vals = uniq([].concat.apply([], fams.map(function (f) { var v = d.get(f); return Array.isArray(v) ? v : [v]; })));
      if (d.key === "nuc") vals.sort(nucOrder);
      else if (d.key === "col") vals = ((CAT.matrix || {})[lib] || []).map(function (c) { return c.key; }).filter(function (k) { return vals.indexOf(k) >= 0; });
      else vals.sort(d.order || undefined);
      d.vals = vals;
    });
    return defs;
  }
  function hasValue(def, f, value) { var v = def.get(f); return Array.isArray(v) ? v.indexOf(value) >= 0 : v === value; }
  // Text to match: names, labels, states (as typed, 5/2+), potentials,
  // selection sets, tags and notes of every result in the family.
  function haystack(f) {
    if (f.hay) return f.hay;
    var h = f.head, bits = [f.key, f.nucleus, nucInfo(f.nucleus).label, h.observable, h.observable_label, h.state_label, h.reference_nucleus];
    if (h.level) bits.push(levelText(h.level), levelText(h.level).replace(" ", ""));
    bits.push(h.reference_convention);
    f.rows.forEach(function (r) { bits.push(r.potential, r.selection_set, r.selection_set_label, r.title, r.note, r.outcome, r.status); bits.push.apply(bits, r.tags); });
    f.hay = bits.filter(Boolean).join(" \u0001 ").toLowerCase().replace(/[⁺]/g, "+").replace(/[⁻−]/g, "-");
    return f.hay;
  }
  function textMatch(f, q) {
    var terms = String(q || "").toLowerCase().replace(/⁺/g, "+").replace(/[⁻−]/g, "-").split(/\s+/).filter(Boolean);
    var hay = haystack(f);
    return terms.every(function (t) { return hay.indexOf(t) >= 0; });
  }
  function searchPasses(f, defs, skip) {
    var on = state.search.on;
    return textMatch(f, state.search.q) && defs.every(function (d) {
      if (d.key === skip || !on[d.key] || !on[d.key].length) return true;
      return on[d.key].some(function (v) { return hasValue(d, f, v); });
    });
  }
  function searchCount(defs, d, value) { return families(state.lib).filter(function (f) { return searchPasses(f, defs, d.key) && hasValue(d, f, value); }).length; }

  function searchQuery() {
    var q = new URLSearchParams(), S = state.search;
    if (S.q) q.set("q", S.q);
    Object.keys(S.on).forEach(function (k) { S.on[k].forEach(function (v) { q.append(k, v); }); });
    if (S.sort.key !== "nuc" || S.sort.dir !== 1) q.set("sort", (S.sort.dir < 0 ? "-" : "") + S.sort.key);
    return q.toString();
  }
  function searchHash(lib) { var q = searchQuery(); return "#" + lib + "/search" + (q ? "/" + q : ""); }
  function parseSearch(text) {
    var out = emptySearch(), q;
    try { q = new URLSearchParams(text || ""); } catch (err) { return out; }
    q.forEach(function (v, k) {
      if (k === "q") out.q = v;
      else if (k === "sort") { var key = v.replace(/^-/, ""); if (SEARCH_SORTS.indexOf(key) >= 0) out.sort = { key: key, dir: v.charAt(0) === "-" ? -1 : 1 }; }
      else (out.on[k] = out.on[k] || []).push(v);
    });
    return out;
  }
  var lastSearch = {};
  function syncSearchHash() {
    var h = searchHash(state.lib);
    lastSearch[state.lib] = h;
    if (location.hash !== h) history.replaceState(null, "", h);
  }

  function renderSearchRail(defs) {
    var on = state.search.on, counts = {};
    var nucDef = defs.filter(function (d) { return d.key === "nuc"; })[0];
    nucDef.vals.forEach(function (v) { counts[v] = searchCount(defs, nucDef, v); });
    var h = '<div class="eyebrow">Nucleus</div><div class="nzmap pick">' + nucleiMap(state.lib, { counts: counts, on: on.nuc || [] }) + "</div>";
    defs.forEach(function (d) {
      if (d.key === "nuc") return;
      var sel = on[d.key] || [];
      if (d.key === "year") {
        var ns = d.vals.map(function (v) { return searchCount(defs, d, v); }), top = Math.max.apply(null, ns.concat([1]));
        h += '<div class="facet"><div class="eyebrow">' + esc(d.label) + '</div><div class="years" role="group" aria-label="Filter by year of the last run">' + d.vals.map(function (v, i) {
          return '<button type="button" data-sf="year" data-sv="' + esc(v) + '" aria-pressed="' + (sel.indexOf(v) >= 0) + '" aria-label="' + esc(v) + ", " + plural(ns[i], "family", "families") + '"><span class="bar" style="height:' + (ns[i] ? Math.max(4, ns[i] / top * 48) : 2) + 'px"></span><span>' + esc(v) + "</span></button>";
        }).join("") + "</div></div>";
        return;
      }
      var rows = d.vals.map(function (v) {
        var n = searchCount(defs, d, v);
        return '<button type="button" class="frow' + (n ? "" : " zero") + '" data-sf="' + d.key + '" data-sv="' + esc(v) + '" aria-pressed="' + (sel.indexOf(v) >= 0) + '"><span class="box" aria-hidden="true"></span><span class="lbl' + (d.mono ? " mono" : "") + '">' + (d.show ? d.show(v) : d.key === "status" ? '<span class="dot st-' + esc(v) + '"></span> ' + esc(v) : esc(v)) + '</span><span class="c">' + n + "</span></button>";
      });
      if (d.key === "col") {
        // Columns under their group; the group row picks all of them.
        var cols = (CAT.matrix || {})[state.lib] || [], groups = uniq(cols.map(function (c) { return c.group; }));
        rows = [];
        groups.forEach(function (g) {
          var keys = cols.filter(function (c) { return c.group === g && d.vals.indexOf(c.key) >= 0; }).map(function (c) { return c.key; });
          if (!keys.length) return;
          var all = keys.every(function (k) { return sel.indexOf(k) >= 0; });
          var n = families(state.lib).filter(function (f) { return searchPasses(f, defs, "col") && keys.indexOf(colKey(state.lib, f)) >= 0; }).length;
          if (keys.length > 1) rows.push('<button type="button" class="frow grp' + (n ? "" : " zero") + '" data-sgrp="' + esc(keys.join("|")) + '" aria-pressed="' + all + '"><span class="box" aria-hidden="true"></span><span class="lbl">' + esc(g) + '</span><span class="c">' + n + "</span></button>");
          keys.forEach(function (k) {
            var m = searchCount(defs, d, k);
            rows.push('<button type="button" class="frow' + (keys.length > 1 ? " sub" : "") + (m ? "" : " zero") + '" data-sf="col" data-sv="' + esc(k) + '" aria-pressed="' + (sel.indexOf(k) >= 0) + '"><span class="box" aria-hidden="true"></span><span class="lbl">' + d.show(k) + '</span><span class="c">' + m + "</span></button>");
          });
        });
      }
      h += '<div class="facet" role="group" aria-label="' + esc(d.label) + '"><div class="eyebrow">' + esc(d.label) + "</div>" + rows.join("") + "</div>";
    });
    $("rail").innerHTML = h;
    typeset($("rail"));
  }

  function searchRow(f) {
    var h = f.head, last = f.rows.filter(function (r) { return r.run_datetime === f.latest; })[0] || h;
    return '<a class="srow" href="' + route(state.lib, "f", f.key) + '"><span class="nuc">' + nucHtml(f.nucleus) + "</span>" +
      '<span class="o">' + obsTex(h) + (h.reference_nucleus && h.reference_nucleus !== f.nucleus ? ' <span class="hint">vs ' + nucHtml(h.reference_nucleus) + "</span>" : "") + "</span>" +
      '<span class="hint">' + stateHtml(h) + (h.reference_convention ? " · " + esc(h.reference_convention) : "") + "</span>" +
      '<span class="val">' + valTex(h) + (h.units ? ' <span class="hint">' + esc(units(h.units)) + "</span>" : "") + "</span>" +
      '<span class="pot">' + statusDot(h) + esc(f.potentials.join(", ")) + "</span>" +
      '<span class="mono set" title="' + esc(setLabel(h)) + '">' + esc(setLabel(h)) + "</span>" +
      '<span class="n">' + f.rows.length + "</span>" +
      '<span class="d">' + esc(last.run_date_label || "") + "</span></a>";
  }
  function searchSort(list, defs) {
    var S = state.search.sort, cols = ((CAT.matrix || {})[state.lib] || []).map(function (c) { return c.key; });
    var key = {
      nuc: function (a, b) { return nucOrder(a.nucleus, b.nucleus); },
      obs: function (a, b) { return (cols.indexOf(colKey(state.lib, a)) - cols.indexOf(colKey(state.lib, b))) || String(a.head.observable).localeCompare(String(b.head.observable)); },
      val: function (a, b) { return (a.head.median == null ? Infinity : a.head.median) - (b.head.median == null ? Infinity : b.head.median); },
      pot: function (a, b) { return String(a.potentials.join()).localeCompare(String(b.potentials.join())); },
      n: function (a, b) { return a.rows.length - b.rows.length; },
      date: function (a, b) { return String(a.latest).localeCompare(String(b.latest)); }
    }[S.key];
    var base = families(state.lib);
    return list.slice().sort(function (a, b) { return S.dir * key(a, b) || base.indexOf(a) - base.indexOf(b); });
  }
  function searchTh(key, label, right) {
    var S = state.search.sort, on = S.key === key;
    return '<span role="columnheader"' + (right ? ' class="r"' : "") + (on ? ' aria-sort="' + (S.dir > 0 ? "ascending" : "descending") + '"' : "") + '><button type="button" class="sort' + (on ? " on" : "") + '" data-ssort="' + key + '">' + label + ' <span class="arr" aria-hidden="true">' + (on ? (S.dir > 0 ? "↑" : "↓") : "↕") + "</span></button></span>";
  }

  // Redraws everything but the search box, so typing keeps its focus.
  function drawSearch() {
    var defs = searchDefs(state.lib), on = state.search.on;
    renderSearchRail(defs);
    var list = searchSort(families(state.lib).filter(function (f) { return searchPasses(f, defs); }), defs);
    var chips = [];
    defs.forEach(function (d) { (on[d.key] || []).forEach(function (v) { chips.push('<button type="button" class="chip on" data-sx="' + d.key + '" data-sv="' + esc(v) + '" aria-label="Remove filter: ' + esc(d.label + " " + v) + '">' + (d.show ? d.show(v) : esc(v)) + ' <span aria-hidden="true">×</span></button>'); }); });
    var any = chips.length || state.search.q;
    $("sr-sum").innerHTML = '<b>' + plural(list.length, "family", "families") + "</b> " + '<span class="hint">match</span>' + chips.join("") + (any ? '<button type="button" class="chip" data-sclear="1">Clear all</button>' : "") + '<span class="spacer"></span><button type="button" class="chip" data-scopy="1">Copy link to this view</button>';
    var h = '<div class="srow head" role="row">' + searchTh("nuc", "Nucleus") + searchTh("obs", "Observable") + '<span role="columnheader">State</span>' + searchTh("val", "Headline") + searchTh("pot", "Potential") + '<span role="columnheader">Selection set</span>' + searchTh("n", "Variants", true) + searchTh("date", "Last run", true) + "</div>";
    h += list.length ? list.map(searchRow).join("") : '<p class="empty">No family matches. Remove a filter or change the words.</p>';
    $("sr-list").innerHTML = h;
    typeset($("sr-sum")); typeset($("sr-list"));
    syncSearchHash();
  }

  var focusSearch = false;
  function renderSearch() {
    var counts = {};
    LIBS.forEach(function (l) { counts[l] = families(l).length; });
    var h = '<div class="stack"><div class="intro"><div class="eyebrow">Find a family</div><h1 class="caps" style="margin-top:8px">Search</h1></div>';
    h += '<div class="sbar"><label class="sbox"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="7" cy="7" r="5"/><path d="M11 11l4 4"/></svg><span class="sr">Search</span><input id="sq" type="search" autocomplete="off" placeholder="Nucleus, observable, state, potential, tag or note" value="' + esc(state.search.q) + '"></label>';
    h += '<div class="seg big" role="group" aria-label="Library">' + ["legacy", "modern"].map(function (l) { return '<button type="button" data-slib="' + l + '" data-lib-tone="' + l + '" aria-pressed="' + (state.lib === l) + '">' + libName(l) + " " + counts[l] + "</button>"; }).join("") + "</div></div>";
    h += '<div class="ssum" id="sr-sum"></div><section class="panel slist" id="sr-list" role="table" aria-label="Matching families"></section></div>';
    $("main").innerHTML = h;
    drawSearch();
    if (focusSearch) { focusSearch = false; var box = $("sq"); box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
  }
  function goSearch() {
    var lib = state.lib === "papers" ? lastLib : state.lib;
    if (state.view === "search") { $("sq").focus(); return; }
    focusSearch = true;
    location.hash = lastSearch[lib] || "#" + lib + "/search";
  }

  // One entry per state: the families of that state for each observable,
  // the primary first.
  function statesOf(fams) {
    var by = {}, list = [];
    fams.forEach(function (f) {
      var k = f.head.state_label;
      if (!by[k]) { by[k] = { key: k, head: f.head, obs: {}, fams: [] }; list.push(by[k]); }
      by[k].fams.push(f);
      (by[k].obs[f.head.observable] = by[k].obs[f.head.observable] || []).push(f);
    });
    list.forEach(function (st) { Object.keys(st.obs).forEach(function (o) { st.obs[o].sort(primaryOrder); }); });
    return list;
  }
  function excOf(st) { var f = (st.obs.Eexc || [])[0]; return f && f.head.level && f.head.median != null ? f : null; }

  // Excitation energy against the ground state, one column per spin and
  // parity, the uncertainty as a band. Each level links to its family.
  function levelScheme(states) {
    var lv = states.filter(excOf).map(function (st) { return excOf(st); });
    var cols = uniq(lv.map(function (f) { return jpKey(f.head.level); })).sort(function (a, b) { return a - b; });
    var lo = 0, hi = 0;
    lv.forEach(function (f) { var r = f.head; lo = Math.min(lo, r.median - (r.err_low || 0)); hi = Math.max(hi, r.median + (r.err_high || 0)); });
    var span = (hi - lo) || 1; hi += span * 0.05; lo -= span * 0.02;
    var colW = 84, L = 48, T = 30, PH = 420, B = 52, W = L + cols.length * colW + 8, H = T + PH + B;
    var y = function (e) { return T + (hi - e) / (hi - lo) * PH; };
    var s = '<svg class="lscheme" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" overflow="visible" role="img" aria-label="Level scheme: ' + plural(lv.length, "state", "states") + ' by excitation energy">';
    var t = niceTicks(lo, hi, 7);
    s += '<g class="grid">' + t.ticks.map(function (v) { return '<line x1="' + L + '" x2="' + W + '" y1="' + y(v) + '" y2="' + y(v) + '"/>'; }).join("") + "</g>";
    s += '<g class="ax">' + t.ticks.map(function (v) { return '<text x="' + (L - 8) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + tickLabel(v, t.step) + "</text>"; }).join("");
    s += '<text x="' + (L - 8) + '" y="' + (y(0) + 17) + '" text-anchor="end" class="gsl">g.s.</text></g>';
    s += '<line class="axis" x1="' + L + '" x2="' + L + '" y1="' + T + '" y2="' + (T + PH) + '"/><line class="gs" x1="' + L + '" x2="' + W + '" y1="' + y(0) + '" y2="' + y(0) + '"/>';
    cols.forEach(function (c, i) {
      s += '<text class="jp" x="' + (L + i * colW + colW / 2) + '" y="18" text-anchor="middle">' + jLabel({ J2: Math.floor(c / 2) }) + '<tspan dy="-5" font-size="9">' + (c % 2 ? "−" : "+") + "</tspan></text>";
    });
    cols.forEach(function (c, i) {
      var here = lv.filter(function (f) { return jpKey(f.head.level) === c; }).sort(function (a, b) { return a.head.median - b.head.median; });
      var x0 = L + i * colW + 12, w = colW - 24;
      var placed = here.map(function (f) {
        var r = f.head, ym = y(r.median);
        var label = String(printed(r)) + (r.level.n > 1 ? " (" + r.level.n + ")" : "");
        return { f: f, r: r, ym: ym, ly: ym - 6, lx: x0 - 5, tw: Math.max(30, label.length * 6.6) };
      });
      function boxesOverlap(a, b) {
        var aTop = a.ly - 11, aBot = a.ly + 3, bTop = b.ly - 11, bBot = b.ly + 3;
        if (!(aTop < bBot && bTop < aBot)) return false;
        return a.lx < b.lx + b.tw && b.lx < a.lx + a.tw;
      }
      // Close levels: keep the higher label above its bar and drop the lower
      // one under its bar. Dropping the higher label lands it on the neighbour.
      for (var p = 1; p < placed.length; p++) {
        if (placed[p - 1].ly - placed[p].ly < 16 || boxesOverlap(placed[p - 1], placed[p])) {
          placed[p - 1].ly = placed[p - 1].ym + 15;
        }
      }
      for (var q = 0; q < placed.length; q++) {
        for (var u = q + 1; u < placed.length; u++) {
          if (!boxesOverlap(placed[q], placed[u])) continue;
          placed[q].ly = placed[q].ym + 15;
          if (boxesOverlap(placed[q], placed[u])) placed[u].lx = x0 - 5 + 18;
        }
      }
      placed.forEach(function (item) {
        var r = item.r, f = item.f, ym = item.ym, ly = item.ly;
        s += '<a href="' + route(state.lib, "f", f.key) + '" class="lvl"><title>' + esc(levelText(r.level) + ": " + r.value_label + " MeV") + "</title>";
        s += '<rect class="band" x="' + x0 + '" y="' + y(r.median + (r.err_high || 0)) + '" width="' + w + '" height="' + Math.max(1, y(r.median - (r.err_low || 0)) - y(r.median + (r.err_high || 0))) + '"/>';
        s += '<line class="lv" x1="' + (x0 - 5) + '" x2="' + (x0 + w + 5) + '" y1="' + ym + '" y2="' + ym + '"/>';
        s += '<text x="' + item.lx + '" y="' + ly + '">' + printed(r) + (r.level.n > 1 ? ' <tspan class="n">(' + r.level.n + ")</tspan>" : "") + "</text></a>";
      });
    });
    return s + "</svg>";
  }

  // The states of a nucleus as rows, its observables (all but the catch-all
  // column) across; lowest excitation energy first.
  function statesTable(states, lib) {
    var cols = ((CAT.matrix || {})[lib] || []).filter(function (c) { return c.key !== "other" && states.some(function (st) { return c.observables.some(function (o) { return st.obs[o]; }); }); });
    var rows = states.filter(function (st) { return cols.some(function (c) { return c.observables.some(function (o) { return st.obs[o]; }); }); });
    rows.sort(function (a, b) {
      var ea = excOf(a), eb = excOf(b);
      if (ea && eb) return ea.head.median - eb.head.median;
      if (ea || eb) return ea ? -1 : 1;
      var la = a.head.level, lb = b.head.level;
      return la && lb ? (jpKey(la) - jpKey(lb)) || (la.n - lb.n) : String(a.key).localeCompare(String(b.key));
    });
    var oneT = uniq(rows.map(function (st) { return st.head.level ? st.head.level.T2 : null; })).length === 1;
    var h = '<div class="tablewrap"><table class="states"><thead><tr><th scope="col">State</th>';
    h += cols.map(function (c) {
      var f = rows.map(function (st) { for (var i = 0; i < c.observables.length; i++) if (st.obs[c.observables[i]]) return st.obs[c.observables[i]][0]; return null; }).filter(Boolean)[0];
      var ref = f && f.head.reference_nucleus ? (f.head.reference_nucleus === f.nucleus ? "vs g.s." : "vs " + nucHtml(f.head.reference_nucleus)) : "";
      return '<th scope="col">' + (c.latex ? tex(c.latex, c.label) : esc(c.label)) + ' <span class="u">' + [ref, esc(units(c.units))].filter(Boolean).join(", ") + "</span></th>";
    }).join("") + '<th scope="col" class="n">Variants</th></tr></thead><tbody>';
    rows.forEach(function (st) {
      var n = st.fams.reduce(function (a, f) { return a + f.rows.length; }, 0);
      h += '<tr><th scope="row">' + (st.head.level && oneT ? levelHtml(st.head.level) : stateTex(st.head)) + "</th>";
      h += cols.map(function (c) {
        var list = [];
        c.observables.forEach(function (o) { list = list.concat(st.obs[o] || []); });
        if (!list.length) return '<td><span class="mx-none">–</span></td>';
        list.sort(primaryOrder);
        var f = list[0], r = f.head;
        return '<td><a href="' + route(lib, "f", f.key) + '">' + valTex(r) + '<span class="m">' + statusDot(r) + esc(r.potential || "") + "</span></a>" +
          (list.length > 1 ? '<span class="var">+' + plural(list.length - 1, "variant", "variants") + ": " + list.slice(1).map(function (v) { return '<a href="' + route(lib, "f", v.key) + '" title="' + esc(v.head.reference_convention || v.key) + '">' + valTex(v.head) + "</a>"; }).join(", ") + "</span>" : "") + "</td>";
      }).join("");
      h += '<td class="n">' + n + "</td></tr>";
    });
    return h + "</tbody></table></div>";
  }

  function renderNucleus() {
    var fams = families(state.lib).filter(function (f) { return f.nucleus === state.nuc; });
    var label = nucHtml(state.nuc);
    if (!fams.length) {
      return ($("main").innerHTML = '<p class="empty">No ' + state.lib + " results for " + label + '. <a href="' + route(state.lib) + '">Back to the overview</a>.</p>');
    }
    var total = fams.reduce(function (a, f) { return a + f.rows.length; }, 0);
    var states = statesOf(fams);
    var hasScheme = states.filter(excOf).length >= 2;
    var view = hasScheme && state.nview !== "list" && !state.jumpState ? "scheme" : "list";
    var Ts = uniq(states.map(function (st) { return st.head.level ? st.head.level.T2 : null; }));
    var pots = uniq(fams.map(function (f) { return f.head.potential; }));
    var facts = plural(fams.length, "family", "families") + ", " + plural(total, "variant", "variants") + ".";
    if (Ts.length === 1 && states.every(function (st) { return st.head.level; })) facts += " All states have <i>T</i> = " + (Ts[0] % 2 ? Ts[0] + "/2" : Ts[0] / 2) + ".";
    if (pots.length === 1) facts += " " + esc(pots[0]) + ".";
    var h = '<div class="stack"><div class="nuchead"><div><div class="crumbs"><a href="' + route(state.lib) + '">' + libName(state.lib) + "</a><span>/</span><span>" + label + "</span></div>";
    h += "<h1>" + label + '</h1><p class="lede">' + facts + (view === "list" ? " Each row is one state and observable with its headline value. The strip shows where every other variant lands." : "") + "</p></div>";
    if (hasScheme) {
      h += '<div class="seg" role="group" aria-label="View">';
      h += '<button type="button" data-nview="scheme" aria-pressed="' + (view === "scheme") + '">Level scheme</button>';
      h += '<button type="button" data-nview="list" aria-pressed="' + (view === "list") + '">Results</button>';
      h += "</div>";
    }
    h += "</div>";
    if (view === "scheme") {
      h += '<div class="nucgrid"><section class="panel"><div class="panel-h"><h2>Level scheme</h2><span class="hint">Excitation energy, one column per <i>J</i><sup>π</sup>. Bands are the uncertainty.</span></div><div class="panel-b tablewrap">' + levelScheme(states) + "</div></section>";
      h += '<section class="panel"><div class="panel-h"><h2>States</h2><span class="hint">Headline values, lowest excitation energy first.</span></div>' + statesTable(states, state.lib) + "</section></div>";
      var listed = {};
      ((CAT.matrix || {})[state.lib] || []).forEach(function (c) { if (c.key !== "other") c.observables.forEach(function (o) { listed[o] = 1; }); });
      var rest = fams.filter(function (f) { return !listed[f.head.observable]; });
      if (rest.length) h += '<div class="panel fams"><div class="panel-h"><h2>Other families</h2></div>' + rest.map(famRow).join("") + "</div>";
    } else {
      var byState = {}, order = [];
      fams.forEach(function (f) { var k = f.head.state_label; if (!byState[k]) { byState[k] = []; order.push(k); } byState[k].push(f); });
      h += '<div class="panel fams">';
      order.forEach(function (k) {
        var slug = byState[k][0].head.state_slug || "";
        var picked = state.jumpState && slug === state.jumpState ? " picked" : "";
        h += '<div class="statedivider' + picked + '" data-state-slug="' + esc(slug) + '"' + (picked ? ' aria-current="true"' : "") + ">" + stateTex(byState[k][0].head) + "</div>" + byState[k].map(famRow).join("");
      });
      h += "</div>";
    }
    var other = state.lib === "legacy" ? "modern" : "legacy";
    var twins = families(other).filter(function (f) { return f.nucleus === state.nuc; });
    if (twins.length) h += '<p class="hint">' + label + " also has " + plural(twins.length, "family", "families") + ' in the <a href="' + route(other, "n", state.nuc) + '">' + other + " library</a>.</p>";
    $("main").innerHTML = h + "</div>";
  }

  // ---- family ----------------------------------------------------------

  function facetDefs(f) {
    var sets = uniq(f.rows.map(function (r) { return r.selection_set; }));
    var order = CAT.headline_order;
    sets.sort(function (a, b) {
      var ia = order.indexOf(a), ib = order.indexOf(b);
      return ((ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)) || String(a).localeCompare(String(b));
    });
    return [
      { key: "selection_set", label: "Selection set", vals: sets, get: function (r) { return r.selection_set; }, show: function (v) { return setNameShort(f.rows, v); } },
      { key: "nmax_from", label: nmaxTex() + " from", vals: uniq(f.rows.map(function (r) { return r.nmax[0]; })).sort(function (a, b) { return a - b; }), get: function (r) { return r.nmax[0]; }, show: num },
      { key: "potential", label: "Potential", vals: uniq(f.rows.map(function (r) { return r.potential; })), get: function (r) { return r.potential; } },
      { key: "schedule", label: "LR schedule", vals: uniq(f.rows.map(function (r) { return r.lr_schedule_label; })), get: function (r) { return r.lr_schedule_label; } },
      { key: "status", label: "Status", vals: STATUS_ORDER.filter(function (s) { return f.rows.some(function (r) { return r.status === s; }); }), get: function (r) { return r.status; } },
      { key: "tags", label: "Tags", vals: uniq([].concat.apply([], f.rows.map(function (r) { return r.tags; }))).sort(), get: function (r) { return r.tags; } },
      { key: "papers", label: "Used in", vals: uniq([].concat.apply([], f.rows.map(function (r) { return r.papers.map(function (p) { return p.title; }); }))), get: function (r) { return r.papers.map(function (p) { return p.title; }); } }
    ];
  }
  function matches(def, r, value) {
    var v = def.get(r);
    return Array.isArray(v) ? v.indexOf(value) >= 0 : v === value;
  }
  function passes(r, defs, skip) {
    return defs.every(function (def) {
      if (def.key === skip) return true;
      var on = state.facets[def.key];
      if (!on || !on.length) return true;
      // Several chips in one group widen it (any of them); groups narrow.
      return on.some(function (value) { return matches(def, r, value); });
    });
  }

  function scanPlot(f, rows, sets, xmode) {
    var W = 760, H = 310, L = 70, R = 16, T = 16, B = 46;
    var byDate = xmode === "date";
    var pts = rows.filter(function (r) { return r.median != null && (byDate ? r.run_datetime : r.nmax[1] != null); });
    if (!pts.length) return '<p class="hint">Nothing to draw for these filters.</p>';
    var xv = byDate ? function (r) { return Date.parse(r.run_datetime); } : function (r) { return r.nmax[1]; };
    var xs = pts.map(xv), x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs);
    if (byDate) {
      if (x1 - x0 < 1e-9) { x0 -= 864e5 * 15; x1 += 864e5 * 15; }
      var xp = (x1 - x0) * 0.05; x0 -= xp; x1 += xp;
    } else {
      // Nmax is an integer: pad by whole steps so the edges stay on integers.
      x0 -= 1; x1 += 1;
    }
    var e = extent(pts), clipped = 0;
    if (state.zoom && pts.length > 6) {
      var ms = pts.map(function (r) { return r.median; }).sort(function (a, b) { return a - b; });
      var q = function (p) { return ms[Math.round(p * (ms.length - 1))]; };
      var a = q(0.1), b = q(0.9), pad = Math.max((b - a) * 0.6, Math.abs(a) * 0.002, 1e-9);
      if (a - pad > e[0] || b + pad < e[1]) {
        e = [Math.max(e[0], a - pad), Math.min(e[1], b + pad)];
        clipped = pts.filter(function (r) { return r.median < e[0] || r.median > e[1]; }).length;
      }
    }
    var sx = function (v) { return L + (v - x0) / (x1 - x0) * (W - L - R); };
    var sy = function (v) { return Math.max(T - 6, Math.min(H - B + 6, T + (e[1] - v) / (e[1] - e[0]) * (H - T - B))); };
    var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Values against ' + (byDate ? "run date" : "the upper bound of the Nmax window") + '">';
    var yt = niceTicks(e[0], e[1], 5);
    s += '<g class="grid">' + yt.ticks.map(function (v) { return '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + sy(v) + '" y2="' + sy(v) + '"/>'; }).join("") + "</g>";
    s += '<line class="axis" x1="' + L + '" x2="' + L + '" y1="' + T + '" y2="' + (H - B) + '"/><line class="axis" x1="' + L + '" x2="' + (W - R) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"/><g class="ax">';
    s += yt.ticks.map(function (v) { return '<text x="' + (L - 8) + '" y="' + (sy(v) + 4) + '" text-anchor="end">' + tickLabel(v, yt.step) + "</text>"; }).join("");
    if (byDate) {
      var y0 = new Date(x0).getUTCFullYear(), y1 = new Date(x1).getUTCFullYear(), every = y1 - y0 > 1 ? 6 : 3;
      for (var yy = y0; yy <= y1; yy++) for (var mm = 0; mm < 12; mm += every) {
        var t = Date.UTC(yy, mm, 1);
        if (t >= x0 && t <= x1) s += '<text x="' + sx(t) + '" y="' + (H - B + 18) + '" text-anchor="middle">' + new Date(t).toLocaleString("en", { month: "short", timeZone: "UTC" }) + " " + yy + "</text>";
      }
    } else {
      var even = xs.every(function (v) { return v % 2 === 0; });
      var xt = intTicks(x0, x1, 8, even);
      s += xt.ticks.map(function (v) { return '<line x1="' + sx(v) + '" x2="' + sx(v) + '" y1="' + (H - B) + '" y2="' + (H - B + 5) + '" stroke="var(--ink)" stroke-width="2"/><text x="' + sx(v) + '" y="' + (H - B + 19) + '" text-anchor="middle">' + v + "</text>"; }).join("");
    }
    s += "</g>";
    s += '<text class="lab" x="' + ((L + W - R) / 2) + '" y="' + (H - 6) + '" text-anchor="middle">' + (byDate ? "Run date" : 'Upper <tspan font-style="italic">N</tspan><tspan font-size="8.5" dy="3">max</tspan><tspan dy="-3"> of the training window</tspan>') + "</text>";
    s += '<text class="lab" transform="translate(14 ' + ((T + H - B) / 2) + ') rotate(-90)" text-anchor="middle">' + svgLabel(f.head.observable_label + (f.head.units ? " (" + units(f.head.units) + ")" : "")) + "</text>";
    pts.forEach(function (r) {
      var i = sets.indexOf(r.selection_set), off = sets.length > 1 ? (i - (sets.length - 1) / 2) * 6 : 0;
      var x = sx(xv(r)) + off, y = sy(r.median), col = seriesColor(i);
      var top = sy(r.median + (r.err_high || 0)), bottom = sy(r.median - (r.err_low || 0));
      s += '<g class="pt" data-id="' + esc(r.id) + '">';
      if (r.median > e[1] || r.median < e[0]) {
        var up = r.median > e[1], edge = up ? T - 2 : H - B + 2;
        s += '<path d="M' + (x - 5) + " " + (up ? edge + 7 : edge - 7) + "L" + x + " " + edge + "L" + (x + 5) + " " + (up ? edge + 7 : edge - 7) + 'Z" fill="' + col + '"/>';
      } else {
        if (r.headline) s += '<circle class="halo" cx="' + x + '" cy="' + y + '" r="9"/>';
        s += '<line x1="' + x + '" x2="' + x + '" y1="' + top + '" y2="' + bottom + '" stroke="' + col + '" stroke-width="1.6"/>';
        s += marker(i, x, y, r.headline ? 4.6 : 4, col);
      }
      if (state.sel === r.id) s += '<circle cx="' + x + '" cy="' + y + '" r="11" fill="none" stroke="var(--ink)" stroke-width="2"/>';
      s += '<rect x="' + (x - 7) + '" y="' + (Math.min(top, y) - 5) + '" width="14" height="' + (Math.abs(bottom - top) + 10) + '" fill="transparent"/></g>';
    });
    s += "</svg>";
    if (clipped) s += '<p class="hint">' + plural(clipped, "value is", "values are") + ' off the scale and drawn as triangles at the edge. <button type="button" class="chip" data-zoom="off">Show the full range</button></p>';
    else if (!state.zoom) s += '<p class="hint"><button type="button" class="chip" data-zoom="on">Zoom to the bulk of the values</button></p>';
    return s;
  }

  function stateExbList() {
    return (CAT.state_extrapolations || []).filter(function (s) {
      if (state.exbNuc && s.nucleus !== state.exbNuc) return false;
      if (state.exbState && s.state_slug !== state.exbState) return false;
      return true;
    });
  }

  function exbSortTh(key, label) {
    var on = state.exbSort.key === key, dir = on ? state.exbSort.dir : 0;
    return '<th aria-sort="' + (dir > 0 ? "ascending" : dir < 0 ? "descending" : "none") + '"><button type="button" class="sort' + (on ? " on" : "") + '" data-exb-sort="' + esc(key) + '">' + label + '<span class="arr" aria-hidden="true">' + (dir > 0 ? "↑" : dir < 0 ? "↓" : "↕") + "</span></button></th>";
  }

  function exbSortValue(s, key) {
    if (key === "date") return String(s.run_datetime || s.run_stamp || "");
    if (key === "nucleus") return String(s.nucleus || "");
    if (key === "state") return String(s.state_display || s.state_label || s.state_slug || "");
    if (key === "observable") return String(s.energy_column || "Eabs");
    if (key === "potential") return String(s.potential || "");
    if (key === "varmin") return s.variational_energy == null ? Number.NEGATIVE_INFINITY : Number(s.variational_energy);
    if (key === "value") return s.quoted_E_inf == null ? Number.NEGATIVE_INFINITY : Number(s.quoted_E_inf);
    if (key === "nmax") return s.nmax_sort == null ? Number.NEGATIVE_INFINITY : Number(s.nmax_sort);
    if (key === "homega") return s.quoted_hOmega == null ? Number.NEGATIVE_INFINITY : Number(s.quoted_hOmega);
    return "";
  }

  function stateExbTable() {
    var items = stateExbList();
    var key = state.exbSort.key, dir = state.exbSort.dir;
    items.sort(function (a, b) {
      var left = exbSortValue(a, key), right = exbSortValue(b, key);
      if (left < right) return dir > 0 ? -1 : 1;
      if (left > right) return dir > 0 ? 1 : -1;
      return String(a.state_slug || "").localeCompare(String(b.state_slug || ""));
    });
    if (!items.length) {
      return '<div class="panel exb-panel"><div class="panel-h"><h2>Extrapolation B</h2></div><p class="empty">No Extrapolation B records match this selection.</p></div>';
    }
    var o = '<div class="panel exb-panel"><div class="panel-h"><h2>Extrapolation B</h2><span class="hint">' + plural(items.length, "result", "results") + "</span></div><div class=\"tablewrap\"><table class=\"pivot exb\"><thead><tr>" +
      exbSortTh("date", "Date") + exbSortTh("nucleus", "Nucleus") + exbSortTh("state", "State") + exbSortTh("observable", "Observable") + exbSortTh("potential", "Potential") + exbSortTh("varmin", "var. minimum") + exbSortTh("value", "Value") + exbSortTh("nmax", nmaxTex()) + exbSortTh("homega", hwTex()) +
      "</tr></thead><tbody>";
    items.forEach(function (s, i) {
      var recKey = exbKey(s);
      o += '<tr class="exb-row' + (i === 0 ? " exb-first" : "") + (state.exb === recKey ? " sel" : "") + '" data-open-exb="' + esc(recKey) + '" tabindex="0">';
      o += '<td class="num">' + esc(s.run_date_label || "") + "</td>";
      o += "<td>" + nucHtml(s.nucleus) + "</td>";
      o += "<td>" + tex(s.state_display_latex || s.state_latex, s.state_display || s.state_label) + "</td>";
      o += "<td>" + eAbsObs() + "</td>";
      o += "<td>" + esc(s.potential || "unspecified") + "</td>";
      o += '<td class="num">' + esc(s.variational_label || "") + "</td>";
      o += '<td class="num">' + esc(s.value_label || "") + "</td>";
      o += '<td class="num">' + esc(s.nmax_range || "") + "</td>";
      o += '<td class="num">' + esc(s.quoted_hOmega != null ? num(s.quoted_hOmega) : "") + "</td>";
      o += "</tr>";
    });
    return o + "</tbody></table></div></div>";
  }

  var EXB_NMAX_COLORS = ["#1f4fa0", "#d52b1e", "#c99400", "#1f6f62", "#5f86d1", "#8a847a"];

  function exbJpKey(s) {
    if (s.J2 == null || (s.parity !== "+" && s.parity !== "-")) return null;
    return Number(s.J2) * 2 + (s.parity === "-" ? 1 : 0);
  }

  function exbNmaxColors(items) {
    var keys = uniq(items.map(function (s) { return s.nmax_range || ""; }).filter(Boolean)).sort();
    var colors = {};
    keys.forEach(function (key, i) { colors[key] = EXB_NMAX_COLORS[i % EXB_NMAX_COLORS.length]; });
    return { keys: keys, colors: colors };
  }

  function exbLevelScheme(items) {
    var lv = items.filter(function (s) { return exbJpKey(s) != null && (s.quoted_E_inf != null || s.variational_energy != null); });
    if (!lv.length) return "";
    var cols = uniq(lv.map(exbJpKey)).sort(function (a, b) { return a - b; });
    var lo = Infinity, hi = -Infinity;
    lv.forEach(function (s) {
      var err = s.uncertainty || 0;
      if (s.quoted_E_inf != null) { lo = Math.min(lo, s.quoted_E_inf - err); hi = Math.max(hi, s.quoted_E_inf + err); }
      if (s.variational_energy != null) { lo = Math.min(lo, s.variational_energy); hi = Math.max(hi, s.variational_energy); }
    });
    var span = (hi - lo) || 0.05; hi += span * 0.08; lo -= span * 0.08;
    var slots = 1;
    cols.forEach(function (c) {
      var here = lv.filter(function (row) { return exbJpKey(row) === c; });
      var byState = {};
      here.forEach(function (row) { byState[row.state_slug] = (byState[row.state_slug] || 0) + 1; });
      Object.keys(byState).forEach(function (slug) { slots = Math.max(slots, byState[slug]); });
    });
    var colW = Math.max(92, 24 + slots * 52), L = 56, T = 28, PH = 360, B = 28, W = L + cols.length * colW + 10, H = T + PH + B;
    var y = function (e) { return T + (hi - e) / (hi - lo) * PH; };
    var palette = exbNmaxColors(lv);
    var s = '<svg class="lscheme exb-scheme" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H + '" overflow="visible" role="img" aria-label="Extrapolation B scheme: absolute energy, one column per spin and parity">';
    var t = niceTicks(lo, hi, 6);
    s += '<g class="grid">' + t.ticks.map(function (v) { return '<line x1="' + L + '" x2="' + W + '" y1="' + y(v) + '" y2="' + y(v) + '"/>'; }).join("") + "</g>";
    s += '<g class="ax">' + t.ticks.map(function (v) { return '<text x="' + (L - 8) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + tickLabel(v, t.step) + "</text>"; }).join("") + "</g>";
    s += '<line class="axis" x1="' + L + '" x2="' + L + '" y1="' + T + '" y2="' + (T + PH) + '"/>';
    cols.forEach(function (c, i) {
      s += '<text class="jp" x="' + (L + i * colW + colW / 2) + '" y="18" text-anchor="middle">' + jLabel({ J2: Math.floor(c / 2) }) + '<tspan dy="-5" font-size="9">' + (c % 2 ? "−" : "+") + "</tspan></text>";
      var here = lv.filter(function (row) { return exbJpKey(row) === c; });
      var byState = {}, stateOrder = [];
      here.forEach(function (row) {
        var slug = row.state_slug || "";
        if (!byState[slug]) { byState[slug] = []; stateOrder.push(slug); }
        byState[slug].push(row);
      });
      var placed = [];
      stateOrder.forEach(function (slug) {
        var group = byState[slug].sort(function (a, b) { return String(a.nmax_range || "").localeCompare(String(b.nmax_range || "")); });
        var slot = (colW - 20) / Math.max(group.length, 1);
        group.forEach(function (row, offset) {
          var x0 = L + i * colW + 12 + offset * slot, w = Math.max(22, slot - 8);
          var col = palette.keys.length > 1 ? (palette.colors[row.nmax_range] || "#1f6f62") : "#1f6f62";
          var recKey = exbKey(row);
          var printed = row.quoted_E_inf == null ? "" : Number(row.quoted_E_inf).toFixed(3);
          var title = (row.state_display || row.state_label || "") + ": var. min " + (row.variational_label || "n/a") + ", E∞ " + (row.value_label || "n/a") + " MeV, Nmax " + (row.nmax_range || "");
          var x1 = x0 - 4, x2 = x0 + w + 4, cx = (x1 + x2) / 2;
          s += '<a href="' + exbRoute(recKey) + '" class="lvl"><title>' + esc(title) + "</title>";
          if (row.variational_energy != null) {
            var yv = y(row.variational_energy);
            s += '<line class="varmin" x1="' + x1 + '" x2="' + x2 + '" y1="' + yv + '" y2="' + yv + '"/>';
          }
          if (row.quoted_E_inf != null) {
            var ye = y(row.quoted_E_inf);
            if (row.uncertainty) {
              var yHi = y(row.quoted_E_inf + row.uncertainty), yLo = y(row.quoted_E_inf - row.uncertainty);
              s += '<rect class="band" x="' + x0 + '" y="' + Math.min(yHi, yLo) + '" width="' + w + '" height="' + Math.max(1, Math.abs(yLo - yHi)) + '" style="fill:' + col + '"/>';
            }
            s += '<line class="einf" x1="' + x1 + '" x2="' + x2 + '" y1="' + ye + '" y2="' + ye + '" style="stroke:' + col + '"/>';
            var ly = ye - 6, tw = printed.length * 6.4;
            placed.forEach(function (p) {
              if (Math.abs(p.ly - ly) < 12 && cx - tw / 2 < p.x0 + p.tw && p.x0 < cx + tw / 2) ly = ye + 14;
            });
            placed.push({ ly: ly, x0: cx - tw / 2, tw: tw });
            s += '<text x="' + cx + '" y="' + ly + '" text-anchor="middle">' + esc(printed) + (row.index > 1 ? ' <tspan class="n">(' + row.index + ")</tspan>" : "") + "</text>";
          }
          s += "</a>";
        });
      });
    });
    var legend = "";
    if (palette.keys.length > 1) {
      legend = '<p class="exb-legend">' + palette.keys.map(function (key) {
        return '<span><i style="background:' + palette.colors[key] + '"></i>' + esc(key) + "</span>";
      }).join("") + "</p>";
    }
    return legend + s + "</svg>";
  }

  function exbSchemePanels(items) {
    var groups = {}, order = [];
    items.forEach(function (s) {
      var key = (s.nucleus || "") + "\t" + (s.potential || "unspecified");
      if (!groups[key]) { groups[key] = []; order.push(key); }
      groups[key].push(s);
    });
    order.sort(function (a, b) {
      var A = a.split("\t"), B = b.split("\t");
      return nucOrder(A[0], B[0]) || String(A[1]).localeCompare(String(B[1]));
    });
    return order.map(function (key) {
      var rows = groups[key], nucleus = rows[0].nucleus, potential = rows[0].potential || "unspecified";
      return '<section class="panel exb-scheme-panel"><div class="panel-h"><h2>' + nucHtml(nucleus) + " · " + esc(potential) + '</h2><span class="hint">Absolute energy, one column per <i>J</i><sup>π</sup>. The thinner solid tick is the variational minimum. The thicker tick is ' + eInfTex() + "; the band is the calculated uncertainty.</span></div><div class=\"panel-b exb-scheme-wrap\">" + exbLevelScheme(rows) + "</div></section>";
    }).join("");
  }

  function renderExbRail() {
    var items = (CAT.state_extrapolations || []).slice();
    var byNuc = {};
    items.forEach(function (s) { (byNuc[s.nucleus] = byNuc[s.nucleus] || []).push(s); });
    var allCurrent = !state.exb && !state.exbNuc;
    var h = '<div class="eyebrow">Nuclei · Z against N</div><div class="nzmap">' + nucleiMap("exb") + "</div>";
    h += '<div class="eyebrow">Extrapolation B</div><nav class="tree" aria-label="Extrapolation B">';
    h += '<a href="' + exbCatalogueRoute() + '"' + (allCurrent ? ' aria-current="page"' : "") + ">All results</a>";
    Object.keys(byNuc).sort(nucOrder).forEach(function (n) {
      var nucCurrent = !state.exb && state.exbNuc === n && !state.exbState;
      h += '<a href="' + exbCatalogueRoute(n) + '"' + (nucCurrent ? ' aria-current="page"' : "") + '><span class="nuc">' + nucHtml(n) + '</span><span class="c">' + byNuc[n].length + "</span></a>";
      if (state.exbNuc !== n) return;
      var byState = {}, order = [];
      byNuc[n].forEach(function (s) {
        var slug = s.state_slug || "";
        if (!byState[slug]) { byState[slug] = []; order.push(slug); }
        byState[slug].push(s);
      });
      order.forEach(function (slug) {
        var rows = byState[slug];
        var stateCurrent = !state.exb && state.exbNuc === n && state.exbState === slug;
        h += '<a class="fam" href="' + exbCatalogueRoute(n, slug) + '"' + (stateCurrent ? ' aria-current="page"' : "") + '><span>' + tex(rows[0].state_display_latex || rows[0].state_latex, rows[0].state_display || rows[0].state_label || slug) + '</span><span class="c">' + rows.length + "</span></a>";
      });
    });
    $("rail").innerHTML = h + "</nav>";
    typeset($("rail"));
  }

  function renderExb() {
    var h = '<div class="stack"><div class="intro"><div class="crumbs"><span>Extrapolation B</span></div>';
    h += '<h1 class="caps" style="margin-top:8px">Extrapolation B</h1>';
    h += '<p class="lede">One ' + eInfTex() + " value per state. Each potential has its own scheme.</p></div>";
    h += exbSchemePanels(stateExbList());
    h += stateExbTable() + "</div>";
    $("main").innerHTML = h;
  }

  function renderFamily() {
    var f = family(state.lib, state.fam);
    if (!f) return ($("main").innerHTML = '<p class="empty">That family is not in the ' + state.lib + ' library. <a href="' + route(state.lib) + '">Back to the overview</a>.</p>');
    if (state.facetFam !== f.key) { state.facets = {}; state.facetFam = f.key; state.xaxis = null; state.sort = { key: "date", dir: -1 }; }
    var defs = facetDefs(f), sets = defs[0].vals;
    var rows = f.rows.filter(function (r) { return passes(r, defs); });
    var xmode = state.xaxis || (uniq(f.rows.map(function (r) { return r.nmax[1]; })).length > 1 ? "nmax" : "date");
    var h = f.head, label = nucHtml(f.nucleus);

    var o = '<div class="stack"><div><div class="crumbs"><a href="' + route(state.lib) + '">' + libName(state.lib) + '</a><span>/</span><a href="' + route(state.lib, "n", f.nucleus) + '">' + label + "</a><span>/</span><span>" + obsTex(h) + "</span></div>";
    o += "<h1>" + label + " " + (state.jumpState && h.state_slug === state.jumpState ? '<span class="picked">' + stateTex(h) + "</span>" : stateTex(h)) + " " + obsTex(h) + "</h1></div>";

    o += '<div class="panel"><div class="headline"><div class="bar"></div><div class="body-h"><div class="eyebrow">Headline value</div><div class="bigval" style="margin-top:10px">' + valTex(h) + "<small>" + esc(units(h.units)) + '</small></div><p class="rule" style="margin-top:10px"><span class="dot st-' + h.status + '"></span> ' + esc(h.status) + " · " + esc(setLabel(h)) + " · " + nmaxTex() + " " + win(h.nmax) + (h.potential ? " · " + esc(h.potential) : "") + " · " + esc(h.run_date_label) + '</p></div><div class="act"><a class="btn primary" href="' + route(state.lib, "r", h.id) + '">Open</a></div></div>';
    o += '<div class="panel-b" style="border-top:1px solid var(--hair)"><p class="rule">' + (h.pinned ? "Pinned with <code>headline = true</code> in annotations.toml." : "Picked by rule: published first, then the selection set in this order: " + CAT.headline_order.map(esc).join(" › ") + ", then the newest run. Add <code>headline = true</code> to a result in annotations.toml to pin a different one.") + "</p></div></div>";

    o += '<div class="panel"><div class="panel-h"><h2>Scan</h2><div class="chips"><button type="button" class="chip" data-x="nmax" aria-pressed="' + (xmode === "nmax") + '">by ' + nmaxTex() + ' window</button><button type="button" class="chip" data-x="date" aria-pressed="' + (xmode === "date") + '">by run date</button></div><span class="hint">Colour and shape are the selection set; the yellow disc marks the headline. Bars are the asymmetric uncertainty. Click a point to open it.</span></div><div class="panel-b plot">' + scanPlot(f, rows, sets, xmode) + "</div></div>";

    var groups = defs.filter(function (d) { return d.vals.length > 1 || (d.key === "papers" && d.vals.length); });
    if (groups.length) {
      o += '<div class="panel"><div class="panel-h"><h2>Filter</h2><span class="hint">' + rows.length + " of " + f.rows.length + ' variants</span><span class="spacer"></span><button type="button" class="btn" data-reset="1">Clear filters</button></div><div class="panel-b stack" style="gap:10px">';
      groups.forEach(function (def) {
        var on = state.facets[def.key] || [];
        o += '<div class="facetgrp"><span>' + def.label + '</span><div class="chips">' + def.vals.map(function (v, i) {
          var n = f.rows.filter(function (r) { return passes(r, defs, def.key) && matches(def, r, v); }).length;
          var sw = def.key === "selection_set" ? glyph(i) : def.key === "status" ? '<span class="dot st-' + v + '"></span>' : "";
          var tip = def.key === "selection_set" ? ' title="' + esc(setNameLabel(f.rows, v)) + '"' : "";
          return '<button type="button" class="chip" data-facet="' + def.key + '" data-index="' + i + '" aria-pressed="' + (on.indexOf(v) >= 0) + '"' + tip + ">" + sw + esc(def.show ? def.show(v) : v) + ' <span class="c">' + n + "</span></button>";
        }).join("") + "</div></div>";
      });
      o += "</div></div>";
    }

    var byEns = {}, ensOrder = [];
    rows.forEach(function (r) { if (!byEns[r.ensemble]) { byEns[r.ensemble] = []; ensOrder.push(r.ensemble); } byEns[r.ensemble].push(r); });
    var ens = sortEnsembles(ensOrder.map(function (k) { return byEns[k]; }));
    var shown = sets.filter(function (s) { return rows.some(function (r) { return r.selection_set === s; }); });
    var showPot = f.potentials.length > 1;
    var showLr = uniq(f.rows.map(function (r) { return r.lr_schedule_label; })).length > 1;
    o += '<div class="panel"><div class="panel-h"><h2>Ensembles</h2><span class="hint">One row per trained ensemble, one column per selection set: ' + rows.length + " variants in " + ens.length + ' rows. The value underlined in yellow is the family headline. Click a column heading to sort.</span></div><div class="tablewrap"><table class="pivot"><thead><tr>' + sortTh("date", "Run") + sortTh("nmax", nmaxTex()) + sortTh("homega", hwTex() + " filter") + (showPot ? "<th>Potential</th>" : "") + (showLr ? "<th>LR schedule</th>" : "");
    o += shown.map(function (s) { return sortTh("set:" + s, glyph(sets.indexOf(s)) + esc(setNameShort(rows, s)), setNameLabel(rows, s)); }).join("") + "<th>Used in</th></tr></thead><tbody>";
    ens.forEach(function (g) {
      var r0 = g[0], used = [];
      g.forEach(function (r) { r.papers.forEach(function (p) { if (!used.some(function (u) { return u.id === p.id; })) used.push(p); }); });
      o += '<tr><td class="num">' + esc(r0.run_date_label) + '</td><td class="num">' + win(r0.nmax) + '</td><td class="num">' + win(r0.homega) + "</td>" + (showPot ? "<td>" + esc(r0.potential) + "</td>" : "") + (showLr ? '<td title="' + esc(r0.lr_schedule_detail || "") + '">' + esc(r0.lr_schedule_label || "–") + "</td>" : "");
      shown.forEach(function (s) {
        var cell = g.filter(function (r) { return r.selection_set === s; });
        o += "<td>" + (cell.length ? cell.map(function (r) {
          return '<button type="button" class="cell' + (r.headline ? " head" : "") + (state.sel === r.id ? " sel" : "") + '" data-open="' + esc(r.id) + '" title="' + esc(r.status) + '"><span class="dot st-' + r.status + '"></span>' + valTex(r) + "</button>";
        }).join("<br>") : '<span class="hint">–</span>') + "</td>";
      });
      o += '<td><span class="chips">' + used.map(paperChip).join("") + "</span></td></tr>";
    });
    o += "</tbody></table></div></div>";

    var figs = CAT.figures.filter(function (fig) { return f.rows.some(function (r) { return fig.results.indexOf(r.id) >= 0; }); });
    if (figs.length) o += '<div class="panel"><div class="panel-h"><h2>Comparison figures</h2></div><div class="panel-b thumbs wide">' + figs.map(figureCard).join("") + "</div></div>";

    var other = state.lib === "legacy" ? "modern" : "legacy", twin = family(other, f.key);
    if (twin) o += '<div class="panel"><div class="panel-b"><b>Also computed with ' + other + ' code.</b> <span class="hint">' + plural(twin.rows.length, "variant", "variants") + ", headline " + valTex(twin.head) + '.</span> <a class="btn" href="' + route(other, "f", f.key) + '">Open in ' + other + "</a></div></div>";

    $("main").innerHTML = o + "</div>";
  }

  // Ensemble rows sort like the classic tables: newest run first by default;
  // a heading click sorts ascending, a second click descending. Nmax and ħΩ
  // sort by the upper bound of the window, then the lower one; a selection-set
  // column sorts by its value. Blanks go last, and ties fall back to the run
  // date (newest first), then Nmax, then ħΩ.
  function ensKey(g, key) {
    var r0 = g[0];
    if (key === "date") return [r0.run_datetime || null];
    if (key === "nmax") return [r0.nmax[1], r0.nmax[0]];
    if (key === "homega") return [r0.homega[1], r0.homega[0]];
    var hit = g.filter(function (r) { return r.selection_set === key.slice(4); })[0];
    return [hit ? hit.median : null];
  }
  function compareKeys(a, b, dir) {
    for (var i = 0; i < a.length; i++) {
      var x = a[i], y = b[i];
      if (x === y) continue;
      if (x == null || x === "") return 1;
      if (y == null || y === "") return -1;
      return (x < y ? -1 : 1) * dir;
    }
    return 0;
  }
  function sortEnsembles(ens) {
    var key = state.sort.key, dir = state.sort.dir;
    var rest = [["date", -1], ["nmax", 1], ["homega", 1]].filter(function (k) { return k[0] !== key; });
    return ens.slice().sort(function (a, b) {
      var c = compareKeys(ensKey(a, key), ensKey(b, key), dir);
      for (var i = 0; !c && i < rest.length; i++) c = compareKeys(ensKey(a, rest[i][0]), ensKey(b, rest[i][0]), rest[i][1]);
      return c;
    });
  }
  function sortTh(key, label, title) {
    var on = state.sort.key === key, dir = on ? state.sort.dir : 0;
    return '<th aria-sort="' + (dir > 0 ? "ascending" : dir < 0 ? "descending" : "none") + '"' + (title ? ' title="' + esc(title) + '"' : "") + '"><button type="button" class="sort' + (on ? " on" : "") + '" data-sort="' + esc(key) + '"' + (title ? ' title="' + esc(title) + '"' : "") + ">" + label + '<span class="arr" aria-hidden="true">' + (dir > 0 ? "↑" : dir < 0 ? "↓" : "↕") + "</span></button></th>";
  }

  function figureCard(fig) {
    return '<a class="thumb" href="' + href(fig.href) + '">' + (fig.image ? '<img src="' + href(fig.href) + '" alt="" loading="lazy">' : "") + "<span><b>" + esc(fig.title) + "</b>" + (fig.caption ? " · " + esc(fig.caption) : "") + "</span></a>";
  }

  // ---- papers ------------------------------------------------------------

  function tallyOf(p) {
    var t = { checks: 0, ok: 0, bad: 0, derived: 0 };
    p.materials.forEach(function (m) {
      m.checks.forEach(function (c) {
        t.checks++;
        if (c.state === "ok") t.ok++;
        else if (c.state === "mismatch" || c.state === "nocell" || c.state === "missing") t.bad++;
        else if (c.state === "derived") t.derived++;
      });
    });
    t.bad += p.loose.filter(function (c) { return c.state === "missing"; }).length;
    t.issues = ISSUES.filter(function (i) { return i.paper === p.id; }).length;
    return t;
  }
  function authors(text) {
    // BibTeX "Last, First and Last, First": shown as "First Last, First Last".
    return String(text || "").split(/\s+and\s+/).map(function (a) {
      var parts = a.split(",");
      return (parts.length === 2 ? parts[1].trim() + " " + parts[0].trim() : a.trim()).replace(/[{}]/g, "");
    }).filter(Boolean).join(", ");
  }
  function issueList(list) {
    if (!list.length) return '<div class="panel-b"><span class="clean">papers.json, the tables and the linked results agree. No problems found.</span></div>';
    return '<ul class="issues">' + list.map(function (i) { return '<li><span class="sev sev-' + esc(i.severity) + '">' + esc(i.severity) + "</span><span>" + esc(i.message) + "</span></li>"; }).join("") + "</ul>";
  }

  function renderPapers() {
    var h = '<div class="stack"><div><div class="eyebrow">Paper storage</div><h1 class="caps" style="margin-top:8px">Papers</h1><p class="lede">Published articles and the stored results behind their numbers. Each printed number that names a result is compared with the stored median, so a wrong link or a changed result shows up here.</p></div>';
    if (!CAT.papers) {
      $("main").innerHTML = h + '<div class="panel"><div class="panel-b"><p>This explorer was built without papers. Rebuild it with</p><pre class="source">python -m results_library.cli explorer --with-papers --bibliography path/to/my_publications.bib</pre><p class="hint">That rewrites only explorer.html and explorer/; the catalog, the classic site and paper-site/ stay as they are.</p></div></div></div>';
      return;
    }
    h += '<div class="panel"><div class="panel-h"><h2>Checks</h2><span class="hint">From the paper build: citations, files, and linked numbers.</span></div>' + issueList(ISSUES) + "</div>";
    h += '<div class="panel"><div class="panel-h"><h2>Articles</h2></div><div>';
    if (!PAPERS.length) h += '<p class="empty">No papers are listed in papers.json.</p>';
    PAPERS.forEach(function (p) {
      var t = tallyOf(p);
      var month = p.year_label && p.year_label !== p.year ? p.year_label.replace(p.year, "").trim() : "";
      h += '<a class="paperrow" href="' + paperRoute(p.id) + '"><div class="yr">' + esc(p.year || "–") + (month ? "<small>" + esc(month) + "</small>" : "") + "</div>";
      h += '<div><div class="t">' + esc(p.title) + '</div><div class="who">' + esc(authors(p.authors)) + (p.journal ? ' · <i>' + esc(p.journal) + "</i>" : "") + "</div>";
      h += '<div class="chips">' + p.nuclei.map(function (n) { return '<span class="tag">' + nucHtml(n) + "</span>"; }).join("") + p.potentials.map(function (n) { return '<span class="tag">' + esc(n) + "</span>"; }).join("") + (noteCount(p) ? '<span class="tag notes">' + noteCount(p) + " storage note" + (noteCount(p) > 1 ? "s" : "") + "</span>" : "") + "</div></div>";
      h += '<div class="tally"><span><b>' + p.materials.length + "</b><i>materials</i></span><span><b>" + p.results.length + "</b><i>results</i></span><span><b>" + t.ok + "</b><i>agree</i></span>" + '<span class="' + (t.bad ? "bad" : "") + '"><b>' + t.bad + "</b><i>problems</i></span></div></a>";
    });
    h += "</div></div></div>";
    var mats = PAPERS.reduce(function (a, p) { return a + p.materials.length; }, 0);
    var links = PAPERS.reduce(function (a, p) { return a + p.results.length; }, 0);
    h += '<footer class="foot"><span><b>' + PAPERS.length + "</b> papers</span><span><b>" + mats + "</b> tables and figures</span><span><b>" + links + '</b> linked results</span><span class="spacer"></span><span>Built ' + esc(buildInfo.generated || CAT.generated) + "</span></footer>";
    $("main").innerHTML = h;
  }

  function checkState(m, result, row) {
    var hit = m.checks.filter(function (c) { return c.result === result && c.row === row; })[0] || m.checks.filter(function (c) { return c.result === result; })[0];
    return hit ? hit.state : "linked";
  }

  // Storage notes are the curator's remarks (an inconsistency, a misprint), not text printed in the paper.
  function storageNotes(notes) {
    if (!notes || !notes.length) return "";
    return '<div class="snotes"><div class="eyebrow">Storage note' + (notes.length > 1 ? "s" : "") + "</div>" + notes.map(function (n) { return '<p class="note">' + esc(n) + "</p>"; }).join("") + "</div>";
  }
  function noteCount(p) {
    return (p.notes || []).length + p.materials.reduce(function (a, m) { return a + (m.notes || []).length; }, 0);
  }

  function materialPanel(p, m) {
    var o = '<section class="panel material" id="mat-' + esc(m.id) + '"><div class="panel-h"><h2>' + esc(m.title) + '</h2><span class="kind">' + (m.kind === "plot" ? "figure" : "table") + '</span><span class="spacer"></span><div class="btnrow">';
    if (m.pdf_page && p.pdf) o += '<a class="btn" href="' + href(p.pdf) + "#page=" + m.pdf_page + '">PDF p. ' + m.pdf_page + "</a>";
    if (m.file) o += '<a class="btn" href="' + href(m.file) + '">Source file</a>';
    if (m.latex) o += '<button type="button" class="btn" data-copy-mat="' + esc(p.id) + "|" + esc(m.id) + '">Copy LaTeX</button>';
    o += "</div></div>";
    if (m.image) o += '<div class="panel-b figure"><img src="' + href(m.image) + '" alt="' + esc(m.title) + '" loading="lazy" data-pimg="' + esc(m.id) + '"></div>';
    if (m.caption) o += '<div class="panel-b"><p class="caption">' + esc(m.caption) + "</p></div>";
    if (m.notes && m.notes.length) o += '<div class="panel-b">' + storageNotes(m.notes) + "</div>";
    if (m.rows.length) {
      o += '<div class="tablewrap"><table class="pivot grid"><thead><tr>' + m.columns.map(function (c) { return "<th>" + tex(c.latex, c.text) + "</th>"; }).join("") + "</tr></thead><tbody>";
      m.rows.forEach(function (row, ri) {
        o += "<tr>" + row.map(function (cell) {
          var body = cell.latex ? tex(cell.latex, cell.text) : esc(minus(cell.text));
          if (!cell.result) return "<td>" + body + "</td>";
          var st = checkState(m, cell.result, ri);
          return '<td class="linked st-' + st + (state.sel === cell.result ? " sel" : "") + '"><button type="button" data-open="' + esc(cell.result) + '" title="' + esc(st) + " · " + esc(cell.result) + '">' + body + "</button></td>";
        }).join("") + "</tr>";
      });
      o += "</tbody></table></div>";
    }
    if (m.checks.length) {
      var c = countBy(m.checks, function (x) { return x.state; });
      var bad = (c.mismatch || 0) + (c.nocell || 0) + (c.missing || 0);
      var summary = Object.keys(c).map(function (k) { return c[k] + " " + k; }).join(" · ");
      o += '<div class="panel-b"><details' + (bad ? " open" : "") + "><summary>Linked results · " + esc(summary) + '</summary><div class="tablewrap" style="margin-top:8px"><table class="pivot"><thead><tr><th>Number</th><th>Printed</th><th>Stored</th><th>Check</th><th>Note</th></tr></thead><tbody>';
      m.checks.forEach(function (x) {
        o += '<tr><td><button type="button" class="cell" data-open="' + esc(x.result) + '">' + esc(x.label) + '</button></td><td class="num">' + esc(minus(x.printed) || "–") + '</td><td class="num">' + esc(minus(x.stored) || "–") + '</td><td><span class="verdict st-' + esc(x.state) + '">' + esc(x.state === "nocell" ? "no cell" : x.state) + "</span></td><td class=\"hint\">" + esc(x.note) + "</td></tr>";
      });
      o += "</tbody></table></div></details></div>";
    }
    if (m.latex) o += '<div class="panel-b"><details><summary>LaTeX source · ' + esc(m.latex_path) + '</summary><pre class="source">' + esc(m.latex) + "</pre></details></div>";
    return o + "</section>";
  }

  function renderPaper() {
    var p = PAPER_BY_ID[state.paper];
    if (!p) return ($("main").innerHTML = '<p class="empty">That paper is not in papers.json. <a href="#papers">Back to the papers</a>.</p>');
    var t = tallyOf(p);
    var h = '<div class="stack"><div><div class="crumbs"><a href="#papers">Papers</a><span>/</span><span>' + esc(p.id) + "</span></div>";
    h += '<h1 style="font-size:28px;max-width:40ch">' + esc(p.title) + "</h1>";
    h += '<p class="cite">' + esc(authors(p.authors));
    if (p.journal) h += ' · <span class="journal">' + esc(p.journal) + "</span>";
    if (p.volume) h += " " + esc(p.volume);
    if (p.pages) h += ", " + esc(String(p.pages).replace(/-{1,2}/g, "–"));
    if (p.year_label) h += " (" + esc(p.year_label) + ")";
    h += "</p>";
    if (!p.has_citation) h += '<p class="hint">No bibliography entry was read for this paper, so the title is the one in papers.json. Pass <code>--bibliography</code> to show the citation.</p>';
    h += storageNotes(p.notes);
    h += '<div class="btnrow" style="margin-top:14px">' + (p.doi ? '<a class="btn" href="https://doi.org/' + esc(p.doi) + '">DOI ' + esc(p.doi) + "</a>" : "") + (p.pdf ? '<a class="btn primary" href="' + href(p.pdf) + '">Open PDF</a>' : "") + "</div></div>";
    h += '<div class="tally" style="align-self:start"><span><b>' + p.materials.length + "</b><i>materials</i></span><span><b>" + p.results.length + "</b><i>results</i></span><span><b>" + t.ok + "</b><i>agree</i></span><span><b>" + t.derived + '</b><i>derived</i></span><span class="' + (t.bad ? "bad" : "") + '"><b>' + t.bad + "</b><i>problems</i></span></div>";
    var own = ISSUES.filter(function (i) { return i.paper === p.id; });
    if (own.length) h += '<div class="panel"><div class="panel-h"><h2>Problems</h2></div>' + issueList(own) + "</div>";
    h += p.materials.map(function (m) { return materialPanel(p, m); }).join("");
    if (p.loose.length) {
      h += '<div class="panel"><div class="panel-h"><h2>Other linked results</h2><span class="hint">Links that name no table or figure of this paper.</span></div><div class="panel-b chips">' + p.loose.map(function (x) { return '<button type="button" class="chip" data-open="' + esc(x.result) + '">' + esc(x.label) + "</button>"; }).join("") + "</div></div>";
    }
    $("main").innerHTML = h + "</div>";
  }

  // ---- side panel ------------------------------------------------------

  function renderExbInspector() {
    var panel = $("insp"), layout = $("layout");
    var s = state.exb && EXB[state.exb];
    if (!s) {
      panel.hidden = true; layout.classList.remove("has-insp");
      if (state.exb) { panel.hidden = false; layout.classList.add("has-insp"); panel.innerHTML = '<button type="button" class="close" data-close="1" aria-label="Close">×</button><div class="eyebrow">Extrapolation B</div><h2>Not in the catalog</h2><p class="hint">This Extrapolation B record is not among the stored state supplements.</p><div class="id">' + esc(state.exb) + "</div>"; }
      return true;
    }
    panel.hidden = false; layout.classList.add("has-insp");
    var o = '<button type="button" class="close" data-close="1" aria-label="Close">×</button><div class="eyebrow">' + libName(s.lineage) + " · Extrapolation B</div>";
    o += "<h2>" + nucHtml(s.nucleus) + " " + tex(s.state_display_latex || s.state_latex, s.state_display || s.state_label) + " Extrapolation B</h2>";
    o += '<div class="bigval" style="font-size:28px;margin:14px 0 8px">' + eInfTex() + " = " + esc(s.value_label || "n/a") + "<small>MeV</small></div>";
    o += '<p class="rule">Extrapolation B</p>';
    o += '<div class="sec"><dl class="kv"><dt>Run</dt><dd class="num">' + esc(s.run_date_label || "") + "</dd><dt>Potential</dt><dd>" + esc(s.potential || "") + "</dd><dt>Observable</dt><dd>" + eAbsObs() + "</dd>";
    if (s.variational_energy != null) o += '<dt>var. minimum</dt><dd class="num">' + esc(s.variational_label || "") + "</dd>";
    if (s.uncertainty != null) o += '<dt>Uncertainty</dt><dd class="num">' + esc(Number(s.uncertainty).toFixed(3)) + "</dd>";
    if (s.quoted_hOmega != null) o += "<dt>" + hwTex() + " selected</dt><dd class=\"num\">" + esc(num(s.quoted_hOmega)) + "</dd>";
    if (s.variational_hOmega != null) o += "<dt>" + hwTex() + " at variational minimum</dt><dd class=\"num\">" + esc(num(s.variational_hOmega)) + "</dd>";
    o += "<dt>" + nmaxTex() + '</dt><dd class="num">' + esc(s.nmax_range || "") + "</dd>";
    o += "<dt>" + hwTex() + '</dt><dd class="num">' + esc(s.homega_range || "") + "</dd>";
    if (s.selection_rule) o += "<dt>Selection rule</dt><dd>" + esc(s.selection_rule) + "</dd>";
    if (s.signed_delta != null) o += '<dt>Signed Δ</dt><dd class="num">' + esc(num(s.signed_delta)) + "</dd>";
    if (s.fit_valid != null) o += "<dt>Fit valid</dt><dd>" + esc(String(s.fit_valid)) + "</dd>";
    o += "</dl></div>";
    if (s.plot) o += '<div class="sec"><div class="eyebrow">Plot</div><div class="thumbs single"><button type="button" class="thumb" data-exb-plot="1"><img src="' + href(s.plot) + '" alt="Extrapolation B" loading="lazy"><span>Extrapolation B</span></button></div></div>';
    o += '<div class="sec"><div class="eyebrow">Files</div><ul class="files">';
    if (s.plot) o += '<li><a href="' + href(s.plot) + '">Plot</a></li>';
    if (s.data) o += '<li><a href="' + href(s.data) + '">Parquet</a></li>';
    if (s.csv) o += '<li><a href="' + href(s.csv) + '">Curve CSV</a></li>';
    (s.library_files || s.source_files || []).forEach(function (file) {
      var name = file.name || "";
      var target = file.href || file.path || "";
      if (!name || !target) return;
      o += '<li><a href="' + href(target) + '">' + esc(name) + "</a>" + (file.label ? ' <span class="hint">' + esc(file.label) + "</span>" : ' <span class="hint">original calculation file</span>') + "</li>";
    });
    o += "</ul></div>";
    panel.innerHTML = o;
    typeset(panel);
    return true;
  }

  function renderInspector() {
    var panel = $("insp"), layout = $("layout");
    if (state.exb) { renderExbInspector(); return; }
    var r = state.sel && BY_ID[state.sel];
    if (!r) {
      panel.hidden = true; layout.classList.remove("has-insp");
      if (state.sel) { panel.hidden = false; layout.classList.add("has-insp"); panel.innerHTML = '<button type="button" class="close" data-close="1" aria-label="Close">×</button><div class="eyebrow">Result</div><h2>Not in the catalog</h2><p class="hint">The paper links to</p><div class="id">' + esc(state.sel) + '</div><p class="hint">which is not among the stored results. Check the id in papers.json.</p>'; }
      return;
    }
    panel.hidden = false; layout.classList.add("has-insp");
    var siblings = ROWS.filter(function (x) { return x.ensemble === r.ensemble && x.lineage === r.lineage && x.id !== r.id; });
    var o = '<button type="button" class="close" data-close="1" aria-label="Close">×</button><div class="eyebrow">' + libName(r.lineage) + " result" + (r.headline ? " · family headline" : "") + "</div>";
    o += "<h2>" + esc(r.title || "") + (r.title ? "" : nucHtml(r.nucleus) + " " + stateTex(r) + " " + obsTex(r)) + "</h2>";
    o += '<div class="bigval" style="font-size:28px;margin:14px 0 8px">' + valTex(r) + "<small>" + esc(units(r.units)) + "</small></div>";
    o += '<p class="rule"><span class="dot st-' + r.status + '"></span> ' + esc(r.status) + "</p>";
    o += '<div class="btnrow" style="margin-top:14px">' + (state.lib === "papers" ? '<a class="btn primary" href="' + route(r.lineage, "r", r.id) + '">Open family</a>' : "") + '<button type="button" class="btn" data-copy="latex">Copy LaTeX</button><button type="button" class="btn" data-copy="tsv">Copy TSV</button><button type="button" class="btn" data-copy="annotation">Copy annotation</button></div>';

    o += '<div class="sec"><dl class="kv"><dt>Run</dt><dd class="num">' + esc(r.run_date_label) + "</dd><dt>Selection set</dt><dd>" + esc(setLabel(r)) + "</dd>" + (r.potential ? "<dt>Potential</dt><dd>" + esc(r.potential) + "</dd>" : "") + (r.lr_schedule_detail || r.lr_schedule_label ? "<dt>LR schedule</dt><dd>" + esc(r.lr_schedule_detail || r.lr_schedule_label) + '<span class="hint">Not part of the variant hash, so runs that differ only here share it.</span></dd>' : "");
    r.selection.forEach(function (item) {
      var isHw = r.homega_graphic && item[0] === AXES.hOmega.label;
      var value = isHw ? r.homega_graphic : esc(item[1]);
      o += "<dt" + (isHw ? ' class="homega-label"' : "") + ">" + labelTex(item[0]) + '</dt><dd class="num' + (isHw ? " homega-value" : "") + '">' + value + hint(item[0]) + "</dd>";
    });
    if (r.papers.length) o += "<dt>Published in</dt><dd><span class=\"chips\">" + r.papers.map(paperChip).join("") + "</span></dd>";
    o += "</dl></div>";

    var printed = CHECKS_BY_RESULT[r.id] || [];
    if (printed.length) {
      o += '<div class="sec"><div class="eyebrow">Printed in papers</div><table class="pivot"><tbody>' + printed.map(function (x) {
        return '<tr><td style="white-space:normal"><a href="' + paperRoute(x.paper.id) + '">' + esc(x.material ? x.material.title : x.paper.title) + '</a><div class="hint">' + esc(x.check.label) + (x.check.note ? " · " + esc(x.check.note) : "") + '</div></td><td class="num">' + esc(minus(x.check.printed)) + '</td><td><span class="verdict st-' + esc(x.check.state) + '">' + esc(x.check.state === "nocell" ? "no cell" : x.check.state) + "</span></td></tr>";
      }).join("") + "</tbody></table></div>";
    }

    if (siblings.length) o += '<div class="sec"><div class="eyebrow">Same ensemble, other selection sets</div><div class="chips">' + siblings.map(function (x) { return '<button type="button" class="chip" data-open="' + esc(x.id) + '" title="' + esc(setLabel(x)) + '">' + esc(setLabel(x)) + ' <span class="c">' + valTex(x) + "</span></button>"; }).join("") + "</div></div>";

    if (r.plots.length) {
      o += '<div class="sec"><div class="eyebrow">Plots</div><div class="thumbs">' + r.plots.map(function (p, i) {
        return p.image
          ? '<button type="button" class="thumb" data-plot="' + i + '"><img src="' + href(p.href, r) + '" alt="' + esc(p.caption) + '" loading="lazy"><span>' + esc(p.caption) + "</span></button>"
          : '<a class="thumb" href="' + href(p.href, r) + '"><span>' + esc(p.caption) + "</span></a>";
      }).join("") + "</div></div>";
    }
    if (r.note) o += '<div class="sec"><div class="eyebrow">Note</div><div class="note">' + esc(r.note) + "</div></div>";
    if (r.outcome) o += '<div class="sec"><div class="eyebrow">Outcome</div><div class="note">' + esc(r.outcome) + "</div></div>";
    if (r.tags.length) o += '<div class="sec"><div class="eyebrow">Tags</div><div class="chips">' + r.tags.map(function (t) { return '<span class="tag">' + esc(t) + "</span>"; }).join("") + "</div></div>";

    var figs = CAT.figures.filter(function (fig) { return fig.results.indexOf(r.id) >= 0; });
    if (figs.length) o += '<div class="sec"><div class="eyebrow">Comparison figures</div><div class="thumbs">' + figs.map(figureCard).join("") + "</div></div>";

    o += '<div class="sec"><details><summary>Value statistics</summary><dl class="kv" style="margin-top:8px">' + r.stats.map(function (s) { return "<dt>" + labelTex(s[0]) + '</dt><dd class="num">' + esc(s[1]) + hint(s[0]) + "</dd>"; }).join("") + "</dl></details></div>";
    o += '<div class="sec"><details><summary>How it was produced</summary><dl class="kv" style="margin-top:8px">' + r.provenance.map(function (p) { return "<dt>" + esc(p[0]) + "</dt><dd>" + (p[2] ? '<a href="' + href(p[2], r) + '">' + esc(p[1]) + "</a>" : esc(p[1])) + hint(p[0]) + "</dd>"; }).join("") + "</dl></details></div>";
    o += '<div class="sec"><div class="eyebrow">Files</div><ul class="files">' + r.files.map(function (file) { return '<li><a href="' + href(file.href, r) + '">' + esc(file.name) + "</a>" + (file.label ? ' <span class="hint">' + esc(file.label) + "</span>" : "") + "</li>"; }).join("") + "</ul></div>";
    o += '<div class="sec"><div class="eyebrow">Result id</div><div class="id">' + esc(r.id) + "</div></div>";
    panel.innerHTML = o;
    typeset(panel);
  }

  // ---- image viewer ----------------------------------------------------

  var viewer = null;
  function openViewer(images, index) {
    if (!images.length) return;
    viewer = { images: images, index: Math.max(0, Math.min(index, images.length - 1)) };
    drawViewer();
  }
  function resultImages(r) {
    return r.plots.filter(function (p) { return p.image; }).map(function (p) {
      return { src: href(p.href, r), caption: p.caption, links: [["Open file", href(p.href, r)]].concat(p.csv ? [["Data CSV", href(p.csv, r)]] : []), key: p };
    });
  }
  function paperImages(p) {
    return p.materials.filter(function (m) { return m.image; }).map(function (m) {
      return { src: href(m.image), caption: m.title, links: [["Open image", href(m.image)]].concat(m.file ? [["Source file", href(m.file)]] : []), key: m.id };
    });
  }
  function drawViewer() {
    if (!viewer) { $("overlay").innerHTML = ""; return; }
    var p = viewer.images[viewer.index];
    var links = p.links.map(function (l) { return '<a class="btn" href="' + l[1] + '">' + esc(l[0]) + "</a>"; }).join("");
    $("overlay").innerHTML = '<div class="viewer" data-viewer="1" role="dialog" aria-modal="true" aria-label="' + esc(p.caption) + '"><img src="' + p.src + '" alt="' + esc(p.caption) + '"><div class="bar"><button type="button" class="btn" data-step="-1" aria-label="Previous image">←</button><span>' + esc(p.caption) + " · " + (viewer.index + 1) + " of " + viewer.images.length + '</span><button type="button" class="btn" data-step="1" aria-label="Next image">→</button>' + links + '<button type="button" class="btn" data-shut="1">Close</button></div></div>';
  }

  // ---- copy ------------------------------------------------------------

  function toast(message) {
    var t = document.createElement("div");
    t.className = "toast"; t.textContent = message; document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 1500);
  }
  function copyText(text, what) {
    var fallback = function () {
      viewer = null;
      $("overlay").innerHTML = '<div class="viewer" data-viewer="1"><div class="panel" style="width:min(640px,100%)"><div class="panel-h"><h2>Copy ' + esc(what) + '</h2><span class="hint">The browser blocked the clipboard. Press Ctrl+C.</span><span class="spacer"></span><button type="button" class="btn" data-shut="1">Close</button></div><div class="panel-b"><textarea class="copyfallback" id="copy-fallback" readonly>' + esc(text) + "</textarea></div></div></div>";
      $("copy-fallback").select();
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast("Copied " + what); }, fallback);
    } else {
      // file:// pages often have no async clipboard.
      var scratch = document.createElement("textarea");
      scratch.value = text; scratch.style.position = "fixed"; scratch.style.left = "-9999px";
      document.body.appendChild(scratch); scratch.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      document.body.removeChild(scratch);
      if (ok) toast("Copied " + what); else fallback();
    }
  }
  function annotation(r) {
    var q = function (s) { return '"' + String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, "\\n") + '"'; };
    var lines = ['["' + r.id + '"]', "status  = " + q(r.status)];
    if (r.title) lines.push("title   = " + q(r.title));
    if (r.tags.length) lines.push("tags    = [" + r.tags.map(q).join(", ") + "]");
    lines.push("note    = " + q(r.note || ""), "outcome = " + q(r.outcome || ""));
    if (r.pinned) lines.push("headline = true");
    return lines.join("\n") + "\n";
  }

  // ---- routing ---------------------------------------------------------

  var lastLib = "modern";
  function decode(text) { try { return decodeURIComponent(text || ""); } catch (err) { return ""; } }
  function parseHash() {
    var parts = location.hash.replace(/^#/, "").split("/");
    state.nuc = null; state.jumpState = null; state.fam = null; state.sel = null; state.exb = null; state.exbNuc = null; state.exbState = null; state.paper = null; state.view = null;
    if (parts[0] === "papers") {
      state.lib = "papers";
      if (parts[1] === "p" && parts[2]) state.paper = decode(parts[2]);
      if (parts[3] === "r" && parts[4]) state.sel = decode(parts.slice(4).join("/"));
      return;
    }
    if (parts[0] === "exb") {
      state.lib = "exb";
      state.exbNuc = null;
      state.exbState = null;
      if (parts[1] === "n" && parts[2]) {
        state.exbNuc = decode(parts[2]);
        if (parts[3] === "x" && parts[4]) {
          var nestedId = decode(parts.slice(4).join("/"));
          if (EXB[nestedId]) {
            state.exb = nestedId;
            state.exbNuc = EXB[nestedId].nucleus;
            state.exbState = EXB[nestedId].state_slug;
          }
        } else if (parts[3]) {
          state.exbState = decode(parts[3]);
        }
        return;
      }
      if (parts[1] === "x" && parts[2]) {
        var exbId = decode(parts.slice(2).join("/"));
        if (EXB[exbId]) {
          state.exb = exbId;
          state.exbNuc = EXB[exbId].nucleus;
          state.exbState = EXB[exbId].state_slug;
        }
      }
      return;
    }
    var lib = LIBS.indexOf(parts[0]) >= 0 ? parts[0] : "modern";
    var kind = parts[1], key = decode(parts.slice(2).join("/"));
    state.lib = lastLib = lib;
    if (kind === "search") { state.view = "search"; state.search = parseSearch(parts.slice(2).join("/")); lastSearch[lib] = location.hash; return; }
    if (kind === "n" && parts[2]) {
      state.nuc = decode(parts[2]);
      if (parts[3]) state.jumpState = decode(parts.slice(3).join("/"));
      try { sessionStorage.removeItem("explorer-picked-state"); } catch (err) { /* file:// pages can block storage */ }
    }
    else if (kind === "f" && key) {
      var f = family(lib, key); state.fam = key; state.nuc = f ? f.nucleus : null;
      try {
        var picked = sessionStorage.getItem("explorer-picked-state");
        if (picked && f && f.head.state_slug === picked) state.jumpState = picked;
        sessionStorage.removeItem("explorer-picked-state");
      } catch (err) { /* file:// pages can block storage */ }
    }
    else if (kind === "r" && BY_ID[key]) { var r = BY_ID[key]; state.lib = r.lineage; state.sel = key; state.fam = r.family; state.nuc = r.nucleus; }
  }

  function render() {
    document.body.setAttribute("data-lib", state.lib);
    document.querySelectorAll("#libs button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-lib") === state.lib)); });
    var find = $("find"), slib = (state.lib === "papers" || state.lib === "exb") ? lastLib : state.lib;
    find.setAttribute("href", lastSearch[slib] || "#" + slib + "/search");
    find.classList.toggle("on", state.view === "search");
    if (state.view === "search") { renderSearch(); renderInspector(); return; }
    renderRail();
    if (state.lib === "papers") { if (state.paper) renderPaper(); else renderPapers(); }
    else if (state.lib === "exb") renderExb();
    else if (state.fam) renderFamily(); else if (state.nuc) renderNucleus(); else renderOverview();
    typeset($("main"));
    renderInspector();
  }
  function scrollToJumpState() {
    if (!(state.nuc && state.jumpState && !state.fam)) return;
    var jump = $("main").querySelector('[data-state-slug="' + String(state.jumpState).replace(/"/g, "") + '"]');
    if (jump) jump.scrollIntoView({ block: "start" });
  }
  function redrawFamily() { renderFamily(); typeset($("main")); }
  function closeRoute() {
    if (state.lib === "papers") return state.paper ? paperRoute(state.paper) : "#papers";
    if (state.lib === "exb") return exbCatalogueRoute(state.exbNuc, state.exbState);
    if (state.fam) return route(state.lib, "f", state.fam);
    if (state.nuc) return route(state.lib, "n", state.nuc);
    return route(state.lib);
  }

  var lastView = null;
  window.addEventListener("hashchange", function () {
    parseHash(); render();
    var view = state.lib + "|" + (state.view || state.paper || state.fam || state.nuc || "") + "|" + (state.jumpState || "");
    if (view !== lastView) $("main").scrollTop = 0;
    lastView = view;
    scrollToJumpState();
  });

  // ---- events ----------------------------------------------------------

  document.addEventListener("click", function (event) {
    var runState = event.target.closest("a.run-state");
    if (runState) {
      try { sessionStorage.setItem("explorer-picked-state", runState.getAttribute("data-state-slug") || ""); } catch (err) { /* file:// pages can block storage */ }
    }
    var scrollTo = event.target.closest("[data-scroll]");
    if (scrollTo) {
      var target = $(scrollTo.getAttribute("data-scroll"));
      if (target && state.paper) { event.preventDefault(); target.scrollIntoView({ block: "start" }); return; }
    }
    var img = event.target.closest("[data-pimg]");
    if (img) {
      var paper = PAPER_BY_ID[state.paper], images = paperImages(paper);
      openViewer(images, images.map(function (x) { return x.key; }).indexOf(img.getAttribute("data-pimg")));
      return;
    }
    var cellPick = event.target.closest("[data-snuc]");
    if (cellPick) { toggleSearch("nuc", cellPick.getAttribute("data-snuc")); return; }
    var exbPick = event.target.closest("[data-open-exb]");
    if (exbPick) { location.hash = exbRoute(exbPick.getAttribute("data-open-exb")); return; }
    var t = event.target.closest("button, .pt, [data-viewer]");
    if (!t) return;
    if (t.hasAttribute("data-sf")) { toggleSearch(t.getAttribute("data-sf"), t.getAttribute("data-sv")); return; }
    if (t.hasAttribute("data-sx")) { toggleSearch(t.getAttribute("data-sx"), t.getAttribute("data-sv")); return; }
    if (t.hasAttribute("data-sgrp")) {
      var keys = t.getAttribute("data-sgrp").split("|"), cur = state.search.on.col || [];
      var all = keys.every(function (k) { return cur.indexOf(k) >= 0; });
      state.search.on.col = all ? cur.filter(function (k) { return keys.indexOf(k) < 0; }) : uniq(cur.concat(keys));
      drawSearch(); return;
    }
    if (t.hasAttribute("data-sclear")) { state.search.on = {}; state.search.q = ""; $("sq").value = ""; drawSearch(); return; }
    if (t.hasAttribute("data-scopy")) { copyText(location.href, "link"); return; }
    if (t.hasAttribute("data-ssort")) {
      var sk = t.getAttribute("data-ssort"), S = state.search.sort;
      state.search.sort = S.key === sk ? { key: sk, dir: -S.dir } : { key: sk, dir: sk === "date" || sk === "n" ? -1 : 1 };
      drawSearch(); return;
    }
    if (t.hasAttribute("data-slib")) {
      // Keep the words and the filters that still mean something there.
      var to = t.getAttribute("data-slib"), keep = {}, defs = searchDefs(to);
      defs.forEach(function (d) { var v = (state.search.on[d.key] || []).filter(function (x) { return d.vals.indexOf(x) >= 0; }); if (v.length) keep[d.key] = v; });
      state.search.on = keep;
      location.hash = searchHash(to); return;
    }
    if (t.hasAttribute("data-viewer")) { if (event.target === t) { viewer = null; drawViewer(); } return; }
    if (t.hasAttribute("data-shut")) { viewer = null; drawViewer(); return; }
    if (t.hasAttribute("data-step")) { viewer.index = (viewer.index + Number(t.getAttribute("data-step")) + viewer.images.length) % viewer.images.length; drawViewer(); return; }
    if (t.closest("#libs")) {
      var lib = t.getAttribute("data-lib");
      if (lib === "papers") location.hash = "#papers";
      else if (lib === "exb") location.hash = exbCatalogueRoute();
      else location.hash = route(lib);
      return;
    }
    if (t.hasAttribute("data-exb-sort")) {
      var exbKeyName = t.getAttribute("data-exb-sort");
      state.exbSort = state.exbSort.key === exbKeyName ? { key: exbKeyName, dir: -state.exbSort.dir } : { key: exbKeyName, dir: 1 };
      renderExb(); typeset($("main")); return;
    }
    if (t.id === "theme") { toggleTheme(); return; }
    if (t.classList.contains("pt") || t.hasAttribute("data-open")) { location.hash = resultRoute(t.getAttribute("data-id") || t.getAttribute("data-open")); return; }
    if (t.hasAttribute("data-close")) { location.hash = closeRoute(); return; }
    if (t.hasAttribute("data-exb-plot")) {
      var rec = EXB[state.exb];
      if (rec && rec.plot) {
        var links = [["Open file", href(rec.plot)]];
        if (rec.data) links.push(["Parquet", href(rec.data)]);
        if (rec.csv) links.push(["Curve CSV", href(rec.csv)]);
        openViewer([{ src: href(rec.plot), caption: "Extrapolation B", links: links, key: rec.plot }], 0);
      }
      return;
    }
    if (t.hasAttribute("data-plot")) {
      var r0 = BY_ID[state.sel], plot = r0.plots[Number(t.getAttribute("data-plot"))], list = resultImages(r0);
      openViewer(list, list.map(function (x) { return x.key; }).indexOf(plot)); return;
    }
    if (t.hasAttribute("data-copy")) {
      var r = BY_ID[state.sel], kind = t.getAttribute("data-copy");
      if (kind === "latex") copyText(r.latex, "LaTeX");
      else if (kind === "tsv") copyText(r.tsv, "TSV");
      else copyText(annotation(r), "annotation");
      return;
    }
    if (t.hasAttribute("data-copy-mat")) {
      var ids = t.getAttribute("data-copy-mat").split("|"), pm = PAPER_BY_ID[ids[0]];
      var mat = pm && pm.materials.filter(function (m) { return m.id === ids[1]; })[0];
      if (mat) copyText(mat.latex, "LaTeX");
      return;
    }
    if (t.hasAttribute("data-facet")) {
      var f = family(state.lib, state.fam), def = facetDefs(f).filter(function (d) { return d.key === t.getAttribute("data-facet"); })[0];
      var value = def.vals[Number(t.getAttribute("data-index"))];
      var on = state.facets[def.key] = state.facets[def.key] || [], at = on.indexOf(value);
      if (at >= 0) on.splice(at, 1); else on.push(value);
      redrawFamily(); return;
    }
    if (t.hasAttribute("data-reset")) { state.facets = {}; redrawFamily(); return; }
    if (t.hasAttribute("data-nview")) { state.nview = t.getAttribute("data-nview"); renderNucleus(); typeset($("main")); return; }
    if (t.hasAttribute("data-pot")) { state.pot = t.getAttribute("data-pot") || null; renderOverview(); typeset($("main")); return; }
    if (t.hasAttribute("data-sort")) {
      var key = t.getAttribute("data-sort");
      state.sort = state.sort.key === key ? { key: key, dir: -state.sort.dir } : { key: key, dir: 1 };
      redrawFamily(); return;
    }
    if (t.hasAttribute("data-x")) { state.xaxis = t.getAttribute("data-x"); redrawFamily(); return; }
    if (t.hasAttribute("data-zoom")) { state.zoom = t.getAttribute("data-zoom") === "on"; redrawFamily(); }
  });

  function toggleSearch(key, value) {
    var on = state.search.on[key] = state.search.on[key] || [], at = on.indexOf(value);
    if (at >= 0) on.splice(at, 1); else on.push(value);
    if (!on.length) delete state.search.on[key];
    drawSearch();
  }
  document.addEventListener("input", function (event) {
    if (event.target.id !== "sq") return;
    state.search.q = event.target.value;
    drawSearch();
  });

  document.addEventListener("keydown", function (event) {
    var typing = event.target.closest && event.target.closest("input, textarea, select");
    if (event.key === "/" && !typing && !viewer) { event.preventDefault(); goSearch(); return; }
    if ((event.key === "Enter" || event.key === " ") && event.target.hasAttribute && event.target.hasAttribute("data-snuc")) { event.preventDefault(); toggleSearch("nuc", event.target.getAttribute("data-snuc")); return; }
    if (viewer) {
      if (event.key === "Escape") { viewer = null; drawViewer(); }
      else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        viewer.index = (viewer.index + (event.key === "ArrowRight" ? 1 : -1) + viewer.images.length) % viewer.images.length;
        drawViewer();
      }
      return;
    }
    if (event.key === "Escape") {
      if ($("overlay").innerHTML) { $("overlay").innerHTML = ""; return; }
      if (state.sel || state.exb) location.hash = closeRoute();
    }
  });

  var tip = $("tip"), tipFor = null;
  document.addEventListener("mousemove", function (event) {
    var p = event.target.closest && event.target.closest(".pt");
    if (!p) { tip.hidden = true; tipFor = null; return; }
    var r = BY_ID[p.getAttribute("data-id")];
    if (tipFor !== r.id) {
      tipFor = r.id;
      tip.innerHTML = '<b class="v">' + valTex(r) + "</b><br>" + esc(setLabel(r)) + "<br>" + nmaxTex() + " " + win(r.nmax) + " · " + hwTex() + " filter " + win(r.homega) + (r.lr_schedule_label ? "<br>" + esc(r.lr_schedule_label) : "") + "<br>" + esc(r.run_date_label) + " · " + esc(r.status);
      typeset(tip);
    }
    tip.hidden = false;
    tip.style.left = Math.min(event.clientX + 14, window.innerWidth - 370) + "px";
    tip.style.top = event.clientY + 14 + "px";
  });

  // ---- theme -----------------------------------------------------------

  function activeTheme() {
    var pinned = document.documentElement.getAttribute("data-theme");
    if (pinned === "dark" || pinned === "light") return pinned;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  function labelTheme() { $("theme").textContent = activeTheme() === "dark" ? "Light" : "Dark"; }
  function toggleTheme() {
    var next = activeTheme() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem(THEME_KEY, next); } catch (err) { /* applies to this page only */ }
    labelTheme();
  }

  labelTheme();
  parseHash();
  lastView = state.lib + "|" + (state.view || state.paper || state.fam || state.nuc || "") + "|" + (state.jumpState || "");
  render();
  scrollToJumpState();
})();
