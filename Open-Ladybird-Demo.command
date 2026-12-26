#!/bin/bash
# Local simulator only. Neither the viewer nor this script renders web content.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -B tools/launch.py browser "$@"
