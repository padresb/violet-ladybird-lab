#!/usr/bin/env python3
"""Make a private instrumented sibling of the pinned HA demo guest fixture."""
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path[:0] = [str(LAB / 'fixture'), str(LAB / 'tools')]
import prepare_demo
import make_fixture as pack

INDEX_SHA256 = 'd727387d4c57b3ef932b07980a8ab5875ce8e4d9b31297853906445adee44e77'


def once(text, target, replacement):
    if text.count(target) != 1:
        raise ValueError('The pinned source changed at ' + target)
    return text.replace(target, replacement)


def instrument(html):
    if hashlib.sha256(html.encode()).hexdigest() != INDEX_SHA256:
        raise ValueError('Unexpected demo index')
    observer = (HERE / 'observer.js').read_text()
    if '</script' in observer.lower():
        raise ValueError('Unsafe inline script')
    gate = re.search(r'var isModern=(/.+?/\.test\(navigator\.userAgent\))&&"findLast"in Array\.prototype', html)
    if not gate:
        raise ValueError('Unexpected browser gate')
    charset = '<meta charset="utf-8">'
    html = once(html, charset, charset + '<script>\n' + observer + '</script>')
    main = 'import("/frontend_latest/main.f3b9b6323540995b.js")'
    # Observe the very same promise. The original isModern condition still
    # decides whether to evaluate this expression, and the module stays intact.
    html = once(html, main, 'window.__violetObserve(' + main + ')')
    tail = (
        '<script>window.__violetUA=' + gate[1] + ';window.__violetParsed();</script>'
        '<script>import("/__violet_tla__.js").then('
        'function(){window.__violetReport("tla","resolved")},'
        'function(e){window.__violetReport("tla",String(e))});</script>'
    )
    return once(html, '</body>', tail + '</body>')


def sources(target):
    server = (LAB / 'fixture/server.rs').read_text()
    guard = '    if !host {return fail(&mut s,"400 Bad Request");}'
    server = once(server, guard, guard + '''
    if !head && key.starts_with("/__violet_diag__/") {
        return diagnostic_reply(&mut s, &key);
    }''')
    (target / 'server.rs').write_text(server + '\n' + (HERE / 'endpoint.rs').read_text())
    client = (LAB / 'fixture/client.rs').read_text()
    anchor = 'fn demo(index: &str) {'
    client = once(client, anchor, anchor + '''
    assert!(index.contains("__violetObserve(import(") && index.contains("__violetParsed();"));
    let tla = request("GET", "/__violet_tla__.js", SERVER, 200, "Content-Type: text/javascript");
    assert!(tla.starts_with(b"await Promise.resolve("));
    // The transport test sends no simulated startup, error or dashboard events.
    request("HEAD", "/__violet_diag__/1/transport_test/check", SERVER, 404, "");
    request("GET", "/__violet_diag__/1/transport_test/check", "invalid", 400, "");
    request("GET", "/__violet_diag__/41/transport_test/check", SERVER, 400, "");
    request("GET", "/__violet_diag__/1/transport_test/HTTP%20only", SERVER, 204, "Cache-Control: no-store");
''')
    client = once(client, 'if method == "GET" {', 'if method == "GET" && status != 204 {')
    client = once(client, 'haclient: Home Assistant Demo assets passed', 'haclient: diagnostic transport passed')
    (target / 'client.rs').write_text(client)


def main():
    args = SimpleNamespace(test=False, gzip=False, repo=Path.home()/'Developer/VioletOS',
                           toolchain=Path('/Applications/Violet Agent.app/Contents/Resources/toolchain'))
    pack.WORK = HERE / '.build'
    pack.setup(args.repo, args.toolchain)
    with tempfile.TemporaryDirectory(dir=pack.WORK / 'tmp') as tmp:
        stage = Path(tmp)
        site = stage / 'site'
        # Verify and extract our own copy in diagnostics/.build. No writes to
        # the original demo, the standard fixture, the launcher or source tree.
        prepare_demo.unpack(LAB / 'src/ha-demo-dist.zip', site)
        index = site / 'index.html'
        index.write_text(instrument(index.read_text()))
        (site / '__violet_tla__.js').write_text('await Promise.resolve(1);\nexport const ok = true;\n')
        pack.HERE = stage / 'source'
        pack.HERE.mkdir()
        sources(pack.HERE)
        tests = stage / 'server-tests'
        subprocess.run([args.toolchain/'bin/rustc', '--edition=2021', '--test',
                        pack.HERE/'server.rs', '-o', tests], check=True)
        subprocess.run([tests], check=True)
        for app in ('hademo', 'haclient'):
            pack.build(args, stage, app, site)
        for app in ('hademo', 'haclient'):
            (pack.HERE / (app + '.vbdl')).replace(HERE / (app + '.vbdl'))
            info = json.loads((pack.HERE / (app + '.json')).read_text())
            info.update(instrumented=True, original_zip_sha256=prepare_demo.PIN,
                        original_index_sha256=INDEX_SHA256,
                        instrumented_index_sha256=hashlib.sha256(index.read_bytes()).hexdigest())
            (HERE / (app + '.json')).write_text(json.dumps(info, indent=2) + '\n')


if __name__ == '__main__':
    main()
