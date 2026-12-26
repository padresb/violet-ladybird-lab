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
