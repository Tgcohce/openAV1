#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
export PYTHONPATH="$PROJECT_DIR"

echo "=== OpenAV1 Phase 1 — RTL Simulation ==="

cd "$PROJECT_DIR/tb"
rm -rf sim_build __pycache__ results.xml 2>/dev/null || true
make SIM=icarus 2>&1
