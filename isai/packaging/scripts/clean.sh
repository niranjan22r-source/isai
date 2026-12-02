#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
rm -rf "$PROJECT_DIR/build" "$PROJECT_DIR/dist"
echo "Cleaned build/ and dist/"
