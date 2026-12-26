# Developer-only VioletOS loader image

Run these commands in this directory with the pinned Violet Agent Preview image and the VioletOS 0b23070 source checkout. The stock image carries the separate embedded commit identifier fcea1256d139b3f330c15e472c7512f4f596230a. The scripts write their own working tree in `.build/` and outputs here. The installed app and ordinary Preview image stay unchanged.

```sh
python3 -B build_loader.py
python3 -B probe_bundle.py
python3 -B ../emu/run_isolated.py --initfs initfs.cpio --bundle ldcheck.vbdl \
  --name ldcheck --transient --seconds 3 --expect 'ldcheck: main and worker passed'
```

The build checks the stock image digest, reads the pinned VioletOS build scripts from Git and uses their `VIOLET_OPEN_LDSO=1` musl build for AArch64. It checks the Violet mapping and stack changes and applies the upstream executable checks to the result. The local musl 1.2.5 archive came from the corresponding-source mirror in `b0hemia/diskOS` and matches the SHA-256 pinned by VioletOS. A rebuild without that archive uses the official musl URL and the same digest check.

Use `initfs.cpio` for the browser. It adds only `/lib/ld-musl-aarch64.so.1` to the verified stock contents. The optional `initfs-probe.cpio` adds Violet's cdyn sample and a launcher entry. `verification.json` records the input and output digests.

The separate `ldcheck.vbdl` probe contains a main binary, a helper in libexec and a shared library. The main process resolves linked and dynamically looked-up functions, checks thread-local state and spawns the helper. It then checks the child exit status and its own unchanged counter. Look in the run directory for both exits in `runtime.log`.

## Focused browser test with extra free app slots

The optional `lean.cpio` is for a fresh disposable guest. Home ordinarily prelaunches ten background apps while the full demo bundle transfers. The focused guest omits the 13 available candidates from the runtime's 14-entry WARM list and removes their titles from `apps/.home`. The fourteenth candidate, locomo, was already absent. This also means Settings and Store are unavailable in the test image.

Home, Agent, stock Ladybird, fonts, all manifests, the loader and all other retained records remain byte-identical. The guest uses the original kernel and services. The memory pool and slot limits stay at 297 MiB and 12 slots. The script pins the loader image hash, checks the affected entries, reruns the VioletOS ELF release gate, and writes `lean.json` documenting the differences.

After building both the normal loader and the real demo fixture, run the following in this directory.

```sh
python3 -B minimal.py
python3 -B ../emu/run_isolated.py --initfs lean.cpio \
  --fixture ../fixture/hademo.vbdl --bundle ../fixture/haclient.vbdl \
  --name haclient --transient --seconds 10 \
  --expect 'haclient: Home Assistant Demo assets passed'
```

### Observed launch memory

The two runs used the same guest kernel, 167,051,264-byte demo bundle and HTTP client. Both passed verified boot and all six HTTP requests with Glass and host network relay disabled. The regular run prewarmed ten applications and evicted Notes when the client started. The focused test started only Home, the server and the client.

| Guest image | Free at Home launch | Free at server launch | Free at client launch |
| --- | ---: | ---: | ---: |
| initfs.cpio | 301,528 KiB | 118,600 KiB | 130,744 KiB |
| lean.cpio | 301,524 KiB | 271,724 KiB | 269,724 KiB |

These are runtime pool snapshots at process launch. The client test does not measure Ladybird's peak memory. To repeat the comparison, run the guest delivery test with each initfs and compare the process start lines in the two runtime logs.
