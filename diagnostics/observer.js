// Diagnostics for the isolated public HA demo. No access to storage or HA data.
(function (w, d) {
  "use strict";
  if (w.location.origin !== "http://127.0.0.1:8123") return;

  var seq = 0, seen = Object.create(null), pending = [], started = Date.now();
  var errorCount = 0, lastState = "", lastTime = 0;

  function clean(value) {
    return String(value).replace(/https?:\/\/[^ \t\n]+/gi, "URL")
      .replace(/[^\w .=:(),+-]/g, "_").slice(0, 168);
  }
  function image(url) {
    try {
      var img = new Image();
      img.__violetDiagnostic = true;
      pending.push(img);
      img.src = url;
    } catch (_) {}
  }
  function report(kind, detail) {
    try {
      var msg = clean(detail);
      if (seq >= 40 || seen[kind + ":" + msg]) return;
      seen[kind + ":" + msg] = true;
      var url = "/__violet_diag__/" + (++seq) + "/" + kind + "/" + encodeURIComponent(msg || "empty");
      try {
        var req = new XMLHttpRequest();
        req.open("GET", url, true);
        req.onerror = function () { image(url); };
        req.send();
      } catch (_) { image(url); }
    } catch (_) {}
  }
  function describe(reason) {
    try {
      if (reason && reason.message) return (reason.name || "Error") + ": " + reason.message;
      return typeof reason === "string" ? reason : typeof reason;
    } catch (_) { return "unreadable error"; }
  }
  function failure(kind, detail) {
    if (errorCount++ < 10) report(kind, detail);
  }
  function leaf(url) {
    var name = String(url || "").split(/[?#]/)[0].split("/").pop();
    return /^[a-z0-9_.-]{1,70}\.(?:js|mjs|css|woff2|svg|html)$/i.test(name) ? name : "document";
  }

  // Install listeners before the first modulepreload and before any HA script.
  w.addEventListener("error", function (ev) {
    if (ev.target && ev.target.__violetDiagnostic) return;
    if (ev.message || ev.error) {
      failure("error", leaf(ev.filename) + ":" + (ev.lineno || 0) + ":" + (ev.colno || 0)
        + " " + (ev.error ? describe(ev.error) : ev.message));
    } else if (ev.target && /^(?:script|link)$/i.test(ev.target.localName || "")) {
      failure("resource", ev.target.localName + " " + leaf(ev.target.src || ev.target.href));
    }
  }, true);
  w.addEventListener("unhandledrejection", function (ev) {
    failure("rejection", describe(ev.reason));
  });
  w.__violetObserve = function (promise) {
    return promise.then(function (module) {
      report("module", "main resolved");
      return module;
    }, function (reason) {
      report("module_error", describe(reason));
      throw reason;
    });
  };
  w.__violetReport = report;

  function apiChecks() {
    var miss = [];
    var probes = ["Array.prototype.findLast", "URL.canParse", "Promise.allSettled",
      "customElements.define", "customElements.whenDefined", "Element.prototype.attachShadow",
      "CSSStyleSheet.prototype.replaceSync", "ResizeObserver", "MutationObserver",
      "matchMedia", "requestAnimationFrame", "queueMicrotask", "getComputedStyle",
      "Intl.DateTimeFormat", "Intl.NumberFormat", "Intl.RelativeTimeFormat",
      "Intl.PluralRules", "WebSocket", "indexedDB", "navigator.serviceWorker"];
    for (var i = 0; i < probes.length; i++) {
      var value = w, parts = probes[i].split(".");
      try {
        for (var j = 0; j < parts.length; j++) value = value[parts[j]];
        if (value == null) miss.push(probes[i]);
      } catch (_) { miss.push(probes[i]); }
    }
    if (!("adoptedStyleSheets" in d)) miss.push("document.adoptedStyleSheets");
    if (!miss.length) report("apis", "all probes present");
    for (var k = 0; k < miss.length; k += 4) report("missing", miss.slice(k, k + 4).join(","));
  }

  function visible(el) {
    var box = el.getBoundingClientRect(), css = w.getComputedStyle(el);
    return box.width > 0 && box.height > 0 && box.bottom > 0 && box.right > 0 &&
      box.left < w.innerWidth && box.top < w.innerHeight &&
      css.display !== "none" && css.visibility !== "hidden" && css.opacity !== "0";
  }
  // Traverse only the demo's open DOM and open shadow trees. A registered
  // custom element alone does not establish that HA rendered a dashboard.
  function inspect() {
    var demo = d.querySelector("ha-demo"), launch = !!d.getElementById("ha-launch-screen");
    var todo = demo ? [[demo, 0, false]] : [], n = 0;
    var main = false, root = false, view = false, failed = false, cards = 0;
    while (todo.length && n++ < 7000) {
      var item = todo.pop(), el = item[0], level = item[1], error = item[2], tag = el.localName;
      if (tag === "home-assistant-main") { level = 1; main = true; }
      if (level >= 1 && tag === "hui-root") { level = 2; root = true; }
      if (level >= 2 && tag === "hui-view") { level = 3; view = true; }
      if (tag === "hui-error-card" || tag === "hui-error") { failed = true; error = true; }
      if (level === 3 && !error && tag === "ha-card" && visible(el)) cards++;
      var child;
      for (child = el.firstElementChild; child; child = child.nextElementSibling)
        todo.push([child, level, error]);
      if (el.shadowRoot) {
        for (child = el.shadowRoot.firstElementChild; child; child = child.nextElementSibling)
          todo.push([child, level, error]);
      }
    }
    var upgraded = !!(w.customElements && w.customElements.get("ha-demo"));
    var state = "defined=" + +upgraded + " main=" + +main + " root=" + +root + " view=" + +view +
      " visibleCard=" + +(cards > 0) + " launch=" + +launch + " errorCard=" + +failed +
      " truncated=" + +(todo.length > 0);
    if (state !== lastState) { report("dom", state); lastState = state; }
    if (upgraded && !launch && cards > 0 && !failed && !todo.length) {
      report("dashboard", "visible HA card in hui-view and launch removed");
      return;
    }
    var elapsed = Date.now() - started;
    if (elapsed - lastTime > 30000) {
      report("waiting", "elapsed_s=" + Math.floor(elapsed / 1000));
      lastTime = elapsed;
    }
    if (elapsed < 240000) w.setTimeout(tick, elapsed < 12000 ? 800 : 3000);
  }
  function tick() {
    try { inspect(); } catch (e) { report("probe_error", describe(e)); }
  }
  function parsed() {
    try {
      report("gate", "ua=" + +w.__violetUA + " findLast=" + +("findLast" in Array.prototype) +
        " isModern=" + String(w.isModern) + " latestJS=" + String(w.latestJS));
      apiChecks();
    } catch (e) { report("probe_error", describe(e)); }
    tick();
  }
  // Schedule after the parser reaches the end of the unmodified boot sequence.
  // Do not wait indefinitely for a pending module to unblock DOMContentLoaded.
  w.__violetParsed = parsed;
  report("start", "observer installed");
})(window, document);
