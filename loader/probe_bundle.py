#!/usr/bin/env python3
"""Build a two-process, three-ELF fixture for the VioletOS VBDL1 loader."""
import argparse
import os
from pathlib import Path
from subprocess import run, check_output
import sys
import tempfile

sys.dont_write_bytecode = True
from build_loader import HERE, BUILD, LOADER, REV, checked, write


def main():
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument('--repo',type=Path,default=Path.home()/'Developer/VioletOS')
    opts.add_argument('--resources',type=Path,default=Path('/Applications/Violet Agent.app/Contents/Resources'))
    args = opts.parse_args()
    kit=args.resources/'toolchain'
    lib=BUILD/'build/open-toolchain/aarch64/musl-shared/lib'
    checked((lib/'libc.so').is_file(),'Run build_loader.py first')
    os.environ.update(PATH=str(kit/'bin')+os.pathsep+os.environ['PATH'], TMPDIR=str(BUILD/'tmp'),
                      VIOLET_OPEN_LDSO='1',VIOLET_ARCH='aarch64',VIOLET_TOOLCHAIN_DIR=str(kit),VIOLET_CAS_DIR=str(BUILD/'cas'))
    sys.path.insert(0,str(BUILD/'tools'))
    write('.build/tools/vbundle.py',check_output(['git','-C',args.repo,'show',REV+':tools/vbundle.py']))
    import build_initfs as image
    import vbundle
    clang, flags, _, _=image.c_toolchain('aarch64')
    sysroot=Path(next(f[10:] for f in flags if str(f).startswith('--sysroot=')))
    builtins=image.tc.find_builtins('aarch64', clang_bin=clang, repo=BUILD)
    common=[clang,*flags,'-O2','-fuse-ld=lld','-nostdlib','-Wl,-z,relro,-z,now,-z,noexecstack,-z,text,--enable-new-dtags']
    tail=['-L'+str(lib),'-lc',builtins,sysroot/'lib/crtn.o']
    with tempfile.TemporaryDirectory(dir=BUILD/'tmp') as d:
        base=Path(d)
        for path in ['lib','bin','libexec']:
            (base/path).mkdir()
        run([*common,'-fPIC','-shared',sysroot/'lib/crti.o','-Wl,-soname,libsample.so',
             '-Wl,-rpath,$ORIGIN/../lib',HERE/'probe_lib.c',*tail,'-o',base/'lib/libsample.so'],check=True)
        for out in ['bin/ldcheck','libexec/worker']:
            run([*common,'-fPIE','-pie',sysroot/'lib/Scrt1.o',sysroot/'lib/crti.o',
                 '-Wl,-rpath,$ORIGIN/../lib:/apps/ldcheck/lib','-Wl,--dynamic-linker=/'+LOADER,
                 HERE/'probe.c','-L'+str(base/'lib'),'-lsample',*tail,'-o',base/out],check=True)
            elf=check_output([kit/'bin/llvm-readelf','-ldW',base/out],text=True)
            checked(all(s in elf for s in ('/'+LOADER,'[libsample.so]','[libc.so]','$ORIGIN/../lib:/apps/ldcheck/lib')), 'Invalid ELF layout')
        blob=vbundle.pack_bundle(base,'bin/ldcheck','',chunked=True)
        write('ldcheck.vbdl',blob)
        print('ldcheck.vbdl',len(blob))


if __name__=='__main__':
    main()
