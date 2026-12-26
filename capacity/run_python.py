#!/usr/bin/env python3
"""Run the separate Python-enabled capacity image with the same disposable guest options."""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile

sys.dont_write_bytecode = True
from build import HERE, REVISION, RAM_MB, TREE, sha
from build_python_guest import PY_IMAGE, PY_REPORT, PY_WORK, PY_TREE, STOCK_HASH
from run_capacity import make_runner


def verified_image():
    info = json.loads(PY_REPORT.read_text())
    if (info["ram_mib"] != RAM_MB or info["pool_mib"] != 896 or info["revision"] != REVISION
            or not info["boot"]["verified_boot"] or not info["boot"]["boot_apps_bound"]
            or info["stock_sha256"] != STOCK_HASH or info["python_records"] != 567
            or info["programs"]["bin/python3"] != info["python_sha256"]
            or info["patch_sha256"] != sha(HERE / "lab.patch")):
        sys.exit("Rebuild the Python-enabled image before booting")
    for name in ("qemu64.bin", "qemu64.json", "initfs.cpio"):
        if sha(PY_IMAGE / name) != info["assets"][name]:
            sys.exit("Lab image mismatch for " + name)
    return info


def main():
    verified_image()
    script = make_runner()
    if script.count(str(TREE)) != 2:
        sys.exit("Review the lab paths before booting the Python guest")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=PY_WORK, prefix="launch-") as d:
        runner = Path(d) / "run_isolated.py"
        runner.write_text(script.replace(str(TREE), str(PY_TREE)))
        runpy.run_path(str(runner), run_name="__main__")


if __name__ == "__main__":
    main()
