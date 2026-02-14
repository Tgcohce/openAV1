#!/usr/bin/env bash
# ============================================================================
# run_sim.sh — One-command simulation runner for OpenAV1 Phase 1
# ============================================================================
#
# This script checks dependencies, runs the Cocotb testbench against the
# SystemVerilog DCT implementation, and reports results.
#
# Usage:
#   ./sim/run_sim.sh              # Run with Verilator (default)
#   ./sim/run_sim.sh icarus       # Run with Icarus Verilog
#   ./sim/run_sim.sh verilator 1  # Run with Verilator + waveform dump
#
# ============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TB_DIR="$PROJECT_ROOT/tb"

SIM="${1:-verilator}"
WAVES="${2:-0}"

echo "============================================================"
echo " OpenAV1 Phase 1 — DCT4x4 Simulation"
echo "============================================================"
echo " Simulator: $SIM"
echo " Waveforms: $([ "$WAVES" = "1" ] && echo "enabled" || echo "disabled")"
echo ""

# --------------------------------------------------------------------------
# Dependency checks
# --------------------------------------------------------------------------
echo "--- Checking dependencies ---"

check_cmd() {
    if command -v "$1" &> /dev/null; then
        echo "  [OK] $1 found: $(command -v "$1")"
        return 0
    else
        echo "  [MISSING] $1 not found"
        return 1
    fi
}

MISSING=0

check_cmd python3 || check_cmd python || { echo "  ERROR: Python 3 is required"; MISSING=1; }
check_cmd cocotb-config || { echo "  ERROR: Cocotb is required (pip install cocotb)"; MISSING=1; }

if [ "$SIM" = "verilator" ]; then
    check_cmd verilator || { echo "  ERROR: Verilator is required"; MISSING=1; }
elif [ "$SIM" = "icarus" ]; then
    check_cmd iverilog || { echo "  ERROR: Icarus Verilog is required"; MISSING=1; }
fi

# Check Python packages
python3 -c "import cocotb" 2>/dev/null || python -c "import cocotb" 2>/dev/null || {
    echo "  [MISSING] cocotb Python package"
    echo "  Install with: pip install cocotb"
    MISSING=1
}

if [ "$MISSING" -ne 0 ]; then
    echo ""
    echo "ERROR: Missing dependencies. Please install them and try again."
    echo ""
    echo "Quick install guide:"
    echo "  pip install cocotb"
    echo "  # Verilator: https://verilator.org/guide/latest/install.html"
    echo "  # Icarus:    apt install iverilog  (or brew install icarus-verilog)"
    exit 1
fi

echo ""

# --------------------------------------------------------------------------
# Run the Python golden model tests first
# --------------------------------------------------------------------------
echo "--- Running Python golden model tests ---"
cd "$PROJECT_ROOT"
python3 golden/dct4x4.py 2>/dev/null || python golden/dct4x4.py
echo ""

# --------------------------------------------------------------------------
# Run the RTL simulation
# --------------------------------------------------------------------------
echo "--- Running RTL simulation (Cocotb + $SIM) ---"
cd "$TB_DIR"

# Clean previous build
make clean 2>/dev/null || true

# Run simulation
make SIM="$SIM" WAVES="$WAVES" 2>&1 | tee "$PROJECT_ROOT/sim/sim_output.log"
SIM_EXIT=${PIPESTATUS[0]}

echo ""
echo "============================================================"

if [ "$SIM_EXIT" -eq 0 ]; then
    echo " RESULT: ALL TESTS PASSED"
else
    echo " RESULT: SOME TESTS FAILED (see output above)"
fi

echo "============================================================"
echo ""
echo " Simulation log: sim/sim_output.log"

# Check for VCD file
VCD_FILE=$(find "$TB_DIR/sim_build" -name "*.vcd" 2>/dev/null | head -1)
if [ -n "$VCD_FILE" ]; then
    echo " Waveform file:  $VCD_FILE"
    echo ""
    echo " To view waveforms:"
    echo "   gtkwave $VCD_FILE"
fi

echo ""
exit $SIM_EXIT
