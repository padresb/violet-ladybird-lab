#!/usr/bin/env python3
"""Package an offline public demonstration for the VioletOS emulator.
Use --test for a synthetic server and independent guest client.
Use --site /path/to/demo/dist for Home Assistant's prebuilt public demo.
Only allowlisted frontend assets in that folder are packed. The guest uses 127.0.0.1:8123.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
WORK = HERE/'.build'
REV = '0b23070dde723306ecc7a61859d184f710fab2d7'
MIME = {
    'html':'text/html; charset=utf-8', 'js':'text/javascript; charset=utf-8', 'mjs':'text/javascript; charset=utf-8',
    'css':'text/css; charset=utf-8', 'json':'application/json', 'woff2':'font/woff2', 'woff':'font/woff',
    'wasm':'application/wasm','avif':'image/avif','webp':'image/webp','png':'image/png','gif':'image/gif',
    'jpeg':'image/jpeg','jpg':'image/jpeg','svg':'image/svg+xml','ico':'image/x-icon','webmanifest':'application/manifest+json',
    'ttf':'font/ttf','otf':'font/otf','mp3':'audio/mpeg','mp4':'video/mp4','ogg':'audio/ogg','wav':'audio/wav',
    'webm':'video/webm','mov':'video/quicktime','txt':'text/plain','xml':'text/xml','bin':'application/octet-stream',
    'vtt':'text/vtt','csv':'text/csv','yaml':'text/yaml','yml':'text/yaml','glb':'model/gltf-binary','gltf':'model/gltf+json',
}
MAX_RAW = 500*1024**2
MAX_CONTENT = 245*1024**2
MAX_INDEX = 6*1024**2


def setup(repo,kit):
    for sub in ['tools','tmp','cas','image/packages','targets/board']:
        (WORK/sub).mkdir(parents=True,exist_ok=True)
    filenames = ['tools/'+name for name in ['build_initfs.py','build_python.py','plain_path.py','violet_build_cas.py','violet_toolchain.py','elf_check.py','relro_seal.rs','vbundle.py']]
    for name in filenames + ['image/packages/violet_arch.py','targets/board/board.py']:
        (WORK/name).write_bytes(subprocess.check_output(['git','-C',repo,'show',REV+':'+name]))
    os.environ.update(PATH=str(kit/'bin')+os.pathsep+os.environ['PATH'],TMPDIR=str(WORK/'tmp'),
                      VIOLET_ARCH='aarch64',VIOLET_TOOLCHAIN_DIR=str(kit),VIOLET_CAS_DIR=str(WORK/'cas'))
    sys.path.insert(0,str(WORK/'tools'))


def test_site(path):
    path.mkdir()
    (path/'index.html').write_text('<!doctype html><title>Guest fixture</title><script type="module" src="/app.js"></script>\n')
    (path/'app.js').write_text('export const greeting="Guest fixture ready";document.body.textContent=greeting;\n')
    (path/'large.bin').write_bytes(bytes(range(256))*512)


def assets(site, target, compress):
    if not (site/'index.html').is_file():
        raise ValueError('Supply the folder directly containing the demo index.html')
    ignored=set()
    count=raw=0
    with (target/'content').open('wb') as f,(target/'index').open('w') as idx:
        for p in sorted(site.rglob('*')):
            if p.is_symlink():
                raise ValueError('Linked paths not allowed')
            if p.is_dir():
                continue
            rel=p.relative_to(site)
            if any(k.startswith('.') for k in rel.parts):
                continue
            if any(c in rel.as_posix() for c in ['\t','\r','\n','\\','?','#']) or len(rel.as_posix().encode())>1900:
                raise ValueError('Invalid URL path in site')
            ext=p.suffix[1:].lower()
            if ext not in MIME:
                ignored.add(ext)
                continue
            if not p.is_file() or p.stat().st_size>64*1024**2 or count>=50000:
                raise ValueError('Unsupported or excessive site files')
            raw+=p.stat().st_size
            if raw>MAX_RAW:
                raise ValueError('Extracted site too large')
            data=p.read_bytes()
            zipped=False
            if compress and len(data)>2048 and ext in {'js','mjs','css','html','json','xml','wasm','svg','txt'}:
                smaller=gzip.compress(data,compresslevel=5,mtime=0)
                if len(smaller)<len(data):
                    data=smaller
                    zipped=True
            start=f.tell()
            if start+len(data)>MAX_CONTENT or idx.tell()>MAX_INDEX:
                raise ValueError('Guest content too large. Try --gzip or remove large optional demo assets.')
            idx.write(f"/{rel.as_posix()}\t{start}\t{len(data)}\t{MIME[ext]}\t{int(zipped)}\n")
            f.write(data)
            count+=1
        return dict(files=count,source_bytes=raw,payload_bytes=f.tell(),ignored_extensions=sorted(ignored))


def build(args, stage, app, site):
    import build_initfs as image
    import vbundle
    server=app=='hademo'
    root=stage/app
    (root/'bin').mkdir(parents=True)
    info=dict(app=app,synthetic=args.test)
    if server:
        (root/'site').mkdir()
        info.update(assets(site,root/'site',args.gzip))
    program=root/'bin'/app
    client = 'gzip_client.rs' if args.gzip else 'client.rs'
    image.build_rust(HERE/('server.rs' if server else client),program,'aarch64')
    program.with_suffix(".d").unlink(missing_ok=True)
    program.chmod(0o755)
    image.release_gate({'bin/'+app:(program.read_bytes(),0o100755)},set(),False,'aarch64')
    manifest='caps: net\n'+('serve: apps\n' if server else '')
    blob=vbundle.pack_bundle(root,'bin/'+app,manifest,chunked=True)
    info.update(bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest())
    name=('test-' if args.test else 'gzip-' if args.gzip else '')+app
    tmp=stage/(name+'.vbdl')
    tmp.write_bytes(blob)
    tmp.replace(HERE/tmp.name)
    (HERE/(name+'.json')).write_text(json.dumps(info,indent=2)+'\n')
    print(tmp.name,info,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--site',type=Path)
    g.add_argument('--test',action='store_true')
    p.add_argument('--gzip',action='store_true',help='Precompress text assets, for clients advertising gzip')
    p.add_argument('--repo',type=Path,default=Path.home()/'Developer/VioletOS')
    p.add_argument('--toolchain',type=Path,default=Path('/Applications/Violet Agent.app/Contents/Resources/toolchain'))
    args=p.parse_args()
    if args.test and args.gzip:
        p.error('--gzip requires --site')
    setup(args.repo,args.toolchain)
    with tempfile.TemporaryDirectory(dir=WORK/'tmp') as scratch:
        stage=Path(scratch)
        site=args.site
        if args.test:
            site=stage/'test-site'
            test_site(site)
            test=stage/'server-tests'
            subprocess.run([args.toolchain/'bin/rustc','--edition=2021','--test',HERE/'server.rs','-o',test],check=True)
            subprocess.run([test],check=True)
        build(args,stage,'hademo',site)
        build(args,stage,'haclient',site)

if __name__=='__main__':
    main()
