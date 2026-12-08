#!/usr/bin/env bash
set -euo pipefail

# Keep the historical shell entry point and use the portable case builder.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$script_dir/../rebuild.py" case1 "$@"
