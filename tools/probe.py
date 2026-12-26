#!/usr/bin/env python3
"""Create an offline start URL or check this emulator's unscaled scanout captures."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent


def url_bytes():
    return b'data:text/html;base64,' + base64.b64encode((HERE/'probe.html').read_bytes()) + b'\n'


def check_frame(path, expected, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{path}: capture digest differs from run record")
    if data[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack_from('>IIBB', data, 16) != (720, 1600, 8, 2):
        raise ValueError(f"{path}: expected original 720x1600 RGB capture")
    if data[37:41] != b'IDAT':
        raise ValueError("Expected original single-block scanout capture")
    raw = zlib.decompress(data[41:41 + int.from_bytes(data[33:37], 'big')])
    stride = 720 * 3 + 1
    if len(raw) != 1600*stride or any(raw[::stride]):
        raise ValueError("Expected filter 0 scanlines")
    # Avoid the button label and rounded corners. This region is inside the
    # control with the port's 152 physical pixel toolbar and 2x scale.
    sample = [raw[i:i+3] for y in (540, 552, 690, 702)
              for x in range(140, 581, 20) for i in (y*stride + 1 + 3*x,)]
    fraction = sum(all(abs(a-b)<=2 for a,b in zip(p,bytes.fromhex(expected)))
                   for p in sample)/len(sample)
    if fraction < .95:
        raise ValueError(f"{path.name}: only {fraction:.1%} of button samples match #{expected}")
    print(f"{path.name} matched #{expected} ({fraction:.1%})")


def check(run):
    r = json.loads((run/'run.json').read_text())
    if not (r['success'] and r['verified_boot'] and r['start_url_verified']
            and not r['glass'] and not r['net_relay'] and not r['home']['paired']
            and r['launch']['path']=='/apps/ladybird-web' and r['launch']['pid']==r['last']['pid']
            and r['start_url_sha256']==hashlib.sha256(url_bytes()).hexdigest()
            and r['taps'][0]['x']==360 and r['taps'][0]['y']==620):
        raise ValueError('Expected isolated browser run with this probe and tap')
    check_frame(run/'screen.png','5544be',r['screen_png_sha256'])
    check_frame(run/'tap-1.png','13795b',r['taps'][0]['png_sha256'])
    if 'resumed_png_sha256' in r:
        check_frame(run/'resumed.png','13795b',r['resumed_png_sha256'])


if __name__ == '__main__':
    if len(sys.argv) == 1:
        sys.stdout.buffer.write(url_bytes())
    elif len(sys.argv) == 2:
        check(Path(sys.argv[1]))
    else:
        raise SystemExit("usage: probe.py [emulator-result-directory]")
