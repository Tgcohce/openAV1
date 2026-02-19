"""
golden/encode_frame.py — Full AV1 Frame Encoder

Assembles a complete AV1 bitstream from image pixels and writes to an
IVF container file decodable by ffmpeg/dav1d.

Currently supports:
  - Monochrome 8-bit, 64x64 superblock
  - DC intra prediction with skip=1 (zero residual, flat output)
  - Single tile, single frame (still picture)
  - Reduced still picture header (minimal OBU overhead)

Usage::

    from golden.encode_frame import encode_ivf
    encode_ivf("output.ivf", 16, 16, qindex=100)
"""

from golden.bitstream import (
    make_obu, build_sequence_header, build_frame_obu,
    OBU_TEMPORAL_DELIMITER, OBU_SEQUENCE_HEADER, OBU_FRAME,
)
from golden.ivf import write_ivf_file
from golden.av1_tile import encode_flat_tile, encode_real_tile
from golden.av1_dct4x4 import av1_forward_dct4x4, av1_inverse_dct4x4
from golden.quantize import quantize_block_recip
from golden.inverse_quant import dequantize_block
from golden.predictor import predict_block as dc_predict_block, compute_residual, reconstruct_block
from golden.directional_pred import (
    predict_block as dir_predict_block, DC_PRED,
    compute_residual as dir_compute_residual,
    reconstruct_block as dir_reconstruct_block,
)
from golden.mode_decision import choose_best_mode


def encode_frame_obus(width, height, qindex=100):
    """Build the concatenated OBUs for a single AV1 frame.

    Returns the byte sequence: TD OBU + Sequence Header OBU + Frame OBU.

    Args:
        width:  frame width in pixels (multiple of 4, max 64)
        height: frame height in pixels (multiple of 4, max 64)
        qindex: quantization index (0-255)

    Returns:
        bytes: concatenated OBUs for one frame
    """
    assert width > 0 and width <= 64, f"width must be 1-64, got {width}"
    assert height > 0 and height <= 64, f"height must be 1-64, got {height}"
    assert width % 4 == 0, f"width must be multiple of 4, got {width}"
    assert height % 4 == 0, f"height must be multiple of 4, got {height}"

    # 1. Encode tile data (entropy-coded partition tree + block modes)
    tile_data = encode_flat_tile(width, height, qindex)

    # 2. Build OBUs
    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b'')
    sh_payload = build_sequence_header(width, height)
    sh_obu = make_obu(OBU_SEQUENCE_HEADER, sh_payload)
    frame_payload = build_frame_obu(width, height, qindex, tile_data)
    frame_obu = make_obu(OBU_FRAME, frame_payload)

    return td_obu + sh_obu + frame_obu


def encode_ivf(filename, width, height, qindex=100):
    """Encode a single frame and write to an IVF file.

    The output file contains a flat gray image (all pixels = 128)
    encoded with DC intra prediction and skip=1 (zero residual).

    Args:
        filename: output file path (.ivf)
        width:    frame width in pixels (multiple of 4, max 64)
        height:   frame height in pixels (multiple of 4, max 64)
        qindex:   quantization index (0-255)
    """
    frame_data = encode_frame_obus(width, height, qindex)
    write_ivf_file(filename, width, height, [frame_data])


def _pixels_to_image(pixels, width, height):
    """Convert flat pixel bytes/list to 2D image grid."""
    image = []
    for r in range(height):
        row = []
        for c in range(width):
            row.append(pixels[r * width + c])
        image.append(row)
    return image


def encode_real_frame_obus(width, height, qindex, pixels, use_mode_decision=True):
    """Build OBUs for a frame with real image data.

    Runs the full encode pipeline: predict -> DCT -> quant -> recon feedback,
    then encodes the quantized coefficients into the AV1 bitstream.

    Args:
        width:  frame width in pixels (multiple of 4, max 64)
        height: frame height in pixels (multiple of 4, max 64)
        qindex: quantization index (0-255)
        pixels: flat sequence of width*height grayscale pixel values (0-255)
        use_mode_decision: if True, try all 9 intra modes per block (SAD-based)

    Returns:
        bytes: concatenated OBUs for one frame
    """
    assert len(pixels) == width * height
    image = _pixels_to_image(pixels, width, height)

    blocks_w = width // 4
    blocks_h = height // 4

    # Reconstructed pixel buffer for feedback (initialized to 128)
    recon = [[128] * width for _ in range(height)]

    # Encode all blocks in raster order with feedback
    block_coeffs = {}
    block_modes = {}
    for br in range(blocks_h):
        for bc in range(blocks_w):
            # Extract original 4x4 block
            orig = []
            for r in range(4):
                row = []
                for c in range(4):
                    row.append(image[br * 4 + r][bc * 4 + c])
                orig.append(row)

            # Get neighbor pixels from reconstructed buffer
            has_above = br > 0
            has_left = bc > 0
            if has_above:
                above = [recon[br * 4 - 1][bc * 4 + c] for c in range(4)]
            else:
                above = None
            if has_left:
                left = [recon[br * 4 + r][bc * 4 - 1] for r in range(4)]
            else:
                left = None

            # Above-left corner pixel
            above_left = None
            if has_above and has_left:
                above_left = recon[br * 4 - 1][bc * 4 - 1]
            elif has_above:
                above_left = above[0] if above else 128
            elif has_left:
                above_left = left[0] if left else 128

            # Above-right extension: pixels from block to the right of above
            has_above_right = has_above and (bc + 1) < blocks_w
            above_right = None
            if has_above_right:
                above_right = [recon[br * 4 - 1][(bc + 1) * 4 + c]
                               for c in range(4)]

            # Below-left extension: pixels from block below left
            has_below_left = has_left and (br + 1) < blocks_h
            below_left = None
            if has_below_left:
                # These come from already-reconstructed blocks
                # Only available if the block below-left was already encoded
                # In raster scan, below-left is NOT yet encoded, so not available
                has_below_left = False

            # Mode decision
            if use_mode_decision:
                best_mode, pred, _ = choose_best_mode(
                    orig, above, left, above_left,
                    has_above, has_left,
                    has_above_right, has_below_left,
                    above_right, below_left
                )
            else:
                best_mode = DC_PRED
                pred = dc_predict_block(above, left)

            # Residual -> DCT -> quantize
            residual = dir_compute_residual(orig, pred)
            dct_coeffs = av1_forward_dct4x4(residual)
            qcoeffs = quantize_block_recip(dct_coeffs, qindex)

            # Store coefficients and mode for tile encoder
            mi_r, mi_c = br, bc
            flat_qcoeffs = [qcoeffs[r][c] for r in range(4) for c in range(4)]
            block_coeffs[(mi_r, mi_c)] = flat_qcoeffs
            block_modes[(mi_r, mi_c)] = best_mode

            # Local decode for feedback (must use SAME prediction as encoder)
            recon_coeffs = dequantize_block(qcoeffs, qindex)
            decoded_residual = av1_inverse_dct4x4(recon_coeffs)
            recon_block = dir_reconstruct_block(pred, decoded_residual)

            # Store in reconstruction buffer
            for r in range(4):
                for c in range(4):
                    recon[br * 4 + r][bc * 4 + c] = recon_block[r][c]

    # Encode tile data with real coefficients and modes
    tile_data = encode_real_tile(width, height, qindex, block_coeffs, block_modes)

    # Build OBUs
    td_obu = make_obu(OBU_TEMPORAL_DELIMITER, b'')
    sh_payload = build_sequence_header(width, height)
    sh_obu = make_obu(OBU_SEQUENCE_HEADER, sh_payload)
    frame_payload = build_frame_obu(width, height, qindex, tile_data)
    frame_obu = make_obu(OBU_FRAME, frame_payload)

    return td_obu + sh_obu + frame_obu


def encode_real_ivf(filename, width, height, qindex, pixels):
    """Encode real image data and write to an IVF file.

    Args:
        filename: output file path (.ivf)
        width:    frame width in pixels (multiple of 4, max 64)
        height:   frame height in pixels (multiple of 4, max 64)
        qindex:   quantization index (0-255)
        pixels:   flat sequence of width*height grayscale pixel values (0-255)
    """
    frame_data = encode_real_frame_obus(width, height, qindex, pixels)
    write_ivf_file(filename, width, height, [frame_data])


# ── Self-tests ──────────────────────────────────────────────────────

if __name__ == "__main__":
    import os
    import tempfile
    import subprocess
    import sys

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. Basic OBU assembly ──
    print("1. Basic OBU assembly")
    data = encode_frame_obus(16, 16, 100)
    check(len(data) > 0, "frame data not empty")
    check(data[:2] == b'\x12\x00', f"starts with TD OBU: {data[:2].hex()}")
    check(len(data) < 200, f"reasonable size: {len(data)} bytes")
    print(f"  16x16 frame: {len(data)} bytes")

    # ── 2. Different sizes ──
    print("2. Different frame sizes")
    for w, h in [(4, 4), (8, 8), (16, 16), (32, 32), (64, 64)]:
        data = encode_frame_obus(w, h, 100)
        check(len(data) > 0, f"{w}x{h} not empty")
        print(f"  {w}x{h}: {len(data)} bytes")

    # ── 3. Different qindex values ──
    print("3. Different qindex values")
    for qi in [0, 50, 100, 200, 255]:
        data = encode_frame_obus(16, 16, qi)
        check(len(data) > 0, f"qindex={qi} not empty")

    # ── 4. IVF file creation ──
    print("4. IVF file creation")
    with tempfile.NamedTemporaryFile(suffix='.ivf', delete=False) as tmp:
        tmpname = tmp.name
    try:
        encode_ivf(tmpname, 16, 16, 100)
        size = os.path.getsize(tmpname)
        check(size > 44, f"IVF file has content: {size} bytes")
        print(f"  IVF file: {size} bytes")

        # Read back and verify structure
        from golden.ivf import read_ivf_header, read_ivf_frame
        with open(tmpname, 'rb') as f:
            hdr = read_ivf_header(f)
            check(hdr['codec'] == 'AV01', f"codec: {hdr['codec']}")
            check(hdr['width'] == 16, f"width: {hdr['width']}")
            check(hdr['height'] == 16, f"height: {hdr['height']}")
            check(hdr['num_frames'] == 1, f"num_frames: {hdr['num_frames']}")

            frame, ts = read_ivf_frame(f)
            check(frame[:2] == b'\x12\x00', "frame starts with TD OBU")
            check(ts == 0, f"timestamp: {ts}")
    finally:
        os.unlink(tmpname)

    # ── 5. OBU structure verification ──
    print("5. OBU structure verification")
    data = encode_frame_obus(16, 16, 100)
    from golden.bitstream import decode_leb128

    # Parse OBU chain
    pos = 0
    obu_list = []
    while pos < len(data):
        hdr_byte = data[pos]
        obu_type = (hdr_byte >> 3) & 0xF
        has_size = (hdr_byte >> 1) & 1
        pos += 1
        if has_size:
            size, nbytes = decode_leb128(data[pos:])
            pos += nbytes
            pos += size
        obu_list.append(obu_type)

    check(obu_list == [2, 1, 6], f"OBU types: {obu_list} (expected [TD=2, SH=1, Frame=6])")

    # ── 6. Decode with ffmpeg (if available) ──
    print("6. ffmpeg decode test")
    ffmpeg_path = None
    # Try WSL ffmpeg
    try:
        result = subprocess.run(
            ['wsl', 'bash', '-lc', 'which ffmpeg'],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            ffmpeg_path = 'wsl'
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    if ffmpeg_path is None:
        # Try native ffmpeg
        try:
            result = subprocess.run(
                ['ffmpeg', '-version'],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                ffmpeg_path = 'native'
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    if ffmpeg_path is not None:
        with tempfile.NamedTemporaryFile(suffix='.ivf', delete=False) as tmp:
            ivf_path = tmp.name
        with tempfile.NamedTemporaryFile(suffix='.raw', delete=False) as tmp:
            raw_path = tmp.name

        try:
            encode_ivf(ivf_path, 16, 16, 100)

            if ffmpeg_path == 'wsl':
                # Convert Windows paths to WSL paths
                wsl_ivf = subprocess.run(
                    ['wsl', 'wslpath', '-u', ivf_path],
                    capture_output=True, text=True
                ).stdout.strip()
                wsl_raw = subprocess.run(
                    ['wsl', 'wslpath', '-u', raw_path],
                    capture_output=True, text=True
                ).stdout.strip()
                cmd = ['wsl', 'bash', '-lc',
                       f'ffmpeg -y -i "{wsl_ivf}" -f rawvideo -pix_fmt gray "{wsl_raw}" 2>&1']
            else:
                cmd = ['ffmpeg', '-y', '-i', ivf_path,
                       '-f', 'rawvideo', '-pix_fmt', 'gray', raw_path]

            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            decode_ok = (result.returncode == 0)

            if decode_ok:
                print(f"  ffmpeg decode: SUCCESS")
                # Check decoded pixels
                raw_size = os.path.getsize(raw_path)
                expected_size = 16 * 16  # 256 bytes for 16x16 gray
                check(raw_size == expected_size,
                      f"decoded size: {raw_size} (expected {expected_size})")

                if raw_size == expected_size:
                    with open(raw_path, 'rb') as f:
                        pixels = f.read()
                    # All pixels should be 128 (DC prediction with no neighbors)
                    all_128 = all(p == 128 for p in pixels)
                    check(all_128,
                          f"all pixels=128: first 16 = {list(pixels[:16])}")
                    if all_128:
                        print("  Decoded pixels: all 128 (correct)")
            else:
                print(f"  ffmpeg decode: FAILED")
                print(f"  stderr: {result.stdout if ffmpeg_path == 'wsl' else result.stderr}")
                check(False, "ffmpeg decode failed")

        finally:
            if os.path.exists(ivf_path):
                os.unlink(ivf_path)
            if os.path.exists(raw_path):
                os.unlink(raw_path)
    else:
        print("  ffmpeg not available, skipping decode test")

    # ── 7. Hex dump of complete bitstream ──
    print("7. Bitstream hex dump (16x16, qindex=100)")
    data = encode_frame_obus(16, 16, 100)
    for i in range(0, len(data), 16):
        chunk = data[i:i+16]
        hex_str = ' '.join(f'{b:02x}' for b in chunk)
        print(f"  {i:04x}: {hex_str}")

    # ── Summary ──
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
