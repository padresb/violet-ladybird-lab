# Ladybird on VioletOS

A disposable ARM64 browser lab for the official Home Assistant demo. The Mac runs QEMU, transfers bundles and captures guest pixels. Ladybird's engine, compositor, JavaScript runtime and the demo HTTP server all run inside the guest when the browser is launched. There is no host WebView, VioletGlass, host web server, browser proxy or relay. Each run starts unpaired with its own temporary disk, RAM and identity.

**Public demo only.** The experimental port disables site isolation and Ladybird’s own helper sandbox. Keep the outer guest isolated. Avoid browsing other sites, entering credentials or connecting a real home. The build uses interpreted JavaScript, omits the JIT capability and starts at a blank page unless given an offline start URL. This is an independent experiment.

## What ran

The verified ARM64 port displayed the official Home Assistant demo on a 720 × 1600 guest screen. Touch input changed the floor lamp from 70% to 37%. Scrolling, the navigation drawer and the six-node Energy view also worked. A separate full-screen dashboard build removed the address bar, and the browser version switched both simulated living-room lights off and back on. No dashboard code was rewritten.

| Test | Observation |
| --- | --- |
| Original port | The first captured dashboard came about 152 seconds after browser launch, after installing the guest bundles. |
| Local variants | Redrawing just the startup indicator reduced work while loading. The first page paint took 31–64 seconds in selected runs. Initial paint can precede working controls by many seconds. |
| JavaScript and resume | A guest-only page handled a trusted touch in a custom element, then retained the result in the same process after a trip to Home. |
| Simulated WebSocket endpoint | The browser signed in with synthetic data, subscribed and received two state changes with matching readbacks. One earlier run closed with status 137. |
| Smaller guest | With 297 MiB of app memory, VioletOS closed the demo server and renderer under memory pressure. The default guest has 800 MiB for apps. |

The Energy flow animation can stop updating in extended use. On TCG, the default build stalled after about a minute. With `--pace-animation`, the dashboard still accepted a drawer tap after two minutes and changed the simulated spotlights from 49% to 30% after returning. A separate paced browser run stopped after about three minutes of animation. The app received a tap and drew the touch indicator, but Ladybird produced no new page paint. Neither pacing nor resizing proved a reliable fix. Extended Energy use on HVF is unverified. Reopen a fresh session if needed. Click the brightness bar at the desired level. A drag can scroll the page.

These results cover an offline frontend and a separate [protocol test](websocket/README.md). Live authentication, connecting to a home, background location and notifications remain untested. A diagnostic run found no service worker API in the demo context.

## Reproduce the browser checks

Use the [offline setup](retarget/README.md) with VioletOS `0b23070` and the unmodified port at `8702717`. Keep the candidate in a second checkout. The [QEMU64 patch](capacity/lab.patch) is the generated reference for [capacity/build.py](capacity/build.py). The builder checks the diff itself. Do not apply it a second time or change the memory on an ordinary Preview profile.

```sh
python3 -B retarget/test_offline.py
PORT_CHROME=../candidate/chrome/src/main.rs python3 -B retarget/test_offline.py TestOffline.test_touch_damage
```

The second command tests the native-resolution [candidate](https://github.com/padresb/violet-ladybird/tree/39b82857e78acbb2e7a8011c7cb49d16f4e729f9). It extracts the relevant Rust methods into a host harness. Compare the output to a full reference paint through a tap, fade and final erase. The harness also checks dirty frames, scrolling, new touches and viewport changes. All 19 host checks passed for this candidate. This measures correctness, not device latency.

For a manual check, tap a static page near each corner, wait through the fade, then scroll. Look for residual marks or stale pixels. Repeat during first load. For the separate animation pacing experiment, record when the last **page** update occurs and whether a new tap changes page content. A moving touch marker alone does not prove the renderer is responding.

### Notes for a local relay

A separate Mac Preview experiment transferred stream descriptors over a local Unix socket. Closing the sender's descriptor immediately after sending could lose entire module responses under load. Holding it until the worker acknowledged receipt after `recvmsg` resolved that failure in a synthetic test of 192 responses across 32 slots. Check the complete body against the expected bytes for each request. This applies to that descriptor-transfer design only. The offline demo below needs no relay.

## Open a prepared lab

On the Mac, open **VioletLab.app** in this folder, select **Dashboard** or **Full browser**, then choose **Start simulator**. Keep the app beside its project files. The alternatives below also launch the demo from Finder or Terminal. Keep Terminal open when using a command file.

```sh
./Open-Home-Assistant.command
./Open-Ladybird-Demo.command
```

Allow a few minutes for a fresh guest. The new launchers wait until two consecutive samples show the demo button, brightness bar, lamp glyph and label. If the controls do not appear within four minutes after browser launch, the runner saves a diagnostic screenshot and stops. Click to tap and drag vertically to scroll. The viewer shows the guest's own pixels. Close its window to finish. Each run discards the virtual disk and RAM. Local logs and screenshots stay under `results/`. Use `--check` to validate the selected files without booting or `--console` for a headless session. The launcher checks the demo archive, decompressed frontend files, original and relinked bundles, and guest image before use. No additional Actions run is necessary once the lab is built.

The launchers let Violet check Apple’s Hypervisor framework (HVF) before starting the emulator. If the check fails, the guest uses software emulation (TCG). If an automatically selected HVF guest exits or times out before Home starts, the launcher tries TCG once with fresh storage. It never retries a failed boot verification or a permission denial. The active setting is in `acceleration.txt` beside the run log. Browser rendering stays on the guest CPU in both modes.

To measure response time, add `--test-drawer` to either launcher. This opens and closes the demo drawer twice before presenting the dashboard. `timing.json` records milliseconds after releasing a 150 ms tap, including the first dimming of the page outside the touch mark, appearance of the selected row, and reappearance of the original controls after dismissal. Omit this flag for normal use. Use `--accel tcg` or `--accel hvf` to request one specific mode with no fallback. To test the checks without running the simulator, use `python3 -B -m unittest emu.test_dashboard emu.test_accel`.

On an Apple Silicon Mac, the full-resolution dashboard reached its first page paint 8.75 seconds after starting Ladybird with HVF enabled. Two menu opens showed the following timings in the guest framebuffer. These values exclude the physical mouse and the Mac window's refresh cycle. They are a small sample of this menu only.

| Open | First visible change | Drawer selection visible | Return to demo |
| --- | ---: | ---: | ---: |
| First | 383 ms | 458 ms | 308 ms |
| Second | 351 ms | 408 ms | 315 ms |

The earlier TCG viewer took 43.2 seconds to reach its first page paint after starting Ladybird. In another TCG test, the drawer took roughly three seconds to start moving from the initial touch mark. That observation used a different timing reference and overlapped another guest. Use the same `--test-drawer` command under both acceleration settings for a controlled comparison.

For a new checkout follow the steps below. The public repository contains sources and instructions. The simulator image, demo archive, local signing material and browser binaries stay out of Git.

## Build the browser

Run [Build native Ladybird for VioletOS](https://github.com/padresb/violet-ladybird-lab/actions/workflows/browser.yml) on the standard public Linux ARM64 runner, or run `bash build.sh` with Docker on a disposable Linux ARM64 host. The script pins the browser, port and OS sources. Alpine edge and its package repositories can change. The Actions artifact expires after one day.

Save the ZIP named `ladybird-web-arm64`. Use the SHA-256 of the complete ZIP shown in the GitHub Actions run. The verifier checks the archive, source pins, inner digests, bundle entry point, capabilities, ARM64 headers, engine components and individual VBDL chunks.

```sh
python3 -B tools/verify_browser.py ~/Downloads/ladybird-web-arm64.zip "$ZIP_SHA256" build/browser
```

[Run 3](https://github.com/padresb/violet-ladybird-lab/actions/runs/51895711461) completed in 54 minutes. Its 97,823,283-byte ZIP had SHA-256 `a6bc6198fd87eb64b49c6e9ce5329b1287e15fabb3b96d6c60e5e8bc0ef6629f`. The verified browser bundle had SHA-256 `27be4184e46bcd5b1ab5fadefe6088ea7d230889990618ce0550ce4518426492`, 264 entries, 83 ARM64 shared libraries and 4,013 verified chunks. This build links LibJS into LibWeb. Use each new run's own ZIP digest.

Keep the verified `build/browser` directory for repeat launches. The simulator, demo, and Rust interface can all change independently of the engine. Use the [local relink workflow](retarget/README.md) for interface changes. A fresh Linux build recompiles all 67 dependencies and runs 2,843 engine build steps. The workflow preloads the musl sources and can retain a recovery artifact if packaging fails after staging.

## Build the disposable guest on macOS

The scripts expect the matching Violet Agent Preview image and toolchain in Applications and the [VioletOS checkout](https://github.com/Immortal-Protocols/VioletOS/tree/0b23070dde723306ecc7a61859d184f710fab2d7) in `~/Developer/VioletOS`. The installed app and its normal Preview image stay untouched. The separate capacity build compiles a developer guest using a patched QEMU64 memory layout. The image digest is checked before copying. Use Python 3.9 or later, Git, and Xcode Command Line Tools. See [loader notes](loader/README.md) for the optional shared-library and helper-process check.

```sh
python3 -B loader/build_loader.py
python3 -B loader/minimal.py
python3 -B capacity/preflight.py --fetch
python3 -B capacity/build.py
python3 -B tools/test_lab.py
```

See [guest prerequisites](capacity/README.md) for the pinned archives and optional Python-enabled build. The smaller lean image removes the thirteen optional apps that Home can start in the background, keeping the guest's 12 process slots available for the browser. It retains Home, Agent, the original browser, app manifests, fonts and system services. It adds VioletOS's patched musl loader.

## Prepare the public demo

Use the `demo-dist` artifact from [Home Assistant frontend CI](https://github.com/home-assistant/frontend/actions/runs/51828555548) at [126351fd](https://github.com/home-assistant/frontend/tree/126351fd4abd266233b60ef8a879cd35ddee5916). The artifact is time-limited. The importer verifies its digest and fails closed if it changes. A later build will require a reviewed pin update and may change the module names used by the guest delivery test. No demo data or upstream binaries are checked into this repository.

```sh
mkdir -p src
cp -n ~/Downloads/demo-dist.zip src/ha-demo-dist.zip
python3 -B tools/prepare_demo.py src/ha-demo-dist.zip src/demo
python3 -B fixture/make_fixture.py --site src/demo
python3 -B fixture/make_fixture.py --site src/demo --gzip
bash run-lab.sh delivery
```

[Delivery checks](fixture/README.md) fetch six real assets with a separate guest application. This verifies local delivery independently of the browser. The server is confined to guest loopback. The runner accepts the guest network prompt for this test only when the requesting app, PID, policy message and prompt pixels match. QEMU uses restricted networking without a host relay.

## Build the Mac launcher

Place a clean copy of the pinned public port in `src/violet-ladybird`. These commands compile the local interface, check the 263 other browser files against the verified original and build an ad hoc signed launcher in this folder. The first two commands are only needed when the source checkout is absent.

```sh
git clone https://github.com/nskpaun/violet-ladybird.git src/violet-ladybird
git -C src/violet-ladybird checkout --detach 87027179b20eb77ca7313b6fac64d8f5db18805b
bash mac/build.sh
```

The launcher's local self-check runs both modes with the system Python. A graphical Mac session is required for the windows. `python3 -B emu/test_cancel.py` checks guest cleanup during installation, console input and viewer startup.

## Exercise the original browser

```sh
bash run-lab.sh probe
bash run-lab.sh demo
bash run-lab.sh demo --view
```

The offline probe tests an ES module, custom element, shadow DOM, asynchronous painting, a trusted guest tap and app resume. It checks button colors in the raw 720 × 1600 scanout before and after the event. The demo opens the unmodified frontend at `http://127.0.0.1:8123/` in the guest. Home Assistant's public demo uses simulated entities. It cannot establish that login, live WebSockets, location reporting or push notifications work with a real server.

Each invocation records logs, timed captures and a final PNG under `results/`. Inspect the dashboard and test an actual demo control before calling the demo interactive. A launch marker, a logo, preloaded JavaScript or an HTTP 200 alone is insufficient. The optional viewer displays the guest framebuffer and forwards pointer events after the observation period. Close its window to discard the guest. To change the observation period, set `PROBE_SECONDS` or `DEMO_SECONDS` above ten seconds.

For terminal-driven checks, `bash run-lab.sh demo --console` keeps one guest running. Enter `frame` to capture its current pixels, `tap X Y` for a touch or `drag X1 Y1 X2 Y2` to scroll in 720 × 1600 guest coordinates. Use `view` to transfer the running guest to the interactive window without another installation or `quit` to discard it. The test console accepts gestures only on the original foreground app, stops after 15 minutes idle and opens no network port. Each sample records the guest process paths, slot counts, frame digest and input. The same process records also appear in timed snapshots. Use `python3 -B emu/check_view.py` for a headless viewer and input check against the built-in browser.

## Diagnose a stalled demo

Run `python3 -B emu/inspect_guest.py results/<run>/guest` to correlate guest helper paths, HTTP requests, memory pressure, exits and startup failures. If the regular demo stalls, the [separate diagnostic build](diagnostics/README.md) can report module errors and dashboard readiness inside the guest. It instruments a copy of the pinned index. Always retest the unmodified frontend before reporting success.

## Expanded simulator

The browser commands use the [expanded guest](capacity/README.md) with 800 MiB available for applications. The delivery test defaults to the lean image. To compare the smaller guest use `LAB_GUEST=lean bash run-lab.sh demo`. The public simulator source job fetches and verifies only the two pinned kernel and device tree source archives. The developer image, signing material and session data remain local.

## Other isolated tests

* The [WebSocket test](websocket/README.md) uses a simulated lamp on an independent mock endpoint. The native ARM64 client and browser page exercise state changes separately from the official demo. No real account or devices are involved.
* The [local chrome relink](retarget/README.md) lets a developer adjust the Rust toolbar, trace paint events or compare backing store sizes without recompiling Ladybird. Use an unmodified port checkout at the revision below. These variants retain the original engine libraries, interpreter mode and guest permissions.

## Upstream sources

* [Violet Ladybird port](https://github.com/nskpaun/violet-ladybird/tree/87027179b20eb77ca7313b6fac64d8f5db18805b)
* [Ladybird engine](https://github.com/LadybirdBrowser/ladybird/tree/21702e463c62b3d82f1994be8726c43689713f33)
* [VioletOS](https://github.com/Immortal-Protocols/VioletOS)
* [Home Assistant frontend](https://github.com/home-assistant/frontend)
