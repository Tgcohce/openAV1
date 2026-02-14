"""
AV1 4x4 Inverse DCT — Python Golden Model
===========================================

Bit-exact reference implementation of the 4x4 inverse Discrete Cosine
Transform.  This is the decoder-side counterpart to golden/dct4x4.py and
is used in the encoder's local reconstruction loop (predict → residual →
forward DCT → quantize → *inverse quantize → inverse DCT* → reconstruct).

The inverse uses the transposed transform matrix T^T:

    T^T = | 64   83   64   36 |
          | 64   36  -64  -83 |
          | 64  -36  -64   83 |
          | 64  -83   64  -36 |

The 2D inverse is applied in reverse order compared to forward:
    1. Column transform (undoes forward's second pass)
    2. Row transform    (undoes forward's first pass)

Shift values (derived from the forward DCT scaling):
    Forward total scale = T·T / 2^(1+8) = 16384 / 512 = 32
    Inverse needs 16384 * 32 / 2^shift_total = 1  →  shift_total = 19
    Split: shift_inv_col = 7  (first pass, columns)
           shift_inv_row = 12 (second pass, rows)

    These match the HEVC convention:
        shift1 = 7
        shift2 = 20 - bitDepth = 20 - 8 = 12
"""

from golden.dct4x4 import SQRT2, COSPI_1_8, COSPI_3_8, round_shift

# Inverse normalization shifts
SHIFT_INV_COL = 7    # Applied after column inverse transform (first pass)
SHIFT_INV_ROW = 12   # Applied after row inverse transform (second pass)


def idct4_1d(y: list[int]) -> list[int]:
    """Compute one 4-point 1D inverse DCT using the transposed butterfly.

    This applies T^T to the input vector y, producing spatial-domain
    samples x.  No rounding or shifting is done here.

    Butterfly structure:

        Even part (from y[0] and y[2]):
            e0 = 64*y[0] + 64*y[2]
            e1 = 64*y[0] - 64*y[2]

        Odd part (from y[1] and y[3]):
            o0 = 83*y[1] + 36*y[3]
            o1 = 36*y[1] - 83*y[3]

        Combine:
            x[0] = e0 + o0
            x[1] = e1 + o1
            x[2] = e1 - o1
            x[3] = e0 - o0

    Args:
        y: List of exactly 4 signed integers (DCT coefficients).

    Returns:
        List of exactly 4 signed integers (spatial samples, before shift).
    """
    assert len(y) == 4, f"Expected 4 inputs, got {len(y)}"

    # Even part
    e0 = SQRT2 * y[0] + SQRT2 * y[2]       # 64*y[0] + 64*y[2]
    e1 = SQRT2 * y[0] - SQRT2 * y[2]       # 64*y[0] - 64*y[2]

    # Odd part
    o0 = COSPI_1_8 * y[1] + COSPI_3_8 * y[3]   # 83*y[1] + 36*y[3]
    o1 = COSPI_3_8 * y[1] - COSPI_1_8 * y[3]   # 36*y[1] - 83*y[3]

    # Butterfly combination
    x0 = e0 + o0
    x1 = e1 + o1
    x2 = e1 - o1
    x3 = e0 - o0

    return [x0, x1, x2, x3]


def inverse_dct4x4(block: list[list[int]]) -> list[list[int]]:
    """Compute the 2D inverse 4x4 DCT on a block of transform coefficients.

    The inverse is applied in reverse order compared to forward:
        Pass 1: Column inverse transforms (undoes forward's column pass)
        Pass 2: Row inverse transforms    (undoes forward's row pass)

    Args:
        block: 4x4 list of signed integer DCT coefficients.

    Returns:
        4x4 list of signed integer spatial-domain samples.
    """
    assert len(block) == 4, f"Expected 4 rows, got {len(block)}"
    for r in block:
        assert len(r) == 4, f"Expected 4 columns, got {len(r)}"

    # -------------------------------------------------------------------
    # Pass 1: Column inverse transforms
    # -------------------------------------------------------------------
    intermediate = [[0] * 4 for _ in range(4)]
    for c in range(4):
        col = [block[r][c] for r in range(4)]
        transformed = idct4_1d(col)
        rounded = [round_shift(v, SHIFT_INV_COL) for v in transformed]
        for r in range(4):
            intermediate[r][c] = rounded[r]

    # -------------------------------------------------------------------
    # Pass 2: Row inverse transforms
    # -------------------------------------------------------------------
    output = [[0] * 4 for _ in range(4)]
    for r in range(4):
        row = [intermediate[r][c] for c in range(4)]
        transformed = idct4_1d(row)
        rounded = [round_shift(v, SHIFT_INV_ROW) for v in transformed]
        for c in range(4):
            output[r][c] = rounded[c]

    return output


# ===========================================================================
# Self-tests
# ===========================================================================
if __name__ == "__main__":
    import random
    from golden.dct4x4 import forward_dct4x4, format_block

    print("=" * 70)
    print("AV1 4x4 Inverse DCT — Golden Model Verification")
    print("=" * 70)
    print(f"Shifts: SHIFT_INV_COL={SHIFT_INV_COL}, SHIFT_INV_ROW={SHIFT_INV_ROW}")
    print()

    # -------------------------------------------------------------------
    # Test 1: All zeros roundtrip
    # -------------------------------------------------------------------
    print("--- Test 1: All Zeros Roundtrip ---")
    block = [[0] * 4 for _ in range(4)]
    fwd = forward_dct4x4(block)
    inv = inverse_dct4x4(fwd)
    assert inv == block, f"FAIL:\n{format_block(inv, 'Got')}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 2: All ones roundtrip
    # -------------------------------------------------------------------
    print("--- Test 2: All Ones Roundtrip ---")
    block = [[1] * 4 for _ in range(4)]
    fwd = forward_dct4x4(block)
    inv = inverse_dct4x4(fwd)
    max_err = max(abs(inv[r][c] - block[r][c]) for r in range(4) for c in range(4))
    print(f"  Max error: {max_err}")
    assert max_err <= 1, f"FAIL: max error {max_err} > 1"
    print(f"  Input:  {block[0]}")
    print(f"  Output: {inv[0]}")
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 3: Single pixel in corner
    # -------------------------------------------------------------------
    print("--- Test 3: Single Pixel [0][0]=1 Roundtrip ---")
    block = [[0] * 4 for _ in range(4)]
    block[0][0] = 1
    fwd = forward_dct4x4(block)
    inv = inverse_dct4x4(fwd)
    max_err = max(abs(inv[r][c] - block[r][c]) for r in range(4) for c in range(4))
    print(f"  Max error: {max_err}")
    print(format_block(fwd, "DCT"))
    print(format_block(inv, "IDCT"))
    assert max_err <= 1, f"FAIL: max error {max_err} > 1"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 4: All 128s (typical DC level)
    # -------------------------------------------------------------------
    print("--- Test 4: All 128s Roundtrip ---")
    block = [[128] * 4 for _ in range(4)]
    fwd = forward_dct4x4(block)
    inv = inverse_dct4x4(fwd)
    max_err = max(abs(inv[r][c] - block[r][c]) for r in range(4) for c in range(4))
    print(f"  Max error: {max_err}")
    assert max_err <= 1, f"FAIL: max error {max_err} > 1"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 5: 1000 random blocks, check max error <= 1
    # -------------------------------------------------------------------
    print("--- Test 5: 1000 Random Blocks (range -255..+255) ---")
    random.seed(42)
    worst_err = 0
    exact_count = 0
    for t in range(1000):
        block = [[random.randint(-255, 255) for _ in range(4)] for _ in range(4)]
        fwd = forward_dct4x4(block)
        inv = inverse_dct4x4(fwd)
        max_err = max(abs(inv[r][c] - block[r][c]) for r in range(4) for c in range(4))
        worst_err = max(worst_err, max_err)
        if max_err == 0:
            exact_count += 1
        assert max_err <= 1, (
            f"FAIL at trial {t}: max error {max_err}\n"
            f"{format_block(block, 'Input')}\n"
            f"{format_block(inv, 'IDCT output')}"
        )
    print(f"  Worst error across 1000 blocks: {worst_err}")
    print(f"  Exact matches: {exact_count}/1000")
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 6: Edge cases — large values
    # -------------------------------------------------------------------
    print("--- Test 6: Edge Cases ---")
    edge_blocks = [
        [[255] * 4 for _ in range(4)],
        [[-255] * 4 for _ in range(4)],
        [[ 255, -255,  255, -255],
         [-255,  255, -255,  255],
         [ 255, -255,  255, -255],
         [-255,  255, -255,  255]],
    ]
    for i, block in enumerate(edge_blocks):
        fwd = forward_dct4x4(block)
        inv = inverse_dct4x4(fwd)
        max_err = max(abs(inv[r][c] - block[r][c]) for r in range(4) for c in range(4))
        print(f"  Block {i}: max error = {max_err}")
        assert max_err <= 1, f"FAIL at edge block {i}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 7: 1D roundtrip sanity
    # -------------------------------------------------------------------
    print("--- Test 7: 1D Transform Algebra ---")
    from golden.dct4x4 import dct4_1d
    # T × T^T is approximately 16384 × I but not exactly, because
    # 83^2 + 36^2 = 16370, not 16384.  The off-diagonal terms are
    # small but non-zero (e.g., ±7 for unit input).  The 2D shifts
    # compensate to give exact roundtrip.  Here we just verify the
    # 1D algebra is close.
    for x_in in [[1, 0, 0, 0], [0, 1, 0, 0], [1, 2, 3, 4], [100, -50, 25, -12]]:
        y = dct4_1d(x_in)
        x_back = idct4_1d(y)
        energy_in = sum(v * v for v in x_in)
        energy_back = sum(v * v for v in x_back)
        # Energy should scale by ~16384^2
        scale = energy_back / energy_in if energy_in > 0 else 0
        expected_scale = 16384 ** 2
        rel_err = abs(scale - expected_scale) / expected_scale
        assert rel_err < 0.002, (
            f"FAIL: energy scale {scale:.0f} vs expected {expected_scale}, "
            f"rel_err={rel_err:.6f}"
        )
    print("  PASS — 1D energy scaling within 0.2% of 16384^2")

    print()
    print("=" * 70)
    print("All inverse DCT tests passed.")
    print("=" * 70)
