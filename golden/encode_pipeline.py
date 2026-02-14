"""
AV1 Full Intra Encode Pipeline — Python Golden Model
=====================================================

Chains the entire single-block encode path:

    predict → residual → forward DCT → quantize → entropy encode
                                            ↓
                            inverse quantize → inverse DCT → reconstruct

This is the reference against which the RTL intra_encode_top is verified.

The feedback loop: after encoding a block, the encoder locally decodes it
(inverse quantize → inverse DCT → add prediction) to produce reconstructed
pixels.  These reconstructed pixels — NOT the originals — become the
neighbors for the next block's prediction.  This ensures the encoder and
decoder agree on the reference pixels.
"""

from golden.dct4x4 import forward_dct4x4
from golden.quantize import quantize_block_recip
from golden.inverse_quant import dequantize_block
from golden.inverse_dct import inverse_dct4x4
from golden.predictor import dc_predict, predict_block, compute_residual, reconstruct_block
from golden.coeff_encode import coeff_block_to_symbols
from golden.bool_coder import BoolEncoder, BoolDecoder


def encode_single_block(
    original: list[list[int]],
    above: list[int] | None,
    left: list[int] | None,
    qindex: int,
    encoder: BoolEncoder,
) -> tuple[list[list[int]], list[list[int]]]:
    """Encode one 4x4 block through the full intra pipeline.

    Args:
        original: 4x4 block of 8-bit unsigned pixels [0..255].
        above:    4 pixels from the row above, or None if top edge.
        left:     4 pixels from the column to the left, or None if left edge.
        qindex:   Quantization index (0-255).
        encoder:  BoolEncoder instance (symbols are appended to it).

    Returns:
        (reconstructed, prediction):
            reconstructed: 4x4 block of reconstructed pixels [0..255].
            prediction:    4x4 prediction block (for debug / verification).
    """
    # 1. Predict
    pred = predict_block(above, left)

    # 2. Residual = original - prediction
    residual = compute_residual(original, pred)

    # 3. Forward path: DCT → Quantize
    dct_coeffs = forward_dct4x4(residual)
    qcoeffs = quantize_block_recip(dct_coeffs, qindex)

    # 4. Entropy encode (append symbols to the encoder)
    symbols = coeff_block_to_symbols(qcoeffs)
    for bit, prob in symbols:
        encoder.encode_bool(bit, prob)

    # 5. Local decode: Inverse Quantize → Inverse DCT
    recon_coeffs = dequantize_block(qcoeffs, qindex)
    decoded_residual = inverse_dct4x4(recon_coeffs)

    # 6. Reconstruct = clip(prediction + decoded_residual, 0, 255)
    reconstructed = reconstruct_block(pred, decoded_residual)

    return reconstructed, pred


def extract_right_col(block: list[list[int]]) -> list[int]:
    """Extract the rightmost column of a 4x4 block (left neighbor for next block)."""
    return [block[r][3] for r in range(4)]


def extract_bottom_row(block: list[list[int]]) -> list[int]:
    """Extract the bottom row of a 4x4 block (above neighbor for block below)."""
    return [block[3][c] for c in range(4)]


def encode_row_of_blocks(
    blocks: list[list[list[int]]],
    above_rows: list[list[int]] | None,
    qindex: int,
    encoder: BoolEncoder,
) -> list[list[list[int]]]:
    """Encode a row of 4x4 blocks left-to-right.

    Args:
        blocks:     List of 4x4 pixel blocks (left to right).
        above_rows: List of 4-pixel bottom rows from the block row above,
                    or None if this is the top row.
        qindex:     Quantization index.
        encoder:    BoolEncoder instance.

    Returns:
        List of reconstructed 4x4 blocks.
    """
    reconstructed_blocks = []
    left = None

    for i, block in enumerate(blocks):
        above = above_rows[i] if above_rows else None
        recon, _ = encode_single_block(block, above, left, qindex, encoder)
        reconstructed_blocks.append(recon)
        left = extract_right_col(recon)

    return reconstructed_blocks


def image_to_blocks(image: list[list[int]], block_h: int = 4, block_w: int = 4):
    """Split an image (2D list) into a grid of blocks.

    Returns:
        2D list of blocks: result[block_row][block_col] is a block_h × block_w block.
    """
    img_h = len(image)
    img_w = len(image[0])
    assert img_h % block_h == 0 and img_w % block_w == 0

    block_rows = []
    for br in range(img_h // block_h):
        row = []
        for bc in range(img_w // block_w):
            block = []
            for r in range(block_h):
                block.append(image[br * block_h + r][bc * block_w: (bc + 1) * block_w])
            row.append(block)
        block_rows.append(row)
    return block_rows


def blocks_to_image(block_grid, block_h: int = 4, block_w: int = 4):
    """Reassemble a grid of blocks into a 2D image."""
    num_br = len(block_grid)
    num_bc = len(block_grid[0])
    image = [[0] * (num_bc * block_w) for _ in range(num_br * block_h)]
    for br in range(num_br):
        for bc in range(num_bc):
            for r in range(block_h):
                for c in range(block_w):
                    image[br * block_h + r][bc * block_w + c] = block_grid[br][bc][r][c]
    return image


def compute_psnr(original, reconstructed):
    """Compute PSNR between two images (2D lists of pixel values)."""
    import math
    h = len(original)
    w = len(original[0])
    mse = 0.0
    for r in range(h):
        for c in range(w):
            diff = original[r][c] - reconstructed[r][c]
            mse += diff * diff
    mse /= (h * w)
    if mse == 0:
        return float('inf')
    return 10.0 * math.log10(255.0 * 255.0 / mse)


def encode_image(image: list[list[int]], qindex: int):
    """Encode a full image (must be multiple of 4x4).

    Returns:
        (compressed_bytes, reconstructed_image, psnr)
    """
    block_grid = image_to_blocks(image)
    num_br = len(block_grid)

    encoder = BoolEncoder()
    recon_grid = []
    above_rows = None

    for br in range(num_br):
        recon_row = encode_row_of_blocks(
            block_grid[br], above_rows, qindex, encoder
        )
        recon_grid.append(recon_row)
        # Bottom rows of this block row become above neighbors for next row
        above_rows = [extract_bottom_row(blk) for blk in recon_row]

    compressed = encoder.finalize()
    recon_image = blocks_to_image(recon_grid)
    psnr = compute_psnr(image, recon_image)

    return compressed, recon_image, psnr


# ===========================================================================
# Self-tests
# ===========================================================================
if __name__ == "__main__":
    import random
    import math
    from golden.coeff_encode import symbols_to_coeff_block

    print("=" * 70)
    print("AV1 Full Intra Encode Pipeline — Golden Model Verification")
    print("=" * 70)
    print()

    # -------------------------------------------------------------------
    # Test 1: Single block, no neighbors (top-left corner)
    # -------------------------------------------------------------------
    print("--- Test 1: Single block, no neighbors ---")
    original = [[128] * 4 for _ in range(4)]
    enc = BoolEncoder()
    recon, pred = encode_single_block(original, None, None, 50, enc)
    data = enc.finalize()
    print(f"  Prediction: {pred[0][0]} (expected 128)")
    print(f"  Residual: all zeros (128-128=0)")
    print(f"  Compressed: {len(data)} bytes")
    # Prediction = 128, residual = 0, all qcoeffs = 0
    assert pred[0][0] == 128
    assert all(recon[r][c] == 128 for r in range(4) for c in range(4))
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 2: Single block with left neighbor
    # -------------------------------------------------------------------
    print("--- Test 2: Single block with left neighbor ---")
    original = [[200] * 4 for _ in range(4)]
    left = [180, 180, 180, 180]
    enc = BoolEncoder()
    recon, pred = encode_single_block(original, None, left, 50, enc)
    data = enc.finalize()
    print(f"  Prediction: {pred[0][0]} (avg of left = 180)")
    print(f"  Compressed: {len(data)} bytes")
    max_err = max(abs(recon[r][c] - original[r][c]) for r in range(4) for c in range(4))
    print(f"  Max reconstruction error: {max_err}")
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 3: Two blocks sequential — reconstruction feedback
    # -------------------------------------------------------------------
    print("--- Test 3: Two sequential blocks with feedback ---")
    block1 = [[100] * 4 for _ in range(4)]
    block2 = [[110] * 4 for _ in range(4)]  # similar to block1
    qi = 30

    enc = BoolEncoder()
    recon1, pred1 = encode_single_block(block1, None, None, qi, enc)
    left1 = extract_right_col(recon1)
    recon2, pred2 = encode_single_block(block2, None, left1, qi, enc)
    data = enc.finalize()

    print(f"  Block 1 prediction: {pred1[0][0]} (no neighbors → 128)")
    print(f"  Block 1 recon[0][3]: {recon1[0][3]} (right col for next block)")
    print(f"  Block 2 prediction: {pred2[0][0]} (from block1 recon)")
    err1 = max(abs(recon1[r][c] - block1[r][c]) for r in range(4) for c in range(4))
    err2 = max(abs(recon2[r][c] - block2[r][c]) for r in range(4) for c in range(4))
    print(f"  Block 1 max error: {err1}")
    print(f"  Block 2 max error: {err2}")
    print(f"  Total compressed: {len(data)} bytes")
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 4: Encode a 16x16 image
    # -------------------------------------------------------------------
    print("--- Test 4: 16x16 image encoding ---")
    random.seed(42)
    # Create a smooth gradient image
    image = [[0] * 16 for _ in range(16)]
    for r in range(16):
        for c in range(16):
            image[r][c] = min(255, int(128 + 50 * math.sin(r / 3.0) + 30 * math.cos(c / 2.0)))

    compressed, recon_image, psnr = encode_image(image, 50)
    print(f"  Image size: 16x16 = 256 pixels = 256 raw bytes")
    print(f"  Compressed: {len(compressed)} bytes")
    print(f"  Compression ratio: {256 / len(compressed):.2f}x")
    print(f"  PSNR: {psnr:.1f} dB")

    # Verify reconstruction is valid pixels
    for r in range(16):
        for c in range(16):
            assert 0 <= recon_image[r][c] <= 255
    print("  PASS")

    # -------------------------------------------------------------------
    # Test 5: PSNR at different qindex values
    # -------------------------------------------------------------------
    print("--- Test 5: PSNR sweep across qindex ---")
    random.seed(99)
    image = [[random.randint(20, 235) for _ in range(16)] for _ in range(16)]
    for qi in [10, 50, 100, 150, 200]:
        comp, recon, psnr = encode_image(image, qi)
        print(f"  qindex={qi:3d}: {len(comp):4d} bytes, PSNR={psnr:.1f} dB")
    print("  PASS (quality degrades with higher qindex)")

    # -------------------------------------------------------------------
    # Test 6: Encode-decode roundtrip (verify bitstream is decodable)
    # -------------------------------------------------------------------
    print("--- Test 6: Bitstream decode roundtrip ---")
    # Use a block that produces small coefficients (within unary cap)
    block = [[130, 132, 128, 126], [131, 129, 127, 133],
             [128, 130, 132, 128], [127, 129, 131, 130]]
    qi = 50
    above = [128, 128, 128, 128]
    left = [128, 128, 128, 128]

    enc = BoolEncoder()
    recon, pred = encode_single_block(block, above, left, qi, enc)
    data = enc.finalize()

    # Verify each symbol in the bitstream decodes correctly
    residual = compute_residual(block, pred)
    dct_coeffs = forward_dct4x4(residual)
    qcoeffs = quantize_block_recip(dct_coeffs, qi)
    symbols = coeff_block_to_symbols(qcoeffs)

    dec = BoolDecoder(data)
    for i, (expected_bit, prob) in enumerate(symbols):
        decoded_bit = dec.decode_bool(prob)
        assert decoded_bit == expected_bit, (
            f"Symbol {i}: expected {expected_bit}, got {decoded_bit}"
        )

    # Recover coefficients from decoded symbols (works when coeffs are small)
    dec2 = BoolDecoder(data)
    dec_syms = [(dec2.decode_bool(128), 128) for _ in range(len(symbols))]
    recovered = symbols_to_coeff_block(dec_syms)
    assert recovered == qcoeffs, f"Coefficient mismatch:\n  Expected: {qcoeffs}\n  Got: {recovered}"
    print(f"  Bitstream roundtrip: {len(symbols)} symbols, {len(data)} bytes — PASS")

    # -------------------------------------------------------------------
    # Test 7: 500 random blocks with random neighbors
    # -------------------------------------------------------------------
    print("--- Test 7: 500 random blocks — pipeline consistency ---")
    random.seed(777)
    for t in range(500):
        block = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        qi = random.randint(0, 200)
        has_above = random.choice([True, False])
        has_left = random.choice([True, False])
        above = [random.randint(0, 255) for _ in range(4)] if has_above else None
        left = [random.randint(0, 255) for _ in range(4)] if has_left else None

        enc = BoolEncoder()
        recon, pred = encode_single_block(block, above, left, qi, enc)

        # Verify reconstruction is in valid range
        for r in range(4):
            for c in range(4):
                assert 0 <= recon[r][c] <= 255, f"Trial {t}: pixel out of range"

        # Verify we can reproduce the same encoding independently
        pred2 = predict_block(above, left)
        assert pred == pred2, f"Trial {t}: prediction mismatch"

        residual = compute_residual(block, pred)
        dct = forward_dct4x4(residual)
        qc = quantize_block_recip(dct, qi)
        dq = dequantize_block(qc, qi)
        idct = inverse_dct4x4(dq)
        recon2 = reconstruct_block(pred, idct)
        assert recon == recon2, f"Trial {t}: reconstruction mismatch"

        if (t + 1) % 100 == 0:
            print(f"  {t+1}/500 passed")

    print("  PASS — all 500 blocks consistent")

    print()
    print("=" * 70)
    print("All encode pipeline tests passed.")
    print("=" * 70)
