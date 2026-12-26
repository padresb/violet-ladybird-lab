#!/usr/bin/env python3
"""Open the public Home Assistant demo in a fresh, isolated VioletOS simulator."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'retarget'))
import relink
from verify_browser import inspect, require, sha


def verify_variant(tag, dashboard, paced=False):
    directory = ROOT/'retarget/out'/tag
    variant = directory/'ladybird-web.vbdl'
    if not directory.exists():
        flags = ['--dashboard'] if dashboard else []
        if paced:
            flags.append('--pace-animation')
        subprocess.run([sys.executable, '-B', 'retarget/relink.py', 'build', '--label', tag,
                        '--diagnostics', *flags], cwd=ROOT, check=True)
    report = json.loads((directory/'report.json').read_text())
    require(report.get('pace_animation', False) is paced and not report.get('recover_paint')
            and report.get('diagnostics') is True, 'Unexpected animation or diagnostics settings')
    require(report.get('dashboard') is dashboard and report['css_width'] == 360 and report['scale'] == 1,
            'Unexpected display or toolbar configuration')
    base = relink.read_input(SimpleNamespace(command='build'))
    require(report['input_sha256'] == sha(base), 'This build uses a different browser')
    entry, manifest, original = relink.unpack(base, None)
    del base
    require(0 < variant.stat().st_size <= 512*1024**2, 'Bad local bundle size')
    data = variant.read_bytes()
    require(sha(data) == report['output_sha256'], 'Local bundle digest changed')
    inspect(data)
    target, rules, files = relink.unpack(data, None)
    require((target, rules) == (entry, manifest), 'Unexpected permissions or startup program')
    mode, executable = files.pop(target)
    previous_mode, previous = original.pop(entry)
    require(files == original and previous_mode == mode and
            (previous, executable) == (report['old_entry_sha256'], report['new_entry_sha256']),
            'Unexpected engine or program changes')
    print(f'Verified {len(files)} unchanged files and the rebuilt VioletOS interface.', flush=True)
    return variant


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['dashboard', 'browser'])
    action = p.add_mutually_exclusive_group()
    action.add_argument('--check', action='store_true', help='Verify the inputs without launching')
    action.add_argument('--console', action='store_true', help='Start the test console instead of a window')
    p.add_argument('--pace-animation', action='store_true', help='Pace sustained animation at 20 fps')
    p.add_argument('--test-drawer', action='store_true', help='Time two menu round trips before showing the guest')
    p.add_argument('--accel', choices=['auto','tcg','hvf'], default='auto',
                   help='Use Violet’s hardware preflight, or select a specific engine')
    args = p.parse_args()
    os.umask(0o077)
    os.chdir(ROOT)
    dashboard = args.mode == 'dashboard'
    print('VioletOS · Home Assistant demo' if dashboard else 'VioletOS · Ladybird browser', flush=True)
    print('Local demo data only. Do not enter credentials or visit external sites.', flush=True)
    fixture = 'fixture/gzip-hademo.vbdl'
    subprocess.run([sys.executable,'-B','tools/verify_demo.py','src/ha-demo-dist.zip',fixture],check=True)
    tag = ('paced' if dashboard else 'pacedbar') if args.pace_animation else ('quick' if dashboard else 'slimbar')
    bundle = verify_variant(tag, dashboard, args.pace_animation)
    if args.check:
        sys.path.insert(0, str(ROOT/'fastlaunch'))
        import run_fast
        run_fast.tune(run_fast.guest_script('capacity'), 256, .5)
        print('Verified the 1,536 MiB simulator image and runner.', flush=True)
        return
    results = ROOT/'results'
    results.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=results,prefix=args.mode+'-'))/'guest'
    print('Preparing a temporary simulator. Installation takes about 1–2 minutes.', flush=True)
    if not args.console:
        print('Allow additional time for the dashboard to load. Close the window to discard this session.', flush=True)
    command = [sys.executable,'-B','fastlaunch/run_fast.py','--guest','capacity','--accel',args.accel,
               '--fixture',fixture,'--bundle',str(bundle),'--name','ladybird-web',
               '--title','HA Demo' if dashboard else 'Ladybird',
               '--seconds','240','--wait-dashboard',args.mode,'--checkpoint','10',
               '--expect','starting LibWebView','--out',str(out),'--console' if args.console else '--view']
    if not dashboard:
        command.extend(['--start-url','http://127.0.0.1:8123/'])
    if args.test_drawer:
        command.append('--test-drawer')
    os.execv(sys.executable,command)


if __name__ == '__main__':
    main()
