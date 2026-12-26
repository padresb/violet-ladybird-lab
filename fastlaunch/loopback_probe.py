#!/usr/bin/env python3
"""Exercise JS, trusted touch and same-PID resume using the existing guest loopback server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from run_fast import HERE, LAB, guest_script, replace, tune, sha
sys.path.insert(0, str(LAB/'tools'))
from probe import check_frame
from verify_demo import payloads
from verify_browser import require
import make_fixture

APP = LAB / 'build/browser/ladybird.vbdl'
PAGE = LAB / 'tools/probe.html'
SERVER_SHA = '4e8e4ebaa0bcc7d4fca5c089518afd6577446fe5495f954fd49c24a88991a007'
# Only used to recheck the first, locally built capture. New probes build the
# same server in the compiler's remapped source tree, without local paths.
HISTORIC_SERVER_SHA = 'f5d6dcbe4cd1152c2d7b99870021a9c312637a6f8e286b12e36c4dcc2aba5617'
URL = 'http://127.0.0.1:8123/'


def compile_server(root):
    # Use the fixture builder's pinned sources, Violet toolchain, and ELF
    # release checks. Keep compiler outputs and cache in this temporary tree.
    make_fixture.WORK = root
    make_fixture.setup(Path.home()/'Developer/VioletOS',
                       Path('/Applications/Violet Agent.app/Contents/Resources/toolchain'))
    import build_initfs
    import vbundle
    src = root/'server.rs'
    shutil.copyfile(LAB/'fixture/server.rs', src)
    exe = root/'tmp/hademo'
    build_initfs.build_rust(src, exe, 'aarch64')
    program = exe.read_bytes()
    build_initfs.release_gate({'bin/hademo':(program,0o100755)}, set(), False, 'aarch64')
    require(hashlib.sha256(program).hexdigest() == SERVER_SHA, 'Unexpected guest server build')
    return program, vbundle


def package(target):
    # The compiler and emulator each import their own board.py. A short-lived
    # compiler process keeps build-time imports and environment out of QEMU.
    subprocess.run([sys.executable, '-B', '-c',
                    'from loopback_probe import write_bundle, Path, sys; write_bundle(Path(sys.argv[1]))',
                    target.resolve()], cwd=HERE, check=True)
    checked = payloads(target)
    require(checked['site/content']==PAGE.read_bytes()
            and hashlib.sha256(checked['bin/hademo']).hexdigest()==SERVER_SHA, 'Unexpected probe package')


def write_bundle(target):
    body = PAGE.read_bytes()
    index = f'/index.html\t0\t{len(body)}\ttext/html; charset=utf-8\t0\n'.encode()
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        program, vbundle = compile_server(Path(d))
        root = Path(d)/'package'
        root.mkdir()
        for name,data,mode in [('bin/hademo',program,0o755),('site/content',body,0o644),('site/index',index,0o644)]:
            path = root/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)
        target.write_bytes(vbundle.pack_bundle(root,'bin/hademo','caps: net\nserve: apps\n',chunked=True))
    checked = payloads(target)
    require(checked['site/content']==body and checked['site/index']==index and checked['bin/hademo']==program,
            'Guest content did not match')


def ready(path, digest):
    try:
        check_frame(path, '5544be', digest)
        return True
    except ValueError:
        return False


def check(folder):
    report = json.loads((folder/'run.json').read_text())
    logs = (folder/'runtime.log').read_text()
    fixture = folder.parent/'probe.vbdl'
    packed = payloads(fixture)
    body = PAGE.read_bytes()
    pid = report['launch']['pid']
    require(report['verified_boot'] and report['success'] and not report['glass'] and not report['net_relay']
            and report['arch']=='aarch64' and report['disk']=='fresh disposable 1 GiB'
            and not any(report[key]['paired'] for key in ('home','launch','last','resume'))
            and not report['fixture']['launch']['paired'] and report['start_url_verified']
            and report['start_url_sha256']==hashlib.sha256((URL+'\n').encode()).hexdigest()
            and report['launch']['path']=='/apps/ladybird-web' and report['fixture']['launch']['path']=='/apps/hademo'
            and report['fixture']['bundle_sha256']==sha(fixture) and report['bundle_sha256']==sha(APP)
            and report['network_tap'] and report['fixture']['network_tap'], 'Unexpected guest or bundle')
    require(packed['site/content']==body
            and hashlib.sha256(packed['bin/hademo']).hexdigest() in (SERVER_SHA, HISTORIC_SERVER_SHA)
            and f'hademo GET /index.html 200 ({len(body)} bytes)' in logs, 'No verified probe fetch')
    tap, = report['taps']
    require((tap['x'],tap['y'])==(360,620) and report['resume']['already_running']
            and report['resume']['pid']==pid and report['background']['mode']=='home'
            and all(t['mode']=='app' and t['pid']==pid for t in [tap['telemetry'],report['last']]),
            'Unexpected guest input or resume')
    check_frame(folder/'screen.png','5544be',report['screen_png_sha256'])
    check_frame(folder/'tap-1.png','13795b',tap['png_sha256'])
    check_frame(folder/'resumed.png','13795b',report['resumed_png_sha256'])
    result = dict(passed=True, pid=pid, probe_sha256=sha(PAGE), browser_sha256=sha(APP), fixture_sha256=sha(fixture),
                  first_ready_seconds=report.get('ready_probe_seconds'), runtime_log_sha256=sha(folder/'runtime.log'))
    record = folder/'probe-result.json'
    if record.exists():
        require(json.loads(record.read_text())==result, 'Result differs from the previous check')
    else:
        record.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--guest', choices=('lean','capacity'), default='capacity')
    p.add_argument('--seconds', type=int, default=270, help='Maximum wait for the JS button')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--check', type=Path, help='Recheck a completed loopback probe')
    mode.add_argument('--build-only', action='store_true', help='Build and verify the ARM64 server without booting')
    mode.add_argument('--view', action='store_true', help='Show the guest display after the touch and resume test')
    mode.add_argument('--console', action='store_true', help='Open the guest console after the touch and resume test')
    args = p.parse_args()
    os.umask(0o077)
    if args.build_only:
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            package(Path(d)/'probe.vbdl')
            print('Probe page, guest server and manifest checked')
        return
    subprocess.run(['shasum','-a','256','-c','SHA256SUMS'], cwd=APP.parent, check=True)
    if args.check:
        out = args.check.resolve()
        require((LAB/'results') in out.parents and out.name=='guest', 'Expected lab guest results')
        return check(out)
    (LAB/'results').mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=LAB/'results',prefix='probe-http-'))
    out = root/'guest'
    package(root/'probe.vbdl')
    script = tune(guest_script(args.guest), 256, .5)
    anchor = '            due = (math.floor(elapsed / checkpoint) + 1) * checkpoint'
    script = replace(script, anchor, anchor + '''
            if (name == "ladybird-web" and state["mode"] == "app" and state["pid"] == report["launch"]["pid"]
                    and button_ready(path, entry["png_sha256"])):
                report["ready_probe_seconds"] = entry["seconds"]
                mon.wait(.6)
                return''')
    before_tap = '                    if args.tap:'
    script = replace(script, before_tap, '''                    if not report.get("ready_probe_seconds"):
                        raise RuntimeError("Probe button was not ready. Tap cancelled.")
''' + before_tap)
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        runner = Path(temp)/'probe_guest.py'
        runner.write_text(script)
        sys.argv = [str(runner), '--fixture',str(root/'probe.vbdl'),'--bundle',str(APP),'--name','ladybird-web',
                    '--title','Ladybird','--start-url',URL,'--seconds',str(args.seconds),'--checkpoint','10',
                    '--tap','360','620','--tap-delay','8','--resume','--expect','starting LibWebView','--out',str(out)]
        if args.console or args.view:
            sys.argv.append('--console' if args.console else '--view')
        runpy.run_path(str(runner), init_globals={'button_ready':ready}, run_name='__main__')
    check(out)


if __name__ == '__main__':
    main()
