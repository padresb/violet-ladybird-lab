# Ladybird on VioletOS

A disposable ARM64 browser lab for the official Home Assistant demo. The Mac runs QEMU, transfers bundles and captures guest pixels. Ladybird's engine, compositor, JavaScript runtime and the demo HTTP server all run inside the guest when the browser is launched. There is no host WebView, VioletGlass, host web server, browser proxy or relay. Each run starts unpaired with its own temporary disk, RAM and identity.

**Public demo only.** The experimental port disables site isolation and Ladybird’s own helper sandbox. Keep the outer guest isolated. Avoid browsing other sites, entering credentials or connecting a real home. The build uses interpreted JavaScript, omits the JIT capability and starts at a blank page unless given an offline start URL. This is an independent experiment.

## Build the browser

Run [Build native Ladybird for VioletOS](https://github.com/padresb/violet-ladybird-lab/actions/workflows/browser.yml) on the standard public Linux ARM64 runner, or run `bash build.sh` with Docker on a disposable Linux ARM64 host. The script pins the browser, port and OS sources. Alpine edge and its package repositories can change. The Actions artifact expires after one day.

Save the ZIP named `ladybird-web-arm64`. Use the SHA-256 of the complete ZIP shown in the GitHub Actions run. The verifier checks the archive, source pins, inner digests, bundle entry point, capabilities, ARM64 headers, engine components and individual VBDL chunks.

```sh
python3 -B tools/verify_browser.py ~/Downloads/ladybird-web-arm64.zip "$ZIP_SHA256" build/browser
```

[Run 3](https://github.com/padresb/violet-ladybird-lab/actions/runs/51895711461) completed in 54 minutes. Its 97,823,283-byte ZIP had SHA-256 `a6bc6198fd87eb64b49c6e9ce5329b1287e15fabb3b96d6c60e5e8bc0ef6629f`. The verified browser bundle had SHA-256 `27be4184e46bcd5b1ab5fadefe6088ea7d230889990618ce0550ce4518426492`, 264 entries, 83 ARM64 shared libraries and 4,013 verified chunks. This build links LibJS into LibWeb. Use each new run's own ZIP digest.

Keep the verified `build/browser` directory for repeat launches. The simulator, demo, and Rust interface can all change independently of the engine. Use the [local relink workflow](retarget/README.md) for interface changes. A fresh Linux build recompiles all 67 dependencies and runs 2,843 engine build steps. The workflow preloads the musl sources and can retain a recovery artifact if packaging fails after staging.

## Build the disposable guest on macOS

The scripts expect the matching Violet Agent Preview image and toolchain in Applications and the [VioletOS checkout](https://github.com/Immortal-Protocols/VioletOS/tree/0b23070dde723306ecc7a61859d184f710fab2d7) in `~/Developer/VioletOS`. The kernel and the installed app remain untouched. The image digest is checked before copying. Use Python 3.9 or later, Git, and Xcode Command Line Tools. See [loader notes](loader/README.md) for the optional shared-library and helper-process check.

```sh
python3 -B loader/build_loader.py
python3 -B loader/minimal.py
python3 -B tools/test_lab.py
```

The lean image removes the thirteen optional apps that Home can start in the background, keeping the guest's 12 process slots available for the browser. It retains Home, Agent, the original browser, app manifests, fonts and system services. It adds VioletOS's patched musl loader.

## Prepare the public demo

Use the `demo-dist` artifact from [Home Assistant frontend CI](https://github.com/home-assistant/frontend/actions/runs/51828555548) at [126351fd](https://github.com/home-assistant/frontend/tree/126351fd4abd266233b60ef8a879cd35ddee5916). The artifact is time-limited. The importer verifies its digest and fails closed if it changes. A later build will require a reviewed pin update and may change the module names used by the guest delivery test. No demo data or upstream binaries are checked into this repository.

```sh
mkdir -p src
cp -n ~/Downloads/demo-dist.zip src/ha-demo-dist.zip
python3 -B tools/prepare_demo.py src/ha-demo-dist.zip src/demo
python3 -B fixture/make_fixture.py --site src/demo
bash run-lab.sh delivery
```

[Delivery checks](fixture/README.md) fetch six real assets with a separate guest application. This verifies local delivery independently of the browser. The server is confined to guest loopback. The runner accepts the guest network prompt for this test only when the requesting app, PID, policy message and prompt pixels match. QEMU uses restricted networking without a host relay.

## Exercise the browser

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

Use [the high-memory build](capacity/README.md) to compare the same browser on a second guest with 800 MiB available for applications. The default image reports 297 MiB. Run `LAB_GUEST=capacity bash run-lab.sh demo` once built. The public simulator source job fetches and verifies only the two pinned kernel and device tree source archives. The developer image, signing material and session data remain local.

## Other isolated tests

* The [WebSocket test](websocket/README.md) uses a simulated lamp on an independent mock endpoint. The native ARM64 client and browser page exercise state changes separately from the official demo. No real account or devices are involved.
* The [local chrome relink](retarget/README.md) lets a developer adjust the Rust toolbar, trace paint events or compare backing store sizes without recompiling Ladybird. Use an unmodified port checkout at the revision below. These variants retain the original engine libraries, interpreter mode and guest permissions.

## Upstream sources

* [Violet Ladybird port](https://github.com/nskpaun/violet-ladybird/tree/87027179b20eb77ca7313b6fac64d8f5db18805b)
* [Ladybird engine](https://github.com/LadybirdBrowser/ladybird/tree/21702e463c62b3d82f1994be8726c43689713f33)
* [VioletOS](https://github.com/Immortal-Protocols/VioletOS)
* [Home Assistant frontend](https://github.com/home-assistant/frontend)
