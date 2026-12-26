#!/usr/bin/env python3
"""Optional bulk transfer tuning on a temporary local copy of the lab runner."""
from pathlib import Path
import argparse
import json
import os
import runpy
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB / 'capacity'))
from build import HERE as CAPACITY, TREE, IMAGE, REVISION, RAM_MB, sha
from run_capacity import make_runner


def replace(script, old, new):
    if script.count(old) != 1:
        raise RuntimeError('Runner changed. Review the transfer code before booting.')
    return script.replace(old, new)


def guest_script(guest):
    emu = LAB / 'emu'
    if guest == 'lean':
        script = (emu / 'run_isolated.py').read_text()
        script = replace(script, 'HERE = Path(__file__).resolve().parent',
                         f'HERE = Path({str(emu)!r})\nsys.path.insert(0, {str(emu)!r})')
        stock = LAB / 'loader/lean.cpio'
        if sha(stock) != '2287296eb028a3cdb98eee3ba597836cd209170c9471e9bc503e1a4149cae681':
            sys.exit('Expected the checked lean guest')
        return replace(script,
            '    parser.add_argument("--initfs", type=Path, help="Use a separate initfs.cpio with the installed kernel")',
            f'    parser.set_defaults(initfs=Path({str(stock)!r}))')
    if guest == 'python':
        from run_python import verified_image, PY_TREE
        verified_image()
        script = make_runner()
        if script.count(str(TREE)) != 2:
            sys.exit("Unexpected Python guest paths")
        return script.replace(str(TREE), str(PY_TREE))
    info = json.loads((CAPACITY / 'image.json').read_text())
    if (info['ram_mib'] != RAM_MB or info['revision'] != REVISION or info['pool_mib'] != 896
            or not info['boot']['verified_boot'] or not info['boot']['boot_apps_bound']
            or info['patch_sha256'] != sha(CAPACITY / 'lab.patch')
            or any(info['assets'][name] != sha(IMAGE / name) for name in ('qemu64.bin', 'qemu64.json', 'initfs.cpio'))):
        sys.exit('Expected the checked capacity image')
    return make_runner()


def tune(script, chunk_kib, poll_ms):
    # Keep normal guest waits, prompt matching and state checks. Only install
    # chunk replies use the shorter polling interval.
    script = replace(script, 'source.read(65536)', f'source.read({chunk_kib} * 1024)')
    script = replace(script, '            time.sleep(.002)',
                     f'            time.sleep({poll_ms/1000!r} if getattr(self, "_transfer", False) else .002)')
    script = replace(script, '            mon.request(10, "", sent, chunk)',
                     '''            mon._transfer = True
            try:
                ack = mon.request(10, "", sent, chunk)
            finally:
                mon._transfer = False
            if not ack.get("ok") or ack.get("stage") != "chunk":
                raise RuntimeError("Guest did not acknowledge this install chunk")''')
    script = replace(script, '    report["commit"] = commit',
                     f'''    if commit.get("name") != name or not commit.get("persisted"):
        raise RuntimeError("Guest did not persist the expected bundle")
    report["transfer"] = {{"chunk_kib": {chunk_kib}, "poll_ms": {poll_ms!r},
                          "chunks": (size + {chunk_kib}*1024 - 1) // ({chunk_kib}*1024)}}
    report["commit"] = commit''')
    script = replace(script, 'tempfile.mkdtemp(dir=HERE, prefix="result-")',
                     f'tempfile.mkdtemp(dir={str(HERE)!r}, prefix="result-")')
    return replace(script, 'tempfile.TemporaryDirectory(dir=HERE, prefix="temporary-")',
                   f'tempfile.TemporaryDirectory(dir={str(HERE)!r}, prefix="temporary-")')


def main():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, add_help=False)
    args.add_argument('--guest', choices=('lean', 'capacity', 'python'), default='lean')
    args.add_argument('--chunk-kib', type=int, choices=(64,128,256), default=256)
    args.add_argument('--poll-ms', type=float, choices=(.25,.5,1.,2.), default=.5)
    config, remaining = args.parse_known_args()
    if '-h' in remaining or '--help' in remaining:
        args.print_help()
        print('Other options are inherited from the selected lab launcher.', flush=True)
    os.umask(0o077)
    script = tune(guest_script(config.guest), config.chunk_kib, config.poll_ms)
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        file = Path(temp) / 'run_isolated.py'
        file.write_text(script)
        sys.argv = [str(file), *remaining]
        runpy.run_path(str(file), run_name='__main__')


if __name__ == '__main__':
    main()
