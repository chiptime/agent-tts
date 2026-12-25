/* pathlinks.js (P132-39, roadmap parity-132 U1) — PURE file-path
 * detector, no DOM. Port of the Collie 1.32.4 detector
 * `web/src/lib/file-paths.ts` (findFilePaths half): the file paths an
 * agent prints in prose or terminal output, with the `:12` / `:12:5`
 * line suffixes it may add. cockpit.js (P132-41) asks this module
 * where a candidate path is, verifies the batch against the server
 * (`POST /workspace/exist`), and only then turns spans into buttons;
 * nothing here touches the DOM or the network.
 *
 * WHAT COUNTS AS A PATH
 *
 * Plain text is dense with dotted and slashed tokens that are not
 * files: `and/or`, `e.g.`, `1.2.3`, `example.com`, `process.env`,
 * `foo.map(...)`. A tap on one of them must not open an empty files
 * tab, so the rules lean towards text:
 *
 *   - A path needs a folder part (`a/b.ts`, `./x`, `~/x`, `/x`); with
 *     no explicit start (`/`, `~/`, `./`, `../`) it also needs an
 *     extension, so `and/or` stays a word.
 *   - An extension is 1 to 8 letters or digits with at least one
 *     letter, so `1.2.3` has none.
 *   - A token with no folder part is not a file when it reads as code
 *     or a host: a known object (`process.env`), a member that is
 *     code (`.map`, `.length`) or a top-level domain (`example.com`).
 *   - A version (`1.2.3`, `v20.1.0`) is not a path: the part before
 *     the extension needs a letter.
 *   - A path whose first folder is a domain (`github.com/a/b`) is an
 *     address, not a file.
 *   - Nothing inside a `://` run is a file path.
 *   - `name.ext(` is a call, except `Name.tsx(12,5)`, which is a line
 *     and a column.
 *   - A suffix `:12`, `:12:5` or `(12,5)` is a line and an optional
 *     column.
 *   - A line longer than MAX_SCAN_CHARS is not prose with paths in it
 *     (a minified bundle): left alone, intact.
 */
(function (global) {
  "use strict";

  /** A line longer than this is not prose with paths in it. */
  var MAX_SCAN_CHARS = 8192;

  /* What a name is made of: letters, digits, the marks that complete
   * them, and `_`. */
  var NAME = "\\p{L}\\p{N}\\p{M}_";

  /* One path, then an optional line suffix. The look-behind keeps a
   * path from starting inside a word, a longer path, a `C:` drive, a
   * `\` path or a URL scheme; the look-ahead keeps it from ending
   * inside one. The name's own character class has no `:` and no `(`,
   * so the suffix is never swallowed. */
  var PATH_SOURCE =
    "(?<![" + NAME + "/.@~:\\\\-])" +
    "((?:~/|\\.{1,2}/|/)?(?:[" + NAME + "@.+-]+/)*[" + NAME + "@+.-][" + NAME + "@.+-]*)" +
    "(?::(\\d+)(?::(\\d+))?|\\((\\d+)(?:,\\s?(\\d+))?\\))?" +
    "(?![" + NAME + "/\\\\])";

  /* Global, for a scan over a run of text. A fresh one per call, so
   * `lastIndex` is never shared. */
  function pathScanner() {
    return new RegExp(PATH_SOURCE, "gu");
  }

  /* `name.ext(` after a path: a call. `(12)` and `(12,5)` were taken
   * as a line suffix already. */
  var CALL_AFTER = /\s*\(/y;

  var EXTENSION = /\.([A-Za-z0-9]{1,8})$/;

  /* The first part of a dotted token that makes it code, not a file:
   * `process.env`, `fs.readFile`. */
  var CODE_OBJECTS = new Set([
    "process", "Math", "JSON", "console", "Object", "Array", "Promise", "Number", "String", "Date",
    "Reflect", "Symbol", "Intl", "window", "document", "navigator", "location", "globalThis", "this",
    "self", "import", "module", "exports", "require", "os", "sys", "fs", "path", "util", "crypto",
    "http", "https", "url", "req", "res", "ctx", "event", "err", "e", "React", "Bun", "Deno", "vi",
    "expect", "jest", "np", "pd", "torch", "tf",
  ]);

  /* An extension that is a member, not a file type: `items.map`,
   * `p.then`, `list.length`. */
  var CODE_MEMBERS = new Set([
    "map", "then", "length", "filter", "forEach", "push", "pop", "shift", "catch", "finally", "bind",
    "call", "apply", "exec", "split", "join", "slice", "splice", "keys", "values", "entries",
    "current", "props", "state", "value", "error", "warn", "info", "debug", "random", "floor", "ceil",
    "round", "max", "min", "abs", "parse", "assign", "freeze", "from", "isArray", "all", "race",
    "resolve", "reject", "readFile", "exists", "test", "only", "skip", "each", "mock", "fn", "default", "prototype", "name", "id", "type",
    "size", "get", "set", "has", "add", "delete", "clear", "find", "some", "every", "reduce", "sort",
    "includes", "indexOf", "trim", "replace", "match", "toString",
  ]);

  /* Top-level domains an agent prints: `example.com` and
   * `github.com/a/b` are addresses. */
  var DOMAIN_ENDINGS = new Set([
    "com", "org", "net", "io", "dev", "app", "ai", "co", "de", "uk", "eu", "me", "gg", "xyz", "info",
    "edu", "gov", "tv", "ly", "us", "cloud", "page", "site",
  ]);

  /* The extension of a path's last name, or null: 1 to 8 letters or
   * digits, at least one letter. */
  function extensionOf(path) {
    var name = path.slice(path.lastIndexOf("/") + 1);
    var m = EXTENSION.exec(name);
    if (m === null || !/[A-Za-z]/.test(m[1])) return null;
    /* `.` alone before the extension is a dot-file (`.env`), which is
     * a name with no extension, but still a file: it counts as having
     * one, the way `a/.env` reads to a person. */
    return m[1];
  }

  /* Whether the path opens with an explicit start: `/`, `~/`, `./`
   * or `../`. */
  function hasStart(path) {
    return (
      path.indexOf("/") === 0 ||
      path.indexOf("~/") === 0 ||
      path.indexOf("./") === 0 ||
      path.indexOf("../") === 0
    );
  }

  /* A token with no folder part that reads as code or as a host. A
   * dot-file (`.env`, `.gitignore`) is a file unless its name is a
   * member (`.map`, `.then`), which is how a method is written in
   * prose. */
  function isCodeName(path) {
    var dot = path.indexOf(".");
    if (dot > 0 && CODE_OBJECTS.has(path.slice(0, dot))) return true;
    var last = path.slice(path.lastIndexOf(".") + 1);
    return CODE_MEMBERS.has(last) || DOMAIN_ENDINGS.has(last.toLowerCase());
  }

  /* A first folder that is a host name: `github.com/` or
   * `docs.example.org/`. */
  function startsWithDomain(path) {
    if (hasStart(path)) return false;
    var first = path.slice(0, path.indexOf("/"));
    var dot = first.lastIndexOf(".");
    return dot > 0 && DOMAIN_ENDINGS.has(first.slice(dot + 1).toLowerCase());
  }

  /* Whether a printed token is a path, by the rules in the header. */
  function isPath(path) {
    if (path === "" || path.slice(-1) === "/" || path === "." || path === "..") return false;
    var folder = path.indexOf("/") !== -1;
    var ext = extensionOf(path);
    if (!folder && (ext === null || isCodeName(path))) return false;
    if (folder && ext === null && !hasStart(path)) return false;
    /* A version or a number: the part before the extension holds no
     * letter at all. A dot-file (`.env`) is all extension, so its
     * whole name is the stem. */
    var cut = ext === null ? path : path.slice(0, -(ext.length + 1));
    var stem = cut === "" || cut.slice(-1) === "/" ? path : cut;
    if (!/\p{L}/u.test(stem)) return false;
    if (folder && startsWithDomain(path)) return false;
    return true;
  }

  /* Trailing dots belong to the sentence, not the path: `see src/a.ts.` */
  function trimDots(path) {
    var end = path.length;
    while (end > 1 && path.charAt(end - 1) === ".") end--;
    return path.slice(0, end);
  }

  /* The runs of `text` that hold `://`, each from the whitespace
   * before to the whitespace after. */
  function addressRuns(text) {
    var runs = [];
    var end = 0;
    for (var at = text.indexOf("://"); at !== -1; at = text.indexOf("://", end)) {
      var start = at;
      while (start > end && !/\s/.test(text.charAt(start - 1))) start--;
      end = at + 3;
      while (end < text.length && !/\s/.test(text.charAt(end))) end++;
      runs.push([start, end]);
    }
    return runs;
  }

  /* A line or a column as a number, or undefined for none, zero, or
   * one past any real file. */
  function positive(digits) {
    if (digits === undefined) return undefined;
    var n = Number(digits);
    return Number.isSafeInteger(n) && n > 0 ? n : undefined;
  }

  /* Sets `line` and `col` on `found` from one match's suffix groups,
   * each only when present. */
  function addLine(found, m) {
    var line = positive(m[2] !== undefined ? m[2] : m[4]);
    if (line === undefined) return found;
    found.line = line;
    var col = positive(m[3] !== undefined ? m[3] : m[5]);
    if (col !== undefined) found.col = col;
    return found;
  }

  /* Every file path in a run of plain text, in order, never
   * overlapping. Each match is `{start, end, raw, path, line?, col?}`:
   * `start`/`end`/`raw` cover the printed path AND its line suffix;
   * `line`/`col` exist only when a positive suffix named them. */
  function findPaths(text) {
    if (typeof text !== "string" || text.length > MAX_SCAN_CHARS || text.indexOf("/") === -1) {
      return [];
    }
    var runs = addressRuns(text);
    var found = [];
    var run = 0;
    var scanner = pathScanner();
    var m;
    while ((m = scanner.exec(text)) !== null) {
      var index = m.index;
      while (run < runs.length && runs[run][1] <= index) run++;
      if (run < runs.length && runs[run][0] <= index) continue;
      var printed = m[1];
      var path = trimDots(printed);
      /* An HTML closing tag (`</b>`, `</div>`, `</script>`) is not a
       * root-absolute file path. */
      if (index > 0 && text.charAt(index - 1) === "<" && path.charAt(0) === "/") continue;
      if (!isPath(path)) continue;
      var suffixed = m[2] !== undefined || m[4] !== undefined;
      /* Dots trimmed off the end leave the suffix behind them
       * unreadable (`a.ts.:3`): no match then. */
      if (suffixed && path !== printed) continue;
      var end = suffixed ? index + m[0].length : index + path.length;
      CALL_AFTER.lastIndex = end;
      if (!suffixed && CALL_AFTER.test(text)) continue;
      var at = { start: index, end: end, raw: text.slice(index, end), path: path };
      found.push(suffixed ? addLine(at, m) : at);
      /* A zero-width match would loop forever; the grammar above
       * always consumes at least one name char, but stay honest. */
      if (m[0].length === 0) scanner.lastIndex++;
    }
    return found;
  }

  /* The candidates for one verification batch: the matches deduped by
   * `path` (first occurrence wins, order preserved — the shape
   * `POST /workspace/exist` consumes) and capped at `maxPaths`
   * (default 64, the endpoint's own bound). */
  function uniquePaths(matches, maxPaths) {
    var cap = typeof maxPaths === "number" && isFinite(maxPaths) && maxPaths >= 0 ? maxPaths : 64;
    var seen = new Set();
    var out = [];
    var list = Array.isArray(matches) ? matches : [];
    for (var i = 0; i < list.length; i++) {
      var match = list[i];
      if (!match || !match.path || seen.has(match.path)) continue;
      seen.add(match.path);
      out.push(match);
      if (out.length >= cap) break;
    }
    return out;
  }

  /* Split plain text into ordered text/link segments using only paths
   * present in `verified` (a Set or plain boolean map). Non-verified
   * matches remain plain text; concatenating every segment's `.text`
   * always reproduces `text` verbatim. Zero DOM. */
  function buildSegments(text, verified) {
    if (typeof text !== "string" || !text) return [];
    var has = function (p) {
      if (!verified) return false;
      if (typeof verified.has === "function") return verified.has(p);
      return verified[p] === true;
    };
    var matches = findPaths(text);
    if (!matches.length) return [{ type: "text", text: text }];
    var segments = [];
    var offset = 0;
    for (var i = 0; i < matches.length; i++) {
      var m = matches[i];
      if (!has(m.path)) continue;
      if (m.start > offset) {
        segments.push({ type: "text", text: text.slice(offset, m.start) });
      }
      var seg = { type: "link", text: m.raw, path: m.path };
      if (m.line !== undefined) seg.line = m.line;
      if (m.col !== undefined) seg.col = m.col;
      segments.push(seg);
      offset = m.end;
    }
    if (!segments.length) return [{ type: "text", text: text }];
    if (offset < text.length) {
      segments.push({ type: "text", text: text.slice(offset) });
    }
    return segments;
  }

  /* Pure batched verifier with per-pane cache and epoch guard.
   * - Emits ZERO fetches when `paths` has no uncached candidates.
   * - Sends at most `maxBatch` (default 64) unique paths per request.
   * - Discards stale responses when `reset()` or a pane switch bumps epoch. */
  function createVerifier(options) {
    var opts = options || {};
    var fetchExist = opts.fetchExist;
    var onUpdate = typeof opts.onUpdate === "function" ? opts.onUpdate : function () {};
    var maxBatch = typeof opts.maxBatch === "number" && opts.maxBatch > 0 ? Math.floor(opts.maxBatch) : 64;
    var debounceMs = typeof opts.debounceMs === "number" && opts.debounceMs >= 0 ? opts.debounceMs : 20;

    var currentPane = null;
    var epoch = 0;
    var cache = new Map();     // path -> true | false
    var inflight = new Set();  // path currently requested
    var queued = [];           // unique uncached paths waiting for flush
    var queuedSet = new Set();
    var timer = null;

    function clearTimer() {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    }

    function reset(paneId) {
      clearTimer();
      epoch += 1;
      currentPane = paneId === undefined ? null : paneId;
      cache = new Map();
      inflight = new Set();
      queued = [];
      queuedSet = new Set();
    }

    function lookup(paneId, path) {
      if (paneId !== currentPane) return undefined;
      return cache.has(path) ? cache.get(path) : undefined;
    }

    function verifiedSet(paneId) {
      var out = new Set();
      if (paneId !== currentPane) return out;
      cache.forEach(function (exists, path) {
        if (exists === true) out.add(path);
      });
      return out;
    }

    function flush() {
      clearTimer();
      if (!queued.length || typeof fetchExist !== "function" || currentPane === null) {
        return Promise.resolve();
      }
      var batchList = queued.slice();
      queued = [];
      queuedSet = new Set();
      var reqPane = currentPane;
      var reqEpoch = epoch;
      var chunks = [];
      for (var i = 0; i < batchList.length; i += maxBatch) {
        var chunk = batchList.slice(i, i + maxBatch);
        for (var j = 0; j < chunk.length; j++) inflight.add(chunk[j]);
        chunks.push(chunk);
      }
      return Promise.all(chunks.map(function (chunk) {
        return Promise.resolve()
          .then(function () { return fetchExist(reqPane, chunk); })
          .then(function (existsList) {
            if (reqEpoch !== epoch || reqPane !== currentPane) return false;
            var found = new Set(Array.isArray(existsList) ? existsList : []);
            var changed = false;
            for (var k = 0; k < chunk.length; k++) {
              var p = chunk[k];
              inflight.delete(p);
              var isHit = found.has(p);
              if (cache.get(p) !== isHit) {
                cache.set(p, isHit);
                if (isHit) changed = true;
              }
            }
            return changed;
          })
          .catch(function () {
            if (reqEpoch !== epoch || reqPane !== currentPane) return false;
            for (var k = 0; k < chunk.length; k++) {
              var p = chunk[k];
              inflight.delete(p);
              cache.set(p, false);
            }
            return false;
          });
      })).then(function (results) {
        if (reqEpoch !== epoch || reqPane !== currentPane) return;
        for (var r = 0; r < results.length; r++) {
          if (results[r]) {
            onUpdate(reqPane);
            return;
          }
        }
      });
    }

    function ensure(paneId, paths) {
      if (!paneId) return false;
      if (paneId !== currentPane) reset(paneId);
      if (!Array.isArray(paths) || !paths.length) return false;
      var added = false;
      for (var i = 0; i < paths.length; i++) {
        var p = paths[i];
        if (typeof p !== "string" || !p) continue;
        if (cache.has(p) || inflight.has(p) || queuedSet.has(p)) continue;
        queuedSet.add(p);
        queued.push(p);
        added = true;
      }
      if (!added) return false;
      if (timer === null) {
        timer = setTimeout(function () { flush(); }, debounceMs);
      }
      return true;
    }

    return {
      ensure: ensure,
      flush: flush,
      reset: reset,
      lookup: lookup,
      verifiedSet: verifiedSet,
    };
  }

  var api = {
    MAX_SCAN_CHARS: MAX_SCAN_CHARS,
    findPaths: findPaths,
    uniquePaths: uniquePaths,
    buildSegments: buildSegments,
    createVerifier: createVerifier,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { PathLinks: api };
  }
  global.PathLinks = api;
})(typeof window !== "undefined" ? window : globalThis);
