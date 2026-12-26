#!/usr/bin/env bash
# A fresh Linux arm64 work tree. No Mac integration, credentials or private data.
set -euo pipefail
test "$(uname -sm)" = 'Linux aarch64'
root="$(mktemp -d "${RUNNER_TEMP:-/tmp}/violet-full.XXXXXXXX")"
here="$PWD"
df -h "$root" /var/lib/docker
free -h
docker version --format '{{.Server.Version}}'
port=87027179b20eb77ca7313b6fac64d8f5db18805b
os=0b23070dde723306ecc7a61859d184f710fab2d7
engine=21702e463c62b3d82f1994be8726c43689713f33
fetch() {
    local target="$root/$1"
    git init -q "$target"
    git -C "$target" fetch -q --depth 1 "https://github.com/$2.git" "$3"
    git -C "$target" checkout -q --detach FETCH_HEAD
    test "$(git -C "$target" rev-parse HEAD)" = "$3"
    git -C "$target" log -1 --format='%H %s'
}
fetch VioletOS Immortal-Protocols/VioletOS "$os"
fetch port nskpaun/violet-ladybird "$port"
export VIOLETOS_DIR="$root/VioletOS" JS_JIT=OFF JOBS=3
cd "$root/port"
# Disable code generation permission for this interpreter-only test.
sed -i 's/^caps: net jit audio-out$/caps: net audio-out/' chrome/manifest.txt
grep -qx 'caps: net audio-out' chrome/manifest.txt
# Keep the original port's site isolation override for testing public demo content only.
# Start locally, without contacting any site on launch.
sed -i 's|"https://example.com/";|"about:blank";|' chrome/src/main.rs
# Bound vcpkg intermediates on a standard hosted runner.
sed -i 's/-DLADYBIRD_VCPKG_TYPE=release /-DLADYBIRD_VCPKG_TYPE=release -DVCPKG_INSTALL_OPTIONS=--clean-after-build /' scripts/build-ladybird.sh
grep -q "LADYBIRD_COMMIT:-$engine" scripts/build-ladybird.sh
run_in_builder() {
    bash scripts/run-docker.sh env CCACHE_DISABLE=1 VCPKG_BINARY_SOURCES=clear \
        VCPKG_MAX_CONCURRENCY=$JOBS CMAKE_BUILD_PARALLEL_LEVEL=$JOBS CARGO_BUILD_JOBS=$JOBS \
        LADYBIRD_COMMIT="$engine" "$@"
}
run_in_builder bash /workspace/scripts/test-chrome.sh
run_in_builder bash /workspace/scripts/build-ladybird.sh
test "$(git -c safe.directory="$PWD/upstream" -C upstream rev-parse HEAD)" = "$engine"
df -h "$root"
run_in_builder bash /workspace/scripts/build-chrome.sh
run_in_builder python3 /workspace/scripts/pack-bundle.py --name ladybird-web
mkdir -p "$here/out"
cp out/ladybird.vbdl "$here/out/"
cd "$here/out"
printf '%s %s\n' 'VioletOS' "$os" 'Port' "$port" 'Ladybird' "$engine" > sources.txt
sha256sum ladybird.vbdl sources.txt | tee SHA256SUMS
