#!/usr/bin/env python3
"""Assemble a guest-only Python mock and independent ARM64 Rust client."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'fixture'))
import make_fixture as pack


def main():
    pack.WORK = HERE/'.build'
    pack.setup(Path.home()/'Developer/VioletOS', Path('/Applications/Violet Agent.app/Contents/Resources/toolchain'))
    import build_initfs
    import vbundle
    with TemporaryDirectory(dir=pack.WORK/'tmp') as tmp:
        for name in ('hademo', 'wsclient'):
            root = Path(tmp)/name
            root.mkdir()
            caps = 'caps: net\n'
            if name == 'hademo':
                ep = 'server.py'
                caps += 'serve: apps\n'
                for file in ('server.py', 'index.html'):
                    shutil.copyfile(HERE/file, root/file)
                    (root/file).chmod(0o644)
                compile((root/ep).read_bytes(), ep, 'exec')
            else:
                ep = 'wsclient'
                build_initfs.build_rust(HERE/'client.rs', root/ep, 'aarch64')
                (root/(ep+'.d')).unlink(missing_ok=True)
                build_initfs.release_gate({ep:((root/ep).read_bytes(),0o100755)},set(),False,'aarch64')
            (root/ep).chmod(0o755)
            blob = vbundle.pack_bundle(root, ep, caps, chunked=True)
            out = Path(tmp)/(name+'.vbdl')
            out.write_bytes(blob)
            out.replace(HERE/out.name)
            report = dict(app=name, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
                          role='HA WebSocket protocol test', mock=True)
            (HERE/(name+'.json')).write_text(json.dumps(report, indent=2)+'\n')
            print(name, len(blob), report['sha256'])


if __name__ == '__main__':
    main()
