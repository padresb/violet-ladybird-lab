# Optional faster guest bundle transfer

From the lab root run `python3 -B fastlaunch/run_fast.py` with the usual bundle and test arguments plus `--guest lean`, `--guest capacity` or `--guest python`. The selected guest supplies its own initfs. The default is the lean image. The launcher makes a temporary private copy of the guest runner and prints a fresh results directory.

```sh
python3 -B fastlaunch/run_fast.py --guest capacity \
  --fixture fixture/hademo.vbdl --bundle fixture/haclient.vbdl \
  --name haclient --seconds 8 --transient \
  --expect 'haclient: Home Assistant Demo assets passed'
```

Once the full browser artifact has been verified, the separate browser run uses the same guest-only demo server.

```sh
(cd build/browser && shasum -a 256 -c SHA256SUMS) &&
python3 -B fastlaunch/run_fast.py --guest capacity \
  --fixture fixture/hademo.vbdl --bundle build/browser/ladybird.vbdl \
  --name ladybird-web --title Ladybird --start-url http://127.0.0.1:8123/ \
  --seconds 160 --checkpoint 10 --expect 'starting LibWebView'
```

The upload uses the 256 KiB bulk ring specified by `runtime/open/shm_ring.rs` in VioletOS 0b23070. Each request waits for the previous guest acknowledgement and checks that the ring is free. The guest copies each accepted chunk, writes it through the storage window in 64 KiB pieces, performs the normal integrity checks and verifies the final SHA-256. The launcher also checks the committed name, byte count and persistence to the disposable disk. One full-size request fills the ring, so there is no queue of unconsumed chunks. The runner never uses saved disks, live sessions, cached credentials or emulator snapshots. Each guest has its own temporary identity, boot checks, network prompts and restricted networking. All standard launchers remain unchanged.

The optional `--chunk-kib` accepts 64, 128 or 256. The optional `--poll-ms` accepts 0.25, 0.5, 1 or 2. The polling choice applies only while waiting for an install chunk response. The ordinary timing is 64 KiB with 2 ms polling. The initial experiment uses 256 KiB with 0.5 ms polling.

## Reproduce the matched comparison

```sh
python3 -B fastlaunch/compare.py --out fastlaunch/matched-next
python3 -B fastlaunch/compare.py --read --out fastlaunch/matched-next
```

This installs the same 167,051,264-byte demonstration package once. After the first 4 MiB it times nine groups of four 4 MiB windows in alternating forward and reverse order. Each of the four settings transfers 36 MiB. The guest then finishes and verifies the complete package. Results only count after the separate guest HTTP client exits successfully and the hashes match. Read `comparison.json` for the matched results.

Repeat with `--pair` to test only the baseline and the chosen combination. Each setting transfers 72 MiB in 18 alternating pairs. To review saved measurements, keep `--pair` and add `--read`.

## Local results

All comparisons used the developer-signed capacity guest. The full 167,051,264-byte demo needed 2,549 requests at 64 KiB and 638 at 256 KiB. The unmodified launcher took 63.270 s to install it. The optional launcher took 52.583 s. These two runs overlapped briefly, so the matched results below give the more useful estimate. Install timing starts after the host computes the bundle digest and includes the guest commit. It excludes boot, permission prompts, browser startup and rendering.

| Matched trial | Baseline 64 KiB, 2 ms | Optional 256 KiB, 0.5 ms | Reduction | Faster windows |
| --- | ---: | ---: | ---: | ---: |
| `mixed-1`, 36 MiB per setting | 10.761 s | 9.658 s | 10.2% | 8 of 9 |
| `pair-1`, 72 MiB per setting | 24.719 s | 22.049 s | 10.8% | 13 of 18 |

The mixed run also tried 64 KiB with 0.5 ms polling and 256 KiB with 2 ms polling. Both took longer in that sample. Guest storage work and whole-bundle integrity checks remain in every measurement. Host load and guest scheduling varied considerably. These measurements are for the demo fixture and do not establish transfer times for a browser build.

The native HTTP client fetched all six expected demo resources in each of the four complete trials. The smaller `test-lean` loopback check and `test-python` synthetic WebSocket protocol check also passed. The disposable guests logged nonblocking Shield advisories for the test clients. Each test preserved the network prompts, unpaired state, verified boot and disabled host relay.

The separate 37,421,056-byte gzip package installed in 12.234 s with this launcher (`gzip-1`). The native negotiation client observed two expected HTTP 406 replies before fetching the compressed page with HTTP 200. This option requires a browser that advertises gzip. For the independent check use the same command as the first example with `fixture/gzip-hademo.vbdl`, `fixture/gzip-haclient.vbdl` and `--expect 'haclient: gzip delivery passed'`.

## Check JavaScript and touch without a host server

From the lab root run the original verified browser with a one-page server inside a new guest. The test uses the installed Violet Agent toolchain, the pinned VioletOS revision in `~/Developer/VioletOS`, the checked browser in `build/browser` and the development guest built by `capacity/build.py`. It needs no Home Assistant archive, account, private URL or credentials.

```sh
python3 -B fastlaunch/loopback_probe.py --build-only
bash run-lab.sh probe
```

The optional first command checks the fixture build on its own. The second command defaults to the capacity guest and a 260 s observation limit after browser launch. To try it interactively, use `bash run-lab.sh probe --view` for a native guest display or `bash run-lab.sh probe --console` for the text console. Both modes open after the scripted touch and resume test. Close the viewer or enter `quit` in the console to complete the result checks. Recheck a saved run with `python3 -B fastlaunch/loopback_probe.py --check PATH`, replacing `PATH` with the printed guest results directory.

The script compiles `fixture/server.rs` in a temporary build tree with the source path remapped, passes the VioletOS ELF release gate, checks the ARM64 executable hash, and packages the exact bytes of `tools/probe.html`. Both guest apps pass through the regular VioletOS network prompts. They communicate over guest loopback at `http://127.0.0.1:8123/`. There is no Mac web server or network relay.

The script checks the active address and HTTP response, then waits for the module to render a button in a custom element's shadow DOM. It taps the button through VioletOS, leaves for Home, and resumes the same browser PID. The checker verifies the hashes and button color in `screen.png`, `tap-1.png`, and `resumed.png` against the guest run record. The page only changes color after a trusted click followed by an animation frame. The WebSocket, IndexedDB and other capability labels report API presence. Each API needs a separate functional test.

The first run, `results/probe-http-b8x9vdgw/guest`, reached its first ready checkpoint 130.018 s after browser launch. A second run with the remapped server and `bash run-lab.sh probe --console`, `results/probe-http-0pvll329/guest`, reached it at 120.004 s. Browser installation took an additional 60.260 s on this run. All three button checks matched 100% of sampled pixels in both trials. Browser PID 111 retained the green state after resuming. In the second trial the console command `frame` returned the same image digest as the resumed screenshot. The runtime, guest and bundle details are in `run.json`, `runtime.log`, and `probe-result.json`. These generated files stay local.

`offline_probe.py` is a diagnostic for the earlier data-URL path. It denies the helper's network request after checking the foreground app and the exact prompt. In one lean run the loading spinner remained after 145 s. Use the loopback probe for the verified interaction test.

## Compare the smaller guest

The lean guest uses the installed kernel with an application pool of 297 MiB. The rebuilt capacity guest has an 800 MiB application pool. Both have twelve app slots. A successful browser launch alone only confirms that the process ran. Check the captured page and the guest server's requests to confirm the dashboard appeared.

The original browser in `results/demo-LsKL8aFk/guest` showed the loading spinner after 225 s on lean. A second lean trial, `results/demo-lean-slimbar-8eXhJL3G/guest`, used the full-resolution browser with the smaller repaint area for the loading animation. It still showed the spinner at 200 s. Seven app slots were active. The last profile sample reported 88,644 KiB free, normal pressure and zero refused allocations. Neither trial recorded a request for the page or an out-of-memory closure. A log entry freezing the guest server in the background is ordinary VioletOS lifecycle behavior and also occurred on the successful capacity run.

**The longer lean trial ran out of memory.** In `results/demo-lean-final-fG6Hgwjq/guest`, the same instrumented browser eventually fetched the compressed index and main JavaScript over guest loopback. The first paint at 350.279 s on the native browser clock showed an empty page. The guest reported low memory with 47,224 KiB free. It later drew a partial splash screen and never reached the dashboard.

| Guest evidence in `runtime.log` | Observation |
| --- | --- |
| Lines 192, 198 and 207 | HTTP 200 for the index and main JavaScript, with a first paint between the requests |
| Lines 215–216 | The OS closed the background fixture server for memory pressure, leaving 16,892 KiB free |
| Lines 221–223 | The app pool reached zero free KiB. VioletOS closed renderer PID 123 with status 137. The renderer held 79,136 KiB. The browser family held 200,544 KiB of a 266,112 KiB cap. |
| Lines 227–228 | Both the guest WebView and browser reported a renderer crash |

The shared application pool ran out before the browser reached its family limit. Raising that limit alone would leave the same pool size. Browser PID 111 stayed in front with the partial splash visible in `frame-016.png`. The launcher returned success for the foreground and startup checks even though the renderer had died. The capacity guest is the working configuration for this demo.

For the instrumented trial, follow the fixture guide to verify the official demo archive and build `fixture/gzip-hademo.vbdl`. With the retarget prerequisites in place, run `python3 -B retarget/relink.py build --diagnostics --label slimbar` once to build this variant. Run the following from the lab root.

```sh
python3 -B fastlaunch/run_fast.py --guest lean \
  --fixture fixture/gzip-hademo.vbdl --bundle retarget/out/slimbar/ladybird-web.vbdl \
  --name ladybird-web --title Ladybird --start-url http://127.0.0.1:8123/ \
  --seconds 285 --checkpoint 15 --expect 'starting LibWebView' --console
```

Enter `frame` periodically after the console opens, then `quit` to save the report and discard the guest. The last frame in the long trial was about 447 s after browser launch. Check the printed results directory with `python3 -B emu/inspect_guest.py PATH` and review the last frame.
