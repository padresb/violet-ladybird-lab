#!/usr/bin/env python3
"""Compile and package the isolated memory probe with the standard ELF gate."""
from pathlib import Path
import os
import sys
import tempfile

sys.dont_write_bytecode = True
from build import HERE, TREE, WORK, sha

kit = WORK / "kit"
sys.path.insert(0, str(TREE / "tools"))
os.environ.update(PATH=str(kit / "bin")+":/usr/bin:/bin:/usr/sbin:/sbin",
                  VIOLET_ARCH="aarch64", VIOLET_TOOLCHAIN_DIR=str(kit), VIOLET_CAS_DIR=str(WORK / "cas"),
                  HOME=str(WORK / "home"), TMPDIR=str(WORK / "temp"))
import build_initfs
import vbundle

with tempfile.TemporaryDirectory(dir=WORK) as stage:
    root = Path(stage)
    app = root / "bin/capcheck"
    app.parent.mkdir()
    build_initfs.build_rust(HERE / "capacity_probe.rs", app, "aarch64")
    app.with_suffix(".d").unlink(missing_ok=True)
    app.chmod(0o755)
    build_initfs.release_gate({"bin/capcheck":(app.read_bytes(),0o100755)}, set(), False, "aarch64")
    vbdl = HERE / "capcheck.vbdl"
    vbdl.write_bytes(vbundle.pack_bundle(root, "bin/capcheck", "", chunked=True))
    print(vbdl.name, sha(vbdl))
