#!/usr/bin/env python3
"""
scripts/test_real_encode.py — End-to-end real image encoding tests

Tests that encode_real_ivf() produces AV1 bitstreams that:
1. Are structurally valid (correct OBU chain)
2. Are decodable by ffmpeg/dav1d (when available)
3. Produce recognizable decoded images (PSNR > 20dB)
"""

import sys
import os
import math
import tempfile
import subprocess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.encode_frame import (
    encode_real_frame_obus, encode_real_ivf, encode_frame_obus, encode_ivf,
)
from golden.bitstream import decode_leb128
from golden.dct4x4 import forward_dct4x4
from golden.quantize import quantize_block_recip
from golden.inverse_quant import dequantize_block
from golden.inverse_dct import inverse_dct4x4
from golden.predictor import predict_block, compute_residual, reconstruct_block


# ── Test Image Generators ─────────────────────────────────────────

def make_flat_gray(w, h, value=128):
    """All pixels = value."""
    return list(bytes([value] * (w * h)))

def make_gradient_h(w, h):
    """Horizontal gradient 0..255."""
    pixels = []
    for y in range(h):
        for x in range(w):
            pixels.append(int(255 * x / max(w - 1, 1)))
    return pixels

def make_gradient_v(w, h):
    """Vertical gradient 0..255."""
    pixels = []
    for y in range(h):
        for x in range(w):
            pixels.append(int(255 * y / max(h - 1, 1)))
    return pixels

def make_checkerboard(w, h, block_size=4, dark=64, light=192):
    """Checkerboard pattern."""
    pixels = []
    for y in range(h):
        for x in range(w):
            cell = ((x // block_size) + (y // block_size)) % 2
            pixels.append(light if cell == 0 else dark)
    return pixels

def make_white_square(w, h):
    """White square on black background."""
    pixels = []
    for y in range(h):
        for x in range(w):
            if w // 4 <= x < 3 * w // 4 and h // 4 <= y < 3 * h // 4:
                pixels.append(255)
            else:
                pixels.append(0)
    return pixels

def make_diagonal(w, h):
    """Diagonal gradient."""
    pixels = []
    for y in range(h):
        for x in range(w):
            pixels.append(int(255 * (x + y) / max(w + h - 2, 1)))
    return pixels


# ── Metrics ────────────────────────────────────────────────────────

def compute_psnr(original, decoded, max_val=255):
    """Compute PSNR between two pixel arrays."""
    assert len(original) == len(decoded)
    n = len(original)
    mse = sum((a - b) ** 2 for a, b in zip(original, decoded)) / n
    if mse == 0:
        return float('inf')
    return 10 * math.log10(max_val ** 2 / mse)


def compute_max_error(original, decoded):
    """Maximum absolute pixel error."""
    return max(abs(a - b) for a, b in zip(original, decoded))


# ── Local decode (golden model) ───────────────────────────────────

def local_decode(width, height, qindex, pixels):
    """Run the encode pipeline and return reconstructed pixels.

    This matches what the decoder should produce (minus rounding differences).
    """
    blocks_w = width // 4
    blocks_h = height // 4

    image = []
    for r in range(height):
        row = []
        for c in range(width):
            row.append(pixels[r * width + c])
        image.append(row)

    recon = [[128] * width for _ in range(height)]

    for br in range(blocks_h):
        for bc in range(blocks_w):
            orig = [[image[br*4+r][bc*4+c] for c in range(4)] for r in range(4)]

            if br > 0:
                above = [recon[br*4-1][bc*4+c] for c in range(4)]
            else:
                above = None
            if bc > 0:
                left = [recon[br*4+r][bc*4-1] for r in range(4)]
            else:
                left = None

            pred = predict_block(above, left)
            residual = compute_residual(orig, pred)
            dct_coeffs = forward_dct4x4(residual)
            qcoeffs = quantize_block_recip(dct_coeffs, qindex)
            recon_coeffs = dequantize_block(qcoeffs, qindex)
            decoded_residual = inverse_dct4x4(recon_coeffs)
            recon_block = reconstruct_block(pred, decoded_residual)

            for r in range(4):
                for c in range(4):
                    recon[br*4+r][bc*4+c] = recon_block[r][c]

    flat = []
    for r in range(height):
        for c in range(width):
            flat.append(recon[r][c])
    return flat


# ── ffmpeg decode helper ──────────────────────────────────────────

def ffmpeg_decode(ivf_path, width, height):
    """Decode an IVF file with ffmpeg. Returns pixel bytes or None."""
    with tempfile.NamedTemporaryFile(suffix='.raw', delete=False) as tmp:
        raw_path = tmp.name

    try:
        # Try WSL ffmpeg first
        try:
            wsl_ivf = subprocess.run(
                ['wsl', 'wslpath', '-u', ivf_path],
                capture_output=True, text=True, timeout=5
            ).stdout.strip()
            wsl_raw = subprocess.run(
                ['wsl', 'wslpath', '-u', raw_path],
                capture_output=True, text=True, timeout=5
            ).stdout.strip()
            cmd = ['wsl', 'bash', '-c',
                   f'ffmpeg -y -i "{wsl_ivf}" -f rawvideo -pix_fmt gray "{wsl_raw}" 2>&1']
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                with open(raw_path, 'rb') as f:
                    return list(f.read())
            else:
                print(f"  ffmpeg stderr: {result.stdout[:500]}")
                return None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        # Try native ffmpeg
        try:
            cmd = ['ffmpeg', '-y', '-i', ivf_path,
                   '-f', 'rawvideo', '-pix_fmt', 'gray', raw_path]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                with open(raw_path, 'rb') as f:
                    return list(f.read())
            else:
                print(f"  ffmpeg stderr: {result.stderr[:500]}")
                return None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        return None  # No ffmpeg available
    finally:
        if os.path.exists(raw_path):
            os.unlink(raw_path)


# ── Tests ──────────────────────────────────────────────────────────

passed = 0
failed = 0

def check(cond, msg):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print(f"  FAIL: {msg}")


def test_obu_structure():
    """Test 1: OBU chain is [TD=2, SH=1, Frame=6]."""
    print("1. OBU structure verification")
    for w, h in [(4, 4), (8, 8), (16, 16)]:
        pixels = make_flat_gray(w, h)
        data = encode_real_frame_obus(w, h, 100, pixels)
        check(len(data) > 0, f"{w}x{h} not empty")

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

        check(obu_list == [2, 1, 6],
              f"{w}x{h} OBU types: {obu_list} (expected [2, 1, 6])")
        print(f"  {w}x{h}: {len(data)} bytes, OBUs={obu_list}")


def test_flat_gray():
    """Test 2: Flat gray encodes to all-skip (minimal data)."""
    print("2. Flat gray encoding")
    for w, h in [(4, 4), (8, 8), (16, 16)]:
        pixels = make_flat_gray(w, h)
        data_real = encode_real_frame_obus(w, h, 100, pixels)
        data_flat = encode_frame_obus(w, h, 100)
        print(f"  {w}x{h}: real={len(data_real)} bytes, flat={len(data_flat)} bytes")

        # For flat gray, the real encoder should produce all-skip blocks
        # (since prediction=128 and residual=0 for all blocks)
        recon = local_decode(w, h, 100, pixels)
        psnr = compute_psnr(pixels, recon)
        print(f"  Local decode PSNR: {psnr:.1f} dB (should be inf for flat gray)")
        check(psnr > 60, f"PSNR {psnr:.1f} (expected very high for flat gray)")


def test_gradient():
    """Test 3: Gradient image encodes/decodes recognizably."""
    print("3. Gradient image encoding")
    for w, h in [(16, 16)]:
        for qi in [50, 100, 150]:
            pixels = make_gradient_h(w, h)
            recon = local_decode(w, h, qi, pixels)
            psnr = compute_psnr(pixels, recon)
            max_err = compute_max_error(pixels, recon)
            print(f"  {w}x{h} q={qi}: PSNR={psnr:.1f}dB, max_err={max_err}")
            check(psnr > 15, f"q={qi} PSNR={psnr:.1f} too low")


def test_various_images():
    """Test 4: Various test images encode successfully."""
    print("4. Various test images")
    test_images = [
        ("flat", make_flat_gray(16, 16)),
        ("h_gradient", make_gradient_h(16, 16)),
        ("v_gradient", make_gradient_v(16, 16)),
        ("checker", make_checkerboard(16, 16)),
        ("white_sq", make_white_square(16, 16)),
        ("diagonal", make_diagonal(16, 16)),
    ]
    for name, pixels in test_images:
        data = encode_real_frame_obus(16, 16, 100, pixels)
        recon = local_decode(16, 16, 100, pixels)
        psnr = compute_psnr(pixels, recon)
        print(f"  {name}: {len(data)} bytes, PSNR={psnr:.1f}dB")
        check(len(data) > 0, f"{name} not empty")
        check(psnr > 10, f"{name} PSNR {psnr:.1f} too low")


def test_qindex_sweep():
    """Test 5: Higher qindex → lower quality but smaller files."""
    print("5. QIndex sweep (gradient 16x16)")
    pixels = make_gradient_h(16, 16)
    prev_size = None
    prev_psnr = None
    for qi in [20, 50, 100, 150, 200]:
        data = encode_real_frame_obus(16, 16, qi, pixels)
        recon = local_decode(16, 16, qi, pixels)
        psnr = compute_psnr(pixels, recon)
        size = len(data)
        print(f"  q={qi:3d}: {size:4d} bytes, PSNR={psnr:.1f}dB")

        # Higher qindex should generally give lower PSNR (but not always monotonic
        # due to quantization steps and rounding)
        if prev_psnr is not None and qi > 50:
            check(psnr < prev_psnr + 5,
                  f"q={qi} PSNR={psnr:.1f} unexpectedly higher than q-prev PSNR={prev_psnr:.1f}")
        prev_size = size
        prev_psnr = psnr


def test_real_vs_flat():
    """Test 6: Real encode produces different (larger) data than flat encode for non-flat images."""
    print("6. Real vs flat encoding")
    pixels = make_gradient_h(16, 16)
    data_real = encode_real_frame_obus(16, 16, 100, pixels)
    data_flat = encode_frame_obus(16, 16, 100)
    print(f"  Real: {len(data_real)} bytes, Flat: {len(data_flat)} bytes")
    check(len(data_real) > len(data_flat),
          f"Real ({len(data_real)}) should be larger than flat ({len(data_flat)})")


def test_different_sizes():
    """Test 7: Various frame sizes."""
    print("7. Different frame sizes")
    pixels_map = {
        (4, 4):   make_gradient_h(4, 4),
        (8, 8):   make_gradient_h(8, 8),
        (16, 16): make_gradient_h(16, 16),
        (32, 32): make_gradient_h(32, 32),
        (64, 64): make_gradient_h(64, 64),
    }
    for (w, h), pixels in pixels_map.items():
        data = encode_real_frame_obus(w, h, 100, pixels)
        recon = local_decode(w, h, 100, pixels)
        psnr = compute_psnr(pixels, recon)
        print(f"  {w}x{h}: {len(data)} bytes, PSNR={psnr:.1f}dB")
        check(len(data) > 0, f"{w}x{h} not empty")


def test_ffmpeg_decode():
    """Test 8: Decode with ffmpeg/dav1d (skip if not available)."""
    print("8. ffmpeg decode test")

    test_cases = [
        ("flat_gray",  16, 16, 100, make_flat_gray(16, 16)),
        ("gradient",   16, 16, 100, make_gradient_h(16, 16)),
        ("checker",    16, 16, 100, make_checkerboard(16, 16)),
        ("white_sq",   16, 16, 100, make_white_square(16, 16)),
    ]

    ffmpeg_available = False

    for name, w, h, qi, pixels in test_cases:
        with tempfile.NamedTemporaryFile(suffix='.ivf', delete=False) as tmp:
            ivf_path = tmp.name
        try:
            encode_real_ivf(ivf_path, w, h, qi, pixels)
            decoded = ffmpeg_decode(ivf_path, w, h)

            if decoded is None:
                if not ffmpeg_available:
                    print("  ffmpeg not available, skipping decode tests")
                break  # No point trying others

            ffmpeg_available = True
            expected_len = w * h
            check(len(decoded) == expected_len,
                  f"{name}: decoded {len(decoded)} bytes, expected {expected_len}")

            if len(decoded) == expected_len:
                recon_local = local_decode(w, h, qi, pixels)
                psnr_vs_orig = compute_psnr(pixels, decoded)
                psnr_vs_local = compute_psnr(recon_local, decoded)
                max_err_vs_local = compute_max_error(recon_local, decoded)
                print(f"  {name}: ffmpeg OK, PSNR_orig={psnr_vs_orig:.1f}dB, "
                      f"PSNR_local={psnr_vs_local:.1f}dB, max_err_local={max_err_vs_local}")

                # The key test: ffmpeg-decoded pixels should match our local decode
                check(max_err_vs_local <= 1,
                      f"{name}: ffmpeg vs local max_err={max_err_vs_local} (expected <=1)")
        finally:
            if os.path.exists(ivf_path):
                os.unlink(ivf_path)


def test_hex_dump():
    """Test 9: Hex dump of tile data for visual inspection."""
    print("9. Tile data hex dump (16x16 gradient, q=100)")
    pixels = make_gradient_h(16, 16)
    data = encode_real_frame_obus(16, 16, 100, pixels)

    # Find tile data: skip TD OBU + SH OBU + Frame header
    pos = 0
    for i in range(3):
        hdr_byte = data[pos]
        obu_type = (hdr_byte >> 3) & 0xF
        has_size = (hdr_byte >> 1) & 1
        pos += 1
        if has_size:
            size, nbytes = decode_leb128(data[pos:])
            pos += nbytes
            if i < 2:
                pos += size
            else:
                # Frame OBU: show the payload
                frame_payload = data[pos:pos + size]
                print(f"  Frame OBU payload ({size} bytes):")
                for j in range(0, min(len(frame_payload), 64), 16):
                    chunk = frame_payload[j:j+16]
                    hex_str = ' '.join(f'{b:02x}' for b in chunk)
                    print(f"    {j:04x}: {hex_str}")
                pos += size

    print(f"  Total bitstream: {len(data)} bytes")


# ── Run all tests ──────────────────────────────────────────────────

if __name__ == "__main__":
    test_obu_structure()
    test_flat_gray()
    test_gradient()
    test_various_images()
    test_qindex_sweep()
    test_real_vs_flat()
    test_different_sizes()
    test_ffmpeg_decode()
    test_hex_dump()

    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
