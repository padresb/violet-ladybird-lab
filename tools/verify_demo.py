#!/usr/bin/env python3
"""Compare the files served from a packed guest fixture with the official demo ZIP."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

from prepare_demo import PIN
from verify_browser import require, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'fixture'))
from make_fixture import MIME


def payloads(bundle):
    require(64 <= bundle.stat().st_size <= 256 * 1024**2, 'Unexpected fixture size')
    blob = memoryview(bundle.read_bytes())
    magic, v, f, count, pos, size, mo, ml, ep, el, total, table, tl, shift, _ = struct.unpack_from('<8s14I', blob)
    require((magic, v, f, count, total, shift) == (b'VBDL1\0\0\0', 1, 1, 3, len(blob), 16), 'Unexpected demo package')
    require(blob[mo:mo+ml] == b'caps: net\nserve: apps\n' and blob[ep:ep+el] == b'bin/hademo', 'Wrong fixture permissions or program')
    chunk = 1 << shift
    start = (table + tl + chunk - 1) // chunk * chunk
    require(table == pos + size and total % chunk == 0 and tl == 32 * ((total-start)//chunk), 'Invalid chunk table')
    for off in range(start, total, chunk):
        h = table + 32 * ((off-start)//chunk)
        require(hashlib.sha256(blob[off:off+chunk]).digest() == blob[h:h+32], 'Corrupt fixture chunk')
    contents = {}
    previous = start
    for expected in ('bin/hademo', 'site/content', 'site/index'):
        length, _, _, off, n = struct.unpack_from('<HHIII', blob, pos)
        name = bytes(blob[pos+16:pos+16+length]).decode()
        require(name == expected and off >= previous and off % chunk == 0 and 0 < n <= total-off, 'Bad fixture index')
        contents[name] = blob[off:off+n]
        previous = off+n
        pos += 16 + (length+3)//4*4
    require(pos == table, 'Invalid index size')
    return contents


def check(z, bundle):
    parts = payloads(bundle)
    data = parts['site/content']
    # _headers is hosting configuration and does not represent a served asset.
    pending = {n for n in z.namelist() if not n.endswith('/') and n != '_headers'}
    count = zipped = offset = 0
    for row in bytes(parts['site/index']).decode().splitlines():
        url, pos, size, kind, encoded = row.split('\t')
        name = url[1:]
        require(url.startswith('/') and name in pending and encoded in ('0', '1'), 'Unexpected record')
        require(kind == MIME[Path(name).suffix[1:].lower()], 'Unexpected content type for '+name)
        end = offset + int(size)
        require(int(pos) == offset and offset <= end <= len(data), 'Invalid range for '+name)
        body = data[offset:end]
        expected = z.read(name)
        if encoded == '1':
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as f:
                body = f.read(len(expected)+1)
            zipped += 1
        require(body == expected, 'Different asset '+name)
        pending.remove(name)
        offset = end
        count += 1
    require(not pending and offset == len(data), 'Incomplete site')
    print(f'{bundle}: {count} exact matches ({zipped} gzip), server SHA-256 {sha(parts["bin/hademo"])}')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('bundles', type=Path, nargs='+')
    args = p.parse_args()
    require(args.archive.stat().st_size == 36261495, 'Wrong archive size')
    raw = args.archive.read_bytes()
    require(sha(raw) == PIN, 'Use the pinned demo-dist ZIP')
    with ZipFile(io.BytesIO(raw)) as z:
        for bundle in args.bundles:
            check(z, bundle)
