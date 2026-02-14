"""
golden/av1_dct4x4.py — AV1-Spec 4x4 Forward and Inverse DCT

This implements the 4x4 DCT/IDCT using AV1's cosine constants and shift
schedule, matching libaom/dav1d's implementation.

AV1 uses higher-precision cosine constants than HEVC:
  cos_bit = 13  (for TX_4X4)
  cospi[32] = round(cos(π/4) * 2^13) = 5793
  cospi[16] = round(cos(π/8) * 2^13) = 7568
  cospi[48] = round(cos(3π/8) * 2^13) = 3135

Forward shifts for TX_4X4 (8-bit input):
  fwd_shift[0] = 2  (applied to input before row transform)
  fwd_shift[1] = 0  (between row and column)
  fwd_shift[2] = 0  (after column)

Inverse shifts for TX_4X4 (8-bit):
  inv_shift[0] = 0  (after column inverse)
  inv_shift[1] = 4  (after row inverse, before adding to prediction)
"""

# AV1 cosine constants at cos_bit = 13
COS_BIT = 13
COSPI_32 = 5793    # round(cos(π/4) * 2^13) = round(0.7071 * 8192)
COSPI_16 = 7568    # round(cos(π/8) * 2^13) = round(0.9239 * 8192)
COSPI_48 = 3135    # round(cos(3π/8) * 2^13) = round(0.3827 * 8192)

# Forward transform shifts for TX_4X4, 8-bit
FWD_SHIFT_0 = 2    # Pre-shift (left shift input by 2)
FWD_SHIFT_1 = 0    # Between row and column
FWD_SHIFT_2 = 0    # After column

# Inverse transform shifts for TX_4X4, 8-bit
INV_SHIFT_0 = 0    # After column inverse
INV_SHIFT_1 = 4    # After row inverse (before adding to prediction)


def _round_shift(val, shift):
    """Arithmetic right shift with rounding (toward +inf)."""
    if shift <= 0:
        return val << (-shift)
    return (val + (1 << (shift - 1))) >> shift


def _cospi_mul(a, b):
    """Multiply by cospi constant with rounding: (a * b + rounding) >> COS_BIT."""
    rounding = 1 << (COS_BIT - 1)
    return (a * b + rounding) >> COS_BIT


def av1_dct4_1d(x):
    """AV1 4-point forward DCT (one dimension).

    Input: 4 values
    Output: 4 DCT coefficients

    Uses the standard butterfly decomposition with AV1 cosine precision.
    """
    assert len(x) == 4

    # Butterfly additions
    s0 = x[0] + x[3]
    s1 = x[1] + x[2]
    s2 = x[0] - x[3]
    s3 = x[1] - x[2]

    # Cosine multiplications
    y0 = _cospi_mul(COSPI_32, s0 + s1)
    y2 = _cospi_mul(COSPI_32, s0 - s1)
    y1 = _cospi_mul(COSPI_16, s2) + _cospi_mul(COSPI_48, s3)
    y3 = _cospi_mul(COSPI_48, s2) - _cospi_mul(COSPI_16, s3)

    return [y0, y1, y2, y3]


def av1_idct4_1d(y):
    """AV1 4-point inverse DCT (one dimension).

    Input: 4 DCT coefficients
    Output: 4 spatial values

    Mirrors the forward transform with transposed butterfly.
    """
    assert len(y) == 4

    # Even part
    e0 = _cospi_mul(COSPI_32, y[0] + y[2])
    e1 = _cospi_mul(COSPI_32, y[0] - y[2])

    # Odd part
    o0 = _cospi_mul(COSPI_16, y[1]) + _cospi_mul(COSPI_48, y[3])
    o1 = _cospi_mul(COSPI_48, y[1]) - _cospi_mul(COSPI_16, y[3])

    # Combine
    x0 = e0 + o0
    x1 = e1 + o1
    x2 = e1 - o1
    x3 = e0 - o0

    return [x0, x1, x2, x3]


def av1_forward_dct4x4(block):
    """AV1 4x4 forward DCT.

    Args:
        block: 4x4 list of signed integers (residual values, typically -255..255)

    Returns:
        4x4 list of signed integer DCT coefficients (AV1-scaled)
    """
    assert len(block) == 4 and all(len(r) == 4 for r in block)

    # Pre-shift input (fwd_shift[0] = 2: left shift by 2)
    shifted = [[block[r][c] << FWD_SHIFT_0 for c in range(4)] for r in range(4)]

    # Row transform
    intermediate = []
    for r in range(4):
        row = [shifted[r][c] for c in range(4)]
        transformed = av1_dct4_1d(row)
        # Apply fwd_shift[1] = 0 (no shift)
        intermediate.append(transformed)

    # Column transform
    output = [[0]*4 for _ in range(4)]
    for c in range(4):
        col = [intermediate[r][c] for r in range(4)]
        transformed = av1_dct4_1d(col)
        # Apply fwd_shift[2] = 0 (no shift)
        for r in range(4):
            output[r][c] = transformed[r]

    return output


def av1_inverse_dct4x4(coeffs):
    """AV1 4x4 inverse DCT.

    Args:
        coeffs: 4x4 list of signed integer coefficients (dequantized)

    Returns:
        4x4 list of signed integer residual values
    """
    assert len(coeffs) == 4 and all(len(r) == 4 for r in coeffs)

    # Column inverse transform
    intermediate = [[0]*4 for _ in range(4)]
    for c in range(4):
        col = [coeffs[r][c] for r in range(4)]
        transformed = av1_idct4_1d(col)
        # Apply inv_shift[0] = 0 (no shift)
        for r in range(4):
            intermediate[r][c] = transformed[r]

    # Row inverse transform
    output = [[0]*4 for _ in range(4)]
    for r in range(4):
        row = [intermediate[r][c] for c in range(4)]
        transformed = av1_idct4_1d(row)
        # Apply inv_shift[1] = 4 (right shift by 4)
        for c in range(4):
            output[r][c] = _round_shift(transformed[c], INV_SHIFT_1)

    return output


# ── Self-tests ──────────────────────────────────────────────────────

if __name__ == "__main__":
    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # 1. All zeros
    print("1. All zeros")
    block = [[0]*4 for _ in range(4)]
    result = av1_forward_dct4x4(block)
    check(all(result[r][c] == 0 for r in range(4) for c in range(4)),
          "all-zero → all-zero")

    # 2. All ones (DC only)
    print("2. All ones (DC only)")
    block = [[1]*4 for _ in range(4)]
    result = av1_forward_dct4x4(block)
    check(result[0][0] != 0, f"DC = {result[0][0]}")
    check(all(result[r][c] == 0 for r in range(4) for c in range(4)
              if (r, c) != (0, 0)),
          "AC = 0 for uniform input")
    print(f"  DC for all-1: {result[0][0]}")

    # 3. Roundtrip: forward → inverse should approximately recover input
    print("3. Forward/Inverse roundtrip (no quantization)")
    block = [[12]*4 for _ in range(4)]
    fwd = av1_forward_dct4x4(block)
    inv = av1_inverse_dct4x4(fwd)
    max_err = max(abs(block[r][c] - inv[r][c]) for r in range(4) for c in range(4))
    print(f"  Input: all-12, DC fwd={fwd[0][0]}, roundtrip={inv[0][0]}, max_err={max_err}")
    check(max_err <= 1, f"roundtrip max_err={max_err}")

    # 4. Scale comparison with HEVC
    print("4. Scale comparison with HEVC DCT")
    from golden.dct4x4 import forward_dct4x4 as hevc_forward

    for val in [1, 5, 12, 50, 127]:
        block = [[val]*4 for _ in range(4)]
        av1_dc = av1_forward_dct4x4(block)[0][0]
        hevc_dc = hevc_forward(block)[0][0]
        ratio = hevc_dc / av1_dc if av1_dc != 0 else 'N/A'
        print(f"  val={val:3d}: AV1_DC={av1_dc:6d}, HEVC_DC={hevc_dc:6d}, ratio={ratio:.2f}")

    # 5. Quantize and decode roundtrip
    print("5. Quantize + inverse roundtrip")
    from golden.quantize import quantize_block_recip
    from golden.inverse_quant import dequantize_block

    for val in [1, 5, 12, 50, 127]:
        block = [[val]*4 for _ in range(4)]
        fwd = av1_forward_dct4x4(block)
        qc = quantize_block_recip(fwd, 100)
        dq = dequantize_block(qc, 100)
        inv = av1_inverse_dct4x4(dq)
        err = abs(val - inv[0][0])
        print(f"  val={val:3d}: DC_fwd={fwd[0][0]}, qcoeff={qc[0][0]}, "
              f"dequant={dq[0][0]}, decoded={inv[0][0]}, err={err}")

    # 6. Random block roundtrip
    print("6. Random block roundtrip")
    import random
    random.seed(42)
    for trial in range(5):
        block = [[random.randint(-50, 50) for _ in range(4)] for _ in range(4)]
        fwd = av1_forward_dct4x4(block)
        inv = av1_inverse_dct4x4(fwd)
        max_err = max(abs(block[r][c] - inv[r][c]) for r in range(4) for c in range(4))
        check(max_err <= 1, f"trial {trial} max_err={max_err}")
        if max_err > 0:
            print(f"  Trial {trial}: max_err={max_err}")

    # Summary
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
