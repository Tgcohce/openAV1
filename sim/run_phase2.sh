#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
export PYTHONPATH="$PROJECT_DIR"

echo "=== OpenAV1 Phase 2 — Quantizer RTL Simulation ==="
echo ""

# --- Phase 1 regression (quick sanity check) ---
echo "--- Phase 1: DCT regression ---"
cd "$PROJECT_DIR/tb"
rm -rf sim_build __pycache__ results.xml 2>/dev/null || true
make SIM=icarus 2>&1
echo ""

# --- Phase 2a: Standalone quantizer ---
echo "--- Phase 2a: Standalone quantizer ---"
rm -rf sim_build_quant results_quant.xml 2>/dev/null || true
make -f Makefile.quant SIM=icarus 2>&1
echo ""

# --- Phase 2b: Full DCT → Quantizer pipeline ---
echo "--- Phase 2b: Full DCT → Quantizer pipeline ---"
rm -rf sim_build_pipe results_pipe.xml 2>/dev/null || true
make -f Makefile.pipe SIM=icarus 2>&1
echo ""

echo "=== All Phase 2 tests complete ==="
