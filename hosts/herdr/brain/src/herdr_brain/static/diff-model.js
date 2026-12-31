/* Diff model (P132-23) — PURE logic, no DOM.
 *
 * The whole diff model the «Ficheros» diff work builds on: a unified
 * diff parsed into rows with exact old/new line numbers, stable row
 * keys for comment anchoring, human line-range labels, the structured
 * markdown quote block handed to the agent composer, and the
 * side-by-side pairing for the split view. Nothing here touches the
 * DOM: cockpit.js (P132-24/25/27/28) owns fetching and painting.
 *
 * The same discipline as files.js / send-track.js: every function is
 * pure, so tests/js can pin the behaviour without a browser.
 *
 * Oracle parity with Collie 1.32.4: web/src/lib/unified-diff.ts
 * (parser numbering), web/src/lib/diff-comments.ts (row key, line
 * label, quote block) and web/src/components/changes-view.tsx
 * (splitLines pairing, diffHasTwoSides). Deltas, all deliberate:
 * file headers, rename/binary notices and `\ No newline at end of
 * file` markers are kept as "meta" rows (the oracle drops them) so
 * the diff view can surface them; numbering never advances on them.
 */
(function (global) {
  "use strict";

  /* @@ -old[,count] +new[,count] @@ optional section heading. */
  var HUNK_RE = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/;

  /* Parse git's raw unified diff text into rows.
   *
   * Row shapes (uniform, as P132-24/25/27 consume them):
   *   {kind: "hunk", oldNo: <old start>, newNo: <new start>, text: header line}
   *   {kind: "add"|"del"|"ctx", oldNo, newNo, text} — null on the absent gutter
   *   {kind: "meta", oldNo: null, newNo: null, text} — file headers (diff --git,
   *     index, ---, +++, rename/mode lines, Binary files …, GIT binary patch
   *     payload) and `\ No newline at end of file`; counters never advance.
   *
   * A blank line inside a hunk is a context row whose leading space an
   * editor or transport trimmed (oracle behaviour). Returns
   * {rows, added, removed, maxLineNo}; maxLineNo counts code rows only,
   * so the view can size both gutters once. */
  function parseUnifiedDiff(text) {
    var rows = [];
    var added = 0;
    var removed = 0;
    var maxLineNo = 0;
    var oldNo = 0;
    var newNo = 0;
    var inHunk = false;

    var lines = String(text == null ? "" : text).split("\n");
    /* A trailing newline leaves one empty string that is not a row. */
    if (lines.length > 0 && lines[lines.length - 1] === "") lines.pop();

    for (var i = 0; i < lines.length; i += 1) {
      var line = lines[i];
      var hunk = HUNK_RE.exec(line);
      if (hunk) {
        oldNo = Number(hunk[1]);
        newNo = Number(hunk[2]);
        inHunk = true;
        rows.push({ kind: "hunk", oldNo: oldNo, newNo: newNo, text: line });
        continue;
      }
      /* A new file section ends the current hunk; its header lines are meta. */
      if (line.indexOf("diff --git ") === 0) {
        inHunk = false;
        rows.push({ kind: "meta", oldNo: null, newNo: null, text: line });
        continue;
      }
      if (!inHunk) {
        /* Between files: header lines, binary notices, GIT binary patch payload. */
        rows.push({ kind: "meta", oldNo: null, newNo: null, text: line });
        continue;
      }
      var sign = line.charAt(0);
      var body = line.slice(1);
      if (sign === "+") {
        rows.push({ kind: "add", oldNo: null, newNo: newNo, text: body });
        if (newNo > maxLineNo) maxLineNo = newNo;
        newNo += 1;
        added += 1;
      } else if (sign === "-") {
        rows.push({ kind: "del", oldNo: oldNo, newNo: null, text: body });
        if (oldNo > maxLineNo) maxLineNo = oldNo;
        oldNo += 1;
        removed += 1;
      } else if (sign === "\\") {
        /* `\ No newline at end of file` attaches to the row above it. */
        rows.push({ kind: "meta", oldNo: null, newNo: null, text: line });
      } else {
        rows.push({ kind: "ctx", oldNo: oldNo, newNo: newNo, text: sign === " " ? body : line });
        if (oldNo > maxLineNo) maxLineNo = oldNo;
        if (newNo > maxLineNo) maxLineNo = newNo;
        oldNo += 1;
        newNo += 1;
      }
    }
    return { rows: rows, added: added, removed: removed, maxLineNo: maxLineNo };
  }

  /* A row key anchored to the line's coordinates (kind, oldNo, newNo) and text,
   * so a poll that re-parses an unchanged diff yields the same keys and a
   * selection never drifts with the row's index, while identical line text at
   * different positions still stays distinct (collie diff-comments.ts oracle). */
  function diffRowKey(row) {
    return row.kind + ":" + (row.oldNo == null ? "" : row.oldNo) + ":" +
      (row.newNo == null ? "" : row.newNo) + ":" + row.text;
  }

  /* Concise human/agent line ranges for selected rows, e.g. "+12",
   * "+12–15", "-3, +3–4", "+2, +10". Adds label their new-side number,
   * deletions their old-side one (collie formatDiffLineLabel oracle). */
  function lineLabel(rows) {
    var ranges = [];
    for (var i = 0; i < rows.length; i += 1) {
      var row = rows[i];
      var sign = row.newNo !== null && row.newNo !== undefined ? "+" : "-";
      var no = row.newNo != null ? row.newNo : (row.oldNo != null ? row.oldNo : 1);
      var prev = ranges.length > 0 ? ranges[ranges.length - 1] : null;
      if (prev !== null && prev.sign === sign && no === prev.end + 1) {
        prev.end = no;
      } else {
        ranges.push({ sign: sign, start: no, end: no });
      }
    }
    var parts = [];
    for (var k = 0; k < ranges.length; k += 1) {
      var r = ranges[k];
      parts.push(r.start === r.end ? r.sign + r.start : r.sign + r.start + "–" + r.end);
    }
    return parts.join(", ");
  }

  /* `engine/` or `engine/`-with-trailing-slash prefixes the path; the
   * repo "." or an absent one means the bare path (collie displayDiffPath). */
  function displayPath(repo, path) {
    return repo && repo !== "." ? repo.replace(/\/+$/, "") + "/" + path : path;
  }

  /* The quoted diff lines with their +/-/space prefix captured at
   * selection time (collie captureDiffLines oracle). */
  function captureDiffLines(rows) {
    var out = [];
    for (var i = 0; i < rows.length; i += 1) {
      var row = rows[i];
      var sign = row.kind === "add" ? "+" : row.kind === "del" ? "-" : " ";
      out.push(sign + row.text);
    }
    return out;
  }

  /* Format a diff comment into the structured markdown quote block the
   * composer inserts: the header line, the quoted diff lines, then the
   * operator's note (collie formatDiffComment oracle). Plain text in,
   * plain text out — callers render it via textContent, never as HTML. */
  function formatComment(comment) {
    var path = displayPath(comment.repo, comment.path);
    var label = lineLabel(comment.rows || []);
    var captured = captureDiffLines(comment.rows || []);
    var quote = [];
    for (var i = 0; i < captured.length; i += 1) {
      quote.push(captured[i] === "" ? ">" : "> " + captured[i]);
    }
    return "> `" + path + "` (" + label + ")\n" + quote.join("\n") + "\n\n" +
      String(comment.note == null ? "" : comment.note).trim();
  }

  /* The rows of a unified diff as side-by-side lines: a context row on
   * both sides, a run of removed rows beside the run of added rows that
   * follows it, row by row, and a hunk or meta row across both. Values
   * are indexes into `rows` (null: nothing that side), so comment keys
   * computed for the unified view serve this one too (collie oracle,
   * changes-view.tsx splitLines). */
  function splitLines(rows) {
    var out = [];
    var i = 0;
    while (i < rows.length) {
      var kind = rows[i].kind;
      if (kind === "hunk" || kind === "meta") {
        out.push({ kind: "full", i: i });
        i += 1;
        continue;
      }
      if (kind === "ctx") {
        out.push({ kind: "pair", left: i, right: i });
        i += 1;
        continue;
      }
      var dels = [];
      while (i < rows.length && rows[i].kind === "del") dels.push(i++);
      var adds = [];
      while (i < rows.length && rows[i].kind === "add") adds.push(i++);
      var n = dels.length > adds.length ? dels.length : adds.length;
      for (var k = 0; k < n; k += 1) {
        out.push({ kind: "pair", left: k < dels.length ? dels[k] : null, right: k < adds.length ? adds[k] : null });
      }
    }
    return out;
  }

  /* Whether a diff has an old side and a new side to set beside each
   * other: a new or a deleted file has only one (collie oracle). */
  function diffHasTwoSides(rows) {
    var hasCtx = false;
    var hasDel = false;
    var hasAdd = false;
    for (var i = 0; i < rows.length; i += 1) {
      var kind = rows[i].kind;
      if (kind === "ctx") hasCtx = true;
      else if (kind === "del") hasDel = true;
      else if (kind === "add") hasAdd = true;
    }
    return hasCtx || (hasDel && hasAdd);
  }

  /* ---- P132-28: syntax tokens for diff code lines -------------------
   * The vanilla highlighter (files.js highlightLine) returns an HTML
   * string: whitelisted `<span class="tok-x">` wrappers around
   * entity-escaped text. Diff text is untrusted, so the painter never
   * assigns that string to an HTML sink. highlightTokens turns it into
   * {cls, text} pairs — entities decoded, classes whitelisted — that
   * cockpit.js renders with createElement + textContent only. A stray
   * "<" that is not a highlighter span comes back as the character "<",
   * and the tokens always concatenate back to the original line. */

  var TOKEN_CLASSES = { cmt: 1, key: 1, str: 1, kwd: 1, val: 1, num: 1, fn: 1 };
  var SPAN_OPEN_RE = /^<span class="tok-([a-z]+)">/;

  /* Diffs rendering more rows than this paint as plain text: the
   * tokenizer is a seven-way regex per line and a huge patch must not
   * stall a phone (collie diff-highlight.ts oracle). */
  var SYNTAX_MAX_LINES = 2000;

  function overSyntaxCap(rowCount) {
    return Number(rowCount) > SYNTAX_MAX_LINES;
  }

  /* The highlighter language for a diff's file path, or null when the
   * path has no known language (plain text paints without tokens). */
  function diffSyntaxLang(path, detectLanguage) {
    var lang = typeof detectLanguage === "function" ? detectLanguage(path) : "plain";
    return lang && lang !== "plain" ? lang : null;
  }

  /* The inverse of files.js escapeHtml: `&amp;` last, so an escaped
   * entity literal (`&amp;lt;`) comes back as `&lt;`, not as `<`. */
  function decodeEntities(text) {
    return text.replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/&amp;/g, "&");
  }

  function highlightTokens(line, lang, highlightLine) {
    var text = line == null ? "" : String(line);
    if (!text || typeof highlightLine !== "function") return [{ cls: "", text: text }];
    var html = String(highlightLine(text, lang) || "");
    var out = [];
    function push(cls, chunk) {
      if (!chunk) return;
      var prev = out.length > 0 ? out[out.length - 1] : null;
      if (prev && prev.cls === cls) prev.text += chunk;
      else out.push({ cls: cls, text: chunk });
    }
    var i = 0;
    while (i < html.length) {
      var lt = html.indexOf("<", i);
      if (lt === -1) {
        push("", decodeEntities(html.slice(i)));
        break;
      }
      if (lt > i) push("", decodeEntities(html.slice(i, lt)));
      var open = SPAN_OPEN_RE.exec(html.slice(lt));
      var close = open ? html.indexOf("</span>", lt) : -1;
      if (open && close !== -1) {
        push(TOKEN_CLASSES[open[1]] ? "tok-" + open[1] : "",
          decodeEntities(html.slice(lt + open[0].length, close)));
        i = close + "</span>".length;
      } else {
        /* Not a highlighter span: keep the "<" as text, never markup. */
        push("", "<");
        i = lt + 1;
      }
    }
    return out.length > 0 ? out : [{ cls: "", text: text }];
  }

  var api = {
    parseUnifiedDiff: parseUnifiedDiff,
    diffRowKey: diffRowKey,
    lineLabel: lineLabel,
    displayPath: displayPath,
    captureDiffLines: captureDiffLines,
    formatComment: formatComment,
    splitLines: splitLines,
    diffHasTwoSides: diffHasTwoSides,
    SYNTAX_MAX_LINES: SYNTAX_MAX_LINES,
    overSyntaxCap: overSyntaxCap,
    diffSyntaxLang: diffSyntaxLang,
    highlightTokens: highlightTokens,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.DiffModel = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
