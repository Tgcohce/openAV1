#!/usr/bin/env python3
"""Debug coefficient encoding by tracing exact symbol/context pairs."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.av1_entropy import AV1SymbolEncoder, CDF_PROB_TOP
from golden.av1_coeff import (
    AV1CoeffWriter, get_q_ctx, SCAN_4X4_2D,
    get_nz_map_ctx_2d, get_br_ctx, get_lower_levels_ctx_eob,
    _EOB_CLASSES_16, NUM_BASE_LEVELS, BR_CDF_SIZE, GOLOMB_THRESHOLD
)

class TracingEncoder:
    """Wraps AV1SymbolEncoder to log every symbol."""
    def __init__(self, enc):
        self.enc = enc
        self.log = []

    def encode_symbol(self, sym, cdf, n):
        self.log.append(("sym", sym, n, list(cdf[:n+1])))
        return self.enc.encode_symbol(sym, cdf, n)

    def encode_bool(self, val, prob):
        self.log.append(("bool", val, prob))
        return self.enc.encode_bool(val, prob)

    def finalize(self):
        return self.enc.finalize()


def trace_encode(label, qcoeffs, qindex=100):
    """Encode coefficients and print trace."""
    print("=== %s ===" % label)
    print("qcoeffs: %s" % qcoeffs)

    enc = AV1SymbolEncoder()
    tracer = TracingEncoder(enc)
    q_ctx = get_q_ctx(qindex)
    writer = AV1CoeffWriter(enc, q_ctx)

    # Monkey-patch the writer's encoder with our tracer
    writer.enc = tracer

    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = tracer.finalize()

    print("is_skip=%s, dc_sign=%d, %d bytes" % (is_skip, dc_sign, len(data)))
    print("Tile bytes: %s" % ' '.join('%02x' % b for b in data))
    print()
    print("Symbol trace:")
    for i, entry in enumerate(tracer.log):
        if entry[0] == "sym":
            _, sym, n, cdf = entry
            print("  %2d: symbol=%d (of %d) cdf=%s" % (i, sym, n, cdf[:n]))
        else:
            _, val, prob = entry
            print("  %2d: bool=%d prob=%d" % (i, val, prob))
    print()
    return data


# Compare EOB=3 (PASS) vs EOB=4 (FAIL)
qc3 = [3] + [0]*15; qc3[SCAN_4X4_2D[2]] = 1
qc4 = [3] + [0]*15; qc4[SCAN_4X4_2D[3]] = 1

d3 = trace_encode("EOB=3 DC=3 scan2=1 (PASS)", qc3)
d4 = trace_encode("EOB=4 DC=3 scan3=1 (FAIL)", qc4)

# Compare DC=3 AC1=4 (PASS) vs DC=3 AC1=5 (FAIL)
d_ac4 = trace_encode("DC=3 AC1=4 (PASS)", [3, 4] + [0]*14)
d_ac5 = trace_encode("DC=3 AC1=5 (FAIL?)", [3, 5] + [0]*14)
