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

For the public Home Assistant demo, prepare `fixture/hademo.vbdl` with the lab's guest fixture instructions first.

```sh
variant=retarget/out/half
python3 -B emu/run_isolated.py --initfs loader/lean.cpio \
  --bundle "$variant/ladybird-web.vbdl" --name ladybird-web --title Ladybird \
  --fixture fixture/hademo.vbdl --start-url http://127.0.0.1:8123/ \
  --seconds 160 --checkpoint 10 --expect 'starting LibWebView' \
  --out "$variant/demo"
```

Use the public demo in an isolated guest only. This preserves the port's existing sandbox and site-isolation settings and the lab's `net audio-out` manifest. It adds no JIT or system access. Keep credentials and real home data out of this test.
