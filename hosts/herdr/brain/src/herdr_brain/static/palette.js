/* Command palette (PN-21) — the composer's «/» surface over the dock's
 * OWN catalog.
 *
 * The dock renders the operator's TOML catalog behind the FIXED read
 * contract GET /operator/config?agent=<family>; the palette consumes
 * the dock's RENDERED MODEL (app.js passes dock.model() in) — never a
 * second command source, never a second fetch. Each entry carries the
 * row's own data as its description (a quick reply's text, a command's
 * line, a preset's keys; a launcher has no row data, so its
 * description is the page-language chrome string). Selecting an entry
 * dispatches through the dock's activate(kind, id) — the SAME verified
 * reply path the buttons use, destructive guard and confirm/danger
 * markings included — and closes. Closing (Escape/backdrop) sends
 * nothing.
 *
 * Entries are TEXT nodes: an operator label or command line is data,
 * never markup. Operator markings (PN-20) ride as paint classes only.
 * This module holds everything decidable without the page: the row
 * mapping, the folding filter, and the panel's own DOM; app.js owns
 * the composer wiring (the «/» trigger, the keyboard, the backdrop). */

(function (global) {
  "use strict";

  /* Case- and accent-insensitive folding, the same normalization the
   * model picker's search uses ("ÑANDÚ" matches "nandu"). */
  function foldSearchText(text) {
    var value = String(text == null ? "" : text);
    if (value.normalize) value = value.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    return value.toLowerCase();
  }

  /* The palette rows from the dock's rendered model, in the dock's own
   * section order (quick replies, commands, key presets, launchers).
   * The description is the row's own field — data about the entry,
   * never invented text — except the launcher, whose row carries no
   * displayable payload and gets the chrome string. The marking a row
   * carries (PN-20) rides as paint metadata; the label stays text. */
  function paletteEntries(model, t) {
    t = t || function (key) { return key; };
    if (!model || typeof model !== "object") return [];
    var rows = [];
    function push(kind, row, desc, marked) {
      rows.push({ kind: kind, id: row.id, label: row.label, desc: desc, marked: marked || null });
    }
    (model.quick_replies || []).forEach(function (row) {
      push("qr", row, row.text);
    });
    (model.commands || []).forEach(function (row) {
      push("cmd", row, row.command, row.confirm === true ? "confirm" : null);
    });
    (model.key_presets || []).forEach(function (row) {
      push("preset", row, (row.keys || []).join("+"), row.danger === true ? "danger" : null);
    });
    (model.launchers || []).forEach(function (row) {
      push("launch", row, t("palette.launch_desc"));
    });
    return rows;
  }

  /* Every whitespace-separated token of the query must be a substring
   * of the folded label or description; a blank query keeps every row,
   * in order. Pure — no DOM, no network. */
  function filterEntries(rows, query) {
    var list = rows || [];
    var tokens = foldSearchText(query).split(/\s+/).filter(Boolean);
    if (!tokens.length) return list.slice();
    return list.filter(function (row) {
      var haystack = foldSearchText(row.label) + " " + foldSearchText(row.desc);
      return tokens.every(function (token) {
        return haystack.indexOf(token) !== -1;
      });
    });
  }

  /* The panel itself (DOM against the injected surface). The host is
   * the page's #cmd-palette container; entries render as buttons with
   * a label span and a description span — TEXT nodes only. */
  function createCommandPalette(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var host = deps.host;
    var t = deps.t || function (key) { return key; };
    var entries = deps.entries || function () { return []; };
    var onPick = deps.onPick || function () {};

    var open = false;
    var visible = [];
    var highlightedAt = 0;

    function entryRow(button) {
      var at = -1;
      for (var i = 0; i < visible.length; i++) {
        if (button.getAttribute("data-kind") === visible[i].kind &&
            button.getAttribute("data-id") === visible[i].id) { at = i; break; }
      }
      return at;
    }

    function paint() {
      while (host.firstChild) host.removeChild(host.firstChild);
      if (!visible.length) {
        var empty = doc.createElement("span");
        empty.className = "palette-empty";
        empty.textContent = t("palette.empty");
        host.appendChild(empty);
        return;
      }
      for (var i = 0; i < visible.length; i++) {
        host.appendChild(item(visible[i], i === highlightedAt));
      }
    }

    function item(row, current) {
      var button = doc.createElement("button");
      button.type = "button";
      button.className = "palette-item";
      button.setAttribute("data-kind", row.kind);
      button.setAttribute("data-id", row.id);
      if (row.marked) {
        /* Paint only: the marking is the dock's badge language, the
         * label stays the entry's only text. */
        button.classList.add("palette-marked", "palette-" + row.marked);
        button.title = t("dock.marked_" + row.marked + "_title");
      }
      if (current) button.classList.add("palette-current");
      var label = doc.createElement("span");
      label.className = "palette-label";
      label.textContent = row.label;
      button.appendChild(label);
      var desc = doc.createElement("span");
      desc.className = "palette-desc";
      desc.textContent = row.desc;
      button.appendChild(desc);
      button.addEventListener("click", function () {
        choose(row);
      });
      return button;
    }

    function choose(row) {
      if (!open) return;
      open = false;
      host.classList.add("hidden");
      /* The dock re-finds the row from its own model: only kind + id
       * travel, the action itself is the dock's activate(). */
      onPick(row.kind, row.id);
    }

    return {
      open: function () {
        visible = filterEntries(entries(), "");
        highlightedAt = 0;
        open = true;
        host.classList.remove("hidden");
        paint();
      },
      /* The composer's text after the leading «/»: re-filter without
       * rebuilding the page — closing never happens here. */
      input: function (query) {
        if (!open) return;
        visible = filterEntries(entries(), query);
        highlightedAt = 0;
        paint();
      },
      move: function (delta) {
        if (!open || !visible.length) return;
        highlightedAt += delta;
        if (highlightedAt < 0) highlightedAt = visible.length - 1;
        if (highlightedAt >= visible.length) highlightedAt = 0;
        paint();
      },
      highlighted: function () {
        return open ? (visible[highlightedAt] || null) : null;
      },
      pickHighlighted: function () {
        var row = visible[highlightedAt];
        if (open && row) choose(row);
      },
      close: function () {
        /* Dismissal sends nothing: only the panel closes. */
        open = false;
        host.classList.add("hidden");
      },
      isOpen: function () { return open; },
    };
  }

  var api = {
    paletteEntries: paletteEntries,
    filterEntries: filterEntries,
    createCommandPalette: createCommandPalette,
    foldSearchText: foldSearchText,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.CommandPalette = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
