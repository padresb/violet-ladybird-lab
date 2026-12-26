# Home Assistant WebSocket protocol test

This offline fixture exercises a small subset of the [Home Assistant WebSocket API](https://contributors.home-assistant.io/core/internals/websocket-api/) in a disposable VioletOS AArch64 guest. The server is a mock. The browser page is an independent protocol test. The official frontend demo lives in the separate fixture directory.

## What it checks

The guest's bundled ARM64 CPython runs a loopback-only server on `127.0.0.1:8123`. Its HTTP page connects to `ws://127.0.0.1:8123/api/websocket`. Each connection starts with one simulated lamp switched off. No host listener, upstream service, private device, genuine credential or persistent home data is involved.

1. The client upgrades the HTTP connection and receives `auth_required`. The server accepts only a fixed synthetic value, replies with `auth_ok` and closes rejected sessions.
2. The client requests `get_states` and subscribes to `state_changed` with `subscribe_events`. The control becomes available only after both replies.
3. A trusted tap sends a `call_service` request targeting `light.violet_protocol_demo` and the `light.toggle` action. The fixture emits the subscribed event before acknowledging the action.
4. The page correlates subscription and command IDs, old and new states, and action context. It fetches the state again and requires a heartbeat reply. Only then does the control change color and label.
5. The browser run sends a second tap to return the simulated lamp to off. A successful check requires the expected guest log sequence and both color transitions in the captured guest frames.

## Run

Start in the Ladybird lab root. The tests require the lean loader image. The native run works independently of the browser build.

```sh
python3 -B websocket/build.py
python3 -B websocket/run.py native
python3 -B websocket/run.py browser
```

The browser command requires the verified AArch64 Ladybird bundle and its checksum file under `build/browser`. It waits 90 seconds before the first tap and nine seconds after each tap. For a slower guest try `python3 -B websocket/run.py browser --seconds 150 --tap-delay 15`. Use fresh runs when changing timings.

The Python server uses the guest standard library for sockets, JSON and the WebSocket upgrade. The native client is a separate compiled Rust program. It checks the HTTP page, rejects a wrong origin, tries an intentionally invalid synthetic sign-in, verifies a normal sign-in, checks WebSocket control ping and pong, and exercises the lamp and subscription through a clean close. For a deterministic upgrade check it uses the public [RFC 6455 example](https://www.rfc-editor.org/rfc/rfc6455#section-1.3) and verifies the expected server response. Each client frame uses fresh mask bytes from the guest.

The programs are installed only in a newly created guest. The runner verifies boot and the normal guest permission prompts, with host network relay and VioletGlass disabled. A local proof of delivery or native client success alone does not establish Ladybird rendering or interaction.

### Evidence

Each invocation prints its result directory under `websocket/results`. The most useful files are:

- `run.json` records the emulator configuration, input bundle hashes, permission taps, and app IDs.
- `runtime.log` contains short `WS_PROTOCOL` phase markers. Server messages identify the native test client separately from browser clients. No tokens or HTTP headers are logged by the fixture.
- `protocol.json` is written only after the verifier accepts the run. It records the message order, the number of checked browser taps, the runtime log hash and any guest Shield scorer warnings.
- For browser runs, `screen.png`, `tap-1.png` and `tap-2.png` should show off, on and off. The verifier checks the original scanout hashes, samples fixed interior regions for the blue and amber colors and confirms the same foreground browser PID.

To recheck saved evidence, append `--check websocket/results/<run>/guest` to the appropriate run command with the same bundles. A partial log or missing color check warrants inspection of the guest screenshots and launch status. The absence of a successful result alone cannot identify the cause.

### Offline unit tests

```sh
(cd websocket && python3 -B -m unittest -v test_server.py)
node --test websocket/test_page.cjs
```

These tests use in-memory inputs and no host renderer. The JavaScript tests exercise the page against the Python mock state machine with simulated DOM and transport objects. They check both possible reply orders, an unrelated entity, a mismatched subscription, a failed action, inconsistent readback, disconnected transport, and synthetic click rejection.

### Scope

This disposable mock supports small unfragmented messages for the documented test subset. It deliberately omits TLS, real sign-in, mobile notifications, device discovery, background location, reconnect handling and the full Home Assistant server. Browser success here would establish a working WebSocket interaction with a simulated device. It cannot validate the official dashboard, companion features or connection to a real home.

## Initial local validation

Two fresh native runs with identical guest bundles passed the synthetic off-to-on exchange. Both used verified boot and Shield enforcement, with the host renderer and network relay disabled. The first run recorded one non-blocking Shield scorer advisory for the native client and the second recorded none. Both native clients exited with status 0. An earlier development run exposed interleaving between a guest advisory and a multi-part server log message. The fixture now writes each event in one operation and the verifier still checks the exact sequence.

- `results/native-2y83q6mi/guest/protocol.json` records the run with the advisory.
- `results/native-zn6b96cj/guest/protocol.json` records the repeat.

The four server tests and four page-script tests also passed. The initial verification did not include a Ladybird browser run. Only an accepted browser-mode report with two checked taps establishes that the browser interaction worked.
