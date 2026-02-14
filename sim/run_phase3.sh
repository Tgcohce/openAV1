#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
export PYTHONPATH="$PROJECT_DIR"

echo "=== OpenAV1 Phase 3 — Entropy Encoder RTL Simulation ==="
echo ""

# --- Phase 1 regression ---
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

# --- Phase 3a: Bool encoder ---
echo "--- Phase 3a: Bool encoder ---"
rm -rf sim_build_bool results_bool.xml 2>/dev/null || true
make -f Makefile.bool SIM=icarus 2>&1
echo ""

# --- Phase 3b: Coefficient encoder + bool encoder integration ---
echo "--- Phase 3b: Coefficient encoder (integration) ---"
rm -rf sim_build_coeff_enc results_coeff_enc.xml 2>/dev/null || true
make -f Makefile.coeff_enc SIM=icarus 2>&1
echo ""

echo "=== All Phase 3 tests complete (38 total) ==="
