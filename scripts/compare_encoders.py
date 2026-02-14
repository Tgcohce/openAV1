#!/usr/bin/env python3
"""Compare our AV1SymbolEncoder with a reference libaom-style encoder.

The reference encoder uses finite-precision arithmetic with explicit carry
propagation (like libaom's od_ec_enc), while our encoder uses Python's
arbitrary-precision integers. Both should produce identical output.

This helps identify if finalize() has a bug for certain accumulator states.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.av1_entropy import (
    AV1SymbolEncoder, AV1SymbolDecoder,
    CDF_PROB_TOP, EC_PROB_SHIFT, EC_MIN_PROB, update_cdf
)


class ReferenceEncoder:
    """libaom-style Daala EC encoder with finite-precision carry propagation.

    Directly translates libaom's od_ec_enc (aom_dsp/entenc.c).
    Uses a 64-bit accumulator with explicit carry management.
    """

    def __init__(self):
        self.low = 0          # 32-bit accumulator
        self.rng = 0x8000     # 16-bit range (= 32768)
        self.cnt = -9         # bit counter (starts at -9)
        self.offs = 0         # byte position in output buffer
        self.buf = bytearray(1024)
        self.error = False

    def _normalize(self):
        """Shift out completed bytes with carry propagation."""
        low = self.low
        rng = self.rng
        cnt = self.cnt

        d = 15 - (rng.bit_length() - 1) if rng > 0 else 15
        # Shift range and low
        rng <<= d
        low <<= d
        cnt += d

        while cnt >= 0:
            # Extract the byte at position (cnt + 16) in low
            # The carry bit is at position (cnt + 17)
            byte_val = (low >> (cnt + 16)) & 0xFF
            carry = (low >> (cnt + 16 + 8)) & 1

            if carry:
                # Carry propagation
                idx = self.offs - 1
                while idx >= 0 and self.buf[idx] == 0xFF:
                    self.buf[idx] = 0x00
                    idx -= 1
                if idx >= 0:
                    self.buf[idx] += 1

            if self.offs >= len(self.buf):
                self.buf.extend(bytearray(1024))
            self.buf[self.offs] = byte_val & 0xFF
            self.offs += 1

            # Clear the bits we just output
            low &= (1 << (cnt + 16)) - 1
            cnt -= 8

        self.low = low
        self.rng = rng
        self.cnt = cnt

    def _compute_split(self, icdf_val, r, n_minus_1_minus_s):
        return ((r >> 8) * (icdf_val >> EC_PROB_SHIFT) >> 1) + EC_MIN_PROB * n_minus_1_minus_s

    def encode_symbol(self, symbol, cdf, nsyms, do_update=True):
        """Encode a multi-symbol using CDF (cumulative probability format)."""
        r = self.rng
        N = nsyms

        if symbol == 0:
            icdf_0 = CDF_PROB_TOP - cdf[0]
            v = self._compute_split(icdf_0, r, N - 1)
            self.rng = r - v
        else:
            icdf_prev = CDF_PROB_TOP - cdf[symbol - 1]
            u = self._compute_split(icdf_prev, r, N - 1 - (symbol - 1))
            icdf_cur = CDF_PROB_TOP - cdf[symbol]
            v = self._compute_split(icdf_cur, r, N - 1 - symbol)
            self.low += r - u
            self.rng = u - v

        self._normalize()

        if do_update:
            update_cdf(cdf, symbol, nsyms)

    def encode_bool(self, val, f_q15):
        """Encode a boolean at given probability."""
        temp_cdf = [f_q15, CDF_PROB_TOP, 0]
        self.encode_symbol(val, temp_cdf, 2, do_update=False)

    def finalize(self):
        """Finalize and return bytes (libaom's od_ec_enc_done)."""
        # End of stream: output remaining bits
        c = self.cnt
        s = 10 + c
        m = 0x3FFF

        e = ((self.low + m) & ~m) | (m + 1)

        if s <= 0:
            return bytes(self.buf[:self.offs]) if self.offs > 0 else bytes([0, 0])

        # Check for carry from rounding
        carry_bits = e >> (c + 16 + 8)
        if carry_bits:
            idx = self.offs - 1
            while idx >= 0 and self.buf[idx] == 0xFF:
                self.buf[idx] = 0x00
                idx -= 1
            if idx >= 0:
                self.buf[idx] += 1

        n_bytes = self.offs
        while s > 0:
            byte_val = (e >> (c + 16)) & 0xFF
            if n_bytes >= len(self.buf):
                self.buf.extend(bytearray(1024))
            self.buf[n_bytes] = byte_val
            n_bytes += 1

            e &= (1 << (c + 16)) - 1
            s -= 8
            c -= 8

        return bytes(self.buf[:n_bytes])


def compare_encoders(label, symbol_sequence):
    """Encode the same symbol sequence with both encoders, compare output.

    symbol_sequence: list of (symbol, cdf_values, nsyms) tuples.
    cdf_values are the initial CDF values (will be deep-copied for each encoder).
    """
    import copy

    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")

    # Build CDF instances for each encoder
    our_cdfs = [list(cdf) for _, cdf, _ in symbol_sequence]
    ref_cdfs = [list(cdf) for _, cdf, _ in symbol_sequence]

    our_enc = AV1SymbolEncoder()
    ref_enc = ReferenceEncoder()

    for i, (sym, _, nsyms) in enumerate(symbol_sequence):
        # Check states match before encoding
        if our_enc.range != ref_enc.rng:
            print(f"  RANGE MISMATCH at step {i}: ours={our_enc.range} ref={ref_enc.rng}")

        our_enc.encode_symbol(sym, our_cdfs[i], nsyms)
        ref_enc.encode_symbol(sym, ref_cdfs[i], nsyms)

    # Compare internal states
    print(f"  Our encoder:  low={our_enc.low} range={our_enc.range} nbits={our_enc.nbits}")
    print(f"  Ref encoder:  low={ref_enc.low} range={ref_enc.rng} cnt={ref_enc.cnt} offs={ref_enc.offs}")

    our_data = our_enc.finalize()
    ref_data = ref_enc.finalize()

    print(f"  Our output ({len(our_data)} bytes): {' '.join('%02x' % b for b in our_data)}")
    print(f"  Ref output ({len(ref_data)} bytes): {' '.join('%02x' % b for b in ref_data)}")

    if our_data == ref_data:
        print(f"  ✓ MATCH")
    else:
        print(f"  ✗ MISMATCH!")
        # Find first differing byte
        for i in range(max(len(our_data), len(ref_data))):
            ob = our_data[i] if i < len(our_data) else None
            rb = ref_data[i] if i < len(ref_data) else None
            if ob != rb:
                print(f"    First diff at byte {i}: ours=0x{ob:02x} ref=0x{rb:02x}" if ob is not None and rb is not None else f"    Length differs at byte {i}")
                break

    # Verify our output decodes correctly
    try:
        dec = AV1SymbolDecoder(our_data)
        decoded_cdfs = [list(cdf) for _, cdf, _ in symbol_sequence]
        for i, (expected_sym, _, nsyms) in enumerate(symbol_sequence):
            got = dec.decode_symbol(decoded_cdfs[i], nsyms)
            if got != expected_sym:
                print(f"  DECODE ERROR at step {i}: expected {expected_sym}, got {got}")
                break
        else:
            print(f"  ✓ Our output decodes correctly")
    except Exception as e:
        print(f"  DECODE ERROR: {e}")

    return our_data == ref_data


# ── Test Cases ──────────────────────────────────────────────────

# First, reproduce the EXACT symbol sequences from the full tile encoding
# For a 4x4 frame with a single non-zero coefficient block at (0,0)

from golden.av1_coeff import SCAN_4X4_2D

def get_full_tile_symbols(qcoeffs, qindex=100):
    """Get the full symbol sequence for a 4x4 tile encoding.

    Returns list of (symbol, cdf, nsyms) tuples.
    """
    from golden.av1_tile import encode_real_tile, AV1TileEncoder
    import copy

    # We need to trace the encoder. Create a tracing encoder.
    symbols = []

    class TracingEncoder:
        def __init__(self):
            self.real_enc = AV1SymbolEncoder()
            self.symbols = []

        def encode_symbol(self, sym, cdf, nsyms, update=True):
            self.symbols.append(('sym', sym, list(cdf), nsyms))
            return self.real_enc.encode_symbol(sym, cdf, nsyms, update)

        def encode_bool(self, val, f_q15, cdf=None):
            if cdf is not None:
                self.symbols.append(('sym', val, list(cdf), 2))
            else:
                self.symbols.append(('bool', val, f_q15))
            return self.real_enc.encode_bool(val, f_q15, cdf)

        def encode_bool_adapt(self, bit, cdf, offset=0):
            self.symbols.append(('bool_adapt', bit, list(cdf), offset))
            return self.real_enc.encode_bool_adapt(bit, cdf, offset)

        def encode_literal(self, value, bits):
            return self.real_enc.encode_literal(value, bits)

        def finalize(self):
            return self.real_enc.finalize()

    # Monkey-patch the tile encoder
    encoder = AV1TileEncoder(4, 4, qindex)
    tracer = TracingEncoder()
    # Replace the encoder in the tile encoder AND the coeff writer
    encoder.enc = tracer
    encoder.coeff_writer.enc = tracer

    block_coeffs = {(0, 0): list(qcoeffs)}
    mi_cols = encoder.mi_cols
    mi_rows = encoder.mi_rows
    block_data = {}
    for r in range(mi_rows):
        for c in range(mi_cols):
            if (r, c) in block_coeffs:
                qc = block_coeffs[(r, c)]
                skip = 1 if all(q == 0 for q in qc) else 0
                block_data[(r, c)] = (skip, qc)
            else:
                block_data[(r, c)] = (1, None)

    encoder._process_partition(0, 0, 4, block_data)
    tile_data = tracer.finalize()

    return tracer.symbols, tile_data


def replay_with_ref_encoder(symbols, label):
    """Replay a traced symbol sequence with the reference encoder and compare."""
    import copy

    our_enc = AV1SymbolEncoder()
    ref_enc = ReferenceEncoder()

    our_cdfs = []
    ref_cdfs = []

    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")

    for i, entry in enumerate(symbols):
        if entry[0] == 'sym':
            _, sym, cdf_snapshot, nsyms = entry
            our_cdf = list(cdf_snapshot)
            ref_cdf = list(cdf_snapshot)

            # Check range before encoding
            if our_enc.range != ref_enc.rng:
                print(f"  RANGE MISMATCH before step {i}: ours={our_enc.range} ref={ref_enc.rng}")

            our_enc.encode_symbol(sym, our_cdf, nsyms)
            ref_enc.encode_symbol(sym, ref_cdf, nsyms)

        elif entry[0] == 'bool':
            _, val, prob = entry

            if our_enc.range != ref_enc.rng:
                print(f"  RANGE MISMATCH before step {i}: ours={our_enc.range} ref={ref_enc.rng}")

            our_enc.encode_bool(val, prob)
            ref_enc.encode_bool(val, prob)

        elif entry[0] == 'bool_adapt':
            _, bit, cdf_snapshot, offset = entry
            # For bool_adapt, the encoder uses a different split formula
            # Let's just use encode_bool for the reference since bool_adapt
            # should produce the same arithmetic operations
            print(f"  WARNING: bool_adapt at step {i} - skipping reference comparison")
            our_cdf = list(cdf_snapshot)
            our_enc.encode_bool_adapt(bit, our_cdf, offset)
            # Reference: approximate with encode_bool using the CDF value
            ref_enc.encode_bool(bit, cdf_snapshot[offset])  # Not exact but close

    our_data = our_enc.finalize()
    ref_data = ref_enc.finalize()

    print(f"  Symbols: {len(symbols)}")
    print(f"  Our final state:  low={our_enc.low} range={our_enc.range} nbits={our_enc.nbits}")
    print(f"  Ref final state:  low={ref_enc.low} range={ref_enc.rng} cnt={ref_enc.cnt} offs={ref_enc.offs}")
    print(f"  Our output ({len(our_data)} bytes): {' '.join('%02x' % b for b in our_data)}")
    print(f"  Ref output ({len(ref_data)} bytes): {' '.join('%02x' % b for b in ref_data)}")

    if our_data == ref_data:
        print(f"  MATCH")
    else:
        print(f"  *** MISMATCH! ***")
        for i in range(max(len(our_data), len(ref_data))):
            ob = our_data[i] if i < len(our_data) else None
            rb = ref_data[i] if i < len(ref_data) else None
            if ob != rb:
                print(f"    First diff at byte {i}: ours={ob:#04x if ob is not None else 'N/A'} ref={rb:#04x if rb is not None else 'N/A'}")
                break

    # Verify roundtrip with our decoder
    try:
        dec = AV1SymbolDecoder(our_data)
        for i, entry in enumerate(symbols):
            if entry[0] == 'sym':
                _, expected, cdf_snapshot, nsyms = entry
                dec_cdf = list(cdf_snapshot)
                got = dec.decode_symbol(dec_cdf, nsyms)
                if got != expected:
                    print(f"  DECODE ERROR at step {i}: expected {expected}, got {got}")
                    break
            elif entry[0] == 'bool':
                _, expected, prob = entry
                got = dec.decode_bool(prob)
                if got != expected:
                    print(f"  DECODE ERROR at step {i}: expected {expected}, got {got}")
                    break
        else:
            print(f"  Roundtrip OK")
    except Exception as e:
        print(f"  DECODE ERROR: {e}")

    return our_data, ref_data


# ── Run Tests ──────────────────────────────────────────────────

# Test 1: Simple binary symbols
print("Test 1: Simple binary symbols")
cdf = [16384, 32768, 0]
compare_encoders("Binary sym=0", [(0, list(cdf), 2)])
compare_encoders("Binary sym=1", [(1, list(cdf), 2)])

# Test 2: Full tile encoding for PASSING case (EOB=3)
print("\n\nTest 2: Full tile for EOB=3 (PASS case)")
qc3 = [3] + [0]*15; qc3[SCAN_4X4_2D[2]] = 1
symbols3, tile3 = get_full_tile_symbols(qc3)
print(f"  Tile data: {' '.join('%02x' % b for b in tile3)}")
our3, ref3 = replay_with_ref_encoder(symbols3, "EOB=3 full tile replay")

# Test 3: Full tile encoding for FAILING case (EOB=4)
print("\n\nTest 3: Full tile for EOB=4 (FAIL case)")
qc4 = [3] + [0]*15; qc4[SCAN_4X4_2D[3]] = 1
symbols4, tile4 = get_full_tile_symbols(qc4)
print(f"  Tile data: {' '.join('%02x' % b for b in tile4)}")
our4, ref4 = replay_with_ref_encoder(symbols4, "EOB=4 full tile replay")

# Test 4: DC=3, AC=4 (PASS) vs DC=3, AC=5 (FAIL)
print("\n\nTest 4: DC=3 AC=4 (PASS) vs DC=3 AC=5 (FAIL)")
sym_ac4, tile_ac4 = get_full_tile_symbols([3, 4] + [0]*14)
sym_ac5, tile_ac5 = get_full_tile_symbols([3, 5] + [0]*14)
_, ref_ac4 = replay_with_ref_encoder(sym_ac4, "DC=3 AC=4 full tile")
_, ref_ac5 = replay_with_ref_encoder(sym_ac5, "DC=3 AC=5 full tile")
