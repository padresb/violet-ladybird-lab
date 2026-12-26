# Offline Rust chrome relink

Run these commands from the lab directory on Apple Silicon. This uses the installed Violet Agent compiler, linker, sysroot, cached Rust dependencies, the local Git objects for VioletOS `0b23070`, and an unmodified copy of `nskpaun/violet-ladybird` at `8702717` under `src/violet-ladybird`. The guest loader and lean image come from the existing `loader/` workflow. Cargo stays offline. Use a fresh output label each time. All new files are under `retarget/`.

## Check the workflow without a browser

```sh
python3 -B retarget/test_offline.py
python3 -B retarget/relink.py check
python3 -B retarget/relink.py check --diagnostics --scale 2
python3 -B retarget/relink.py smoke --label linktest
python3 -B emu/run_isolated.py --initfs loader/lean.cpio \
  --bundle retarget/out/linktest/ldcheck.vbdl --name ldcheck --transient \
  --seconds 4 --expect 'retarget: Rust TLS and C worker passed' \
  --out retarget/out/linktest/guest
```

The smoke test needs `loader/ldcheck.vbdl` from `loader/probe_bundle.py`. It changes the main executable to Rust, loads the original shared library, checks thread-local storage from two Rust threads and waits for the original C worker. The `raster: link-test` line in the guest runtime log verifies the memory reporting path. No page is rendered during this test.

## Change the browser

First use the lab's `tools/verify_browser.py` with the Actions artifact digest to populate `build/browser/`. Keep this verified input intact. Build either variant independently.

```sh
python3 -B retarget/relink.py build --diagnostics --label full
python3 -B retarget/relink.py build --diagnostics --scale 2 --label half
```

Both use a 360 CSS pixel target width. The default draws a 720 × 1448 CPU page with device pixel ratio 2. The second draws a 360 × 724 page at ratio 1 and doubles the pixels in the guest. This cuts each full-page 32-bit buffer from 3.98 MiB to 0.99 MiB, with a visible loss of sharpness. The toolbar and keyboard keep native resolution. Page taps, scroll distances and keyboard resizing use the new scale. The C++ shim already selects CPU painting. A separate `--css-width` from 320 through 720 changes the requested layout width. Use 360 for the pixel checks below.

The linker uses the original `libviolet_webview.so`, the bundle's `libgcc_s.so.1` when present and the exact musl loader in the guest. If the bundle lacks libgcc, the toolchain's AArch64 unwind archive supplies the Rust unwinder at link time. The original port build script sets the interpreter, RUNPATH and ELF hardening. The new main executable passes VioletOS's release checks before packing. The workflow validates the original bundle by repacking it byte for byte, rechecks the finished bundle, then compares each file's mode and digest. Only `bin/ladybird` may change. Each variant has a separate report with original and new digests.

The browser starts at `about:blank` unless given an offline URL. With `--diagnostics`, search the guest log for `raster:` to see startup, view creation, first paint, first load finish and up to 36 memory samples at five-second intervals during the event loop. These added messages contain timing, initial raster dimensions, pixel ratio, app count and memory statistics in KiB. A first paint or load event alone cannot establish that a dashboard is usable.

Both versions draw only the spinner and progress bar while the rest of the loading screen stays still. Real page updates always repaint the whole surface. `--dashboard` removes browser controls and opens the in-guest fixture at `http://127.0.0.1:8123/`. It preserves the system strip, page keyboard and the port's existing process settings.

## Optional partial redraw for a touch indicator

```sh
python3 -B retarget/relink.py build --dashboard --diagnostics --pace-animation --touch-damage --label touchfast
```

`--touch-damage` restores the pixels under a touch from the last complete page frame, draws the native touch indicator, and presents only the affected rectangle. It repaints that rectangle once more to erase the faded mark. The maximum area is 129 × 129 pixels. A page update, scrolling, a replacement tap, keyboard activity, toolbar changes, loading or a mismatched viewport keeps the normal full draw. Host tests compare each update with a full redraw using the pinned SDK canvas and the original overlay code at both scales.

For a timing comparison use `paced` as the baseline. Both builds send the same page input on release. Measure from release to the visible change in the page, excluding the touch indicator. The `full` counter excludes partial updates, so fewer full redraws alone cannot establish faster page response.

## Optional pacing for sustained page animation

```sh
python3 -B retarget/relink.py build --dashboard --diagnostics --pace-animation --label paced
```

After eight painted turns at most 100 ms apart, the Rust UI aims for a 50 ms interval between page frames. It defers the next Ladybird pump in increments of at most 4 ms, checking for input after each increment. A contact, an input event and its following 250 ms, loading, or a break in the stream allow immediate processing. The first paint and idle pump are unchanged. This is a limit on the UI's sustained presentation rate. The separate compositor and page processes retain their original scheduling. This flag is independent of `--recover-paint`.

With `--diagnostics`, `page-frames:` logs five-second windows while active and one quiet window. `callbacks` counts successfully copied Ladybird frames, `paints` counts loop turns with a new frame, and `full` counts full native redraws including touch feedback. `inputs` counts Violet events including lifecycle events. `changed` compares a page-only sample about once a second against the previous sample. The samples can miss short changes. No pixels or signatures are logged. `last_ms` is the age of the latest page paint, or −1 before any, and `paced_ms` totals requested sleep time. The regular 36 memory samples are followed by 30 additional `raster: delayed` samples at 30-second intervals.

## Optional recovery for a stalled page

```sh
python3 -B retarget/relink.py build --dashboard --diagnostics --recover-paint --label recover
python3 -B retarget/relink.py build --diagnostics --recover-paint --label browser-recover
```

This option requests a fresh frame after an unanswered tap, drag, forwarded key or subsequent navigation. If a page paint is still missing after 1.2 seconds, it resends the live viewport size. After two unanswered inputs within 30 seconds or a confirmed navigation, it can temporarily grow the viewport by about one CSS pixel if another 1.2 seconds pass without a paint. A larger frame, change of focus or keyboard geometry, or the first loop turn at the 200 ms deadline restores the live viewport height. A ten-second cooldown follows the growth request. An idle dashboard never starts a retry loop. No action is replayed and the page is never reloaded by the controller.

With diagnostics enabled, search `runtime.log` for `paint-watch:` followed by `same-size`, `grow`, `restore` or `on_paint`. The last marker reports the first callback within ten seconds of a request. Confirm a changed page visually because the compositor can return unchanged pixels. The host tests run the controller with simulated timestamps and cover real-paint cancellation, idle screens, input grouping, viewport restoration and cooldown.

## Run a variant in the disposable guest

```sh
variant=retarget/out/half
python3 -B tools/probe.py > "$variant/probe.url"
python3 -B emu/run_isolated.py --initfs loader/lean.cpio \
  --bundle "$variant/ladybird-web.vbdl" --name ladybird-web --title Ladybird \
  --start-url-file "$variant/probe.url" --seconds 90 --checkpoint 10 \
  --tap 360 620 --tap-delay 5 --resume --expect 'starting LibWebView' \
  --out "$variant/probe"
python3 -B tools/probe.py "$variant/probe"
```

The standalone data URL may trigger a separate request for guest network permission from a helper. This runner stops on that prompt. Use the lab's offline probe for the original browser or the guest fixture below for a relinked bundle.

For the public Home Assistant demo, prepare the separate capacity image and `fixture/gzip-hademo.vbdl` with the lab's instructions first. To test the Energy page, open the drawer after startup, select Energy and wait at least 90 seconds before reopening the drawer. Compare screenshots and the diagnostics before and after the interaction.

```sh
variant=retarget/out/recover
python3 -B capacity/run_capacity.py \
  --bundle "$variant/ladybird-web.vbdl" --name ladybird-web --title Ladybird \
  --fixture fixture/gzip-hademo.vbdl --start-url http://127.0.0.1:8123/ \
  --seconds 180 --checkpoint 10 --expect 'starting LibWebView' --console \
  --out "$variant/demo"
```

Use the public demo in an isolated guest only. This preserves the port's existing sandbox and site-isolation settings and the lab's `net audio-out` manifest. It adds no JIT or system access. Keep credentials and real home data out of this test.
