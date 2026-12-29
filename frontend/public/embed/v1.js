(function () {
  "use strict";
  const VERSION = "1.4.1";
  const script = document.currentScript;
  if (!script) return;
  const api = script.dataset.api || "http://localhost:8002";
  const workspace = script.dataset.workspace;
  const userId = script.dataset.user || "local-test-user";
  const roles = (script.dataset.roles || "admin").split(",").map(value => value.trim()).filter(Boolean);
  const telemetryUrl = script.dataset.telemetryUrl || (api + "/api/telemetry/events");
  const sampleRate = Number(script.dataset.sampleRate || "1");
  const mount = document.querySelector(script.dataset.target || "#aiplugin-search");

  // ---------- styles (class-prefixed so host CSS and ours do not collide) ----------
  if (!document.getElementById("aiplugin-styles")) {
    const style = document.createElement("style");
    style.id = "aiplugin-styles";
    style.textContent = [
      ".aiplugin-panel{position:fixed;right:22px;bottom:86px;z-index:2147483000;width:min(760px,calc(100vw - 28px));max-height:min(760px,calc(100vh - 115px));display:none;flex-direction:column;font:14px/1.4 system-ui,sans-serif;color:#26342a;border:1px solid #dfe8df;border-radius:16px;background:#fff;box-shadow:0 18px 60px #17301f30;overflow:hidden;box-sizing:border-box}",
      ".aiplugin-panel.aiplugin-open{display:flex}",
      ".aiplugin-head{padding:13px 15px;background:#f4f8f4;border-bottom:1px solid #e9eee9;display:flex;justify-content:space-between;align-items:center}",
      ".aiplugin-title{font-weight:700}.aiplugin-sub{font-size:11px;color:#728075;margin-top:3px}",
      ".aiplugin-close{border:0;background:transparent;font-size:20px;color:#718076;cursor:pointer}",
      ".aiplugin-body{padding:14px;overflow:auto;min-height:0}",
      ".aiplugin-ask{display:flex;gap:8px}",
      ".aiplugin-ask input{flex:1;min-width:0;padding:10px;border:1px solid #dce5dd;border-radius:8px;font:inherit;color:inherit}",
      ".aiplugin-ask button{padding:0 14px;border:0;border-radius:8px;background:#267354;color:#fff;cursor:pointer;font:inherit}",
      ".aiplugin-ask button:disabled{opacity:.6;cursor:wait}",
      ".aiplugin-status{margin:8px 0;color:#6e786e;font-size:12px;min-height:16px}",
      ".aiplugin-status.aiplugin-error{color:#a33a2b}",
      ".aiplugin-launcher{position:fixed;right:22px;bottom:22px;z-index:2147483001;border:0;border-radius:999px;background:#267354;color:#fff;padding:13px 18px;font:600 14px system-ui,sans-serif;box-shadow:0 8px 25px #17301f35;cursor:pointer}",
      ".aiplugin-result{font:13px/1.45 system-ui,sans-serif;color:#26342a;text-align:left}",
      ".aiplugin-summary{margin:0 0 4px;font-weight:600;font-size:14px}",
      ".aiplugin-meta{display:flex;flex-wrap:wrap;gap:4px 12px;color:#6e786e;font-size:12px;margin:0 0 10px}",
      ".aiplugin-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin:0 0 8px}",
      ".aiplugin-tabs{display:inline-flex;border:1px solid #dce5dd;border-radius:8px;overflow:hidden}",
      ".aiplugin-tabs button{border:0;border-right:1px solid #dce5dd;background:#fff;padding:5px 12px;font:inherit;font-size:12px;color:#26342a;cursor:pointer}",
      ".aiplugin-tabs button:last-child{border-right:0}",
      ".aiplugin-tabs button[aria-pressed=\"true\"]{background:#267354;color:#fff}",
      ".aiplugin-controls{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin:0 0 8px;font-size:12px}",
      ".aiplugin-control{display:inline-flex;align-items:center;gap:5px;color:#6e786e;margin:0}",
      ".aiplugin-control select,.aiplugin-search{font:inherit;font-size:12px;padding:4px 6px;border:1px solid #dce5dd;border-radius:6px;background:#fff;color:#26342a;max-width:180px;height:auto}",
      ".aiplugin-search{width:170px}",
      ".aiplugin-button{border:1px solid #dce5dd;background:#fff;border-radius:6px;padding:4px 10px;font:inherit;font-size:12px;cursor:pointer;color:#26342a}",
      ".aiplugin-table-wrap{overflow:auto;max-height:380px;border:1px solid #e4ebe4;border-radius:10px;background:#fff}",
      "table.aiplugin-table{border-collapse:collapse;width:100%;font-size:12.5px;margin:0}",
      "table.aiplugin-table th{position:sticky;top:0;z-index:1;background:#f4f8f4;text-align:left;font-weight:600;padding:7px 10px;border-bottom:1px solid #e4ebe4;white-space:nowrap;color:#26342a}",
      "table.aiplugin-table th button{all:unset;cursor:pointer;display:inline-flex;gap:4px;align-items:center}",
      "table.aiplugin-table td{padding:6px 10px;border-bottom:1px solid #f0f3f0;white-space:nowrap;max-width:280px;overflow:hidden;text-overflow:ellipsis;color:#26342a}",
      "table.aiplugin-table .aiplugin-num{text-align:right;font-variant-numeric:tabular-nums}",
      "table.aiplugin-table tfoot td{position:sticky;bottom:0;background:#f4f8f4;font-weight:600;border-top:1px solid #e4ebe4;border-bottom:0}",
      "table.aiplugin-table .aiplugin-total{font-weight:600;background:#f9fbf9}",
      ".aiplugin-count{font-size:11px;color:#6e786e;margin-top:6px}",
      ".aiplugin-chart{width:100%;height:auto;display:block}",
      ".aiplugin-chart text{font:11px system-ui,sans-serif;fill:#5d6a60}",
      ".aiplugin-legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;margin-top:6px}",
      ".aiplugin-legend span{display:inline-flex;align-items:center;gap:5px}",
      ".aiplugin-legend i{width:10px;height:10px;border-radius:2px;display:inline-block}",
      ".aiplugin-empty{padding:14px;color:#6e786e;border:1px dashed #dce5dd;border-radius:10px}",
      ".aiplugin-feedback{display:flex;gap:8px;align-items:center;margin-top:10px;font-size:12px;color:#6e786e}",
      ".aiplugin-feedback button{border:1px solid #dce5dd;background:#fff;border-radius:999px;padding:4px 10px;cursor:pointer;font:inherit;color:#26342a}",
      ".aiplugin-feedback button:disabled{opacity:.5;cursor:default}",
      ".aiplugin-suggestions{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}",
      ".aiplugin-chip{border:1px solid #cfe0d4;background:#f4f8f4;color:#267354;border-radius:999px;padding:5px 11px;cursor:pointer;font:inherit;font-size:12px}"
    ].join("\n");
    document.head.appendChild(style);
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text; // never innerHTML: values come from the database
    return node;
  }

  const SVG_NS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(key => node.setAttribute(key, attrs[key]));
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // ---------- value formatting, driven by the field types the API returns ----------
  const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
  const compactFormat = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
  const identifierKey = /(^id$|_id$|_ids$|_no$|code$|_code_)/i;
  const blank = value => value === null || value === undefined || value === "";

  function formatValue(value, field) {
    if (blank(value)) return "—";
    if (typeof value === "object") return JSON.stringify(value);
    const text = String(value);
    if (field.type === "number" && !identifierKey.test(field.key)) {
      const number = Number(value);
      if (Number.isFinite(number)) return numberFormat.format(number);
    }
    if (field.type === "date") {
      const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
      if (dateOnly) return new Date(+dateOnly[1], +dateOnly[2] - 1, +dateOnly[3]).toLocaleDateString();
      const parsed = new Date(text);
      if (!isNaN(parsed.getTime())) {
        return /T00:00(:00(\.0+)?)?$/.test(text) ? parsed.toLocaleDateString() : parsed.toLocaleString();
      }
    }
    return text;
  }

  function fieldsOf(data) {
    const rows = Array.isArray(data.rows) ? data.rows : [];
    if (Array.isArray(data.fields) && data.fields.length) return data.fields;
    const first = rows.find(row => row && typeof row === "object") || {};
    const keys = Array.isArray(data.columns) && data.columns.length ? data.columns : Object.keys(first);
    return keys.map(key => ({ key, label: key, type: typeof first[key] === "number" ? "number" : "text" }));
  }

  // ---------- report viewer: table (search, sort, totals), chart, compare (pivot), CSV ----------
  const PALETTE = ["#267354", "#3b7dd8", "#d9822b", "#8e5cc7", "#c94f6d", "#2a9d8f", "#a39125", "#6b7a8f"];
  const SUMMARIES = [["sum", "Sum"], ["avg", "Average"], ["min", "Min"], ["max", "Max"], ["count", "Count"]];
  const MAX_SERIES = 8;
  const MAX_BARS = 40;

  const isMeasure = field => field.type === "number" && !identifierKey.test(field.key);

  function compareValues(a, b, field) {
    if (blank(a) || blank(b)) return Number(blank(a)) - Number(blank(b)); // blanks last
    if (field.type === "number") return Number(a) - Number(b);
    if (field.type === "date") return new Date(a) - new Date(b);
    return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  }

  /** Combine values: sum, avg, min, max (numbers only) or count (non-empty values). */
  function summarize(values, how) {
    if (how === "count") return values.filter(v => !blank(v)).length;
    const numbers = values.filter(v => !blank(v)).map(Number).filter(Number.isFinite);
    if (!numbers.length) return null;
    if (how === "avg") return numbers.reduce((a, b) => a + b, 0) / numbers.length;
    if (how === "min") return numbers.reduce((a, b) => Math.min(a, b));
    if (how === "max") return numbers.reduce((a, b) => Math.max(a, b));
    return numbers.reduce((a, b) => a + b, 0);
  }

  /** Group rows by x (and optionally a series column) and combine the value column. */
  function aggregate(rows, xField, seriesField, yField, how) {
    const label = (value, field) => blank(value) ? "—" : (field ? formatValue(value, field) : String(value));
    const buckets = new Map();
    const seriesTotals = new Map();
    rows.forEach(function (row) {
      const x = label(row[xField.key], xField);
      const s = seriesField ? label(row[seriesField.key], seriesField) : "";
      const value = yField ? row[yField.key] : 1; // no value column: count rows
      if (!buckets.has(x)) buckets.set(x, { raw: row[xField.key], cells: new Map() });
      const cells = buckets.get(x).cells;
      if (!cells.has(s)) cells.set(s, []);
      cells.get(s).push(value);
      seriesTotals.set(s, (seriesTotals.get(s) || 0) + (Number(value) || 0));
    });
    // Keep the biggest series and fold the rest into "Other" so charts stay readable.
    let series = Array.from(seriesTotals.keys());
    if (series.length > MAX_SERIES) {
      const keep = new Set(series.slice().sort((a, b) => seriesTotals.get(b) - seriesTotals.get(a)).slice(0, MAX_SERIES - 1));
      buckets.forEach(function (bucket) {
        const other = [];
        Array.from(bucket.cells.keys()).forEach(function (s) {
          if (!keep.has(s)) { other.push.apply(other, bucket.cells.get(s)); bucket.cells.delete(s); }
        });
        if (other.length) bucket.cells.set("Other", other);
      });
      series = series.filter(s => keep.has(s)).concat(["Other"]);
    }
    let xs = Array.from(buckets.keys());
    if (xField.type === "date") xs.sort((a, b) => compareValues(buckets.get(a).raw, buckets.get(b).raw, xField));
    const combine = yField ? how : "sum";
    return {
      xs: xs, series: series,
      value: (x, s) => { const cell = buckets.get(x).cells.get(s); return cell ? summarize(cell, combine) : null; },
      rowValues: x => [].concat.apply([], Array.from(buckets.get(x).cells.values())),
      columnValues: s => [].concat.apply([], xs.map(x => buckets.get(x).cells.get(s) || [])),
      allValues: () => [].concat.apply([], xs.map(x => [].concat.apply([], Array.from(buckets.get(x).cells.values())))),
      combine: combine
    };
  }

  function niceScale(min, max, ticks) {
    if (min === max) { max = min + 1; }
    const span = max - min;
    const step0 = Math.pow(10, Math.floor(Math.log10(span / ticks)));
    const step = [1, 2, 5, 10].map(m => m * step0).find(s => span / s <= ticks) || step0 * 10;
    return { min: Math.floor(min / step) * step, max: Math.ceil(max / step) * step, step: step };
  }

  function legend(names) {
    const box = el("div", "aiplugin-legend");
    names.forEach(function (name, i) {
      const item = el("span");
      const swatch = el("i");
      swatch.style.background = PALETTE[i % PALETTE.length];
      item.append(swatch, document.createTextNode(name || "Value"));
      box.append(item);
    });
    return box;
  }

  function xyChart(agg, type, yLabel, formatY) {
    const xs = type === "bar" ? agg.xs.slice(0, MAX_BARS) : agg.xs;
    const series = agg.series;
    const W = 680, H = 300, left = 58, right = 14, top = 14, bottom = 70;
    const plotW = W - left - right, plotH = H - top - bottom;
    const values = [];
    xs.forEach(x => series.forEach(s => { const v = agg.value(x, s); if (v !== null) values.push(v); }));
    const scale = niceScale(Math.min(0, ...values), Math.max(0, ...values), 5);
    const y = v => top + plotH - ((v - scale.min) / (scale.max - scale.min)) * plotH;
    const band = plotW / Math.max(1, xs.length);
    const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "aiplugin-chart", role: "img", "aria-label": yLabel });
    for (let v = scale.min; v <= scale.max + scale.step / 2; v += scale.step) {
      chart.append(svg("line", { x1: left, x2: W - right, y1: y(v), y2: y(v), stroke: "#e7ece7" }));
      chart.append(svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }, compactFormat.format(v)));
    }
    chart.append(svg("line", { x1: left, x2: W - right, y1: y(0), y2: y(0), stroke: "#b9c4bb" }));
    const every = Math.max(1, Math.ceil(xs.length / 14));
    xs.forEach(function (x, i) {
      if (i % every) return;
      const cx = left + band * (i + 0.5);
      const text = x.length > 16 ? x.slice(0, 15) + "…" : x;
      chart.append(svg("text", { x: cx, y: H - bottom + 14, "text-anchor": "end", transform: `rotate(-35 ${cx} ${H - bottom + 14})` }, text));
    });
    series.forEach(function (s, si) {
      const color = PALETTE[si % PALETTE.length];
      if (type === "line") {
        const points = [], dots = [];
        xs.forEach(function (x, i) {
          const v = agg.value(x, s);
          if (v === null) return;
          const cx = left + band * (i + 0.5);
          points.push(`${cx},${y(v)}`);
          const dot = svg("circle", { cx: cx, cy: y(v), r: 3.5, fill: color });
          dot.append(svg("title", {}, `${x}${s ? " · " + s : ""}: ${formatY(v)}`));
          dots.push(dot);
        });
        chart.append(svg("polyline", { points: points.join(" "), fill: "none", stroke: color, "stroke-width": 2 }));
        dots.forEach(dot => chart.append(dot));
      } else {
        const inner = band * 0.8 / series.length;
        xs.forEach(function (x, i) {
          const v = agg.value(x, s);
          if (v === null) return;
          const bx = left + band * i + band * 0.1 + inner * si;
          const rect = svg("rect", { x: bx, width: Math.max(1, inner - 1), y: Math.min(y(v), y(0)), height: Math.max(1, Math.abs(y(v) - y(0))), fill: color, rx: 2 });
          rect.append(svg("title", {}, `${x}${s ? " · " + s : ""}: ${formatY(v)}`));
          chart.append(rect);
        });
      }
    });
    const box = el("div");
    box.append(chart);
    if (series.length > 1 || series[0]) box.append(legend(series));
    if (type === "bar" && agg.xs.length > xs.length) box.append(el("div", "aiplugin-count", `Showing the first ${xs.length} of ${agg.xs.length} groups.`));
    return box;
  }

  function pieChart(agg, formatY) {
    let slices = agg.xs.map(x => [x, summarize(agg.rowValues(x), agg.combine) || 0]).filter(s => s[1] > 0);
    slices.sort((a, b) => b[1] - a[1]);
    if (slices.length > MAX_SERIES) {
      const rest = slices.slice(MAX_SERIES - 1).reduce((sum, s) => sum + s[1], 0);
      slices = slices.slice(0, MAX_SERIES - 1).concat([["Other", rest]]);
    }
    const total = slices.reduce((sum, s) => sum + s[1], 0);
    if (!total) return el("div", "aiplugin-empty", "Nothing to chart: the values are empty or not positive.");
    const R = 110, r = 62, C = 130;
    const chart = svg("svg", { viewBox: "0 0 260 260", class: "aiplugin-chart", style: "max-width:300px;margin:auto" });
    let angle = -Math.PI / 2;
    slices.forEach(function (slice, i) {
      const sweep = (slice[1] / total) * Math.PI * 2;
      const end = angle + Math.min(sweep, Math.PI * 2 - 1e-4);
      const large = end - angle > Math.PI ? 1 : 0;
      const p = (rad, a) => `${C + rad * Math.cos(a)},${C + rad * Math.sin(a)}`;
      const path = svg("path", { d: `M${p(R, angle)}A${R},${R} 0 ${large} 1 ${p(R, end)}L${p(r, end)}A${r},${r} 0 ${large} 0 ${p(r, angle)}Z`, fill: PALETTE[i % PALETTE.length] });
      path.append(svg("title", {}, `${slice[0]}: ${formatY(slice[1])} (${Math.round(slice[1] / total * 100)}%)`));
      chart.append(path);
      angle += sweep;
    });
    chart.append(svg("text", { x: C, y: C + 4, "text-anchor": "middle" }, compactFormat.format(total)));
    const box = el("div");
    box.append(chart, legend(slices.map(s => `${s[0]} — ${Math.round(s[1] / total * 100)}%`)));
    return box;
  }

  function downloadCsv(fields, rows, name) {
    const cell = value => {
      const text = blank(value) ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);
      return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    };
    const lines = [fields.map(f => cell(f.label || f.key)).join(",")]
      .concat(rows.map(row => fields.map(f => cell(row[f.key])).join(",")));
    const url = URL.createObjectURL(new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }));
    const link = el("a");
    link.href = url;
    link.download = (name || "report").replace(/[^\w\- ]+/g, "").trim().slice(0, 60).replace(/\s+/g, "-").toLowerCase() + ".csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function control(label, options, value) {
    const wrap = el("label", "aiplugin-control");
    const caption = el("span", "", label);
    const select = el("select");
    options.forEach(function (option) {
      const item = el("option", "", option[1]);
      item.value = option[0];
      select.append(item);
    });
    select.value = value;
    wrap.append(caption, select);
    return { wrap: wrap, select: select, caption: caption };
  }

  /**
   * Render a search result as an interactive report: Table (search, sort, totals row), Chart (bar, line,
   * pie) and Compare (pivot of rows x columns with totals), plus CSV download.
   * options.onFeedback(searchId, helpful) -> Promise enables the 👍/👎 row; options.feedback=false hides it.
   */
  function renderResult(data, options) {
    options = options || {};
    const fields = fieldsOf(data);
    const rows = (Array.isArray(data.rows) ? data.rows : []).map(row => row && typeof row === "object" ? row : { value: row });
    const root = el("div", "aiplugin-result");
    root.append(el("p", "aiplugin-summary", data.answer || "Results"));
    const meta = el("div", "aiplugin-meta");
    if (data.sources && data.sources.length) meta.append(el("span", "", "Source: " + data.sources.join(", ")));
    const total = data.row_count != null ? data.row_count : rows.length;
    meta.append(el("span", "", total + " row" + (total === 1 ? "" : "s")));
    if (data.duration_ms) meta.append(el("span", "", (data.duration_ms / 1000).toFixed(1) + " s"));
    if (data.planner === "reused") meta.append(el("span", "", "Answered from a previous search"));
    root.append(meta);
    if (!rows.length) {
      root.append(el("div", "aiplugin-empty", "No matching rows."));
      if (data.search_id && options.feedback !== false && options.onFeedback) root.append(renderFeedback(data.search_id, options.onFeedback));
      return root;
    }

    const byKey = key => fields.find(f => f.key.toLowerCase() === String(key || "").toLowerCase());
    const measures = fields.filter(isMeasure);
    const dimensions = fields.filter(f => !isMeasure(f));
    const hint = data.chart || {};
    const state = {
      view: options.view || (hint.x ? "chart" : "table"),
      query: "", searchIn: "", sortKey: "", sortDir: 0, how: "sum",
      chartType: hint.type === "line" ? "line" : "bar",
      x: (byKey(hint.x) || dimensions[0] || fields[0]).key,
      y: ((byKey(hint.y) || measures[0]) || { key: "" }).key,
      series: (byKey(hint.series) || { key: "" }).key
    };

    // Toolbar: view tabs and CSV
    const toolbar = el("div", "aiplugin-toolbar");
    const tabs = el("div", "aiplugin-tabs");
    tabs.setAttribute("role", "group");
    const tabButtons = [["table", "Table"], ["chart", "Chart"], ["pivot", "Compare"]].map(function (tab) {
      const button = el("button", "", tab[1]);
      button.type = "button";
      button.dataset.view = tab[0];
      button.addEventListener("click", function () { state.view = tab[0]; update(); });
      tabs.append(button);
      return button;
    });
    const csv = el("button", "aiplugin-button", "⬇ CSV");
    csv.type = "button";
    csv.title = "Download the rows shown as a CSV file";
    csv.addEventListener("click", () => downloadCsv(fields, visibleRows(), data.answer));
    toolbar.append(tabs, csv);

    // Controls: search everywhere; the rest per view
    const controls = el("div", "aiplugin-controls");
    const search = el("input", "aiplugin-search");
    search.type = "search";
    search.placeholder = "Search rows…";
    search.setAttribute("aria-label", "Search rows");
    search.addEventListener("input", function () { state.query = search.value; update(); });
    const searchIn = control("in", [["", "All columns"]].concat(fields.map(f => [f.key, f.label || f.key])), "");
    const how = control("Summary", SUMMARIES, state.how);
    const chartType = control("Chart", [["bar", "Bar"], ["line", "Line"], ["pie", "Pie"]], state.chartType);
    const xControl = control("X axis", fields.map(f => [f.key, f.label || f.key]), state.x);
    const yControl = control("Value", measures.map(f => [f.key, f.label || f.key]).concat([["", "Row count"]]), state.y);
    const seriesControl = control("Compare by", [["", "None"]].concat(dimensions.map(f => [f.key, f.label || f.key])), state.series);
    searchIn.select.addEventListener("change", () => { state.searchIn = searchIn.select.value; update(); });
    how.select.addEventListener("change", () => { state.how = how.select.value; update(); });
    chartType.select.addEventListener("change", () => { state.chartType = chartType.select.value; update(); });
    xControl.select.addEventListener("change", () => { state.x = xControl.select.value; if (state.series === state.x) state.series = ""; update(); });
    yControl.select.addEventListener("change", () => { state.y = yControl.select.value; update(); });
    seriesControl.select.addEventListener("change", () => { state.series = seriesControl.select.value === state.x ? "" : seriesControl.select.value; update(); });
    controls.append(search, searchIn.wrap, how.wrap, chartType.wrap, xControl.wrap, yControl.wrap, seriesControl.wrap);
    const visibleIn = { table: [searchIn.wrap, how.wrap], chart: [how.wrap, chartType.wrap, xControl.wrap, yControl.wrap, seriesControl.wrap], pivot: [how.wrap, xControl.wrap, yControl.wrap, seriesControl.wrap] };
    const view = el("div");
    root.append(toolbar, controls, view);
    if (data.search_id && options.feedback !== false && options.onFeedback) root.append(renderFeedback(data.search_id, options.onFeedback));

    function visibleRows() {
      const query = state.query.trim().toLowerCase();
      let list = rows;
      if (query) {
        const within = state.searchIn ? fields.filter(f => f.key === state.searchIn) : fields;
        list = list.filter(row => within.some(f => !blank(row[f.key]) &&
          (formatValue(row[f.key], f).toLowerCase().indexOf(query) >= 0 || String(row[f.key]).toLowerCase().indexOf(query) >= 0)));
      }
      if (state.sortKey && state.sortDir) {
        const field = byKey(state.sortKey);
        list = list.slice().sort(function (a, b) {
          const left = a[field.key], right = b[field.key];
          if (blank(left) || blank(right)) return Number(blank(left)) - Number(blank(right)); // blanks last both ways
          return state.sortDir * compareValues(left, right, field);
        });
      }
      return list;
    }

    function formatMeasure(value) {
      const field = byKey(state.y);
      if (value === null || value === undefined) return "—";
      return field && state.how !== "count" ? formatValue(value, field) : numberFormat.format(value);
    }

    function tableView(list) {
      const box = el("div");
      const wrap = el("div", "aiplugin-table-wrap");
      const table = el("table", "aiplugin-table");
      const headRow = el("tr");
      fields.forEach(function (field) {
        const th = el("th", isMeasure(field) ? "aiplugin-num" : "");
        const sortButton = el("button", "", field.label || field.key);
        sortButton.type = "button";
        const active = state.sortKey === field.key && state.sortDir;
        if (active) sortButton.append(el("span", "", state.sortDir > 0 ? "▲" : "▼"));
        th.setAttribute("aria-sort", active ? (state.sortDir > 0 ? "ascending" : "descending") : "none");
        sortButton.title = "Sort by " + (field.label || field.key);
        sortButton.addEventListener("click", function () {
          // ascending -> descending -> unsorted
          if (state.sortKey !== field.key) { state.sortKey = field.key; state.sortDir = 1; }
          else state.sortDir = state.sortDir === 1 ? -1 : state.sortDir === -1 ? 0 : 1;
          update();
        });
        th.append(sortButton);
        headRow.append(th);
      });
      const thead = el("thead");
      thead.append(headRow);
      const tbody = el("tbody");
      list.forEach(function (row) {
        const tr = el("tr");
        fields.forEach(function (field) {
          const td = el("td", isMeasure(field) ? "aiplugin-num" : "", formatValue(row[field.key], field));
          td.title = td.textContent;
          tr.append(td);
        });
        tbody.append(tr);
      });
      table.append(thead, tbody);
      if (measures.length && list.length) {
        const foot = el("tfoot");
        const tr = el("tr");
        const label = SUMMARIES.find(s => s[0] === state.how)[1];
        fields.forEach(function (field, i) {
          if (isMeasure(field)) {
            const value = summarize(list.map(row => row[field.key]), state.how);
            tr.append(el("td", "aiplugin-num", value === null ? "—" : state.how === "count" ? numberFormat.format(value) : formatValue(value, field)));
          } else {
            tr.append(el("td", "", i === 0 ? label : ""));
          }
        });
        if (isMeasure(fields[0])) tr.firstChild.title = label;
        foot.append(tr);
        table.append(foot);
      }
      wrap.append(table);
      box.append(wrap, el("div", "aiplugin-count", list.length === rows.length ? `${rows.length} rows` : `Showing ${list.length} of ${rows.length} rows`));
      return box;
    }

    function chartView(list) {
      const xField = byKey(state.x) || fields[0];
      const agg = aggregate(list, xField, state.chartType === "pie" ? null : byKey(state.series), byKey(state.y), state.how);
      if (!agg.xs.length) return el("div", "aiplugin-empty", "No rows to chart.");
      const yName = (byKey(state.y) || { label: "Row count" }).label;
      return state.chartType === "pie" ? pieChart(agg, formatMeasure) : xyChart(agg, state.chartType, yName, formatMeasure);
    }

    function pivotView(list) {
      const xField = byKey(state.x) || fields[0];
      const seriesField = byKey(state.series);
      const agg = aggregate(list, xField, seriesField, byKey(state.y), state.how);
      const combine = values => summarize(values, agg.combine);
      const wrap = el("div", "aiplugin-table-wrap");
      const table = el("table", "aiplugin-table");
      const head = el("tr");
      head.append(el("th", "", xField.label || xField.key));
      const columns = seriesField ? agg.series : [""];
      columns.forEach(s => head.append(el("th", "aiplugin-num", s || (byKey(state.y) || { label: "Row count" }).label)));
      if (seriesField) head.append(el("th", "aiplugin-num aiplugin-total", "Total"));
      const thead = el("thead");
      thead.append(head);
      const tbody = el("tbody");
      agg.xs.forEach(function (x) {
        const tr = el("tr");
        tr.append(el("td", "", x));
        columns.forEach(s => tr.append(el("td", "aiplugin-num", formatMeasure(agg.value(x, s)))));
        if (seriesField) tr.append(el("td", "aiplugin-num aiplugin-total", formatMeasure(combine(agg.rowValues(x)))));
        tbody.append(tr);
      });
      const foot = el("tfoot");
      const totalRow = el("tr");
      totalRow.append(el("td", "", "Total (" + SUMMARIES.find(s => s[0] === agg.combine)[1].toLowerCase() + ")"));
      columns.forEach(s => totalRow.append(el("td", "aiplugin-num", formatMeasure(combine(agg.columnValues(s))))));
      if (seriesField) totalRow.append(el("td", "aiplugin-num", formatMeasure(combine(agg.allValues()))));
      foot.append(totalRow);
      table.append(thead, tbody, foot);
      wrap.append(table);
      return wrap;
    }

    function update() {
      tabButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === state.view)));
      [searchIn.wrap, how.wrap, chartType.wrap, xControl.wrap, yControl.wrap, seriesControl.wrap].forEach(function (wrap) {
        wrap.style.display = visibleIn[state.view].indexOf(wrap) >= 0 ? "" : "none";
      });
      xControl.caption.textContent = state.view === "pivot" ? "Rows" : "X axis";
      seriesControl.caption.textContent = state.view === "pivot" ? "Columns" : "Compare by";
      seriesControl.wrap.style.display = state.view === "chart" && state.chartType === "pie" ? "none" : seriesControl.wrap.style.display;
      how.caption.textContent = state.view === "table" ? "Totals" : "Combine";
      xControl.select.value = state.x;
      yControl.select.value = state.y;
      seriesControl.select.value = state.series;
      const list = visibleRows();
      view.replaceChildren(state.view === "chart" ? chartView(list) : state.view === "pivot" ? pivotView(list) : tableView(list));
    }
    update();
    return root;
  }

  function renderFeedback(searchId, onFeedback) {
    const row = el("div", "aiplugin-feedback");
    const label = el("span", "", "Was this helpful?");
    const yes = el("button", "", "👍 Yes");
    const no = el("button", "", "👎 No");
    yes.type = no.type = "button";
    function send(helpful) {
      yes.disabled = no.disabled = true;
      Promise.resolve(onFeedback(searchId, helpful)).then(function () {
        label.textContent = helpful ? "Thanks! This answer will be reused." : "Thanks. This answer won't be reused.";
      }, function () {
        label.textContent = "Could not save feedback.";
        yes.disabled = no.disabled = false;
      });
    }
    yes.addEventListener("click", function () { send(true); });
    no.addEventListener("click", function () { send(false); });
    row.append(label, yes, no);
    return row;
  }

  // Renderer-only mode (e.g. an admin dashboard): AiPlugin.render without the floating assistant.
  if (script.dataset.mode === "renderer") {
    window.AiPlugin = Object.assign(window.AiPlugin || {}, {
      version: VERSION,
      render: function (data, element, options) {
        const node = renderResult(data, options);
        if (element) element.replaceChildren(node);
        return node;
      }
    });
    return;
  }
  if (!workspace) return;

  // ---------- floating panel ----------
  // The name users see on the page; data-label="..." renames it per app.
  const assistantName = (script.dataset.label || "Ask AI").trim() || "Ask AI";
  const panel = el("div", "aiplugin-panel");
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", assistantName);
  const head = el("div", "aiplugin-head");
  const headText = el("div");
  headText.append(el("div", "aiplugin-title", assistantName), el("div", "aiplugin-sub", "Ask about your data or open any page"));
  const closeButton = el("button", "aiplugin-close", "×");
  closeButton.type = "button";
  closeButton.setAttribute("aria-label", "Close assistant");
  head.append(headText, closeButton);
  const body = el("div", "aiplugin-body");
  const askRow = el("div", "aiplugin-ask");
  const input = el("input");
  input.setAttribute("aria-label", "Ask a question");
  input.placeholder = "Ask about your data, or say “open loan request page”";
  const button = el("button", "", "Ask");
  button.type = "button";
  askRow.append(input, button);
  const status = el("div", "aiplugin-status");
  status.setAttribute("role", "status");
  const output = el("div");
  body.append(askRow, status, output);
  panel.append(head, body);

  const launcher = el("button", "aiplugin-launcher", assistantName);
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Open " + assistantName);
  if (mount) { mount.replaceChildren(); mount.appendChild(launcher); } else { document.body.appendChild(launcher); }
  document.body.appendChild(panel);

  function open() { panel.classList.add("aiplugin-open"); input.focus(); }
  function close() { panel.classList.remove("aiplugin-open"); }
  launcher.addEventListener("click", function () { panel.classList.contains("aiplugin-open") ? close() : open(); });
  closeButton.addEventListener("click", close);

  // ---------- identity and API calls ----------
  let cachedToken = null;

  async function getToken(forceNew) {
    if (cachedToken && !forceNew && cachedToken.expires > Date.now()) return cachedToken.value;
    // Same-origin host route checks the signed-in session and issues a short-lived AiPlugin token.
    const tokenUrl = script.dataset.tokenUrl || "/api/aiplugin/token";
    let localDemo = script.dataset.demo === "true";
    let tokenResponse;
    const demoRequest = () => fetch(api + "/api/tokens", {
      method: "POST", credentials: "omit", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: workspace, user_id: userId, roles })
    });
    if (localDemo) {
      tokenResponse = await demoRequest();
    } else {
      tokenResponse = await fetch(tokenUrl, {
        method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace })
      });
      // Smooth local testing with the older embed snippet: if the host app has no token route,
      // fall back to AiPlugin's demo issuer. Production snippets should use the real host route.
      if (tokenResponse.status === 404 && new URL(api, window.location.href).hostname === "localhost") {
        localDemo = true;
        tokenResponse = await demoRequest();
      }
    }
    if (!tokenResponse.ok) throw new Error(localDemo ? "Could not issue a local demo token." : "Your app token route was not found or could not verify this session. Add the route shown in the integration guide, or enable demo=true for local testing.");
    const tokenData = await tokenResponse.json();
    if (!tokenData.access_token) throw new Error("The token route did not return access_token.");
    // Refresh a minute early; tokens are short-lived (10 minutes by default).
    cachedToken = { value: tokenData.access_token, expires: Date.now() + Math.max(60, (tokenData.expires_in || 600) - 60) * 1000 };
    return cachedToken.value;
  }

  async function authorizedFetch(path, payload) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const token = await getToken(attempt > 0);
      const response = await fetch(api + path, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify(payload)
      });
      if (response.status === 401 && attempt === 0) continue; // expired token: get a new one once
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Search failed.");
      return data;
    }
  }

  function sendFeedback(searchId, helpful) {
    return authorizedFetch("/api/search/" + encodeURIComponent(searchId) + "/feedback", { workspace_id: workspace, helpful: !!helpful });
  }

  function emit(name, detail) {
    document.dispatchEvent(new CustomEvent(name, { detail }));
  }

  function resultsTarget() {
    return script.dataset.resultsTarget ? document.querySelector(script.dataset.resultsTarget) : null;
  }

  // ---------- page context: teaches the assistant the host app's menu for "open … page" ----------
  const extraPages = [];
  const menuSelector = 'nav, [role="navigation"], [role="menu"], [role="menubar"], [role="tree"], aside, header, [class*="menu"], [class*="sidebar"], [class*="nav"]';
  const unsafeLink = /log\s*-?\s*out|sign\s*-?\s*out|log\s*off|delete|remove|destroy/i;

  /** Same-origin path for a link (keeps "#/route" for hash routers), or null for other sites. */
  function appPath(href) {
    try {
      const url = new URL(href, window.location.href);
      if (url.origin !== window.location.origin) return null;
      return url.pathname + url.search + (url.hash.indexOf("#/") === 0 ? url.hash : "");
    } catch (_) { return null; }
  }

  /** Visible wording of a link. Text pieces are joined with spaces: menus often split a label into
   *  several elements, e.g. <span>Fabric R&D</span><span>Production</span>. */
  function linkText(a) {
    const aria = a.getAttribute("aria-label");
    if (aria && aria.trim()) return aria.trim();
    const parts = [];
    const walker = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const text = walker.currentNode.nodeValue.trim();
      if (text) parts.push(text);
    }
    return parts.join(" ") || a.getAttribute("title") || "";
  }

  function collectLinks() {
    const seen = new Map();
    function add(label, href) {
      label = String(label || "").replace(/\s+/g, " ").trim().slice(0, 160);
      const path = href ? appPath(href) : null;
      if (!label || !path || seen.has(path) || seen.size >= 400 || unsafeLink.test(label + " " + path)) return;
      seen.set(path, { label: label, href: path });
    }
    extraPages.forEach(page => add(page.label, page.url || page.href || page.path));
    let anchors = [];
    document.querySelectorAll(menuSelector).forEach(function (node) {
      if (!panel.contains(node)) node.querySelectorAll("a[href]").forEach(a => anchors.push(a));
    });
    if (anchors.length < 3) anchors = Array.from(document.querySelectorAll("a[href]")); // no recognisable menu
    anchors.forEach(function (a) {
      const raw = a.getAttribute("href") || "";
      if (panel.contains(a) || !raw || raw === "#" || /^(javascript|mailto|tel):/i.test(raw) || a.hasAttribute("download")) return;
      add(linkText(a), raw);
    });
    return Array.from(seen.values());
  }

  function pageContext() {
    return { path: appPath(window.location.href) || "/", title: (document.title || "").slice(0, 200), links: collectLinks() };
  }

  /** A link already on the page that points at `path` (menus included, even collapsed ones). */
  function findLink(path, label) {
    const wanted = String(label || "").trim().toLowerCase();
    let fallback = null;
    const anchors = document.querySelectorAll("a[href]");
    for (let i = 0; i < anchors.length; i++) {
      const a = anchors[i];
      if (panel.contains(a) || a.hasAttribute("download") || (a.target && a.target !== "_self")) continue;
      if (appPath(a.getAttribute("href")) !== path) continue;
      const text = linkText(a).replace(/\s+/g, " ").trim().toLowerCase();
      if (wanted && text === wanted) return a;
      fallback = fallback || a;
    }
    return fallback;
  }

  /**
   * Change the route the way single-page apps do (no reload) and let the app's router render it.
   * If nothing on the page reacts, the app is not a single-page app, so load the page normally.
   */
  function softNavigate(path) {
    const target = new URL(path, window.location.href);
    const here = window.location;
    if (target.hash.indexOf("#/") === 0 && target.pathname + target.search === here.pathname + here.search) {
      here.hash = target.hash; // hash routers listen for hashchange
      return;
    }
    let reacted = false;
    const observer = new MutationObserver(function (records) {
      if (records.some(r => !panel.contains(r.target) && !launcher.contains(r.target))) reacted = true;
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    window.history.pushState({}, "", path);
    // React Router, Vue Router and Angular re-read the URL on popstate.
    window.dispatchEvent(new PopStateEvent("popstate", { state: {} }));
    setTimeout(function () {
      observer.disconnect();
      if (!reacted) window.location.assign(path);
    }, 600);
  }

  /**
   * Open a page of the host app like a menu click, without reloading the window when the app is a
   * single-page app. Order: a cancelable "aiplugin:navigate" event (call preventDefault() to route
   * yourself), AiPluginConfig.navigate(url), clicking the app's own link, then an in-place route change.
   * data-navigation="reload" forces a normal page load instead.
   */
  function navigateTo(url, label) {
    const path = appPath(url);
    if (!path) return false;
    const proceed = document.dispatchEvent(new CustomEvent("aiplugin:navigate", { detail: { url: path, label: label }, cancelable: true }));
    if (!proceed) return true;
    const custom = window.AiPluginConfig && window.AiPluginConfig.navigate;
    if (typeof custom === "function") { custom(path, label); return true; }
    if (script.dataset.navigation === "reload") { window.location.assign(path); return true; }
    const link = findLink(path, label);
    if (link) { link.click(); return true; } // exactly what a user's click does; the router intercepts it
    softNavigate(path);
    return true;
  }

  function renderSuggestions(items, heading) {
    const box = el("div", "aiplugin-suggestions");
    if (!items || !items.length) return box;
    if (heading) box.append(el("div", "aiplugin-meta", heading));
    items.forEach(function (item) {
      const chip = el("button", "aiplugin-chip", item.label);
      chip.type = "button";
      chip.title = item.url;
      chip.addEventListener("click", function () { navigateTo(item.url, item.label); });
      box.append(chip);
    });
    return box;
  }

  /**
   * Run a search and render it. Results go into the element named by data-results-target when present
   * (so they appear inside the host page), otherwise into the floating panel.
   * Options: { render: false } to only return the data (and fire events) without drawing anything.
   */
  async function search(question, options) {
    options = options || {};
    question = String(question || "").trim();
    if (!question) throw new Error("Enter a question.");
    const target = resultsTarget();
    const draw = options.render !== false;
    button.disabled = true;
    status.className = "aiplugin-status";
    output.replaceChildren();
    const started = Date.now();
    status.textContent = "Thinking…";
    const timer = setInterval(function () {
      status.textContent = "Thinking… " + Math.round((Date.now() - started) / 1000) + " s (local AI can take up to a minute)";
    }, 1000);
    emit("aiplugin:loading", { question });
    try {
      const data = await authorizedFetch("/api/search", { workspace_id: workspace, question, page: pageContext() });
      status.textContent = "";
      if (data.action === "navigate" && data.navigation) {
        status.textContent = data.answer || "Opening…";
        output.replaceChildren(renderSuggestions(data.suggestions, data.suggestions && data.suggestions.length ? "Other matches:" : ""));
        emit("aiplugin:result", { question, result: data });
        navigateTo(data.navigation.url, data.navigation.label);
        return data;
      }
      if (data.action === "message") {
        output.replaceChildren(el("p", "aiplugin-summary", data.answer || ""), renderSuggestions(data.suggestions));
        emit("aiplugin:result", { question, result: data });
        return data;
      }
      if (draw) {
        if (target) {
          target.replaceChildren(renderResult(data, { onFeedback: sendFeedback }));
          output.replaceChildren(el("p", "aiplugin-summary", data.answer || "Results"),
            el("div", "aiplugin-meta", "Results are shown on the page."));
        } else {
          output.replaceChildren(renderResult(data, { onFeedback: sendFeedback }));
        }
      }
      emit("aiplugin:result", { question, result: data });
      return data;
    } catch (error) {
      status.className = "aiplugin-status aiplugin-error";
      status.textContent = error.message || "Could not connect to " + assistantName + ".";
      emit("aiplugin:error", { question, message: status.textContent });
      throw error;
    } finally {
      clearInterval(timer);
      button.disabled = false;
    }
  }

  function askFromInput() { search(input.value).catch(function () { /* shown in the status line */ }); }
  button.addEventListener("click", askFromInput);
  input.addEventListener("keydown", event => { if (event.key === "Enter") askFromInput(); });

  // Public API for host applications: run searches from their own UI and render results anywhere.
  window.AiPlugin = {
    version: VERSION,
    search: search,
    navigate: navigateTo,
    /** For menus built from buttons rather than links: AiPlugin.registerPages([{ label, url }]). */
    registerPages: function (pages) {
      (Array.isArray(pages) ? pages : []).forEach(function (page) {
        if (page && page.label && (page.url || page.href || page.path)) extraPages.push(page);
      });
    },
    render: function (data, element, options) {
      const node = renderResult(data, Object.assign({ onFeedback: sendFeedback }, options));
      if (element) element.replaceChildren(node);
      return node;
    },
    feedback: sendFeedback,
    open: open,
    close: close
  };
  emit("aiplugin:ready", { version: window.AiPlugin.version });

  // Optional request monitoring. Collect route/status/timing only; never inspect auth headers or bodies.
  if (script.dataset.monitor === "true") {
    const originalFetch = window.fetch;
    const safeMethods = new Set(["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]);
    function routeOf(url) {
      try { const parsed = new URL(url, window.location.href); return parsed.origin === window.location.origin ? parsed.pathname : parsed.host + parsed.pathname; }
      catch (_) { return "unknown"; }
    }
    function send(event) {
      if (Math.random() > sampleRate) return;
      const payload = JSON.stringify({ workspace_id: workspace, events: [Object.assign({ occurred_at: new Date().toISOString(), page: window.location.pathname }, event)] });
      if (navigator.sendBeacon) navigator.sendBeacon(telemetryUrl, new Blob([payload], { type: "application/json" }));
      else originalFetch.call(window, telemetryUrl, { method: "POST", mode: "cors", keepalive: true, headers: { "Content-Type": "application/json" }, body: payload }).catch(function () {});
    }
    window.fetch = function (input, init) {
      const url = typeof input === "string" ? input : input.url;
      const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
      const started = performance.now();
      return originalFetch.apply(this, arguments).then(function (response) {
        if (safeMethods.has(method) && routeOf(url) !== routeOf(telemetryUrl)) send({ type: "api_request", method, route: routeOf(url), status: response.status, duration_ms: Math.round(performance.now() - started) });
        return response;
      }, function (error) {
        if (safeMethods.has(method) && routeOf(url) !== routeOf(telemetryUrl)) send({ type: "api_request", method, route: routeOf(url), status: 0, failed: true, duration_ms: Math.round(performance.now() - started) });
        throw error;
      });
    };
    const xhrOpen = XMLHttpRequest.prototype.open;
    const xhrSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__aipluginRequest = { method: String(method || "GET").toUpperCase(), url: url };
      return xhrOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
      const request = this.__aipluginRequest;
      const started = performance.now();
      if (request) this.addEventListener("loadend", function () {
        if (safeMethods.has(request.method) && routeOf(request.url) !== routeOf(telemetryUrl)) {
          send({ type: "api_request", method: request.method, route: routeOf(request.url), status: this.status || 0,
            failed: this.status === 0, duration_ms: Math.round(performance.now() - started) });
        }
      }, { once: true });
      return xhrSend.apply(this, arguments);
    };
    window.AiPluginMonitor = {
      track: function (eventName) { send({ type: "custom", event: String(eventName).slice(0, 80) }); },
      identify: function () { /* User identity must only come from the host server's signed token. */ },
      version: "0.1.0"
    };
  }
})();
