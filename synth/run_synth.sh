#!/usr/bin/env bash
# ===========================================================================
# run_synth.sh — One-command OpenAV1 synthesis via OpenLane 2 (Docker)
# ===========================================================================
# Usage from Windows:  docker run ... (see below)
# Usage from inside container:  bash /work/synth/run_synth.sh
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "=== OpenAV1 Synthesis ==="
echo "Project root: $PROJECT_ROOT"

# Step 1: Verify no 'initial' blocks in synth RTL
echo ""
echo "--- Step 1: Verifying no 'initial' blocks in synth RTL ---"
for f in "$PROJECT_ROOT/rtl/quantizer_synth.sv" "$PROJECT_ROOT/rtl/inverse_quantizer_synth.sv"; do
    if grep -q "initial begin" "$f"; then
        echo "ERROR: Found 'initial begin' in $f — synthesis will fail!"
        exit 1
    fi
    echo "  OK: $(basename "$f") — no initial blocks"
done

# Step 2: Run OpenLane
echo ""
echo "--- Step 2: Running OpenLane synthesis + PnR ---"
echo "Config: $SCRIPT_DIR/config.json"

cd "$SCRIPT_DIR"
python3 -m openlane "$SCRIPT_DIR/config.json"

# Step 3: Find latest run and extract reports
echo ""
echo "--- Step 3: Extracting reports ---"
LATEST_RUN=$(ls -td "$SCRIPT_DIR/runs/"*/  2>/dev/null | head -1)
if [ -z "$LATEST_RUN" ]; then
    echo "ERROR: No run directory found!"
    exit 1
fi
echo "Latest run: $LATEST_RUN"

# Copy key reports to results/
mkdir -p "$SCRIPT_DIR/results"

find "$LATEST_RUN" -name "*.stat.rpt" -exec cp {} "$SCRIPT_DIR/results/" \; 2>/dev/null || true
find "$LATEST_RUN" -name "*timing*" -exec cp {} "$SCRIPT_DIR/results/" \; 2>/dev/null || true
find "$LATEST_RUN" -name "*.gds" -exec cp {} "$SCRIPT_DIR/results/" \; 2>/dev/null || true

echo ""
echo "=== Synthesis Complete ==="
echo "Results copied to: $SCRIPT_DIR/results/"
echo "Full run output:   $LATEST_RUN"

# Print summary if stat report exists
STAT_RPT=$(find "$SCRIPT_DIR/results/" -name "*.stat.rpt" | head -1)
if [ -n "$STAT_RPT" ]; then
    echo ""
    echo "--- Synthesis Statistics ---"
    cat "$STAT_RPT"
fi
