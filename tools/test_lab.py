"""Local tests of rejection, source pinning, and capture parsing without launching a browser."""
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import hashlib
import struct
import sys
import unittest
from zipfile import ZipFile
import zlib
import verify_browser as v
import probe

sys.path.insert(0,str(Path.home()/'Developer/VioletOS/tools'))
import vbundle


class BrowserChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root/'test.zip'
        self.dest = self.root/'out'
        self.site = self.root/'site'
        # Test the verifier's interpretation of the stock bundle format only.
        # These are tiny synthetic headers and never go into a guest.
        for rel in ('bin/ladybird','libexec/ladybird-render','libexec/ladybird-net','libexec/ladybird-gpu',
                    'lib/libviolet_webview.so','lib/liblagom-web.so.1','lib/liblagom-js.so.1','lib/liblagom-webview.so'):
            path = self.site/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'\x7fELF\x02\x01'+bytes(12)+struct.pack('<H',183))

    def write(self,manifest='caps: net audio-out', tamper=False, extra=False):
        blob=vbundle.pack_bundle(self.site,'bin/ladybird',manifest)
        if tamper:
            blob=blob[:-1]+b'1'
        with ZipFile(self.archive,'w') as z:
            z.writestr('ladybird.vbdl',blob)
            z.writestr('sources.txt',v.SOURCES)
            z.writestr('SHA256SUMS',f'{v.sha(blob)}  ladybird.vbdl\n{v.sha(v.SOURCES)}  sources.txt\n')
            if extra:
                z.writestr('other','unrelated')
        return 'sha256:'+v.sha(self.archive.read_bytes())

    def test_archive(self):
        v.verify(self.archive,self.write(),self.dest)
        self.assertEqual(set(p.name for p in self.dest.iterdir()),set(v.CONTENTS))

    def test_embedded_js(self):
        (self.site/'lib/liblagom-js.so.1').unlink()
        web = self.site/'lib/liblagom-web.so.1'
        web.write_bytes(web.read_bytes()+b'js_vm_construct_at\0js_vm_destroy_at\0Libraries/LibJS/Runtime')
        v.verify(self.archive,self.write(),self.dest)

    def test_missing_js(self):
        (self.site/'lib/liblagom-js.so.1').unlink()
        # The signature must be inside LibWeb, not just anywhere in the ZIP.
        (self.site/'extra').write_bytes(b'js_vm_construct_at\0js_vm_destroy_at\0Libraries/LibJS/Runtime')
        with self.assertRaisesRegex(ValueError, 'Missing LibJS'):
            v.verify(self.archive,self.write(),self.dest)
        self.assertFalse(self.dest.exists())

    def test_rejects_other_artifact(self):
        self.write()
        with self.assertRaisesRegex(ValueError,'artifact digest'):
            v.verify(self.archive,'0'*64,self.dest)
        self.assertFalse(self.dest.exists())

    def test_rejects_corrupt_payload(self):
        with self.assertRaisesRegex(ValueError,'Chunk'):
            v.verify(self.archive,self.write(tamper=True),self.dest)

    def test_rejects_unexpected_cap(self):
        with self.assertRaisesRegex(ValueError,'permissions'):
            v.verify(self.archive,self.write('caps: net jit audio-out'),self.dest)

    def test_archive_members(self):
        with self.assertRaisesRegex(ValueError,'contents'):
            v.verify(self.archive,self.write(extra=True),self.dest)

    def test_probe(self):
        prefix,html = probe.url_bytes().strip().split(b',',1)
        self.assertEqual(prefix,b'data:text/html;base64')
        self.assertEqual(base64.b64decode(html,validate=True),(probe.HERE/'probe.html').read_bytes())

    def test_no_false_positive_on_empty_scanout(self):
        f=self.root/'black.png'
        def block(k,data):
            return struct.pack('>I',len(data))+k+data+struct.pack('>I',zlib.crc32(k+data))
        f.write_bytes(b'\x89PNG\r\n\x1a\n'+block(b'IHDR',struct.pack('>IIBBBBB',720,1600,8,2,0,0,0))+
                      block(b'IDAT',zlib.compress(bytes(2161*1600)))+block(b'IEND',b''))
        with self.assertRaisesRegex(ValueError,'samples match'):
            probe.check_frame(f,'13795b',hashlib.sha256(f.read_bytes()).hexdigest())


if __name__=='__main__':
    unittest.main()
