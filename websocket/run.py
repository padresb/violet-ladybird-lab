#!/usr/bin/env python3
"""Run the local Home Assistant WebSocket protocol test in a fresh VioletOS guest."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB/'tools'))
from probe import check_frame

INITFS = LAB/'loader/lean.cpio'
URL = 'http://127.0.0.1:8123/'
BROWSER = LAB/'build/browser/ladybird.vbdl'
NATIVE_MARKER = 'wsclient: protocol passed, synthetic state off to on'
TAPS = [(360, 620), (360, 620)]


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(262144), b''):
            h.update(block)
    return h.hexdigest()


def bundle(app):
    path = HERE/(app+'.vbdl')
    if not path.is_file():
        raise SystemExit('Run python3 -B websocket/build.py first.')
    report = json.loads((HERE/(app+'.json')).read_text())
    if report['app'] != app or not report['mock'] or digest(path) != report['sha256']:
        raise SystemExit('Unexpected protocol test bundle. Rebuild with websocket/build.py.')
    return path


def verify(folder, mode, fixture, client):
    report = json.loads((folder/'run.json').read_text())
    log = (folder/'runtime.log').read_text()
    native = mode == 'native'
    if not (report['success'] and report['verified_boot'] and not report['glass']
            and not report['net_relay'] and not report['home']['paired']
            and report['initfs_sha256'] == digest(INITFS)
            and report['fixture']['bundle_sha256'] == digest(fixture)
            and report['bundle_sha256'] == digest(client)
            and report['fixture']['launch']['path'] == '/apps/hademo'
            and report['launch']['path'] == ('/apps/wsclient' if native else '/apps/ladybird-web')):
        raise ValueError('Unexpected runner isolation or bundle identity')
    if 'shield: mode enforce' not in log:
        raise ValueError('Missing Shield enforcement log')
    stages = ['auth_required', 'auth_ok', 'get_states off', 'subscribed state_changed',
              'call_service toggle -> state_changed on', 'get_states on', 'state_confirmed on']
    if native:
        stages[:0] = ['auth_required', 'auth_invalid']
        if report.get('exit_status') != 0 or NATIVE_MARKER not in log:
            raise ValueError('Native guest client did not complete')
    else:
        stages += ['call_service toggle -> state_changed off', 'get_states off', 'state_confirmed off']
        taps = report.get('taps', [])
        if (not report.get('start_url_verified') or report['start_url_sha256'] != hashlib.sha256((URL+'\n').encode()).hexdigest()
                or [(tap['x'], tap['y']) for tap in taps] != TAPS
                or not all(tap['telemetry']['pid'] == report['launch']['pid'] for tap in taps)):
            raise ValueError('Browser identity, URL or test taps do not match')
        check_frame(folder/'screen.png', '344367', report['screen_png_sha256'])
        check_frame(folder/'tap-1.png', 'ffcb69', taps[0]['png_sha256'])
        check_frame(folder/'tap-2.png', '344367', taps[1]['png_sha256'])
    prefix = 'WS_PROTOCOL '+mode+' '
    events = [line.split(prefix, 1)[1] for line in log.splitlines() if prefix in line]
    if 'WS_PROTOCOL page delivered' not in log or events != stages:
        raise ValueError(f'Unexpected protocol sequence {events!r}')
    summary = dict(test='Synthetic HA WebSocket protocol', mode=mode, passed=True,
                   fixture=report['fixture']['bundle_sha256'], client=report['bundle_sha256'],
                   events=events, checked_taps=0 if native else len(TAPS), log_sha256=digest(folder/'runtime.log'),
                   shield_advisories=[line for line in log.splitlines() if 'scorer says warn' in line])
    (folder/'protocol.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('native','browser'))
    parser.add_argument('--capacity', action='store_true', help='Use the Python-enabled capacity lab guest')
    parser.add_argument('--seconds', type=int, help='Startup observation before taps, default 185 for browser')
    parser.add_argument('--tap-delay', type=int, default=14)
    parser.add_argument('--check', type=Path, help='Verify an existing result directory instead of booting')
    args = parser.parse_args()
    os.umask(0o077)
    fixture = bundle('hademo')
    if args.mode == 'browser':
        if not BROWSER.is_file() or not (BROWSER.parent/'SHA256SUMS').is_file():
            raise SystemExit('The verified Ladybird guest bundle is still required in build/browser.')
        subprocess.run(['shasum','-a','256','-c','SHA256SUMS'], cwd=BROWSER.parent, check=True)
        client = BROWSER
        options = ['--name','ladybird-web','--title','Ladybird','--start-url',URL,
                   '--seconds',str(args.seconds or 185),'--checkpoint','10','--tap-delay',str(args.tap_delay),
                   '--expect','WS_PROTOCOL browser state_confirmed off']
        for x,y in TAPS:
            options.extend(['--tap', str(x), str(y)])
    else:
        client = bundle('wsclient')
        options = ['--name','wsclient','--seconds',str(args.seconds or 9),'--transient','--expect',NATIVE_MARKER]
    base = LAB/'capacity' if args.capacity else HERE
    if args.check:
        out = args.check.resolve()
        if base not in out.parents:
            raise SystemExit(f'Check only results under {base}.')
    else:
        root = base/'results'
        root.mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(dir=root, prefix='ws-'+args.mode+'-'))/'guest'
        print('Evidence in', out, flush=True)
        runner = [base/'run_python.py'] if args.capacity else [LAB/'emu/run_isolated.py', '--initfs', INITFS]
        subprocess.run([sys.executable, '-B', *runner, '--out', out, '--fixture', fixture,
                        '--bundle', client, *options], check=True)
    if args.capacity:
        subprocess.run([sys.executable, '-B', base/'check_websocket.py', args.mode, out], check=True)
    else:
        verify(out, args.mode, fixture, client)


if __name__ == '__main__':
    main()
