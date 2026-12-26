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
export VIOLETOS_DIR="$root/VioletOS" JS_JIT=OFF JOBS=4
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
# Retrieve the matching musl sources up front. The VioletOS SHA-256
# is checked before extraction and again by the upstream build script.
curl --proto '=https' --retry 3 --connect-timeout 15 -fsSL \
  https://raw.githubusercontent.com/b0hemia/diskOS/79a5683932a2ab8cb2d5f759174c09c7930e96e5/corresponding-source/linux-squashfs-musl/musl-1.2.5.tar.gz \
  -o build/musl-1.2.5.tar.gz
echo "a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4  build/musl-1.2.5.tar.gz" | sha256sum -c -
sed -i 's|curl -fsSL "$MUSL_URL" -o|cp /workspace/build/musl-1.2.5.tar.gz|' scripts/build-chrome.sh
grep -Fq 'cp /workspace/build/musl-1.2.5.tar.gz' scripts/build-chrome.sh
sed '/^if \[ "${SKIP_SHIM:-0}"/,$d' scripts/build-chrome.sh > scripts/prepare-loader.sh
run_in_builder bash /workspace/scripts/prepare-loader.sh
test -s build/violet-loader/lib/libc.so
# Resolve the SDK's Rust dependencies before the long C++ compile.
cp "$VIOLETOS_DIR/apps/Cargo.lock" chrome/Cargo.lock
run_in_builder bash /workspace/scripts/build-chrome.sh --check
if ! run_in_builder bash /workspace/scripts/build-ladybird.sh 2>&1 | tee "$root/engine.log"; then
    test -s build/ladybird-release/build.ninja
    grep -Eiq '(^|[ :])(killed|out of memory|cannot allocate memory)([ :]|$)' "$root/engine.log"
    JOBS=2 STEPS='build stage' run_in_builder bash /workspace/scripts/build-ladybird.sh
fi
# Preserve the public engine and its shim on late packaging failures.
recover_stage() {
    mkdir -p "$here/recovery-out"
    paths=(build/stage build/stage-elf-report.txt)
    if test -f build/shim/libviolet_webview.so; then paths+=(build/shim/libviolet_webview.so); fi
    if test -f build/chrome-target/aarch64-unknown-linux-musl/release/violet-ladybird; then
        paths+=(build/chrome-target/aarch64-unknown-linux-musl/release/violet-ladybird)
    fi
    if run_in_builder cp /etc/ssl/certs/ca-certificates.crt /workspace/build/public-roots.pem; then paths+=(build/public-roots.pem); fi
    tar -czf "$here/recovery-out/stage.tar.gz" "${paths[@]}"
}
# EXIT also runs when errexit stops inside a helper function.
trap 'rc=$?; if ((rc != 0)); then set +e; recover_stage; fi; exit "$rc"' EXIT
test "$(git -c safe.directory="$PWD/upstream" -C upstream rev-parse HEAD)" = "$engine"
df -h "$root"
run_in_builder env CARGO_NET_OFFLINE=true bash /workspace/scripts/build-chrome.sh
run_in_builder python3 /workspace/scripts/pack-bundle.py --name ladybird-web
mkdir -p "$here/out"
cp out/ladybird.vbdl "$here/out/"
trap - EXIT
cd "$here/out"
printf '%s %s\n' 'VioletOS' "$os" 'Port' "$port" 'Ladybird' "$engine" > sources.txt
sha256sum ladybird.vbdl sources.txt | tee SHA256SUMS
