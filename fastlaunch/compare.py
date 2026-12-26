#!/usr/bin/env python3
"""Compare full VSHM chunks with smaller transfers inside the same demo install."""
import argparse
import json
import os
from pathlib import Path
import runpy
from statistics import median
import sys
import tempfile

sys.dont_write_bytecode = True
from run_fast import HERE, LAB, guest_script, replace, tune, sha

# Nine cycles of four equal 4 MiB windows. Alternating order avoids bias
# towards a setting that happens to run at the start or end of the cycle.
WINDOW = 4 * 1024**2
CYCLES = 9
MODES = [(64, 2.), (256, .5), (64, .5), (256, 2.)]
FIXTURE = LAB/'fixture/hademo.vbdl'
CLIENT = LAB/'fixture/haclient.vbdl'


def experiment_script():
    script = tune(guest_script('capacity'), 256, .5)
    script = replace(script, 'time.sleep(0.0005 if getattr(self, "_transfer", False) else .002)',
                     'time.sleep(self._transfer if getattr(self, "_transfer", False) else .002)')
    script = replace(script, '            mon._transfer = True',
                     '            mon._transfer = poll_ms / 1000')
    script = replace(script, '        for chunk in iter(lambda: source.read(256 * 1024), b""):',
                     f'''        windows = []
        modes = {MODES!r}
        while sent < size:
            index = sent // {WINDOW} - 1
            if sent % {WINDOW} == 0:
                cycle = index // len(modes)
                order = modes if cycle % 2 == 0 else modes[::-1]
                measured = 0 <= cycle < {CYCLES}
                kib, poll_ms = order[index % len(modes)] if measured else (256, .5)
                since = time.monotonic()
            chunk = source.read(kib * 1024)
            if not chunk:
                raise RuntimeError("Unexpected EOF")''')
    script = replace(script, '            progress(sent, size)',
                     f'''            progress(sent, size)
            if measured and sent % {WINDOW} == 0:
                windows.append(dict(cycle=cycle, kib=kib, poll_ms=poll_ms, seconds=time.monotonic()-since))''')
    return replace(script, '    report["commit"] = commit',
                   '    report["transfer"] = {"mixed_windows": windows}\n    report["commit"] = commit')


def main():
    global CYCLES, MODES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--read', action='store_true')
    parser.add_argument('--pair', action='store_true', help='Use 18 matched 4 MiB pairs of only the baseline and chosen setting')
    args = parser.parse_args()
    if args.pair:
        CYCLES = 18
        MODES = MODES[:2]
    out = args.out.resolve()
    if HERE not in out.parents:
        sys.exit('Use an output folder in fastlaunch')
    os.umask(0o077)
    if not args.read:
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            path = Path(d) / 'run_isolated.py'
            path.write_text(experiment_script())
            sys.argv = [str(path),'--out',str(out),'--fixture',str(FIXTURE),'--bundle',str(CLIENT),
                        '--name','haclient','--transient','--seconds','8','--expect','haclient: Home Assistant Demo assets passed']
            runpy.run_path(str(path), run_name='__main__')
    report = json.loads((out/'run.json').read_text())
    if (not report['success'] or report['exit_status'] != 0 or not report['verified_boot'] or report['home']['paired']
            or report['glass'] or report['net_relay'] or report['fixture']['bundle_sha256'] != sha(FIXTURE)
            or report['bundle_sha256'] != sha(CLIENT)):
        sys.exit('Unverified test run')
    windows = report['fixture']['transfer']['mixed_windows']
    times = {}
    for k,p in MODES:
        selected = [r for r in windows if (r['kib'],r['poll_ms']) == (k,p)]
        if [r['cycle'] for r in selected] != list(range(CYCLES)):
            sys.exit('Incomplete measurements')
        times[(k,p)] = [r['seconds'] for r in selected]
    baseline = times[MODES[0]]
    analysis = []
    for (k,p), values in times.items():
        ratios = [v/b for v,b in zip(values, baseline)]
        analysis.append(dict(chunk_kib=k,poll_ms=p,measured_mib=WINDOW*CYCLES//1048576,
                             total_s=round(sum(values),3),median_s=round(median(values),3),
                             relative_change_pct=round(100*(sum(values)/sum(baseline)-1),1),
                             paired_median_change_pct=round(100*(median(ratios)-1),1),
                             faster_windows=sum(r<1 for r in ratios)))
    text=json.dumps(analysis,indent=2)+'\n'
    print(text)
    (out/'comparison.json').write_text(text)


if __name__ == '__main__':
    main()
