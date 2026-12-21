/* PaneActions (P132-32) — capability-gated pane/tab action sheet.
 *
 * Consumes P132-31 routes:
 *   POST /pane/{id}/rename  {"label": str | null}
 *   POST /pane/{id}/close   {}
 *   POST /tab/{id}/rename   {"label": str}
 *   POST /tab/{id}/close    {}
 *
 * Invariants:
 *  - ZERO fetches at boot or before the operator submits an action.
 *  - Capability-gated strictly on mux.capabilities.supported: absent/false
 *    capabilities OMIT their action row (never disabled without reason).
 *  - Close is two-tap (arm + 2nd tap). Cancel, Escape, backdrop click, or
 *    closing the sheet NEVER sends POST .../close (fail-closed).
 *  - Tab rename rejects empty/whitespace labels client-side (0 POSTs).
 *    Pane rename supports setting a non-empty label (<=200 chars) or
 *    clearing via explicit Clear button / empty submit (label: null).
 *  - All server/user strings are painted strictly via textContent (zero
 *    HTML-parsing sinks in this file).
 */
(function (global) {
  "use strict";

  var LABEL_MAX = 200;
  var CAP_KEYS = {
    pane: { rename: "rename_pane", close: "close_pane" },
    tab: { rename: "rename_tab", close: "close_tab" },
  };

  /* ---- pure helpers (exported for tests/js) ---- */

  function hasCtrlChar(value) {
    for (var i = 0; i < value.length; i++) {
      var code = value.charCodeAt(i);
      if (code < 32 || code === 127) return true;
    }
    return false;
  }

  function supportedActions(kind, mux) {
    var map = CAP_KEYS[kind];
    if (!map) return { rename: false, close: false, known: false };
    var caps = mux && typeof mux === "object" ? mux.capabilities : null;
    var supported = caps && Array.isArray(caps.supported) ? caps.supported : null;
    if (!supported) return { rename: false, close: false, known: false };
    return {
      rename: supported.indexOf(map.rename) !== -1,
      close: supported.indexOf(map.close) !== -1,
      known: true,
    };
  }

  function validateRenameLabel(raw, kind) {
    var str = typeof raw === "string" ? raw : "";
    if (str.length > LABEL_MAX) return { ok: false, error: "too_long" };
    var clean = str.trim();
    if (!clean) {
      if (kind === "pane") return { ok: true, label: null, clearing: true };
      return { ok: false, error: "empty" };
    }
    if (hasCtrlChar(str)) return { ok: false, error: "invalid_chars" };
    return { ok: true, label: clean, clearing: false };
  }

  function encodeTargetId(id) {
    return encodeURIComponent(String(id == null ? "" : id));
  }

  function actionUrl(kind, id, verb) {
    var base = kind === "tab" ? "/tab/" : "/pane/";
    return base + encodeTargetId(id) + "/" + verb;
  }

  function mapErrorKey(status, detail) {
    if (status === 404) return "paneActions.err_not_found";
    if (status === 422) return "paneActions.err_invalid";
    if (status === 501) {
      if (detail === "clear_unsupported") return "paneActions.err_clear_unsupported";
      return "paneActions.err_unsupported";
    }
    if (status === 502) return "paneActions.err_mux";
    if (status === 401 || status === 403) return "paneActions.err_auth";
    if (!status) return "paneActions.err_network";
    return "paneActions.err_generic";
  }

  function clearChildren(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function makeEl(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  /* ---- DOM controller ---- */

  function createPaneActions(deps) {
    deps = deps || {};
    var t = deps.t || function (k) { return k; };
    var showToast = deps.showToast || function () {};
    var withDeviceAuth = deps.withDeviceAuth || function (o) { return o; };
    var maybeOfferPairing = deps.maybeOfferPairing || function () {};
    var getMux = deps.getMux || function () { return null; };
    var onMutated = deps.onMutated || function () {};
    var fetchFn = deps.fetch || function (url, opts) { return global.fetch(url, opts); };

    var backdrop = document.getElementById("pane-actions-backdrop");
    var sheet = document.getElementById("pane-actions-sheet");
    var titleEl = document.getElementById("pa-title");
    var targetEl = document.getElementById("pa-target-label");
    var closeSheetBtn = document.getElementById("pa-close-sheet");
    var bodyEl = document.getElementById("pa-body");

    var openState = false;
    var busy = false;
    var current = null;
    var armed = false;
    var closeErrorEl = null;
    var closeActionsEl = null;
    var closeStatusEl = null;
    var lastFocus = null;

    function isOpen() { return openState; }

    function setOpenDom(open) {
      if (!sheet || !backdrop) return;
      backdrop.classList.toggle("open", open);
      sheet.classList.toggle("open", open);
      if (open) sheet.removeAttribute("inert");
      else sheet.setAttribute("inert", "");
    }

    function disarmClose() {
      armed = false;
      renderCloseSection();
    }

    function closeInternal(fromHistory) {
      if (!openState) return;
      openState = false;
      busy = false;
      armed = false;
      current = null;
      closeErrorEl = null;
      closeActionsEl = null;
      closeStatusEl = null;
      setOpenDom(false);
      if (!fromHistory && global.history && global.history.state && global.history.state.herdrPaneActionsSheet) {
        try { global.history.back(); } catch (err) { /* noop */ }
      }
      if (lastFocus && typeof lastFocus.focus === "function") {
        try { lastFocus.focus({ preventScroll: true }); } catch (err) { /* noop */ }
      }
      lastFocus = null;
    }

    function close() { closeInternal(false); }
    function closeFromHistory() { closeInternal(true); }

    function setTextAlert(el, msg) {
      if (!el) return;
      el.textContent = msg || "";
      el.classList.toggle("hidden", !msg);
    }

    function parseJsonSafe(resp) {
      if (!resp || typeof resp.json !== "function") return Promise.resolve(null);
      return resp.json().then(function (data) { return data; }, function () { return null; });
    }

    function submitRename(rawValue, forceClear, inputEl, errEl, saveBtn, clearBtn) {
      if (busy || !current) return;
      var verdict = forceClear
        ? { ok: true, label: null, clearing: true }
        : validateRenameLabel(rawValue, current.kind);
      if (!verdict.ok) {
        var key = verdict.error === "too_long"
          ? "paneActions.err_too_long"
          : verdict.error === "invalid_chars"
            ? "paneActions.err_invalid_chars"
            : "paneActions.err_empty_tab";
        setTextAlert(errEl, t(key));
        return;
      }
      setTextAlert(errEl, "");
      busy = true;
      if (saveBtn) saveBtn.disabled = true;
      if (clearBtn) clearBtn.disabled = true;
      var snap = { kind: current.kind, id: current.id };
      var url = actionUrl(snap.kind, snap.id, "rename");
      fetchFn(url, withDeviceAuth({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label: verdict.label }),
      })).then(function (resp) {
        if (resp.status === 200) {
          close();
          showToast(t(verdict.clearing ? "paneActions.renamed_cleared" : "paneActions.renamed"), 3500);
          onMutated({ kind: snap.kind, verb: "rename", id: snap.id, label: verdict.label });
          return null;
        }
        maybeOfferPairing(resp);
        return parseJsonSafe(resp).then(function (data) {
          var detail = data && typeof data.detail === "string" ? data.detail : "";
          setTextAlert(errEl, t(mapErrorKey(resp.status, detail)));
          return null;
        });
      }).catch(function () {
        setTextAlert(errEl, t("paneActions.err_network"));
      }).then(function () {
        busy = false;
        if (saveBtn) saveBtn.disabled = false;
        if (clearBtn) clearBtn.disabled = false;
      });
    }

    function submitClose() {
      if (busy || !current || !armed) return;
      busy = true;
      setTextAlert(closeErrorEl, "");
      var confirmBtn = document.getElementById("pa-close-confirm");
      var cancelBtn = document.getElementById("pa-close-cancel");
      if (confirmBtn) confirmBtn.disabled = true;
      if (cancelBtn) cancelBtn.disabled = true;
      var snap = { kind: current.kind, id: current.id };
      var url = actionUrl(snap.kind, snap.id, "close");
      fetchFn(url, withDeviceAuth({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      })).then(function (resp) {
        if (resp.status === 200 || resp.status === 404) {
          close();
          showToast(t(snap.kind === "tab" ? "paneActions.closed_tab" : "paneActions.closed_pane"), 3500);
          onMutated({ kind: snap.kind, verb: "close", id: snap.id, status: resp.status });
          return null;
        }
        maybeOfferPairing(resp);
        return parseJsonSafe(resp).then(function (data) {
          var detail = data && typeof data.detail === "string" ? data.detail : "";
          armed = false;
          renderCloseSection();
          setTextAlert(closeErrorEl, t(mapErrorKey(resp.status, detail)));
          return null;
        });
      }).catch(function () {
        armed = false;
        renderCloseSection();
        setTextAlert(closeErrorEl, t("paneActions.err_network"));
      }).then(function () {
        busy = false;
      });
    }

    function renderCloseSection() {
      if (!closeActionsEl || !closeStatusEl || !current) return;
      clearChildren(closeActionsEl);
      if (!armed) {
        setTextAlert(closeStatusEl, "");
        var armBtn = makeEl(
          "button",
          "pa-btn pa-danger",
          t(current.kind === "tab" ? "paneActions.close_tab" : "paneActions.close_pane")
        );
        armBtn.id = "pa-close-arm";
        armBtn.type = "button";
        armBtn.addEventListener("click", function () {
          if (busy) return;
          armed = true;
          setTextAlert(closeErrorEl, "");
          renderCloseSection();
        });
        closeActionsEl.appendChild(armBtn);
        return;
      }
      var warnMsg;
      if (current.kind === "tab") {
        warnMsg = typeof current.paneCount === "number" && current.paneCount > 0
          ? t("paneActions.close_arm_tab_count", { name: current.label, n: current.paneCount })
          : t("paneActions.close_arm_tab", { name: current.label });
      } else {
        warnMsg = t("paneActions.close_arm_pane", { name: current.label });
      }
      setTextAlert(closeStatusEl, warnMsg);

      var confirmBtn = makeEl("button", "pa-btn pa-danger-confirm", t("paneActions.close_confirm"));
      confirmBtn.id = "pa-close-confirm";
      confirmBtn.type = "button";
      confirmBtn.addEventListener("click", submitClose);

      var cancelBtn = makeEl("button", "pa-btn pa-secondary", t("common.cancel"));
      cancelBtn.id = "pa-close-cancel";
      cancelBtn.type = "button";
      cancelBtn.addEventListener("click", function () {
        if (busy) return;
        disarmClose();
      });

      closeActionsEl.appendChild(confirmBtn);
      closeActionsEl.appendChild(cancelBtn);
    }

    function renderSheetContent() {
      if (!bodyEl || !current) return;
      clearChildren(bodyEl);
      if (titleEl) {
        titleEl.textContent = t(current.kind === "tab" ? "paneActions.title_tab" : "paneActions.title_pane");
      }
      if (targetEl) {
        targetEl.textContent = current.label;
      }

      var caps = supportedActions(current.kind, current.mux);
      if (!caps.rename && !caps.close) {
        var empty = makeEl("p", "pa-empty", t("paneActions.none_available"));
        empty.id = "pa-empty-notice";
        bodyEl.appendChild(empty);
        return;
      }

      if (caps.rename) {
        var renameSec = makeEl("div", "pa-section");
        renameSec.id = "pa-rename-section";

        var labelEl = makeEl("label", "pa-label", t("paneActions.rename_label"));
        labelEl.setAttribute("for", "pa-rename-input");
        renameSec.appendChild(labelEl);

        var inputEl = document.createElement("input");
        inputEl.id = "pa-rename-input";
        inputEl.className = "pa-input";
        inputEl.type = "text";
        inputEl.maxLength = LABEL_MAX;
        inputEl.autocomplete = "off";
        inputEl.value = current.label || "";
        renameSec.appendChild(inputEl);

        var errEl = makeEl("div", "pa-error hidden");
        errEl.id = "pa-rename-error";
        errEl.setAttribute("role", "alert");
        renameSec.appendChild(errEl);

        var btnRow = makeEl("div", "pa-btn-row");
        var saveBtn = makeEl("button", "pa-btn pa-primary", t("paneActions.rename_save"));
        saveBtn.id = "pa-rename-save";
        saveBtn.type = "button";

        var clearBtn = null;
        if (current.kind === "pane") {
          clearBtn = makeEl("button", "pa-btn pa-secondary", t("paneActions.rename_clear"));
          clearBtn.id = "pa-rename-clear";
          clearBtn.type = "button";
          clearBtn.addEventListener("click", function () {
            submitRename("", true, inputEl, errEl, saveBtn, clearBtn);
          });
        }

        saveBtn.addEventListener("click", function () {
          submitRename(inputEl.value, false, inputEl, errEl, saveBtn, clearBtn);
        });
        inputEl.addEventListener("keydown", function (ev) {
          if (ev.key === "Enter") {
            ev.preventDefault();
            submitRename(inputEl.value, false, inputEl, errEl, saveBtn, clearBtn);
          }
        });

        btnRow.appendChild(saveBtn);
        if (clearBtn) btnRow.appendChild(clearBtn);
        renameSec.appendChild(btnRow);
        bodyEl.appendChild(renameSec);
      }

      if (caps.close) {
        var closeSec = makeEl("div", "pa-section pa-section-close");
        closeSec.id = "pa-close-section";

        closeStatusEl = makeEl("div", "pa-warn hidden");
        closeStatusEl.id = "pa-close-warn";
        closeStatusEl.setAttribute("role", "status");
        closeSec.appendChild(closeStatusEl);

        closeActionsEl = makeEl("div", "pa-btn-row");
        closeSec.appendChild(closeActionsEl);

        closeErrorEl = makeEl("div", "pa-error hidden");
        closeErrorEl.id = "pa-close-error";
        closeErrorEl.setAttribute("role", "alert");
        closeSec.appendChild(closeErrorEl);

        bodyEl.appendChild(closeSec);
        renderCloseSection();
      }
    }

    function open(kind, target) {
      if (!sheet || !backdrop || !bodyEl) return;
      if (!target || !target.id) return;
      lastFocus = document.activeElement || null;
      current = {
        kind: kind === "tab" ? "tab" : "pane",
        id: String(target.id),
        label: target.label ? String(target.label) : String(target.id),
        paneCount: typeof target.paneCount === "number" ? target.paneCount : null,
        mux: target.mux || getMux() || null,
      };
      busy = false;
      armed = false;
      renderSheetContent();
      openState = true;
      setOpenDom(true);
      try {
        if (global.history && typeof global.history.pushState === "function") {
          global.history.pushState({ herdrPaneActionsSheet: true }, "");
        }
      } catch (err) { /* noop */ }
      if (closeSheetBtn && typeof closeSheetBtn.focus === "function") {
        try { closeSheetBtn.focus({ preventScroll: true }); } catch (err) { /* noop */ }
      }
    }

    function openPane(target) { open("pane", target); }
    function openTab(target) { open("tab", target); }

    if (closeSheetBtn) closeSheetBtn.addEventListener("click", close);
    if (backdrop) backdrop.addEventListener("click", close);

    return {
      open: open,
      openPane: openPane,
      openTab: openTab,
      close: close,
      closeFromHistory: closeFromHistory,
      isOpen: isOpen,
    };
  }

  var api = {
    createPaneActions: createPaneActions,
    supportedActions: supportedActions,
    validateRenameLabel: validateRenameLabel,
    encodeTargetId: encodeTargetId,
    actionUrl: actionUrl,
    mapErrorKey: mapErrorKey,
    LABEL_MAX: LABEL_MAX,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PaneActions = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
