#!/usr/bin/env python3
"""Generate a 4x4 test image, encode it with libaom (via ffmpeg), and
extract the tile data for comparison with our encoder.

Also try to decode our failing bitstreams with libaom's decoder separately.
"""
import tempfile, os, subprocess, sys, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.ivf import write_ivf_file, read_ivf_file
from golden.bitstream import (
    make_obu, build_sequence_header, build_frame_obu,
    OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME,
    decode_leb128
)
from golden.av1_tile import encode_real_tile
from golden.av1_coeff import SCAN_4X4_2D

FFMPEG = os.path.expanduser("~/ffmpeg-7.0.2-amd64-static/ffmpeg")

# Check if aomenc is available
def find_tool(name):
    result = subprocess.run(["which", name], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None

print("=== Tool availability ===")
for tool in ["aomenc", "aomdec", "dav1d", "ffmpeg"]:
    path = find_tool(tool)
    if path:
        print(f"  {tool}: {path}")
    else:
        print(f"  {tool}: NOT FOUND")

# Try to install dav1d and libaom tools
print("\n=== Trying to install tools ===")
result = subprocess.run(
    ["dpkg", "-l", "dav1d", "aom-tools"],
    capture_output=True, text=True
)
print(result.stdout[-200:] if result.stdout else "no output")

# Try to create a reference encoding with ffmpeg
print("\n=== Creating reference encoding with ffmpeg/libaom ===")

# Create a 4x4 gray image with specific pixel values
# Use flat pixel values that would result in known quantized coefficients
raw_path = tempfile.mktemp(suffix=".raw")
ref_ivf = tempfile.mktemp(suffix=".ivf")

# Write a 4x4 grayscale image: all pixels = 128
pixels = bytes([128] * 16)  # flat gray
with open(raw_path, "wb") as f:
    f.write(pixels)

try:
    # Encode with libaom at qindex=100
    # NOTE: ffmpeg maps -crf to libaom's qindex differently
    # Use -qp to set exact quantizer
    result = subprocess.run([
        FFMPEG, "-y",
        "-f", "rawvideo", "-pix_fmt", "gray", "-s", "4x4",
        "-i", raw_path,
        "-c:v", "libaom-av1",
        "-still-picture", "1",
        "-aom-params", "lossless=0:qp=100:enable-filter-intra=0:enable-intra-edge-filter=0:enable-cdef=0:enable-restoration=0:reduced-tx-type-set=1:use-intra-dct-only=1:tile-columns=0:tile-rows=0:sb-size=64:monochrome=1",
        "-frames:v", "1",
        ref_ivf
    ], capture_output=True, text=True, timeout=30)

    print(f"  ffmpeg return code: {result.returncode}")
    if result.returncode != 0:
        # Print last 10 lines of stderr
        lines = result.stderr.strip().split('\n')
        for line in lines[-10:]:
            print(f"    {line}")
    else:
        # Read the reference IVF and extract frame data
        print(f"  Reference IVF created: {ref_ivf}")
        with open(ref_ivf, "rb") as f:
            data = f.read()
        print(f"  File size: {len(data)} bytes")

        # Parse IVF header (32 bytes)
        if len(data) > 32:
            ivf_sig = data[:4]
            width = struct.unpack_from('<H', data, 12)[0]
            height = struct.unpack_from('<H', data, 14)[0]
            print(f"  IVF: sig={ivf_sig} {width}x{height}")

            # First frame at offset 32
            frame_size = struct.unpack_from('<I', data, 32)[0]
            frame_data = data[44:44+frame_size]  # 12 byte frame header
            print(f"  Frame size: {frame_size} bytes")
            print(f"  Frame data: {' '.join(f'{b:02x}' for b in frame_data[:60])}")

            # Parse OBUs
            offset = 0
            while offset < len(frame_data):
                hdr = frame_data[offset]
                obu_type = (hdr >> 3) & 0xF
                has_size = (hdr >> 1) & 1
                obu_type_names = {1: 'SEQ_HDR', 2: 'TD', 3: 'FRAME_HDR', 4: 'TILE_GROUP', 6: 'FRAME'}
                name = obu_type_names.get(obu_type, f'TYPE_{obu_type}')
                offset += 1

                if has_size:
                    size, leb_len = decode_leb128(frame_data[offset:])
                    offset += leb_len
                    payload = frame_data[offset:offset+size]
                    print(f"\n  OBU: {name} (type={obu_type}), size={size}")
                    print(f"    Payload: {' '.join(f'{b:02x}' for b in payload[:40])}")
                    if len(payload) > 40:
                        print(f"    ... ({len(payload)} bytes total)")

                    if obu_type == 6:  # FRAME
                        # The frame header + tile data
                        # Try to find where tile data starts (after byte alignment)
                        # Frame header bits vary, but we can look for the pattern
                        print(f"    Frame OBU payload ({len(payload)} bytes):")
                        print(f"    {' '.join(f'{b:02x}' for b in payload)}")

                    offset += size
                else:
                    print(f"\n  OBU: {name} (type={obu_type}), no size field")
                    break

except Exception as e:
    print(f"  Error: {e}")
finally:
    for p in [raw_path, ref_ivf]:
        if os.path.exists(p):
            os.unlink(p)

# Also try a simpler encoding approach
print("\n\n=== Try simpler libaom encoding ===")
raw_path = tempfile.mktemp(suffix=".raw")
ref_ivf = tempfile.mktemp(suffix=".ivf")

pixels = bytes([128] * 16)
with open(raw_path, "wb") as f:
    f.write(pixels)

try:
    # Try with basic options
    result = subprocess.run([
        FFMPEG, "-y",
        "-f", "rawvideo", "-pix_fmt", "gray", "-s", "4x4",
        "-i", raw_path,
        "-c:v", "libaom-av1",
        "-cpu-used", "0",
        "-still-picture", "1",
        "-b:v", "0", "-crf", "40",
        "-frames:v", "1",
        ref_ivf
    ], capture_output=True, text=True, timeout=30)

    print(f"  ffmpeg return code: {result.returncode}")
    if result.returncode != 0:
        lines = result.stderr.strip().split('\n')
        for line in lines[-5:]:
            print(f"    {line}")
    else:
        with open(ref_ivf, "rb") as f:
            data = f.read()
        print(f"  File size: {len(data)} bytes")

        # Parse frame
        if len(data) > 44:
            frame_size = struct.unpack_from('<I', data, 32)[0]
            frame_data = data[44:44+frame_size]
            print(f"  Frame ({frame_size} bytes): {' '.join(f'{b:02x}' for b in frame_data[:80])}")

except Exception as e:
    print(f"  Error: {e}")
finally:
    for p in [raw_path, ref_ivf]:
        if os.path.exists(p):
            os.unlink(p)
