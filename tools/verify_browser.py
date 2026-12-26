#!/usr/bin/env python3
"""Verify a lab Actions artifact and extract only the three expected files."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import tempfile
from zipfile import ZipFile

SOURCES = b"""VioletOS 0b23070dde723306ecc7a61859d184f710fab2d7
Port 87027179b20eb77ca7313b6fac64d8f5db18805b
Ladybird 21702e463c62b3d82f1994be8726c43689713f33
"""
CONTENTS = {'sources.txt':1024, 'SHA256SUMS':1024, 'ladybird.vbdl': 512 * 1024**2}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def sha(contents):
    return hashlib.sha256(contents).hexdigest()


def inspect(blob):
    magic, v, flags, count, index, length, manifest, ml, entry, el, total, table, tl, shift, _ = struct.unpack_from('<8s14I', blob)
    require((magic,v,flags,total,shift) == (b'VBDL1\0\0\0',1,1,len(blob),16), 'Expected a chunked VBDL1 bundle')
    require(blob[entry:entry+el]==b'bin/ladybird', 'Unexpected entry point')
    rules = [s.strip() for s in blob[manifest:manifest+ml].splitlines() if s.strip() and not s.lstrip().startswith(b'#')]
    require(rules == [b'caps: net audio-out'], 'Unexpected manifest permissions')
    chunk = 1 << shift
    start = (table+tl+chunk-1)//chunk*chunk
    require(table == index + length and total % chunk == 0 and tl == (total-start)//chunk*32, 'Invalid hash table')
    for k, offset in enumerate(range(start,total,chunk)):
        require(hashlib.sha256(blob[offset:offset+chunk]).digest()==blob[table+32*k:table+32*(k+1)], 'Chunk checksum mismatch')
    names = set()
    libraries = set()
    embedded_js = False
    pos = index
    for _ in range(count):
        n, _, _, offset, size = struct.unpack_from('<HHIII',blob,pos)
        name = blob[pos+16:pos+16+n].decode('utf8')
        pos += 16 + (n+3)//4*4
        require(name not in names and all(s not in ('','.','..') for s in name.split('/')), 'Unexpected path')
        names.add(name)
        require(offset+size<=total and (size==0 or offset>=start and offset%chunk==0), 'Invalid extent')
        if name.startswith(('bin/','libexec/','lib/')):
            require(blob[offset:offset+6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',blob,offset+18)[0]==183,
                    'Expected an ARM64 ELF for '+name)
            if name.startswith('lib/'):
                libraries.add(name)
                if name.lower().startswith('lib/liblagom-web.'):
                    # This revision links LibJSObjects into LibWeb itself.
                    embedded_js = all(blob.find(s, offset, offset+size) >= 0 for s in
                                      (b'js_vm_construct_at\0', b'js_vm_destroy_at\0', b'LibJS/'))
    require(pos==table, 'Invalid index length')
    for name in ['bin/ladybird','libexec/ladybird-render','libexec/ladybird-net','libexec/ladybird-gpu','lib/libviolet_webview.so']:
        require(name in names, 'Missing '+name)
    for stem in ('lib/liblagom-web.', 'lib/liblagom-webview.'):
        require(any(n.lower().startswith(stem) for n in libraries), 'Missing '+stem)
    require(embedded_js or any(n.lower().startswith('lib/liblagom-js.') for n in libraries),
            'Missing LibJS library or embedded VM indicators')
    print(f'{count} files, {len(libraries)} ARM64 libraries, {tl//32} verified chunks')


def verify(archive, digest, dest):
    require(not dest.exists(), 'Use a new destination')
    require(archive.stat().st_size <= 512*1024**2, 'Unexpected archive size')
    with archive.open('rb') as f:
        h = hashlib.sha256()
        for chunk in iter(lambda:f.read(1024**2), b''):
            h.update(chunk)
        require(h.hexdigest()==digest.removeprefix('sha256:'), 'GitHub artifact digest mismatch')
        f.seek(0)
        with ZipFile(f) as z:
            require(sorted(z.namelist())==sorted(CONTENTS), 'Unexpected archive contents')
            for item in z.infolist():
                require(item.file_size<=CONTENTS[item.filename], 'Unexpected member size')
            sources = z.read('sources.txt')
            require(sources==SOURCES,'Source revisions do not match')
            blob = z.read('ladybird.vbdl')
            expect = f'{sha(blob)}  ladybird.vbdl\n{sha(sources)}  sources.txt\n'.encode()
            require(z.read('SHA256SUMS')==expect,'Browser or source file digest mismatch')
            inspect(blob)
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as t:
                stage = Path(t)/'verified'
                stage.mkdir()
                for name,data in zip(['ladybird.vbdl','sources.txt','SHA256SUMS'],[blob,sources,expect]):
                    (stage/name).write_bytes(data)
                stage.rename(dest)
    print('Verified',dest/'ladybird.vbdl',sha(blob))


if __name__=='__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('digest',help='Expected ZIP digest from GitHub Actions')
    p.add_argument('dest',type=Path)
    args=p.parse_args()
    verify(args.archive,args.digest,args.dest)
