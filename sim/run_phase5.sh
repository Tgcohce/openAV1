#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
export PYTHONPATH="$PROJECT_DIR"

echo "=== OpenAV1 Phase 5 — AV1 Bitstream Assembly ==="
echo ""

cd "$PROJECT_DIR"

# --- Golden model self-tests ---
echo "--- 5a: BitstreamWriter + OBU + Seq/Frame Header (bitstream.py) ---"
python3 -m golden.bitstream
echo ""

echo "--- 5b: IVF Container (ivf.py) ---"
python3 -m golden.ivf
echo ""

echo "--- 5c: AV1 Daala EC Entropy Encoder (av1_entropy.py) ---"
python3 -m golden.av1_entropy
echo ""

echo "--- 5d: AV1 Tile Encoder (av1_tile.py) ---"
python3 -m golden.av1_tile
echo ""

echo "--- 5d2: AV1 Coefficient Encoder (av1_coeff.py) ---"
python3 -m golden.av1_coeff
echo ""

echo "--- 5e: Full Frame Encoder (encode_frame.py) ---"
python3 -m golden.encode_frame
echo ""

# --- ffmpeg/dav1d decode validation ---
echo "--- 5f: ffmpeg/dav1d decode validation ---"
FFMPEG=""
if command -v ffmpeg &>/dev/null; then
    FFMPEG="ffmpeg"
elif [ -x /tmp/ffmpeg ]; then
    FFMPEG="/tmp/ffmpeg"
fi

if [ -n "$FFMPEG" ]; then
    PASS=0
    FAIL=0
    for SIZE in "4 4" "8 8" "16 16" "32 32" "64 64"; do
        W=$(echo $SIZE | cut -d' ' -f1)
        H=$(echo $SIZE | cut -d' ' -f2)
        python3 -c "
from golden.encode_frame import encode_ivf
encode_ivf('/tmp/phase5_test.ivf', $W, $H, 100)
"
        if $FFMPEG -y -i /tmp/phase5_test.ivf -f rawvideo -pix_fmt gray /tmp/phase5_out.raw 2>/dev/null; then
            EXPECTED=$(($W * $H))
            ACTUAL=$(wc -c < /tmp/phase5_out.raw)
            if [ "$ACTUAL" -eq "$EXPECTED" ]; then
                echo "  ${W}x${H} qindex=100: PASS ($EXPECTED pixels decoded)"
                PASS=$((PASS + 1))
            else
                echo "  ${W}x${H} qindex=100: FAIL (expected $EXPECTED bytes, got $ACTUAL)"
                FAIL=$((FAIL + 1))
            fi
        else
            echo "  ${W}x${H} qindex=100: FAIL (ffmpeg decode error)"
            FAIL=$((FAIL + 1))
        fi
    done
    # Test different qindex values
    for QI in 0 50 200 255; do
        python3 -c "
from golden.encode_frame import encode_ivf
encode_ivf('/tmp/phase5_test.ivf', 16, 16, $QI)
"
        if $FFMPEG -y -i /tmp/phase5_test.ivf -f rawvideo -pix_fmt gray /tmp/phase5_out.raw 2>/dev/null; then
            echo "  16x16 qindex=$QI: PASS"
            PASS=$((PASS + 1))
        else
            echo "  16x16 qindex=$QI: FAIL (ffmpeg decode error)"
            FAIL=$((FAIL + 1))
        fi
    done
    rm -f /tmp/phase5_test.ivf /tmp/phase5_out.raw
    echo ""
    echo "  ffmpeg decode (flat): $PASS passed, $FAIL failed"

    # --- Real image encoding tests ---
    echo ""
    echo "--- 5g: Real image encoding + ffmpeg decode ---"
    RPASS=0
    RFAIL=0

    # Gradient at various qindex
    for QI in 50 100 200; do
        python3 -c "
from golden.encode_frame import encode_real_ivf
pixels = []
for r in range(16):
    for c in range(16):
        pixels.append(min(255, int(255 * c / 15)))
encode_real_ivf('/tmp/phase5_real.ivf', 16, 16, $QI, pixels)
"
        if $FFMPEG -y -i /tmp/phase5_real.ivf -f rawvideo -pix_fmt gray /tmp/phase5_real.raw 2>/dev/null; then
            ACTUAL=$(wc -c < /tmp/phase5_real.raw)
            if [ "$ACTUAL" -eq 256 ]; then
                # Check that pixels are NOT all 128 (proves real data encoded)
                NOT_FLAT=$(python3 -c "
data = open('/tmp/phase5_real.raw','rb').read()
print('1' if any(b != 128 for b in data) else '0')
")
                if [ "$NOT_FLAT" = "1" ]; then
                    echo "  gradient 16x16 qindex=$QI: PASS (real data decoded)"
                    RPASS=$((RPASS + 1))
                else
                    echo "  gradient 16x16 qindex=$QI: FAIL (all pixels = 128, no real data)"
                    RFAIL=$((RFAIL + 1))
                fi
            else
                echo "  gradient 16x16 qindex=$QI: FAIL (expected 256 bytes, got $ACTUAL)"
                RFAIL=$((RFAIL + 1))
            fi
        else
            echo "  gradient 16x16 qindex=$QI: FAIL (ffmpeg decode error)"
            RFAIL=$((RFAIL + 1))
        fi
    done

    # Checkerboard
    python3 -c "
from golden.encode_frame import encode_real_ivf
pixels = []
for r in range(16):
    for c in range(16):
        cell = ((c // 4) + (r // 4)) % 2
        pixels.append(192 if cell == 0 else 64)
encode_real_ivf('/tmp/phase5_real.ivf', 16, 16, 100, pixels)
"
    if $FFMPEG -y -i /tmp/phase5_real.ivf -f rawvideo -pix_fmt gray /tmp/phase5_real.raw 2>/dev/null; then
        echo "  checker 16x16 qindex=100: PASS"
        RPASS=$((RPASS + 1))
    else
        echo "  checker 16x16 qindex=100: FAIL (ffmpeg decode error)"
        RFAIL=$((RFAIL + 1))
    fi

    rm -f /tmp/phase5_real.ivf /tmp/phase5_real.raw
    echo ""
    echo "  real image decode: $RPASS passed, $RFAIL failed"
else
    echo "  ffmpeg not available, skipping decode validation"
fi
echo ""

echo "============================================"
echo "=== Phase 5 tests complete               ==="
echo "=== Golden model self-tests: 6 modules   ==="
echo "=== ffmpeg decode: 9 flat + 4 real image ==="
echo "============================================"
