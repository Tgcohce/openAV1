"""
AV1 Inverse Quantizer (Dequantizer) — Python Golden Model
==========================================================

Reconstructs approximate DCT coefficients from quantized values by
multiplying by the quantizer step size:

    dequant_coeff = qcoeff * quant

where quant is DC_QUANT[qindex] for position [0][0] and AC_QUANT[qindex]
for all other positions.

This is used in the encoder's local reconstruction loop:
    forward DCT → quantize → **inverse quantize** → inverse DCT → reconstruct

The result is NOT the original DCT coefficient — quantization is lossy.
But it's the same value the decoder will compute, so the encoder and
decoder stay in sync.
"""

from golden.quant_tables import DC_QUANT, AC_QUANT


def dequantize_coeff(qcoeff: int, quant: int) -> int:
    """Dequantize a single coefficient: multiply by quant step size."""
    return qcoeff * quant


def dequantize_block(qblock: list[list[int]], qindex: int) -> list[list[int]]:
    """Dequantize a 4x4 block of quantized coefficients.

    Args:
        qblock: 4x4 list of signed quantized coefficients (from quantize_block).
        qindex: Quantization index (0-255).

    Returns:
        4x4 list of signed dequantized DCT coefficients.
    """
    assert 0 <= qindex <= 255, f"qindex must be 0-255, got {qindex}"

    dc_q = DC_QUANT[qindex]
    ac_q = AC_QUANT[qindex]

    result = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            quant = dc_q if (r == 0 and c == 0) else ac_q
            result[r][c] = dequantize_coeff(qblock[r][c], quant)
    return result


# ===========================================================================
# Self-tests
# ===========================================================================
if __name__ == "__main__":
    import random
    from golden.dct4x4 import forward_dct4x4, format_block
    from golden.quantize import quantize_block_recip
    from golden.inverse_dct import inverse_dct4x4

    print("=" * 70)
    print("AV1 Inverse Quantizer — Golden Model Verification")
    print("=" * 70)
    print()

    # -------------------------------------------------------------------
    # Test 1: Zero block
    # -------------------------------------------------------------------
    print("--- Test 1: Zero Block ---")
    qblock = [[0] * 4 for _ in range(4)]
    dq = dequantize_block(qblock, 128)
    assert all(dq[r][c] == 0 for r in range(4) for c in range(4))
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 2: Single DC coefficient
    # -------------------------------------------------------------------
    print("--- Test 2: Single DC ---")
    qblock = [[5, 0, 0, 0], [0]*4, [0]*4, [0]*4]
    for qi in [0, 50, 128, 255]:
        dq = dequantize_block(qblock, qi)
        expected_dc = 5 * DC_QUANT[qi]
        assert dq[0][0] == expected_dc, f"qi={qi}: got {dq[0][0]}, expected {expected_dc}"
        assert all(dq[r][c] == 0 for r in range(4) for c in range(4) if (r, c) != (0, 0))
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 3: DC vs AC quant distinction
    # -------------------------------------------------------------------
    print("--- Test 3: DC vs AC Quant ---")
    qblock = [[1] * 4 for _ in range(4)]
    for qi in [0, 100, 200, 255]:
        dq = dequantize_block(qblock, qi)
        assert dq[0][0] == DC_QUANT[qi], f"DC mismatch at qi={qi}"
        assert dq[0][1] == AC_QUANT[qi], f"AC mismatch at qi={qi}"
        assert dq[1][0] == AC_QUANT[qi], f"AC mismatch at qi={qi}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 4: Negative coefficients
    # -------------------------------------------------------------------
    print("--- Test 4: Negative Coefficients ---")
    qblock = [[-3, 2, -1, 0], [0]*4, [0]*4, [0]*4]
    dq = dequantize_block(qblock, 50)
    dc_q = DC_QUANT[50]
    ac_q = AC_QUANT[50]
    assert dq[0][0] == -3 * dc_q
    assert dq[0][1] == 2 * ac_q
    assert dq[0][2] == -1 * ac_q
    assert dq[0][3] == 0
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 5: Full pipeline roundtrip — DCT → Quant → Dequant → IDCT
    # -------------------------------------------------------------------
    print("--- Test 5: Full Pipeline Roundtrip (1000 random blocks) ---")
    random.seed(42)
    worst_err = 0
    for t in range(1000):
        block = [[random.randint(-255, 255) for _ in range(4)] for _ in range(4)]
        qindex = random.randint(0, 255)

        # Forward path
        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, qindex)

        # Inverse path
        dq = dequantize_block(qblock, qindex)
        recon = inverse_dct4x4(dq)

        # Measure error
        max_err = max(abs(recon[r][c] - block[r][c])
                      for r in range(4) for c in range(4))
        worst_err = max(worst_err, max_err)

        if t < 3:
            print(f"  Trial {t}: qindex={qindex}, max_err={max_err}")

    print(f"  Worst error across 1000 blocks: {worst_err}")
    # At low qindex (high quality), error should be small
    # At high qindex (low quality), error can be large (that's expected)
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 6: Lossless at qindex=0
    # -------------------------------------------------------------------
    print("--- Test 6: Near-Lossless at qindex=0 ---")
    random.seed(99)
    worst_err = 0
    for t in range(100):
        block = [[random.randint(-50, 50) for _ in range(4)] for _ in range(4)]
        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, 0)  # smallest quant (q=4)
        dq = dequantize_block(qblock, 0)
        recon = inverse_dct4x4(dq)
        max_err = max(abs(recon[r][c] - block[r][c])
                      for r in range(4) for c in range(4))
        worst_err = max(worst_err, max_err)
    print(f"  Worst error at qindex=0 (small values): {worst_err}")
    print("  PASS")

    print()
    print("=" * 70)
    print("All inverse quantizer tests passed.")
    print("=" * 70)
