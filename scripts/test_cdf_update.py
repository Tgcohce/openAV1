#!/usr/bin/env python3
"""Test whether disable_cdf_update=1 fixes failing cases.

Also tries disable_cdf_update=0 with the failing cases to see detailed output.
"""
import tempfile, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file
from golden.bitstream import (
    make_obu, build_sequence_header, BitstreamWriter,
    OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME,
    build_frame_header_bits
)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")

def build_frame_obu_custom(width, height, qindex, tile_data, disable_cdf_update=False):
    """Build a frame OBU with optional disable_cdf_update override."""
    w = BitstreamWriter()

    # Same as build_frame_header_bits but with configurable disable_cdf_update
    w.write_bit(1 if disable_cdf_update else 0)  # disable_cdf_update
    w.write_bit(0)   # allow_screen_content_tools = 0
    w.write_bit(0)   # render_and_frame_size_different = 0

    mi_cols = 2 * ((width + 7) >> 3)
    mi_rows = 2 * ((height + 7) >> 3)
    sb_cols = (mi_cols + 15) // 16
    sb_rows = (mi_rows + 15) // 16

    w.write_bit(1)   # uniform_tile_spacing_flag

    max_tile_width_sb = 4096 // 64
    min_log2_tile_cols = 0
    while (sb_cols >> min_log2_tile_cols) > max_tile_width_sb:
        min_log2_tile_cols += 1
    tile_cols_log2 = min_log2_tile_cols
    max_log2_tile_cols = tile_cols_log2
    while (sb_cols >> (max_log2_tile_cols + 1)) >= 1:
        max_log2_tile_cols += 1
    if tile_cols_log2 < max_log2_tile_cols:
        w.write_bit(0)

    max_tile_height_sb = 4096 // 64
    min_log2_tile_rows = 0
    tile_rows_log2 = min_log2_tile_rows
    max_log2_tile_rows = tile_rows_log2
    while (sb_rows >> (max_log2_tile_rows + 1)) >= 1:
        max_log2_tile_rows += 1
    if tile_rows_log2 < max_log2_tile_rows:
        w.write_bit(0)

    w.write_bits(qindex, 8)
    w.write_bit(0)   # delta_q_y_dc
    w.write_bit(0)   # using_qmatrix
    w.write_bit(0)   # segmentation_enabled
    if qindex > 0:
        w.write_bit(0)   # delta_q_present

    coded_lossless = (qindex == 0)
    if not coded_lossless:
        w.write_bits(0, 6)   # loop_filter_level[0]
        w.write_bits(0, 6)   # loop_filter_level[1]
        w.write_bits(0, 3)   # sharpness
        w.write_bit(0)       # delta_enabled
    if not coded_lossless:
        w.write_bit(0)   # tx_mode_select
    w.write_bit(1)   # reduced_tx_set

    w.byte_align()
    header_bytes = w.get_bytes()
    return header_bytes + tile_data


def test_case(label, qcoeffs, qindex=100, disable_cdf=False):
    block_coeffs = {(0, 0): list(qcoeffs)}
    tile_data = encode_real_tile(4, 4, qindex, block_coeffs)
    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b"")
    sh = make_obu(OBU_SEQUENCE_HEADER, build_sequence_header(4, 4))
    fr_payload = build_frame_obu_custom(4, 4, qindex, tile_data, disable_cdf)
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
        cdf_str = "CDF_OFF" if disable_cdf else "CDF_ON "
        print(f"  {cdf_str} {label}: {status}")
        return ok
    finally:
        for p in [ivf_path, raw_path]:
            if os.path.exists(p):
                os.unlink(p)


# --- Previously FAILING cases, test with CDF on and off ---
print("=== Previously failing cases ===")
test_cases = [
    ("EOB=4 class2 extra1", lambda: [3] + [0]*15 + [0]),  # will fix below
    ("DC=3 AC1=5", [3, 5] + [0]*14),
    ("DC=10 AC1=5", [10, 5] + [0]*14),
    ("EOB=5 class3", None),
    ("EOB=8 class3", None),
]

# EOB=4
qc4 = [3] + [0]*15; qc4[SCAN_4X4_2D[3]] = 1
for disable in [False, True]:
    test_case("EOB=4 class2 extra1", qc4, disable_cdf=disable)

# DC=3 AC=5
for disable in [False, True]:
    test_case("DC=3 AC1=5", [3, 5] + [0]*14, disable_cdf=disable)

# EOB=5
qc5 = [3] + [0]*15; qc5[SCAN_4X4_2D[4]] = 1
for disable in [False, True]:
    test_case("EOB=5 class3 extra", qc5, disable_cdf=disable)

print()
print("=== Previously passing cases (verify still pass) ===")
for disable in [False, True]:
    test_case("EOB=1 DC=3", [3] + [0]*15, disable_cdf=disable)
    test_case("EOB=2 DC=3 AC=4", [3, 4] + [0]*14, disable_cdf=disable)
    test_case("EOB=3 class2", [3] + [0]*15[:3] + [1] + [0]*11, disable_cdf=disable)

# Actually EOB=3 correctly:
qc3 = [3] + [0]*15; qc3[SCAN_4X4_2D[2]] = 1
for disable in [False, True]:
    test_case("EOB=3 correct", qc3, disable_cdf=disable)

# --- Also test: does tile data differ with CDF on vs off? ---
print()
print("=== Tile data comparison (CDF doesn't affect tile entropy data) ===")
# NOTE: disable_cdf_update only affects the frame header bit,
# NOT the encoder's CDF adaptation. The encoder always adapts CDFs.
# This tests whether dav1d's interpretation changes.
print("(disable_cdf_update only changes frame header, tile data stays the same)")
