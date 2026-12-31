(function (global) {
  "use strict";
  const self = document.currentScript && document.currentScript.src;
  const home = self ? new URL(self, global.location.href).origin : "http://localhost:8002";
  const cfg = Object.assign({ endpoint: home + "/api/telemetry/events", sampleRate: 1 }, global.AiPluginConfig || {});
  const safeMethods = new Set(["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]);
  function routeOf(url) {
    try { const u = new URL(url, global.location.href); return u.origin === global.location.origin ? u.pathname : u.host + u.pathname; }
    catch (_) { return "unknown"; }
  }
  function send(event) {
    if (Math.random() > cfg.sampleRate) return;
    const payload = JSON.stringify({ workspace_id: cfg.workspace, events: [Object.assign({ occurred_at: new Date().toISOString(), page: global.location.pathname }, event)] });
    if (!cfg.workspace) return;
    if (navigator.sendBeacon) navigator.sendBeacon(cfg.endpoint, new Blob([payload], { type: "application/json" }));
    else fetch(cfg.endpoint, { method: "POST", mode: "cors", keepalive: true, headers: { "Content-Type": "application/json" }, body: payload }).catch(function () {});
  }
  const originalFetch = global.fetch;
  global.fetch = function (input, init) {
    const url = typeof input === "string" ? input : input.url;
    const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    const started = performance.now();
    return originalFetch.apply(this, arguments).then(function (response) {
      if (safeMethods.has(method)) send({ type: "api_request", method, route: routeOf(url), status: response.status, duration_ms: Math.round(performance.now() - started) });
      return response;
    }, function (error) {
      if (safeMethods.has(method)) send({ type: "api_request", method, route: routeOf(url), status: 0, failed: true, duration_ms: Math.round(performance.now() - started) });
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
      if (safeMethods.has(request.method)) send({ type: "api_request", method: request.method, route: routeOf(request.url), status: this.status || 0, failed: this.status === 0, duration_ms: Math.round(performance.now() - started) });
    }, { once: true });
    return xhrSend.apply(this, arguments);
  };
  global.AiPluginMonitor = {
    track: function (eventName, metadata) { send({ type: "custom", event: String(eventName).slice(0, 80), metadata: metadata || {} }); },
    identify: function () { /* Identity must be established by the host server, never from JS. */ },
    version: "0.1.0"
  };
})(window);
