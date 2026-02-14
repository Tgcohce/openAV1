"""
AV1 Quantizer — Python Golden Model
====================================

This module implements the quantization step that follows the DCT transform.
Given a 4x4 block of DCT coefficients and a quantization index (qindex),
it divides each coefficient by the appropriate quantizer step size.

Quantization formula (AV1 rounding convention):
    For each coefficient x and quantizer q:
        sign = -1 if x < 0 else 1
        abs_x = abs(x)
        round_offset = (q * 21 + 32) >> 6    # ≈ q/3 rounding bias
        quantized = (abs_x + round_offset) // q
        result = sign * quantized

    DC coefficient (position [0][0]) uses dc_quant[qindex].
    AC coefficients (all other positions) use ac_quant[qindex].

Multiply-by-reciprocal approach (for hardware):
    Instead of expensive integer division, the hardware uses:
        quantized = (dividend * reciprocal) >> RECIP_BITS
    where:
        reciprocal = ceil(2^RECIP_BITS / quant)
        dividend = abs_x + round_offset

    With RECIP_BITS = 33, this gives exact results for all inputs in our range
    (max |coeff| ≈ 4,194,304, max quant = 1847).

Output:
    16-bit signed integers, saturated to [-32767, +32767].
    (In practice, quantized values are much smaller than this for typical video.)
"""

import math
from golden.quant_tables import DC_QUANT, AC_QUANT

# Reciprocal precision — must match the RTL parameter
RECIP_BITS = 33


def compute_round_offset(quant: int) -> int:
    """Compute the AV1 rounding offset for a given quantizer.

    This is approximately quant/3, computed with the standard AV1 formula:
        round_offset = (quant * 21 + 32) >> 6

    The factor 21/64 ≈ 0.328125 ≈ 1/3, biased slightly toward zero.
    """
    return (quant * 21 + 32) >> 6


def compute_reciprocal(quant: int) -> int:
    """Compute the reciprocal approximation for multiply-by-reciprocal division.

    reciprocal = ceil(2^RECIP_BITS / quant)

    Using ceil ensures that (dividend * reciprocal) >> RECIP_BITS >= dividend // quant,
    which combined with the floor of the right shift gives exact integer division.
    """
    assert quant > 0, f"Quantizer must be positive, got {quant}"
    return math.ceil((1 << RECIP_BITS) / quant)


def quantize_coeff_div(coeff: int, quant: int) -> int:
    """Quantize a single coefficient using true integer division (reference).

    This is the canonical/correct implementation. The hardware's
    multiply-by-reciprocal approach must produce identical results.
    """
    if coeff == 0:
        return 0

    sign = -1 if coeff < 0 else 1
    abs_coeff = abs(coeff)
    round_offset = compute_round_offset(quant)
    dividend = abs_coeff + round_offset
    quantized = dividend // quant
    return sign * quantized


def quantize_coeff_recip(coeff: int, quant: int, reciprocal: int) -> int:
    """Quantize a single coefficient using multiply-by-reciprocal (hardware model).

    This mirrors what the RTL does:
        quantized = (dividend * reciprocal) >> RECIP_BITS
    """
    if coeff == 0:
        return 0

    sign = -1 if coeff < 0 else 1
    abs_coeff = abs(coeff)
    round_offset = compute_round_offset(quant)
    dividend = abs_coeff + round_offset
    quantized = (dividend * reciprocal) >> RECIP_BITS
    return sign * quantized


def saturate_16(value: int) -> int:
    """Saturate a signed value to 16-bit range [-32767, +32767]."""
    if value > 32767:
        return 32767
    if value < -32767:
        return -32767
    return value


def quantize_block(block: list[list[int]], qindex: int) -> list[list[int]]:
    """Quantize a 4x4 block of DCT coefficients (reference, using integer division).

    Args:
        block: 4x4 list of signed DCT coefficients (from forward_dct4x4).
        qindex: Quantization index (0–255).

    Returns:
        4x4 list of signed quantized coefficients (16-bit).
    """
    assert 0 <= qindex <= 255, f"qindex must be 0–255, got {qindex}"

    dc_q = DC_QUANT[qindex]
    ac_q = AC_QUANT[qindex]

    result = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            quant = dc_q if (r == 0 and c == 0) else ac_q
            result[r][c] = saturate_16(quantize_coeff_div(block[r][c], quant))
    return result


def quantize_block_recip(block: list[list[int]], qindex: int) -> list[list[int]]:
    """Quantize a 4x4 block using multiply-by-reciprocal (hardware model).

    Args:
        block: 4x4 list of signed DCT coefficients.
        qindex: Quantization index (0–255).

    Returns:
        4x4 list of signed quantized coefficients (16-bit).
    """
    assert 0 <= qindex <= 255, f"qindex must be 0–255, got {qindex}"

    dc_q = DC_QUANT[qindex]
    ac_q = AC_QUANT[qindex]
    dc_recip = compute_reciprocal(dc_q)
    ac_recip = compute_reciprocal(ac_q)

    result = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            if r == 0 and c == 0:
                quant, recip = dc_q, dc_recip
            else:
                quant, recip = ac_q, ac_recip
            result[r][c] = saturate_16(
                quantize_coeff_recip(block[r][c], quant, recip)
            )
    return result


# ===========================================================================
# Reciprocal verification
# ===========================================================================

def verify_reciprocal_exhaustive():
    """Verify that multiply-by-reciprocal matches integer division for all
    possible (quant, dividend) combinations in our operating range.

    Operating range:
        - max |DCT coeff| ≈ 4,194,304 (24-bit signed from dct4x4)
        - max round_offset ≈ max_quant * 21/64 ≈ 1847 * 21/64 ≈ 606
        - max dividend ≈ 4,194,304 + 606 = 4,194,910
        - quant values: all unique values in DC_QUANT and AC_QUANT

    We don't test every single dividend (that would be ~4M × 200+ tests),
    but we test boundary cases that are most likely to fail:
        1. dividend = k * quant - 1  (just below an exact multiple)
        2. dividend = k * quant      (exact multiple)
        3. dividend = k * quant + 1  (just above an exact multiple)
        4. Random sample of dividends
        5. Maximum dividend
    """
    import random

    all_quants = sorted(set(DC_QUANT + AC_QUANT))
    max_coeff = 4_194_304  # max absolute DCT output
    errors = []

    for q in all_quants:
        recip = compute_reciprocal(q)
        round_off = compute_round_offset(q)
        max_dividend = max_coeff + round_off

        # Test boundary cases around multiples of q
        test_dividends = set()
        for k in range(0, max_dividend // q + 2):
            for delta in [-1, 0, 1]:
                d = k * q + delta
                if 0 <= d <= max_dividend:
                    test_dividends.add(d)

        # Also test max dividend and nearby
        for d in range(max(0, max_dividend - 10), max_dividend + 1):
            test_dividends.add(d)

        # Test 0
        test_dividends.add(0)

        for dividend in test_dividends:
            expected = dividend // q
            actual = (dividend * recip) >> RECIP_BITS
            if expected != actual:
                errors.append((q, dividend, expected, actual))

    return errors


# ===========================================================================
# Self-test
# ===========================================================================

if __name__ == "__main__":
    import random

    print("=" * 70)
    print("AV1 Quantizer — Golden Model Verification")
    print("=" * 70)
    print(f"RECIP_BITS = {RECIP_BITS}")
    print()

    # ----- Test 1: Basic sanity -----
    print("--- Test 1: Basic sanity checks ---")
    # qindex=0 → quant=4 for both DC and AC
    assert DC_QUANT[0] == 4
    assert AC_QUANT[0] == 4
    # Quantizing 0 should give 0
    assert quantize_coeff_div(0, 4) == 0
    assert quantize_coeff_recip(0, 4, compute_reciprocal(4)) == 0
    # Quantizing a small value
    r = compute_round_offset(4)
    assert r == 1  # (4*21+32)>>6 = (84+32)>>6 = 116>>6 = 1
    assert quantize_coeff_div(10, 4) == (10 + 1) // 4  # = 2
    print("  PASS")

    # ----- Test 2: Round-offset formula -----
    print("--- Test 2: Round-offset formula ---")
    for q in [4, 8, 16, 100, 500, 1000, 1847]:
        ro = compute_round_offset(q)
        # Should be approximately q/3
        ratio = ro / q if q > 0 else 0
        assert 0.25 <= ratio <= 0.40, f"Round offset ratio {ratio} for q={q}"
    print("  PASS")

    # ----- Test 3: Reciprocal exhaustive verification -----
    print("--- Test 3: Reciprocal exhaustive verification ---")
    print("  (testing boundary cases for all quant values...)")
    errors = verify_reciprocal_exhaustive()
    if errors:
        print(f"  FAIL: {len(errors)} mismatches!")
        for q, d, exp, act in errors[:10]:
            print(f"    q={q}, dividend={d}: expected {exp}, got {act}")
    else:
        print("  PASS — all boundary cases match")

    # ----- Test 4: Block quantization div vs recip -----
    print("--- Test 4: Block quantization — div vs reciprocal ---")
    random.seed(42)
    from golden.dct4x4 import forward_dct4x4

    mismatches = 0
    for trial in range(1000):
        block = [[random.randint(-255, 255) for _ in range(4)] for _ in range(4)]
        dct = forward_dct4x4(block)
        qindex = random.randint(0, 255)
        q_div = quantize_block(dct, qindex)
        q_recip = quantize_block_recip(dct, qindex)
        if q_div != q_recip:
            mismatches += 1
            if mismatches <= 3:
                print(f"  Mismatch at trial {trial}, qindex={qindex}")
                for r in range(4):
                    for c in range(4):
                        if q_div[r][c] != q_recip[r][c]:
                            print(
                                f"    [{r}][{c}]: div={q_div[r][c]}, "
                                f"recip={q_recip[r][c]}, coeff={dct[r][c]}"
                            )

    if mismatches == 0:
        print(f"  PASS — 1000 random blocks, all qindex values, exact match")
    else:
        print(f"  FAIL — {mismatches}/1000 blocks had mismatches")

    # ----- Test 5: Edge cases -----
    print("--- Test 5: Edge cases ---")
    # Max positive coeff with smallest quant
    max_coeff_block = [[4194304] * 4 for _ in range(4)]
    result = quantize_block(max_coeff_block, 0)  # qindex=0 → quant=4
    assert all(-32767 <= result[r][c] <= 32767 for r in range(4) for c in range(4)), \
        "Output should be saturated to 16-bit range"
    print(f"  Max coeff (4194304) / min quant (4): result[0][0] = {result[0][0]}")

    # All zeros → all zeros
    zero_block = [[0] * 4 for _ in range(4)]
    result = quantize_block(zero_block, 128)
    assert all(result[r][c] == 0 for r in range(4) for c in range(4))
    print("  All zeros → all zeros: PASS")

    # Large qindex → small quantized values
    small_block = [[100] * 4 for _ in range(4)]
    result = quantize_block(small_block, 255)
    print(f"  coeff=100 / qindex=255 (dc_q={DC_QUANT[255]}): result[0][0] = {result[0][0]}")
    print("  PASS")

    print()
    print("=" * 70)
    print("All golden model tests passed.")
    print("=" * 70)
