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

Start in the Ladybird lab root. The native command uses the lean loader image and works independently of the browser build. The browser command below uses the larger, Python-enabled capacity guest.

```sh
python3 -B websocket/build.py
python3 -B websocket/run.py native
python3 -B websocket/run.py browser --capacity
```

The browser command requires the verified AArch64 Ladybird bundle and its checksum file under `build/browser`. It waits 185 seconds before the first tap and 14 seconds after each tap. The browser installation takes additional time. For a slower guest try `python3 -B websocket/run.py browser --capacity --seconds 240 --tap-delay 18`. Use fresh runs when changing timings. The optional `--capacity` flag uses `capacity/run_python.py` and its strict kernel and app-image verifier.

The Python server uses the guest standard library for sockets, JSON and the WebSocket upgrade. The native client is a separate compiled Rust program. It checks the HTTP page, rejects a wrong origin, tries an intentionally invalid synthetic sign-in, verifies a normal sign-in, checks WebSocket control ping and pong, and exercises the lamp and subscription through a clean close. For a deterministic upgrade check it uses the public [RFC 6455 example](https://www.rfc-editor.org/rfc/rfc6455#section-1.3) and verifies the expected server response. Each client frame uses fresh mask bytes from the guest.

The programs are installed only in a newly created guest. The runner verifies boot and the normal guest permission prompts, with host network relay and VioletGlass disabled. A local proof of delivery or native client success alone does not establish Ladybird rendering or interaction.

### Evidence

Each invocation prints its result directory under `websocket/results` or `capacity/results` for the larger guest. Record these files when comparing runs.

- `run.json` records the emulator configuration, input bundle hashes, permission taps, and app IDs.
- `runtime.log` contains short `WS_PROTOCOL` phase markers. Server messages identify the native test client separately from browser clients. No tokens or HTTP headers are logged by the fixture.
- `protocol.json` is written only after the verifier accepts the run. It records the message order, the number of checked browser taps, the runtime log hash and any guest Shield scorer warnings.
- For browser runs, `screen.png`, `tap-1.png` and `tap-2.png` should show off, on and off. The verifier checks the original scanout hashes, samples fixed interior regions for the blue and amber colors and confirms the same foreground browser PID.

To recheck saved evidence, append `--check PATH_TO_RUN` with the folder containing `run.json`. Use the original mode, guest type and bundles. A partial log or missing color check warrants inspection of the guest screenshots and launch status. The absence of a successful result alone cannot identify the cause.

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

## Full Ladybird browser validation

The verified ARM64 browser passed in `capacity/ws-browser-3`, a fresh 1,536 MiB VioletOS guest with the CPU renderer, Glass disabled and no host network relay. The unmodified browser bundle had SHA-256 `27be4184e46bcd5b1ab5fadefe6088ea7d230889990618ce0550ce4518426492`. Its installation took 76.1 seconds. In this run the first checkpoint showing the ready blue control came 110 seconds after browser launch. The script waited 185 seconds before tapping and 14 seconds after each tap.

| Captured guest frame | Visible test state | Guest verification |
| --- | --- | --- |
| `screen.png` | Blue, off | Signed in with the synthetic value and subscribed |
| `tap-1.png` | Amber, on | Event, state re-read and heartbeat confirmed |
| `tap-2.png` | Blue, off | Second event, state re-read and heartbeat confirmed |

All sampled control pixels matched their expected colors in all three 720×1600 screenshots. The test stayed in the same foreground process and logged no Shield advisory. This verifies the independent WebSocket page in the guest. It does not establish compatibility with a live Home Assistant installation or the official dashboard.

Recheck the captured run from the lab root with the exact matching bundles and capacity image.

```sh
python3 -B websocket/run.py browser --capacity --check capacity/ws-browser-3
```

Earlier attempts exposed two limits to reproducibility. In `capacity/ws-browser-1`, the first tap at 110 seconds arrived before the control was ready. The second tap produced a confirmed off-to-on transition. In `capacity/ws-browser-2`, the runtime closed the GPU helper and browser with status 137 before they reached the page. The runtime reported out-of-memory with 683,716 KiB of guest pool space still free. The cause remains unresolved. The third run used the same browser and fixture binaries, a fresh guest and the longer delay.
