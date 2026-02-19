"""
AV1 Intra Prediction — All 9 modes for 4×4 blocks.

Implements DC_PRED plus the 8 nominal directional modes.
For 4×4 blocks, angle deltas are NOT signaled (spec-correct).
No upsampling is applied (block too small).

Reference: AV1 spec Section 7.11.2.4, libaom av1/common/reconintra.c

Mode enum (matches AV1 spec / libaom):
    DC_PRED   = 0
    V_PRED    = 1   (90°)
    H_PRED    = 2   (180°)
    D45_PRED  = 3   (45°)
    D135_PRED = 4   (135°)
    D113_PRED = 5   (113°)
    D157_PRED = 6   (157°)
    D203_PRED = 7   (203°)
    D67_PRED  = 8   (67°)
"""

# ── Mode constants ─────────────────────────────────────────────────────
DC_PRED   = 0
V_PRED    = 1
H_PRED    = 2
D45_PRED  = 3
D135_PRED = 4
D113_PRED = 5
D157_PRED = 6
D203_PRED = 7
D67_PRED  = 8

INTRA_MODES = 13   # total modes in AV1 alphabet (includes SMOOTH/PAETH)

MODE_NAMES = {
    0: "DC_PRED", 1: "V_PRED", 2: "H_PRED", 3: "D45_PRED",
    4: "D135_PRED", 5: "D113_PRED", 6: "D157_PRED",
    7: "D203_PRED", 8: "D67_PRED",
}

# ── Angle mapping (from libaom blockd.h) ───────────────────────────────
MODE_TO_ANGLE = [0, 90, 180, 45, 135, 113, 157, 203, 67, 0, 0, 0, 0]

# ── dr_intra_derivative table (from libaom reconintra.h) ──────────────
# Full 90-entry table. Index = angle offset (0..89).
# Only entries at specific angles are non-zero.
DR_INTRA_DERIVATIVE = [
    # 0    1     2
    0,    0,    0,       # 0-2
    1023, 0,    0,       # 3-5
    547,  0,    0,       # 6-8
    372,  0,    0, 0, 0, # 9-13
    273,  0,    0,       # 14-16
    215,  0,    0,       # 17-19
    178,  0,    0,       # 20-22
    151,  0,    0,       # 23-25   ← used by D113, D157
    132,  0,    0,       # 26-28
    116,  0,    0,       # 29-31
    102,  0,    0, 0,    # 32-35
    90,   0,    0,       # 36-38
    80,   0,    0,       # 39-41
    71,   0,    0,       # 42-44
    64,   0,    0,       # 45-47   ← used by D45, D135
    57,   0,    0,       # 48-50
    51,   0,    0,       # 51-53
    45,   0,    0, 0,    # 54-57
    40,   0,    0,       # 58-60
    35,   0,    0,       # 61-63
    31,   0,    0,       # 64-66
    27,   0,    0,       # 67-69   ← used by D67, D113, D157, D203
    23,   0,    0,       # 70-72
    19,   0,    0,       # 73-75
    15,   0,    0, 0, 0, # 76-80
    11,   0,    0,       # 81-83
    7,    0,    0,       # 84-86
    3,    0,    0,       # 87-89
]


def _get_dx(angle):
    """Horizontal displacement per row (upscaled by 256), from libaom."""
    if 0 < angle < 90:
        return DR_INTRA_DERIVATIVE[angle]
    elif 90 < angle < 180:
        return DR_INTRA_DERIVATIVE[180 - angle]
    else:
        return 0


def _get_dy(angle):
    """Vertical displacement per column (upscaled by 256), from libaom."""
    if 90 < angle < 180:
        return DR_INTRA_DERIVATIVE[angle - 90]
    elif 180 < angle < 270:
        return DR_INTRA_DERIVATIVE[270 - angle]
    else:
        return 0


# ── Reference pixel helpers ────────────────────────────────────────────

def build_ref_pixels(above, left, above_left,
                     has_above, has_left,
                     has_above_right=False, has_below_left=False,
                     above_right=None, below_left=None):
    """
    Build extended reference pixel arrays for directional prediction.

    Returns:
        above_ref: list of up to 8+1 pixels, indexable as above_ref[i]
                   where i=-1 is above_left, 0..3 are above, 4..7 are
                   above-right extension
        left_ref:  list of up to 8+1 pixels, same idea but for left
                   left_ref[-1] = above_left, 0..3 are left, 4..7 are
                   below-left extension
    """
    # Default fill value when no neighbors
    fill = 128

    # Build above_left
    if above_left is not None:
        al = above_left
    elif has_above and above:
        al = above[0]   # approximate: leftmost above pixel
    elif has_left and left:
        al = left[0]    # approximate: topmost left pixel
    else:
        al = fill

    # Build above_ref: indices -1 through 7
    # Index -1 = above_left, 0..3 = above, 4..7 = extension
    if has_above and above:
        ab = list(above[:4])
    else:
        ab = [al] * 4

    # Extend above-right
    if has_above_right and above_right:
        ab_ext = ab + list(above_right[:4])
    else:
        # Repeat last above pixel
        last_above = ab[3]
        ab_ext = ab + [last_above] * 4

    # Full above_ref: [above_left] + above[0..7]
    above_ref = [al] + ab_ext  # index 0 = al, index 1 = above[0], ...

    # Build left_ref: indices -1 through 7
    if has_left and left:
        lt = list(left[:4])
    else:
        lt = [al] * 4

    # Extend below-left
    if has_below_left and below_left:
        lt_ext = lt + list(below_left[:4])
    else:
        last_left = lt[3]
        lt_ext = lt + [last_left] * 4

    # Full left_ref: [above_left] + left[0..7]
    left_ref = [al] + lt_ext

    return above_ref, left_ref


def _above(ref, idx):
    """Access above_ref with AV1 indexing: -1=above_left, 0..7=above pixels."""
    return ref[idx + 1]


def _left(ref, idx):
    """Access left_ref with AV1 indexing: -1=above_left, 0..7=left pixels."""
    return ref[idx + 1]


# ── Prediction functions ───────────────────────────────────────────────

def predict_dc(above, left, has_above, has_left):
    """DC prediction: fill block with average of neighbors."""
    if has_above and has_left:
        s = sum(above[:4]) + sum(left[:4])
        pred_val = (s + 4) >> 3
    elif has_above:
        s = sum(above[:4])
        pred_val = (s + 2) >> 2
    elif has_left:
        s = sum(left[:4])
        pred_val = (s + 2) >> 2
    else:
        pred_val = 128
    return [[pred_val] * 4 for _ in range(4)]


def predict_v(above):
    """V_PRED (90°): copy above row into every row."""
    return [[above[c] for c in range(4)] for _ in range(4)]


def predict_h(left):
    """H_PRED (180°): copy left column into every column."""
    return [[left[r]] * 4 for r in range(4)]


def _predict_zone1(above_ref, dx):
    """
    Zone 1: angles < 90° (D45, D67). Uses above reference only.
    No upsampling for 4×4 blocks.

    above_ref uses AV1 indexing: -1=above_left, 0..7=above pixels
    """
    bw, bh = 4, 4
    max_base_x = bw + bh - 1  # = 7
    pred = [[0] * 4 for _ in range(4)]

    x = dx  # starting position for row 0
    for r in range(bh):
        base = x >> 6           # integer part (frac_bits=6 when no upsample)
        shift = (x & 0x3F) >> 1 # 5-bit fractional weight [0..31]

        for c in range(bw):
            if base < max_base_x:
                a = _above(above_ref, base)
                b = _above(above_ref, base + 1)
                val = (32 - shift) * a + shift * b
                pred[r][c] = (val + 16) >> 5
            else:
                pred[r][c] = _above(above_ref, max_base_x)
            base += 1

        x += dx

    return pred


def _predict_zone2(above_ref, left_ref, dx, dy):
    """
    Zone 2: 90° < angle < 180° (D113, D135, D157). Uses both references.

    For each pixel, project back to above edge first. If the projection
    goes past the corner (base_x < -1), switch to left edge.
    """
    bw, bh = 4, 4
    min_base_x = -1  # -(1 << upsample_above) with upsample=0
    pred = [[0] * 4 for _ in range(4)]

    for r in range(bh):
        for c in range(bw):
            y = r + 1
            x = (c << 6) - y * dx

            base_x = x >> 6  # arithmetic right shift (floor division)
            if base_x >= min_base_x:
                # Use above reference
                shift = (x & 0x3F) >> 1
                a = _above(above_ref, base_x)
                b = _above(above_ref, base_x + 1)
                val = (32 - shift) * a + shift * b
                pred[r][c] = (val + 16) >> 5
            else:
                # Use left reference
                x2 = c + 1
                y2 = (r << 6) - x2 * dy

                base_y = y2 >> 6
                shift = (y2 & 0x3F) >> 1
                a = _left(left_ref, base_y)
                b = _left(left_ref, base_y + 1)
                val = (32 - shift) * a + shift * b
                pred[r][c] = (val + 16) >> 5

    return pred


def _predict_zone3(left_ref, dy):
    """
    Zone 3: angle > 180° (D203). Uses left reference only.
    Mirror of zone 1 but iterates column-major.
    """
    bw, bh = 4, 4
    max_base_y = bw + bh - 1  # = 7
    pred = [[0] * 4 for _ in range(4)]

    y = dy  # starting position for col 0
    for c in range(bw):
        base = y >> 6
        shift = (y & 0x3F) >> 1

        for r in range(bh):
            if base < max_base_y:
                a = _left(left_ref, base)
                b = _left(left_ref, base + 1)
                val = (32 - shift) * a + shift * b
                pred[r][c] = (val + 16) >> 5
            else:
                pred[r][c] = _left(left_ref, max_base_y)
            base += 1

        y += dy

    return pred


def predict_block(mode, above, left, above_left=None,
                  has_above=True, has_left=True,
                  has_above_right=False, has_below_left=False,
                  above_right=None, below_left=None):
    """
    Predict a 4×4 block using the specified AV1 intra prediction mode.

    Args:
        mode: prediction mode (0-8)
        above: list of 4 pixels above the block (or None)
        left: list of 4 pixels left of the block (or None)
        above_left: single pixel at diagonal corner (or None)
        has_above: whether above neighbors are available
        has_left: whether left neighbors are available
        has_above_right: whether top-right extension pixels are real
        has_below_left: whether bottom-left extension pixels are real
        above_right: list of up to 4 top-right extension pixels
        below_left: list of up to 4 bottom-left extension pixels

    Returns:
        4×4 list of predicted pixel values (0-255)
    """
    if mode == DC_PRED:
        return predict_dc(
            above if has_above else None,
            left if has_left else None,
            has_above, has_left
        )

    if mode == V_PRED:
        if has_above and above:
            return predict_v(above)
        return [[128] * 4 for _ in range(4)]

    if mode == H_PRED:
        if has_left and left:
            return predict_h(left)
        return [[128] * 4 for _ in range(4)]

    # Directional modes — need extended references
    above_ref, left_ref = build_ref_pixels(
        above, left, above_left,
        has_above, has_left,
        has_above_right, has_below_left,
        above_right, below_left
    )

    angle = MODE_TO_ANGLE[mode]
    dx = _get_dx(angle)
    dy = _get_dy(angle)

    if 0 < angle < 90:
        return _predict_zone1(above_ref, dx)
    elif 90 < angle < 180:
        return _predict_zone2(above_ref, left_ref, dx, dy)
    elif 180 < angle < 270:
        return _predict_zone3(left_ref, dy)
    else:
        raise ValueError(f"Unexpected angle {angle} for mode {mode}")


def compute_residual(original, prediction):
    """Compute residual = original - prediction for a 4×4 block."""
    return [[original[r][c] - prediction[r][c]
             for c in range(4)] for r in range(4)]


def reconstruct_block(prediction, decoded_residual):
    """Reconstruct = clamp(prediction + decoded_residual, 0, 255)."""
    return [[max(0, min(255, prediction[r][c] + decoded_residual[r][c]))
             for c in range(4)] for r in range(4)]


# ── Self-tests ─────────────────────────────────────────────────────────

if __name__ == '__main__':
    import random

    print("=== Directional Prediction Self-Tests ===\n")

    # Test 1: V_PRED
    above = [100, 120, 140, 160]
    pred = predict_block(V_PRED, above, [50, 60, 70, 80])
    for r in range(4):
        assert pred[r] == above, f"V_PRED row {r}: {pred[r]} != {above}"
    print("PASS: V_PRED copies above row")

    # Test 2: H_PRED
    left = [50, 60, 70, 80]
    pred = predict_block(H_PRED, [100, 120, 140, 160], left)
    for r in range(4):
        assert all(pred[r][c] == left[r] for c in range(4)), \
            f"H_PRED row {r}: {pred[r]}"
    print("PASS: H_PRED copies left column")

    # Test 3: DC_PRED
    above = [100, 100, 100, 100]
    left = [200, 200, 200, 200]
    pred = predict_block(DC_PRED, above, left)
    expected = (400 + 800 + 4) >> 3  # = 150
    assert all(pred[r][c] == expected for r in range(4) for c in range(4)), \
        f"DC_PRED: {pred[0][0]} != {expected}"
    print("PASS: DC_PRED averages neighbors")

    # Test 4: D45_PRED — pred[r][c] = above[r+c+1] for dx=64 (no interp)
    above = [10, 20, 30, 40]
    above_right = [50, 60, 70, 80]
    pred = predict_block(D45_PRED, above, [0, 0, 0, 0], above_left=0,
                         has_above_right=True, above_right=above_right)
    expected_d45 = [
        [20, 30, 40, 50],
        [30, 40, 50, 60],
        [40, 50, 60, 70],
        [50, 60, 70, 80],
    ]
    assert pred == expected_d45, f"D45_PRED:\n{pred}\n!=\n{expected_d45}"
    print("PASS: D45_PRED diagonal from above")

    # Test 5: D135_PRED — should form the reverse diagonal
    above = [10, 20, 30, 40]
    left = [50, 60, 70, 80]
    al = 5
    pred = predict_block(D135_PRED, above, left, above_left=al)
    expected_d135 = [
        [al,      above[0], above[1], above[2]],
        [left[0], al,       above[0], above[1]],
        [left[1], left[0],  al,       above[0]],
        [left[2], left[1],  left[0],  al],
    ]
    assert pred == expected_d135, f"D135_PRED:\n{pred}\n!=\n{expected_d135}"
    print("PASS: D135_PRED reverse diagonal")

    # Test 6: D67_PRED — steeper vertical (dx=27, has interpolation)
    above = [100, 100, 100, 100]  # flat → all predictions should be 100
    pred = predict_block(D67_PRED, above, [0, 0, 0, 0], above_left=100)
    assert all(pred[r][c] == 100 for r in range(4) for c in range(4)), \
        f"D67_PRED flat: {pred}"
    print("PASS: D67_PRED with flat input")

    # Test 7: D203_PRED — mirror of D67 but using left
    left = [100, 100, 100, 100]
    pred = predict_block(D203_PRED, [0, 0, 0, 0], left, above_left=100)
    assert all(pred[r][c] == 100 for r in range(4) for c in range(4)), \
        f"D203_PRED flat: {pred}"
    print("PASS: D203_PRED with flat input")

    # Test 8: D113_PRED — zone 2, mostly vertical tilted left
    # With flat refs, should produce flat output
    above = [128] * 4
    left = [128] * 4
    pred = predict_block(D113_PRED, above, left, above_left=128)
    assert all(pred[r][c] == 128 for r in range(4) for c in range(4)), \
        f"D113_PRED flat: {pred}"
    print("PASS: D113_PRED with flat input")

    # Test 9: D157_PRED — zone 2, mostly horizontal tilted up
    pred = predict_block(D157_PRED, above, left, above_left=128)
    assert all(pred[r][c] == 128 for r in range(4) for c in range(4)), \
        f"D157_PRED flat: {pred}"
    print("PASS: D157_PRED with flat input")

    # Test 10: All modes produce values in [0, 255] for random inputs
    random.seed(42)
    for trial in range(1000):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        above_right = [random.randint(0, 255) for _ in range(4)]
        below_left = [random.randint(0, 255) for _ in range(4)]

        for mode in range(9):
            pred = predict_block(
                mode, above, left, above_left=al,
                has_above_right=True, has_below_left=True,
                above_right=above_right, below_left=below_left
            )
            for r in range(4):
                for c in range(4):
                    assert 0 <= pred[r][c] <= 255, \
                        f"Mode {mode} trial {trial}: pred[{r}][{c}]={pred[r][c]}"
    print("PASS: 1000 random blocks × 9 modes, all values in [0,255]")

    # Test 11: D67 interpolation detail check
    # dx=27, row 0: x=27, base=0, shift=13
    # pred[0][0] = (19*above[0] + 13*above[1] + 16) >> 5
    above = [0, 32]  # pad to 4
    above = above + [0, 0]
    pred = predict_block(D67_PRED, above, [0, 0, 0, 0], above_left=0)
    expected = (19 * 0 + 13 * 32 + 16) >> 5  # = (416 + 16) >> 5 = 432 >> 5 = 13
    assert pred[0][0] == expected, \
        f"D67 interp: pred[0][0]={pred[0][0]} != {expected}"
    print("PASS: D67_PRED interpolation weight verified")

    # Test 12: D203 interpolation detail check (mirror of D67)
    # dy=27, col 0: y=27, base=0, shift=13
    # pred[0][0] = (19*left[0] + 13*left[1] + 16) >> 5
    left = [0, 32, 0, 0]
    pred = predict_block(D203_PRED, [0, 0, 0, 0], left, above_left=0)
    assert pred[0][0] == expected, \
        f"D203 interp: pred[0][0]={pred[0][0]} != {expected}"
    print("PASS: D203_PRED interpolation weight verified")

    print(f"\n=== All directional prediction tests passed ===")

    # Print dx/dy table for reference
    print("\n--- dx/dy Table for Nominal Modes ---")
    print(f"{'Mode':<12} {'Angle':>5} {'Zone':>4} {'dx':>4} {'dy':>4}")
    for mode in range(1, 9):
        angle = MODE_TO_ANGLE[mode]
        dx = _get_dx(angle)
        dy = _get_dy(angle)
        if 0 < angle < 90:
            zone = 1
        elif 90 < angle < 180:
            zone = 2
        elif angle > 180:
            zone = 3
        else:
            zone = 0
        print(f"{MODE_NAMES[mode]:<12} {angle:>5}° {zone:>4} {dx:>4} {dy:>4}")
