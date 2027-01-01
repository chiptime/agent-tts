/* ToolCards — P132-43 (roadmap parity-132 U5): V2 tool / thinking cards
 * for #history-turns.
 *
 * Renders the structured `Turn.parts` P132-42 serves on /history as
 * collapsible cards next to the raw text span — never inside it, never
 * inside .reader-content:
 *
 *   .hturn
 *     .ht-role
 *     .ht-text          the ONLY search surface (history find)
 *     .hturn-cards      <- this module, a sibling of .ht-text
 *       .tcard[data-part-kind="tool"|"task"|"thinking"][data-status]
 *         button.tcard-toggle[aria-expanded="false"][aria-controls]
 *           .tcard-name .tcard-summary .tcard-counts(.tcard-add .tcard-del)
 *           .tcard-status[data-status]
 *         .tcard-body[hidden]
 *           .tcard-diff > span.diff-add|diff-del|diff-ctx
 *           .tcard-text | .tcard-truncated
 *     .reader-content   the karaoke / reader surface (never touched here)
 *
 * RULES
 *  - Every string that comes from a part is transcript DATA: it is written
 *    through textContent only. No HTML sink of any kind.
 *  - A card never receives a karaoke sentence anchor. The toggle is a
 *    <button> and a collapsed body is [hidden], the two shapes
 *    reader.readableReplay skips, so a replay never reads a card.
 *  - Collapsed by default (aria-expanded="false"); the >= 44px tap floor is
 *    CSS (.tcard-toggle min-height), proven in tests/browser/test_toolcards.py.
 *  - No network and no state beyond a per-document id counter: the module
 *    is pure enough to drive in Node against any document-like object
 *    (tests/js/toolcards.test.js).
 *
 * Served part shape (history_view._parts_payload): kind text|thinking|tool;
 * name, summary, path, text; status running|done|failed|denied; added,
 * removed; lines[{sign: "+"|"-"|"ctx", text}]; truncated, total_lines.
 * `text` parts render nothing here (their text is the turn's own text), so
 * a turn without tool/thinking parts gets NO .hturn-cards node.
 *
 * P132-49 (SubagentSheet) attaches through [data-part-kind="task"] and
 * [data-agent-id]: a tool call named Task/Agent (or a future kind:"task")
 * is a task card; data-agent-id appears only when the payload carries one.
 */
(function (root) {
  "use strict";

  /* Tool names that delegate to a subagent (Claude Code's Task, its Agent
   * spelling). P132-49 may extend this list. */
  var TASK_TOOL_NAMES = { task: true, agent: true };

  /* Per-document counter for the aria-controls ids: unique across every
   * render of every turn (history rows are rebuilt on prepend). */
  var seq = 0;

  function text(value) {
    return value == null ? "" : String(value);
  }

  function nonEmpty(value) {
    return typeof value === "string" && value.trim() !== "" ? value : null;
  }

  function countable(value) {
    return typeof value === "number" && isFinite(value) && value >= 0;
  }

  function defaultT(key, params) {
    var i18n = root.I18N;
    return i18n && typeof i18n.t === "function" ? i18n.t(key, params) : key;
  }

  /* ---- pure helpers (exported for tests) ------------------------------ */

  function isTaskPart(part) {
    if (!part || typeof part !== "object") return false;
    if (part.kind === "task") return true;
    if (part.kind !== "tool") return false;
    /* Own keys only: a tool may be called "constructor" or "__proto__",
     * which must never resolve through Object.prototype. */
    var key = text(part.name).trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(TASK_TOOL_NAMES, key);
  }

  /* The badge vocabulary: the server's `done` reads as `ok`; anything the
   * schema does not define is the honest unknown, `running` (same rule as
   * the server's tool_status). */
  function displayStatus(status) {
    if (status === "done") return "ok";
    if (status === "failed" || status === "denied" || status === "running") return status;
    return "running";
  }

  /* +N/−M: the served counters win (they stay complete when the server
   * clipped the rows); a missing counter is counted from the rows by sign;
   * no diff information at all → null (a Bash call is not a diff). */
  function diffCounts(part) {
    var servedAdded = countable(part.added);
    var servedRemoved = countable(part.removed);
    var lines = Array.isArray(part.lines) ? part.lines : [];
    if (!servedAdded && !servedRemoved && !lines.length) return null;
    var plus = 0;
    var minus = 0;
    for (var i = 0; i < lines.length; i++) {
      var row = lines[i];
      if (!row || typeof row !== "object") continue;
      if (row.sign === "+") plus++;
      else if (row.sign === "-") minus++;
    }
    return {
      added: servedAdded ? Math.floor(part.added) : plus,
      removed: servedRemoved ? Math.floor(part.removed) : minus,
    };
  }

  /* ---- DOM builders (textContent only) -------------------------------- */

  function make(doc, tag, className, content) {
    var el = doc.createElement(tag);
    if (className) el.className = className;
    if (content != null) el.textContent = content;
    return el;
  }

  /* Collapsible disclosure: the button toggles aria-expanded and the body's
   * hidden attribute together. The tap never bubbles into the history row. */
  function disclosure(doc, label) {
    var id = "tcard-" + (++seq) + "-body";
    var toggle = make(doc, "button", "tcard-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", id);
    toggle.appendChild(make(doc, "span", "tcard-name", label));
    var body = make(doc, "div", "tcard-body");
    body.id = id;
    body.setAttribute("hidden", "");
    toggle.addEventListener("click", function (event) {
      if (event && typeof event.stopPropagation === "function") event.stopPropagation();
      var open = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) body.removeAttribute("hidden");
      else body.setAttribute("hidden", "");
    });
    return { toggle: toggle, body: body };
  }

  function assemble(card, parts) {
    card.appendChild(parts.toggle);
    card.appendChild(parts.body);
    return card;
  }

  /* The file a tool touches, else its most descriptive input. */
  function summaryOf(part) {
    return nonEmpty(part.path) || nonEmpty(part.summary);
  }

  function renderTool(part, doc, t) {
    var task = isTaskPart(part);
    var status = displayStatus(part.status);
    var toolName = nonEmpty(part.name) ? part.name.trim() : "";
    var summary = summaryOf(part);
    var agentId = task ? nonEmpty(part.agent_id) : null;

    var card = make(doc, "div", "tcard tcard-tool" + (task ? " tcard-task" : ""));
    card.setAttribute("data-part-kind", task ? "task" : "tool");
    if (toolName) card.setAttribute("data-tool-name", toolName);
    if (agentId) card.setAttribute("data-agent-id", agentId.trim());
    card.setAttribute("data-status", status);

    var shell = disclosure(doc, task ? t("toolcards.task") : (toolName || t("toolcards.tool")));
    if (summary) shell.toggle.appendChild(make(doc, "span", "tcard-summary", summary));

    var counts = diffCounts(part);
    if (counts) {
      var wrap = make(doc, "span", "tcard-counts");
      wrap.appendChild(make(doc, "span", "tcard-add", "+" + counts.added));
      wrap.appendChild(doc.createTextNode(" "));
      wrap.appendChild(make(doc, "span", "tcard-del", "\u2212" + counts.removed));
      shell.toggle.appendChild(wrap);
    }

    var badge = make(doc, "span", "tcard-status", t("toolcards.status." + status));
    badge.setAttribute("data-status", status);
    shell.toggle.appendChild(badge);

    /* Body: the diff rows by sign (the sign stays visible in the text, so
     * the tint is never the only signal), else the tool's own summary. */
    var lines = Array.isArray(part.lines) ? part.lines : [];
    var diff = make(doc, "div", "tcard-diff");
    var painted = 0;
    for (var i = 0; i < lines.length; i++) {
      var row = lines[i];
      if (!row || typeof row !== "object") continue;
      var kind = row.sign === "+" ? "diff-add" : row.sign === "-" ? "diff-del" : "diff-ctx";
      var sign = row.sign === "+" ? "+" : row.sign === "-" ? "-" : " ";
      diff.appendChild(make(doc, "span", kind, sign + text(row.text)));
      painted++;
    }
    if (painted) {
      shell.body.appendChild(diff);
      var total = countable(part.total_lines) ? Math.floor(part.total_lines) : null;
      if (part.truncated === true && total !== null && total > painted) {
        shell.body.appendChild(make(doc, "span", "tcard-truncated",
          t("toolcards.more_lines", { n: total - painted })));
      }
    } else if (summary) {
      shell.body.appendChild(make(doc, "span", "tcard-text", summary));
    }
    return assemble(card, shell);
  }

  function renderThinking(part, doc, t) {
    var card = make(doc, "div", "tcard tcard-thinking");
    card.setAttribute("data-part-kind", "thinking");
    var shell = disclosure(doc, t("toolcards.thinking"));
    var value = nonEmpty(part.text);
    if (value) shell.body.appendChild(make(doc, "span", "tcard-text", value));
    return assemble(card, shell);
  }

  /* ---- public surface --------------------------------------------------- */

  /* One card for a part, or null when the part renders no card (text parts,
   * unknown kinds, garbage). opts.document / opts.t are injectable so the
   * module runs in Node; the browser defaults are the global document and
   * the I18N instance. */
  function renderCard(part, opts) {
    var o = opts || {};
    var doc = o.document || (typeof document !== "undefined" ? document : null);
    if (!doc) throw new Error("ToolCards: no document to build cards with");
    var t = typeof o.t === "function" ? o.t : defaultT;
    if (!part || typeof part !== "object") return null;
    if (part.kind === "thinking") return renderThinking(part, doc, t);
    if (part.kind === "tool" || part.kind === "task") return renderTool(part, doc, t);
    return null;
  }

  /* The .hturn-cards sibling container holding one card per renderable
   * part, in part order — or null when nothing renders, so a turn without
   * cards gains no node at all (P132-43 S5). */
  function renderCards(parts, opts) {
    if (!Array.isArray(parts) || !parts.length) return null;
    var o = opts || {};
    var doc = o.document || (typeof document !== "undefined" ? document : null);
    if (!doc) throw new Error("ToolCards: no document to build cards with");
    var t = typeof o.t === "function" ? o.t : defaultT;
    var cards = null;
    for (var i = 0; i < parts.length; i++) {
      var card = renderCard(parts[i], { document: doc, t: t });
      if (!card) continue;
      if (!cards) cards = make(doc, "div", "hturn-cards");
      cards.appendChild(card);
    }
    return cards;
  }

  var api = {
    renderCard: renderCard,
    renderCards: renderCards,
    isTaskPart: isTaskPart,
    displayStatus: displayStatus,
    diffCounts: diffCounts,
    TASK_TOOL_NAMES: TASK_TOOL_NAMES,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { ToolCards: api };
  }
  root.ToolCards = api;
})(typeof window !== "undefined" ? window : globalThis);
