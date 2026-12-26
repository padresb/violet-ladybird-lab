# Optional Home Assistant startup diagnostics

Run the ordinary demo first. If it stalls, the separate instrumented bundle can distinguish a browser gate, rejected import, JavaScript error, missing web API or incomplete dashboard. The observer operates only at the guest's loopback origin. It neither contacts a home server nor changes the browser user agent.

## Run

From the Ladybird lab root, use the following commands. The diagnostic build requires the same pinned demo archive and Violet toolchain as the standard fixture. The browser run requires the verified AArch64 browser bundle and `loader/lean.cpio`.

```sh
python3 -B diagnostics/build.py
node --test diagnostics/test_observer.cjs
bash diagnostics/run.sh delivery
bash diagnostics/run.sh browser
```

The last command observes the guest for 180 seconds after browser launch. To observe longer, use `DIAG_SECONDS=240 bash diagnostics/run.sh browser`. The observer checks the DOM for four minutes of guest time. The host script prints the output folder under `diagnostics/results`. Inspect `guest/runtime.log`, the checkpoint images, `guest/screen.png` and `guest/run.json`. A successful runner exit establishes that LibWebView started. Check the evidence below to determine how far the dashboard got.

The delivery command checks the isolated HTTP channel, including its method, host and range checks. It sends one `transport_test` event. It does not execute the frontend. The Node tests exercise the observer with mocked browser objects, the actual UA gate expression, simulated errors and a synthetic open-shadow DOM tree. They do not render the frontend.

## Interpret the guest log

The server prints `HA_DIAG` followed by an event number, event name and bounded detail. Events can arrive out of order. Use their numbers to reconstruct execution order. The observer emits up to 40 events. The server accepts at most 64 in a fresh run.

| Signal | Interpretation |
| --- | --- |
| No `hademo GET /index.html` | Check guest browser startup, guest network consent and loopback requests. |
| Index delivered without `start` | The observer did not execute or could not send reports. Absence of a marker alone does not prove JS is disabled. |
| `gate ua=0` or `findLast=0` | The pinned demo only imports the main module if its UA regex matches and Array.prototype.findLast exists. A preload request can still retrieve the JS file. |
| `gate isModern=true latestJS=true` | The demo initiated its main import. This flag is set before the promise resolves. |
| `tla resolved` | A separate minimal dynamic module containing top-level await evaluated successfully. A rejection here may reflect parsing, transport or evaluation. |
| `missing` | Lists properties that were absent or inaccessible. They include optional capabilities. Correlate these with actual failures. |
| `module_error`, `error`, `resource`, `rejection` | Main import failure, script exception, failed script/link load or unhandled promise rejection. The main rejection is rethrown, so an error can also appear as a rejection. |
| `module main resolved` | The main JS module finished evaluating. Lazy modules and rendering may still be pending. |
| `dom` | Tracks registration of ha-demo, then home-assistant-main, hui-root, hui-view and a viewport-intersecting ha-card. Also shows launch-screen presence, detected error cards and whether traversal hit the 7,000-element cap. |
| `dashboard` | A registered demo has the expected nested card hierarchy, matching geometry and no remaining launch screen, detected error card, or truncated scan. Confirm pixels and interaction separately. |
| `probe_error` | A diagnostic check itself failed. Avoid attributing it to the frontend. |

## Isolation and limitations

The build checks the original ZIP and index hashes, then unpacks a fresh copy in this directory. It inserts observation hooks into that copy of the HTML, adds one minimal test module, and creates temporary copies of the guest-only server and HTTP client. The original demo JS files, normal fixture and launcher stay untouched. There are no polyfills or UA overrides. Using this diagnostic variant changes timing and adds local requests.

Reports go only to the fixture server at `127.0.0.1:8123` in the guest. They omit page text, storage, cookies and full URLs, and restrict details to short ASCII strings. Treat logs as local developer evidence. The route is for debugging a trusted simulated fixture. A log marker does not authenticate the reporting process.

The DOM check inspects open shadow roots and a conservative Lovelace card hierarchy. A different dashboard layout, a closed shadow root or a missing browser feature can prevent the marker. Geometry alone cannot prove that the pixels were composited or that the UI responds to input.
