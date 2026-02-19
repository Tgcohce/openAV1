"""
AV1 Intra Mode Decision — SAD-based heuristic for 4×4 blocks.

Tries available prediction modes and picks the one with lowest
Sum of Absolute Differences (SAD) against the original block.

This is a simple encoder-side heuristic, NOT full rate-distortion
optimization. Produces valid AV1 bitstreams with reasonable mode choices.
"""

from golden.directional_pred import (
    DC_PRED, V_PRED, H_PRED, D45_PRED, D135_PRED,
    D113_PRED, D157_PRED, D203_PRED, D67_PRED,
    MODE_NAMES, predict_block
)


def sad_4x4(block_a, block_b):
    """Sum of Absolute Differences for two 4×4 blocks."""
    total = 0
    for r in range(4):
        for c in range(4):
            total += abs(block_a[r][c] - block_b[r][c])
    return total


def choose_best_mode(original, above, left, above_left=None,
                     has_above=True, has_left=True,
                     has_above_right=False, has_below_left=False,
                     above_right=None, below_left=None):
    """
    Try available prediction modes, return the one with lowest SAD.

    Args:
        original: 4×4 block of original pixel values
        above, left, above_left: neighbor reference pixels
        has_above, has_left: neighbor availability flags
        has_above_right, has_below_left: extension availability
        above_right, below_left: extension pixels

    Returns:
        (best_mode, best_prediction, best_sad)
    """
    # Build list of candidate modes based on neighbor availability
    candidates = [DC_PRED]  # always available

    if has_above:
        candidates.append(V_PRED)
        candidates.append(D45_PRED)
        candidates.append(D67_PRED)

    if has_left:
        candidates.append(H_PRED)
        candidates.append(D203_PRED)

    if has_above and has_left:
        candidates.append(D135_PRED)
        candidates.append(D113_PRED)
        candidates.append(D157_PRED)

    best_mode = DC_PRED
    best_pred = None
    best_sad = 1 << 30  # infinity

    for mode in candidates:
        pred = predict_block(
            mode, above, left, above_left,
            has_above, has_left,
            has_above_right, has_below_left,
            above_right, below_left
        )
        s = sad_4x4(original, pred)
        if s < best_sad:
            best_sad = s
            best_mode = mode
            best_pred = pred

    return best_mode, best_pred, best_sad


# ── Self-tests ─────────────────────────────────────────────────────────

if __name__ == '__main__':
    import random

    print("=== Mode Decision Self-Tests ===\n")

    # Test 1: Flat block -> DC_PRED should win (or tie)
    flat = [[100] * 4 for _ in range(4)]
    above = [100, 100, 100, 100]
    left = [100, 100, 100, 100]
    mode, pred, sad = choose_best_mode(flat, above, left, above_left=100)
    assert sad == 0, f"Flat block SAD={sad}"
    print(f"PASS: Flat block -> {MODE_NAMES[mode]} (SAD=0)")

    # Test 2: Vertical gradient -> V_PRED should win
    above = [50, 100, 150, 200]
    left = [125, 125, 125, 125]  # average of above
    vert = [[50, 100, 150, 200]] * 4  # repeated above row
    mode, pred, sad = choose_best_mode(vert, above, left, above_left=50)
    assert mode == V_PRED, f"Vertical gradient: {MODE_NAMES[mode]} (expected V_PRED)"
    assert sad == 0, f"V_PRED SAD={sad}"
    print(f"PASS: Vertical gradient -> V_PRED (SAD=0)")

    # Test 3: Horizontal gradient -> H_PRED should win
    left = [50, 100, 150, 200]
    above = [125, 125, 125, 125]
    horiz = [[left[r]] * 4 for r in range(4)]
    mode, pred, sad = choose_best_mode(horiz, above, left, above_left=50)
    assert mode == H_PRED, f"Horizontal gradient: {MODE_NAMES[mode]} (expected H_PRED)"
    assert sad == 0, f"H_PRED SAD={sad}"
    print(f"PASS: Horizontal gradient -> H_PRED (SAD=0)")

    # Test 4: 45° diagonal -> D45_PRED should win
    # D45 predicts: pred[r][c] = above[r+c+1]
    above = [10, 20, 30, 40]
    above_right = [50, 60, 70, 80]
    diag45 = [
        [20, 30, 40, 50],
        [30, 40, 50, 60],
        [40, 50, 60, 70],
        [50, 60, 70, 80],
    ]
    mode, pred, sad = choose_best_mode(
        diag45, above, [0, 0, 0, 0], above_left=0,
        has_above_right=True, above_right=above_right
    )
    assert mode == D45_PRED, f"D45 diagonal: {MODE_NAMES[mode]} (expected D45_PRED)"
    assert sad == 0, f"D45 SAD={sad}"
    print(f"PASS: 45° diagonal -> D45_PRED (SAD=0)")

    # Test 5: 135° diagonal -> D135_PRED should win
    above = [10, 20, 30, 40]
    left = [50, 60, 70, 80]
    al = 5
    diag135 = [
        [al,  10, 20, 30],
        [50,  al, 10, 20],
        [60,  50, al, 10],
        [70,  60, 50, al],
    ]
    mode, pred, sad = choose_best_mode(diag135, above, left, above_left=al)
    assert mode == D135_PRED, f"D135 diagonal: {MODE_NAMES[mode]} (expected D135_PRED)"
    assert sad == 0, f"D135 SAD={sad}"
    print(f"PASS: 135° diagonal -> D135_PRED (SAD=0)")

    # Test 6: Corner block (no neighbors) -> DC_PRED only candidate
    corner = [[128] * 4 for _ in range(4)]
    mode, pred, sad = choose_best_mode(
        corner, None, None, has_above=False, has_left=False
    )
    assert mode == DC_PRED, f"Corner: {MODE_NAMES[mode]}"
    print(f"PASS: Corner block (no neighbors) -> DC_PRED")

    # Test 7: Random blocks — verify mode decision always returns valid mode
    random.seed(42)
    mode_counts = {m: 0 for m in range(9)}
    for trial in range(500):
        original = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        ar = [random.randint(0, 255) for _ in range(4)]
        bl = [random.randint(0, 255) for _ in range(4)]

        mode, pred, sad = choose_best_mode(
            original, above, left, above_left=al,
            has_above_right=True, has_below_left=True,
            above_right=ar, below_left=bl
        )
        assert 0 <= mode <= 8, f"Invalid mode {mode}"
        assert sad >= 0, f"Negative SAD {sad}"
        assert pred is not None
        mode_counts[mode] += 1

    print(f"PASS: 500 random blocks, mode distribution:")
    for m in range(9):
        pct = mode_counts[m] / 5.0
        bar = '#' * int(pct)
        print(f"  {MODE_NAMES[m]:<12}: {mode_counts[m]:>3} ({pct:5.1f}%) {bar}")

    print(f"\n=== All mode decision tests passed ===")
