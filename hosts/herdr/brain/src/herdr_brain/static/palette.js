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

  /* Project/user `.claude/commands` rows from GET /operator/claude-commands.
   * Each row carries { name, description, argument_hint, scope }. Pure —
   * zero DOM, zero network. Rendered downstream via textContent only. */
  function projectCommandEntries(rows) {
    if (!Array.isArray(rows)) return [];
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      if (!row || typeof row !== "object" || typeof row.name !== "string" || !row.name) continue;
      var hint = typeof row.argument_hint === "string" ? row.argument_hint.trim() : "";
      var description = typeof row.description === "string" ? row.description.trim() : "";
      var desc = description;
      if (hint) {
        desc = desc ? (desc + " " + hint) : hint;
      }
      var scope = row.scope === "user" ? "user" : "project";
      out.push({
        kind: "project_cmd",
        id: row.name,
        label: "/" + row.name,
        desc: desc,
        argumentHint: hint,
        scope: scope,
        marked: null,
      });
    }
    return out;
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
    var lastQuery = "";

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
      var prevKind = null;
      for (var i = 0; i < visible.length; i++) {
        var row = visible[i];
        if (row.kind === "project_cmd" && prevKind !== "project_cmd") {
          var section = doc.createElement("div");
          section.className = "palette-section";
          section.setAttribute("role", "presentation");
          section.textContent = t("palette.section_project");
          host.appendChild(section);
        }
        host.appendChild(item(row, i === highlightedAt));
        prevKind = row.kind;
      }
    }

    function item(row, current) {
      var button = doc.createElement("button");
      button.type = "button";
      button.className = "palette-item";
      button.setAttribute("data-kind", row.kind);
      button.setAttribute("data-id", row.id);
      if (row.scope) {
        button.setAttribute("data-scope", row.scope);
      }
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
      if (row.kind === "project_cmd") {
        var badge = doc.createElement("span");
        badge.className = "palette-badge";
        badge.textContent = t(row.scope === "user" ? "palette.scope_user" : "palette.scope_project");
        button.appendChild(badge);
      }
      button.addEventListener("click", function () {
        choose(row);
      });
      return button;
    }

    function choose(row) {
      if (!open) return;
      open = false;
      host.classList.add("hidden");
      /* The dock re-finds the row from its own model: kind + id travel,
       * and project_cmd callers read the optional row.argumentHint. */
      onPick(row.kind, row.id, row);
    }

    return {
      open: function () {
        lastQuery = "";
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
        lastQuery = query;
        visible = filterEntries(entries(), query);
        highlightedAt = 0;
        paint();
      },
      /* Re-filter the active query after async project commands arrive. */
      refresh: function () {
        if (!open) return;
        visible = filterEntries(entries(), lastQuery);
        if (highlightedAt >= visible.length) {
          highlightedAt = visible.length ? visible.length - 1 : 0;
        }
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
    projectCommandEntries: projectCommandEntries,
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
