// Tests the real page script against the mock server's state machine, with
// in-memory DOM and WebSocket doubles. No sockets, network or host rendering.
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const {execFileSync} = require("node:child_process");
const script = fs.readFileSync(__dirname + "/index.html", "utf8").split("<script>")[1].split("</script>")[0];

function replies(commands) {
  const code = [
    "from server import Demo",
    "import json, sys",
    "session = Demo('unit')",
    "session.log = lambda event: None",
    "for command in json.load(sys.stdin): out = session.receive(command)",
    "print(json.dumps(out))"
  ].join("\n");
  return JSON.parse(execFileSync("python3", ["-B", "-c", code],
    {input:JSON.stringify(commands), encoding:"utf8", cwd:__dirname}));
}
function setup(options={}) {
  const ids = ["toggle","state","link","note","last","sub"];
  const nodes = Object.fromEntries(ids.map(id => [id, {
    disabled:true, attrs:{}, textContent:"",
    setAttribute(k,v) { this.attrs[k] = v; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(type, fn) { this[type] = fn; }
  }]));
  let socket;
  const requests = [];
  class WebSocket {
    constructor(url) { socket = this; this.url = url; }
    send(str) { requests.push(JSON.parse(str)); }
    close() { this.closed = true; }
  }
  const context = {
    WebSocket:options.noWebSocket ? undefined : WebSocket,
    location:{origin:options.origin || "http://127.0.0.1:8123"},
    document:{getElementById:id => nodes[id]}, setTimeout:() => 1, clearTimeout:() => {}
  };
  vm.runInNewContext(script, context);
  function deliver(msg) { socket.onmessage({data:JSON.stringify(msg)}); }
  function respond() { replies(requests).forEach(deliver); }
  function signIn() {
    deliver({type:"auth_required",ha_version:"mock"});
    respond();
    respond();
    respond();
  }
  return {socket,nodes,requests,deliver,respond,signIn,click:trusted => nodes.toggle.click({isTrusted:trusted})};
}
test("limited to the guest origin with an available WebSocket API", () => {
  assert.equal(setup({origin:"http://127.0.0.1:8124"}).socket,undefined);
  const p = setup({noWebSocket:true});
  assert.equal(p.nodes.note.textContent,"WebSocket is unavailable.");
  assert.equal(p.nodes.toggle.disabled,true);
});
test("fake sign-in and subscription only enable a trusted tap", () => {
  const p = setup();
  assert.equal(p.socket.url,"ws://127.0.0.1:8123/api/websocket");
  p.click(true);
  assert.equal(p.requests.length,0);
  p.signIn();
  assert.deepEqual(p.requests.map(r => r.type),["auth","get_states","subscribe_events"]);
  assert.equal(p.nodes.toggle.disabled,false);
  assert.equal(p.nodes.toggle.attrs["data-state"],"off");
  p.click(false);
  assert.equal(p.requests.length,3);
});
test("event and result in either order must agree with the readback before the UI commits", () => {
  const p = setup();
  p.signIn();
  for (const reverse of [false,true]) {
    const previous = reverse ? "on" : "off";
    const next = reverse ? "off" : "on";
    p.click(true);
    p.click(true);
    assert.equal(p.requests.at(-1).type,"call_service");
    assert.equal(p.nodes.toggle.disabled,true);
    let responses = replies(p.requests);
    if (reverse) responses.reverse();
    p.deliver(responses[0]);
    assert.equal(p.nodes.toggle.attrs["data-state"],previous);
    assert.equal(p.requests.at(-1).type,"call_service");
    p.deliver(responses[1]);
    assert.equal(p.requests.at(-1).type,"get_states");
    p.respond();
    assert.equal(p.nodes.toggle.attrs["data-state"],previous);
    assert.equal(p.requests.at(-1).type,"ping");
    p.respond();
    assert.equal(p.nodes.toggle.attrs["data-state"],next);
    assert.equal(p.nodes.last.textContent,previous+" → "+next);
    assert.equal(p.nodes.toggle.disabled,false);
  }
  assert.deepEqual(p.requests.slice(1).map(x=>x.id),[1,2,3,4,5,6,7,8]);
});
test("wrong subscription, unrelated lamp, failed action, conflicting state, closed transport all fail", () => {
  for (const condition of ["subscription","entity","result","readback","closed"]) {
    const p = setup();
    p.signIn();
    p.click(true);
    const [event,result] = replies(p.requests);
    if (condition === "subscription") event.id++;
    if (condition === "entity") event.event.data.entity_id="light.not_in_demo";
    if (condition === "result") result.success=false;
    if (condition === "closed") p.socket.onclose();
    else p.deliver(event);
    if (!p.socket.closed) p.deliver(result);
    if (condition === "readback") {
      const [read] = replies(p.requests);
      read.result[0].state = "off";
      p.deliver(read);
    }
    assert.equal(p.nodes.toggle.disabled,true);
    assert.equal(p.nodes.state.textContent,"Error");
    assert.equal(p.nodes.toggle.attrs["data-state"],undefined);
  }
});
