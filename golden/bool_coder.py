"""
golden/bool_coder.py — AV1 Bool Coder Golden Model

Binary arithmetic encoder/decoder for AV1 entropy coding.
Uses a 16-bit range and arbitrary-precision accumulator.

The encoder uses the "clean accumulation" approach:
  - `low` is an arbitrary-precision Python integer (no overflow)
  - Bytes are only output during finalize()
  - This simplifies carry propagation (Python handles it naturally)

The RTL implementation (rtl/bool_encoder.sv) will use a streaming
approach with explicit carry propagation, but must produce
bit-identical byte sequences.

Encoding formula (per symbol):
    split = 1 + (((range - 1) * prob) >> 8)
    if bit == 0:  range = split
    if bit == 1:  low += split;  range -= split
    Renormalize: shift range left until MSB is set

Decoder mirrors encoder: reads 16-bit initial value, then reads
`shift` additional bits from the stream at each renormalization.
"""

# ── CLZ16 ──────────────────────────────────────────────────────────────

def clz16(x):
    """Count leading zeros of a 16-bit unsigned integer.

    Returns 0..16.  Matches rtl/clz16.sv behavior.
    """
    assert 0 <= x <= 0xFFFF, f"clz16: input {x:#x} out of 16-bit range"
    if x == 0:
        return 16
    n = 0
    if x <= 0x00FF:
        n += 8; x <<= 8
    if x <= 0x0FFF:
        n += 4; x <<= 4
    if x <= 0x3FFF:
        n += 2; x <<= 2
    if x <= 0x7FFF:
        n += 1
    return n


# ── Encoder ────────────────────────────────────────────────────────────

class BoolEncoder:
    """AV1-style boolean arithmetic encoder.

    Usage::

        enc = BoolEncoder()
        enc.encode_bool(0, 128)   # encode bit=0 with P(0)=128/256
        enc.encode_bool(1, 200)   # encode bit=1 with P(0)=200/256
        data = enc.finalize()     # get compressed bytes
    """

    def __init__(self):
        self.low = 0          # Arbitrary-precision accumulator
        self.range = 0xFFFF   # 16-bit, starts at maximum
        self.nbits = 0        # Total renormalization shift count

    def encode_bool(self, bit, prob):
        """Encode a single boolean symbol.

        Args:
            bit:  0 or 1
            prob: P(bit==0) * 256, in range [1, 255]
        """
        assert bit in (0, 1), f"bit must be 0 or 1, got {bit}"
        assert 1 <= prob <= 255, f"prob must be in [1,255], got {prob}"

        split = 1 + (((self.range - 1) * prob) >> 8)

        if bit == 0:
            self.range = split
        else:
            self.low += split
            self.range -= split

        # Renormalize: shift range up so MSB is set
        shift = clz16(self.range)
        self.range <<= shift
        self.low <<= shift
        self.nbits += shift

    def encode_literal(self, value, bits):
        """Encode a multi-bit unsigned literal, MSB first, with prob=128."""
        for i in range(bits - 1, -1, -1):
            self.encode_bool((value >> i) & 1, 128)

    def finalize(self):
        """Finalize encoding and return the compressed byte sequence.

        The decoder will read 16 initial bits plus `nbits` renormalization
        bits.  We pad `low` to a byte boundary and emit MSB-first.

        Returns:
            bytes: The encoded bitstream (minimum 2 bytes).
        """
        total_bits = 16 + self.nbits

        # Pad to next byte boundary
        pad = (8 - (total_bits % 8)) % 8
        low = self.low << pad
        total_bits += pad

        num_bytes = total_bits // 8
        num_bytes = max(num_bytes, 2)   # Decoder reads at least 16 bits

        result = bytearray()
        for i in range(num_bytes):
            shift_amt = total_bits - 8 * (i + 1)
            if shift_amt >= 0:
                result.append((low >> shift_amt) & 0xFF)
            else:
                result.append(0)

        return bytes(result)


# ── Decoder ────────────────────────────────────────────────────────────

class BoolDecoder:
    """AV1-style boolean arithmetic decoder.

    Usage::

        dec = BoolDecoder(encoded_bytes)
        bit0 = dec.decode_bool(128)
        bit1 = dec.decode_bool(200)
    """

    def __init__(self, data):
        self.data = bytearray(data)
        self.bit_pos = 0
        self.range = 0xFFFF
        self.value = self._read_bits(16)

    def _read_bits(self, n):
        """Read *n* bits from the bitstream, MSB first.

        Zero-pads if the stream is exhausted.
        """
        val = 0
        for _ in range(n):
            byte_idx = self.bit_pos >> 3
            bit_idx = 7 - (self.bit_pos & 7)
            if byte_idx < len(self.data):
                val = (val << 1) | ((self.data[byte_idx] >> bit_idx) & 1)
            else:
                val <<= 1              # implicit zero past end
            self.bit_pos += 1
        return val

    def decode_bool(self, prob):
        """Decode a single boolean symbol.

        Args:
            prob: P(bit==0) * 256, in range [1, 255].  Must match encoder.

        Returns:
            int: 0 or 1
        """
        assert 1 <= prob <= 255, f"prob must be in [1,255], got {prob}"

        split = 1 + (((self.range - 1) * prob) >> 8)

        if self.value < split:
            self.range = split
            bit = 0
        else:
            self.value -= split
            self.range -= split
            bit = 1

        # Renormalize
        shift = clz16(self.range)
        self.range <<= shift
        new_bits = self._read_bits(shift)
        self.value = ((self.value << shift) | new_bits) & 0xFFFF

        return bit

    def decode_literal(self, bits):
        """Decode a multi-bit unsigned literal, MSB first, with prob=128."""
        value = 0
        for _ in range(bits):
            value = (value << 1) | self.decode_bool(128)
        return value


# ── Self-tests ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    import random

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. clz16 unit tests ──────────────────────────────────────────
    print("1. clz16 unit tests")
    check(clz16(0) == 16, "clz16(0)")
    check(clz16(1) == 15, "clz16(1)")
    check(clz16(2) == 14, "clz16(2)")
    check(clz16(0x0100) == 7, "clz16(0x0100)")
    check(clz16(0x3FFF) == 2, "clz16(0x3FFF)")
    check(clz16(0x4000) == 1, "clz16(0x4000)")
    check(clz16(0x7FFF) == 1, "clz16(0x7FFF)")
    check(clz16(0x8000) == 0, "clz16(0x8000)")
    check(clz16(0xFFFF) == 0, "clz16(0xFFFF)")
    for i in range(16):
        check(clz16(1 << i) == 15 - i, f"clz16(1<<{i})")
    print(f"   clz16: {passed} passed")

    # ── 2. Single-bit roundtrip ──────────────────────────────────────
    print("2. Single-bit roundtrip")
    p0 = passed
    for bit in [0, 1]:
        for prob in [1, 32, 64, 128, 192, 200, 255]:
            enc = BoolEncoder()
            enc.encode_bool(bit, prob)
            data = enc.finalize()
            dec = BoolDecoder(data)
            got = dec.decode_bool(prob)
            check(got == bit, f"bit={bit} prob={prob} got={got}")
    print(f"   single-bit: {passed - p0} passed")

    # ── 3. Known sequences (uniform prob) ────────────────────────────
    print("3. Known sequences (uniform prob)")
    p0 = passed
    sequences = [
        ([0, 1], 128),
        ([1, 0, 1], 128),
        ([0, 0, 0, 0], 200),
        ([1, 1, 1, 1], 50),
        ([0, 1, 0, 1, 0, 1], 128),
        ([1, 0, 0, 1, 1, 0, 1, 0], 100),
        ([0] * 20, 250),
        ([1] * 20, 10),
    ]
    for bits, prob in sequences:
        enc = BoolEncoder()
        for b in bits:
            enc.encode_bool(b, prob)
        data = enc.finalize()
        dec = BoolDecoder(data)
        decoded = [dec.decode_bool(prob) for _ in range(len(bits))]
        check(decoded == bits,
              f"seq={bits[:6]}{'...' if len(bits)>6 else ''} prob={prob}")
    print(f"   known sequences: {passed - p0} passed")

    # ── 4. Varying probabilities per symbol ──────────────────────────
    print("4. Varying probabilities per symbol")
    p0 = passed
    symbol_lists = [
        [(0, 128), (1, 200), (0, 50), (1, 1), (0, 255), (1, 128)],
        [(1, 1)] * 10 + [(0, 255)] * 10,
        [(b, p) for b, p in zip([0,1,1,0,1,0,0,1], [10,20,50,100,150,200,240,255])],
    ]
    for symbols in symbol_lists:
        enc = BoolEncoder()
        for bit, prob in symbols:
            enc.encode_bool(bit, prob)
        data = enc.finalize()
        dec = BoolDecoder(data)
        for i, (bit, prob) in enumerate(symbols):
            got = dec.decode_bool(prob)
            check(got == bit, f"varying idx={i} expected={bit} got={got}")
    print(f"   varying probs: {passed - p0} passed")

    # ── 5. Literal encode/decode ─────────────────────────────────────
    print("5. Literal encode/decode")
    p0 = passed
    for val in [0, 1, 127, 128, 255, 0, 1023, 65535]:
        bits = val.bit_length() or 1
        if val == 1023:
            bits = 10
        elif val == 65535:
            bits = 16
        else:
            bits = 8
        if val >= (1 << bits):
            continue
        enc = BoolEncoder()
        enc.encode_literal(val, bits)
        data = enc.finalize()
        dec = BoolDecoder(data)
        got = dec.decode_literal(bits)
        check(got == val, f"literal val={val} bits={bits} got={got}")
    print(f"   literals: {passed - p0} passed")

    # ── 6. Long random sequences ─────────────────────────────────────
    print("6. Long random sequences (100 trials, up to 500 bits)")
    p0 = passed
    random.seed(42)
    for trial in range(100):
        length = random.randint(1, 500)
        bits = [random.randint(0, 1) for _ in range(length)]
        probs = [random.randint(1, 255) for _ in range(length)]
        enc = BoolEncoder()
        for b, p in zip(bits, probs):
            enc.encode_bool(b, p)
        data = enc.finalize()
        dec = BoolDecoder(data)
        decoded = [dec.decode_bool(p) for p in probs]
        check(decoded == bits, f"trial {trial} length={length}")
    print(f"   random trials: {passed - p0} passed")

    # ── 7. Stress test: 10 000 bits ──────────────────────────────────
    print("7. Stress test: 10,000 bits")
    random.seed(123)
    length = 10000
    bits = [random.randint(0, 1) for _ in range(length)]
    probs = [random.randint(1, 255) for _ in range(length)]
    enc = BoolEncoder()
    for b, p in zip(bits, probs):
        enc.encode_bool(b, p)
    data = enc.finalize()
    dec = BoolDecoder(data)
    decoded = [dec.decode_bool(p) for p in probs]
    ok = decoded == bits
    check(ok, "10k roundtrip")
    if ok:
        ratio = len(data) / (length / 8)
        print(f"   10,000-bit roundtrip PASSED — {len(data)} bytes "
              f"(ratio: {ratio:.2f}x vs raw)")

    # ── 8. Extreme probabilities ─────────────────────────────────────
    print("8. Extreme probability tests")
    p0 = passed
    for prob in [1, 255]:
        for bit in [0, 1]:
            enc = BoolEncoder()
            for _ in range(200):
                enc.encode_bool(bit, prob)
            data = enc.finalize()
            dec = BoolDecoder(data)
            for i in range(200):
                got = dec.decode_bool(prob)
                check(got == bit, f"extreme prob={prob} bit={bit} i={i}")
    print(f"   extreme probs: {passed - p0} passed")

    # ── 9. Compression efficiency sanity check ───────────────────────
    print("9. Compression efficiency")
    random.seed(999)
    # Highly skewed: 95% zeros with prob=243 (~0.95*256)
    bits_skew = [1 if random.random() > 0.95 else 0 for _ in range(10000)]
    enc = BoolEncoder()
    for b in bits_skew:
        enc.encode_bool(b, 243)
    data_skew = enc.finalize()
    dec = BoolDecoder(data_skew)
    decoded_skew = [dec.decode_bool(243) for _ in range(10000)]
    ok = decoded_skew == bits_skew
    check(ok, "skewed roundtrip")
    if ok:
        raw_bytes = 10000 / 8
        ratio = len(data_skew) / raw_bytes
        print(f"   Skewed (95% zeros): {len(data_skew)} bytes "
              f"(ratio: {ratio:.2f}x vs raw, expected < 0.5x)")

    # Uniform 50/50 with prob=128
    bits_unif = [random.randint(0, 1) for _ in range(10000)]
    enc = BoolEncoder()
    for b in bits_unif:
        enc.encode_bool(b, 128)
    data_unif = enc.finalize()
    dec = BoolDecoder(data_unif)
    decoded_unif = [dec.decode_bool(128) for _ in range(10000)]
    ok = decoded_unif == bits_unif
    check(ok, "uniform roundtrip")
    if ok:
        ratio = len(data_unif) / raw_bytes
        print(f"   Uniform (50/50):    {len(data_unif)} bytes "
              f"(ratio: {ratio:.2f}x vs raw, expected ~1.0x)")

    # ── 10. Empty encode ─────────────────────────────────────────────
    print("10. Empty encode")
    enc = BoolEncoder()
    data = enc.finalize()
    check(len(data) >= 2, f"empty encode produced {len(data)} bytes")
    check(data == b'\x00\x00', f"empty encode: {data.hex()}")

    # ── Summary ──────────────────────────────────────────────────────
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
