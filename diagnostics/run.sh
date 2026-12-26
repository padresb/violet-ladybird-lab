#!/usr/bin/env bash
# Optional development probe with a disposable VioletOS guest and no host renderer.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mode="${1:-browser}"
if [[ $# -gt 1 || ( "$mode" != browser && "$mode" != delivery ) ]]; then
    echo "Usage: bash diagnostics/run.sh [browser|delivery]" >&2
    exit 2
fi
case "${LAB_GUEST:-lean}" in
    lean) boot=(python3 -B ../emu/run_isolated.py --initfs ../loader/lean.cpio) ;;
    capacity) boot=(python3 -B ../capacity/run_capacity.py) ;;
    *) echo 'Choose LAB_GUEST=lean or LAB_GUEST=capacity.' >&2; exit 2 ;;
esac
test -r hademo.vbdl || { echo 'Run python3 -B diagnostics/build.py first.' >&2; exit 1; }
python3 -B - "$mode" <<'PY'
from pathlib import Path
import hashlib, json, sys
for app in (['hademo', 'haclient'] if sys.argv[1] == 'delivery' else ['hademo']):
    metadata = json.loads(Path(app + '.json').read_text())
    digest = hashlib.sha256()
    with Path(app + '.vbdl').open('rb') as src:
        for block in iter(lambda: src.read(262144), b''):
            digest.update(block)
    if not metadata.get('instrumented') or metadata['sha256'] != digest.hexdigest():
        raise SystemExit('Unexpected diagnostic bundle. Rebuild with diagnostics/build.py.')
PY
if [[ "$mode" == browser ]]; then
    test -r ../build/browser/ladybird.vbdl && test -r ../build/browser/SHA256SUMS || {
        echo 'The verified AArch64 browser bundle is required in build/browser.' >&2; exit 1; }
    (cd ../build/browser && shasum -a 256 -c SHA256SUMS)
fi
mkdir -p results
folder=$(mktemp -d "$PWD/results/$mode-XXXXXXXX")
out="$folder/guest"
echo "Diagnostic evidence will be in $out"
base=("${boot[@]}" --fixture hademo.vbdl --out "$out")
if [[ "$mode" == delivery ]]; then
    "${base[@]}" --bundle haclient.vbdl --name haclient --transient --seconds 10 \
        --expect 'haclient: diagnostic transport passed'
else
    "${base[@]}" --bundle ../build/browser/ladybird.vbdl --name ladybird-web --title Ladybird \
        --start-url http://127.0.0.1:8123/ --seconds "${DIAG_SECONDS:-180}" --checkpoint 10 \
        --expect 'starting LibWebView'
fi
grep -E 'HA_DIAG|hademo GET' "$out/runtime.log" || true
