// Pure JS tests for the added instrumentation. No browser and no network.
const { execFileSync } = require("node:child_process");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const test = require("node:test");
const html = execFileSync("python3", ["-B", "-c", [
  "from build import instrument, LAB",
  "print(instrument((LAB/'src/demo/index.html').read_text()))"
].join("\n")], {cwd: __dirname, encoding: "utf8"});
const scripts = Array.from(html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g), m => m[1]);
const observer = scripts.find(s => s.includes("function report("));
const ua = scripts.find(s => s.includes("var isModern="));
const loadMain = scripts.find(s => s.includes("__violetObserve(import("));
const tail = scripts.find(s => s.includes("window.__violetUA="));

function tag(localName, child=null, shown=true) {
  return {
    localName, shadowRoot: {firstElementChild: child},
    getBoundingClientRect: () => ({
      top: 0, left: 0, right: 100, bottom: 100, width: shown ? 100 : 0, height: 100
    })
  };
}
function page(options={}) {
  const events = [], handlers = {}, timers = [];
  const document = {
    querySelector: () => options.demo || tag("ha-demo"),
    getElementById: () => options.launch ? {} : null,
    adoptedStyleSheets: []
  };
  const context = vm.createContext({
    document, location: {origin: options.origin || "http://127.0.0.1:8123"},
    navigator: {userAgent: options.ua || "Mozilla/5.0 Chrome/136.0.0.0 Safari/537.36"},
    innerWidth: 720, innerHeight: 1600, getComputedStyle: () => ({opacity: "1"}),
    customElements: {get: () => options.defined ? function App() {} : null},
    XMLHttpRequest: class {
      open(method, url) { assert.equal(method, "GET"); this.url = url; }
      send() {
        const parsed = decodeURIComponent(this.url);
        assert.match(parsed, /^\/__violet_diag__\/\d+\/\w+\/[\w .=:(),+-]{1,168}$/);
        events.push(parsed.split("/").slice(3).join(" "));
      }
    },
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setTimeout: fn => timers.push(fn),
    fakeImport: () => {
      if (options.onImport) options.onImport();
      return Promise.resolve({});
    }
  });
  context.window = context;
  if (options.noFindLast) vm.runInContext("delete Array.prototype.findLast;", context);
  vm.runInContext(observer, context);
  if (!options.origin) {
    vm.runInContext(ua, context);
    vm.runInContext(loadMain.replace('import("', 'fakeImport("'), context);
    vm.runInContext(tail, context);
  }
  return {events, handlers, timers, context};
}
function dashboard(shown = true, fail = false) {
  const card = tag("ha-card", null, shown);
  return tag("ha-demo", tag("home-assistant-main", tag("hui-root", tag("hui-view",
    fail ? tag("hui-error-card", card) : tag("hui-tile-card", card)))));
}

test("all scripts parse, observer precedes preload, exact origin only", () => {
  scripts.forEach(s => new vm.Script(s));
  assert.ok(html.indexOf("function report(") < html.indexOf('rel="modulepreload"'));
  assert.deepEqual(page({origin:"http://127.0.0.1:8124"}).events, []);
});
test("pinned UA gate stays in control and captures capability gaps", () => {
  let imports = 0;
  const onImport = () => { imports++; };
  const unsupported = page({ua: "Ladybird/1.0", onImport});
  assert.ok(unsupported.events.includes("gate ua=0 findLast=1 isModern=false latestJS=undefined"));
  const missing = page({noFindLast: true, onImport});
  assert.ok(missing.events.includes("gate ua=1 findLast=0 isModern=false latestJS=undefined"));
  assert.ok(missing.events.some(s => s.startsWith("missing Array.prototype.findLast")));
  assert.equal(imports, 0);
});
test("observed import preserves success and rejection, globals are captured and sanitized", async () => {
  let imports = 0;
  const {context, handlers, events} = page({onImport: () => { imports++; }});
  await Promise.resolve();
  assert.equal(imports, 1);
  assert.ok(events.includes("module main resolved"));
  const error = new TypeError("URL.canParse is not a function");
  await assert.rejects(context.__violetObserve(Promise.reject(error)), e => e === error);
  assert.ok(events.includes("module_error TypeError: URL.canParse is not a function"));
  handlers.error({error, filename:"http://127.0.0.1:8123/entry.js?private", lineno:8, colno:4});
  handlers.unhandledrejection({reason: "failed at https://example.test/private?key"});
  assert.ok(events.includes("error entry.js:8:4 TypeError: URL.canParse is not a function"));
  assert.ok(events.includes("rejection failed at URL"));
  assert.equal(events.join("").includes("private"), false);
});
test("card readiness needs a live demo tree, nonzero card, absent launch and no error card", () => {
  const fail = [
    {demo: dashboard(), defined:false}, {demo:dashboard(), defined:true, launch:true},
    {demo:dashboard(false), defined:true}, {demo:dashboard(true, true), defined:true},
    {demo:tag("ha-demo", tag("ha-card")), defined:true}, {defined:true}
  ];
  for (const opts of fail)
    assert.ok(!page(opts).events.some(s => s.startsWith("dashboard ")));
  const opts = {demo:dashboard(), defined:true, launch:true};
  const {timers, events} = page(opts);
  opts.launch = false;
  timers[0]();
  assert.equal(events.filter(s => s.startsWith("dashboard ")).length, 1);
});
