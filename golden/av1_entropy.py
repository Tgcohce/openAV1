"""
golden/av1_entropy.py — AV1-Compatible Arithmetic Entropy Coder

Implements the Daala EC arithmetic coder used by AV1, matching the spec
(Section 8.2/8.3) and libaom/dav1d implementations.

Key parameters:
  - EC_PROB_SHIFT = 6   (reduces CDF precision during split computation)
  - EC_MIN_PROB   = 4   (minimum probability per symbol interval)
  - CDF_PROB_BITS = 15  (CDF values are Q15)
  - CDF_PROB_TOP  = 32768 (= 1 << 15)
  - Range starts at 32768 (= 1 << 15)

CDF format (spec convention):
  - cdf[0..N-2]: cumulative probabilities (Q15)
  - cdf[N-1] = 32768 (always)
  - cdf[N]: adaptation count (0..32)

Split formula (for symbol s with N total symbols):
  f = CDF_PROB_TOP - cdf[s]
  split(s) = ((range >> 8) * (f >> 6) >> 1) + 4 * (N - 1 - s)
"""

import math

# ── Constants ───────────────────────────────────────────────────────

EC_PROB_SHIFT = 6
EC_MIN_PROB   = 4
CDF_PROB_BITS = 15
CDF_PROB_TOP  = 1 << CDF_PROB_BITS   # 32768


def floor_log2(x):
    """Floor of log2(x) for positive integer x."""
    assert x > 0
    return x.bit_length() - 1


# ── CDF Utilities ───────────────────────────────────────────────────

def make_cdf(probs):
    """Create a CDF array from a list of unnormalized probabilities.

    The CDF is in the spec's format: cumulative Q15 values, last entry = 32768,
    followed by a count element (initially 0).

    Args:
        probs: list of N positive integers (relative weights)

    Returns:
        list of N+1 integers: [cdf[0], cdf[1], ..., cdf[N-1]=32768, count=0]
    """
    N = len(probs)
    total = sum(probs)
    cdf = []
    cumulative = 0
    for i in range(N - 1):
        cumulative += probs[i]
        cdf.append((cumulative * CDF_PROB_TOP + total // 2) // total)
    cdf.append(CDF_PROB_TOP)  # cdf[N-1] = 32768
    cdf.append(0)             # count
    return cdf


def uniform_cdf(n):
    """Create a uniform CDF for n symbols.

    Returns: list of n+1 integers
    """
    cdf = []
    for i in range(n - 1):
        cdf.append(((i + 1) * CDF_PROB_TOP + n // 2) // n)
    cdf.append(CDF_PROB_TOP)
    cdf.append(0)
    return cdf


def bool_cdf(prob_q15=None):
    """Create a 2-symbol CDF for boolean coding.

    Args:
        prob_q15: Q15 probability of symbol 0. Default: 16384 (50%)

    Returns: CDF [prob, 32768, count]
    """
    if prob_q15 is None:
        prob_q15 = CDF_PROB_TOP >> 1  # 16384
    return [prob_q15, CDF_PROB_TOP, 0]


# ── CDF Adaptation ──────────────────────────────────────────────────

def update_cdf(cdf, symbol, nsyms):
    """Update CDF after coding a symbol (AV1 spec Section 8.3.4).

    Modifies cdf in-place.

    Args:
        cdf:    CDF array of length nsyms + 1
        symbol: the coded symbol (0..nsyms-1)
        nsyms:  number of possible symbols
    """
    N = nsyms
    count = cdf[N]

    rate = 3 + (1 if count > 15 else 0) + (1 if count > 31 else 0) + \
           min(floor_log2(N) if N > 1 else 0, 2)

    tmp = 0
    for i in range(N - 1):
        if i == symbol:
            tmp = CDF_PROB_TOP
        if tmp < cdf[i]:
            cdf[i] -= (cdf[i] - tmp) >> rate
        else:
            cdf[i] += (tmp - cdf[i]) >> rate

    if count < 32:
        cdf[N] = count + 1


# ── Encoder ─────────────────────────────────────────────────────────

class AV1SymbolEncoder:
    """AV1-compatible arithmetic encoder (Daala EC).

    Produces byte sequences decodable by AV1 decoders (ffmpeg, dav1d).

    The encoder uses Python's arbitrary-precision integers for the accumulator,
    avoiding the carry propagation complexity of the C implementation.

    Usage::

        enc = AV1SymbolEncoder()
        cdf = [16384, 32768, 0]  # 50/50 binary CDF
        enc.encode_symbol(1, cdf, 2)
        data = enc.finalize()
    """

    def __init__(self):
        self.low = 0           # Accumulated value (arbitrary precision)
        self.range = CDF_PROB_TOP  # 32768, renormalized to [32768, 65535]
        self.nbits = 0         # Total renormalization shift count

    def _compute_split(self, icdf_val, r, N_minus_1_minus_s):
        """Compute a split point using the AV1 spec formula.

        split = ((r >> 8) * (icdf_val >> 6) >> 1) + 4 * (N - 1 - s)
        """
        return ((r >> 8) * (icdf_val >> EC_PROB_SHIFT) >> (7 - EC_PROB_SHIFT)) + \
               EC_MIN_PROB * N_minus_1_minus_s

    def encode_symbol(self, symbol, cdf, nsyms, update=True):
        """Encode a symbol using a CDF.

        Args:
            symbol: symbol to encode (0..nsyms-1)
            cdf:    CDF array [cdf[0], ..., cdf[N-1]=32768, count]
            nsyms:  number of symbols
            update: if True, update CDF after encoding
        """
        assert 0 <= symbol < nsyms, f"symbol {symbol} out of range [0, {nsyms})"
        r = self.range
        N = nsyms

        if symbol == 0:
            # Upper interval: [split(0), range)
            icdf_0 = CDF_PROB_TOP - cdf[0]
            v = self._compute_split(icdf_0, r, N - 1)
            # low unchanged (we're in the upper part)
            self.range = r - v
        else:
            # Compute u = split(symbol-1) and v = split(symbol)
            icdf_prev = CDF_PROB_TOP - cdf[symbol - 1]
            u = self._compute_split(icdf_prev, r, N - 1 - (symbol - 1))
            icdf_cur = CDF_PROB_TOP - cdf[symbol]
            v = self._compute_split(icdf_cur, r, N - 1 - symbol)
            self.low += r - u
            self.range = u - v

        # Normalize: shift until bit 15 of range is set
        bits = 15 - floor_log2(self.range)
        self.range <<= bits
        self.low <<= bits
        self.nbits += bits

        # CDF adaptation
        if update:
            update_cdf(cdf, symbol, nsyms)

    def encode_bool(self, val, f_q15, cdf=None):
        """Encode a boolean symbol.

        Args:
            val:    0 or 1
            f_q15:  Q15 probability of val=0 (not used if cdf is provided)
            cdf:    optional CDF array; if None, a temporary one is created
        """
        if cdf is not None:
            self.encode_symbol(val, cdf, 2, update=True)
        else:
            # No CDF adaptation for raw bools (spec says implementations can
            # omit the update for read_bool since the CDF is reconstructed
            # each time)
            temp_cdf = [f_q15, CDF_PROB_TOP, 0]
            self.encode_symbol(val, temp_cdf, 2, update=False)

    def encode_bool_adapt(self, bit, cdf, offset=0):
        """Encode a boolean using dav1d's decode_bool_adapt convention.

        This matches dav1d's dav1d_msac_decode_bool_adapt(), which is used
        for 2-way partition decisions when the block partially extends
        beyond the frame boundary.

        The split is computed as:
            vw = ((range >> 8) * (cdf[offset] >> EC_PROB_SHIFT) >> 1) + EC_MIN_PROB

        Note: this uses the CDF value DIRECTLY (not inverted like encode_symbol).

        Args:
            bit:    0 or 1 (0 = first option, 1 = second option)
            cdf:    array containing the boolean CDF at [offset] and count at [offset+1]
            offset: index into cdf array (default 0)
        """
        assert bit in (0, 1)
        r = self.range
        f = cdf[offset] >> EC_PROB_SHIFT
        vw = ((r >> 8) * f >> 1) + EC_MIN_PROB

        if bit == 1:
            # Upper interval: [vw, range) — dav1d: dif >= v -> ret=1
            self.range = r - vw
        else:
            # Lower interval: [0, vw) — dav1d: dif < v -> ret=0
            self.low += r - vw
            self.range = vw

        # Normalize
        bits_shift = 15 - floor_log2(self.range)
        self.range <<= bits_shift
        self.low <<= bits_shift
        self.nbits += bits_shift

        # Bool-specific CDF adaptation (matches dav1d's decode_bool_adapt)
        count = cdf[offset + 1]
        rate = 4 + (count >> 4)
        if bit:
            cdf[offset] -= (cdf[offset] - (1 << 5)) >> rate
        else:
            cdf[offset] += ((CDF_PROB_TOP - (1 << 5) - cdf[offset]) >> rate)
        if count < 32:
            cdf[offset + 1] = count + 1

    def encode_literal(self, value, bits):
        """Encode a multi-bit literal using read_bool (prob = 16384 = 50%)."""
        for i in range(bits - 1, -1, -1):
            self.encode_bool((value >> i) & 1, CDF_PROB_TOP >> 1)

    def finalize(self):
        """Finalize encoding and return the compressed byte sequence.

        Matches libaom's od_ec_enc_done() output format, which is what
        dav1d's MSAC decoder (ctx_refill + decode) expects.

        The algorithm:
          1. Convert accumulated state to libaom's cnt convention:
             cnt = nbits - 9  (libaom starts cnt at -9)
          2. Round up 'low' to produce a minimal-length output:
             e = ((low + 0x3FFF) & ~0x3FFF) | 0x4000
          3. Output ceil((10 + cnt) / 8) bytes from 'e', MSB-first,
             with carry propagation.

        The rounding ensures the output is the minimum number of bytes
        that will decode correctly regardless of trailing bits.
        """
        l = self.low
        c = self.nbits - 9  # Convert to libaom's cnt convention

        s = 10 + c          # Total bits to output
        m = 0x3FFF
        e = ((l + m) & ~m) | (m + 1)

        if s <= 0:
            # Nothing to output (no symbols encoded)
            return bytes([0, 0])

        # Output bytes with carry propagation
        n = (1 << (c + 16)) - 1
        result = bytearray()

        while s > 0:
            byte_val = (e >> (c + 16)) & 0xFFFF
            result.append(byte_val & 0xFF)

            if byte_val & 0x100:
                # Carry propagation: increment previous bytes
                for i in range(len(result) - 2, -1, -1):
                    result[i] = (result[i] + 1) & 0xFF
                    if result[i] != 0:
                        break

            e &= n
            s -= 8
            c -= 8
            n >>= 8

        return bytes(result)


# ── Decoder ─────────────────────────────────────────────────────────

class AV1SymbolDecoder:
    """AV1-compatible arithmetic decoder (matching spec Section 8.2).

    Used for verification — must decode what AV1SymbolEncoder produces.
    """

    def __init__(self, data, size=None):
        """Initialize the symbol decoder.

        Args:
            data: bytes to decode
            size: number of bytes to read (default: len(data))
        """
        if size is None:
            size = len(data)
        self._data = bytearray(data)
        self._bit_pos = 0

        num_bits = min(size * 8, 15)
        buf = self._read_f_bits(num_bits)
        padded_buf = buf << (15 - num_bits)
        self.value = 0x7FFF ^ padded_buf
        self.range = CDF_PROB_TOP   # 32768
        self.max_bits = size * 8 - 15

    def _read_f_bits(self, n):
        """Read n bits from the bitstream, MSB first."""
        val = 0
        for _ in range(n):
            byte_idx = self._bit_pos >> 3
            bit_idx = 7 - (self._bit_pos & 7)
            if byte_idx < len(self._data):
                val = (val << 1) | ((self._data[byte_idx] >> bit_idx) & 1)
            else:
                val <<= 1
            self._bit_pos += 1
        return val

    def decode_symbol(self, cdf, nsyms, update=True):
        """Decode a symbol using the AV1 spec algorithm.

        Args:
            cdf:    CDF array [cdf[0], ..., cdf[N-1]=32768, count]
            nsyms:  number of symbols
            update: if True, update CDF after decoding

        Returns: decoded symbol (0..nsyms-1)
        """
        r = self.range
        cur = r
        symbol = -1
        N = nsyms

        while True:
            symbol += 1
            prev = cur
            f = CDF_PROB_TOP - cdf[symbol]
            cur = ((r >> 8) * (f >> EC_PROB_SHIFT) >> (7 - EC_PROB_SHIFT)) + \
                  EC_MIN_PROB * (N - symbol - 1)
            if self.value >= cur:
                break

        self.range = prev - cur
        self.value -= cur

        # Normalize
        bits = 15 - floor_log2(self.range)
        self.range <<= bits
        num_bits = min(bits, max(0, self.max_bits))
        new_data = self._read_f_bits(num_bits)
        padded_data = new_data << (bits - num_bits)
        self.value = padded_data ^ (((self.value + 1) << bits) - 1)
        self.max_bits -= bits

        # CDF adaptation
        if update:
            update_cdf(cdf, symbol, nsyms)

        return symbol

    def decode_bool(self, f_q15, cdf=None):
        """Decode a boolean symbol."""
        if cdf is not None:
            return self.decode_symbol(cdf, 2, update=True)
        else:
            temp_cdf = [f_q15, CDF_PROB_TOP, 0]
            return self.decode_symbol(temp_cdf, 2, update=False)

    def decode_literal(self, bits):
        """Decode a multi-bit literal."""
        value = 0
        for _ in range(bits):
            value = (value << 1) | self.decode_bool(CDF_PROB_TOP >> 1)
        return value


# ── Self-tests ──────────────────────────────────────────────────────

if __name__ == "__main__":
    import random
    import copy

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. CDF construction ──
    print("1. CDF construction")
    cdf = make_cdf([1, 1])    # 50/50
    check(cdf[0] == 16384, f"50/50 cdf[0]: {cdf[0]}")
    check(cdf[1] == 32768, f"50/50 cdf[1]: {cdf[1]}")
    check(cdf[2] == 0, "count = 0")

    cdf = uniform_cdf(4)
    check(len(cdf) == 5, f"4-sym CDF length: {len(cdf)}")
    check(cdf[3] == 32768, f"last entry: {cdf[3]}")

    # ── 2. CDF update ──
    print("2. CDF update")
    cdf = [16384, 32768, 0]   # 50/50 binary
    update_cdf(cdf, 0, 2)     # Observed symbol 0
    check(cdf[0] > 16384, f"cdf[0] after seeing 0: {cdf[0]} (should increase)")
    check(cdf[2] == 1, f"count after 1 update: {cdf[2]}")

    cdf2 = [16384, 32768, 0]
    for _ in range(10):
        update_cdf(cdf2, 0, 2)
    check(cdf2[0] > cdf[0], f"cdf[0] after 10x symbol 0: {cdf2[0]}")

    # ── 3. Single-symbol roundtrip ──
    print("3. Single-symbol roundtrip (no CDF update)")
    for sym in range(2):
        for prob in [4096, 8192, 16384, 24576, 28672]:
            enc = AV1SymbolEncoder()
            enc.encode_bool(sym, prob)
            data = enc.finalize()
            dec = AV1SymbolDecoder(data)
            got = dec.decode_bool(prob)
            check(got == sym, f"bool sym={sym} prob={prob}: got {got}")

    # ── 4. Multi-symbol roundtrip ──
    print("4. Multi-symbol CDF roundtrip")
    for nsyms in [2, 3, 4, 8]:
        for trial in range(5):
            cdf_enc = uniform_cdf(nsyms)
            cdf_dec = uniform_cdf(nsyms)

            enc = AV1SymbolEncoder()
            symbols = [trial % nsyms, (trial + 1) % nsyms, 0, nsyms - 1]
            for s in symbols:
                enc.encode_symbol(s, cdf_enc, nsyms)

            data = enc.finalize()
            dec = AV1SymbolDecoder(data)
            for i, expected in enumerate(symbols):
                got = dec.decode_symbol(cdf_dec, nsyms)
                check(got == expected,
                      f"nsyms={nsyms} trial={trial} sym[{i}]: "
                      f"expected {expected}, got {got}")

    # ── 5. Boolean sequence roundtrip ──
    print("5. Boolean sequence roundtrip (uniform prob)")
    for length in [1, 5, 10, 50, 100]:
        random.seed(length)
        bits = [random.randint(0, 1) for _ in range(length)]
        enc = AV1SymbolEncoder()
        for b in bits:
            enc.encode_bool(b, CDF_PROB_TOP >> 1)
        data = enc.finalize()
        dec = AV1SymbolDecoder(data)
        decoded = [dec.decode_bool(CDF_PROB_TOP >> 1) for _ in range(length)]
        check(decoded == bits, f"bool seq length={length}")

    # ── 6. CDF-adapted roundtrip ──
    print("6. CDF-adapted roundtrip")
    random.seed(42)
    for trial in range(20):
        nsyms = random.randint(2, 8)
        length = random.randint(5, 50)
        symbols = [random.randint(0, nsyms - 1) for _ in range(length)]

        cdf_enc = uniform_cdf(nsyms)
        cdf_dec = uniform_cdf(nsyms)

        enc = AV1SymbolEncoder()
        for s in symbols:
            enc.encode_symbol(s, cdf_enc, nsyms)

        data = enc.finalize()
        dec = AV1SymbolDecoder(data)
        decoded = []
        for _ in range(length):
            decoded.append(dec.decode_symbol(cdf_dec, nsyms))

        check(decoded == symbols,
              f"trial {trial}: nsyms={nsyms} length={length}")

    # ── 7. Literal roundtrip ──
    print("7. Literal roundtrip")
    for val in [0, 1, 42, 127, 128, 255]:
        enc = AV1SymbolEncoder()
        enc.encode_literal(val, 8)
        data = enc.finalize()
        dec = AV1SymbolDecoder(data)
        got = dec.decode_literal(8)
        check(got == val, f"literal {val}: got {got}")

    # ── 8. Long random sequence with adaptation ──
    print("8. Long sequence (500 symbols, 4-sym CDF, adapted)")
    random.seed(999)
    nsyms = 4
    length = 500
    symbols = [random.randint(0, nsyms - 1) for _ in range(length)]

    cdf_enc = uniform_cdf(nsyms)
    cdf_dec = uniform_cdf(nsyms)

    enc = AV1SymbolEncoder()
    for s in symbols:
        enc.encode_symbol(s, cdf_enc, nsyms)
    data = enc.finalize()

    dec = AV1SymbolDecoder(data)
    decoded = [dec.decode_symbol(cdf_dec, nsyms) for _ in range(length)]
    check(decoded == symbols, f"500-sym roundtrip")

    raw_bytes = length * 2 // 8  # 2 bits per 4-sym symbol
    ratio = len(data) / max(1, raw_bytes)
    print(f"  {len(data)} bytes (ratio {ratio:.2f}x vs {raw_bytes} raw)")

    # ── 9. Compression efficiency ──
    print("9. Compression efficiency (skewed distribution)")
    random.seed(777)
    nsyms = 4
    # 80% symbol 0, 10% symbol 1, 5% each for 2,3
    weights = [80, 10, 5, 5]
    length = 1000
    cum = [sum(weights[:i+1]) for i in range(nsyms)]
    symbols = []
    for _ in range(length):
        r = random.randint(1, 100)
        for s in range(nsyms):
            if r <= cum[s]:
                symbols.append(s)
                break

    cdf_enc = uniform_cdf(nsyms)
    cdf_dec = uniform_cdf(nsyms)

    enc = AV1SymbolEncoder()
    for s in symbols:
        enc.encode_symbol(s, cdf_enc, nsyms)
    data = enc.finalize()

    dec = AV1SymbolDecoder(data)
    decoded = [dec.decode_symbol(cdf_dec, nsyms) for _ in range(length)]
    check(decoded == symbols, "skewed roundtrip")

    entropy_bits = sum(-math.log2(w/100) for w in weights for _ in range(w)) / 100
    print(f"  {len(data)} bytes for {length} symbols "
          f"(theoretical: {int(length * entropy_bits / 8)} bytes)")

    # ── Summary ──
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
