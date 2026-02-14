#!/usr/bin/env python3
"""Compare the full IVF/OBU bytes for passing and failing cases.

Also try to install dav1d for better error messages.
"""
import tempfile, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file
from golden.bitstream import (
    make_obu, build_sequence_header, build_frame_obu,
    OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME,
    encode_leb128
)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")

def make_full_frame(qcoeffs, qindex=100):
    """Build a complete frame for IVF."""
    block_coeffs = {(0, 0): list(qcoeffs)}
    tile_data = encode_real_tile(4, 4, qindex, block_coeffs)
    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b"")
    sh = make_obu(OBU_SEQUENCE_HEADER, build_sequence_header(4, 4))
    fr_payload = build_frame_obu(4, 4, qindex, tile_data)
    fr = make_obu(OBU_FRAME, fr_payload)
    frame_data = td_obu + sh + fr
    return frame_data, tile_data, fr_payload


def hex_dump(data, prefix="  "):
    """Pretty hex dump with offsets."""
    for i in range(0, len(data), 16):
        chunk = data[i:i+16]
        hex_str = ' '.join(f'{b:02x}' for b in chunk)
        ascii_str = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        print(f"{prefix}{i:04x}: {hex_str:<48s} {ascii_str}")


def compare_cases(label1, qcoeffs1, label2, qcoeffs2, qindex=100):
    frame1, tile1, payload1 = make_full_frame(qcoeffs1, qindex)
    frame2, tile2, payload2 = make_full_frame(qcoeffs2, qindex)

    print(f"\n{'='*70}")
    print(f"  {label1} vs {label2}")
    print(f"{'='*70}")

    print(f"\n  {label1} tile data ({len(tile1)} bytes):")
    print(f"    {' '.join(f'{b:02x}' for b in tile1)}")
    print(f"  {label2} tile data ({len(tile2)} bytes):")
    print(f"    {' '.join(f'{b:02x}' for b in tile2)}")

    print(f"\n  {label1} frame payload ({len(payload1)} bytes):")
    print(f"    {' '.join(f'{b:02x}' for b in payload1)}")
    print(f"  {label2} frame payload ({len(payload2)} bytes):")
    print(f"    {' '.join(f'{b:02x}' for b in payload2)}")

    # Find first differing byte in payload
    min_len = min(len(payload1), len(payload2))
    for i in range(min_len):
        if payload1[i] != payload2[i]:
            print(f"\n  First payload diff at byte {i}: {payload1[i]:02x} vs {payload2[i]:02x}")
            # Show which part this is in
            # Frame header is the first few bytes, tile data is the rest
            header_len = len(payload1) - len(tile1)
            if i < header_len:
                print(f"  (within frame header, offset {i})")
            else:
                print(f"  (within tile data, tile offset {i - header_len})")
            break
    else:
        if len(payload1) != len(payload2):
            print(f"\n  Payloads differ in length: {len(payload1)} vs {len(payload2)}")
        else:
            print(f"\n  Payloads identical!")

    print(f"\n  {label1} full frame ({len(frame1)} bytes):")
    hex_dump(frame1)
    print(f"\n  {label2} full frame ({len(frame2)} bytes):")
    hex_dump(frame2)

    # Test both with ffmpeg
    for label, frame in [(label1, frame1), (label2, frame2)]:
        ivf_path = tempfile.mktemp(suffix=".ivf")
        raw_path = tempfile.mktemp(suffix=".raw")
        try:
            write_ivf_file(ivf_path, 4, 4, [frame])
            result = subprocess.run(
                [FFMPEG, "-y", "-v", "trace", "-i", ivf_path,
                 "-f", "rawvideo", "-pix_fmt", "gray", raw_path],
                capture_output=True, text=True, timeout=10
            )
            status = "PASS" if result.returncode == 0 else "FAIL"
            print(f"\n  {label}: {status}")
            # Show relevant trace lines
            for line in result.stderr.split('\n'):
                if any(kw in line.lower() for kw in ['error', 'corrupt', 'invalid', 'av1']):
                    print(f"    {line.strip()}")
        finally:
            for p in [ivf_path, raw_path]:
                if os.path.exists(p):
                    os.unlink(p)


# Compare EOB=3 (PASS) vs EOB=4 (FAIL)
qc3 = [3] + [0]*15; qc3[SCAN_4X4_2D[2]] = 1
qc4 = [3] + [0]*15; qc4[SCAN_4X4_2D[3]] = 1
compare_cases("EOB=3 PASS", qc3, "EOB=4 FAIL", qc4)

# Compare DC=3,AC=4 (PASS) vs DC=3,AC=5 (FAIL)
compare_cases("DC3_AC4 PASS", [3, 4] + [0]*14, "DC3_AC5 FAIL", [3, 5] + [0]*14)

# Also show the simplest possible: DC=1 (PASS) -- to see baseline
print("\n\n=== Baseline: DC=1 (simplest passing case) ===")
frame_dc1, tile_dc1, payload_dc1 = make_full_frame([1] + [0]*15)
print(f"  Tile data ({len(tile_dc1)} bytes): {' '.join(f'{b:02x}' for b in tile_dc1)}")
print(f"  Payload ({len(payload_dc1)} bytes): {' '.join(f'{b:02x}' for b in payload_dc1)}")
hex_dump(frame_dc1)
