# Offline Home Assistant demo on VioletOS

Two separate AArch64 guest apps test delivery of the official Home Assistant frontend demo. The `hademo` app serves the packaged assets at `http://127.0.0.1:8123/` inside VioletOS. The `haclient` app checks the returned headers, lengths, and selected response content. This test covers HTTP delivery. Browser rendering and interaction require a separate Ladybird run.

The fixture contains mock demo data. There is no Home Assistant backend, proxy, external listener, or connection to a private home. VioletOS grants the server access to other apps through its `serve: apps` manifest. Only the disposable guest has the network permissions used by this test. The runner disables the network relay and Mac rendering.

## Replay

Run these commands from the fixture directory after building the sibling `loader/initfs.cpio`. Use the prebuilt bundles to skip the first two commands. The extraction step requires a new output directory, so omit it if the verified demo is already present.

```sh
python3 -B ../tools/prepare_demo.py ../src/ha-demo-dist.zip ../src/demo
python3 -B make_fixture.py --site ../src/demo
python3 -B ../emu/run_isolated.py --initfs ../loader/initfs.cpio \
  --fixture hademo.vbdl --bundle haclient.vbdl --name haclient \
  --transient --seconds 10 --expect 'haclient: Home Assistant Demo assets passed'
```

The probe expects the demo pinned by `prepare_demo.py`. It reads the HTML, discovers the main script via modulepreload, resolves JavaScript chunk 1002 from its Rspack table, and retrieves the manifest, loading SVG and Roboto font. Use the default uncompressed fixture for this probe. The optional `--gzip` build requires a browser advertising gzip support.

Check the result folder's `run.json` for verified boot, disabled relay and expected marker. In `runtime.log`, look for `hademo GET` lines for the index, main script and initial JavaScript chunks. The server logs only the first few responses and omits request headers and query strings.

## Faster fixture installation

Run from this directory. Keep the ordinary fixture for baseline tests. The gzip build has separate filenames and a guest client that checks encoding negotiation. It reduces the installed demo from 159 MiB to 36 MiB. Only clients that explicitly accept gzip can read compressed assets. The verifier checks both payloads against the pinned ZIP, including exact decompressed bytes and content types for all 3,773 files. The ZIP's `_headers` hosting configuration is excluded.

```sh
python3 -B make_fixture.py --site ../src/demo --gzip
python3 -B ../tools/verify_demo.py ../src/ha-demo-dist.zip hademo.vbdl gzip-hademo.vbdl
python3 -B ../capacity/run_capacity.py --fixture gzip-hademo.vbdl \
  --bundle gzip-haclient.vbdl --name haclient --transient --seconds 9 \
  --expect 'haclient: gzip delivery passed'
LAB_GUEST=capacity LAB_GZIP=1 bash ../run-lab.sh demo
```

The last two commands require the expanded simulator. The last also needs the verified browser. The unmodified demo launcher validates the site against the archive before each launch, so keep `src/ha-demo-dist.zip` in place.

## Synthetic regression test

This small test avoids a dependency on the public artifact. It covers the root page, JavaScript, a 128 KiB body spanning multiple socket buffers, HEAD, a missing file, an invalid path, a wrong host, and an unsupported method.

```sh
python3 -B make_fixture.py --test
python3 -B ../emu/run_isolated.py --initfs ../loader/initfs.cpio \
  --fixture test-hademo.vbdl --bundle test-haclient.vbdl --name haclient \
  --transient --seconds 9 --expect 'haclient: loopback passed'
```
