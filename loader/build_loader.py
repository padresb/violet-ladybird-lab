#!/usr/bin/env python3
"""Build Violet's patched musl and developer-only Preview ramdisks. Never write to the app or normal Preview."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
BUILD = HERE / ".build"
STOCK_HASH = '5bdff2dcb33e697723fdc600273eaccf62f9bda89a86a35ecc64345261adcb47'
REV = '0b23070dde723306ecc7a61859d184f710fab2d7'
TOOLS = ('build_initfs.py','build_python.py','plain_path.py','violet_build_cas.py','violet_toolchain.py','elf_check.py','relro_seal.rs')
ARCH = 'aarch64'
LOADER = 'lib/ld-musl-aarch64.so.1'


def digest(b):
    return hashlib.sha256(b).hexdigest()


def checked(value, msg):
    if not value:
        raise SystemExit(msg)


def write(name, content):
    target = HERE / name
    if target.is_file() and digest(target.read_bytes()) == digest(content):
        return
    temp = target.with_name('.' + target.name + f'.{os.getpid()}.tmp')
    with temp.open('xb') as f:
        f.write(content)
    temp.replace(target)


def entries(data):
    pos = 0
    found = {}
    while pos + 110 <= len(data):
        start = pos
        checked(data[pos:pos+6] == b'070701', 'Only newc is supported')
        fields = [int(data[pos+6+8*i:pos+14+8*i], 16) for i in range(13)]
        mode, size, namelen = fields[1], fields[6], fields[11]
        pos += 110
        checked(1 < namelen <= 4096 and data[pos+namelen-1:pos+namelen] == b'\x00', 'invalid newc name')
        name = data[pos:pos+namelen-1].decode()
        pos = (pos + namelen + 3) & ~3
        body = data[pos:pos+size]
        pos = (pos + size + 3) & ~3
        checked(len(body) == size and pos <= len(data), 'truncated newc')
        if name == 'TRAILER!!!':
            checked(not size and not any(data[pos:]), 'invalid trailer')
            return found
        checked(name not in found and not name.startswith('/') and '..' not in name.split('/'), 'bad entry '+name)
        found[name] = (body, mode, data[start:pos])
    raise SystemExit("Missing newc trailer")


def package(kit, stock, extra, name):
    checked(not set(stock).intersection(extra), 'attempt to replace a stock file')
    recs = dict(stock)
    if 'apps/cdyn' in extra:
        key = 'apps/.home'
        text, mode, _ = stock[key]
        body = text.rstrip(b'\n') + b'\ncdyn\tDynamic\n'
        recs[key] = body, mode, kit.entry(key,body,mode)
    for key, value in extra.items():
        recs[key] = value, 0o100755, kit.entry(key,value,0o100755)
    dirs = sorted(k for k, (_,mode,_) in recs.items() if mode & 0o170000 == 0o040000)
    files = sorted(set(recs).difference(dirs))
    checked(not kit.release_gate({k:recs[k][:2] for k in files}, set(), False, ARCH), 'fixed executable in image')
    cpio = b''.join(recs[k][2] for k in dirs+files) + kit.entry('TRAILER!!!',b'',0)
    checked(len(cpio) <= kit.LIMIT and entries(cpio) == recs, 'newc verification failed')
    write(name,cpio)
    print(name,len(cpio),digest(cpio),flush=True)
    return {'sha256':digest(cpio),'bytes':len(cpio),'entries':len(recs),'elf_files':sum(recs[k][0].startswith(b'\x7fELF') for k in files)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--repo',type=Path,default=Path.home()/'Developer/VioletOS')
    ap.add_argument('--resources',type=Path,default=Path('/Applications/Violet Agent.app/Contents/Resources'))
    args = ap.parse_args()
    img = (args.resources/'Emulator/image/initfs.cpio').read_bytes()
    checked(digest(img) == STOCK_HASH, 'Preview release changed: verify the new source and image before adapting')
    stock = entries(img)
    checked('lib' in stock and 'apps/ladybird' in stock and LOADER not in stock, 'unexpected stock contents')
    for folder in ('tools','build/downloads','tmp','cas'):
        (BUILD/folder).mkdir(parents=True,exist_ok=True)
    for filename in TOOLS:
        src = subprocess.check_output(['git','-C',args.repo,'show',REV+':tools/'+filename])
        write('.build/tools/'+filename, src)
    (BUILD/'image/packages').mkdir(parents=True,exist_ok=True)
    write('.build/image/packages/violet_arch.py',subprocess.check_output(['git','-C',args.repo,'show',REV+':image/packages/violet_arch.py']))
    (BUILD/'targets/board').mkdir(parents=True,exist_ok=True)
    write('.build/targets/board/board.py',subprocess.check_output(['git','-C',args.repo,'show',REV+':targets/board/board.py']))
    kit = args.resources/'toolchain'
    os.environ.update(PATH=str(kit/'bin')+os.pathsep+os.environ['PATH'], TMPDIR=str(BUILD/'tmp'),
                      VIOLET_OPEN_LDSO='1',VIOLET_ARCH='aarch64',VIOLET_TOOLCHAIN_DIR=str(kit),VIOLET_CAS_DIR=str(BUILD/'cas'))
    sys.path.insert(0,str(BUILD/'tools'))
    import build_initfs as image
    import build_python
    _,url,expected = build_python.MUSL
    src = HERE/Path(url).name
    if not src.is_file():
        tmp = BUILD/'tmp/musl.tmp'
        subprocess.run(['curl','-fsSL','--retry','2',url,'-o',tmp],check=True)
        checked(digest(tmp.read_bytes()) == expected,'unexpected tarball')
        tmp.replace(src)
    checked(digest(src.read_bytes()) == expected,'musl source digest mismatch')
    write('.build/build/downloads/'+src.name,src.read_bytes())
    loader = image.stripped(image.musl_loader(ARCH))
    write('ld-musl-aarch64.so.1',loader)
    work = build_python.TARGETS[ARCH].work
    maps = (work/'musl-loader-src/ldso/dynlink.c').read_text()
    checked(all(p[1] in maps for p in image.LOADER_SEGMENTS) and '#define SEG_ALIGN' in maps,'mapping patches missing')
    checked(image.STACK_PROBE[1] in (work/'musl-loader-src/src/thread/pthread_getattr_np.c').read_text(),'stack probe patch missing')
    report = {'stock_sha256':STOCK_HASH,'source_revision':REV,'musl_url':url,'musl_sha256':expected,'loader_sha256':digest(loader),'loader_bytes':len(loader)}
    report['initfs.cpio'] = package(image,stock,{LOADER:loader},'initfs.cpio')
    sample_dir = BUILD/'probe'
    sample_dir.mkdir(exist_ok=True)
    write('.build/probe/main.c',subprocess.check_output(['git','-C',args.repo,'show',REV+':targets/qemu/abi-test-apps/cdyn/main.c']))
    image.build_c_dynamic(sample_dir,BUILD/'cdyn',ARCH)
    probe = (BUILD/'cdyn').read_bytes()
    elf = subprocess.check_output([kit/'bin/llvm-readelf','-ldW',BUILD/'cdyn'],text=True)
    checked('/'+LOADER in elf and '(NEEDED)' in elf and '[libc.so]' in elf,'wrong probe interpreter')
    write('cdyn',probe)
    report['cdyn_sha256']=digest(probe)
    report['initfs-probe.cpio'] = package(image,stock,{LOADER:loader,'apps/cdyn':probe},'initfs-probe.cpio')
    write('verification.json',(json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':
    main()
