#!/usr/bin/env python3
"""Boot the separately built 1536 MiB QEMU64 lab guest using disposable storage."""
import json
from pathlib import Path
import os
import sys
import tempfile

sys.dont_write_bytecode = True
from build import HERE, IMAGE, WORK, TREE, RAM_MB, REVISION, sha


def make_runner():
    emu = HERE.parent / "emu"
    script = (emu / "run_isolated.py").read_text()

    # Apply the lab's private machine layout to a temporary copy only.
    for old, new in [
        ('Only the OS build and emulator executable are read from the installed app.',
         '1536 MiB guest. Only the emulator executable comes from the installed app.'),
        ('HERE = Path(__file__).resolve().parent', f'HERE = Path({str(HERE)!r})\nsys.path.insert(0, {str(emu)!r})'),
        ('image = args.app / "Contents/Resources/Emulator/image"', f'image = Path({str(IMAGE)!r})'),
        ('stream.truncate(1024 * MIB)', f'stream.truncate(({RAM_MB} if path == ram else 1024) * MIB)'),
        ('cmd[0] = str(executable)', f'cmd[0] = str(executable)\n        cmd[cmd.index("-m")+1] = "{RAM_MB}M"'),
        ('memory-backend-file,id=ram,size=1G,', f'memory-backend-file,id=ram,size={RAM_MB}M,'),
        ('report.update(initfs_sha256=digest(initfs),',
         f'report.update(lab_ram_mib={RAM_MB}, lab_pool_mib=896, boot_apps_bound=True, initfs_sha256=digest(initfs),'),
        ('HERE / "GuestView.m"', f'Path({str(emu / "GuestView.m")!r})'),
        ('    parser.add_argument("--repo", type=Path, default=Path.home() / "Developer/VioletOS")',
         f'    parser.set_defaults(repo=Path({str(TREE)!r}))'),
        ('    parser.add_argument("--initfs", type=Path, help="Use a separate initfs.cpio with the installed kernel")',
         '    parser.set_defaults(initfs=None)'),
        ('    parser.add_argument("--app", type=Path, default=Path("/Applications/Violet Agent.app"))',
         '    parser.set_defaults(app=Path("/Applications/Violet Agent.app"))')
    ]:
        if script.count(old) != 1:
            raise RuntimeError("Review updated emu/run_isolated.py before booting capacity guest")
        script = script.replace(old, new)
    return script


def main():
    info = json.loads((HERE / "image.json").read_text())
    if (info["ram_mib"] != RAM_MB or info["pool_mib"] != 896 or info["revision"] != REVISION
            or not info["boot"]["verified_boot"] or not info["boot"]["boot_apps_bound"]
            or info["patch_sha256"] != sha(HERE / "lab.patch")):
        sys.exit("Rebuild the lab image before booting")
    for name in ("qemu64.bin", "qemu64.json", "initfs.cpio"):
        if sha(IMAGE / name) != info["assets"][name]:
            sys.exit("Lab image mismatch for " + name)
    import subprocess
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=WORK, prefix="launch-") as d:
        runner = Path(d) / "run_isolated.py"
        runner.write_text(make_runner())
        return subprocess.call([sys.executable, "-B", str(runner), *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
