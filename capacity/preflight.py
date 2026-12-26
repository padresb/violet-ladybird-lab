#!/usr/bin/env python3
"""Check the installed Violet build tools and the three checked kernel archives.

Run in this folder. All downloads, compiler tests and temporary outputs stay here.
"""
from pathlib import Path
import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
KIT = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
ROOT = Path.home() / 'Developer/VioletOS'
sys.dont_write_bytecode = True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fetch', action='store_true', help='Try the pinned upstream sources for absent archives')
    args = p.parse_args()
    report = {'revision': subprocess.check_output(['git','-C',ROOT,'rev-parse','HEAD'],text=True).strip(),
              'tools': {}, 'archives': {}}
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        temp = Path(d)
        env = {'HOME':d, 'PATH':str(KIT/'bin')+':/usr/bin:/bin:/usr/sbin:/sbin',
               'TMPDIR':d, 'VIOLET_TOOLCHAIN_DIR':str(KIT), 'PYTHONHOME':str(KIT),
               'PYTHONDONTWRITEBYTECODE':'1', 'VIOLET_CAS_DIR':str(temp/'cas')}
        def tool(name, *cmd, data=None):
            r=subprocess.run(cmd, env=env, cwd=ROOT, input=data, text=True, capture_output=True)
            report['tools'][name] = dict(ok=r.returncode==0, detail=(r.stdout or r.stderr).strip().splitlines()[:4])
        tool('kernel_sources', 'python3', '-B', 'kernel/sel4/aarch64/build.py', '--check')
        tool('python', 'python3','-B','-c','import sys,ply,jinja2,yaml,pyfdt,setuptools,jsonschema,lxml,zopfli; print(sys.version)')
        tool('bare_metal_rust','rustc','--target=aarch64-unknown-none','--crate-type=lib','--emit=obj',
             '-o',temp/'kernel.o','-',data='#![no_std]\n#[no_mangle] pub extern "C" fn test() -> u32 { 1 }')
        tool('app_rust','rustc','--target=aarch64-unknown-linux-musl','--crate-type=lib','--emit=obj',
             '-o',temp/'app.o','-',data='pub fn test() -> String { String::new() }')
        tool('bare_metal_c', 'clang','--target=aarch64-none-elf','-ffreestanding','-c','-x','c','-',
             '-o',temp/'entry.o',data='void _start(void) {}')
        tool('linker','ld.lld','-o',temp/'entry.elf',temp/'entry.o')
        tool('dtc','dtc','--version')
        tool('cmake','cmake','--version')
        tool('ninja','ninja','--version')

        spec = importlib.util.spec_from_file_location('kernel_sources',ROOT/'kernel/sel4/build.py')
        kernel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kernel)
        for name,url,sha in [kernel.KERNEL,kernel.DTC,kernel.BEARSSL]:
            file=name+'.tar.gz'
            info = report['archives'][name] = {'url':url,'expected_sha256':sha,'ok':False}
            for base in [HERE/'downloads',ROOT/'build/sel4/downloads']:
                candidate=base/file
                if candidate.is_file() and hashlib.sha256(candidate.read_bytes()).hexdigest()==sha:
                    info.update(ok=True,path=str(candidate))
                    break
            if not info['ok'] and args.fetch:
                incoming=temp/file
                proc=subprocess.run(['curl','--fail','--show-error','--silent','--location','--proto','=https',
                                     '--connect-timeout','6','--max-time','45',url,'--output',incoming],
                                    cwd=temp, env=env, capture_output=True, text=True)
                if proc.returncode:
                    info['error']=proc.stderr.strip()
                elif hashlib.sha256(incoming.read_bytes()).hexdigest()!=sha:
                    info['error']='Unexpected source hash'
                else:
                    destination=HERE/'downloads'/file
                    destination.parent.mkdir(exist_ok=True)
                    with destination.open('xb') as out:
                        out.write(incoming.read_bytes())
                    info.update(ok=True,path=str(destination))
    report['ready'] = all(t['ok'] for section in ['tools','archives'] for t in report[section].values())
    (HERE/'preflight.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return 0 if report['ready'] else 1


if __name__=='__main__':
    sys.exit(main())
