#!/usr/bin/env python3
"""Rebuild just the Rust chrome from the pinned port, offline on an Apple Silicon Mac."""
import argparse
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
from variant import generate, replace

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
WORK = HERE / '.build'
TMP = WORK / 'tmp'
PORT = LAB / 'src/violet-ladybird'
LOADER = LAB / 'loader/ld-musl-aarch64.so.1'
TRIPLE = 'aarch64-unknown-linux-musl'
OS_REV = '0b23070dde723306ecc7a61859d184f710fab2d7'
INPUTS = ['Cargo.toml', 'build.rs', 'src/main.rs', 'src/feedback.rs', 'src/ffi.rs']
INPUT_SHA = 'e93a299357d23b58ea9863cf81513fb9fd44b5cc7a7110d1b642b5ed3f619312'
LOCK_SHA = '827c56e09c162c08fca8d734257084998c9898892c5fcfaaff67bfb5e0066e86'
LOADER_SHA = 'e0c2578efea8f2765451f9eae11b3cf21bd80c70fc36ce848592dbd63b783739'
PACKER_SHA = 'dadbae237477a0005dfccdc4c804563883c128a950170c8a2aad2705cb41e5fd'
VERIFY = runpy.run_path(str(LAB / 'tools/verify_browser.py'))


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def store(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def sources(repo):
    """Read only the pinned VioletOS files from the local object database."""
    archive = subprocess.check_output(['git', '-C', repo, '-c', 'protocol.allow=never', 'archive', '--format=tar', OS_REV,
        'apps/lib/violet', 'targets/moto-g-pure/credential.rs', 'apps/Cargo.lock', 'tools/vbundle.py', 'tools/elf_check.py',
        'runtime/open/bundle.rs', 'runtime/open/appstore.rs', 'services/storage/extent.rs'])
    base = WORK / 'os'
    with tarfile.open(fileobj=io.BytesIO(archive)) as src:
        for item in src:
            if item.isdir():
                continue
            require(item.isfile() and not item.name.startswith('/') and '..' not in Path(item.name).parts,
                    'Unexpected VioletOS archive member')
            store(base / item.name, src.extractfile(item).read())
    return base


def prepare(args, osroot, project, link):
    kit = args.kit
    chrome = PORT / 'chrome'
    files = {name:(chrome/name).read_bytes() for name in INPUTS}
    require(sha(b''.join(files.values())) == INPUT_SHA, 'Use the pinned, unmodified Violet Ladybird checkout')
    smoke = args.command == 'smoke'
    if smoke:
        files['src/main.rs'] = (HERE/'smoke.rs').read_bytes()
        files['build.rs'] = replace(files['build.rs'], b'dylib=violet_webview', b'dylib=sample')
    else:
        files['src/main.rs'] = generate(files['src/main.rs'].decode(), args.scale, args.css_width,
                                        args.diagnostics, args.dashboard, args.recover_paint, args.pace_animation,
                                        args.touch_damage).encode()
        if args.recover_paint:
            files['src/paint_recovery.rs'] = (HERE/'paint_recovery.rs').read_bytes()
        if args.pace_animation:
            files['src/pacing.rs'] = (HERE/'pacing.rs').read_bytes()
    for name, data in files.items():
        store(project / name, data)
    for module in ('profile.rs', 'raster.rs'):
        store(project/'src'/module, (HERE/module).read_bytes())
    header = (PORT/'shim/violet_webview.h').read_bytes()
    require(sha(header) == 'b2b709e44a45c7ed95050c63d9859276e90bc18018fc1ec98c971dde4ec1449d',
            'Unexpected shim header')
    store(project.parent/'shim/violet_webview.h', header)
    if not (project/'violet-sdk').exists():
        (project/'violet-sdk').symlink_to(osroot/'apps/lib/violet', target_is_directory=True)
    require((project/'violet-sdk').resolve() == osroot/'apps/lib/violet', 'Unexpected SDK link')
    cargo = WORK / 'cargo-home'
    if not (cargo/'registry').is_dir():
        shutil.copytree(kit/'cargo-home/registry', cargo/'registry')
    syslib = kit/'sysroot'/TRIPLE/'lib'
    bins = kit/'bin'
    flags = ['-C', 'target-cpu=cortex-a53', '-C', 'target-feature=-crt-static,-outline-atomics',
             '-C', 'linker-flavor=gcc', '-C', 'link-self-contained=no', '-C', 'relocation-model=pic',
             '-L', 'native='+str(link), '--remap-path-prefix='+str(HERE)+'=/violet',
             '--remap-path-prefix='+str(kit)+'=/toolchain']
    for arg in ['--target=aarch64-linux-musl', '-fuse-ld=lld', '-nostdlib', '-Wl,-z,max-page-size=65536',
                syslib/'Scrt1.o', syslib/'crti.o', syslib/'crtn.o']:
        flags += ['-C', 'link-arg='+str(arg)]
    env = dict(HOME=str(WORK), TMPDIR=str(TMP), PATH=str(bins)+':/usr/bin:/bin',
               CARGO_HOME=str(cargo), CARGO_NET_OFFLINE='true', CARGO_TARGET_DIR=str(project/'target'),
               CARGO_ENCODED_RUSTFLAGS='\x1f'.join(flags), RUSTC=str(bins/'rustc'),
               CC_aarch64_unknown_linux_musl=str(bins/'clang'), AR_aarch64_unknown_linux_musl=str(bins/'llvm-ar'),
               CFLAGS_aarch64_unknown_linux_musl='--target=aarch64-linux-musl -march=armv8-a -mcpu=cortex-a53 -mno-outline-atomics',
               CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=str(bins/'clang'),
               CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=str(bins/'host-cc'),
               SDKROOT=str(kit/'sdk/macosx-tbd'), SHIM_BUILD_DIR=str(link),
               VIOLET_APP_NAME='ldcheck' if smoke else 'ladybird-web')
    lock = project/'Cargo.lock'
    if not lock.is_file() or sha(lock.read_bytes()) != LOCK_SHA:
        store(lock, (osroot/'apps/Cargo.lock').read_bytes())
        subprocess.run([bins/'cargo','metadata','--format-version=1','--offline','--filter-platform',TRIPLE],
                       cwd=project, env=env, stdout=subprocess.DEVNULL, check=True)
        require(sha(lock.read_bytes()) == LOCK_SHA, 'SDK dependency graph changed')
    return env


def cargo(args, osroot, link):
    project = WORK / ('test-app' if args.command=='smoke' else 'chrome')
    env = prepare(args, osroot, project, link)
    mode = 'check' if args.command == 'check' else 'build'
    subprocess.run([args.kit/'bin/cargo', mode, '--frozen', '--release', '--target', TRIPLE],
                   cwd=project, env=env, check=True)
    return project/'target'/TRIPLE/'release/violet-ladybird'


def read_input(args):
    if args.command == 'smoke':
        path = LAB/'loader/ldcheck.vbdl'
        data = path.read_bytes()
        require(sha(data)=='a1643cef0a3e0736eec70dc5b2ae1d8f3ad8df35cbba835d36b02077e7d23c26',
                'Test fixture changed. Check the rebuilt ldcheck bundle before updating its pin.')
        return data
    folder = LAB/'build/browser'
    path = folder/'ladybird.vbdl'
    require(0 < path.stat().st_size <= 512 * 1024**2, 'Bad browser size')
    data = path.read_bytes()
    pins = (folder/'sources.txt').read_bytes()
    require(pins == VERIFY['SOURCES'], 'Unexpected browser sources')
    sums = f'{sha(data)}  ladybird.vbdl\n{sha(pins)}  sources.txt\n'.encode()
    require(sums == (folder/'SHA256SUMS').read_bytes(), 'Verify the original Actions ZIP first')
    VERIFY['inspect'](data)
    return data


def unpack(data, tree):
    """Only write safe, unique regular files. Confirm canonical serialization separately."""
    magic, version, flags, count, pos, length, m, ml, e, el, size, table, _, shift, _ = struct.unpack_from('<8s14I', data)
    require((magic,version,flags,shift,size)==(b'VBDL1\0\0\0',1,1,16,len(data)), 'Bad VBDL1 header')
    require(0<count<=16384 and pos+length==table<=4194304, 'Bad index range')
    expected = {}
    for _ in range(count):
        n, flag, mode, offset, length = struct.unpack_from('<HHIII',data,pos)
        name = data[pos+16:pos+16+n].decode()
        pos += 16 + (n+3)//4*4
        require(0<n<=512 and all(x not in ('','.','..') for x in name.split('/')), 'Bad member path')
        require(mode & ~0o777 == 0o100000 and flag == int(bool(mode & 0o111))
                and offset+length <= size and (not length or (offset >= table and offset % 65536 == 0)),
                'Bad file mode or extent')
        member = memoryview(data)[offset:offset+length]
        require(name not in expected, 'Duplicate entry')
        expected[name] = (mode,sha(member))
        if tree:
            target = tree/name
            target.parent.mkdir(exist_ok=True,parents=True)
            with target.open('xb') as f:
                f.write(member)
            target.chmod(mode & 0o777)
    require(pos == table, 'Index mismatch')
    return data[e:e+el].decode(), data[m:m+ml].decode(), expected


def link_inputs(args, tree, link):
    """Use the guest loader for libc. Keep link-only aliases outside the bundle."""
    require(sha(LOADER.read_bytes()) == LOADER_SHA, 'Guest loader changed')
    link.mkdir(parents=True, exist_ok=True)
    store(link/'libc.so', LOADER.read_bytes())
    soname = 'libsample.so' if args.command == 'smoke' else 'libviolet_webview.so'
    store(link/soname, (tree/'lib'/soname).read_bytes())
    if (tree/'lib/libgcc_s.so.1').is_file():
        store(link/'libgcc_s.so', (tree/'lib/libgcc_s.so.1').read_bytes())
    else:
        # Rust requests -lgcc_s for unwinding even with panic=abort. Use the
        # kit's real AArch64 unwind archive when no such guest DSO was shipped.
        archive = args.kit/'lib/rustlib'/TRIPLE/'lib/self-contained/libunwind.a'
        store(link/'libgcc_s.a', archive.read_bytes())
    return soname


def guard(binary, soname, name, osroot, pack, tree):
    raw = binary.read_bytes()
    elf = runpy.run_path(str(osroot/'tools/elf_check.py'))
    elf['check']({'bin/'+name:raw, 'lib/ld-musl-aarch64.so.1':LOADER.read_bytes()}, arch='aarch64')
    info = elf['inspect'](raw, arch='aarch64')
    require(info and info['relro'] and info['interp']=='/lib/ld-musl-aarch64.so.1', 'Bad loader or RELRO')
    obj = pack['Elf'](binary)
    deps = set(obj.needed())
    require({soname,'libc.so'} <= deps <= {soname,'libc.so','libgcc_s.so.1'}, 'Unexpected dynamic dependencies')
    require(obj.runpath() == '$ORIGIN/../lib:/apps/'+name+'/lib', 'Unexpected RUNPATH')
    require(any(t == 30 and v & 8 for t,v in obj.dynamic), 'Missing BIND_NOW')
    require(any(p[0] == pack['PT_GNU_STACK'] and not p[1]&1 for p in obj.phdrs), 'Stack permissions')
    defined = pack['Elf'](LOADER).dynsyms()[0]
    for dep in deps - {'libc.so'}:
        defined |= pack['Elf'](tree/'lib'/dep).dynsyms()[0]
    missing = obj.dynsyms()[1] - defined
    require(not missing, 'Unresolved imports: '+', '.join(sorted(missing)[:10]))
    require(str(Path.home()).encode() not in raw, 'Build path leaked into the chrome')
    return sorted(deps)


def build(args, osroot, dest):
    smoke = args.command == 'smoke'
    app = 'ldcheck' if smoke else 'ladybird-web'
    packer = PORT/'scripts/pack-bundle.py'
    require(sha(packer.read_bytes()) == PACKER_SHA, 'Unexpected port packer')
    pack = runpy.run_path(str(packer))
    bundle = runpy.run_path(str(osroot/'tools/vbundle.py'))['pack_bundle']
    with tempfile.TemporaryDirectory(dir=TMP) as td:
        base = Path(td)
        tree = base/'tree'
        data = read_input(args)
        initial = sha(data)
        entry, manifest, members = unpack(data,tree)
        require(entry == ('bin/ldcheck' if smoke else 'bin/ladybird'), 'Wrong entry')
        require(sha(bundle(tree, entry, manifest)) == initial, 'Original bundle did not round-trip exactly')
        del data
        link = WORK/'inputs'/initial
        soname = link_inputs(args,tree,link)
        binary = cargo(args,osroot,link)
        deps = guard(binary, soname, app, osroot, pack, tree)
        before = sha((tree/entry).read_bytes())
        shutil.copyfile(binary, tree/entry)
        after = sha((tree/entry).read_bytes())
        limits = pack['Limits'](osroot)
        if not smoke:
            pack['check_root'](tree,entry,app,limits,LOADER)
        result = bundle(tree, entry, manifest)
        pack['check_blob'](result, entry, limits)
        members[entry] = (members[entry][0], after)
        require(unpack(result, None) == (entry, manifest, members), 'Unexpected change outside the Rust executable')
        if not smoke:
            VERIFY['inspect'](result)
        report = dict(input_sha256=initial, output_sha256=sha(result), entry=entry,
                      manifest_sha256=sha(manifest.encode()), old_entry_sha256=before,
                      new_entry_sha256=after, needed=deps, bytes=len(result),
                      unchanged_files=len(members)-1, smoke=smoke, diagnostics=smoke or args.diagnostics)
        if not smoke:
            report.update(scale=args.scale, css_width=args.css_width, dashboard=args.dashboard)
            if args.recover_paint:
                report['recover_paint'] = True
            if args.pace_animation:
                report['pace_animation'] = True
            if args.touch_damage:
                report['touch_damage'] = True
        out = base/'out'
        out.mkdir()
        (out/(app+'.vbdl')).write_bytes(result)
        (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        out.rename(dest)
        print(json.dumps(report,indent=2),flush=True)
        print(dest/(app+'.vbdl'),flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['check','smoke','build'])
    p.add_argument('--repo',type=Path,default=Path.home()/'Developer/VioletOS')
    p.add_argument('--kit',type=Path,default=Path('/Applications/Violet Agent.app/Contents/Resources/toolchain'))
    p.add_argument('--scale',type=int,choices=[1,2],default=1,help='Physical pixels per renderer pixel')
    p.add_argument('--css-width',type=int,default=360)
    p.add_argument('--diagnostics',action='store_true')
    p.add_argument('--dashboard',action='store_true',help='Open only the guest demo at startup and omit the browser toolbar')
    p.add_argument('--recover-paint', action='store_true', help='Request a fresh engine frame after unanswered page input')
    p.add_argument('--pace-animation', action='store_true', help='Pace sustained page animation at approximately 20 fps')
    p.add_argument('--touch-damage', action='store_true', help='Redraw only the touch mark when the page stays still')
    p.add_argument('--label',help='New result subdirectory under retarget/out')
    args = p.parse_args()
    args.kit = args.kit.resolve()
    if args.command=='smoke' and (args.diagnostics or args.dashboard or args.recover_paint or args.pace_animation or args.touch_damage or args.scale!=1 or args.css_width!=360):
        p.error('The link smoke test has no browser surface')
    label = args.label or args.command
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',label):
        p.error('Use a simple label')
    dest = HERE/'out'/label
    if args.command != 'check' and dest.exists():
        p.error('Choose a fresh --label for this run')
    os.umask(0o077)
    TMP.mkdir(exist_ok=True,parents=True)
    dest.parent.mkdir(exist_ok=True)
    with (WORK/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        osroot = sources(args.repo)
        if args.command == 'check':
            cargo(args,osroot,WORK/'inputs/check')
        else:
            build(args,osroot,dest)


if __name__ == '__main__':
    main()
