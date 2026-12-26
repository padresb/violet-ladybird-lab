#!/usr/bin/env python3
"""Build the second isolated simulator image with the stock ARM64 Python runtime."""
import os
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
from build import HERE, IMAGE, TREE, build_guest

PY_WORK = HERE / ".build-python"
PY_TREE = PY_WORK / TREE.name
PY_IMAGE = PY_TREE / IMAGE.relative_to(TREE)
PY_REPORT = HERE / "python-image.json"
STOCK = Path("/Applications/Violet Agent.app/Contents/Resources/Emulator/image/initfs.cpio")
sys.path.insert(0, str(HERE.parent / "loader"))
from build_loader import entries, digest, STOCK_HASH


def main():
    original = STOCK.read_bytes()
    if digest(original) != STOCK_HASH:
        sys.exit("Unexpected Preview version. Review the pinned Python source image first.")
    records = {name: (body, mode) for name, (body, mode, _) in entries(original).items()
               if name == "bin/python3" or name.startswith("lib/python3.12/")}
    if len(records) != 567 or not records["bin/python3"][0].startswith(b"\x7fELF"):
        sys.exit("Unexpected stock Python records")
    PY_WORK.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PY_WORK) as stage:
        for name, (body, mode) in records.items():
            if mode == 0o40755:
                continue
            if mode not in (0o100644, 0o100755):
                sys.exit("Unexpected staged file mode")
            dest = Path(stage) / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(body)
            dest.chmod(mode & 0o777)
        report = build_guest(PY_WORK, PY_TREE, PY_IMAGE, Path(stage))
    actual = entries((PY_IMAGE / "initfs.cpio").read_bytes())
    if any(actual[name][:2] != item for name,item in records.items()):
        sys.exit("The packaged Python distribution differs from the checked stock files")
    report.update(stock_sha256=STOCK_HASH, python_records=len(records),
                  python_sha256=digest(records["bin/python3"][0]))
    import json
    PY_REPORT.write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
