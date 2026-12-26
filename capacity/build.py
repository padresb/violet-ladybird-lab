#!/usr/bin/env python3
"""Build the lab-only QEMU64 image from private copies of pinned inputs."""
from pathlib import Path
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
from preflight import HERE, KIT, ROOT

REVISION = "0b23070dde723306ecc7a61859d184f710fab2d7"
WORK = HERE / ".build"
TREE = WORK / "VioletOS"
IMAGE = TREE / "build/sel4/qemu-aarch64"
MUSL = "a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4"
RAM_MB = 1536


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(work, tree):
    subprocess.run([sys.executable, "-B", HERE / "preflight.py"], check=True, stdout=subprocess.DEVNULL)
    check = json.loads((HERE / "preflight.json").read_text())
    if not check["ready"] or check["revision"] != REVISION:
        sys.exit("Need the pinned VioletOS tree and all three checked archives")
    for dir in ("home", "temp", "cas", "cargo"):
        (work / dir).mkdir(parents=True, exist_ok=True)
    kit = work / "kit"
    if not kit.exists():
        kit.symlink_to(KIT)
    if kit.resolve() != KIT.resolve():
        sys.exit("Unexpected toolchain")
    if not tree.exists():
        tree.mkdir()
        with subprocess.Popen(["git", "-C", ROOT, "archive", REVISION], stdout=subprocess.PIPE) as git:
            subprocess.run(["tar", "-x", "-C", tree], stdin=git.stdout, check=True)
            if git.wait():
                sys.exit("Source extraction failed")
    for name, info in check["archives"].items():
        target = tree / "build/sel4/downloads" / f"{name}.tar.gz"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(info["path"], target)
    musl = HERE.parent / "loader/musl-1.2.5.tar.gz"
    if sha(musl) != MUSL:
        sys.exit("Incorrect musl source")
    target = tree / "build/downloads" / musl.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(musl, target)
    if not (work / "cargo/registry/cache").exists():
        shutil.copytree(kit / "cargo-home", work / "cargo", dirs_exist_ok=True)
    # Run the upstream schema checks with all diagnostics visible. The stock
    # success-message filter uses shell process substitution unavailable here.
    lint = work / "host-tools/xmllint.sh"
    lint.parent.mkdir(exist_ok=True)
    if not lint.is_symlink():
        lint.symlink_to("/usr/bin/xmllint")
    if lint.resolve(strict=True) != Path("/usr/bin/xmllint").resolve(strict=True):
        sys.exit("Need the system XML validator")
    return kit


def adjust(tree):
    changes = []
    def change(name, replacements):
        old = subprocess.check_output(["git", "-C", ROOT, "show", f"{REVISION}:{name}"], text=True)
        new = old
        for source, replacement in replacements:
            if new.count(source) != 1:
                sys.exit("Unexpected source " + name)
            new = new.replace(source, replacement)
        target = tree / name
        if target.read_text() != new:
            target.write_text(new)
        changes.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/"+name, "b/"+name))

    change("targets/board/qemu64.json", [
        ('"size": "0x40000000", "what": "RAM QEMU gives the machine (-m 1G)"',
         '"size": "0x60000000", "what": "RAM QEMU gives the machine (-m 1536M)"'),
        ('"memory": "1G"', '"memory": "1536M"')])
    change("system/supervisor/supervisor.c", [
        ('enum { PROCMGR_BITS = 18 };', 'enum { PROCMGR_BITS = VM_AARCH64 ? 19 : 18 };'),
        ('  give_pm(PM_SLOT_POOL + 1, device_untyped(0x60000000, 28));',
         '''  give_pm(PM_SLOT_POOL + 1, device_untyped(0x60000000, 28));
#if VM_AARCH64
  // Lab QEMU64 has 512 MiB of additional RAM, immediately above stock RAM.
  give_pm(PM_SLOT_POOL + 2, device_untyped(0x80000000, 29));
#endif''')])
    change("runtime/open/pages.rs", [
        ('pub const POOL_CNODE_BITS: u32 = BOARD_CNODE_BITS[BOARD];',
         '''const LAB_QEMU64: bool = BOARD == 0 && cfg!(target_arch = "aarch64");
pub const POOL_CNODE_BITS: u32 = if LAB_QEMU64 { 19 } else { BOARD_CNODE_BITS[BOARD] };'''),
        ('pub const POOL_BITS: &[u32] = BOARD_POOL_BITS[BOARD];',
         'pub const POOL_BITS: &[u32] = if LAB_QEMU64 { &[27, 28, 29] } else { BOARD_POOL_BITS[BOARD] };')])
    patch = HERE / "lab.patch"
    text = "".join(changes)
    if not patch.is_file():
        patch.write_text(text)
    elif patch.read_text() != text:
        sys.exit("Unexpected simulator patch, verify lab.patch")


def build_guest(work, tree, image, extra=None):
    kit = prepare(work, tree)
    adjust(tree)
    include = {"agent", "home"}
    skip = [d.name for folder in ("apps/open", "targets/qemu64/test-apps")
            for d in (tree / folder).iterdir() if d.is_dir() and d.name not in include]
    env = dict(HOME=str(work / "home"), TMPDIR=str(work / "temp"),
               CMAKE_INCLUDE_PATH=str(work / "host-tools"),
               CARGO_HOME=str(work / "cargo"), CARGO_NET_OFFLINE="true",
               PATH=str(kit / "bin")+":/usr/bin:/bin:/usr/sbin:/sbin",
               VIOLET_TOOLCHAIN_DIR=str(kit), PYTHONHOME=str(kit), PYTHONDONTWRITEBYTECODE="1",
               VIOLET_CAS_DIR=str(work / "cas"), VIOLET_ARCH="aarch64", VIOLET_BOOT_BIND_APPS="1",
               VIOLET_OPEN_LDSO="1", VIOLET_OPEN_NO_PYTHON="1", VIOLET_OPEN_SKIP=",".join(sorted(skip)),
               VIOLET_BASE_COMMIT=REVISION, PYTHONUNBUFFERED="1", LC_ALL="C")
    if extra is not None:
        env["VIOLET_INITFS_EXTRA"] = str(extra)
    subprocess.run(["python3", "-B", "tools/build_sel4.py", "qemu"], env=env, cwd=tree, check=True)
    boot = json.loads((image / "differences.json").read_text())
    if not (boot["verified_boot"] and boot["boot_apps_bound"]):
        sys.exit("Expected a verified, initfs-bound guest")
    sys.path.insert(0, str(HERE.parent / "loader"))
    from build_loader import entries, digest, LOADER
    files = entries((image / "initfs.cpio").read_bytes())
    programs = {name: digest(v[0]) for name,v in files.items() if v[0].startswith(b"\x7fELF")}
    required = {"apps/home", "apps/agent", LOADER} | ({"bin/python3"} if extra else set())
    if set(programs) != required or programs[LOADER] != "e0c2578efea8f2765451f9eae11b3cf21bd80c70fc36ce848592dbd63b783739":
        sys.exit("Unexpected lab initfs executables")
    report = dict(revision=REVISION, programs=programs, image=str(image.relative_to(HERE)), ram_mib=RAM_MB, pool_mib=896,
                  patch_sha256=sha(HERE / "lab.patch"), boot=boot,
                  assets={x:sha(image/x) for x in ["qemu64.bin","qemu64.json","initfs.cpio"]})
    return report


def main():
    report = build_guest(WORK, TREE, IMAGE)
    (HERE / "image.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
