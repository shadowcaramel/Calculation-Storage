/* Client-side filtering, sorting, and copy-to-clipboard.
 *
 * Plain vanilla JS with no dependencies, because the site has to work opened
 * straight from a synced folder over file:// with no network access.
 *
 * Copy buttons read from hidden textareas holding strings that were generated
 * from the catalog values. They never read the rendered table: selecting HTML
 * and pasting it is exactly what produces mangled LaTeX. */

(function () {
  "use strict";

  // ---- theme -----------------------------------------------------------

  var THEME_KEY = "results-theme";
  var themeButton = document.getElementById("theme-toggle");

  function systemPrefersDark() {
    return (
      window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
    );
  }

  function activeTheme() {
    var pinned = document.documentElement.getAttribute("data-theme");
    if (pinned === "dark" || pinned === "light") return pinned;
    return systemPrefersDark() ? "dark" : "light";
  }

  // ---- changes ---------------------------------------------------------

  var CHANGES_KEY = "results-changes-seen";
  var changesButton = document.getElementById("changes-toggle");
  var changesPanel = document.getElementById("changes-panel");

  if (changesButton && changesPanel) {
    var newestChange = changesButton.getAttribute("data-newest") || "";
    var seenChange = "";
    try {
      seenChange = localStorage.getItem(CHANGES_KEY) || "";
    } catch (err) {
      seenChange = "";
    }
    var changesDot = changesButton.querySelector(".changes-dot");
    if (changesDot && newestChange && seenChange !== newestChange) {
      changesDot.hidden = false;
    }
    changesButton.addEventListener("click", function () {
      var open = changesPanel.hidden;
      changesPanel.hidden = !open;
      changesButton.setAttribute("aria-expanded", open ? "true" : "false");
      if (open && newestChange) {
        try {
          localStorage.setItem(CHANGES_KEY, newestChange);
        } catch (err) {
          // The panel still opens; the dot returns on the next visit.
        }
        if (changesDot) changesDot.hidden = true;
      }
    });
  }

  if (themeButton) {
    themeButton.addEventListener("click", function () {
      var next = activeTheme() === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (err) {
        // Private browsing or a file:// origin with storage disabled. The
        // choice still applies to this page, it just will not persist.
      }
      document.querySelectorAll('meta[name="theme-color"]').forEach(function (meta) {
        meta.setAttribute("content", next === "dark" ? "#0b0d10" : "#fcfcfd");
      });
    });
  }

  // Field-help tips: delay the first open, then skip delay + motion while the
  // pointer is still among neighbouring “?” marks (toolbar-style tooltips).
  var helpHot = false;
  var helpLeaveTimer = null;
  document.querySelectorAll(".help").forEach(function (help) {
    help.addEventListener("pointerenter", function () {
      if (helpLeaveTimer) {
        clearTimeout(helpLeaveTimer);
        helpLeaveTimer = null;
      }
      if (helpHot) help.classList.add("is-instant");
      helpHot = true;
    });
    help.addEventListener("pointerleave", function () {
      help.classList.remove("is-instant");
      helpLeaveTimer = setTimeout(function () {
        helpHot = false;
      }, 120);
    });
  });

  // ---- math ------------------------------------------------------------

  /* Typeset only the spans the templates marked, one call each.
   *
   * Auto-render over document.body is deliberately avoided: the page carries
   * hidden textareas holding the Copy LaTeX / Copy TSV strings, and typesetting
   * those would rewrite the paste buffer into markup.
   *
   * The span's own text is the Unicode fallback, so a page read without this
   * script (or with katex.min.js missing) still names its observables. */
  function typesetMath() {
    if (typeof window.katex === "undefined") return;
    document.querySelectorAll("span.tex[data-tex]").forEach(function (node) {
      var source = node.getAttribute("data-tex");
      if (!source) return;
      try {
        window.katex.render(source, node, {
          throwOnError: false,
          displayMode: false
        });
      } catch (err) {
        // Malformed stored LaTeX: keep the fallback rather than an error box.
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", typesetMath);
  } else {
    typesetMath();
  }

  // ---- filtering -------------------------------------------------------

  var textInput = document.getElementById("filter-text");
  var statusSelect = document.getElementById("filter-status");
  var hideProbing = document.getElementById("hide-probing");
  var countLabel = document.getElementById("row-count");
  var selectionTabs = document.querySelector("[data-selection-tabs]");
  var activeSelection = null;

  if (selectionTabs) {
    var current = selectionTabs.querySelector(".is-active[data-selection-tab]");
    if (!current) current = selectionTabs.querySelector("[data-selection-tab]");
    if (current) activeSelection = current.getAttribute("data-selection-tab");
    selectionTabs.querySelectorAll("[data-selection-tab]").forEach(function (button) {
      button.addEventListener("click", function () {
        selectionTabs.querySelectorAll("[data-selection-tab]").forEach(function (other) {
          other.classList.remove("is-active");
        });
        button.classList.add("is-active");
        activeSelection = button.getAttribute("data-selection-tab");
        applyFilters();
      });
    });
  }

  function filterableRows() {
    return Array.prototype.slice.call(
      document.querySelectorAll('table[data-filterable="true"] tbody tr')
    );
  }

  function applyFilters() {
    var needle = (textInput && textInput.value ? textInput.value : "")
      .trim()
      .toLowerCase();
    var wantedStatus = statusSelect ? statusSelect.value : "";
    var skipProbing = hideProbing ? hideProbing.checked : false;
    var shown = 0;

    filterableRows().forEach(function (row) {
      var status = row.getAttribute("data-status") || "";
      var haystack = (row.getAttribute("data-search") || "").toLowerCase();

      var visible = true;
      if (needle && haystack.indexOf(needle) === -1) visible = false;
      if (wantedStatus && status !== wantedStatus) visible = false;
      // An explicit status choice wins over the hide-probing shortcut.
      if (skipProbing && status === "probing" && wantedStatus !== "probing") {
        visible = false;
      }
      if (activeSelection) {
        var selection = row.getAttribute("data-selection") || "";
        if (selection !== activeSelection) visible = false;
      }

      row.hidden = !visible;
      if (visible) shown += 1;
    });

    var total = filterableRows().length;
    if (activeSelection) {
      total = filterableRows().filter(function (row) {
        return (row.getAttribute("data-selection") || "") === activeSelection;
      }).length;
    }
    if (countLabel) {
      countLabel.textContent =
        shown === total ? total + " results" : shown + " of " + total + " results";
    }

    var emptyNote = document.getElementById("filter-empty");
    if (emptyNote) {
      if (shown === 0 && total > 0 && skipProbing) {
        emptyNote.hidden = false;
        emptyNote.textContent =
          "All " + total + " results are probing and hidden. Uncheck “hide probing” to show them.";
      } else if (shown === 0 && total > 0) {
        emptyNote.hidden = false;
        emptyNote.textContent = "No results match the current filter.";
      } else {
        emptyNote.hidden = true;
      }
    }
  }

  if (textInput) textInput.addEventListener("input", applyFilters);
  if (statusSelect) statusSelect.addEventListener("change", applyFilters);
  if (hideProbing) hideProbing.addEventListener("change", applyFilters);

  // ---- sorting ---------------------------------------------------------

  /* data-value carries the sortable form. It is what typeset cells have to be
   * ordered by: once KaTeX has run, textContent is glyph markup plus a MathML
   * copy of the source, which sorts by nothing meaningful. */
  function cellSortValue(row, index, kind) {
    var cell = row.cells[index];
    if (!cell) return kind === "number" ? Number.NEGATIVE_INFINITY : "";
    var raw = cell.getAttribute("data-value");
    if (kind === "number") {
      var value = parseFloat(raw === null ? cell.textContent : raw);
      return isNaN(value) ? Number.NEGATIVE_INFINITY : value;
    }
    return (raw === null ? cell.textContent : raw).trim().toLowerCase();
  }

  document.querySelectorAll("table thead th[data-sort]").forEach(function (header) {
    header.addEventListener("click", function () {
      var table = header.closest("table");
      var body = table.tBodies[0];
      if (!body) return;

      var index = Array.prototype.indexOf.call(header.parentNode.cells, header);
      var kind = header.getAttribute("data-sort");
      var ascending = !header.classList.contains("sorted-asc");

      header.parentNode.querySelectorAll("th").forEach(function (other) {
        other.classList.remove("sorted-asc", "sorted-desc");
      });
      header.classList.add(ascending ? "sorted-asc" : "sorted-desc");

      var rows = Array.prototype.slice.call(body.rows);
      rows.sort(function (a, b) {
        var left = cellSortValue(a, index, kind);
        var right = cellSortValue(b, index, kind);
        if (left < right) return ascending ? -1 : 1;
        if (left > right) return ascending ? 1 : -1;
        return 0;
      });
      rows.forEach(function (row) {
        body.appendChild(row);
      });
    });
  });

  document.querySelectorAll("[data-href]").forEach(function (row) {
    row.addEventListener("click", function (event) {
      if (event.target.closest("a, button, input, select, textarea, label")) return;
      var href = row.getAttribute("data-href");
      if (href) window.location.href = href;
    });
  });

  // ---- hide a paper grid ------------------------------------------------

  document.querySelectorAll(".hide-grid").forEach(function (button) {
    button.addEventListener("click", function () {
      var section = button.closest("[data-grid]");
      if (!section) return;
      var body = section.querySelector(".paper-grid-body");
      var open = button.getAttribute("aria-expanded") === "true";
      button.setAttribute("aria-expanded", open ? "false" : "true");
      if (body) body.hidden = open;
      var label = button.querySelector(".hide-grid-label");
      if (label) label.textContent = open ? "Show" : "Hide";
    });
  });

  // ---- copy ------------------------------------------------------------

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    // file:// pages often have no async clipboard, so fall back to a temporary
    // textarea and execCommand.
    return new Promise(function (resolve, reject) {
      var scratch = document.createElement("textarea");
      scratch.value = text;
      scratch.setAttribute("readonly", "");
      scratch.style.position = "fixed";
      scratch.style.left = "-9999px";
      document.body.appendChild(scratch);
      scratch.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (err) {
        ok = false;
      }
      document.body.removeChild(scratch);
      ok ? resolve() : reject(new Error("copy failed"));
    });
  }

  document.querySelectorAll("button.copy").forEach(function (button) {
    button.addEventListener("click", function () {
      var source = document.getElementById(button.getAttribute("data-target"));
      if (!source) return;
      var original = button.textContent;
      copyText(source.value).then(
        function () {
          button.textContent = "Copied";
          button.classList.add("copied");
          setTimeout(function () {
            button.textContent = original;
            button.classList.remove("copied");
          }, 1400);
        },
        function () {
          // Leave the text selected so Ctrl+C still works.
          source.style.position = "static";
          source.style.width = "100%";
          source.style.height = "8rem";
          source.select();
          button.textContent = "Press Ctrl+C";
        }
      );
    });
  });

  var nucleusTabs = document.querySelector("[data-nucleus-tabs]");
  if (nucleusTabs) {
    function showNucleusTab(name) {
      nucleusTabs.querySelectorAll("[data-nucleus-tab]").forEach(function (button) {
        button.classList.toggle("is-active", button.getAttribute("data-nucleus-tab") === name);
      });
      document.querySelectorAll("[data-nucleus-pane]").forEach(function (pane) {
        pane.hidden = pane.getAttribute("data-nucleus-pane") !== name;
      });
    }
    nucleusTabs.querySelectorAll("[data-nucleus-tab]").forEach(function (button) {
      button.addEventListener("click", function () {
        var name = button.getAttribute("data-nucleus-tab");
        showNucleusTab(name);
        if (name === "exb") history.replaceState(null, "", "#extrapolation-b");
        else if (location.hash === "#extrapolation-b") history.replaceState(null, "", location.pathname + location.search);
      });
    });
    if (location.hash === "#extrapolation-b") showNucleusTab("exb");
  }

  applyFilters();
})();
