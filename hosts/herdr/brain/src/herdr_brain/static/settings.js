/* Ajustes appearance controls (S4, doc 09) — own conception.
 *
 * Per-device settings in localStorage, one JSON blob next to the
 * pre-existing theme key (the theme stays where it was: app.js owns
 * applyTheme because the mermaid viewer and the theme-color meta ride
 * it; this module only supplies the pure 3-state cycle so the first
 * tap from auto flips the system resolution — the toggle contract the
 * browser suite has pinned since before "auto" existed).
 *
 * Text size (P132-55) is three independent zones — chat, terminal and
 * composer — each three steps over its own --font-scale-<zone> CSS
 * variable on :root; the legacy single `font` preference migrates
 * additively (the one global size was the chat's) and stays stored as
 * a mirror of the chat choice.
 *
 * Zen hides the header/chips via a body class and keeps the call
 * button; haptics vibrate on gate/receipt events only where
 * navigator.vibrate exists (the row is hidden elsewhere, the reference
 * panel's own honest pattern). The language row cycles locales
 * through the injected i18n and publishes the choice to
 * POST /call/context {locale} so the SERVER can speak the same
 * language the operator reads (the watcher's announce lexicon). */

(function (global) {
  "use strict";

  var SETTINGS_KEY = "herdr-brain-settings-v1";
  var THEME_KEY = "herdr-brain-theme";

  var FONT_STEPS = ["small", "normal", "large"];
  var FONT_SCALE = { small: "0.9", normal: "1", large: "1.15" };
  /* P132-55: one CSS variable per zone. The --fs-* type scale in
   * index.html is the chat zone; the terminal mirror and the composer
   * textarea carry their own step. app.js wires the chat row (rows.font)
   * and is a fixed surface, so the other two buttons are resolved here
   * through the injected doc. */
  var FONT_ZONES = ["chat", "terminal", "composer"];
  var FONT_VARS = {
    chat: "--font-scale-chat",
    terminal: "--font-scale-term",
    composer: "--font-scale-composer",
  };
  var FONT_ROW_IDS = { terminal: "font-terminal-btn", composer: "font-composer-btn" };
  var HAPTIC_PATTERNS = {
    gate: [60, 40, 60],      /* an agent is waiting on you */
    receipt: [30],           /* the terminal answered */
    update: [20],            /* a toast you can act on */
  };

  function defaults() {
    /* sentSuggest (P132-07): the composer's sent-line chips. Only the
     * chips: the server keeps recording the log whatever this says. */
    return {
      /* `font` is the pre-P132-55 key, kept stored as a mirror of
       * fonts.chat so an older build still reads the chat choice. */
      font: "normal",
      fonts: { chat: "normal", terminal: "normal", composer: "normal" },
      zen: false, haptics: true, sentSuggest: true,
    };
  }

  /* P132-55 S2 — pure, additive, reversible. A blob carrying the legacy
   * `font` and no `fonts` object migrates to { chat: font, terminal:
   * "normal", composer: "normal" } (the one global size was the chat's).
   * A `fonts` object wins per zone; an unknown zone value falls back to
   * "normal". The input is never changed in place. */
  function migrateFonts(prefs) {
    var out = { chat: "normal", terminal: "normal", composer: "normal" };
    if (!prefs || typeof prefs !== "object") return out;
    var fonts = prefs.fonts;
    if (fonts && typeof fonts === "object" && !Array.isArray(fonts)) {
      for (var i = 0; i < FONT_ZONES.length; i++) {
        var zone = FONT_ZONES[i];
        if (FONT_STEPS.indexOf(fonts[zone]) !== -1) out[zone] = fonts[zone];
      }
      return out;
    }
    if (FONT_STEPS.indexOf(prefs.font) !== -1) out.chat = prefs.font;
    return out;
  }

  function loadSettings(storage) {
    var merged = defaults();
    if (!storage) return merged;
    try {
      var raw = storage.getItem(SETTINGS_KEY);
      var parsed = raw ? JSON.parse(raw) : null;
      if (parsed && typeof parsed === "object") {
        merged.fonts = migrateFonts(parsed);
        merged.font = merged.fonts.chat;
        if (typeof parsed.zen === "boolean") merged.zen = parsed.zen;
        if (typeof parsed.haptics === "boolean") merged.haptics = parsed.haptics;
        if (typeof parsed.sentSuggest === "boolean") merged.sentSuggest = parsed.sentSuggest;
      }
    } catch (err) { /* corrupt payload: the defaults above hold */ }
    return merged;
  }

  function saveSettings(storage, settings) {
    if (!storage) return;
    try { storage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch (err) { /* private mode */ }
  }

  /* ---- theme (pure): the stored mode + the system resolution ---- */

  function resolveThemeMode(stored, systemDark) {
    if (stored === "light" || stored === "dark") return stored;
    return "auto";
  }

  /* The 3-state cycle, entered so the FIRST tap from auto flips the
   * system resolution (light system → dark), exactly the pre-S4
   * toggle. From an explicit choice the cycle visits the other
   * explicit theme and then auto. */
  function nextThemeMode(mode, systemDark) {
    var cycle = systemDark ? ["light", "dark", "auto"] : ["dark", "light", "auto"];
    var at = cycle.indexOf(mode);
    if (at === -1) at = 2;  /* auto (or unknown) enters at the end */
    return cycle[(at + 1) % cycle.length];
  }

  /* The data-theme the CSS actually consumes. */
  function resolvedTheme(mode, systemDark) {
    if (mode === "light" || mode === "dark") return mode;
    return systemDark ? "dark" : "light";
  }

  function systemPrefersDark(win) {
    return !!(win && win.matchMedia && win.matchMedia("(prefers-color-scheme: dark)").matches);
  }

  /* ---- haptics ---- */

  function hapticsSupported(navigatorObj) {
    return !!(navigatorObj && typeof navigatorObj.vibrate === "function");
  }

  /* ---- the settings panel wiring ---- */

  function createSettings(deps) {
    deps = deps || {};
    var doc = deps.doc;
    var storage = deps.storage || null;
    var navigatorObj = deps.navigator || (typeof navigator !== "undefined" ? navigator : null);
    var i18n = deps.i18n || null;
    var rows = deps.rows || {};
    var labels = deps.labels || {};
    var postLocale = deps.postLocale || function () { return Promise.resolve(); };
    var settings = loadSettings(storage);
    var hapticsOn = settings.haptics && hapticsSupported(navigatorObj);

    function fontRow(id) {
      try {
        return doc && typeof doc.getElementById === "function" ? doc.getElementById(id) : null;
      } catch (err) { return null; }
    }
    var fontRows = {
      chat: rows.font || null,
      terminal: fontRow(FONT_ROW_IDS.terminal),
      composer: fontRow(FONT_ROW_IDS.composer),
    };

    /* One label scheme for the three rows: settings.font_<zone>_<step>
     * through the same injected translator app.js wired for the row. */
    function fontLabel(zone) {
      var key = "settings.font_" + zone + "_" + settings.fonts[zone];
      return labels.font ? labels.font(key) : key;
    }

    function applyFont(zone) {
      if (doc && doc.documentElement && doc.documentElement.style) {
        doc.documentElement.style.setProperty(FONT_VARS[zone], FONT_SCALE[settings.fonts[zone]]);
      }
      if (fontRows[zone]) fontRows[zone].textContent = fontLabel(zone);
    }

    function applyFonts() {
      for (var i = 0; i < FONT_ZONES.length; i++) applyFont(FONT_ZONES[i]);
    }

    function cycleFont(zone) {
      var at = FONT_STEPS.indexOf(settings.fonts[zone]);
      settings.fonts[zone] = FONT_STEPS[(at + 1) % FONT_STEPS.length];
      /* the legacy key keeps mirroring the chat choice */
      if (zone === "chat") settings.font = settings.fonts.chat;
      persist();
      applyFont(zone);
    }

    function applyZen() {
      if (doc && doc.body && doc.body.classList) {
        doc.body.classList.toggle("zen", settings.zen);
      }
      if (rows.zen) rows.zen.textContent = labels.zen
        ? labels.zen(settings.zen ? "settings.zen_on" : "settings.zen_off")
        : "zen";
    }

    function applyHaptics() {
      if (!rows.haptics) return;
      /* The whole row hides where the device cannot buzz — the label
       * without its control would be noise. */
      var hideTarget = rows.hapticsRow || rows.haptics;
      if (!hapticsSupported(navigatorObj)) {
        hideTarget.hidden = true;
        return;
      }
      hideTarget.hidden = false;
      rows.haptics.textContent = labels.haptics
        ? labels.haptics(hapticsOn ? "settings.haptics_on" : "settings.haptics_off")
        : "haptics";
    }

    function applySentSuggest() {
      if (!rows.sentSuggest) return;
      var key = settings.sentSuggest ? "settings.sent_suggest_on" : "settings.sent_suggest_off";
      rows.sentSuggest.textContent = labels.sentSuggest ? labels.sentSuggest(key) : key;
    }

    function applyLanguage() {
      if (!rows.language || !i18n) return;
      var code = i18n.getLocale();
      rows.language.textContent = labels.language
        ? labels.language(code === "en" ? "settings.language_en" : "settings.language_es")
        : code;
    }

    function persist() {
      saveSettings(storage, settings);
    }

    if (rows.font && rows.font.addEventListener) {
      rows.font.addEventListener("click", function () { cycleFont("chat"); });
    }
    for (var zi = 1; zi < FONT_ZONES.length; zi++) {
      (function (zone) {
        var row = fontRows[zone];
        if (row && row.addEventListener) {
          row.addEventListener("click", function () { cycleFont(zone); });
        }
      })(FONT_ZONES[zi]);
    }
    if (rows.zen && rows.zen.addEventListener) {
      rows.zen.addEventListener("click", function () {
        settings.zen = !settings.zen;
        persist();
        applyZen();
      });
    }
    if (rows.zenExit && rows.zenExit.addEventListener) {
      rows.zenExit.addEventListener("click", function () {
        settings.zen = false;
        persist();
        applyZen();
      });
    }
    if (rows.haptics && rows.haptics.addEventListener && hapticsSupported(navigatorObj)) {
      rows.haptics.addEventListener("click", function () {
        hapticsOn = !hapticsOn;
        settings.haptics = hapticsOn;
        persist();
        applyHaptics();
      });
    }
    if (rows.sentSuggest && rows.sentSuggest.addEventListener) {
      rows.sentSuggest.addEventListener("click", function () {
        settings.sentSuggest = !settings.sentSuggest;
        persist();
        applySentSuggest();
        if (typeof deps.onSentSuggest === "function") deps.onSentSuggest(settings.sentSuggest);
      });
    }
    if (rows.language && rows.language.addEventListener && i18n) {
      rows.language.addEventListener("click", function () {
        var order = i18n.locales ? i18n.locales() : [i18n.getLocale()];
        var at = order.indexOf(i18n.getLocale());
        var next = order[(at + 1) % order.length];
        if (i18n.setLocale(next)) postLocale(next);
      });
      if (i18n.subscribe) i18n.subscribe(applyLanguage);
    }
    if (i18n && i18n.subscribe && rows.sentSuggest) i18n.subscribe(applySentSuggest);

    /* Initial paint. */
    applyFonts();
    applyZen();
    applyHaptics();
    applySentSuggest();
    applyLanguage();

    return {
      /* Event hook for app.js: gate/receipt buzzes. Silent where the
       * device has no vibrate or the operator turned haptics off. */
      buzz: function buzz(kind) {
        if (!hapticsOn || !hapticsSupported(navigatorObj)) return false;
        var pattern = HAPTIC_PATTERNS[kind];
        if (!pattern) return false;
        try { return navigatorObj.vibrate(pattern) === true || true; } catch (err) { return false; }
      },
      get: function () {
        /* fonts is the one nested value: hand out a copy of it too */
        return Object.assign({}, settings, { fonts: Object.assign({}, settings.fonts) });
      },
      setZen: function (val) {
        settings.zen = !!val;
        persist();
        applyZen();
      },
    };
  }

  /* ---- status cards (POST-08): Cuotas de IA + Carga del host ----
   *
   * Two honest, read-only cards inside the Ajustes sheet, rendered by
   * createStatusCards (same seams-injected shape as push.js). app.js
   * calls refresh() when the sheet OPENS — never at boot, never on a
   * timer — through readFetch (device bearer + the 403 pairing
   * recovery). Every server string lands in a text node (C1); numbers
   * render only when finite. The resets stamp formats device-locally
   * because the backend ships raw ISO (its format_reset is voice-tool
   * only) — the "Thu 18:59" shape matches the spoken line. */

  var RESET_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

  function formatResetLocal(iso) {
    if (typeof iso !== "string" || !iso) return null;
    var moment = new Date(iso);
    if (isNaN(moment.getTime())) return null;
    var hh = String(moment.getHours()).padStart(2, "0");
    var mm = String(moment.getMinutes()).padStart(2, "0");
    return RESET_DAYS[moment.getDay()] + " " + hh + ":" + mm;
  }

  function formatBps(bps) {
    if (typeof bps !== "number" || !isFinite(bps) || bps < 0) return null;
    if (bps < 1024) return Math.round(bps) + " B/s";
    var units = ["KB/s", "MB/s", "GB/s"];
    var value = bps;
    var at = -1;
    while (value >= 1024 && at < units.length - 1) { value /= 1024; at++; }
    return value.toFixed(1) + " " + units[at];
  }

  function clampPercent(value) {
    if (typeof value !== "number" || !isFinite(value)) return null;
    if (value < 0) return 0;
    if (value > 100) return 100;
    return value;
  }

  function createStatusCards(deps) {
    deps = deps || {};
    var request = deps.request || function () {
      return Promise.reject(new Error("no transport"));
    };
    var write = deps.write || request;
    var doc = deps.doc || (typeof document !== "undefined" ? document : null);
    var translate = deps.t || null;
    var sparkline = deps.sparkline || (global && global.Sparkline) || null;

    function tr(key, fallback) {
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }

    var busy = false;
    var loadMode = "now";
    var loadSeq = 0;
    var historyState = { payload: null, alerts: null, loading: false, failed: false, locked: false };
    var fleetState = { payload: null, loading: false, failed: false, locked: false };
    var rulesState = {
      loaded: false,
      loading: false,
      saving: false,
      failed: false,
      locked: false,
      path: "",
      rows: [],
      issues: [],
      notice: "",
      saveError: "",
    };
    var cards = {
      quotas: { payload: null, failed: false, locked: false },
      load: { payload: null, failed: false, locked: false },
    };

    function el(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.setAttribute("class", className);
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    /* One meta fragment per trusted shape; everything else stays out. */
    function quotaMeta(record) {
      var parts = [];
      var pct = clampPercent(record.used_percent);
      if (pct !== null) parts.push(Math.round(pct) + "%");
      if (typeof record.label === "string" && record.label) parts.push(record.label);
      if (typeof record.detail === "string" && record.detail) parts.push(record.detail);
      var reset = formatResetLocal(record.resets_at);
      if (reset) parts.push(tr("quotas.resets", "Renueva {when}").replace("{when}", reset));
      if (typeof record.cost_today_usd === "number" && isFinite(record.cost_today_usd)) {
        parts.push(tr("quotas.cost_today", "{amount} hoy")
          .replace("{amount}", "$" + record.cost_today_usd.toFixed(2)));
      }
      if (typeof record.cost_month_to_date_usd === "number" && isFinite(record.cost_month_to_date_usd)) {
        parts.push(tr("quotas.cost_month", "{amount} mes")
          .replace("{amount}", "$" + record.cost_month_to_date_usd.toFixed(2)));
      }
      return parts.join(" · ");
    }

    function quotaRecord(record) {
      var name = (typeof record.display_name === "string" && record.display_name) ||
        (typeof record.provider === "string" && record.provider) || null;
      if (!name) return null;
      var state = typeof record.state === "string" && record.state ? record.state : "unknown";
      var row = el("div", "quota-row");
      var head = el("div", "quota-head");
      head.appendChild(el("div", "quota-name", name));
      head.appendChild(el("div", "quota-state " + state, tr("quotas.state_" + state, state)));
      row.appendChild(head);
      var pct = clampPercent(record.used_percent);
      if (pct !== null) {
        var fill = el("div", "quota-bar-fill " + state);
        fill.style.width = pct + "%";
        var bar = el("div", "quota-bar");
        bar.appendChild(fill);
        row.appendChild(bar);
      }
      row.appendChild(el("div", "quota-meta", quotaMeta(record)));
      return row;
    }

    function renderQuotas() {
      var root = doc.getElementById("quotas-box");
      if (!root) return;
      clear(root);
      root.appendChild(titleRow("quotas.title", "Cuotas de IA",
        "quotas.refresh_title", "Actualizar cuotas",
        function () { return refreshCard("quotas"); }));
      var card = cards.quotas;
      if (card.failed && card.payload) {
        /* S8: a refetch that failed over already-shown data must say so —
         * the stale rows below stay, the notice keeps them honest.
         * PN-01 S3: a pairing refusal names the lock, not the wire. */
        root.appendChild(el("div", "cards-refetch-fail",
          card.locked
            ? tr("quotas.refetch_locked", "Sin actualizar — el dispositivo está bloqueado (mostrando los últimos datos)")
            : tr("quotas.refetch_fail", "Sin actualizar — sin conexión (mostrando los últimos datos)")));
      }
      if (card.failed && !card.payload) {
        root.appendChild(el("div", "push-status",
          card.locked
            ? tr("quotas.locked", "Cuotas bloqueadas: empareja este dispositivo")
            : tr("quotas.fail", "No se pudieron cargar las cuotas — sin conexión")));
        return;
      }
      if (!card.payload) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
        return;
      }
      var payload = card.payload;
      var providers = Array.isArray(payload.providers) ? payload.providers : [];
      if (!payload.available || providers.length === 0) {
        root.appendChild(el("div", "push-status",
          tr("quotas.unavailable", "Sin datos de cuotas ahora mismo")));
        if (typeof payload.reason === "string" && payload.reason) {
          root.appendChild(el("div", "quota-reason", payload.reason));
        }
        return;
      }
      if (payload.stale) {
        root.appendChild(el("div", "quota-stale",
          tr("quotas.stale", "Datos en caché — pueden estar desactualizados")));
      }
      for (var i = 0; i < providers.length; i++) {
        var row = providers[i] && typeof providers[i] === "object" ? quotaRecord(providers[i]) : null;
        if (row) root.appendChild(row);
      }
    }

    function metricRow(labelKey, labelFallback, percent) {
      var row = el("div", "load-row");
      row.appendChild(el("div", "load-label", tr(labelKey, labelFallback)));
      var fill = el("div", "quota-bar-fill");
      fill.style.width = percent + "%";
      var bar = el("div", "quota-bar");
      bar.appendChild(fill);
      row.appendChild(bar);
      row.appendChild(el("div", "load-value", Math.round(percent) + "%"));
      return row;
    }

    function alertSummaryLine(payload) {
      var alerts = payload && payload.alerts;
      if (!alerts || typeof alerts.configured !== "number" || alerts.configured <= 0) return null;
      return el("div", "load-alerts",
        tr("load.alerts", "⚠ {active}/{configured} alertas activas")
          .replace("{active}", String(typeof alerts.active === "number" ? alerts.active : 0))
          .replace("{configured}", String(alerts.configured)));
    }

    function modeBar() {
      var bar = el("div", "load-mode-bar");
      bar.setAttribute("role", "tablist");
      var modes = [
        ["now", "load.mode_now", "Ahora"],
        ["history", "load.mode_history", "24h"],
        ["fleet", "load.mode_fleet", "Flota"],
        ["rules", "load.mode_rules", "Reglas"],
      ];
      for (var i = 0; i < modes.length; i++) {
        (function (spec) {
          var btn = el("button", "load-mode-btn" + (loadMode === spec[0] ? " active" : ""),
            tr(spec[1], spec[2]));
          btn.setAttribute("type", "button");
          btn.setAttribute("data-load-mode", spec[0]);
          btn.setAttribute("aria-pressed", loadMode === spec[0] ? "true" : "false");
          btn.addEventListener("click", function () { switchLoadMode(spec[0]); });
          bar.appendChild(btn);
        })(modes[i]);
      }
      return bar;
    }

    function enabledThresholdFor(alertsPayload, metric) {
      var rows = alertsPayload && Array.isArray(alertsPayload.rows) ? alertsPayload.rows : [];
      for (var i = 0; i < rows.length; i++) {
        var r = rows[i];
        if (!r || r.enabled === false || r.metric !== metric) continue;
        if (metric === "disk" && r.path && r.path !== "/") continue;
        if (typeof r.threshold === "number" && isFinite(r.threshold)) return r.threshold;
      }
      return null;
    }

    function renderLoadNow(root) {
      var card = cards.load;
      if (card.failed && card.payload) {
        root.appendChild(el("div", "cards-refetch-fail",
          card.locked
            ? tr("load.refetch_locked", "Sin actualizar — el dispositivo está bloqueado (mostrando los últimos datos)")
            : tr("load.refetch_fail", "Sin actualizar — sin conexión (mostrando los últimos datos)")));
      }
      if (card.failed && !card.payload) {
        root.appendChild(el("div", "push-status",
          card.locked
            ? tr("load.locked", "Carga del host bloqueada: empareja este dispositivo")
            : tr("load.fail", "No se pudo cargar la carga del host — sin conexión")));
        return;
      }
      if (!card.payload) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
        return;
      }
      var payload = card.payload;
      if (!payload.available) {
        root.appendChild(el("div", "push-status",
          tr("load.unavailable", "Carga del host no disponible en este equipo")));
        if (typeof payload.reason === "string" && payload.reason) {
          root.appendChild(el("div", "quota-reason", payload.reason));
        }
        return;
      }
      if (typeof payload.host === "string" && payload.host) {
        root.appendChild(el("div", "push-status", payload.host));
      }
      var alertLine = alertSummaryLine(payload);
      if (alertLine) root.appendChild(alertLine);
      if (typeof payload.cpu_percent !== "number" || !isFinite(payload.cpu_percent)) {
        root.appendChild(el("div", "load-waiting",
          tr("load.waiting", "Esperando la primera muestra del monitor…")));
        return;
      }
      root.appendChild(metricRow("load.cpu", "CPU", clampPercent(payload.cpu_percent)));
      var ram = clampPercent(payload.ram_percent);
      if (ram !== null) root.appendChild(metricRow("load.ram", "RAM", ram));
      var disk = clampPercent(payload.disk_percent);
      if (disk !== null) root.appendChild(metricRow("load.disk", "Disco", disk));
      var rx = formatBps(payload.net_rx_bps);
      var tx = formatBps(payload.net_tx_bps);
      if (rx !== null && tx !== null) {
        root.appendChild(el("div", "load-net", "↓ " + rx + " · ↑ " + tx));
      }
    }

    function renderLoadHistory(root) {
      if (historyState.loading) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
        return;
      }
      if (historyState.failed || !historyState.payload) {
        root.appendChild(el("div", "push-status",
          historyState.locked
            ? tr("load.locked", "Carga del host bloqueada: empareja este dispositivo")
            : tr("load.history_fail", "No se pudo cargar el historial — sin conexión")));
        return;
      }
      var samples = Array.isArray(historyState.payload.samples) ? historyState.payload.samples : [];
      var sparkApi = sparkline || (global && global.Sparkline) || null;
      var metrics = [
        { key: "cpu_percent", metric: "cpu", label: tr("load.cpu", "CPU") },
        { key: "ram_percent", metric: "ram", label: tr("load.ram", "RAM") },
        { key: "disk_percent", metric: "disk", label: tr("load.disk", "Disco") },
      ];
      var ariaWords = {
        last: tr("load.aria_last", "último"),
        avg: tr("load.aria_avg", "promedio"),
        peak: tr("load.aria_peak", "pico"),
      };
      for (var i = 0; i < metrics.length; i++) {
        var m = metrics[i];
        var card = el("div", "load-spark-card");
        card.setAttribute("data-spark-metric", m.metric);
        var head = el("div", "load-spark-head");
        head.appendChild(el("span", "", m.label));
        var threshold = enabledThresholdFor(historyState.alerts, m.metric);
        var series = sparkApi ? sparkApi.extractSeries(samples, m.key) : [];
        var stats = sparkApi ? sparkApi.computeStats(series) : null;
        head.appendChild(el("span", "", stats ? Math.round(stats.last) + "%" : "—"));
        card.appendChild(head);
        var plot = el("div", "load-spark-plot");
        if (sparkApi) {
          sparkApi.render(plot, series, {
            doc: doc,
            label: m.label,
            unit: "%",
            min: 0,
            max: 100,
            height: 56,
            threshold: threshold,
            thresholdLabel: tr("load.threshold", "Umbral"),
            emptyText: tr("load.history_empty", "Sin muestras en las últimas 24h"),
            ariaWords: ariaWords,
          });
        }
        card.appendChild(plot);
        root.appendChild(card);
      }
    }

    function renderLoadFleet(root) {
      if (fleetState.loading) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
        return;
      }
      if (fleetState.failed || !fleetState.payload) {
        root.appendChild(el("div", "push-status",
          fleetState.locked
            ? tr("load.fleet_locked", "Flota bloqueada: empareja este dispositivo")
            : tr("load.fleet_fail", "No se pudo cargar la carga de la flota — sin conexión")));
        return;
      }
      var payload = fleetState.payload;
      if (payload.role === "unknown" && typeof payload.reason === "string" && payload.reason) {
        root.appendChild(el("div", "quota-reason", payload.reason));
      }
      var machines = Array.isArray(payload.machines) ? payload.machines : [];
      if (machines.length === 0) {
        root.appendChild(el("div", "push-status", tr("load.fleet_empty", "Sin máquinas en el censo")));
        return;
      }
      var sparkApi = sparkline || (global && global.Sparkline) || null;
      var ariaWords = {
        last: tr("load.aria_last", "último"),
        avg: tr("load.aria_avg", "promedio"),
        peak: tr("load.aria_peak", "pico"),
      };
      for (var i = 0; i < machines.length; i++) {
        var machine = machines[i] || {};
        var row = el("div", "load-census-row");
        var head = el("div", "load-census-head");
        var name = typeof machine.name === "string" && machine.name ? machine.name : "?";
        var state = machine.state === "fresh" ? "fresh" : "unreachable";
        head.appendChild(el("span", "load-census-name", name));
        head.appendChild(el("span", "load-census-state " + state,
          state === "fresh"
            ? tr("load.fleet_fresh", "activo")
            : tr("load.fleet_unreachable", "sin conexión")));
        row.appendChild(head);
        if (state === "fresh") {
          var snap = machine.snapshot && typeof machine.snapshot === "object" ? machine.snapshot : null;
          if (snap && snap.available !== false) {
            var meta = [];
            if (typeof snap.cpu_percent === "number" && isFinite(snap.cpu_percent)) {
              meta.push("CPU " + Math.round(snap.cpu_percent) + "%");
            }
            if (typeof snap.ram_percent === "number" && isFinite(snap.ram_percent)) {
              meta.push("RAM " + Math.round(snap.ram_percent) + "%");
            }
            if (typeof snap.disk_percent === "number" && isFinite(snap.disk_percent)) {
              meta.push(tr("load.disk", "Disco") + " " + Math.round(snap.disk_percent) + "%");
            }
            if (meta.length > 0) row.appendChild(el("div", "load-census-meta", meta.join(" · ")));
          }
          var samples = machine.history && Array.isArray(machine.history.samples)
            ? machine.history.samples : [];
          var series = sparkApi ? sparkApi.extractSeries(samples, "cpu_percent") : [];
          var sparkBox = el("div", "load-census-spark");
          if (sparkApi) {
            sparkApi.render(sparkBox, series, {
              doc: doc,
              label: name + " CPU",
              unit: "%",
              min: 0,
              max: 100,
              height: 28,
              compact: true,
              emptyText: tr("load.history_empty", "Sin muestras"),
              ariaWords: ariaWords,
            });
          }
          row.appendChild(sparkBox);
        }
        root.appendChild(row);
      }
    }

    function renderLoadRules(root) {
      var alertLine = alertSummaryLine(cards.load.payload);
      if (alertLine) root.appendChild(alertLine);
      if (rulesState.loading) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
        return;
      }
      if (rulesState.failed && !rulesState.loaded) {
        root.appendChild(el("div", "push-status",
          rulesState.locked
            ? tr("load.rules_locked", "Reglas bloqueadas: empareja este dispositivo")
            : tr("load.rules_fail", "No se pudieron cargar las reglas — sin conexión")));
        return;
      }
      root.appendChild(el("div", "load-alerts-note",
        tr("load.rules_note", "Al guardar se regenera la tabla [[alerts]] de load-alerts.toml.")));
      if (rulesState.path) {
        root.appendChild(el("div", "quota-reason", rulesState.path));
      }
      if (rulesState.rows.length === 0) {
        root.appendChild(el("div", "push-status", tr("load.rules_empty", "Sin reglas configuradas")));
      }
      var metrics = ["cpu", "ram", "disk", "net_rx", "net_tx"];
      for (var i = 0; i < rulesState.rows.length; i++) {
        (function (idx, rule) {
          var row = el("div", "load-rule-row");
          var metricSel = el("select", "load-rule-metric");
          metricSel.setAttribute("aria-label", "metric");
          for (var j = 0; j < metrics.length; j++) {
            var opt = el("option", "", metrics[j]);
            opt.value = metrics[j];
            if (metrics[j] === rule.metric) opt.selected = true;
            metricSel.appendChild(opt);
          }
          metricSel.addEventListener("change", function () { rule.metric = metricSel.value; });
          row.appendChild(metricSel);

          var thrInput = el("input", "load-rule-threshold");
          thrInput.setAttribute("type", "number");
          thrInput.setAttribute("step", "any");
          thrInput.setAttribute("aria-label", "threshold");
          thrInput.value = rule.threshold === null || rule.threshold === undefined ? "" : String(rule.threshold);
          thrInput.addEventListener("input", function () {
            var n = Number(thrInput.value);
            rule.threshold = thrInput.value.trim() === "" ? "" : (isFinite(n) ? n : thrInput.value);
          });
          row.appendChild(thrInput);

          var pathInput = el("input", "load-rule-path");
          pathInput.setAttribute("type", "text");
          pathInput.setAttribute("placeholder", tr("load.rules_path", "Ruta disco"));
          pathInput.value = typeof rule.path === "string" ? rule.path : "/";
          pathInput.addEventListener("input", function () { rule.path = pathInput.value; });
          row.appendChild(pathInput);

          var ifaceInput = el("input", "load-rule-iface");
          ifaceInput.setAttribute("type", "text");
          ifaceInput.setAttribute("placeholder", tr("load.rules_iface", "Interfaz red"));
          ifaceInput.value = typeof rule.iface === "string" ? rule.iface : "";
          ifaceInput.addEventListener("input", function () { rule.iface = ifaceInput.value || null; });
          row.appendChild(ifaceInput);

          var actions = el("div", "load-rule-actions");
          var toggleLabel = el("label", "load-rule-toggle");
          var toggle = el("input", "load-rule-enabled");
          toggle.setAttribute("type", "checkbox");
          toggle.checked = rule.enabled !== false;
          toggle.addEventListener("change", function () { rule.enabled = !!toggle.checked; });
          toggleLabel.appendChild(toggle);
          toggleLabel.appendChild(el("span", "", tr("load.rules_enabled", "Activa")));
          actions.appendChild(toggleLabel);

          var removeBtn = el("button", "load-rule-remove", tr("load.rules_remove", "Quitar"));
          removeBtn.setAttribute("type", "button");
          removeBtn.addEventListener("click", function () {
            rulesState.rows.splice(idx, 1);
            renderLoad();
          });
          actions.appendChild(removeBtn);

          row.appendChild(actions);
          root.appendChild(row);
        })(i, rulesState.rows[i]);
      }

      var footer = el("div", "load-rules-footer");
      var addBtn = el("button", "load-rule-add", tr("load.rules_add", "+ Añadir regla"));
      addBtn.setAttribute("type", "button");
      addBtn.disabled = rulesState.saving;
      addBtn.addEventListener("click", function () {
        rulesState.rows.push({
          metric: "cpu",
          threshold: 80,
          path: "/",
          iface: null,
          reannounce_s: 900,
          enabled: true,
        });
        renderLoad();
      });
      footer.appendChild(addBtn);

      var saveBtn = el("button", "load-rules-save", tr("load.rules_save", "Guardar reglas"));
      saveBtn.setAttribute("type", "button");
      saveBtn.disabled = rulesState.saving;
      saveBtn.addEventListener("click", function () { saveRules(); });
      footer.appendChild(saveBtn);
      root.appendChild(footer);

      if (rulesState.notice) {
        root.appendChild(el("div", "load-alerts-ok", rulesState.notice));
      }
      if (rulesState.saveError || (rulesState.issues && rulesState.issues.length > 0)) {
        var issueBox = el("div", "load-alerts-issues");
        if (rulesState.saveError) issueBox.appendChild(el("div", "", rulesState.saveError));
        for (var k = 0; k < rulesState.issues.length; k++) {
          var issue = rulesState.issues[k] || {};
          var text = (issue.row ? "#" + issue.row + ": " : "") + (issue.reason || String(issue));
          issueBox.appendChild(el("div", "", text));
        }
        root.appendChild(issueBox);
      }
    }

    function renderLoad() {
      var root = doc.getElementById("load-box");
      if (!root) return;
      clear(root);
      root.appendChild(titleRow("load.title", "Carga del host",
        "load.refresh_title", "Actualizar carga",
        function () {
          if (loadMode === "history") return fetchLoadHistory();
          if (loadMode === "fleet") return fetchLoadFleet();
          if (loadMode === "rules") return fetchLoadRules();
          return refreshCard("load");
        }));
      root.appendChild(modeBar());
      if (loadMode === "history") renderLoadHistory(root);
      else if (loadMode === "fleet") renderLoadFleet(root);
      else if (loadMode === "rules") renderLoadRules(root);
      else renderLoadNow(root);
    }

    function fetchLoadHistory() {
      var seq = ++loadSeq;
      historyState.loading = true;
      historyState.failed = false;
      historyState.locked = false;
      renderLoad();
      return Promise.all([
        fetchJson("/load/history?hours=24"),
        fetchJson("/load/alerts"),
      ]).then(function (results) {
        if (seq !== loadSeq) return null;
        historyState.loading = false;
        var hist = results[0];
        historyState.payload = hist ? hist.payload : null;
        historyState.failed = historyState.payload === null;
        historyState.locked = historyState.failed && !!(hist && hist.locked);
        historyState.alerts = results[1] ? results[1].payload : null;
        renderLoad();
        return historyState.payload;
      });
    }

    function fetchLoadFleet() {
      var seq = ++loadSeq;
      fleetState.loading = true;
      fleetState.failed = false;
      fleetState.locked = false;
      renderLoad();
      return fetchJson("/load/census").then(function (result) {
        if (seq !== loadSeq) return null;
        fleetState.loading = false;
        fleetState.payload = result ? result.payload : null;
        fleetState.failed = fleetState.payload === null;
        fleetState.locked = fleetState.failed && !!(result && result.locked);
        renderLoad();
        return fleetState.payload;
      });
    }

    function cloneRuleRow(row) {
      return {
        metric: typeof row.metric === "string" ? row.metric : "cpu",
        threshold: row.threshold,
        path: typeof row.path === "string" ? row.path : "/",
        iface: typeof row.iface === "string" ? row.iface : null,
        reannounce_s: typeof row.reannounce_s === "number" ? row.reannounce_s : 900,
        enabled: row.enabled !== false,
      };
    }

    function fetchLoadRules() {
      var seq = ++loadSeq;
      rulesState.loading = true;
      rulesState.failed = false;
      rulesState.locked = false;
      rulesState.notice = "";
      rulesState.saveError = "";
      renderLoad();
      return fetchJson("/load/alerts").then(function (result) {
        if (seq !== loadSeq) return null;
        rulesState.loading = false;
        if (!result || !result.payload) {
          rulesState.failed = true;
          rulesState.locked = !!(result && result.locked);
          renderLoad();
          return null;
        }
        rulesState.loaded = true;
        rulesState.path = typeof result.payload.path === "string" ? result.payload.path : "";
        rulesState.rows = Array.isArray(result.payload.rows)
          ? result.payload.rows.map(cloneRuleRow) : [];
        rulesState.issues = Array.isArray(result.payload.issues) ? result.payload.issues : [];
        renderLoad();
        return result.payload;
      });
    }

    function saveRules() {
      if (rulesState.saving) return Promise.resolve(null);
      var seq = ++loadSeq;
      rulesState.saving = true;
      rulesState.notice = "";
      rulesState.saveError = "";
      rulesState.issues = [];
      renderLoad();
      var body = JSON.stringify({ rows: rulesState.rows });
      return Promise.resolve().then(function () {
        return write("/load/alerts", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: body,
        });
      }).then(function (resp) {
        if (!resp) throw new Error("no response");
        return resp.json().then(function (data) {
          return { ok: resp.ok, status: resp.status, data: data };
        }, function () {
          return { ok: resp.ok, status: resp.status, data: null };
        });
      }).then(function (res) {
        if (seq !== loadSeq) return null;
        rulesState.saving = false;
        if (res.ok && res.data) {
          rulesState.rows = Array.isArray(res.data.rows) ? res.data.rows.map(cloneRuleRow) : [];
          rulesState.issues = Array.isArray(res.data.issues) ? res.data.issues : [];
          rulesState.notice = tr("load.rules_saved", "Reglas guardadas");
          renderLoad();
          return fetchJson("/load").then(function (loadRes) {
            if (seq !== loadSeq) return null;
            settleCard("load", loadRes);
            renderLoad();
            return res.data;
          });
        }
        var detail = res.data && res.data.detail;
        if (detail && Array.isArray(detail.issues)) {
          rulesState.issues = detail.issues;
        } else if (res.data && Array.isArray(res.data.issues)) {
          rulesState.issues = res.data.issues;
        }
        rulesState.saveError = res.status === 403
          ? tr("load.rules_locked", "Reglas bloqueadas: empareja este dispositivo")
          : tr("load.rules_save_fail", "No se pudieron guardar las reglas");
        renderLoad();
        return null;
      }, function () {
        if (seq !== loadSeq) return null;
        rulesState.saving = false;
        rulesState.saveError = tr("load.rules_save_fail", "No se pudieron guardar las reglas");
        renderLoad();
        return null;
      });
    }

    function switchLoadMode(mode) {
      loadMode = mode;
      loadSeq++;
      if (mode === "history") return fetchLoadHistory();
      if (mode === "fleet") return fetchLoadFleet();
      if (mode === "rules") return fetchLoadRules();
      renderLoad();
      return Promise.resolve(null);
    }

    function titleRow(titleKey, titleFallback, refreshTitleKey, refreshTitleFallback, onRefresh) {
      var row = el("div", "cards-title");
      row.appendChild(el("div", "push-title", tr(titleKey, titleFallback)));
      var button = el("button", "cards-refresh", "↻");
      button.setAttribute("type", "button");
      /* S6: the ↻ glyph is not a name — screen readers get the same
       * line the tooltip shows, and the 44px CSS floor keeps the tap
       * target reachable. */
      var refreshLabel = tr(refreshTitleKey, refreshTitleFallback);
      button.setAttribute("title", refreshLabel);
      button.setAttribute("aria-label", refreshLabel);
      button.disabled = busy;
      button.addEventListener("click", function () { onRefresh(); });
      row.appendChild(button);
      return row;
    }

    /* PN-01 S3: a pairing 403 is not an outage. fetchJson RESOLVES with
     * {payload, locked} — never rejects on an HTTP answer — so one bad
     * card can't discard the other's good payload through Promise.all,
     * and the render can say "empareja este dispositivo" instead of the
     * offline line. Network rejections carry locked=false: genuinely
     * offline. A transport that throws SYNCHRONOUSLY still rejects (S7).
     * The payload-only null (a 200 with a broken body) stays offline-
     * class: that IS a broken answer, not a locked device. */
    function fetchJson(path) {
      return Promise.resolve(request(path, { cache: "no-store" })).then(
        function (resp) {
          if (!resp) return { payload: null, locked: false };
          if (!resp.ok) return { payload: null, locked: resp.status === 403 };
          return resp.json().then(function (body) {
            return {
              payload: body && typeof body === "object" ? body : null,
              locked: false,
            };
          }, function () { return { payload: null, locked: false }; });
        },
        function () { return { payload: null, locked: false }; }
      );
    }

    function render() {
      renderQuotas();
      renderLoad();
    }

    /* One card's ↻ refetches ITS endpoint only (approved default: the
     * cards refresh independently); the shared busy guard keeps the
     * wire free of overlapping fetches. S7: the whole body is a promise
     * chain — a transport that throws SYNCHRONOUSLY (or any other
     * rejection) lands on the failed path, and the final stage is the
     * `finally`: busy clears and the repaint happens no matter what. */
    function settleCard(which, result) {
      var card = which === "quotas" ? cards.quotas : cards.load;
      var payload = result ? result.payload : null;
      card.failed = payload === null;
      card.locked = card.failed && !!(result && result.locked);
      if (payload !== null) card.payload = payload;
    }

    function finishRefresh() {
      busy = false;
      render();
      return state();
    }

    function refreshCard(which) {
      if (busy) return Promise.resolve(null);
      busy = true;
      render();  /* paints Cargando… and disables the ↻ buttons */
      return Promise.resolve().then(function () {
        return fetchJson(which === "quotas" ? "/quotas" : "/load");
      }).then(function (result) {
        settleCard(which, result);
      }, function () {
        /* sync blowup or rejection: nothing arrived (S7 contract) */
        settleCard(which, { payload: null, locked: false });
      }).then(finishRefresh, finishRefresh);
    }

    function refresh() {
      if (busy) return Promise.resolve(null);
      busy = true;
      render();  /* paints Cargando… and disables the ↻ buttons */
      return Promise.resolve().then(function () {
        return Promise.all([fetchJson("/quotas"), fetchJson("/load")]);
      }).then(function (results) {
        settleCard("quotas", results[0]);
        settleCard("load", results[1]);
      }, function () {
        /* a synchronous blowup between the two fetches: nothing new
         * arrived, both cards say so (payloads already on screen stay) */
        settleCard("quotas", { payload: null, locked: false });
        settleCard("load", { payload: null, locked: false });
      }).then(finishRefresh, finishRefresh);
    }

    function state() {
      return {
        busy: busy,
        quotas: { payload: cards.quotas.payload, failed: cards.quotas.failed, locked: cards.quotas.locked },
        load: { payload: cards.load.payload, failed: cards.load.failed, locked: cards.load.locked },
      };
    }

    return {
      refresh: refresh,
      render: render,
      state: state,
    };
  }

  /* ---- Temas (POST-04B): the theme selector/importer/exporter card ----
   *
   * Fase A owns the backend (/themes, the schema, the WCAG matrix);
   * this card is its fase B face. The contract seams, all injected:
   * request = readFetch (device bearer + 403 pairing recovery), the
   * doc/style/DOM nodes, storage (localStorage), t (i18n) and
   * applyMode — the claro/oscuro toggle callback app.js owns (the
   * presets WITH a data-theme identity drive the existing toggle so
   * the theme-color meta and mermaid stay consistent; every other
   * theme applies its tokens inline as --<token> custom properties).
   *
   * Boot contract (C3): constructing this card fetches NOTHING. The
   * catalog (GET /themes) rides refresh() — called only when the
   * Ajustes sheet OPENS, same seam as the status cards. The applied
   * theme persists as a clean schema:1 document in localStorage and
   * the boot restore (restoreStoredTheme) applies it defensively from
   * storage alone: tokens are validated against the known 21-name
   * allowlist and a strict hex/rgba grammar BEFORE any setProperty
   * (C1) — a tampered or stale blob can never reach the stylesheet.
   * */

  var THEME_DOC_KEY = "herdr-brain-theme-doc";
  var THEME_TOKENS = [
    "bg", "panel", "text", "muted", "line",
    "accent", "danger", "warn", "blue", "chip-bg",
    "cockpit-bg", "terminal-bg", "warn-wash",
    "user-wash", "user-line",
    "oc-bg", "oc-panel", "oc-purple", "oc-green", "oc-amber", "oc-blue",
  ];
  var REQUIRED_THEME_TOKENS = [
    "bg", "panel", "chip-bg", "text", "muted", "accent", "danger", "warn", "blue",
  ];
  var WASH_TOKENS = { "user-wash": true, "user-line": true };
  /* JS `$` (no `m` flag) only matches at the true end of the string,
   * so a trailing newline cannot smuggle an id/value through. */
  var THEME_SLUG_RE = /^[a-z0-9][a-z0-9-]{0,47}$/;
  var THEME_HEX_RE = /^#([0-9a-f]{3}|[0-9a-f]{6})$/;
  var THEME_RGBA_RE = /^rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*((?:1(?:\.0+)?|0(?:\.\d+)?|\.\d+))\s*\)$/;

  function validTokenValue(name, value) {
    if (typeof value !== "string") return false;
    if (THEME_HEX_RE.test(value)) return true;
    return !!(WASH_TOKENS[name] && THEME_RGBA_RE.test(value));
  }

  /* The client-side gate every application path funnels through: a
   * defensive mirror of fase A's validator (unknown top-level fields
   * are IGNORED here — the server owns that strictness; the client's
   * job is refusing to paint anything it does not understand). */
  function sanitizeThemeDoc(doc) {
    if (!doc || typeof doc !== "object" || Array.isArray(doc)) return null;
    if (doc.schema !== 1) return null;
    if (typeof doc.id !== "string" || !THEME_SLUG_RE.test(doc.id)) return null;
    if (typeof doc.name !== "string" || !doc.name.trim() || doc.name.length > 64) return null;
    var description = doc.description;
    if (description !== undefined && description !== null &&
        (typeof description !== "string" || description.length > 200)) return null;
    var tokens = doc.tokens;
    if (!tokens || typeof tokens !== "object" || Array.isArray(tokens)) return null;
    var clean = {};
    for (var i = 0; i < THEME_TOKENS.length; i++) {
      var name = THEME_TOKENS[i];
      if (validTokenValue(name, tokens[name])) clean[name] = tokens[name];
    }
    for (var j = 0; j < REQUIRED_THEME_TOKENS.length; j++) {
      if (!(REQUIRED_THEME_TOKENS[j] in clean)) return null;
    }
    return {
      schema: 1,
      id: doc.id,
      name: doc.name,
      description: typeof description === "string" ? description : "",
      tokens: clean,
    };
  }

  function applyThemeTokens(doc, style) {
    if (!doc || !style) return;
    for (var i = 0; i < THEME_TOKENS.length; i++) {
      var name = THEME_TOKENS[i];
      if (name in doc.tokens) style.setProperty("--" + name, doc.tokens[name]);
    }
  }

  function clearThemeTokens(style) {
    if (!style) return;
    for (var i = 0; i < THEME_TOKENS.length; i++) {
      style.removeProperty("--" + THEME_TOKENS[i]);
    }
  }

  function readStoredThemeDoc(storage) {
    if (!storage) return null;
    try {
      var raw = storage.getItem(THEME_DOC_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (err) { return null; }
  }

  function saveStoredThemeDoc(storage, doc) {
    if (!storage) return;
    try {
      if (doc) storage.setItem(THEME_DOC_KEY, JSON.stringify(doc));
      else storage.removeItem(THEME_DOC_KEY);
    } catch (err) { /* private mode */ }
  }

  /* Boot restore: storage ONLY, zero network (C3). Returns the applied
   * doc or null — app.js calls this before first paint, so a stored
   * theme lands without FOUC exactly like the data-theme mode does. */
  function restoreStoredTheme(storage, style) {
    var doc = sanitizeThemeDoc(readStoredThemeDoc(storage));
    if (doc) applyThemeTokens(doc, style);
    return doc;
  }

  function createThemesUI(deps) {
    deps = deps || {};
    var doc = deps.doc || (typeof document !== "undefined" ? document : null);
    var storage = deps.storage || null;
    var style = deps.style || null;
    var request = deps.request || function () {
      return Promise.reject(new Error("no transport"));
    };
    var write = deps.write || function () {
      return Promise.reject(new Error("no transport"));
    };
    var translate = deps.t || null;
    var applyMode = deps.applyMode || function () {};
    var navigatorObj = deps.navigator ||
      (typeof navigator !== "undefined" ? navigator : null);
    var createObjectURL = deps.createObjectURL ||
      (typeof URL !== "undefined" && typeof URL.createObjectURL === "function"
        ? URL.createObjectURL.bind(URL) : null);
    var revokeObjectURL = deps.revokeObjectURL ||
      (typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function"
        ? URL.revokeObjectURL.bind(URL) : null);

    function tr(key, fallback) {
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }

    var catalog = null;   /* the fetched entries, or null until one lands */
    var failed = false;
    var locked = false;   /* PN-01 S3: the failure was a pairing 403 */
    var busy = false;
    var importOpen = false;
    var fileText = null;  /* a chosen file's content beats the paste box */
    var importBusy = false;
    var deleteBusy = false;
    var armedId = null;   /* two-tap delete: the id whose button is armed */
    var notice = null;    /* {kind: "ok"|"error", text} — replaced by actions */
    var exportJson = null; /* set when the JSON is shown for a manual copy */

    function el(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.setAttribute("class", className);
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    function box() { return doc ? doc.getElementById("themes-box") : null; }

    function activeDoc() { return sanitizeThemeDoc(readStoredThemeDoc(storage)); }

    /* No stored doc: the active theme is the base palette the
     * data-mode toggle resolved — catalog ids mirror it. */
    function baseActiveId() {
      var attr = doc && doc.documentElement
        ? doc.documentElement.getAttribute("data-theme") : null;
      return attr === "dark" ? "oscuro" : "claro";
    }

    function activeId() {
      var stored = activeDoc();
      return stored ? stored.id : baseActiveId();
    }

    /* One entry chosen from the catalog (or the import flow, T3).
     * claro/oscuro hand control back to the existing toggle; every
     * other theme is gated through sanitizeThemeDoc BEFORE it can
     * touch the stylesheet or storage (C1). */
    function activate(entry) {
      if (!entry || typeof entry !== "object") return;
      armedId = null;
      if (entry.id === "claro" || entry.id === "oscuro") {
        saveStoredThemeDoc(storage, null);
        clearThemeTokens(style);
        applyMode(entry.id === "oscuro" ? "dark" : "light");
        render();
        return;
      }
      var clean = sanitizeThemeDoc(entry);
      if (!clean) return;
      applyThemeTokens(clean, style);
      saveStoredThemeDoc(storage, clean);
      render();
    }

    function selectDefault() {
      armedId = null;
      saveStoredThemeDoc(storage, null);
      clearThemeTokens(style);
      render();
    }

    /* ---- export / copy (S4): the active theme as a schema:1 doc ---- */

    function exportableJson() {
      var stored = activeDoc();
      var current = activeId();
      if (stored && stored.id === current) {
        return JSON.stringify(stored, null, 2) + "\n";
      }
      if (Array.isArray(catalog)) {
        for (var i = 0; i < catalog.length; i++) {
          var entry = catalog[i];
          if (entry && entry.id === current) {
            var clean = sanitizeThemeDoc(entry);
            if (clean) return JSON.stringify(clean, null, 2) + "\n";
          }
        }
      }
      return null;
    }

    function exportActive() {
      var json = exportableJson();
      if (!json) {
        notice = { kind: "error", text: tr("themes.err_export", "No hay tema activo para exportar") };
        render();
        return;
      }
      var name = activeId() + ".json";
      exportJson = null;
      if (createObjectURL && typeof Blob !== "undefined") {
        try {
          var url = createObjectURL(new Blob([json], { type: "application/json" }));
          var anchor = doc.createElement("a");
          anchor.setAttribute("href", url);
          anchor.setAttribute("download", name);
          anchor.click();
          if (revokeObjectURL) revokeObjectURL(url);
          notice = { kind: "ok", text: tr("themes.exported", "Tema exportado como ") + name };
          render();
          return;
        } catch (err) { /* no Blob/URL here: the manual path below holds */ }
      }
      notice = { kind: "ok", text: tr("themes.copy_manual",
        "No se pudo descargar — el JSON quedó abajo para guardarlo") };
      exportJson = json;
      render();
    }

    function copyActive() {
      var json = exportableJson();
      if (!json) {
        notice = { kind: "error", text: tr("themes.err_export", "No hay tema activo para exportar") };
        render();
        return;
      }
      var clipboard = navigatorObj && navigatorObj.clipboard &&
        typeof navigatorObj.clipboard.writeText === "function"
        ? navigatorObj.clipboard : null;
      if (clipboard) {
        clipboard.writeText(json).then(function () {
          exportJson = null;
          notice = { kind: "ok", text: tr("themes.copied", "JSON copiado al portapapeles") };
          render();
        }, function () {
          exportJson = json;
          notice = { kind: "ok", text: tr("themes.copy_manual",
            "No se pudo copiar — el JSON quedó abajo") };
          render();
        });
        return;
      }
      exportJson = json;
      notice = { kind: "ok", text: tr("themes.copy_manual",
        "No hay portapapeles — el JSON quedó abajo para copiarlo") };
      render();
    }

    /* ---- import (S3): file or pasted JSON through POST /themes/import ---- */

    function confirmImport(pasteNode) {
      if (importBusy) return;
      var content = fileText !== null && fileText !== undefined
        ? fileText
        : (pasteNode && typeof pasteNode.value === "string" ? pasteNode.value : "");
      if (!content || !content.trim()) {
        notice = { kind: "error", text: tr("themes.err_empty", "Pega el JSON o elige un archivo .json") };
        render();
        return;
      }
      importBusy = true;
      write("/themes/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: content,
      }).then(function (resp) {
        importBusy = false;
        if (!resp) {
          notice = { kind: "error", text: tr("themes.err_network", "No se pudo importar — sin conexión") };
          render();
          return;
        }
        resp.json().then(function (body) {
          if (resp.ok && body && typeof body === "object") {
            var clean = sanitizeThemeDoc(body);
            if (clean) {
              applyThemeTokens(clean, style);
              saveStoredThemeDoc(storage, clean);
            }
            importOpen = false;
            fileText = null;
            armedId = null;
            notice = { kind: "ok", text: tr("themes.imported", "Tema importado y aplicado") };
            refresh();
            return;
          }
          /* S3: the server's exact 422 reason lands as a text node —
           * nothing is applied, nothing is stored. */
          var detail = body && typeof body.detail === "string" ? body.detail : null;
          notice = {
            kind: "error",
            text: detail
              ? tr("themes.err_import", "No se pudo importar") + ": " + detail
              : (resp.status === 413
                  ? tr("themes.err_size", "El tema supera el límite de tamaño")
                  : tr("themes.err_generic", "No se pudo importar")),
          };
          render();
        }, function () {
          notice = {
            kind: "error",
            text: resp.status === 413
              ? tr("themes.err_size", "El tema supera el límite de tamaño")
              : tr("themes.err_generic", "No se pudo importar"),
          };
          render();
        });
      }, function () {
        importBusy = false;
        notice = { kind: "error", text: tr("themes.err_network", "No se pudo importar — sin conexión") };
        render();
      });
    }

    /* ---- delete (S5): user themes only, two taps ---- */

    function makeDelete(id) {
      return function () {
        if (armedId !== id) {
          armedId = id;
          render();
          return;
        }
        if (deleteBusy) return;
        armedId = null;
        deleteBusy = true;
        write("/themes/" + id, { method: "DELETE" }).then(function (resp) {
          deleteBusy = false;
          if (!resp || !resp.ok) {
            notice = { kind: "error", text: tr("themes.err_delete", "No se pudo borrar el tema") };
            refresh();
            return;
          }
          /* deleting the ACTIVE theme is a deactivation: overrides and
           * the stored doc go; the claro/oscuro toggle is untouched */
          var stored = activeDoc();
          if (stored && stored.id === id) {
            saveStoredThemeDoc(storage, null);
            clearThemeTokens(style);
          }
          notice = { kind: "ok", text: tr("themes.deleted", "Tema borrado") };
          refresh();
        }, function () {
          deleteBusy = false;
          notice = { kind: "error", text: tr("themes.err_delete", "No se pudo borrar el tema") };
          refresh();
        });
      };
    }

    function refreshButtonRow() {
      var head = el("div", "cards-title");
      head.appendChild(el("div", "push-title", tr("themes.title", "Temas")));
      var button = el("button", "cards-refresh", "↻");
      button.setAttribute("type", "button");
      var label = tr("themes.refresh_title", "Actualizar temas");
      button.setAttribute("title", label);
      button.setAttribute("aria-label", label);
      button.disabled = busy;
      button.addEventListener("click", function () { refresh(); });
      head.appendChild(button);
      return head;
    }

    function render() {
      var root = box();
      if (!root) return;
      clear(root);
      root.appendChild(refreshButtonRow());
      if (notice) {
        root.appendChild(el("div", notice.kind === "ok" ? "themes-ok" : "themes-error", notice.text));
      }
      if (failed && !catalog) {
        root.appendChild(el("div", "push-status",
          locked
            ? tr("themes.locked", "Temas bloqueados: empareja este dispositivo")
            : tr("themes.fail", "No se pudo cargar el catálogo de temas — sin conexión")));
      } else if (!catalog) {
        root.appendChild(el("div", "push-status", tr("common.loading", "Cargando…")));
      } else {
        var entries = Array.isArray(catalog) ? catalog : [];
        var stored = activeDoc();
        var current = activeId();
        var storedInCatalog = false;
        var list = el("div", "themes-list");
        for (var i = 0; i < entries.length; i++) {
          var entry = entries[i];
          if (!entry || typeof entry !== "object" || typeof entry.id !== "string") continue;
          if (stored && entry.id === stored.id) storedInCatalog = true;
          var isActive = entry.id === current;
          var item = el("button", "themes-item" + (isActive ? " active" : ""),
            typeof entry.name === "string" && entry.name ? entry.name : entry.id);
          item.setAttribute("type", "button");
          if (isActive) {
            item.setAttribute("title", tr("themes.active_title", "Tema activo"));
            item.setAttribute("aria-label", item.textContent + " — " + tr("themes.active_title", "Tema activo"));
          } else if (typeof entry.description === "string" && entry.description) {
            item.setAttribute("title", entry.description);
          }
          item.addEventListener("click", function (picked) {
            return function () { activate(picked); };
          }(entry));
          /* S5: presets are code — only user themes carry a Borrar
           * control, armed by the first tap and fired by the second. */
          if (entry.built_in === false) {
            var row = el("div", "themes-row");
            row.appendChild(item);
            var del = el("button",
              "themes-delete" + (armedId === entry.id ? " armed" : ""),
              armedId === entry.id
                ? tr("themes.delete_confirm", "¿Borrar?")
                : tr("themes.delete", "Borrar"));
            del.setAttribute("type", "button");
            del.setAttribute("title", tr("themes.delete_title", "Borrar tema de usuario"));
            del.setAttribute("aria-label", tr("themes.delete_title", "Borrar tema de usuario") + ": " + item.textContent);
            del.addEventListener("click", makeDelete(entry.id));
            row.appendChild(del);
            list.appendChild(row);
          } else {
            list.appendChild(item);
          }
        }
        root.appendChild(list);
        if (stored && !storedInCatalog) {
          root.appendChild(el("div", "themes-desc", tr("themes.local_title",
            "Activa solo en este dispositivo — no está en el catálogo del servidor")));
        }
      }
      /* The action row is always on: export/copy work from the stored
       * doc even when the catalog fetch failed. */
      var actions = el("div", "themes-actions");
      var defaultBtn = el("button", "themes-default", tr("themes.default", "Por defecto"));
      defaultBtn.setAttribute("type", "button");
      defaultBtn.setAttribute("title", tr("themes.default_title", "Volver al tema base (claro/oscuro)"));
      defaultBtn.addEventListener("click", function () { selectDefault(); });
      actions.appendChild(defaultBtn);
      var exportBtn = el("button", "themes-export", tr("themes.export", "Exportar activa"));
      exportBtn.setAttribute("type", "button");
      exportBtn.setAttribute("title", tr("themes.export_title", "Descargar el tema activo como .json"));
      exportBtn.addEventListener("click", function () { exportActive(); });
      actions.appendChild(exportBtn);
      var copyBtn = el("button", "themes-copy", tr("themes.copy", "Copiar JSON"));
      copyBtn.setAttribute("type", "button");
      copyBtn.setAttribute("title", tr("themes.copy_title", "Copiar el JSON del tema activo"));
      copyBtn.addEventListener("click", function () { copyActive(); });
      actions.appendChild(copyBtn);
      var importBtn = el("button", "themes-import-toggle", tr("themes.import", "Importar tema"));
      importBtn.setAttribute("type", "button");
      importBtn.setAttribute("title", tr("themes.import_title", "Importar un tema desde un archivo o JSON pegado"));
      importBtn.addEventListener("click", function () {
        importOpen = !importOpen;
        fileText = null;
        notice = null;
        render();
      });
      actions.appendChild(importBtn);
      root.appendChild(actions);
      if (importOpen) {
        var area = el("div", "themes-import");
        var file = el("input", "themes-file");
        file.setAttribute("type", "file");
        file.setAttribute("accept", ".json,application/json");
        file.setAttribute("aria-label", tr("themes.import_file", "Elegir archivo .json"));
        file.addEventListener("change", function () {
          var picked = file.files && file.files[0];
          if (!picked || typeof picked.text !== "function") return;
          picked.text().then(function (content) {
            fileText = typeof content === "string" ? content : null;
            render();
          }, function () {
            notice = { kind: "error", text: tr("themes.err_read", "No se pudo leer el archivo") };
            render();
          });
        });
        area.appendChild(file);
        var paste = el("textarea", "themes-json");
        paste.setAttribute("placeholder", tr("themes.import_paste", "…o pega aquí el JSON del tema"));
        paste.setAttribute("aria-label", tr("themes.import_paste_aria", "JSON del tema"));
        area.appendChild(paste);
        var run = el("button", "themes-import-run", tr("themes.import_confirm", "Importar"));
        run.setAttribute("type", "button");
        run.disabled = importBusy;
        run.addEventListener("click", function () { confirmImport(paste); });
        area.appendChild(run);
        var cancel = el("button", "themes-import-cancel", tr("themes.import_cancel", "Cancelar"));
        cancel.setAttribute("type", "button");
        cancel.addEventListener("click", function () {
          importOpen = false;
          fileText = null;
          render();
        });
        area.appendChild(cancel);
        root.appendChild(area);
      }
      if (exportJson) {
        var result = el("div", "themes-export-result");
        var out = el("textarea", "themes-json");
        out.setAttribute("readonly", "readonly");
        out.setAttribute("aria-label", tr("themes.export_aria", "JSON del tema activo"));
        out.value = exportJson;
        result.appendChild(out);
        root.appendChild(result);
      }
    }

    function refresh() {
      if (busy) return Promise.resolve(null);
      busy = true;
      render();
      return Promise.resolve().then(function () {
        return request("/themes", { cache: "no-store" });
      }).then(function (resp) {
        if (!resp || !resp.ok) {
          catalog = null;
          failed = true;
          /* PN-01 S3: only the pairing class is a lock; a 500 is an
           * outage-class answer and keeps the offline copy. */
          locked = !!resp && resp.status === 403;
          return null;
        }
        locked = false;
        return resp.json().then(function (body) {
          catalog = body && Array.isArray(body.themes) ? body.themes : null;
          failed = catalog === null;
          return null;
        }, function () {
          catalog = null;
          failed = true;
          locked = false;  // a broken 200 body is not a lock
          return null;
        });
      }, function () {
        catalog = null;
        failed = true;
        locked = false;  // network failure: the offline copy is honest
        return null;
      }).then(function () {
        busy = false;
        render();
        return state();
      }, function () {
        busy = false;
        render();
        return state();
      });
    }

    function state() {
      return {
        busy: busy,
        failed: failed,
        locked: locked,
        count: Array.isArray(catalog) ? catalog.length : 0,
        active: activeId(),
      };
    }

    render();  /* first paint: Cargando… until the sheet-open refresh */

    return {
      refresh: refresh,
      render: render,
      state: state,
      activate: activate,
      selectDefault: selectDefault,
    };
  }

  /* ---- Sheet IA (P132-54): collapsible sections + quick filter ----
   *
   * Pure DOM + localStorage, ZERO fetches: the cards keep loading only
   * in the app.js sheet-open seam, and this layer never touches the
   * wire. Section titles stay DIRECT children of .s-body (the PN-01
   * browser tests pin `.s-body > .s-section-title` with "Identidad"
   * first); only the content moves into a .s-section-body wrapper the
   * collapse toggle hides. The filter matches normalized text (NFD
   * diacritic fold + token AND — palette.js's standard) across each
   * block's text plus its data-settings-keywords attribute, and never
   * un-hides rows OTHER modules hid (the haptics row hides itself on
   * unsupported devices) except when they match. */

  var SECTIONS_KEY = "herdr-brain-settings-sections-v1";

  function foldText(text) {
    return String(text === null || text === undefined ? "" : text)
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function filterMatches(query, haystack) {
    var tokens = foldText(query).trim().split(/\s+/);
    var live = [];
    for (var i = 0; i < tokens.length; i++) {
      if (tokens[i]) live.push(tokens[i]);
    }
    if (live.length === 0) return true;
    var hay = foldText(haystack);
    for (var j = 0; j < live.length; j++) {
      if (hay.indexOf(live[j]) === -1) return false;
    }
    return true;
  }

  function loadSectionState(storage) {
    var out = {};
    if (!storage) return out;
    try {
      var raw = storage.getItem(SECTIONS_KEY);
      var parsed = raw ? JSON.parse(raw) : null;
      var collapsed = parsed && typeof parsed === "object" ? parsed.collapsed : null;
      if (collapsed && typeof collapsed === "object" && !Array.isArray(collapsed)) {
        for (var key in collapsed) {
          if (Object.prototype.hasOwnProperty.call(collapsed, key) && collapsed[key] === true) {
            out[key] = true;
          }
        }
      }
    } catch (err) { /* corrupt payload: every section starts expanded */ }
    return out;
  }

  function saveSectionState(storage, collapsed) {
    if (!storage) return;
    var onlyTrue = {};
    for (var key in collapsed) {
      if (Object.prototype.hasOwnProperty.call(collapsed, key) && collapsed[key] === true) {
        onlyTrue[key] = true;
      }
    }
    try {
      storage.setItem(SECTIONS_KEY, JSON.stringify({ schema: 1, collapsed: onlyTrue }));
    } catch (err) { /* private mode */ }
  }

  function nodeText(node) {
    var keywords = node.getAttribute ? node.getAttribute("data-settings-keywords") : null;
    var text = node.textContent || "";
    return keywords ? text + " " + keywords : text;
  }

  function createSettingsSections(deps) {
    deps = deps || {};
    var storage = deps.storage || null;
    var sections = Array.isArray(deps.sections) ? deps.sections : [];
    var input = deps.input || null;
    var clearBtn = deps.clearButton || null;
    var emptyNode = deps.emptyNode || null;
    var collapsed = loadSectionState(storage);
    /* Nodes THIS filter hid — clearing unhides only these, so a row
     * another module hid (haptics on unsupported devices) stays hidden. */
    var filterHidden = [];

    function applyCollapse(section, isCollapsed) {
      section.title.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
      section.body.hidden = !!isCollapsed;
    }

    function restoreCollapse() {
      for (var i = 0; i < sections.length; i++) {
        applyCollapse(sections[i], collapsed[sections[i].key] === true);
      }
    }

    function persist() {
      saveSectionState(storage, collapsed);
    }

    function toggle(section) {
      if (collapsed[section.key] === true) delete collapsed[section.key];
      else collapsed[section.key] = true;
      persist();
      applyCollapse(section, collapsed[section.key] === true);
    }

    function unhideRecorded(node) {
      var at = filterHidden.indexOf(node);
      if (at !== -1) {
        filterHidden.splice(at, 1);
        node.hidden = false;
      }
    }

    function showAllBlocks(section) {
      for (var i = 0; i < section.content.length; i++) {
        unhideRecorded(section.content[i]);
      }
    }

    /* Matching sections auto-expand VISUALLY only: the collapsed map is
     * untouched during a filter, so clearing restores the operator's
     * prior per-section state without persisting the search's expansion. */
    function applyFilter(query) {
      if (!query || !String(query).trim()) {
        clearFilter();
        return;
      }
      var anyMatch = false;
      for (var i = 0; i < sections.length; i++) {
        var section = sections[i];
        var sectionMatch = false;
        for (var j = 0; j < section.content.length; j++) {
          var node = section.content[j];
          if (filterMatches(query, nodeText(node))) {
            sectionMatch = true;
            unhideRecorded(node);
            node.hidden = false;
          } else {
            if (!node.hidden) {
              node.hidden = true;
              if (filterHidden.indexOf(node) === -1) filterHidden.push(node);
            }
          }
        }
        section.title.hidden = !sectionMatch;
        if (sectionMatch) {
          if (filterHidden.indexOf(section.title) !== -1) {
            filterHidden.splice(filterHidden.indexOf(section.title), 1);
          }
          if (filterHidden.indexOf(section.body) !== -1) {
            filterHidden.splice(filterHidden.indexOf(section.body), 1);
          }
          section.title.setAttribute("aria-expanded", "true");
          section.body.hidden = false;
          anyMatch = true;
        } else {
          if (!section.title.hidden) filterHidden.push(section.title);
          section.body.hidden = true;
          if (filterHidden.indexOf(section.body) === -1) filterHidden.push(section.body);
        }
      }
      if (emptyNode) emptyNode.hidden = anyMatch;
      if (clearBtn) clearBtn.hidden = false;
    }

    function clearFilter() {
      if (input) input.value = "";
      /* The record drains as showAllBlocks unhides exactly the nodes
       * THIS filter hid — emptied after, never before. */
      restoreCollapse();
      for (var i = 0; i < sections.length; i++) {
        var section = sections[i];
        section.title.hidden = false;
        showAllBlocks(section);
      }
      filterHidden.length = 0;
      if (emptyNode) emptyNode.hidden = true;
      if (clearBtn) clearBtn.hidden = true;
    }

    for (var s = 0; s < sections.length; s++) {
      (function (section) {
        if (section.title && section.title.addEventListener) {
          section.title.addEventListener("click", function () { toggle(section); });
        }
      })(sections[s]);
    }
    if (input && input.addEventListener) {
      input.addEventListener("input", function () { applyFilter(input.value); });
    }
    if (clearBtn && clearBtn.addEventListener) {
      clearBtn.addEventListener("click", function () { clearFilter(); });
    }
    restoreCollapse();

    return {
      applyFilter: applyFilter,
      clearFilter: clearFilter,
      collapsed: function () { return Object.assign({}, collapsed); },
    };
  }

  /* DOM scan for the self-boot below (browser only): pairs each
   * .s-section-title button with its .s-section-body wrapper. */
  function collectSections(doc) {
    if (!doc || !doc.getElementById || !doc.getElementById("settings-sheet")) return null;
    var root = doc.getElementById("settings-sheet");
    var titles = root.querySelectorAll(".s-section-title[data-settings-section]");
    var sections = [];
    for (var i = 0; i < titles.length; i++) {
      var title = titles[i];
      var key = title.getAttribute("data-settings-section");
      var body = root.querySelector('.s-section-body[data-settings-section="' + key + '"]');
      if (!body) continue;
      var content = [];
      for (var c = 0; c < body.children.length; c++) content.push(body.children[c]);
      sections.push({ key: key, title: title, body: body, content: content });
    }
    return {
      input: doc.getElementById("settings-filter"),
      clearButton: doc.getElementById("settings-filter-clear"),
      emptyNode: doc.getElementById("settings-empty"),
      sections: sections,
    };
  }

  var api = {
    createSettings: createSettings,
    createStatusCards: createStatusCards,
    createThemesUI: createThemesUI,
    foldText: foldText,
    filterMatches: filterMatches,
    loadSectionState: loadSectionState,
    saveSectionState: saveSectionState,
    SECTIONS_KEY: SECTIONS_KEY,
    createSettingsSections: createSettingsSections,
    collectSections: collectSections,
    sanitizeThemeDoc: sanitizeThemeDoc,
    restoreStoredTheme: restoreStoredTheme,
    applyThemeTokens: applyThemeTokens,
    clearThemeTokens: clearThemeTokens,
    readStoredThemeDoc: readStoredThemeDoc,
    saveStoredThemeDoc: saveStoredThemeDoc,
    validTokenValue: validTokenValue,
    THEME_TOKENS: THEME_TOKENS,
    THEME_DOC_KEY: THEME_DOC_KEY,
    formatResetLocal: formatResetLocal,
    formatBps: formatBps,
    clampPercent: clampPercent,
    nextThemeMode: nextThemeMode,
    resolveThemeMode: resolveThemeMode,
    resolvedTheme: resolvedTheme,
    systemPrefersDark: systemPrefersDark,
    hapticsSupported: hapticsSupported,
    HAPTIC_PATTERNS: HAPTIC_PATTERNS,
    FONT_STEPS: FONT_STEPS,
    FONT_SCALE: FONT_SCALE,
    FONT_ZONES: FONT_ZONES,
    FONT_VARS: FONT_VARS,
    migrateFonts: migrateFonts,
    SETTINGS_KEY: SETTINGS_KEY,
    THEME_KEY: THEME_KEY,
  };

  /* Self-boot (P132-54): loaded as a plain <script> at the end of body,
   * the sheet DOM already exists — wire the real section IA here. app.js
   * owns createSettings (the appearance rows); this layer is
   * self-contained (DOM + localStorage, zero fetches), so no app.js
   * wiring is needed and none may be added (fixed edit surface). Node
   * requires the module for tests: document is undefined there, no boot. */
  if (typeof document !== "undefined" && typeof document.getElementById === "function") {
    var sectionWiring = collectSections(document);
    if (sectionWiring) {
      api.sectionsUI = createSettingsSections(Object.assign({}, sectionWiring, {
        storage: typeof localStorage !== "undefined" ? localStorage : null,
      }));
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.BrainSettings = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
