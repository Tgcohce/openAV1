#!/usr/bin/env python3
"""Test AV1 coefficient encoding with ffmpeg for various EOB values."""
import tempfile, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file
from golden.bitstream import (make_obu, build_sequence_header, build_frame_obu,
                               OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")

passed = 0
failed = 0

def do_test(label, qcoeffs, qindex=100):
    global passed, failed
    block_coeffs = {(0, 0): list(qcoeffs)}
    tile_data = encode_real_tile(4, 4, qindex, block_coeffs)
    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b"")
    sh = make_obu(OBU_SEQUENCE_HEADER, build_sequence_header(4, 4))
    fr = make_obu(OBU_FRAME, build_frame_obu(4, 4, qindex, tile_data))
    frame_data = td_obu + sh + fr

    ivf_path = tempfile.mktemp(suffix=".ivf")
    raw_path = tempfile.mktemp(suffix=".raw")
    try:
        write_ivf_file(ivf_path, 4, 4, [frame_data])
        result = subprocess.run(
            [FFMPEG, "-y", "-i", ivf_path, "-f", "rawvideo", "-pix_fmt", "gray", raw_path],
            capture_output=True, text=True, timeout=10
        )
        ok = result.returncode == 0
        px = None
        if ok and os.path.getsize(raw_path) == 16:
            with open(raw_path, "rb") as f:
                px = list(f.read())
        status = "PASS" if ok else "FAIL"
        pxstr = str(px[:4]) if px else ""
        print("  %s: %s  %s" % (label, status, pxstr))
        if ok:
            passed += 1
        else:
            failed += 1
        return ok
    finally:
        for p in [ivf_path, raw_path]:
            if os.path.exists(p):
                os.unlink(p)

# --- 1. EOB values with eob_extra bits ---
print("=== EOB Extra Bit Tests ===")
qc3 = [3] + [0]*15; qc3[SCAN_4X4_2D[2]] = 1
qc4 = [3] + [0]*15; qc4[SCAN_4X4_2D[3]] = 1
do_test("EOB=3 class2 extra0", qc3)
do_test("EOB=4 class2 extra1", qc4)

for eob in [5, 6, 7, 8]:
    qc = [3] + [0]*15
    qc[SCAN_4X4_2D[eob-1]] = 1
    do_test("EOB=%d class3" % eob, qc)

# --- 2. DC-only at various levels ---
print("\n=== DC-only various levels ===")
for lvl in [1, 2, 3, 4, 5, 6, 10, 14, 15, 20]:
    do_test("DC=%d" % lvl, [lvl] + [0]*15)

# --- 3. AC level at EOB=2 ---
print("\n=== AC level at EOB=2 ===")
for ac_lvl in [1, 2, 3, 4, 5, 6, 10, 14, 15]:
    do_test("DC=3 AC1=%d" % ac_lvl, [3, ac_lvl] + [0]*14)

# --- 4. EOB=4 combos ---
print("\n=== EOB=4 combos ===")
qc = [1] + [0]*15; qc[SCAN_4X4_2D[3]] = 1
do_test("EOB4 DC1 last1", qc)
qc = [1] + [0]*15; qc[SCAN_4X4_2D[3]] = 2
do_test("EOB4 DC1 last2", qc)
qc = [2] + [0]*15; qc[SCAN_4X4_2D[3]] = 1
do_test("EOB4 DC2 last1", qc)

# --- 5. Isolate: 2 non-zero at scan positions 0,1 vs 0,2 vs 0,3 ---
print("\n=== Two non-zero at different scan positions ===")
for si in range(1, 8):
    qc = [3] + [0]*15
    rp = SCAN_4X4_2D[si]
    qc[rp] = 1
    do_test("DC=3 + scan%d=1 raster%d" % (si, rp), qc)

# --- Summary ---
total = passed + failed
print("\n" + "="*50)
if failed == 0:
    print("ALL %d TESTS PASSED" % passed)
else:
    print("FAILED: %d/%d tests failed" % (failed, total))
print("="*50)
