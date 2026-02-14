#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
export PYTHONPATH="$PROJECT_DIR"

echo "=== OpenAV1 Phase 4 — Full Intra Encode Pipeline ==="
echo ""

cd "$PROJECT_DIR/tb"

# --- Phase 1: DCT ---
echo "--- Phase 1: DCT (7 tests) ---"
rm -rf sim_build __pycache__ results.xml 2>/dev/null || true
make SIM=icarus 2>&1
echo ""

# --- Phase 2a: Standalone quantizer ---
echo "--- Phase 2a: Standalone quantizer (8 tests) ---"
rm -rf sim_build_quant results_quant.xml 2>/dev/null || true
make -f Makefile.quant SIM=icarus 2>&1
echo ""

# --- Phase 2b: DCT → Quantizer pipeline ---
echo "--- Phase 2b: DCT → Quantizer pipeline (7 tests) ---"
rm -rf sim_build_pipe results_pipe.xml 2>/dev/null || true
make -f Makefile.pipe SIM=icarus 2>&1
echo ""

# --- Phase 3a: Bool encoder ---
echo "--- Phase 3a: Bool encoder (10 tests) ---"
rm -rf sim_build_bool results_bool.xml 2>/dev/null || true
make -f Makefile.bool SIM=icarus 2>&1
echo ""

# --- Phase 3b: Coefficient encoder + bool encoder ---
echo "--- Phase 3b: Coefficient encoder integration (6 tests) ---"
rm -rf sim_build_coeff_enc results_coeff_enc.xml 2>/dev/null || true
make -f Makefile.coeff_enc SIM=icarus 2>&1
echo ""

# --- Phase 4a: Inverse quantizer + IDCT pipeline ---
echo "--- Phase 4a: Inverse quantizer + IDCT pipeline (7 tests) ---"
rm -rf sim_build_inv results_inv.xml 2>/dev/null || true
make -f Makefile.inv SIM=icarus 2>&1
echo ""

# --- Phase 4b: DC predictor ---
echo "--- Phase 4b: DC predictor (5 tests) ---"
rm -rf sim_build_pred results_pred.xml 2>/dev/null || true
make -f Makefile.pred SIM=icarus 2>&1
echo ""

# --- Phase 4c: Full intra encode pipeline ---
echo "--- Phase 4c: Full intra encode pipeline (7 tests) ---"
rm -rf sim_build_intra results_intra.xml 2>/dev/null || true
make -f Makefile.intra SIM=icarus 2>&1
echo ""

echo "=========================================="
echo "=== All tests complete (57 total)      ==="
echo "=== Phase 1:  7  (DCT)                 ==="
echo "=== Phase 2:  15 (Quantizer + Pipeline)==="
echo "=== Phase 3:  16 (Entropy Encoder)     ==="
echo "=== Phase 4:  19 (Inverse + Predictor) ==="
echo "=========================================="
