"""
golden/coeff_encode.py — Coefficient-to-Symbol Mapping for AV1 Entropy Coding

Converts a 4x4 block of quantized DCT coefficients into a sequence of
(bit, prob) symbols suitable for the bool encoder.

Encoding scheme (MVP — fixed prob=128 for all symbols):

    Scan order: raster (row-major), positions 0..15

    For each position i (0..15):
      1. Emit "has_more" flag:
         - (1, 128) if there are any non-zero coefficients at position >= i
         - (0, 128) otherwise → EOB, stop encoding
      2. Emit "is_nonzero" flag for position i:
         - (1, 128) if coeff[i] != 0
         - (0, 128) if coeff[i] == 0 → move to next position
      3. If nonzero, emit sign:
         - (0, 128) for positive
         - (1, 128) for negative
      4. If nonzero, emit (|coeff| - 1) in unary:
         - (|coeff| - 1) one-bits followed by a zero-bit terminator
         - Capped at MAX_MAG_BITS to limit worst-case symbol count

    Special case: all-zero block → single (0, 128) symbol

This scheme is intentionally simple for the MVP.  A production encoder
would use context-adaptive probabilities and exponential Golomb magnitude
coding.
"""

PROB = 128  # Fixed probability for MVP
MAX_MAG_BITS = 15  # Cap unary magnitude coding


def coeff_block_to_symbols(qblock):
    """Convert a 4x4 quantized coefficient block to a symbol stream.

    Args:
        qblock: 4x4 list of signed integers (quantized coefficients)

    Returns:
        list of (bit, prob) tuples for the bool encoder
    """
    # Flatten to raster order
    flat = []
    for r in range(4):
        for c in range(4):
            flat.append(qblock[r][c])

    # Find last non-zero position (-1 if all zero)
    last_nz = -1
    for i in range(15, -1, -1):
        if flat[i] != 0:
            last_nz = i
            break

    symbols = []

    for i in range(16):
        # 1. has_more flag: are there non-zero coefficients at position >= i?
        has_more = (i <= last_nz)
        symbols.append((1 if has_more else 0, PROB))

        if not has_more:
            break  # EOB

        # 2. is_nonzero flag
        is_nz = (flat[i] != 0)
        symbols.append((1 if is_nz else 0, PROB))

        if not is_nz:
            continue  # zero coefficient, next position

        # 3. sign: 0 = positive, 1 = negative
        symbols.append((0 if flat[i] > 0 else 1, PROB))

        # 4. magnitude - 1, unary coded
        mag_m1 = min(abs(flat[i]) - 1, MAX_MAG_BITS)
        for _ in range(mag_m1):
            symbols.append((1, PROB))
        symbols.append((0, PROB))  # terminator

    return symbols


def symbols_to_coeff_block(symbols):
    """Decode a symbol stream back to a 4x4 coefficient block.

    Inverse of coeff_block_to_symbols, used for verification.

    Args:
        symbols: list of (bit, prob) tuples (prob is ignored for decoding)

    Returns:
        4x4 list of signed integers
    """
    flat = [0] * 16
    idx = 0  # symbol index

    for pos in range(16):
        if idx >= len(symbols):
            break

        # 1. has_more flag
        has_more = symbols[idx][0]
        idx += 1

        if not has_more:
            break  # EOB

        if idx >= len(symbols):
            break

        # 2. is_nonzero flag
        is_nz = symbols[idx][0]
        idx += 1

        if not is_nz:
            flat[pos] = 0
            continue

        if idx >= len(symbols):
            break

        # 3. sign
        sign = symbols[idx][0]
        idx += 1

        # 4. magnitude - 1, unary
        mag_m1 = 0
        while idx < len(symbols) and mag_m1 < MAX_MAG_BITS:
            bit = symbols[idx][0]
            idx += 1
            if bit == 0:
                break  # terminator
            mag_m1 += 1
        else:
            # Hit MAX_MAG_BITS limit; consume terminator if present
            if idx < len(symbols) and mag_m1 == MAX_MAG_BITS:
                idx += 1  # consume the trailing 0

        magnitude = mag_m1 + 1
        flat[pos] = -magnitude if sign else magnitude

    return [flat[r*4:(r+1)*4] for r in range(4)]


# ── Self-tests ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    import random
    from bool_coder import BoolEncoder, BoolDecoder

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. All-zeros block ────────────────────────────────────────────
    print("1. All-zeros block")
    block = [[0]*4 for _ in range(4)]
    syms = coeff_block_to_symbols(block)
    check(syms == [(0, 128)], f"all-zeros: got {syms}")
    recovered = symbols_to_coeff_block(syms)
    check(recovered == block, f"all-zeros roundtrip: {recovered}")

    # ── 2. Single DC=1 ───────────────────────────────────────────────
    print("2. Single DC=1")
    block = [[1, 0, 0, 0], [0]*4, [0]*4, [0]*4]
    syms = coeff_block_to_symbols(block)
    # has_more(1), is_nz(1), sign(0=pos), mag-1=0 → term(0), EOB at pos1(0)
    expected = [(1,128), (1,128), (0,128), (0,128), (0,128)]
    check(syms == expected, f"DC=1: got {syms}")
    recovered = symbols_to_coeff_block(syms)
    check(recovered == block, f"DC=1 roundtrip: {recovered}")

    # ── 3. Single DC=5 ───────────────────────────────────────────────
    print("3. Single DC=5")
    block = [[5, 0, 0, 0], [0]*4, [0]*4, [0]*4]
    syms = coeff_block_to_symbols(block)
    # has_more(1), is_nz(1), sign(0), mag-1=4: 1,1,1,1,0, EOB(0)
    expected = [(1,128), (1,128), (0,128), (1,128),(1,128),(1,128),(1,128),(0,128), (0,128)]
    check(syms == expected, f"DC=5: got {syms}")
    recovered = symbols_to_coeff_block(syms)
    check(recovered == block, f"DC=5 roundtrip: {recovered}")

    # ── 4. Negative coefficient ───────────────────────────────────────
    print("4. Negative DC=-3")
    block = [[-3, 0, 0, 0], [0]*4, [0]*4, [0]*4]
    syms = coeff_block_to_symbols(block)
    # has_more(1), is_nz(1), sign(1=neg), mag-1=2: 1,1,0, EOB(0)
    expected = [(1,128), (1,128), (1,128), (1,128),(1,128),(0,128), (0,128)]
    check(syms == expected, f"DC=-3: got {syms}")
    recovered = symbols_to_coeff_block(syms)
    check(recovered == block, f"DC=-3 roundtrip: {recovered}")

    # ── 5. Zero then nonzero ──────────────────────────────────────────
    print("5. [0, 2, 0, 0] row")
    block = [[0, 2, 0, 0], [0]*4, [0]*4, [0]*4]
    syms = coeff_block_to_symbols(block)
    # pos0: has_more(1), is_nz(0)
    # pos1: has_more(1), is_nz(1), sign(0), mag-1=1: 1,0
    # pos2: EOB(0)
    expected = [(1,128),(0,128), (1,128),(1,128),(0,128),(1,128),(0,128), (0,128)]
    check(syms == expected, f"[0,2,0,0]: got {syms}")
    recovered = symbols_to_coeff_block(syms)
    check(recovered == block, f"[0,2,0,0] roundtrip: {recovered}")

    # ── 6. Full roundtrip tests ───────────────────────────────────────
    print("6. Full encode-decode roundtrip")
    test_blocks = [
        [[0]*4 for _ in range(4)],
        [[1, 0, 0, 0], [0]*4, [0]*4, [0]*4],
        [[-1, 0, 0, 0], [0]*4, [0]*4, [0]*4],
        [[1, 2, 3, 4], [0]*4, [0]*4, [0]*4],
        [[1, -2, 0, 3], [0, 0, -1, 0], [0]*4, [0]*4],
        [[5, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, -2]],
        [[1]*4 for _ in range(4)],  # all ones
    ]
    for i, block in enumerate(test_blocks):
        syms = coeff_block_to_symbols(block)

        # Encode with bool coder
        enc = BoolEncoder()
        for bit, prob in syms:
            enc.encode_bool(bit, prob)
        data = enc.finalize()

        # Decode bool stream
        dec = BoolDecoder(data)
        dec_syms = [(dec.decode_bool(128), 128) for _ in range(len(syms))]
        check(dec_syms == syms, f"block {i}: bool roundtrip symbols match")

        # Reconstruct block from decoded symbols
        recovered = symbols_to_coeff_block(dec_syms)
        check(recovered == block, f"block {i}: expected {block}, got {recovered}")

    # ── 7. Random blocks ─────────────────────────────────────────────
    print("7. Random blocks (1000 trials)")
    random.seed(42)
    rt_ok = 0
    for t in range(1000):
        block = [[random.randint(-10, 10) for _ in range(4)] for _ in range(4)]
        syms = coeff_block_to_symbols(block)

        # Direct symbol roundtrip
        recovered = symbols_to_coeff_block(syms)
        if recovered != block:
            check(False, f"random block {t}: symbol roundtrip failed")
            continue

        # Full bool coder roundtrip
        enc = BoolEncoder()
        for bit, prob in syms:
            enc.encode_bool(bit, prob)
        data = enc.finalize()

        dec = BoolDecoder(data)
        dec_syms = [(dec.decode_bool(128), 128) for _ in range(len(syms))]
        recovered2 = symbols_to_coeff_block(dec_syms)
        check(recovered2 == block, f"random block {t}")
        rt_ok += 1

    print(f"   {rt_ok}/1000 full roundtrips passed")

    # ── Summary ───────────────────────────────────────────────────────
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
