/* Pure SVG sparklines (P132-12) — zero dependencies, zero innerHTML.
 *
 * Exports pure geometry/stat helpers for Node tests (`module.exports`)
 * and `window.Sparkline.render(container, points, opts)` for the PWA.
 * Every SVG element is constructed with `document.createElementNS`,
 * and every textual label/legend uses `textContent` only. */

(function (global) {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var DEFAULT_WIDTH = 240;
  var DEFAULT_HEIGHT = 56;
  var DEFAULT_PADDING = 4;

  function isFiniteNum(value) {
    return typeof value === "number" && isFinite(value);
  }

  function extractSeries(samples, key) {
    if (!Array.isArray(samples) || !key) return [];
    var out = [];
    for (var i = 0; i < samples.length; i++) {
      var row = samples[i];
      if (!row || typeof row !== "object") continue;
      var value = row[key];
      if (isFiniteNum(value)) out.push(value);
    }
    return out;
  }

  function computeStats(values) {
    if (!Array.isArray(values)) return null;
    var count = 0;
    var sum = 0;
    var min = Infinity;
    var max = -Infinity;
    var last = null;
    for (var i = 0; i < values.length; i++) {
      var v = values[i];
      if (!isFiniteNum(v)) continue;
      count++;
      sum += v;
      if (v < min) min = v;
      if (v > max) max = v;
      last = v;
    }
    if (count === 0) return null;
    return {
      count: count,
      last: last,
      avg: sum / count,
      min: min,
      max: max,
    };
  }

  function computeBounds(values, opts) {
    opts = opts || {};
    var stats = computeStats(values);
    var min = isFiniteNum(opts.min) ? opts.min : (stats ? stats.min : 0);
    var max = isFiniteNum(opts.max) ? opts.max : (stats ? stats.max : 100);
    if (isFiniteNum(opts.threshold)) {
      if (opts.threshold < min) min = opts.threshold;
      if (opts.threshold > max) max = opts.threshold;
    }
    if (max <= min) max = min + 1;
    return { min: min, max: max };
  }

  function mapY(value, bounds, opts) {
    opts = opts || {};
    var height = isFiniteNum(opts.height) ? opts.height : DEFAULT_HEIGHT;
    var padding = isFiniteNum(opts.padding) ? opts.padding : DEFAULT_PADDING;
    var span = bounds.max - bounds.min;
    if (span <= 0) return height / 2;
    var plotH = Math.max(1, height - padding * 2);
    var ratio = (value - bounds.min) / span;
    if (ratio < 0) ratio = 0;
    if (ratio > 1) ratio = 1;
    return padding + (1 - ratio) * plotH;
  }

  function thresholdY(threshold, bounds, opts) {
    if (!isFiniteNum(threshold)) return null;
    return mapY(threshold, bounds, opts);
  }

  function buildPolylinePoints(values, opts) {
    opts = opts || {};
    var width = isFiniteNum(opts.width) ? opts.width : DEFAULT_WIDTH;
    var padding = isFiniteNum(opts.padding) ? opts.padding : DEFAULT_PADDING;
    var clean = [];
    if (Array.isArray(values)) {
      for (var i = 0; i < values.length; i++) {
        if (isFiniteNum(values[i])) clean.push(values[i]);
      }
    }
    if (clean.length === 0) return [];
    var bounds = computeBounds(clean, opts);
    var x0 = padding;
    var x1 = Math.max(padding + 1, width - padding);
    if (clean.length === 1) {
      var singleY = mapY(clean[0], bounds, opts);
      return [
        { x: x0, y: singleY },
        { x: x1, y: singleY },
      ];
    }
    var plotW = x1 - x0;
    var out = [];
    for (var j = 0; j < clean.length; j++) {
      var x = x0 + (j / (clean.length - 1)) * plotW;
      var y = mapY(clean[j], bounds, opts);
      out.push({ x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) });
    }
    return out;
  }

  function formatAriaLabel(label, stats, unit, labels) {
    var name = label || "Serie";
    var u = unit !== undefined && unit !== null ? String(unit) : "%";
    if (!stats) return name + ": sin muestras";
    var lastWord = (labels && labels.last) || "último";
    var avgWord = (labels && labels.avg) || "promedio";
    var peakWord = (labels && labels.peak) || "pico";
    return (
      name + ": " +
      lastWord + " " + Math.round(stats.last) + u + ", " +
      avgWord + " " + Math.round(stats.avg) + u + ", " +
      peakWord + " " + Math.round(stats.max) + u
    );
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function render(container, points, opts) {
    if (!container) return null;
    opts = opts || {};
    var doc = opts.doc || container.ownerDocument || (typeof document !== "undefined" ? document : null);
    if (!doc) return null;
    clearNode(container);

    var width = isFiniteNum(opts.width) ? opts.width : DEFAULT_WIDTH;
    var height = isFiniteNum(opts.height) ? opts.height : (opts.compact ? 28 : DEFAULT_HEIGHT);
    var padding = isFiniteNum(opts.padding) ? opts.padding : (opts.compact ? 2 : DEFAULT_PADDING);
    var unit = opts.unit !== undefined && opts.unit !== null ? String(opts.unit) : "%";
    var label = typeof opts.label === "string" && opts.label ? opts.label : "Serie";
    var hasThreshold = isFiniteNum(opts.threshold);

    var clean = [];
    if (Array.isArray(points)) {
      for (var i = 0; i < points.length; i++) {
        if (isFiniteNum(points[i])) clean.push(points[i]);
      }
    }

    var wrap = doc.createElement("div");
    wrap.setAttribute("class", opts.compact ? "sparkline-wrap compact" : "sparkline-wrap");

    if (clean.length === 0) {
      var empty = doc.createElement("div");
      empty.setAttribute("class", "sparkline-empty");
      empty.setAttribute("role", "img");
      empty.setAttribute("aria-label", opts.emptyAria || (label + ": " + (opts.emptyText || "sin muestras")));
      empty.style.height = height + "px";
      empty.textContent = opts.emptyText || "Sin muestras en esta ventana";
      wrap.appendChild(empty);
      if (hasThreshold && !opts.compact) {
        var emptyLegend = doc.createElement("div");
        emptyLegend.setAttribute("class", "sparkline-legend");
        emptyLegend.textContent = (opts.thresholdLabel || "Umbral") + ": " + Math.round(opts.threshold) + unit;
        wrap.appendChild(emptyLegend);
      }
      container.appendChild(wrap);
      return wrap;
    }

    var stats = computeStats(clean);
    var bounds = computeBounds(clean, {
      min: opts.min,
      max: opts.max,
      threshold: hasThreshold ? opts.threshold : undefined,
    });
    var coords = buildPolylinePoints(clean, {
      width: width,
      height: height,
      padding: padding,
      min: bounds.min,
      max: bounds.max,
    });

    var svg = doc.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "sparkline-svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", String(height));
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", formatAriaLabel(label, stats, unit, opts.ariaWords));
    svg.style.height = height + "px";
    svg.style.display = "block";

    if (hasThreshold) {
      var yLine = thresholdY(opts.threshold, bounds, { height: height, padding: padding });
      var line = doc.createElementNS(SVG_NS, "line");
      line.setAttribute("class", "sparkline-threshold");
      line.setAttribute("x1", String(padding));
      line.setAttribute("x2", String(width - padding));
      line.setAttribute("y1", String(Number(yLine.toFixed(2))));
      line.setAttribute("y2", String(Number(yLine.toFixed(2))));
      line.setAttribute("stroke-dasharray", "4 3");
      svg.appendChild(line);
    }

    var pointAttr = coords.map(function (pt) { return pt.x + "," + pt.y; }).join(" ");
    var polyline = doc.createElementNS(SVG_NS, "polyline");
    polyline.setAttribute("class", "sparkline-line");
    polyline.setAttribute("fill", "none");
    polyline.setAttribute("points", pointAttr);
    svg.appendChild(polyline);

    wrap.appendChild(svg);

    if (hasThreshold && !opts.compact) {
      var legend = doc.createElement("div");
      legend.setAttribute("class", "sparkline-legend");
      legend.textContent = (opts.thresholdLabel || "Umbral") + ": " + Math.round(opts.threshold) + unit;
      wrap.appendChild(legend);
    }

    container.appendChild(wrap);
    return wrap;
  }

  var api = {
    extractSeries: extractSeries,
    computeStats: computeStats,
    computeBounds: computeBounds,
    buildPolylinePoints: buildPolylinePoints,
    thresholdY: thresholdY,
    formatAriaLabel: formatAriaLabel,
    render: render,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (global) {
    global.Sparkline = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
