"""Fast host checks of the Rust page surface and local VBDL1 transformations."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import relink


class TestOffline(unittest.TestCase):
    def setUp(self):
        self.blob = (relink.LAB/'loader/ldcheck.vbdl').read_bytes()
        self.main = (relink.PORT/'chrome/src/main.rs').read_text()

    def test_paths_and_mode(self):
        for malformed in (b'../bad/file', b'/etc/passwd'):
            self.assertEqual(len(malformed), len(b'bin/ldcheck'))
            bad = self.blob.replace(b'bin/ldcheck',malformed)
            with self.assertRaisesRegex(ValueError, 'Bad member path'):
                relink.unpack(bad, None)
        blob = bytearray(self.blob)
        index = struct.unpack_from('<I',blob,20)[0]
        struct.pack_into('<I',blob,index+4,0o120777)
        with self.assertRaisesRegex(ValueError,'mode'):
            relink.unpack(blob,None)

    def test_members(self):
        name, manifest, members = relink.unpack(self.blob,None)
        self.assertEqual((name,manifest),('bin/ldcheck',''))
        self.assertEqual(set(members),{'bin/ldcheck','libexec/worker','lib/libsample.so'})
        changed = bytearray(self.blob)
        changed[-65536] ^= 1
        self.assertNotEqual(relink.unpack(changed,None)[2],members)

    def test_source(self):
        for scale,width,diag in [(1,393,False),(2,360,True)]:
            source = relink.generate(self.main,scale,width,diag)
            self.assertIn('const HOME_PAGE: &str = "about:blank";',source)
            self.assertIn(f'const SCALE: i32 = {scale};',source)
            self.assertIn(f'const CSS_WIDTH: u32 = {width};',source)
            self.assertIn(f'const DIAGNOSTICS: bool = {str(diag).lower()};',source)
            self.assertNotIn(' -dy) };',source)
        with self.assertRaises(ValueError):
            relink.generate(self.main,3,360,True)
        with self.assertRaises(ValueError):
            relink.generate(self.main,1,0,False)
        with self.assertRaises(ValueError):
            relink.generate(self.main.replace('mod feedback;', 'mod other;'),1,360,True)

    def test_raster(self):
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        relink.TMP.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
            exe = Path(td)/'raster-tests'
            env = dict(os.environ,TMPDIR=td,SDKROOT=str(kit/'sdk/macosx-tbd'))
            subprocess.run([kit/'bin/rustc','--edition=2021','--test',relink.HERE/'raster.rs',
                            '-C','linker='+str(kit/'bin/host-cc'),'-o',exe],check=True,env=env)
            subprocess.run([exe],check=True,env=env)


if __name__=='__main__':
    unittest.main()
