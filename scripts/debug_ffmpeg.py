#!/usr/bin/env python3
"""Get detailed ffmpeg error output for failing cases."""
import tempfile, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file
from golden.bitstream import (make_obu, build_sequence_header, build_frame_obu,
                               OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")

def test_with_detail(label, qcoeffs, qindex=100):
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

        # Print tile data hex
        print("Tile data (%d bytes): %s" % (len(tile_data),
              ' '.join('%02x' % b for b in tile_data)))
        print("Full frame (%d bytes): %s" % (len(frame_data),
              ' '.join('%02x' % b for b in frame_data)))

        # Run ffmpeg with verbose logging
        result = subprocess.run(
            [FFMPEG, "-y", "-v", "debug", "-i", ivf_path,
             "-f", "rawvideo", "-pix_fmt", "gray", raw_path],
            capture_output=True, text=True, timeout=10
        )
        print("Return code: %d" % result.returncode)
        # Print last 30 lines of stderr
        lines = result.stderr.strip().split('\n')
        for line in lines[-30:]:
            if 'error' in line.lower() or 'Error' in line or 'warning' in line.lower():
                print("  >>> %s" % line)
            elif 'corrupt' in line.lower() or 'invalid' in line.lower() or 'damaged' in line.lower():
                print("  >>> %s" % line)
        # Print ALL lines that contain "AV1" or "av1" or decoder-related messages
        for line in lines:
            if any(kw in line.lower() for kw in ['av1', 'dav1d', 'tile', 'coeff', 'decode']):
                print("  AV1: %s" % line)
        # Print last 10 lines regardless
        print("Last 10 lines of stderr:")
        for line in lines[-10:]:
            print("  %s" % line)
        print()
    finally:
        for p in [ivf_path, raw_path]:
            if os.path.exists(p):
                os.unlink(p)

# Test passing case
print("=" * 60)
print("PASSING: EOB=3 DC=3 scan2=1")
print("=" * 60)
qc = [3] + [0]*15; qc[SCAN_4X4_2D[2]] = 1
test_with_detail("EOB=3 PASS", qc)

# Test failing case
print("=" * 60)
print("FAILING: EOB=4 DC=3 scan3=1")
print("=" * 60)
qc = [3] + [0]*15; qc[SCAN_4X4_2D[3]] = 1
test_with_detail("EOB=4 FAIL", qc)

# Test failing AC level
print("=" * 60)
print("FAILING: DC=3 AC1=5")
print("=" * 60)
test_with_detail("DC=3 AC1=5", [3, 5] + [0]*14)
