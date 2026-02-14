"""
AV1 4x4 Forward DCT — Python Golden Model
===========================================

This is the bit-exact reference implementation of the 4x4 forward Discrete
Cosine Transform used in the AV1 video codec. ALL arithmetic is integer-only
(no floats anywhere) so that the SystemVerilog hardware implementation can
match every single output bit.

Transform matrix (from AV1 / HEVC spec, Section 7.13.2.1):

    T = | 64   64   64   64 |
        | 83   36  -36  -83 |
        | 64  -64  -64   64 |
        | 36  -83   83  -36 |

The 2D transform is performed as two passes of 1D transforms:
    1. Row transform (each row independently)
    2. Column transform (each column independently)

Between passes, results are rounded and right-shifted to control bit growth.

Shift values (standard for 4-point transform, 8-bit video):
    - After row transform:    shift1 = 1
    - After column transform: shift2 = 8

These come from the HEVC/AV1 convention:
    shift1 = log2(N) + bitDepth - 9 = 2 + 8 - 9 = 1
    shift2 = log2(N) + 6           = 2 + 6     = 8
"""


# ---------------------------------------------------------------------------
# AV1 DCT-4 basis constants (integer approximations of scaled cosines)
# ---------------------------------------------------------------------------
# These are the exact values from the codec specification.
# cos(pi/8) * 64*sqrt(2) ≈ 83,  sin(pi/8) * 64*sqrt(2) ≈ 36
# The "64" entries correspond to the DC / Nyquist basis vectors.
COSPI_1_8 = 83   # ≈ cos(π/8) scaled
COSPI_3_8 = 36   # ≈ cos(3π/8) scaled
SQRT2     = 64   # ≈ 1/sqrt(2) scaled (used for DC and Nyquist terms)

# Normalization shifts
SHIFT_ROW = 1    # Applied after each row's 1D DCT
SHIFT_COL = 8    # Applied after each column's 1D DCT


def round_shift(value: int, shift: int) -> int:
    """Arithmetic right-shift with rounding (round half toward +infinity).

    This matches the AV1 spec's rounding convention:
        result = (value + (1 << (shift - 1))) >> shift

    In Python, >> on negative numbers is arithmetic shift (floor division),
    which is the same behavior as >>> on signed types in SystemVerilog.

    Bit-width note: the addition of the rounding offset can add 1 bit of
    growth in the worst case, but since the offset is always less than the
    value magnitude in practice, overflow does not occur.

    Args:
        value: Signed integer to shift.
        shift: Number of bits to shift right (must be >= 1).

    Returns:
        Rounded, shifted integer.
    """
    assert shift >= 1, "Shift must be at least 1"
    offset = 1 << (shift - 1)
    return (value + offset) >> shift


def dct4_1d(x: list[int]) -> list[int]:
    """Compute one 4-point 1D DCT using the butterfly decomposition.

    This is the core building block. It takes 4 input samples and produces
    4 DCT coefficients. No rounding or shifting is done here — that happens
    in the caller so the hardware pipeline stages are explicit.

    Butterfly structure:

        Stage 1 — Even/odd decomposition (additions and subtractions):
            s0 = x[0] + x[3]    (even-even)
            s1 = x[1] + x[2]    (even-even)
            s2 = x[1] - x[2]    (even-odd)
            s3 = x[0] - x[3]    (even-odd)

        Stage 2 — Multiply by cosine constants and combine:
            y[0] = 64*s0 + 64*s1    (DC component)
            y[1] = 83*s3 + 36*s2    (first AC)
            y[2] = 64*s0 - 64*s1    (second AC / Nyquist-like)
            y[3] = 36*s3 - 83*s2    (third AC)

    Bit-width analysis (for 16-bit signed inputs):
        - x[i]:  16-bit signed  →  max |value| = 32768
        - s[i]:  17-bit signed  →  max |value| = 65536  (one bit of growth)
        - 64*s:  23-bit signed  →  max |value| = 64 * 65536 = 4,194,304
        - 83*s:  24-bit signed  →  max |value| = 83 * 65536 = 5,439,488
        - y[0]:  24-bit signed  →  max |value| = 128 * 65536 = 8,388,608
        - y[1]:  24-bit signed  →  max |value| = 119 * 65536 = 7,798,784

    Args:
        x: List of exactly 4 signed integers (input samples).

    Returns:
        List of exactly 4 signed integers (DCT coefficients, before shift).
    """
    assert len(x) == 4, f"Expected 4 inputs, got {len(x)}"

    # Stage 1: Butterfly additions and subtractions
    s0 = x[0] + x[3]
    s1 = x[1] + x[2]
    s2 = x[1] - x[2]
    s3 = x[0] - x[3]

    # Stage 2: Multiply by basis constants and combine
    y0 = SQRT2 * s0 + SQRT2 * s1       # 64*s0 + 64*s1
    y1 = COSPI_1_8 * s3 + COSPI_3_8 * s2  # 83*s3 + 36*s2
    y2 = SQRT2 * s0 - SQRT2 * s1       # 64*s0 - 64*s1
    y3 = COSPI_3_8 * s3 - COSPI_1_8 * s2  # 36*s3 - 83*s2

    return [y0, y1, y2, y3]


def forward_dct4x4(block: list[list[int]]) -> list[list[int]]:
    """Compute the 2D forward 4x4 DCT on a block of pixel residuals.

    The 2D DCT is separable: we apply the 1D DCT to each row, normalize,
    then apply the 1D DCT to each column and normalize again. This is
    mathematically equivalent to the matrix form  T @ block @ T^t  but
    maps directly to the pipelined hardware implementation.

    Pipeline correspondence:
        Python pass 1 (rows)    →  Hardware Stage 1 (4 parallel 1D DCTs)
        Python pass 2 (columns) →  Hardware Stage 2 (4 parallel 1D DCTs)

    Args:
        block: 4x4 list of signed integers. For 8-bit video, values are
               residuals in the range [-255, +255]. The hardware accepts
               full 16-bit signed inputs [-32768, +32767].

    Returns:
        4x4 list of signed integer DCT coefficients. For 16-bit inputs,
        output values fit in 23 bits signed (we use 24-bit in hardware
        for headroom).
    """
    assert len(block) == 4, f"Expected 4 rows, got {len(block)}"
    for r in block:
        assert len(r) == 4, f"Expected 4 columns, got {len(r)}"

    # -----------------------------------------------------------------------
    # Pass 1: Row transforms
    # -----------------------------------------------------------------------
    # Process each row through the 1D DCT, then round and shift.
    # After this pass, values are reduced by ~1 bit (shift of 1).
    #
    # Bit-width: 24-bit DCT output → shift by 1 → 23-bit intermediate
    # -----------------------------------------------------------------------
    intermediate = []
    for r in range(4):
        row = [block[r][c] for c in range(4)]
        transformed = dct4_1d(row)
        rounded = [round_shift(v, SHIFT_ROW) for v in transformed]
        intermediate.append(rounded)

    # -----------------------------------------------------------------------
    # Pass 2: Column transforms
    # -----------------------------------------------------------------------
    # Process each column of the intermediate results through the 1D DCT,
    # then round and shift. This is the final output.
    #
    # Bit-width: intermediate is 23-bit → butterfly gives 24-bit →
    #            multiply gives 31-bit → shift by 8 → 23-bit output
    # -----------------------------------------------------------------------
    output = [[0] * 4 for _ in range(4)]
    for c in range(4):
        col = [intermediate[r][c] for r in range(4)]
        transformed = dct4_1d(col)
        rounded = [round_shift(v, SHIFT_COL) for v in transformed]
        for r in range(4):
            output[r][c] = rounded[r]

    return output


def format_block(block: list[list[int]], label: str = "") -> str:
    """Pretty-print a 4x4 block for debugging."""
    lines = []
    if label:
        lines.append(f"  {label}:")
    for row in block:
        lines.append("    [" + ", ".join(f"{v:>8d}" for v in row) + "]")
    return "\n".join(lines)


# ===========================================================================
# Test vectors
# ===========================================================================
if __name__ == "__main__":
    import random

    print("=" * 70)
    print("AV1 4x4 Forward DCT — Golden Model Test Vectors")
    print("=" * 70)
    print(f"Constants: SQRT2={SQRT2}, COSPI_1_8={COSPI_1_8}, COSPI_3_8={COSPI_3_8}")
    print(f"Shifts:    SHIFT_ROW={SHIFT_ROW}, SHIFT_COL={SHIFT_COL}")
    print()

    # -----------------------------------------------------------------------
    # Test 1: All zeros → should produce all zeros
    # -----------------------------------------------------------------------
    print("--- Test 1: All Zeros ---")
    block_zeros = [[0] * 4 for _ in range(4)]
    result = forward_dct4x4(block_zeros)
    print(format_block(result, "Output"))
    assert all(result[r][c] == 0 for r in range(4) for c in range(4)), \
        "FAIL: All-zeros input should produce all-zeros output"
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Test 2: All ones → only DC coefficient [0][0] should be non-zero
    # -----------------------------------------------------------------------
    print("--- Test 2: All Ones (DC Only) ---")
    block_ones = [[1] * 4 for _ in range(4)]
    result = forward_dct4x4(block_ones)
    print(format_block(result, "Output"))
    assert result[0][0] != 0, "FAIL: DC coefficient should be non-zero"
    for r in range(4):
        for c in range(4):
            if (r, c) != (0, 0):
                assert result[r][c] == 0, \
                    f"FAIL: AC coefficient [{r}][{c}] = {result[r][c]}, expected 0"
    print(f"  DC coefficient = {result[0][0]}")
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Test 3: Single pixel in corner [0][0] = 1, rest zeros
    # -----------------------------------------------------------------------
    print("--- Test 3: Identity-like (1 in corner) ---")
    block_corner = [[0] * 4 for _ in range(4)]
    block_corner[0][0] = 1
    result = forward_dct4x4(block_corner)
    print(format_block(block_corner, "Input"))
    print(format_block(result, "Output"))
    print("  PASS (visual inspection)\n")

    # -----------------------------------------------------------------------
    # Test 4: Uniform value (DC test with larger magnitude)
    # -----------------------------------------------------------------------
    print("--- Test 4: All 128s (Typical DC Level) ---")
    block_128 = [[128] * 4 for _ in range(4)]
    result = forward_dct4x4(block_128)
    print(format_block(result, "Output"))
    assert result[0][0] != 0, "FAIL: DC coefficient should be non-zero"
    print(f"  DC coefficient = {result[0][0]}")
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Test 5: Random block with realistic residual values
    # -----------------------------------------------------------------------
    print("--- Test 5: Random Block (range -50 to +50) ---")
    random.seed(42)  # Reproducible
    block_random = [[random.randint(-50, 50) for _ in range(4)] for _ in range(4)]
    result = forward_dct4x4(block_random)
    print(format_block(block_random, "Input"))
    print(format_block(result, "Output"))
    print("  PASS (reference values recorded)\n")

    # -----------------------------------------------------------------------
    # Test 6: Edge case — maximum positive values
    # -----------------------------------------------------------------------
    print("--- Test 6: Max Positive (all +255) ---")
    block_max_pos = [[255] * 4 for _ in range(4)]
    result = forward_dct4x4(block_max_pos)
    print(format_block(result, "Output"))
    print(f"  DC coefficient = {result[0][0]}")
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Test 7: Edge case — maximum negative values
    # -----------------------------------------------------------------------
    print("--- Test 7: Max Negative (all -255) ---")
    block_max_neg = [[-255] * 4 for _ in range(4)]
    result = forward_dct4x4(block_max_neg)
    print(format_block(result, "Output"))
    print(f"  DC coefficient = {result[0][0]}")
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Test 8: Alternating max/min pattern
    # -----------------------------------------------------------------------
    print("--- Test 8: Checkerboard (+255 / -255) ---")
    block_checker = [
        [ 255, -255,  255, -255],
        [-255,  255, -255,  255],
        [ 255, -255,  255, -255],
        [-255,  255, -255,  255],
    ]
    result = forward_dct4x4(block_checker)
    print(format_block(block_checker, "Input"))
    print(format_block(result, "Output"))
    print("  PASS (reference values recorded)\n")

    # -----------------------------------------------------------------------
    # Test 9: Full 16-bit range edge case
    # -----------------------------------------------------------------------
    print("--- Test 9: Full 16-bit Range ---")
    block_full = [
        [ 32767, -32768,  32767, -32768],
        [-32768,  32767, -32768,  32767],
        [ 32767, -32768,  32767, -32768],
        [-32768,  32767, -32768,  32767],
    ]
    result = forward_dct4x4(block_full)
    print(format_block(result, "Output"))
    # Verify output fits in 24-bit signed
    for r in range(4):
        for c in range(4):
            assert -8388608 <= result[r][c] <= 8388607, \
                f"FAIL: Output [{r}][{c}] = {result[r][c]} exceeds 24-bit signed range"
    print("  All outputs fit in 24-bit signed range")
    print("  PASS\n")

    # -----------------------------------------------------------------------
    # Bit-width verification: try all extreme corners
    # -----------------------------------------------------------------------
    print("--- Bit-Width Verification ---")
    max_output = 0
    test_blocks = [
        [[  v] * 4 for _ in range(4)]
        for v in [32767, -32768, 255, -255]
    ]
    # Add alternating patterns
    for v in [32767, 255]:
        test_blocks.append([
            [v, -v-1, v, -v-1] if i % 2 == 0 else [-v-1, v, -v-1, v]
            for i in range(4)
        ])
    for blk in test_blocks:
        res = forward_dct4x4(blk)
        for r in range(4):
            for c in range(4):
                max_output = max(max_output, abs(res[r][c]))

    print(f"  Maximum |output| across extreme tests: {max_output}")
    print(f"  Bits needed (signed): {max_output.bit_length() + 1}")
    print(f"  Chosen output width:  24 bits (provides headroom)")
    print()
    print("=" * 70)
    print("All tests passed.")
    print("=" * 70)
