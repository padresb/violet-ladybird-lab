# Higher-memory VioletOS test guests

These two disposable guests use the installed ARM64 emulator. Both boot the developer-signed VioletOS build in this folder. Ordinary Preview, its disk and the installed operating system remain unchanged. The regular lab guest is still the default. The larger guests provide a fallback when the browser needs more app memory.

## Use a built guest

From the Ladybird lab root, start the official frontend demo once the full browser bundle is verified. The optional viewer forwards touches and displays guest pixels.

```sh
LAB_GUEST=capacity bash run-lab.sh demo --view
```

For a headless browser check use `LAB_GUEST=capacity bash run-lab.sh probe`. For the independent six-request HTTP test with a native client, run `LAB_GUEST=capacity bash run-lab.sh delivery`. To launch a fresh guest directly use `python3 -B capacity/run_capacity.py`. The second launcher, `capacity/run_python.py`, adds guest CPython for the separate WebSocket fixture. Each launcher takes the normal test, timing and capture options. The repository, emulator and boot-bound initfs paths are fixed.

## Capacity and isolation

| Setting | Stock lean guest | Capacity guests |
| --- | ---: | ---: |
| Physical RAM | 1,024 MiB | 1,536 MiB |
| Pool before runtime heaps | 384 MiB | 896 MiB |
| App memory reported at boot | 297 MiB | 800 MiB |
| Maximum process family share | 7/8 | 7/8 |
| App slots | 12 | 12 |
| Fresh disposable disk | 1 GiB | 1 GiB |

Changing the virtual machine's RAM alone leaves the app pool unchanged. The three-file `lab.patch` adds an aligned 512 MiB region starting at physical address `0x80000000`, gives its capability to the process manager and sizes the corresponding page and capability tables. Only the QEMU64 configuration changes. The kernel's source and configuration checks remain in force. The isolated runner uses a matching shared RAM size.

Home and Agent run alongside Violet's musl loader. Both images bind the kernel, supervisor and app image to verified boot. Signing uses the local developer identity. Each launch starts unpaired with Shield enforcement, the guest permission prompts, restricted QEMU networking and no host relay or VioletGlass. The Python variant also includes the stock `/bin/python3` and `/lib/python3.12` files. The builder checks the stock image digest, verifies all 567 Python records after assembly and uses the normal ELF release gate. The lean variant has a separate build tree, launch script and manifest.

## Build locally

Run from the lab root. The build expects the installed Violet Agent toolchain, VioletOS revision `0b23070dde723306ecc7a61859d184f710fab2d7`, the verified musl 1.2.5 archive under `loader/`, and three pinned archives under `capacity/downloads/`. The preflight records the upstream URLs and SHA-256 values for seL4 17.0.0, dtc 1.7.2 and BearSSL 0.6. On a build machine with network access, `preflight.py --fetch` can obtain missing archives.

```sh
python3 -B capacity/preflight.py
python3 -B capacity/build.py
python3 -B capacity/build_probe.py
python3 -B capacity/build_python_guest.py
```

The builds extract separate private copies of the pinned revision. Both use the bundled Cargo registry offline and the system XML validator with all upstream schema diagnostics. The latter avoids a shell output filter requiring unsupported process substitution. The compiler outputs and developer signing material stay under the ignored `.build` and `.build-python` directories. Keep both local. The image manifests record the boot checks and asset hashes. The new guest is a development target and has no device or production certification.

## Checks performed

All four runs booted with a fresh unpaired disk, verified boot and Shield enforcement. Results are under `capacity/`.

| Evidence | Outcome |
| --- | --- |
| `probe-1` | The main ELF and its spawned helper loaded the shared library, checked thread-local state and exited successfully. |
| `capcheck-1` | A native process wrote distinct first and last words on each of 90,112 pages in 352 MiB, read them back and exited successfully. |
| `demo-1` | The 167,051,264-byte demo bundle served six requests over guest loopback. Free app memory at client launch was 787,388 KiB, compared with 269,724 KiB in the lean guest. The native client received the same nonblocking Shield advisory in both guests. |
| `ws-native-1` | The guest Python mock and native client passed synthetic rejection, sign-in, subscription, lamp toggle and readback. The protocol checker recorded no Shield advisory. |

Those runs establish guest memory, dynamic linking and native transport. Browser rendering, browser WebSockets, real sign-in, device control, tracking and notifications require independent tests. The synthetic lamp never touches a private home.

Replay the isolated probes from the lab root. Every launch creates a new evidence directory.

```sh
python3 -B capacity/run_capacity.py --bundle loader/ldcheck.vbdl \
  --name ldcheck --transient --seconds 5 --expect 'ldcheck: main and worker passed'
python3 -B capacity/run_capacity.py --bundle capacity/capcheck.vbdl \
  --name capcheck --transient --seconds 45 --expect 'capcheck: read back 90112 pages in 352 MiB'
python3 -B capacity/run_python.py --fixture websocket/hademo.vbdl \
  --bundle websocket/wsclient.vbdl --name wsclient --seconds 12 --transient \
  --expect 'wsclient: protocol passed, synthetic state off to on' --out capacity/ws-native-next
python3 -B capacity/check_websocket.py native capacity/ws-native-next
```

The following browser protocol check requires the verified full Ladybird bundle. Use a fresh result name for each attempt. The verifier applies the WebSocket fixture's checks with the Python image pinned. It requires two observed changes in button color and the matching server-side event sequence.

```sh
(cd build/browser && shasum -a 256 -c SHA256SUMS) &&
python3 -B capacity/run_python.py --fixture websocket/hademo.vbdl \
  --bundle build/browser/ladybird.vbdl --name ladybird-web --title Ladybird \
  --start-url http://127.0.0.1:8123/ --seconds 90 --checkpoint 10 \
  --tap-delay 9 --tap 360 620 --tap 360 620 \
  --expect 'WS_PROTOCOL browser state_confirmed off' --out capacity/ws-browser-next &&
python3 -B capacity/check_websocket.py browser capacity/ws-browser-next
```
