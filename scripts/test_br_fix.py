#!/usr/bin/env python3
"""Test the BR context fix: clamp=15 instead of clamp=3.

Generates IVF files for various coefficient patterns and tests with ffmpeg/dav1d.
"""
import tempfile, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file
from golden.bitstream import (
    make_obu, build_sequence_header, build_frame_obu,
    OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME,
)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")


def test_case(label, qcoeffs, qindex=100):
    """Build a full IVF file and test with ffmpeg."""
    block_coeffs = {(0, 0): list(qcoeffs)}
    tile_data = encode_real_tile(4, 4, qindex, block_coeffs)

    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b"")
    sh = make_obu(OBU_SEQUENCE_HEADER, build_sequence_header(4, 4))
    fr_payload = build_frame_obu(4, 4, qindex, tile_data)
    fr = make_obu(OBU_FRAME, fr_payload)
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
        status = "PASS" if ok else "FAIL"
        print(f"  {status}  {label}")
        if not ok:
            # Show error line
            for line in result.stderr.split('\n'):
                if 'error' in line.lower() or 'invalid' in line.lower():
                    print(f"         {line.strip()}")
                    break
        return ok
    finally:
        for p in [ivf_path, raw_path]:
            if os.path.exists(p):
                os.unlink(p)


# ── Test Suite ──
pass_count = 0
fail_count = 0
results = []

def run(label, qcoeffs, qindex=100):
    global pass_count, fail_count
    ok = test_case(label, qcoeffs, qindex)
    if ok:
        pass_count += 1
    else:
        fail_count += 1
    results.append((label, ok))


print("=== DC-only (should all PASS) ===")
for dc in [1, 3, 5, 10, 15, 20, 30]:
    run(f"DC={dc}", [dc] + [0]*15)
    run(f"DC=-{dc}", [-dc] + [0]*15)

print("\n=== EOB=2 with various AC levels (previously failed for AC>=5) ===")
for ac in range(1, 16):
    run(f"DC=3 AC1={ac}", [3, ac] + [0]*14)

print("\n=== EOB=2 with negative AC ===")
for ac in [1, 3, 5, 10]:
    run(f"DC=3 AC1=-{ac}", [3, -ac] + [0]*14)

print("\n=== EOB at various scan positions ===")
for eob in range(1, 17):
    qc = [3] + [0]*15
    if eob > 1:
        qc[SCAN_4X4_2D[eob-1]] = 1
    run(f"EOB={eob} (DC=3, scan[{eob-1}]=1)", qc)

print("\n=== Mixed coefficients ===")
run("DC=5 AC1=3 AC2=1", [5, 3, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
run("DC=10 AC1=5", [10, 5] + [0]*14)
run("DC=3 AC1=4 AC4=2", [3, 4, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
run("DC=1 AC1=1 AC2=1 AC3=1", [1, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0])
run("DC=15 (golomb boundary)", [15] + [0]*15)
run("DC=16 (golomb)", [16] + [0]*15)
run("All ones", [1]*16)

print("\n=== Summary ===")
print(f"  PASSED: {pass_count}/{pass_count + fail_count}")
print(f"  FAILED: {fail_count}/{pass_count + fail_count}")
if fail_count > 0:
    print("\n  Failed cases:")
    for label, ok in results:
        if not ok:
            print(f"    - {label}")
