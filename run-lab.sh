#!/usr/bin/env bash
# Run from any directory. Every invocation creates a new guest with no relay.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mode="${1:-demo}"
if [[ $# -gt 0 ]]; then shift; fi
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != --view && "$1" != --console ) ]]; then
    echo "Usage: bash run-lab.sh [probe|demo|delivery] [--view|--console]" >&2
    exit 2
fi
case "$mode" in
    probe|demo|delivery) ;;
    *) echo 'Choose probe, demo or delivery' >&2; exit 2 ;;
esac
fixture=fixture/hademo.vbdl
if [[ "${LAB_GZIP:-0}" == 1 ]]; then
    [[ "$mode" == demo ]] || { echo 'LAB_GZIP=1 requires demo.' >&2; exit 2; }
    fixture=fixture/gzip-hademo.vbdl
fi
if [[ "$mode" == demo ]]; then
    python3 -B tools/verify_demo.py src/ha-demo-dist.zip "$fixture"
fi
case "${LAB_GUEST:-lean}" in
    lean)
        test -r loader/lean.cpio || { echo 'Build the lean guest with loader/build_loader.py and loader/minimal.py first.' >&2; exit 1; }
        base=(python3 -B emu/run_isolated.py --initfs loader/lean.cpio) ;;
    capacity)
        test -r capacity/image.json || { echo 'Build the capacity guest with capacity/build.py first.' >&2; exit 1; }
        base=(python3 -B capacity/run_capacity.py) ;;
    *) echo 'Choose LAB_GUEST=lean or LAB_GUEST=capacity.' >&2; exit 2 ;;
esac
if [[ "$mode" != delivery ]]; then
    if ! [[ -r build/browser/ladybird.vbdl && -r build/browser/SHA256SUMS ]]; then
        echo "Run tools/verify_browser.py on the completed ARM64 Actions ZIP first." >&2
        exit 1
    fi
    (cd build/browser && shasum -a 256 -c SHA256SUMS)
    browser=(--bundle build/browser/ladybird.vbdl --name ladybird-web --title Ladybird)
fi
mkdir -p results
folder=$(mktemp -d "$PWD/results/${mode}-XXXXXXXX")
out="$folder/guest"
echo "Evidence will be in $out"
case "$mode" in
    delivery)
        [[ $# -eq 0 ]] || { echo 'The delivery test exits on its own.' >&2; exit 2; }
        "${base[@]}" --fixture-bundle fixture/hademo.vbdl --bundle fixture/haclient.vbdl \
          --name haclient --transient --seconds 12 --expect 'haclient: Home Assistant Demo assets passed' --out "$out" ;;
    probe)
        python3 -B tools/probe.py > "$folder/probe.url"
        "${base[@]}" "${browser[@]}" --start-url-file "$folder/probe.url" \
          --seconds "${PROBE_SECONDS:-90}" --checkpoint 10 --tap 360 620 --tap-delay 5 --resume \
          --expect 'starting LibWebView' --out "$out" "$@"
        python3 -B tools/probe.py "$out" ;;
    demo)
        "${base[@]}" "${browser[@]}" --fixture-bundle "$fixture" \
          --start-url http://127.0.0.1:8123/ --seconds "${DEMO_SECONDS:-160}" --checkpoint 10 \
          --expect 'starting LibWebView' --out "$out" "$@"
        echo 'Inspect screen.png and runtime.log for actual dashboard rendering and module requests.' ;;
esac
