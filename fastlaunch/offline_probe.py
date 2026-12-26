#!/usr/bin/env python3
"""Run the isolated data-URL probe, denying Ladybird's guest-only network request."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from run_fast import HERE, LAB, guest_script, replace, tune
sys.path.insert(0, str(LAB / 'tools'))
import probe

PANEL_SHA = '0016c88921cb9d5d579641701feefe6713c9c3f8e9a09de59d96d1b4af2aa5fc'


def helper_prompt(mon, name, report):
    # Offline test only. Confirm both the reviewed app-specific panel and
    # policy log. The network request comes from a separate bundled helper.
    import re
    state = mon.telemetry()
    if (name != 'ladybird-web' or state['foreground'] != name or state['mode'] != 'prompt'
            or state['pid'] != report['launch']['pid'] or state['paired'] or report.get('network_denied')
            or not re.search(r'\[open\] policy: ladybird-web \(pid \d+\) may not use net \(asking\)', mon.text)):
        return False
    frame = 0x79450000 - 0x40000000
    panel = b''.join(mon.mem[frame+4*(y*720+40):frame+4*(y*720+680)] for y in range(520,1080))
    rgb = bytearray(len(panel)//4 * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = panel[2::4], panel[1::4], panel[0::4]
    return hashlib.sha256(rgb).hexdigest() == PANEL_SHA


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--guest', choices=('lean','capacity'), default='lean')
    parser.add_argument('--seconds', type=int, default=145)
    parser.add_argument('--tap-delay', type=int, default=7)
    args = parser.parse_args()
    os.umask(0o077)
    base = LAB/'build/browser'
    subprocess.run(['shasum','-a','256','-c','SHA256SUMS'], cwd=base, check=True)
    (LAB/'results').mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=LAB/'results',prefix='probe-offline-'))
    out = folder/'guest'
    url = folder/'probe.url'
    url.write_bytes(probe.url_bytes())
    script = tune(guest_script(args.guest), 256, .5)
    marker = '            if fixture and not report.get("network_tap") and network_prompt(mon, name, report):'
    script = replace(script, marker, '''            if not fixture and helper_prompt(mon, name, report):
                print("Denying network to offline Ladybird in the disposable guest", flush=True)
                mon.tap(210, 965)
                mon.until(lambda: mon.telemetry()["mode"] != "prompt", 5, "Guest network prompt stayed open")
                report["network_denied"] = True
                continue
''' + marker)
    with tempfile.TemporaryDirectory(dir=HERE) as scratch:
        path = Path(scratch)/'guest.py'
        path.write_text(script)
        sys.argv = [str(path), '--bundle',str(base/'ladybird.vbdl'),'--name','ladybird-web','--title','Ladybird',
                    '--start-url-file',str(url),'--seconds',str(args.seconds),'--checkpoint','10',
                    '--tap','360','620','--tap-delay',str(args.tap_delay),'--resume','--expect','starting LibWebView',
                    '--out',str(out)]
        runpy.run_path(str(path), init_globals={'helper_prompt':helper_prompt}, run_name='__main__')
    probe.check(out)


if __name__=='__main__':
    main()
