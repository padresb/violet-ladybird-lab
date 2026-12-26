#!/usr/bin/env python3
"""Apply the lab WebSocket verifier with the Python capacity image pinned."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from run_python import HERE, PY_IMAGE, verified_image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["native", "browser"])
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    folder = args.result.resolve()
    if HERE not in folder.parents or not folder.is_dir():
        sys.exit("Check a result under the capacity directory")
    info = verified_image()
    report = json.loads((folder / "run.json").read_text())
    if (report["kernel_sha256"] != info["assets"]["qemu64.bin"] or not report["boot_apps_bound"]
            or report["lab_ram_mib"] != info['ram_mib'] or report['lab_pool_mib'] != info['pool_mib']):
        sys.exit("Results refer to a different guest image")
    os.umask(0o077)
    spec = importlib.util.spec_from_file_location('ws_guest', HERE.parent / 'websocket/run.py')
    ws = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ws)
    ws.INITFS = PY_IMAGE / 'initfs.cpio'
    if args.mode == 'browser':
        subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=ws.BROWSER.parent, check=True)
        client = ws.BROWSER
    else:
        client = ws.bundle('wsclient')
    ws.verify(folder, args.mode, ws.bundle('hademo'), client)


if __name__ == "__main__":
    main()
