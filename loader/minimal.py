#!/usr/bin/env python3
"""Build an optional test-only image with no Home prewarming candidates.

Run after build_loader.py. The output stays next to this script. The input
image, ordinary Preview, kernel and application bundles are never rewritten.
"""
import json
import sys

sys.dont_write_bytecode = True
from build_loader import BUILD, HERE, LOADER, checked, digest, entries, package, write

BASE = 'f56e4e89115ef57a21abfb379e6f1631c268b1b1e4b67a75e6536443700f03f0'
HOME = 'apps/.home'
# VioletOS 0b23070, runtime/open/mod.rs, warm_tick(). Only remove candidates
# actually present in this exact image. The separate locomo app is absent.
WARM = frozenset((
    'settings', 'notes', 'music', 'locomo', 'recorder', 'store', 'calculator',
    'compass', 'maps', 'health', 'chess', 'pixels', 'missions', 'myviolet',
))


def main():
    image_bytes = (HERE / 'initfs.cpio').read_bytes()
    checked(digest(image_bytes) == BASE, 'Expected the pinned loader/initfs.cpio')
    checked((BUILD / 'tools/build_initfs.py').is_file(), 'Run build_loader.py first')
    sys.path.insert(0, str(BUILD / 'tools'))
    import build_initfs as kit

    original = entries(image_bytes)
    retain = {'apps/home', 'apps/agent', 'apps/ladybird', 'apps/.manifests', LOADER}
    checked(retain <= set(original), 'Missing browser-test prerequisites')
    drop = {f'apps/{name}' for name in WARM} & set(original)
    title, mode, _ = original[HOME]
    kept = []
    removed = set()
    for row in title.splitlines(keepends=True):
        name = row.split(b'\t', 1)[0].decode('utf-8')
        if name in WARM:
            removed.add('apps/' + name)
        else:
            kept.append(row)
    checked(removed == drop and len(drop) == 13, 'Unexpected prewarm candidates')
    updated = b''.join(kept)
    lean = {name: rec for name, rec in original.items() if name not in drop}
    lean[HOME] = updated, mode, kit.entry(HOME, updated, mode)
    # package() also applies VioletOS's ELF release checks and rereads the image.
    report = package(kit, lean, {}, 'lean.cpio')
    result = entries((HERE / 'lean.cpio').read_bytes())
    checked(set(original) - set(result) == drop and set(result) <= set(original),
            'Unexpected content in lean image')
    changed = {name for name, rec in result.items() if original[name] != rec}
    checked(changed == {HOME}, 'Unexpected changes to retained records')
    report.update(base_sha256=BASE, removed=sorted(drop), changed=sorted(changed),
                  embedded_commit=original['etc/violet-commit'][0].decode().strip())
    write('lean.json', (json.dumps(report, indent=2) + '\n').encode())


if __name__ == '__main__':
    main()
