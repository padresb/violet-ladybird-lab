#!/usr/bin/env python3
"""Verify and unpack the Home Assistant demo used for the local guest."""
import hashlib
import sys
from pathlib import Path
from zipfile import ZipFile
from collections import Counter
from urllib.parse import urlsplit
from html.parser import HTMLParser
from tempfile import TemporaryDirectory
PIN = '2c6db6ddb143d15f72ea2a4f91053c2470335ab7d074e21c0d04fbb91abddbb0'
class Imports(HTMLParser):
    def __init__(self):
        super().__init__()
        self.modules=set()
    def handle_starttag(self, name, attrs):
        a=dict(attrs)
        if name=='script' and a.get('src') or name=='link' and a.get('rel')=='modulepreload' and a.get('href'):
            uri=urlsplit(a.get('src') or a.get('href'))
            if not uri.netloc:
                self.modules.add(uri.path.lstrip('/'))
def unpack(src,target):
    if target.exists(): raise SystemExit('Pick a new destination')
    if src.stat().st_size != 36261495 or hashlib.sha256(src.read_bytes()).hexdigest()!=PIN: raise SystemExit('Expected the pinned demo-dist artifact')
    with ZipFile(src) as z, TemporaryDirectory(dir=target.parent) as temp:
        d=Path(temp)/'dist'
        d.mkdir()
        if len(z.infolist()) > 12000 or sum(info.file_size for info in z.infolist())>230*1024**2: raise ValueError('Unexpected data size')
        for item in z.infolist():
            name=item.filename
            if (item.external_attr>>16)&0o170000 == 0o120000 or name.startswith('/') or '..' in name.split('/') or '\\' in name or not name: raise ValueError('Unexpected archive entry')
            if item.is_dir(): continue
            path=d/name
            path.parent.mkdir(exist_ok=True,parents=True)
            with path.open('xb') as f: f.write(z.read(item))
        html=(d/'index.html').read_text()
        parser=Imports()
        parser.feed(html)
        if '<title>Home Assistant Demo</title>' not in html or not parser.modules or any(not (d/v).is_file() for v in parser.modules): raise ValueError('Demo modules missing')
        print(len(z.infolist()),'archive entries, verified top-level scripts:',sorted(parser.modules)[:12])
        print(Counter(Path(v).suffix for v in z.namelist()).most_common(16))
        d.rename(target)

if __name__=='__main__':
    unpack(Path(sys.argv[1]),Path(sys.argv[2]))

