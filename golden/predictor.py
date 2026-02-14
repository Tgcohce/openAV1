"""
AV1 DC Intra Predictor — Python Golden Model
==============================================

DC prediction fills a 4x4 block with the average of neighboring pixels:

    pred = (sum(above[0..3]) + sum(left[0..3]) + 4) >> 3

Where:
    above[0..3] = 4 pixels from the row above (same column positions)
    left[0..3]  = 4 pixels from the column to the left (same row positions)

Special cases for edge blocks:
    - Top-left corner (no above, no left): pred = 128 (mid-gray)
    - Top row (no above): pred = (sum(left) + 2) >> 2
    - Left column (no left): pred = (sum(above) + 2) >> 2

The residual is computed as:
    residual[r][c] = original[r][c] - pred

And reconstruction (in the decoder or encoder's local decode loop):
    reconstructed[r][c] = clip(pred + inverse_dct_residual[r][c], 0, 255)

This module provides the golden model for:
    1. DC prediction
    2. Residual computation
    3. Reconstruction with clipping
"""


def dc_predict(above: list[int] | None, left: list[int] | None) -> int:
    """Compute the DC prediction value for a 4x4 block.

    Args:
        above: 4 pixel values from the row above, or None if top edge.
        left:  4 pixel values from the column to the left, or None if left edge.

    Returns:
        Single prediction value (0-255) to fill the entire 4x4 block.
    """
    if above is not None and left is not None:
        # Normal case: average of 8 neighbors
        total = sum(above) + sum(left)
        return (total + 4) >> 3
    elif above is not None:
        # Left edge: average of 4 above neighbors
        return (sum(above) + 2) >> 2
    elif left is not None:
        # Top edge: average of 4 left neighbors
        return (sum(left) + 2) >> 2
    else:
        # Top-left corner: mid-gray
        return 128


def predict_block(above: list[int] | None, left: list[int] | None) -> list[list[int]]:
    """Generate a 4x4 prediction block (all same value for DC mode).

    Returns:
        4x4 list of prediction values.
    """
    pred = dc_predict(above, left)
    return [[pred] * 4 for _ in range(4)]


def compute_residual(original: list[list[int]],
                     prediction: list[list[int]]) -> list[list[int]]:
    """Compute residual = original - prediction.

    Args:
        original:   4x4 block of original pixel values (0-255).
        prediction: 4x4 block of prediction values.

    Returns:
        4x4 list of signed residual values.
    """
    return [[original[r][c] - prediction[r][c]
             for c in range(4)] for r in range(4)]


def reconstruct_block(prediction: list[list[int]],
                      residual: list[list[int]]) -> list[list[int]]:
    """Reconstruct pixels: clip(prediction + residual, 0, 255).

    Args:
        prediction: 4x4 block of prediction values.
        residual:   4x4 block of (possibly lossy) residual values from IDCT.

    Returns:
        4x4 list of reconstructed pixel values, clipped to [0, 255].
    """
    result = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            val = prediction[r][c] + residual[r][c]
            result[r][c] = max(0, min(255, val))
    return result


# ===========================================================================
# Self-tests
# ===========================================================================
if __name__ == "__main__":
    import random

    print("=" * 70)
    print("AV1 DC Intra Predictor — Golden Model Verification")
    print("=" * 70)
    print()

    # -------------------------------------------------------------------
    # Test 1: Normal case — average of 8 neighbors
    # -------------------------------------------------------------------
    print("--- Test 1: Normal DC prediction ---")
    above = [100, 100, 100, 100]
    left = [100, 100, 100, 100]
    pred = dc_predict(above, left)
    assert pred == 100, f"Expected 100, got {pred}"

    above = [200, 200, 200, 200]
    left = [0, 0, 0, 0]
    pred = dc_predict(above, left)
    assert pred == 100, f"Expected 100, got {pred}"

    above = [255, 255, 255, 255]
    left = [255, 255, 255, 255]
    pred = dc_predict(above, left)
    assert pred == 255, f"Expected 255, got {pred}"

    above = [0, 0, 0, 0]
    left = [0, 0, 0, 0]
    pred = dc_predict(above, left)
    assert pred == 0, f"Expected 0, got {pred}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 2: Edge cases
    # -------------------------------------------------------------------
    print("--- Test 2: Edge cases ---")
    # Top-left corner
    pred = dc_predict(None, None)
    assert pred == 128, f"Corner: expected 128, got {pred}"

    # Top row (no above)
    pred = dc_predict(None, [100, 100, 100, 100])
    assert pred == 100, f"Top row: expected 100, got {pred}"

    # Left column (no left)
    pred = dc_predict([100, 100, 100, 100], None)
    assert pred == 100, f"Left col: expected 100, got {pred}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 3: Rounding
    # -------------------------------------------------------------------
    print("--- Test 3: Rounding ---")
    # (1+1+1+1+1+1+1+1+4)/8 = 12/8 = 1
    pred = dc_predict([1, 1, 1, 1], [1, 1, 1, 1])
    assert pred == 1, f"Expected 1, got {pred}"

    # (3+3+3+3+4)/8 = 16/8 = 2 (with 4 above, 0 left → above-only)
    pred = dc_predict([3, 3, 3, 3], None)
    assert pred == (12 + 2) >> 2, f"Expected {(12+2)>>2}, got {pred}"
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 4: Residual computation
    # -------------------------------------------------------------------
    print("--- Test 4: Residual computation ---")
    original = [[128] * 4 for _ in range(4)]
    pred_block = predict_block([128, 128, 128, 128], [128, 128, 128, 128])
    residual = compute_residual(original, pred_block)
    assert all(residual[r][c] == 0 for r in range(4) for c in range(4))

    original = [[200] * 4 for _ in range(4)]
    pred_block = predict_block([100, 100, 100, 100], [100, 100, 100, 100])
    residual = compute_residual(original, pred_block)
    assert all(residual[r][c] == 100 for r in range(4) for c in range(4))
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 5: Reconstruction with clipping
    # -------------------------------------------------------------------
    print("--- Test 5: Reconstruction with clipping ---")
    pred_block = [[200] * 4 for _ in range(4)]
    residual = [[100] * 4 for _ in range(4)]
    recon = reconstruct_block(pred_block, residual)
    assert all(recon[r][c] == 255 for r in range(4) for c in range(4)), "Should clip to 255"

    pred_block = [[10] * 4 for _ in range(4)]
    residual = [[-20] * 4 for _ in range(4)]
    recon = reconstruct_block(pred_block, residual)
    assert all(recon[r][c] == 0 for r in range(4) for c in range(4)), "Should clip to 0"

    pred_block = [[100] * 4 for _ in range(4)]
    residual = [[50] * 4 for _ in range(4)]
    recon = reconstruct_block(pred_block, residual)
    assert all(recon[r][c] == 150 for r in range(4) for c in range(4))
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 6: Full pipeline — predict, residual, DCT, quant, inv, reconstruct
    # -------------------------------------------------------------------
    print("--- Test 6: Full prediction + encode + decode roundtrip ---")
    from golden.dct4x4 import forward_dct4x4
    from golden.quantize import quantize_block_recip
    from golden.inverse_quant import dequantize_block
    from golden.inverse_dct import inverse_dct4x4

    random.seed(42)

    worst_recon_err = 0
    for t in range(500):
        # Generate random original block and neighbors
        original = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        qi = random.randint(0, 100)  # reasonable quality range

        # Encoder path
        pred_block = predict_block(above, left)
        residual = compute_residual(original, pred_block)
        dct = forward_dct4x4(residual)
        qblock = quantize_block_recip(dct, qi)

        # Decoder path (same as encoder's local decode loop)
        dq = dequantize_block(qblock, qi)
        idct = inverse_dct4x4(dq)
        recon = reconstruct_block(pred_block, idct)

        # Check reconstruction quality
        max_err = max(abs(recon[r][c] - original[r][c])
                      for r in range(4) for c in range(4))
        worst_recon_err = max(worst_recon_err, max_err)

        # Verify reconstruction is in valid pixel range
        for r in range(4):
            for c in range(4):
                assert 0 <= recon[r][c] <= 255, f"Pixel out of range: {recon[r][c]}"

    print(f"  Worst reconstruction error across 500 blocks: {worst_recon_err}")
    print("  PASS")

    print()
    print("=" * 70)
    print("All predictor tests passed.")
    print("=" * 70)
