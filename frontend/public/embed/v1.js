(function () {
  "use strict";
  const VERSION = "1.7.1";
  const script = document.currentScript;
  if (!script) return;
  // Without data-api, the API is the server this script was loaded from (the all-in-one Docker image).
  const api = (script.dataset.api || new URL(script.src, location.href).origin).replace(/\/+$/, "");
  const workspace = script.dataset.workspace;
  const userId = script.dataset.user || "local-test-user";
  const roles = (script.dataset.roles || "admin").split(",").map(value => value.trim()).filter(Boolean);
  const telemetryUrl = script.dataset.telemetryUrl || (api + "/api/telemetry/events");
  const sampleRate = Number(script.dataset.sampleRate || "1");
  // data-learn="true": learn the app's reports from real use (see "learning the app's reports" below).
  const learnReports = script.dataset.learn === "true";
  // Other HTTPS API hosts whose report calls are learned and run again (default: this site only).
  const learnOrigins = (script.dataset.learnOrigins || "").split(",").map(value => value.trim().toLowerCase()).filter(Boolean);
  let replayDepth = 0; // > 0 while the assistant itself runs a learned report, so it is not learned again
  let listCounter = 0; // ids for the searchable lists of long report options

  // ---------- styles (class-prefixed so host CSS and ours do not collide) ----------
  if (!document.getElementById("aiplugin-styles")) {
    const style = document.createElement("style");
    style.id = "aiplugin-styles";
    style.textContent = [
      ".aiplugin-panel{position:fixed;right:22px;bottom:86px;z-index:2147483000;width:min(760px,calc(100vw - 28px));max-height:min(760px,calc(100vh - 115px));display:none;flex-direction:column;font:14px/1.4 system-ui,sans-serif;color:#26342a;border:1px solid #dfe8df;border-radius:16px;background:#fff;box-shadow:0 18px 60px #17301f30;overflow:hidden;box-sizing:border-box}",
      ".aiplugin-panel.aiplugin-open{display:flex}",
      ".aiplugin-panel.aiplugin-wide{width:min(1180px,calc(100vw - 28px));max-height:calc(100vh - 100px)}",
      ".aiplugin-head{padding:13px 15px;background:#f4f8f4;border-bottom:1px solid #e9eee9;display:flex;justify-content:space-between;align-items:center;gap:8px}",
      ".aiplugin-title{font-weight:700}.aiplugin-sub{font-size:11px;color:#728075;margin-top:3px}",
      ".aiplugin-head-actions{display:flex;gap:2px;align-items:center}",
      ".aiplugin-close{border:0;background:transparent;font-size:20px;line-height:1;color:#718076;cursor:pointer;padding:4px 7px;border-radius:6px}",
      ".aiplugin-close:hover,.aiplugin-close:focus-visible{background:#e6eee7;color:#26342a}",
      ".aiplugin-body{padding:14px;overflow:auto;min-height:0}",
      ".aiplugin-ask{display:flex;gap:8px}",
      ".aiplugin-ask input{flex:1;min-width:0;padding:10px;border:1px solid #dce5dd;border-radius:8px;font:inherit;color:inherit}",
      ".aiplugin-ask input:focus{outline:2px solid #26735455;border-color:#267354}",
      ".aiplugin-ask button{padding:0 14px;border:0;border-radius:8px;background:#267354;color:#fff;cursor:pointer;font:inherit}",
      ".aiplugin-ask button:disabled{opacity:.6;cursor:wait}",
      ".aiplugin-ask button.aiplugin-cancel{background:#fff;color:#26342a;border:1px solid #dce5dd}",
      ".aiplugin-status{margin:8px 0;color:#6e786e;font-size:12px;min-height:16px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}",
      ".aiplugin-status.aiplugin-error{color:#a33a2b}",
      ".aiplugin-spinner{width:12px;height:12px;border:2px solid #cfe0d4;border-top-color:#267354;border-radius:50%;animation:aiplugin-spin .8s linear infinite;flex:none}",
      "@keyframes aiplugin-spin{to{transform:rotate(360deg)}}",
      "@media (prefers-reduced-motion:reduce){.aiplugin-spinner{animation:none}}",
      ".aiplugin-launcher{position:fixed;right:22px;bottom:22px;z-index:2147483001;border:0;border-radius:999px;background:#267354;color:#fff;padding:13px 18px;font:600 14px system-ui,sans-serif;box-shadow:0 8px 25px #17301f35;cursor:pointer}",
      ".aiplugin-welcome{color:#4d5a50;font-size:13px;margin:4px 0 0}.aiplugin-welcome p{margin:0 0 6px}",
      ".aiplugin-result{font:13px/1.45 system-ui,sans-serif;color:#26342a;text-align:left}",
      ".aiplugin-summary{margin:0 0 4px;font-weight:600;font-size:14px}",
      ".aiplugin-meta{display:flex;flex-wrap:wrap;gap:4px 12px;color:#6e786e;font-size:12px;margin:0 0 10px}",
      ".aiplugin-notice{display:flex;gap:8px;align-items:flex-start;padding:8px 10px;margin:0 0 8px;border:1px solid #f1d58f;background:#fff9e8;border-radius:8px;font-size:12px;color:#4a3b06}",
      ".aiplugin-notice-icon{flex:none;width:16px;height:16px;border-radius:50%;background:#fbb315;color:#0b0b0b;font-weight:700;font-size:11px;display:inline-flex;align-items:center;justify-content:center}",
      ".aiplugin-term{font-size:12px;color:#4d5a50;margin:0 0 6px;padding:6px 10px;border-left:3px solid #257de0;background:#f3f7fd;border-radius:0 6px 6px 0}",
      ".aiplugin-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin:0 0 8px}",
      ".aiplugin-tabs{display:inline-flex;flex-wrap:wrap;border:1px solid #dce5dd;border-radius:8px;overflow:hidden}",
      ".aiplugin-tabs button{border:0;border-right:1px solid #dce5dd;background:#fff;padding:5px 12px;font:inherit;font-size:12px;color:#26342a;cursor:pointer}",
      ".aiplugin-tabs button:last-child{border-right:0}",
      ".aiplugin-tabs button[aria-pressed=\"true\"]{background:#267354;color:#fff}",
      ".aiplugin-exports{display:inline-flex;gap:6px;flex-wrap:wrap}",
      ".aiplugin-controls{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin:0 0 8px;font-size:12px}",
      ".aiplugin-control{display:inline-flex;align-items:center;gap:5px;color:#6e786e;margin:0}",
      ".aiplugin-control select,.aiplugin-search{font:inherit;font-size:12px;padding:4px 6px;border:1px solid #dce5dd;border-radius:6px;background:#fff;color:#26342a;max-width:180px;height:auto}",
      ".aiplugin-search{width:170px}",
      ".aiplugin-button{border:1px solid #dce5dd;background:#fff;border-radius:6px;padding:4px 10px;font:inherit;font-size:12px;cursor:pointer;color:#26342a}",
      ".aiplugin-button:hover{background:#f4f8f4}",
      ".aiplugin-table-wrap{overflow:auto;max-height:380px;border:1px solid #e4ebe4;border-radius:10px;background:#fff}",
      ".aiplugin-wide .aiplugin-table-wrap{max-height:calc(100vh - 380px)}",
      "table.aiplugin-table{border-collapse:separate;border-spacing:0;width:100%;font-size:12.5px;margin:0}",
      "table.aiplugin-table thead{position:sticky;top:0;z-index:1}",
      "table.aiplugin-table th{background:#f4f8f4;text-align:left;font-weight:600;padding:7px 10px;border-bottom:1px solid #e4ebe4;white-space:nowrap;color:#26342a}",
      "table.aiplugin-table th.aiplugin-th-group{text-align:center;border-left:1px solid #e4ebe4;border-right:1px solid #e4ebe4;background:#eef4ef}",
      "table.aiplugin-table tbody th.aiplugin-row-head{background:#fff;font-weight:500;border-bottom:1px solid #f0f3f0}",
      "table.aiplugin-table th button{all:unset;cursor:pointer;display:inline-flex;gap:4px;align-items:center}",
      "table.aiplugin-table th button:focus-visible{outline:2px solid #267354;outline-offset:2px}",
      "table.aiplugin-table td{padding:6px 10px;border-bottom:1px solid #f0f3f0;white-space:nowrap;max-width:280px;overflow:hidden;text-overflow:ellipsis;color:#26342a}",
      "table.aiplugin-table .aiplugin-num{text-align:right;font-variant-numeric:tabular-nums}",
      "table.aiplugin-table tfoot td{position:sticky;bottom:0;background:#f4f8f4;font-weight:600;border-top:1px solid #e4ebe4;border-bottom:0}",
      "table.aiplugin-table .aiplugin-total{font-weight:600;background:#f9fbf9}",
      "table.aiplugin-table tr.aiplugin-group-row td{background:#eef4ef;padding:5px 8px}",
      ".aiplugin-group-toggle{all:unset;cursor:pointer;font-weight:600;display:inline-flex;gap:2px;align-items:baseline}",
      ".aiplugin-group-toggle small{font-weight:400;color:#6e786e}",
      ".aiplugin-group-toggle:focus-visible{outline:2px solid #267354;outline-offset:2px}",
      "table.aiplugin-table tr.aiplugin-subtotal td{background:#f9fbf9;font-weight:600;color:#4d5a50}",
      "td.aiplugin-cell-critical{background:#fdf0f0}td.aiplugin-cell-warning{background:#fffaeb}td.aiplugin-cell-good{background:#f0faf1}",
      ".aiplugin-flag{display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;border-radius:3px;font-size:9px;font-weight:700;margin-right:5px;vertical-align:-2px;color:#fff;flex:none}",
      ".aiplugin-flag-critical{background:#dc3c3d}.aiplugin-flag-warning{background:#fbb315;color:#0b0b0b}.aiplugin-flag-good{background:#0aac23}",
      ".aiplugin-flags-note{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:#4d5a50;margin-top:6px}",
      ".aiplugin-flags-note span{display:inline-flex;align-items:center}",
      ".aiplugin-count{font-size:11px;color:#6e786e;margin-top:6px}",
      ".aiplugin-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px}",
      ".aiplugin-card{border:1px solid #e4ebe4;border-radius:10px;padding:10px 12px;background:#fff;display:flex;flex-direction:column;gap:2px;min-width:0}",
      ".aiplugin-card-label{font-size:12px;color:#6e786e}",
      ".aiplugin-card b{font-size:22px;line-height:1.2;font-variant-numeric:tabular-nums;color:#191919;overflow:hidden;text-overflow:ellipsis}",
      ".aiplugin-card small{font-size:11px;color:#6e786e}",
      ".aiplugin-card-flag{display:inline-flex;align-items:center;margin-top:4px}",
      ".aiplugin-card-list{margin:6px 0 0;padding-left:18px;font-size:12px;color:#4d5a50}",
      ".aiplugin-chart-box{position:relative}",
      ".aiplugin-chart{width:100%;height:auto;display:block}",
      ".aiplugin-chart text{font:11px system-ui,sans-serif;fill:#666666}",
      ".aiplugin-chart text.aiplugin-end-label,.aiplugin-chart text.aiplugin-value-label{fill:#191919}",
      ".aiplugin-chart text.aiplugin-hero{font-size:22px;font-weight:600;fill:#191919}",
      ".aiplugin-tip{position:absolute;display:none;pointer-events:none;z-index:2;background:#fff;border:1px solid #dce5dd;border-radius:8px;padding:6px 9px;font-size:12px;line-height:1.45;box-shadow:0 6px 18px #17301f22;white-space:nowrap;color:#191919}",
      ".aiplugin-legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;margin-top:6px}",
      ".aiplugin-legend span{display:inline-flex;align-items:center;gap:5px}",
      ".aiplugin-legend i{width:10px;height:10px;border-radius:2px;display:inline-block}",
      ".aiplugin-empty{padding:14px;color:#6e786e;border:1px dashed #dce5dd;border-radius:10px}",
      ".aiplugin-feedback{display:flex;gap:8px;align-items:center;margin-top:10px;font-size:12px;color:#6e786e}",
      ".aiplugin-feedback button{border:1px solid #dce5dd;background:#fff;border-radius:999px;padding:4px 10px;cursor:pointer;font:inherit;color:#26342a}",
      ".aiplugin-feedback button:disabled{opacity:.5;cursor:default}",
      ".aiplugin-suggestions{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center}",
      ".aiplugin-chip{border:1px solid #cfe0d4;background:#f4f8f4;color:#267354;border-radius:999px;padding:5px 11px;cursor:pointer;font:inherit;font-size:12px}",
      ".aiplugin-chip:hover,.aiplugin-chip:focus-visible{background:#e6f0e8}",
      ".aiplugin-chip-recent{color:#4d5a50;border-color:#dce5dd;background:#fff}",
      ".aiplugin-options{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:flex-end;padding:10px 12px;margin:0 0 10px;border:1px solid #e4ebe4;border-radius:10px;background:#f9fbf9;font-size:12px}",
      ".aiplugin-options-title{flex-basis:100%;font-weight:600;color:#26342a;margin:0}",
      ".aiplugin-option{display:flex;flex-direction:column;gap:3px;color:#4d5a50;margin:0}",
      ".aiplugin-option input,.aiplugin-option select{font:inherit;font-size:12px;padding:5px 7px;border:1px solid #dce5dd;border-radius:6px;background:#fff;color:#26342a;min-width:120px;max-width:220px;height:auto;box-sizing:border-box}",
      ".aiplugin-option input:focus,.aiplugin-option select:focus{outline:2px solid #26735455;border-color:#267354}",
      ".aiplugin-option small{color:#6e786e;font-size:11px}",
      ".aiplugin-needed input,.aiplugin-needed select{border-color:#b7791f;background:#fffaf0}",
      ".aiplugin-needed small{color:#8a5a12;font-weight:600}",
      ".aiplugin-choices{display:flex;flex-direction:column;gap:6px;margin:8px 0}",
      ".aiplugin-choice{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;border:1px solid #cfe0d4;background:#f4f8f4;color:#1f5e45;border-radius:8px;padding:8px 11px;cursor:pointer;font:inherit;font-size:13px}",
      ".aiplugin-choice small{color:#5d6b60;font-size:11px}",
      ".aiplugin-choice:hover,.aiplugin-choice:focus-visible{border-color:#267354;outline:none;background:#eaf3ec}",
      ".aiplugin-run{padding:6px 14px;border:0;border-radius:6px;background:#267354;color:#fff;cursor:pointer;font:inherit;font-size:12px}",
      ".aiplugin-run:focus-visible{outline:2px solid #26342a;outline-offset:2px}",
      ".aiplugin-call-note{font-size:12px;color:#4d5a50;padding:8px 10px;border:1px dashed #dce5dd;border-radius:8px;word-break:break-all}"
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

  // ---------- report viewer: table, summary cards, grouped report, pivot, charts; CSV/Excel/print ----------
  // Categorical slots validated for colour-vision deficiency (adjacent pairs); "Other" is always gray.
  const PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
  const OTHER_COLOR = "#8a8f98";
  // Status colours are reserved for value checks and always come with an icon and a label.
  const STATUS = {
    critical: { color: "#dc3c3d", icon: "▲", name: "Critical", rank: 3 },
    warning: { color: "#fbb315", icon: "!", name: "Warning", rank: 2 },
    good: { color: "#0aac23", icon: "✓", name: "Good", rank: 1 }
  };
  const SUMMARIES = [["sum", "Sum"], ["avg", "Average"], ["min", "Min"], ["max", "Max"], ["count", "Count"]];
  const VIEWS = [["table", "Table"], ["summary", "Summary"], ["grouped", "Grouped"], ["pivot", "Pivot"], ["chart", "Chart"]];
  const CHART_TYPES = [["bar", "Bar"], ["stacked", "Stacked bar"], ["hbar", "Horizontal bar"], ["line", "Line"], ["area", "Area"], ["pie", "Donut"]];
  const MAX_SERIES = 8;
  const MAX_BARS = 40;
  const MAX_HBARS = 25;
  const MAX_PIVOT_COLUMNS = 40;

  const isMeasure = field => field.type === "number" && !identifierKey.test(field.key);
  // Export value of a number: 12 significant digits drop float noise (297.90000000000003 -> 297.9).
  const rawNumber = value => String(Number(Number(value).toPrecision(12)));
  const colorOf = (name, index) => name === "Other" ? OTHER_COLOR : PALETTE[index % PALETTE.length];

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

  const labelOf = (value, field) => blank(value) ? "—" : (field ? formatValue(value, field) : String(value));

  /** Group rows by x (and optionally a series column) and combine the value column. */
  function aggregate(rows, xField, seriesField, yField, how) {
    const buckets = new Map();
    const seriesTotals = new Map();
    rows.forEach(function (row) {
      const x = labelOf(row[xField.key], xField);
      const s = seriesField ? labelOf(row[seriesField.key], seriesField) : "";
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
    const xs = Array.from(buckets.keys());
    if (xField.type === "date" || xField.type === "number") xs.sort((a, b) => compareValues(buckets.get(a).raw, buckets.get(b).raw, xField));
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
    names.forEach(function (name, i) { // name: { series, label }
      const item = el("span");
      const swatch = el("i");
      swatch.style.background = colorOf(name.series, i);
      item.append(swatch, document.createTextNode(name.label || "Value"));
      box.append(item);
    });
    return box;
  }

  const shorten = (text, size) => text.length > size ? text.slice(0, size - 1) + "…" : text;

  /** A bar from the baseline (square) to its data end (4px rounded). Vertical unless `horizontal`. */
  function barPath(start, base, thick, end, rounded, horizontal) {
    const length = Math.abs(end - base);
    const r = rounded ? Math.min(4, thick / 2, length) : 0;
    const dir = end < base ? -1 : 1;
    if (horizontal) { // start = y of the bar's top edge
      const a = start, b = start + thick;
      return `M${base},${a}H${end - dir * r}Q${end},${a} ${end},${a + r}V${b - r}Q${end},${b} ${end - dir * r},${b}H${base}Z`;
    }
    const a = start, b = start + thick; // start = x of the bar's left edge
    return `M${a},${base}V${end - dir * r}Q${a},${end} ${a + r},${end}H${b - r}Q${b},${end} ${b},${end - dir * r}V${base}Z`;
  }

  /** Hover layer: marks carry data-tip (lines separated by \n); line charts also move a crosshair. */
  function withTooltip(chart, cross) {
    const box = el("div", "aiplugin-chart-box");
    const tip = el("div", "aiplugin-tip");
    tip.setAttribute("aria-hidden", "true");
    box.append(chart, tip);
    function hide() {
      tip.style.display = "none";
      if (cross) cross.setAttribute("visibility", "hidden");
    }
    chart.addEventListener("pointermove", function (event) {
      const mark = event.target && event.target.closest ? event.target.closest("[data-tip]") : null;
      if (!mark) { hide(); return; }
      const lines = mark.getAttribute("data-tip").split("\n");
      tip.replaceChildren.apply(tip, lines.map((line, i) => el(i ? "div" : "b", "", line)));
      tip.style.display = "block";
      const bounds = box.getBoundingClientRect();
      let left = event.clientX - bounds.left + 14;
      if (left + tip.offsetWidth > bounds.width) left = Math.max(0, event.clientX - bounds.left - tip.offsetWidth - 14);
      tip.style.left = left + "px";
      tip.style.top = Math.max(0, event.clientY - bounds.top - tip.offsetHeight - 10) + "px";
      const x = mark.getAttribute("data-cross");
      if (cross && x !== null) { cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible"); }
    });
    chart.addEventListener("pointerleave", hide);
    return box;
  }

  function xyChart(agg, type, yLabel, formatY) {
    const stacked = type === "stacked";
    const bars = type === "bar" || stacked;
    const xs = bars ? agg.xs.slice(0, MAX_BARS) : agg.xs;
    const series = agg.series;
    const named = series.length > 1 || !!series[0];
    const endLabels = !bars && named && series.length <= 4; // direct labels at line ends
    const W = 680, H = 300, left = 58, right = endLabels ? 96 : 14, top = 14, bottom = 70;
    const plotW = W - left - right, plotH = H - top - bottom;
    const values = [0];
    xs.forEach(function (x) {
      let up = 0, down = 0;
      series.forEach(function (s) {
        const v = agg.value(x, s);
        if (v === null) return;
        if (stacked) { if (v > 0) up += v; else down += v; } else values.push(v);
      });
      if (stacked) values.push(up, down);
    });
    const scale = niceScale(Math.min.apply(null, values), Math.max.apply(null, values), 5);
    const y = v => top + plotH - ((v - scale.min) / (scale.max - scale.min)) * plotH;
    const band = plotW / Math.max(1, xs.length);
    const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "aiplugin-chart", role: "img", "aria-label": `${yLabel} by ${xs.length} groups` });
    for (let v = scale.min; v <= scale.max + scale.step / 2; v += scale.step) {
      chart.append(svg("line", { x1: left, x2: W - right, y1: y(v), y2: y(v), stroke: "#eceeec" }));
      chart.append(svg("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }, compactFormat.format(v)));
    }
    chart.append(svg("line", { x1: left, x2: W - right, y1: y(0), y2: y(0), stroke: "#b9c4bb" }));
    const every = Math.max(1, Math.ceil(xs.length / 14));
    xs.forEach(function (x, i) {
      if (i % every) return;
      const cx = left + band * (i + 0.5);
      chart.append(svg("text", { x: cx, y: H - bottom + 14, "text-anchor": "end", transform: `rotate(-35 ${cx} ${H - bottom + 14})` }, shorten(x, 16)));
    });
    const name = s => s || yLabel;
    const tipFor = x => [x].concat(series.map(s => `${name(s)}: ${formatY(agg.value(x, s))}`)).join("\n");
    let cross = null;
    if (bars) {
      const room = band * 0.8;
      const thick = stacked ? Math.min(24, room) : Math.min(24, room / series.length);
      xs.forEach(function (x, i) {
        const groupLeft = left + band * i + (band - (stacked ? thick : thick * series.length)) / 2;
        const parts = series.map((s, si) => ({ s: s, si: si, v: agg.value(x, s) })).filter(p => p.v !== null && (!stacked || p.v !== 0));
        let up = 0, down = 0;
        const lastUp = parts.filter(p => p.v > 0).pop(), lastDown = parts.filter(p => p.v < 0).pop();
        parts.forEach(function (p) {
          let from = 0, to = p.v, start = groupLeft + thick * p.si, width = thick - (series.length > 1 ? 2 : 0);
          if (stacked) {
            start = groupLeft; width = thick;
            if (p.v > 0) { from = up; up += p.v; to = up; } else { from = down; down += p.v; to = down; }
          }
          let base = y(from), end = y(to);
          if (stacked && Math.abs(end - base) > 3) base += end < base ? -1 : 1; // 2px surface gap between segments
          if (Math.abs(end - base) < 1) end = base + (to < from ? 1 : -1);
          const rounded = !stacked || p === lastUp || p === lastDown;
          chart.append(svg("path", { d: barPath(start, base, Math.max(1, width), end, rounded), fill: colorOf(p.s, p.si),
            "data-tip": stacked ? tipFor(x) : `${x}${p.s ? " · " + p.s : ""}\n${name(p.s)}: ${formatY(p.v)}` }));
        });
      });
    } else {
      cross = svg("line", { y1: top, y2: top + plotH, stroke: "#9aa39c", "stroke-dasharray": "3 3", visibility: "hidden", "pointer-events": "none" });
      chart.append(cross);
      const labels = [];
      series.forEach(function (s, si) {
        const color = colorOf(s, si);
        const points = [];
        xs.forEach(function (x, i) {
          const v = agg.value(x, s);
          if (v !== null) points.push([left + band * (i + 0.5), y(v)]);
        });
        if (!points.length) return;
        const path = points.map(p => p[0].toFixed(1) + "," + p[1].toFixed(1));
        if (type === "area") {
          chart.append(svg("path", { d: `M${points[0][0]},${y(0)}L${path.join("L")}L${points[points.length - 1][0]},${y(0)}Z`,
            fill: color, "fill-opacity": series.length > 1 ? 0.12 : 0.2, "pointer-events": "none" }));
        }
        chart.append(svg("polyline", { points: path.join(" "), fill: "none", stroke: color, "stroke-width": 2,
          "stroke-linejoin": "round", "stroke-linecap": "round", "pointer-events": "none" }));
        if (xs.length <= 60) points.forEach(p => chart.append(svg("circle", { cx: p[0], cy: p[1], r: 4, fill: color, stroke: "#fff", "stroke-width": 2, "pointer-events": "none" })));
        if (endLabels) labels.push({ y: points[points.length - 1][1], x: points[points.length - 1][0], text: shorten(s || yLabel, 13) });
      });
      // Spread end labels so they never overlap.
      labels.sort((a, b) => a.y - b.y).forEach(function (label, i) {
        if (i && label.y - labels[i - 1].y < 13) label.y = labels[i - 1].y + 13;
        chart.append(svg("text", { x: W - right + 8, y: label.y + 4, class: "aiplugin-end-label" }, label.text));
      });
      xs.forEach(function (x, i) {
        chart.append(svg("rect", { x: left + band * i, y: top, width: band, height: plotH, fill: "#000", "fill-opacity": 0,
          "data-tip": tipFor(x), "data-cross": (left + band * (i + 0.5)).toFixed(1) }));
      });
    }
    const box = el("div");
    box.append(withTooltip(chart, cross));
    if (named) box.append(legend(series.map((s, i) => ({ series: s, label: s || yLabel }))));
    if (bars && agg.xs.length > xs.length) box.append(el("div", "aiplugin-count", `Showing the first ${xs.length} of ${agg.xs.length} groups.`));
    return box;
  }

  /** Ranked horizontal bars: best for long category names. */
  function hbarChart(agg, yLabel, formatY) {
    const items = agg.xs.map(x => [x, summarize(agg.rowValues(x), agg.combine)]).filter(item => item[1] !== null);
    items.sort((a, b) => b[1] - a[1]);
    const shown = items.slice(0, MAX_HBARS);
    const rowH = 26, labelW = 160, W = 680, right = 74, top = 8, thick = 16;
    const H = top * 2 + shown.length * rowH;
    const values = shown.map(item => item[1]).concat([0]);
    const scale = niceScale(Math.min.apply(null, values), Math.max.apply(null, values), 5);
    const x = v => labelW + (v - scale.min) / (scale.max - scale.min) * (W - labelW - right);
    const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "aiplugin-chart", role: "img", "aria-label": `${yLabel}, ranked` });
    chart.append(svg("line", { x1: x(0), x2: x(0), y1: top, y2: H - top, stroke: "#b9c4bb" }));
    shown.forEach(function (item, i) {
      const rowTop = top + i * rowH, barTop = rowTop + (rowH - thick) / 2;
      chart.append(svg("text", { x: labelW - 8, y: rowTop + rowH / 2 + 4, "text-anchor": "end" }, shorten(item[0], 24)));
      let end = x(item[1]);
      if (Math.abs(end - x(0)) < 1) end = x(0) + 1;
      chart.append(svg("path", { d: barPath(barTop, x(0), thick, end, true, true), fill: PALETTE[0], "pointer-events": "none" }));
      chart.append(svg("text", { x: Math.max(end, x(0)) + 6, y: rowTop + rowH / 2 + 4, class: "aiplugin-value-label" }, formatY(item[1])));
      chart.append(svg("rect", { x: 0, y: rowTop, width: W, height: rowH, fill: "#000", "fill-opacity": 0, "data-tip": `${item[0]}\n${yLabel}: ${formatY(item[1])}` }));
    });
    const box = el("div");
    box.append(withTooltip(chart, null));
    if (items.length > shown.length) box.append(el("div", "aiplugin-count", `Showing the top ${shown.length} of ${items.length}.`));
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
    const R = 110, r = 64, C = 130;
    const chart = svg("svg", { viewBox: "0 0 260 260", class: "aiplugin-chart", style: "max-width:300px;margin:auto", role: "img", "aria-label": "Share of total" });
    let angle = -Math.PI / 2;
    slices.forEach(function (slice, i) {
      const sweep = (slice[1] / total) * Math.PI * 2;
      const end = angle + Math.min(sweep, Math.PI * 2 - 1e-4);
      const large = end - angle > Math.PI ? 1 : 0;
      const p = (rad, a) => `${C + rad * Math.cos(a)},${C + rad * Math.sin(a)}`;
      const share = Math.round(slice[1] / total * 100);
      chart.append(svg("path", { d: `M${p(R, angle)}A${R},${R} 0 ${large} 1 ${p(R, end)}L${p(r, end)}A${r},${r} 0 ${large} 0 ${p(r, angle)}Z`,
        fill: colorOf(slice[0], i), stroke: "#fff", "stroke-width": 2, "data-tip": `${slice[0]}\n${formatY(slice[1])} (${share}%)` }));
      angle += sweep;
    });
    chart.append(svg("text", { x: C, y: C + 2, "text-anchor": "middle", class: "aiplugin-hero" }, compactFormat.format(total)));
    chart.append(svg("text", { x: C, y: C + 20, "text-anchor": "middle" }, "total"));
    const box = el("div");
    box.append(withTooltip(chart, null), legend(slices.map((s, i) => ({ series: s[0], label: `${s[0]} — ${Math.round(s[1] / total * 100)}%` }))));
    return box;
  }

  // ---------- export: the table of the current view, with merged multi-level headers ----------
  /** Read a rendered table into a grid of {v, head} cells plus merged ranges (row/col spans). */
  function tableMatrix(table) {
    const grid = [], merges = [];
    Array.from(table.rows).forEach(function (tr, r) {
      grid[r] = grid[r] || [];
      let c = 0;
      Array.from(tr.cells).forEach(function (cell) {
        while (grid[r][c] !== undefined) c++;
        const raw = cell.getAttribute("data-v");
        const value = raw !== null && raw !== "" && Number.isFinite(Number(raw)) ? Number(raw)
          : cell.hasAttribute("data-t") ? cell.getAttribute("data-t") : cell.textContent.replace(/^[▸▾]\s*/, "").trim();
        const rows = cell.rowSpan || 1, cols = cell.colSpan || 1;
        for (let i = 0; i < rows; i++) {
          grid[r + i] = grid[r + i] || [];
          for (let j = 0; j < cols; j++) grid[r + i][c + j] = i || j ? { v: "", head: cell.tagName === "TH" } : { v: value, head: cell.tagName === "TH" || tr.parentNode.tagName === "TFOOT" };
        }
        if (rows > 1 || cols > 1) merges.push([r, c, r + rows - 1, c + cols - 1]);
        c += cols;
      });
    });
    return { grid: grid.map(row => Array.from(row, cell => cell || { v: "" })), merges: merges };
  }

  function fileName(name, extension) {
    return (name || "report").replace(/[^\w\- ]+/g, "").trim().slice(0, 60).replace(/\s+/g, "-").toLowerCase() + "." + extension;
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = el("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function downloadCsv(matrix, name) {
    const cell = value => {
      const text = blank(value) ? "" : String(value);
      return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    };
    const lines = matrix.grid.map(row => row.map(c => cell(c.v)).join(","));
    download(new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }), fileName(name, "csv"));
  }

  // A real .xlsx (Office Open XML in an uncompressed ZIP): numbers stay numbers, headers stay merged.
  const CRC_TABLE = (function () {
    const table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
    return table;
  })();

  function crc32(bytes) {
    let crc = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xFF] ^ (crc >>> 8);
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  function zip(files) {
    const encoder = new TextEncoder();
    const parts = [], central = [];
    let offset = 0;
    const u16 = v => [v & 0xFF, (v >>> 8) & 0xFF];
    const u32 = v => [v & 0xFF, (v >>> 8) & 0xFF, (v >>> 16) & 0xFF, (v >>> 24) & 0xFF];
    files.forEach(function (file) {
      const name = encoder.encode(file.name), data = encoder.encode(file.text), crc = crc32(data);
      const common = [].concat(u16(20), u16(0x0800), u16(0), u16(0), u16(0x21), u32(crc), u32(data.length), u32(data.length), u16(name.length));
      const local = new Uint8Array([].concat(u32(0x04034B50), common, u16(0)));
      parts.push(local, name, data);
      central.push(new Uint8Array([].concat(u32(0x02014B50), u16(20), common, u16(0), u16(0), u16(0), u16(0), u32(0), u32(offset))), name);
      offset += local.length + name.length + data.length;
    });
    const size = central.reduce((sum, part) => sum + part.length, 0);
    const end = new Uint8Array([].concat(u32(0x06054B50), u16(0), u16(0), u16(files.length), u16(files.length), u32(size), u32(offset), u16(0)));
    return new Blob(parts.concat(central, [end]), { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }

  function downloadXlsx(matrix, name) {
    const xml = value => String(value).replace(/[&<>"]/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch])
      .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "");
    const column = index => { let s = ""; index++; while (index) { const m = (index - 1) % 26; s = String.fromCharCode(65 + m) + s; index = Math.floor((index - 1) / 26); } return s; };
    const widths = [];
    const rows = matrix.grid.map(function (row, r) {
      return `<row r="${r + 1}">` + row.map(function (cell, c) {
        const ref = column(c) + (r + 1), style = cell.head ? ' s="1"' : "";
        widths[c] = Math.max(widths[c] || 8, Math.min(50, String(cell.v).length + 2));
        if (typeof cell.v === "number") return `<c r="${ref}"${style}><v>${cell.v}</v></c>`;
        if (cell.v === "") return cell.head ? `<c r="${ref}"${style}/>` : "";
        return `<c r="${ref}" t="inlineStr"${style}><is><t xml:space="preserve">${xml(cell.v)}</t></is></c>`;
      }).join("") + "</row>";
    }).join("");
    const merges = matrix.merges.length ? `<mergeCells count="${matrix.merges.length}">` +
      matrix.merges.map(m => `<mergeCell ref="${column(m[1])}${m[0] + 1}:${column(m[3])}${m[2] + 1}"/>`).join("") + "</mergeCells>" : "";
    const cols = widths.length ? "<cols>" + widths.map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join("") + "</cols>" : "";
    const sheet = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
      cols + `<sheetData>${rows}</sheetData>${merges}</worksheet>`;
    const ns = "http://schemas.openxmlformats.org";
    download(zip([
      { name: "[Content_Types].xml", text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="${ns}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>` },
      { name: "_rels/.rels", text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="${ns}/package/2006/relationships"><Relationship Id="rId1" Type="${ns}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>` },
      { name: "xl/workbook.xml", text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="${ns}/spreadsheetml/2006/main" xmlns:r="${ns}/officeDocument/2006/relationships"><sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets></workbook>` },
      { name: "xl/_rels/workbook.xml.rels", text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="${ns}/package/2006/relationships"><Relationship Id="rId1" Type="${ns}/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="${ns}/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>` },
      { name: "xl/styles.xml", text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="${ns}/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEEF4EF"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf></cellXfs></styleSheet>` },
      { name: "xl/worksheets/sheet1.xml", text: sheet }
    ]), fileName(name, "xlsx"));
  }

  /** Print the current view (or save it as PDF from the print dialog) in a clean page without the app around it. */
  function printReport(title, details, node) {
    const frame = el("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
    document.body.appendChild(frame);
    const doc = frame.contentDocument;
    doc.open();
    doc.write("<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head><body></body></html>");
    doc.close();
    doc.title = title;
    const style = doc.createElement("style");
    style.textContent = (document.getElementById("aiplugin-styles") || { textContent: "" }).textContent +
      "\nbody{margin:16px;font:12px system-ui,sans-serif;color:#191919}h1{font-size:16px;margin:0 0 4px}" +
      ".aiplugin-print-meta{color:#555;margin:0 0 12px}.aiplugin-table-wrap{max-height:none!important;overflow:visible!important;border:0}" +
      "table.aiplugin-table thead{position:static}table.aiplugin-table tfoot td{position:static}" +
      "table.aiplugin-table td,table.aiplugin-table th{white-space:normal}.aiplugin-tip,.aiplugin-group-toggle span{display:none}" +
      "@page{margin:14mm}";
    doc.head.appendChild(style);
    const heading = doc.createElement("h1");
    heading.textContent = title;
    const meta = doc.createElement("p");
    meta.className = "aiplugin-print-meta";
    meta.textContent = details;
    doc.body.append(heading, meta, doc.importNode(node, true));
    const cleanUp = () => setTimeout(() => frame.remove(), 500);
    frame.contentWindow.addEventListener("afterprint", cleanUp);
    setTimeout(function () { frame.contentWindow.focus(); frame.contentWindow.print(); setTimeout(cleanUp, 60000); }, 50);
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

  function actionButton(text, title, onClick) {
    const node = el("button", "aiplugin-button", text);
    node.type = "button";
    if (title) node.title = title;
    node.addEventListener("click", onClick);
    return node;
  }

  /** Admin value checks (from the API): the most severe one a value fails, or null. */
  function checkerFor(checks) {
    const list = (Array.isArray(checks) ? checks : []).filter(c => c && c.key && STATUS[c.level]);
    return function (field, value) {
      let found = null;
      list.forEach(function (check) {
        if (String(check.key).toLowerCase() !== String(field.key).toLowerCase()) return;
        let hit;
        if (check.op === "empty") hit = blank(value);
        else if (blank(value)) hit = false;
        else {
          const a = Number(value), b = Number(String(check.value).replace(/,/g, ""));
          const numeric = Number.isFinite(a) && Number.isFinite(b) && String(check.value).trim() !== "";
          const left = numeric ? a : String(value).toLowerCase(), right = numeric ? b : String(check.value).toLowerCase();
          hit = { ">": left > right, ">=": left >= right, "<": left < right, "<=": left <= right, "=": left === right, "!=": left !== right }[check.op];
        }
        if (hit && (!found || STATUS[check.level].rank > STATUS[found.level].rank)) found = check;
      });
      return found;
    };
  }

  function flagBadge(check) {
    const status = STATUS[check.level];
    const badge = el("span", "aiplugin-flag aiplugin-flag-" + check.level, status.icon);
    const text = status.name + (check.label ? ": " + check.label : "");
    badge.setAttribute("role", "img");
    badge.setAttribute("aria-label", text);
    badge.title = text;
    return badge;
  }

  /** A learned report's own header groups (field.group, as the app's page drew them); otherwise split
   * labels that share a first word ("Total amount", "Total tax") into a two-level header. */
  function headerGroups(fields) {
    if (fields.some(f => f.group)) {
      const explicit = [];
      fields.forEach(function (field) {
        const last = explicit[explicit.length - 1];
        if (field.group && last && last.word === field.group) last.fields.push(field);
        else explicit.push({ word: field.group || null, fields: [field], explicit: true });
      });
      return explicit;
    }
    const first = f => { const words = String(f.label || f.key).split(/\s+/); return words.length > 1 ? words[0] : null; };
    const groups = [];
    fields.forEach(function (field) {
      const word = first(field), last = groups[groups.length - 1];
      if (word && last && last.word && last.word.toLowerCase() === word.toLowerCase()) last.fields.push(field);
      else groups.push({ word: word, fields: [field] });
    });
    return groups.some(g => g.fields.length > 1) ? groups : null;
  }

  /**
   * Render a search result as an interactive report. Views: Table (search, sort, totals, grouped
   * headers), Summary (cards), Grouped (subtotals per group), Pivot (rows x one or two column levels,
   * one or all values, multi-level headers, totals) and Chart (bar, stacked, horizontal, line, area,
   * donut). Export the current view as CSV or Excel, or print it / save as PDF.
   * Options: view (start view), feedback=false hides the 👍/👎 row, onFeedback(searchId, helpful) -> Promise.
   * The API may limit the views (data.views), turn off export (data.export=false), add notices
   * (data.warnings), value checks (data.checks) and the business terms it used (data.terms).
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
    (Array.isArray(data.terms) ? data.terms : []).slice(0, 4).forEach(function (term) {
      const note = el("div", "aiplugin-term");
      note.append(el("b", "", term.term), document.createTextNode(" understood as: " + term.meaning));
      root.append(note);
    });
    (Array.isArray(data.warnings) ? data.warnings : []).forEach(function (warning) {
      const note = el("div", "aiplugin-notice");
      note.setAttribute("role", "note");
      note.append(el("span", "aiplugin-notice-icon", "!"), el("span", "", warning));
      root.append(note);
    });
    const feedbackRow = () => data.search_id && options.feedback !== false && options.onFeedback ? renderFeedback(data.search_id, options.onFeedback) : null;
    if (!rows.length && data.action === "call" && data.call) {
      const query = Object.keys(data.call.query || {}).map(key => key + "=" + data.call.query[key]).join("&");
      root.append(el("div", "aiplugin-call-note", "This is a report learned from your app. The assistant runs it inside the app with the user's own sign-in: " +
        data.call.method + " " + data.call.path + (query ? "?" + query : "")));
      return root;
    }
    if (!rows.length) {
      root.append(el("div", "aiplugin-empty", "No matching rows. Try a wider date range or fewer conditions."));
      const feedback = feedbackRow();
      if (feedback) root.append(feedback);
      return root;
    }

    const byKey = key => fields.find(f => f.key.toLowerCase() === String(key || "").toLowerCase());
    const measures = fields.filter(isMeasure);
    const dimensions = fields.filter(f => !isMeasure(f));
    const hint = data.chart || {};
    const allowed = Array.isArray(data.views) && data.views.length ? VIEWS.filter(v => data.views.indexOf(v[0]) >= 0) : VIEWS;
    const views = allowed.length ? allowed : [VIEWS[0]];
    const canExport = data.export !== false;
    const flagOf = checkerFor(data.checks);
    const firstView = options.view || (hint.x ? "chart" : "table");
    const state = {
      view: views.some(v => v[0] === firstView) ? firstView : views[0][0],
      query: "", searchIn: "", sortKey: "", sortDir: 0, how: "sum",
      chartType: hint.type === "line" ? "line" : "bar",
      x: (byKey(hint.x) || dimensions[0] || fields[0]).key,
      y: ((byKey(hint.y) || measures[0]) || { key: "" }).key,
      series: (byKey(hint.series) || { key: "" }).key,
      series2: "",
      values: measures.length > 1 ? "*" : (measures[0] || { key: "" }).key,
      group: (byKey(hint.x) || dimensions[0] || fields[0]).key,
      collapsed: new Set()
    };

    // Toolbar: view tabs and export
    const toolbar = el("div", "aiplugin-toolbar");
    const tabs = el("div", "aiplugin-tabs");
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", "Report format");
    const tabButtons = views.map(function (tab) {
      const tabButton = el("button", "", tab[1]);
      tabButton.type = "button";
      tabButton.dataset.view = tab[0];
      tabButton.addEventListener("click", function () { state.view = tab[0]; update(); });
      tabs.append(tabButton);
      return tabButton;
    });
    toolbar.append(views.length > 1 ? tabs : el("span"));
    const view = el("div", "aiplugin-view");
    if (canExport) {
      const exports = el("div", "aiplugin-exports");
      const matrix = () => tableMatrix(view.querySelector("table.aiplugin-table") || tableView(visibleRows()).querySelector("table"));
      exports.append(
        actionButton("CSV", "Download this view as a CSV file", () => downloadCsv(matrix(), data.answer)),
        actionButton("Excel", "Download this view as an Excel workbook (.xlsx)", () => downloadXlsx(matrix(), data.answer)),
        actionButton("Print / PDF", "Print this view, or choose “Save as PDF” in the print dialog", function () {
          printReport(data.answer || "Report", [meta.textContent, new Date().toLocaleString()].join(" · "), view);
        }));
      toolbar.append(exports);
    }

    // Controls: row search everywhere; the rest per view
    const controls = el("div", "aiplugin-controls");
    const search = el("input", "aiplugin-search");
    search.type = "search";
    search.placeholder = "Search rows…";
    search.setAttribute("aria-label", "Search rows");
    search.addEventListener("input", function () { state.query = search.value; update(); });
    const named = list => list.map(f => [f.key, f.label || f.key]);
    const searchIn = control("in", [["", "All columns"]].concat(named(fields)), "");
    const how = control("Totals", SUMMARIES, state.how);
    const chartType = control("Chart", CHART_TYPES, state.chartType);
    const xControl = control("X axis", named(fields), state.x);
    const yControl = control("Value", named(measures).concat([["", "Row count"]]), state.y);
    const seriesControl = control("Compare by", [["", "None"]].concat(named(dimensions)), state.series);
    const series2Control = control("then by", [["", "None"]].concat(named(dimensions)), state.series2);
    const valuesControl = control("Values", (measures.length > 1 ? [["*", "All values"]] : []).concat(named(measures), [["", "Row count"]]), state.values);
    const groupControl = control("Group by", named(dimensions.length ? dimensions : fields), state.group);
    const bind = (ctl, key, after) => ctl.select.addEventListener("change", function () { state[key] = ctl.select.value; if (after) after(); update(); });
    bind(searchIn, "searchIn"); bind(how, "how"); bind(chartType, "chartType"); bind(yControl, "y"); bind(valuesControl, "values");
    bind(xControl, "x", function () { if (state.series === state.x) state.series = ""; if (state.series2 === state.x) state.series2 = ""; });
    bind(seriesControl, "series", function () { if (state.series === state.x) state.series = ""; if (!state.series || state.series2 === state.series) state.series2 = ""; });
    bind(series2Control, "series2", function () { if ([state.x, state.series].indexOf(state.series2) >= 0) state.series2 = ""; });
    bind(groupControl, "group", function () { state.collapsed.clear(); });
    const all = [searchIn, how, chartType, groupControl, xControl, seriesControl, series2Control, yControl, valuesControl];
    controls.append.apply(controls, [search].concat(all.map(c => c.wrap)));
    const visibleIn = {
      table: [searchIn, how], summary: [how], grouped: [groupControl, how],
      pivot: [xControl, seriesControl, series2Control, valuesControl, how],
      chart: [chartType, xControl, yControl, seriesControl, how]
    };
    root.append(toolbar, controls, view);
    const feedback = feedbackRow();
    if (feedback) root.append(feedback);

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

    const howLabel = () => SUMMARIES.find(s => s[0] === state.how)[1];
    function formatAs(value, field, combine) {
      if (value === null || value === undefined) return "—";
      return field && combine !== "count" ? formatValue(value, field) : numberFormat.format(value);
    }
    const formatMeasure = value => formatAs(value, byKey(state.y), state.y ? state.how : "count");

    /** A data cell: formatted text, raw number for export, value-check badge and tint. */
    function cell(tag, value, field, extraClass) {
      const node = el(tag, (isMeasure(field) ? "aiplugin-num " : "") + (extraClass || ""));
      const text = formatValue(value, field);
      const check = flagOf(field, value);
      if (check) {
        node.append(flagBadge(check), document.createTextNode(text));
        node.classList.add("aiplugin-cell-" + check.level);
        node.setAttribute("data-t", text); // export the value without the badge icon
      }
      else node.textContent = text;
      if (field.type === "number" && !blank(value) && Number.isFinite(Number(value))) node.setAttribute("data-v", rawNumber(value));
      node.title = (check ? STATUS[check.level].name + (check.label ? " (" + check.label + "): " : ": ") : "") + text;
      return node;
    }

    function totalCell(values, field) {
      const value = summarize(values, state.how);
      const node = el("td", "aiplugin-num", formatAs(value, field, state.how));
      if (value !== null) node.setAttribute("data-v", rawNumber(value));
      return node;
    }

    function flaggedNote(list) {
      const counts = {};
      list.forEach(row => fields.forEach(function (field) {
        const check = flagOf(field, row[field.key]);
        if (check) { const key = check.level + "|" + (check.label || ""); counts[key] = (counts[key] || 0) + 1; }
      }));
      const keys = Object.keys(counts).sort((a, b) => STATUS[b.split("|")[0]].rank - STATUS[a.split("|")[0]].rank);
      if (!keys.length) return null;
      const note = el("div", "aiplugin-flags-note");
      keys.forEach(function (key) {
        const parts = key.split("|"), item = el("span");
        item.append(flagBadge({ level: parts[0], label: parts[1] }), document.createTextNode(`${counts[key]} ${STATUS[parts[0]].name.toLowerCase()}${parts[1] ? ": " + parts[1] : ""}`));
        note.append(item);
      });
      return note;
    }

    function sortableHeader(field, rowSpan) {
      const th = el("th", isMeasure(field) ? "aiplugin-num" : "");
      if (rowSpan > 1) th.rowSpan = rowSpan;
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
      return th;
    }

    function tableView(list) {
      const box = el("div");
      const wrap = el("div", "aiplugin-table-wrap");
      const table = el("table", "aiplugin-table");
      const thead = el("thead");
      const groups = headerGroups(fields);
      if (groups) { // two header rows: shared first words on top, the rest of each label below
        const top = el("tr"), bottom = el("tr");
        groups.forEach(function (group) {
          if (!group.word || (group.fields.length === 1 && !group.explicit)) { top.append(sortableHeader(group.fields[0], 2)); return; }
          const th = el("th", "aiplugin-th-group", group.word);
          th.colSpan = group.fields.length;
          th.scope = "colgroup";
          top.append(th);
          group.fields.forEach(function (field) {
            const rest = group.explicit ? String(field.label || field.key) : String(field.label || field.key).split(/\s+/).slice(1).join(" ");
            const th2 = sortableHeader(Object.assign({}, field, { label: rest.charAt(0).toUpperCase() + rest.slice(1) }), 1);
            bottom.append(th2);
          });
        });
        thead.append(top, bottom);
      } else {
        const headRow = el("tr");
        fields.forEach(field => headRow.append(sortableHeader(field, 1)));
        thead.append(headRow);
      }
      const tbody = el("tbody");
      list.forEach(function (row) {
        const tr = el("tr");
        fields.forEach(field => tr.append(cell("td", row[field.key], field)));
        tbody.append(tr);
      });
      table.append(thead, tbody);
      if (measures.length && list.length) {
        const foot = el("tfoot");
        const tr = el("tr");
        fields.forEach(function (field, i) {
          tr.append(isMeasure(field) ? totalCell(list.map(row => row[field.key]), field) : el("td", "", i === 0 ? howLabel() : ""));
        });
        foot.append(tr);
        table.append(foot);
      }
      wrap.append(table);
      box.append(wrap);
      const flags = flaggedNote(list);
      if (flags) box.append(flags);
      box.append(el("div", "aiplugin-count", list.length === rows.length ? `${rows.length} rows` : `Showing ${list.length} of ${rows.length} rows`));
      return box;
    }

    function summaryView(list) {
      const box = el("div", "aiplugin-cards");
      function card(label, value, detail) {
        const node = el("div", "aiplugin-card");
        node.append(el("span", "aiplugin-card-label", label), el("b", "", value));
        if (detail) node.append(el("small", "", detail));
        box.append(node);
        return node;
      }
      card("Rows", numberFormat.format(list.length), list.length === rows.length ? "in this result" : `of ${rows.length}, after search`);
      measures.slice(0, 8).forEach(function (field) {
        const values = list.map(row => row[field.key]);
        const pick = how => formatAs(summarize(values, how), field, how);
        const node = card(`${howLabel()} of ${(field.label || field.key).toLowerCase()}`, pick(state.how),
          `Average ${pick("avg")} · Min ${pick("min")} · Max ${pick("max")}`);
        const flagged = values.map(v => flagOf(field, v)).filter(Boolean);
        if (flagged.length) {
          const worst = flagged.sort((a, b) => STATUS[b.level].rank - STATUS[a.level].rank)[0];
          const line = el("small", "aiplugin-card-flag");
          line.append(flagBadge(worst), document.createTextNode(`${flagged.length} row${flagged.length === 1 ? "" : "s"} flagged`));
          node.append(line);
        }
      });
      dimensions.slice(0, measures.length ? 2 : 4).forEach(function (field) {
        const counts = new Map();
        list.forEach(function (row) { const key = labelOf(row[field.key], field); counts.set(key, (counts.get(key) || 0) + 1); });
        const top = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]).slice(0, 4);
        const node = card(field.label || field.key, numberFormat.format(counts.size), counts.size === 1 ? "distinct value" : "distinct values");
        const listNode = el("ol", "aiplugin-card-list");
        top.forEach(entry => listNode.append(el("li", "", `${shorten(entry[0], 28)} · ${entry[1]}`)));
        node.append(listNode);
      });
      return box;
    }

    function groupedView(list) {
      const groupField = byKey(state.group) || fields[0];
      const shown = fields.filter(f => f.key !== groupField.key);
      const columns = shown.length ? shown : [groupField];
      const groups = new Map();
      list.forEach(function (row) {
        const key = labelOf(row[groupField.key], groupField);
        if (!groups.has(key)) groups.set(key, { raw: row[groupField.key], rows: [] });
        groups.get(key).rows.push(row);
      });
      const keys = Array.from(groups.keys()).sort((a, b) => compareValues(groups.get(a).raw, groups.get(b).raw, groupField));
      const wrap = el("div", "aiplugin-table-wrap");
      const table = el("table", "aiplugin-table");
      const thead = el("thead"), head = el("tr");
      columns.forEach(field => head.append(sortableHeader(field, 1)));
      thead.append(head);
      table.append(thead);
      const subtotal = (label, groupRows, className) => {
        const tr = el("tr", className);
        columns.forEach(function (field, i) {
          tr.append(isMeasure(field) ? totalCell(groupRows.map(r => r[field.key]), field) : el("td", "", i === 0 ? label : ""));
        });
        return tr;
      };
      keys.forEach(function (key) {
        const group = groups.get(key);
        const tbody = el("tbody", "aiplugin-group");
        const headRow = el("tr", "aiplugin-group-row");
        const headCell = el("td");
        headCell.colSpan = columns.length;
        const toggle = el("button", "aiplugin-group-toggle");
        toggle.type = "button";
        const open = !state.collapsed.has(key);
        toggle.setAttribute("aria-expanded", String(open));
        toggle.append(el("span", "", open ? "▾ " : "▸ "), document.createTextNode(`${groupField.label || groupField.key}: ${key}`),
          el("small", "", ` · ${group.rows.length} row${group.rows.length === 1 ? "" : "s"}`));
        toggle.addEventListener("click", function () { open ? state.collapsed.add(key) : state.collapsed.delete(key); update(); });
        headCell.append(toggle);
        headRow.append(headCell);
        tbody.append(headRow);
        if (open) group.rows.forEach(function (row) {
          const tr = el("tr");
          columns.forEach(field => tr.append(cell("td", row[field.key], field)));
          tbody.append(tr);
        });
        if (measures.some(m => m.key !== groupField.key)) tbody.append(subtotal(`${howLabel()} for ${key}`, group.rows, "aiplugin-subtotal"));
        table.append(tbody);
      });
      if (measures.length) {
        const foot = el("tfoot");
        foot.append(subtotal(`Grand ${howLabel().toLowerCase()}`, list, ""));
        table.append(foot);
      }
      wrap.append(table);
      const box = el("div");
      box.append(wrap, el("div", "aiplugin-count", `${keys.length} group${keys.length === 1 ? "" : "s"} · ${list.length} rows · click a group to fold it`));
      return box;
    }

    /** Pivot: rows x (column level 1 [x column level 2]) x values, with multi-level headers and totals. */
    function pivotView(list) {
      const rowField = byKey(state.x) || fields[0];
      const levels = [byKey(state.series), byKey(state.series2)].filter((f, i, a) => f && f.key !== rowField.key && a.indexOf(f) === i);
      const valueFields = state.values === "*" ? measures : state.values ? [byKey(state.values)].filter(Boolean) : [];
      const values = valueFields.length ? valueFields : [null]; // null: count rows
      const combineOf = field => field ? state.how : "sum";
      const rowKeys = new Map(), paths = new Map(), cells = new Map();
      list.forEach(function (row) {
        const rk = labelOf(row[rowField.key], rowField);
        if (!rowKeys.has(rk)) rowKeys.set(rk, row[rowField.key]);
        const path = levels.map(f => labelOf(row[f.key], f));
        const pk = JSON.stringify(path);
        if (!paths.has(pk)) paths.set(pk, { path: path, raw: levels.map(f => row[f.key]) });
        values.forEach(function (field, vi) {
          const key = rk + "\u0000" + pk + "\u0000" + vi;
          if (!cells.has(key)) cells.set(key, []);
          cells.get(key).push(field ? row[field.key] : 1);
        });
      });
      const rowList = Array.from(rowKeys.keys()).sort((a, b) => compareValues(rowKeys.get(a), rowKeys.get(b), rowField));
      let pathList = Array.from(paths.values()).sort(function (a, b) {
        for (let i = 0; i < levels.length; i++) { const d = compareValues(a.raw[i], b.raw[i], levels[i]); if (d) return d; }
        return 0;
      });
      const leavesPerPath = values.length;
      const truncated = pathList.length * leavesPerPath > MAX_PIVOT_COLUMNS;
      if (truncated) pathList = pathList.slice(0, Math.max(1, Math.floor(MAX_PIVOT_COLUMNS / leavesPerPath)));
      const multiValue = values.length > 1;
      const headerRows = Math.max(1, levels.length + (multiValue ? 1 : 0));
      const valueName = field => field ? field.label || field.key : "Row count";
      const gather = (rk, pathKeys, vi) => [].concat.apply([], pathKeys.map(pk => [].concat.apply([], rk.map(r => cells.get(r + "\u0000" + pk + "\u0000" + vi) || []))));
      const fmt = (value, field) => formatAs(value, field, combineOf(field));

      const wrap = el("div", "aiplugin-table-wrap");
      const table = el("table", "aiplugin-table aiplugin-pivot");
      const thead = el("thead");
      const headRows = Array.from({ length: headerRows }, () => el("tr"));
      const corner = el("th", "", rowField.label || rowField.key);
      corner.rowSpan = headerRows;
      corner.scope = "col";
      headRows[0].append(corner);
      // One header row per column level: neighbours with the same prefix merge into one cell.
      levels.forEach(function (field, level) {
        let i = 0;
        while (i < pathList.length) {
          let j = i + 1;
          const prefix = JSON.stringify(pathList[i].path.slice(0, level + 1));
          while (j < pathList.length && JSON.stringify(pathList[j].path.slice(0, level + 1)) === prefix) j++;
          const th = el("th", "aiplugin-th-group", pathList[i].path[level]);
          th.colSpan = (j - i) * leavesPerPath;
          th.scope = "colgroup";
          th.title = `${field.label || field.key}: ${pathList[i].path[level]}`;
          if (!multiValue && level === levels.length - 1) th.className = "aiplugin-num";
          headRows[level].append(th);
          i = j;
        }
      });
      if (multiValue || !levels.length) {
        pathList.forEach(() => values.forEach(field => headRows[headerRows - 1].append(el("th", "aiplugin-num", valueName(field)))));
      }
      if (levels.length) values.forEach(function (field) {
        const th = el("th", "aiplugin-num aiplugin-total", multiValue ? "Total " + valueName(field).toLowerCase() : "Total");
        th.rowSpan = headerRows;
        headRows[0].append(th);
      });
      thead.append.apply(thead, headRows);
      const tbody = el("tbody");
      const pathKeys = pathList.map(p => JSON.stringify(p.path));
      const allPaths = Array.from(paths.keys());
      rowList.forEach(function (rk) {
        const tr = el("tr");
        tr.append(el("th", "aiplugin-row-head", rk));
        pathKeys.forEach(pk => values.forEach(function (field, vi) {
          const value = summarize(gather([rk], [pk], vi), combineOf(field));
          const td = el("td", "aiplugin-num", fmt(value, field));
          if (value !== null) td.setAttribute("data-v", rawNumber(value));
          tr.append(td);
        }));
        if (levels.length) values.forEach(function (field, vi) {
          const value = summarize(gather([rk], allPaths, vi), combineOf(field));
          const td = el("td", "aiplugin-num aiplugin-total", fmt(value, field));
          if (value !== null) td.setAttribute("data-v", rawNumber(value));
          tr.append(td);
        });
        tbody.append(tr);
      });
      const foot = el("tfoot"), totalRow = el("tr");
      totalRow.append(el("td", "", `Total (${howLabel().toLowerCase()})`));
      pathKeys.forEach(pk => values.forEach(function (field, vi) {
        const value = summarize(gather(rowList, [pk], vi), combineOf(field));
        const td = el("td", "aiplugin-num", fmt(value, field));
        if (value !== null) td.setAttribute("data-v", rawNumber(value));
        totalRow.append(td);
      }));
      if (levels.length) values.forEach(function (field, vi) {
        const value = summarize(gather(rowList, allPaths, vi), combineOf(field));
        const td = el("td", "aiplugin-num", fmt(value, field));
        if (value !== null) td.setAttribute("data-v", rawNumber(value));
        totalRow.append(td);
      });
      foot.append(totalRow);
      table.append(thead, tbody, foot);
      wrap.append(table);
      const box = el("div");
      box.append(wrap);
      if (truncated) box.append(el("div", "aiplugin-count", `Showing the first ${pathList.length} of ${paths.size} column groups.`));
      else if (!levels.length) box.append(el("div", "aiplugin-count", "Choose “Compare by” to spread values across columns; add “then by” for a second header level."));
      return box;
    }

    function chartView(list) {
      const xField = byKey(state.x) || fields[0];
      const single = state.chartType === "pie" || state.chartType === "hbar";
      const agg = aggregate(list, xField, single ? null : byKey(state.series), byKey(state.y), state.how);
      if (!agg.xs.length) return el("div", "aiplugin-empty", "No rows to chart.");
      const yName = (byKey(state.y) || { label: "Row count" }).label;
      if (state.chartType === "pie") return pieChart(agg, formatMeasure);
      if (state.chartType === "hbar") return hbarChart(agg, yName, formatMeasure);
      return xyChart(agg, state.chartType, yName, formatMeasure);
    }

    function update() {
      tabButtons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === state.view)));
      const visible = visibleIn[state.view];
      all.forEach(ctl => { ctl.wrap.style.display = visible.indexOf(ctl) >= 0 ? "" : "none"; });
      if (state.view === "chart" && (state.chartType === "pie" || state.chartType === "hbar")) seriesControl.wrap.style.display = "none";
      if (state.view === "pivot" && !state.series) series2Control.wrap.style.display = "none";
      xControl.caption.textContent = state.view === "pivot" ? "Rows" : "X axis";
      seriesControl.caption.textContent = state.view === "pivot" ? "Columns" : "Compare by";
      how.caption.textContent = { table: "Totals", summary: "Show", grouped: "Subtotals" }[state.view] || "Combine";
      [[xControl, "x"], [yControl, "y"], [seriesControl, "series"], [series2Control, "series2"], [valuesControl, "values"], [groupControl, "group"], [chartType, "chartType"]]
        .forEach(pair => { pair[0].select.value = state[pair[1]]; });
      const list = visibleRows();
      const render = { chart: chartView, pivot: pivotView, grouped: groupedView, summary: summaryView }[state.view] || tableView;
      view.replaceChildren(render(list));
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
  closeButton.setAttribute("aria-label", "Close assistant (Esc)");
  closeButton.title = "Close (Esc)";
  const wideButton = el("button", "aiplugin-close", "⤢");
  wideButton.type = "button";
  wideButton.setAttribute("aria-label", "Wider view for large reports");
  wideButton.setAttribute("aria-pressed", "false");
  wideButton.title = "Wider view";
  const headActions = el("div", "aiplugin-head-actions");
  headActions.append(wideButton, closeButton);
  head.append(headText, headActions);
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
  status.setAttribute("aria-live", "polite");
  const output = el("div");
  body.append(askRow, status, output);
  panel.append(head, body);

  // Example questions for the empty panel: data-examples="Sales by month|Top 10 customers|Open orders page".
  const examples = (script.dataset.examples || "Total sales by month|Top 10 customers by amount|Compare 2025 vs 2026|Open purchase orders page")
    .split("|").map(text => text.trim()).filter(Boolean).slice(0, 6);
  const recent = []; // this visit only: questions can be sensitive, so they are never stored

  function chip(text, className, onClick) {
    const node = el("button", "aiplugin-chip" + (className ? " " + className : ""), text);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  function showWelcome() {
    const welcome = el("div", "aiplugin-welcome");
    welcome.append(el("p", "", "Ask in your own words: totals, lists, trends or comparisons. You can also open any page of the app."));
    const tries = el("div", "aiplugin-suggestions");
    tries.append(el("span", "aiplugin-meta", "Try:"));
    examples.forEach(text => tries.append(chip(text, "", function () { input.value = text; askFromInput(); })));
    welcome.append(tries);
    if (recent.length) {
      const again = el("div", "aiplugin-suggestions");
      again.append(el("span", "aiplugin-meta", "Recent:"));
      recent.forEach(text => again.append(chip(text, "aiplugin-chip-recent", function () { input.value = text; askFromInput(); })));
      welcome.append(again);
    }
    output.replaceChildren(welcome);
  }
  showWelcome();

  const launcher = el("button", "aiplugin-launcher", assistantName);
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Open " + assistantName);
  // The snippet may sit in <head>: attach once the page body (and the optional data-target) exists.
  function attach() {
    const mount = document.querySelector(script.dataset.target || "#aiplugin-search");
    if (mount) { mount.replaceChildren(); mount.appendChild(launcher); } else { document.body.appendChild(launcher); }
    document.body.appendChild(panel);
  }
  if (document.body && document.readyState !== "loading") attach();
  else document.addEventListener("DOMContentLoaded", attach, { once: true });

  let returnFocus = null;
  function open() {
    if (!panel.classList.contains("aiplugin-open")) returnFocus = document.activeElement;
    panel.classList.add("aiplugin-open");
    launcher.setAttribute("aria-expanded", "true");
    input.focus();
  }
  function close() {
    panel.classList.remove("aiplugin-open");
    launcher.setAttribute("aria-expanded", "false");
    // Give focus back to where the user was (the launcher when opened from it).
    const target = returnFocus && document.contains(returnFocus) && returnFocus !== document.body ? returnFocus : launcher;
    returnFocus = null;
    if (target && target.focus) target.focus();
  }
  launcher.setAttribute("aria-expanded", "false");
  launcher.addEventListener("click", function () { panel.classList.contains("aiplugin-open") ? close() : open(); });
  closeButton.addEventListener("click", close);
  wideButton.addEventListener("click", function () {
    const wide = panel.classList.toggle("aiplugin-wide");
    wideButton.setAttribute("aria-pressed", String(wide));
    wideButton.textContent = wide ? "⤡" : "⤢";
    wideButton.title = wide ? "Normal size" : "Wider view";
  });
  panel.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !event.defaultPrevented) { event.preventDefault(); close(); }
  });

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

  async function authorizedFetch(path, payload, signal) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const token = await getToken(attempt > 0);
      const response = await fetch(api + path, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify(payload), signal: signal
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

  /** Tell the API how a learned report run in the browser went (row count or error), for the admin's history. */
  function sendOutcome(searchId, ok, rowCount, error) {
    if (!searchId) return;
    authorizedFetch("/api/search/" + encodeURIComponent(searchId) + "/outcome",
      { workspace_id: workspace, ok: !!ok, row_count: rowCount || 0, error: String(error || "").slice(0, 300) }).catch(function () {});
  }

  // ---------- learned reports: the same call the app makes, with the user's own session ----------
  const MS_DATE = /^\/Date\((-?\d+)([+-]\d{4})?\)\/$/;
  function plainValue(value) { // legacy ASP.NET dates ("/Date(1700000000000)/") become ISO dates
    if (typeof value === "string") {
      const match = MS_DATE.exec(value);
      if (match) { const iso = new Date(Number(match[1])).toISOString(); return /T00:00:00\.000Z$/.test(iso) ? iso.slice(0, 10) : iso.slice(0, 19); }
    }
    return value;
  }
  /** One level of nesting becomes dotted keys; a row sent as an array (DataTables' legacy format) gets keys "0", "1", ... */
  function flattenRow(row) {
    const inner = value => value && typeof value === "object" ? JSON.stringify(value).slice(0, 200) : plainValue(value);
    if (Array.isArray(row)) { const out = {}; row.slice(0, 80).forEach((value, i) => { out[String(i)] = inner(value); }); return out; }
    if (!row || typeof row !== "object") return { value: row };
    const flat = {};
    Object.keys(row).forEach(function (key) {
      const value = row[key];
      if (value && typeof value === "object" && !Array.isArray(value)) Object.keys(value).forEach(name => { flat[key + "." + name] = inner(value[name]); });
      else flat[key] = Array.isArray(value) ? value.slice(0, 20).join(", ") : plainValue(value);
    });
    return flat;
  }
  function rowsAt(payload, path) {
    let node = payload;
    String(path || "").split(".").filter(Boolean).forEach(function (part) { node = node && typeof node === "object" && !Array.isArray(node) ? node[part] : undefined; });
    if (Array.isArray(node)) return node;
    if (payload && typeof payload === "object" && !Array.isArray(payload)) {
      const key = ["data", "items", "results", "rows", "records", "value"].find(name => Array.isArray(payload[name]));
      return key ? payload[key] : [payload];
    }
    return Array.isArray(payload) ? payload : [];
  }
  /** The page's current anti-forgery token (a hidden input of that name, or a csrf meta tag). */
  function pageToken(name) {
    const escaped = window.CSS && CSS.escape ? CSS.escape(name) : String(name).replace(/["\\]/g, "\\$&");
    const field = document.querySelector('input[name="' + escaped + '"]');
    if (field && field.value) return field.value;
    const meta = document.querySelector('meta[name="csrf-token"], meta[name="_csrf"], meta[name="csrf_token"], meta[name="__RequestVerificationToken"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  /** Run a learned report: the request the app itself makes, sent with the user's own session (cookies),
   * so the app checks access exactly as it always does. Returns { rows, truncated, max }. */
  async function runLearnedCall(call, signal) {
    const site = call.origin || "";
    if (site && learnOrigins.indexOf(site.toLowerCase()) < 0) throw new Error("This report runs on another site that this page does not allow the assistant to call.");
    const base = site ? "https://" + site : window.location.origin;
    const url = new URL(call.path, base);
    if (url.origin !== base || !/^\//.test(call.path) || /\/\/|\.\./.test(call.path)) throw new Error("The report address is not valid.");
    Object.keys(call.query || {}).forEach(key => url.searchParams.set(key, call.query[key]));
    const headers = { Accept: "application/json" };
    if (call.headers && call.headers["X-Requested-With"] === "XMLHttpRequest") headers["X-Requested-With"] = "XMLHttpRequest";
    const tokens = (call.from_page || []).map(item => ({ name: item.name, location: item.location, value: pageToken(item.name) }));
    tokens.filter(t => t.location === "query" && t.value).forEach(t => url.searchParams.set(t.name, t.value));
    let body;
    if (call.method === "POST") {
      if (call.body_kind === "form") {
        const form = new URLSearchParams();
        Object.keys(call.body || {}).forEach(key => form.set(key, call.body[key]));
        tokens.filter(t => t.location === "body" && t.value).forEach(t => form.set(t.name, t.value));
        body = form;
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8";
      } else {
        const json = Object.assign({}, call.body || {});
        tokens.filter(t => t.location === "body" && t.value).forEach(t => { json[t.name] = t.value; });
        body = JSON.stringify(json);
        headers["Content-Type"] = "application/json";
      }
    }
    let pendingResponse;
    replayDepth++;
    try {
      pendingResponse = window.fetch(url.toString(), { method: call.method, headers, body, credentials: site ? "include" : "same-origin", signal });
    } finally { replayDepth--; }
    const response = await pendingResponse;
    if (response.status === 401 || response.status === 403) throw new Error("The app did not allow this report for your account (HTTP " + response.status + "). Sign in again or ask for access.");
    if (!response.ok) throw new Error("The app could not produce this report (HTTP " + response.status + "). Try other options.");
    let payload;
    try { payload = await response.json(); } catch (_) { throw new Error("The app did not return data the assistant can read for this report."); }
    const hidden = new Set(call.hidden || []);
    let rows = rowsAt(payload, call.rows_path).map(flattenRow).map(function (row) {
      const kept = {};
      Object.keys(row).forEach(key => { if (!hidden.has(key)) kept[key] = row[key]; });
      return kept;
    });
    const max = Number(call.max_rows) || 0;
    const truncated = max > 0 && rows.length > max;
    if (truncated) rows = rows.slice(0, max);
    return { rows, truncated, max };
  }

  /** The report's options, filled for this run, as the app's own form had them; Run asks again with them. */
  function renderOptions(report, question) {
    const form = el("form", "aiplugin-options");
    form.setAttribute("aria-label", (report.name || "Report") + " options");
    form.append(el("p", "aiplugin-options-title", (report.name || "Report") + " options"));
    const cameFrom = {};
    (report.used || []).forEach(item => { cameFrom[item.name] = item.from; });
    const hints = { question: "from your question", default: "usual choice", you: "your choice" };
    const needed = new Set(report.missing || []);
    const lookups = {}; // long lists are typed and searched; the typed label maps back to its value
    let firstNeeded = null;
    (report.options || []).forEach(function (option) {
      const wrap = el("label", "aiplugin-option" + (needed.has(option.name) ? " aiplugin-needed" : ""));
      wrap.append(el("span", "", option.label + (option.required || needed.has(option.name) ? " *" : "")));
      let field;
      const longList = option.type === "enum" && (option.choices || []).length > 12;
      if (longList) {
        listCounter += 1;
        const list = el("datalist");
        list.id = "aiplugin-list-" + listCounter;
        option.choices.forEach(function (choice) { const item = el("option"); item.value = choice[1] || choice[0]; list.append(item); });
        field = el("input");
        field.type = "text";
        field.autocomplete = "off";
        field.placeholder = "Type to search…";
        field.setAttribute("list", list.id);
        lookups[option.name] = option.choices;
        wrap.append(list);
      } else if (option.type === "enum" || option.type === "boolean") {
        field = el("select");
        const choices = option.type === "boolean" ? [["true", "Yes"], ["false", "No"]] : option.choices || [];
        if (!option.required || !option.value) {
          const any = el("option", "", option.required ? "Choose…" : "Any");
          any.value = "";
          field.append(any);
        }
        choices.forEach(function (choice) { const item = el("option", "", choice[1] || choice[0]); item.value = choice[0]; field.append(item); });
      } else {
        field = el("input");
        field.type = { date: "date", month: "month", number: "number", year: "number" }[option.type] || "text";
        if (option.type === "year") { field.min = "1900"; field.max = "2100"; }
      }
      field.name = option.name;
      field.value = longList ? choiceLabel(option.choices, option.value) : option.value || "";
      if (option.required || needed.has(option.name)) field.required = true;
      if (longList) field.addEventListener("input", function () { field.setCustomValidity(""); });
      wrap.append(field);
      if (needed.has(option.name)) {
        wrap.append(el("small", "", option.value ? "usual choice: check it" : "needed to run"));
        if (!firstNeeded) firstNeeded = field;
      } else if (hints[cameFrom[option.name]]) {
        wrap.append(el("small", "", hints[cameFrom[option.name]]));
      }
      form.append(wrap);
    });
    const run = el("button", "aiplugin-run", "Run report");
    run.type = "submit";
    form.append(run);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const values = {};
      let invalid = null;
      Array.from(form.elements).forEach(function (field) {
        if (!field.name) return;
        values[field.name] = field.value;
        if (lookups[field.name] && field.value.trim()) {
          const typed = field.value.trim().toLowerCase();
          const found = lookups[field.name].find(function (c) { return String(c[1] || c[0]).toLowerCase() === typed; }) ||
            lookups[field.name].find(function (c) { return String(c[0]).toLowerCase() === typed; });
          if (found) values[field.name] = found[0];
          else if (!invalid) { invalid = field; field.setCustomValidity("Choose one of the listed values."); }
        }
      });
      if (invalid) { invalid.reportValidity(); return; }
      search(question, { actionId: report.action_id, arguments: values }).catch(function () { /* shown in the status line */ });
    });
    if (firstNeeded) setTimeout(function () { try { firstNeeded.focus({ preventScroll: true }); } catch (e) { /* older browsers */ } }, 0);
    return form;
  }

  function choiceLabel(choices, value) {
    const found = (choices || []).find(function (c) { return String(c[0]) === String(value); });
    return found ? found[1] || found[0] : value || "";
  }

  /** "Which report do you mean?": each choice runs that report, and the question is learned for it. */
  function renderChoices(choices, question) {
    const box = el("div", "aiplugin-choices");
    (choices || []).forEach(function (choice) {
      const item = el("button", "aiplugin-choice");
      item.type = "button";
      item.append(el("span", "", choice.name));
      if (choice.description) item.append(el("small", "", choice.description));
      item.addEventListener("click", function () {
        search(question, { actionId: choice.action_id, picked: true }).catch(function () { /* shown in the status line */ });
      });
      box.append(item);
    });
    return box;
  }

  function withOptions(data, question) {
    const result = renderResult(data, { onFeedback: sendFeedback });
    if (!data.report || !(data.report.options || []).length) return result;
    const box = el("div");
    box.append(renderOptions(data.report, question), result);
    return box;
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
    if (pending) pending.abort();
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    pending = controller;
    button.textContent = "Cancel";
    button.classList.add("aiplugin-cancel");
    button.setAttribute("aria-label", "Cancel this question");
    status.className = "aiplugin-status";
    output.replaceChildren();
    const started = Date.now();
    const spinner = el("span", "aiplugin-spinner");
    spinner.setAttribute("aria-hidden", "true");
    const progress = el("span", "", "Looking up your data…");
    status.replaceChildren(spinner, progress);
    const timer = setInterval(function () {
      const seconds = Math.round((Date.now() - started) / 1000);
      progress.textContent = (seconds < 8 ? "Looking up your data… " : "Still working: the local AI can take up to a minute… ") + seconds + " s";
    }, 1000);
    emit("aiplugin:loading", { question });
    recent.splice(recent.indexOf(question) >= 0 ? recent.indexOf(question) : recent.length, 1);
    recent.unshift(question);
    recent.length = Math.min(recent.length, 5);
    try {
      const request = { workspace_id: workspace, question, page: pageContext() };
      if (options.actionId != null) {
        request.action_id = options.actionId;
        if (options.arguments) request.arguments = options.arguments;
        if (options.picked) request.picked = true;
      }
      let data = await authorizedFetch("/api/search", request, controller ? controller.signal : undefined);
      if (data.action === "call" && data.call) { // a learned report: make the app's own call now
        progress.textContent = "Running " + ((data.report && data.report.name) || "the report") + " in the app…";
        try {
          const callStarted = Date.now();
          const ran = await runLearnedCall(data.call, controller ? controller.signal : undefined);
          const notes = ran.truncated ? ["Showing the first " + ran.max + " rows, the most your administrator allows."] : [];
          data = Object.assign({}, data, { action: "results", rows: ran.rows, row_count: ran.rows.length, warnings: (data.warnings || []).concat(notes),
            duration_ms: (data.duration_ms || 0) + (Date.now() - callStarted) });
          sendOutcome(data.search_id, true, ran.rows.length, "");
        } catch (callError) {
          if (callError && callError.name === "AbortError") throw callError;
          sendOutcome(data.search_id, false, 0, callError && callError.message);
          const failure = new Error((callError && callError.message) || "The report could not be run.");
          failure.report = data.report;
          throw failure;
        }
      }
      status.replaceChildren();
      if (data.action === "navigate" && data.navigation) {
        status.textContent = data.answer || "Opening…";
        output.replaceChildren(renderSuggestions(data.suggestions, data.suggestions && data.suggestions.length ? "Other matches:" : ""));
        emit("aiplugin:result", { question, result: data });
        navigateTo(data.navigation.url, data.navigation.label);
        return data;
      }
      if (data.action === "message") {
        const optionsBar = data.report && (data.report.options || []).length ? renderOptions(data.report, question) : el("span");
        output.replaceChildren(el("p", "aiplugin-summary", data.answer || ""), optionsBar, renderChoices(data.choices, question),
          renderSuggestions(data.suggestions));
        emit("aiplugin:result", { question, result: data });
        return data;
      }
      if (draw) {
        if (target) {
          target.replaceChildren(withOptions(data, question));
          output.replaceChildren(el("p", "aiplugin-summary", data.answer || "Results"),
            el("div", "aiplugin-meta", "Results are shown on the page."));
        } else {
          output.replaceChildren(withOptions(data, question));
        }
      }
      emit("aiplugin:result", { question, result: data });
      return data;
    } catch (error) {
      if (error && error.name === "AbortError") {
        if (pending === null) { // cancelled by the user (a newer question supersedes silently)
          status.className = "aiplugin-status";
          status.replaceChildren(el("span", "", "Cancelled."));
          showWelcome();
        }
        throw error;
      }
      status.className = "aiplugin-status aiplugin-error";
      const message = error && error.message && !/failed to fetch|networkerror|load failed/i.test(error.message)
        ? error.message : "Could not reach " + assistantName + ". Check your connection and try again.";
      status.replaceChildren(el("span", "", message), chip("Try again", "", function () { search(question, options).catch(function () {}); }));
      if (error && error.report && (error.report.options || []).length) output.replaceChildren(renderOptions(error.report, question));
      emit("aiplugin:error", { question, message: message });
      throw error;
    } finally {
      clearInterval(timer);
      if (pending === controller || pending === null) {
        pending = null;
        button.textContent = "Ask";
        button.classList.remove("aiplugin-cancel");
        button.removeAttribute("aria-label");
      }
    }
  }

  let pending = null; // the AbortController of the question being answered
  function askFromInput() { search(input.value).catch(function () { /* shown in the status line */ }); }
  button.addEventListener("click", function () {
    if (pending) { const running = pending; pending = null; running.abort(); return; }
    askFromInput();
  });
  input.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); askFromInput(); } });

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

  // ---------- learning the app's reports from real use (data-learn="true") ----------
  // When the app loads a report (an API call whose JSON response holds rows), remember how it asked for
  // it: the route, the options the user chose and the form controls they came from (label, choices),
  // where the rows are, their column names and types, and the table the page drew (header rows, labels,
  // column order). Row values are never sent. Options with secret-looking names are dropped, and
  // anti-forgery tokens are sent by name only. An admin approves each learned report before use.
  if (learnReports) {
    const SECRET = /pass|pwd|secret|token|auth(?!or)|sessionid|session_id|jsessionid|phpsessid|signature|otp|\bpin\b|cvv|card.?num|ssn|api.?key|private/i;
    const PAGE_TOKEN = /csrf|xsrf|verificationtoken|antiforgery/i;
    const UNSAFE_ROUTE = /log.?in|log.?out|sign.?in|sign.?out|password|token|oauth|\/auth\b|session/i;
    const UNSAFE_POST = /create|add(?![a-z]*ress)|insert|save|update|edit|delete|remove|upload|import|approve|reject|submit|send|pay|transfer|cancel|register/i;
    const apiOrigin = new URL(api, window.location.href).origin;
    const tokenRoute = new URL(script.dataset.tokenUrl || "/api/aiplugin/token", window.location.href).href.split("?")[0];
    const queue = [];
    const recentKeys = new Map();
    let flushTimer = null;
    let lastClick = null;

    document.addEventListener("click", function (event) {
      const target = event.target && event.target.closest ? event.target.closest("button, a, [role=button], input[type=submit], input[type=button]") : null;
      if (!target || target.closest(".aiplugin-panel, .aiplugin-launcher")) return;
      const text = (target.innerText || target.value || target.getAttribute("aria-label") || target.title || "").replace(/\s+/g, " ").trim();
      lastClick = { text: text.slice(0, 120), at: Date.now() };
    }, true);
    const recentLabel = () => lastClick && Date.now() - lastClick.at < 5000 ? lastClick.text : "";
    const cellText = node => (node.innerText || node.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120);

    function headerMap(raw) {
      const out = {};
      try { new Headers(raw || {}).forEach(function (value, key) { out[key.toLowerCase()] = value; }); } catch (_) { /* unusual headers */ }
      return out;
    }
    function jsonEntries(node, prefix, out, depth) {
      Object.keys(node || {}).slice(0, 60).forEach(function (key) {
        const value = node[key], name = prefix ? prefix + "." + key : key;
        if (value && typeof value === "object" && !Array.isArray(value)) { if (depth < 3) jsonEntries(value, name, out, depth + 1); }
        else if (!Array.isArray(value)) out.push([name, value == null ? "" : String(value), typeof value === "number" ? "number" : typeof value === "boolean" ? "boolean" : "string"]);
      });
      return out;
    }
    function parseBody(body, contentType) {
      const none = { kind: "", entries: [] };
      if (body == null) return none;
      if (typeof URLSearchParams !== "undefined" && body instanceof URLSearchParams) return { kind: "form", entries: Array.from(body.entries()) };
      if (typeof FormData !== "undefined" && body instanceof FormData) return { kind: "form", entries: Array.from(body.entries()).filter(entry => typeof entry[1] === "string") };
      if (typeof body !== "string") return none;
      const text = body.trim();
      if (text.charAt(0) === "{") { try { return { kind: "json", entries: jsonEntries(JSON.parse(text), "", [], 0) }; } catch (_) { return none; } }
      if (/x-www-form-urlencoded/i.test(contentType || "") || /^[^=&\s{[]+=[^&]*(&|$)/.test(text)) return { kind: "form", entries: Array.from(new URLSearchParams(text).entries()) };
      return none;
    }
    /** A report-like request worth learning, or null: GET/POST on this site (or an allowed API host),
     * not the assistant's own calls, not sign-in or token routes, not a POST that changes data. */
    function describeRequest(method, rawUrl, body, headers) {
      let url;
      try { url = new URL(String(rawUrl), window.location.href); } catch (_) { return null; }
      method = String(method || "GET").toUpperCase();
      if (method !== "GET" && method !== "POST") return null;
      const bare = url.href.split("?")[0];
      if (url.origin === apiOrigin || bare === tokenRoute || bare === telemetryUrl) return null;
      const site = url.origin === window.location.origin ? "" : (url.protocol === "https:" && learnOrigins.indexOf(url.host.toLowerCase()) >= 0 ? url.host.toLowerCase() : null);
      if (site === null || UNSAFE_ROUTE.test(url.pathname) || (method === "POST" && UNSAFE_POST.test(url.pathname))) return null;
      return {
        method, url, site, label: recentLabel(), ajax: /xmlhttprequest/i.test(headers["x-requested-with"] || ""),
        body: Promise.resolve(body).then(value => parseBody(value, headers["content-type"])).catch(() => ({ kind: "", entries: [] }))
      };
    }
    function labelOf(control) {
      let text = control.labels && control.labels.length ? control.labels[0].innerText : "";
      if (!text) text = control.getAttribute("aria-label") || "";
      if (!text && control.getAttribute("aria-labelledby")) {
        const ref = document.getElementById(control.getAttribute("aria-labelledby").split(" ")[0]);
        text = ref ? ref.innerText : "";
      }
      if (!text) text = control.getAttribute("placeholder") || control.title || "";
      if (!text && control.previousElementSibling && /^(LABEL|SPAN|B|STRONG|DIV)$/.test(control.previousElementSibling.tagName)) text = control.previousElementSibling.innerText;
      const cell = control.closest("td");
      if (!text && cell && cell.previousElementSibling) text = cell.previousElementSibling.innerText; // table-based legacy forms
      return String(text || "").replace(/\s+/g, " ").replace(/[:*]\s*$/, "").trim().slice(0, 120);
    }
    /** The form control an option value came from: its label and, for a dropdown, its choices. */
    function controlFor(name, value) {
      const leaf = name.split(".").pop().replace(/\[\d*\]$/, "");
      const skip = ["password", "hidden", "file", "submit", "button", "image", "reset"];
      const controls = Array.from(document.querySelectorAll("select, input, textarea"))
        .filter(c => !c.closest(".aiplugin-panel") && skip.indexOf((c.type || "").toLowerCase()) < 0);
      const same = id => !!id && (id === name || id.toLowerCase() === leaf.toLowerCase());
      let control = controls.find(c => same(c.name) || same(c.id));
      if (!control && value !== "") {
        const byValue = controls.filter(c => c.tagName === "SELECT" ? c.value === value : c.type === "date" && c.value === value);
        if (byValue.length === 1) control = byValue[0];
      }
      if (!control) return null;
      const type = (control.type || "").toLowerCase();
      const kind = control.tagName === "SELECT" ? "select" : /^(date|datetime-local|month)$/.test(type) ? "date" : type === "number" ? "number"
        : type === "checkbox" ? "checkbox" : type === "radio" ? "radio" : "text";
      const found = { control: kind, label: labelOf(control) };
      if (kind === "select") found.choices = Array.from(control.options).slice(0, 500)
        .map(o => [String(o.value).slice(0, 120), ((o.text || "").replace(/\s+/g, " ").trim() || String(o.value)).slice(0, 120)]);
      return found;
    }
    function findRows(json) {
      const isRows = list => Array.isArray(list) && list.length > 0 && list.slice(0, 5).every(item => item && typeof item === "object");
      if (isRows(json)) return { rows: json, path: "" };
      let best = null;
      (function walk(node, path, depth) {
        if (!node || typeof node !== "object" || Array.isArray(node) || depth > 3) return;
        Object.keys(node).slice(0, 50).forEach(function (key) {
          const value = node[key], here = path ? path + "." + key : key;
          if (isRows(value)) { if (!best || value.length > best.rows.length) best = { rows: value, path: here }; }
          else walk(value, here, depth + 1);
        });
      })(json, "", 0);
      return best;
    }
    function typeOf(values) {
      const present = values.filter(v => !blank(v));
      if (!present.length) return "text";
      if (present.every(v => typeof v === "boolean")) return "boolean";
      if (present.every(v => typeof v === "number" || (typeof v === "string" && v.length < 16 && /^-?\d+(\.\d+)?$/.test(v)))) return "number";
      if (present.every(v => typeof v === "string" && /^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/.test(v))) return "date";
      return "text";
    }
    /** Does a table cell show this value? Equal text, the same number however formatted ("1,200.00" and
     * 1200), or the same day however written (2025-11-03 and 03/11/2025 or 3 Nov 2025). */
    function sameCell(text, value) {
      const a = String(text || "").replace(/\s+/g, " ").trim().toLowerCase(), b = String(value == null ? "" : value).trim().toLowerCase();
      if (!a || !b) return false;
      if (a === b) return true;
      const ymd = /^(\d{4})-(\d{2})-(\d{2})/.exec(b);
      if (ymd) {
        const want = ymd[1] + ymd[2] + ymd[3];
        const dmy = /^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})/.exec(a);
        if (dmy) return [dmy[3] + dmy[2].padStart(2, "0") + dmy[1].padStart(2, "0"), dmy[3] + dmy[1].padStart(2, "0") + dmy[2].padStart(2, "0")].indexOf(want) >= 0;
        const parsed = /[a-z]{3}/.test(a) ? new Date(Date.parse(a)) : null;
        return !!parsed && !isNaN(parsed.getTime()) && parsed.getFullYear() + String(parsed.getMonth() + 1).padStart(2, "0") + String(parsed.getDate()).padStart(2, "0") === want;
      }
      const number = typeof value === "number" ? value : (/^-?\d+(\.\d+)?$/.test(b) ? Number(b) : null);
      if (number === null || !/^[^a-z]*[\d][^a-z]*$/i.test(a.replace(/[a-z]{1,3}\b/gi, ""))) return false;
      const shown = Number(a.replace(/[^\d.\-]/g, ""));
      return !isNaN(shown) && Math.abs(shown - number) < 0.005 + Math.abs(number) * 1e-9;
    }
    function headerGrid(headRows) { // expand rowSpan/colSpan so every column knows its header cells
      const grid = [];
      headRows.forEach(function (tr, r) {
        grid[r] = grid[r] || [];
        let c = 0;
        Array.from(tr.cells).forEach(function (cell) {
          while (grid[r][c]) c++;
          for (let dr = 0; dr < (cell.rowSpan || 1); dr++) {
            for (let dc = 0; dc < (cell.colSpan || 1); dc++) { grid[r + dr] = grid[r + dr] || []; grid[r + dr][c + dc] = cell; }
          }
          c += cell.colSpan || 1;
        });
      });
      return grid;
    }
    function titleNear(table) {
      if (table.caption && cellText(table.caption)) return cellText(table.caption);
      let node = table;
      for (let depth = 0; node && depth < 6; depth++, node = node.parentElement) {
        let sibling = node.previousElementSibling;
        for (let i = 0; sibling && i < 6; i++, sibling = sibling.previousElementSibling) {
          const heading = /^H[1-4]$/.test(sibling.tagName) ? sibling : sibling.querySelector && sibling.querySelector("h1, h2, h3, h4, .card-title, .panel-title, legend");
          if (heading && cellText(heading)) return cellText(heading);
        }
      }
      return "";
    }
    /** The table on the page that shows these rows: header rows, and per column the key, label and group. */
    function findLayout(rows, keys) {
      let best = null;
      document.querySelectorAll("table").forEach(function (table) {
        if (table.closest(".aiplugin-panel, .aiplugin-result") || !table.offsetParent) return;
        const all = Array.from(table.rows);
        let head = table.tHead ? Array.from(table.tHead.rows) : [];
        if (!head.length && all.length && Array.from(all[0].cells).every(c => c.tagName === "TH")) head = [all[0]];
        const body = all.filter(tr => head.indexOf(tr) < 0 && !(tr.parentNode && tr.parentNode.tagName === "TFOOT")
          && Array.from(tr.cells).some(c => c.tagName === "TD")).slice(0, 12);
        if (!body.length) return;
        const grid = headerGrid(head);
        const width = Math.max(grid.length ? grid[grid.length - 1].length : 0, ...body.map(tr => tr.cells.length));
        const used = new Set(), columnKeys = [];
        for (let c = 0; c < width; c++) {
          const texts = body.map(tr => tr.cells[c] ? tr.cells[c].innerText : "").filter(t => String(t).trim());
          let pick = null, pickHits = 0;
          if (texts.length) keys.forEach(function (key) {
            if (used.has(key)) return;
            const values = rows.map(row => row[key]).filter(v => !blank(v));
            const hits = texts.filter(t => values.some(v => sameCell(t, v))).length;
            if (hits / texts.length >= 0.6 && hits > pickHits) { pick = key; pickHits = hits; }
          });
          if (pick) used.add(pick);
          columnKeys.push(pick);
        }
        const mapped = columnKeys.filter(Boolean).length;
        if (mapped < Math.min(2, keys.length) || mapped / width < 0.5 || (best && mapped <= best.mapped)) return;
        const last = grid.length - 1, labels = [], groups = [];
        for (let c = 0; c < width; c++) {
          const leaf = last >= 0 ? grid[last][c] : null, above = last >= 1 ? grid[last - 1][c] : null;
          labels.push(leaf ? cellText(leaf) : "");
          groups.push(above && above !== leaf ? cellText(above) : "");
        }
        best = { mapped, layout: { title: titleNear(table).slice(0, 160),
          headers: head.slice(-4).map(tr => Array.from(tr.cells).slice(0, 80).map(cell => ({ text: cellText(cell), span: Math.min(80, cell.colSpan || 1), rows: Math.min(4, cell.rowSpan || 1) }))),
          keys: columnKeys.slice(0, 80), labels: labels.slice(0, 80), groups: groups.slice(0, 80) } };
      });
      return best ? best.layout : null;
    }
    function queueObservation(observation) {
      const key = observation.method + " " + observation.route + "?" + observation.params.map(p => p.name + "=" + p.value).join("&");
      const now = Date.now();
      if (recentKeys.get(key) > now - 15000) return; // the same report with the same options, just reloaded
      if (recentKeys.size > 200) recentKeys.clear();
      recentKeys.set(key, now);
      queue.push(observation);
      if (queue.length >= 10) flushObservations(false);
      else if (!flushTimer) flushTimer = setTimeout(function () { flushTimer = null; flushObservations(false); }, 4000);
    }
    function flushObservations(leaving) {
      if (!queue.length) return;
      const batch = queue.splice(0, 20);
      getToken(false).then(function (value) {
        return fetch(api + "/api/actions/observe", { method: "POST", keepalive: !!leaving,
          headers: { "Content-Type": "application/json", Authorization: "Bearer " + value },
          body: JSON.stringify({ workspace_id: workspace, observations: batch }) });
      }).catch(function () { /* learning is best effort and never disturbs the app */ });
    }
    window.addEventListener("pagehide", function () { flushObservations(true); });
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") flushObservations(true); });

    function learnFrom(request, json) {
      const found = findRows(json);
      if (!found) return;
      const rows = found.rows.slice(0, 50).map(flattenRow);
      const keys = [];
      rows.forEach(row => Object.keys(row).forEach(key => { if (keys.indexOf(key) < 0 && keys.length < 80) keys.push(key); }));
      const fields = keys.map(key => ({ key: key.slice(0, 120), type: typeOf(rows.map(row => row[key])) }));
      request.body.then(function (body) {
        const raw = [];
        request.url.searchParams.forEach((value, name) => raw.push([name, value, "query", ""]));
        body.entries.forEach(entry => raw.push([entry[0], entry[1], "body", entry[2] || ""]));
        const params = [];
        raw.forEach(function (entry) {
          const name = String(entry[0]).slice(0, 120);
          if (!name || params.length >= 40 || params.some(p => p.name === name)) return;
          if (PAGE_TOKEN.test(name)) { params.push({ name, location: entry[2], value: "" }); return; } // by name only
          if (SECRET.test(name)) return;
          const value = String(entry[1] == null ? "" : entry[1]).slice(0, 200);
          const item = Object.assign({ name, location: entry[2], value }, controlFor(name, value) || {});
          if (entry[3]) item.json_type = entry[3];
          params.push(item);
        });
        const page = (window.location.pathname + (window.location.hash.indexOf("#/") === 0 ? window.location.hash.split("?")[0] : "")).slice(0, 300);
        const send = layout => queueObservation({ method: request.method, route: request.url.pathname.slice(0, 500), origin: request.site,
          body_kind: body.kind, headers: request.ajax ? { "X-Requested-With": "XMLHttpRequest" } : {}, params, rows_path: found.path,
          row_count: found.rows.length, fields, layout, label: request.label, page, title: document.title.slice(0, 200) });
        // Let the page draw its table first (and look once more for slow pages).
        setTimeout(function () {
          const layout = findLayout(rows, keys);
          if (layout) send(layout);
          else setTimeout(function () { send(findLayout(rows, keys)); }, 1600);
        }, 900);
      });
    }

    const fetchBefore = window.fetch;
    window.fetch = function (input, init) {
      let request = null;
      if (replayDepth === 0) {
        try {
          const isRequest = typeof Request !== "undefined" && input instanceof Request;
          const method = (init && init.method) || (isRequest ? input.method : "GET");
          const headers = headerMap((init && init.headers) || (isRequest ? input.headers : null));
          const body = init && init.body !== undefined ? init.body : (isRequest && String(method).toUpperCase() === "POST" ? input.clone().text() : null);
          request = describeRequest(method, isRequest ? input.url : input, body, headers);
        } catch (_) { request = null; }
      }
      const result = fetchBefore.apply(this, arguments);
      if (request) result.then(function (response) {
        if (!response.ok || (response.headers.get("content-type") || "").indexOf("json") < 0) return;
        response.clone().json().then(json => learnFrom(request, json)).catch(function () {});
      }, function () {});
      return result;
    };
    const learnOpen = XMLHttpRequest.prototype.open, learnSend = XMLHttpRequest.prototype.send;
    const learnHeader = XMLHttpRequest.prototype.setRequestHeader;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__aipluginLearn = { method: method, url: url, headers: {} };
      return learnOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.setRequestHeader = function (name, value) {
      if (this.__aipluginLearn && /^(x-requested-with|content-type)$/i.test(name)) this.__aipluginLearn.headers[String(name).toLowerCase()] = String(value);
      return learnHeader.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function (body) {
      const info = this.__aipluginLearn;
      let request = null;
      if (info && replayDepth === 0) { try { request = describeRequest(info.method, info.url, body, info.headers); } catch (_) { request = null; } }
      if (request) this.addEventListener("load", function () {
        if (this.status < 200 || this.status >= 300 || (this.getResponseHeader("content-type") || "").indexOf("json") < 0) return;
        let json = null;
        try { json = this.responseType === "json" ? this.response : (this.responseType === "" || this.responseType === "text") ? JSON.parse(this.responseText) : null; } catch (_) { json = null; }
        if (json) learnFrom(request, json);
      }, { once: true });
      return learnSend.apply(this, arguments);
    };
  }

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
