"""Debug: trace all symbols encoded for flat vs real 12x4 tile."""
import copy
from golden.av1_entropy import AV1SymbolEncoder, CDF_PROB_TOP

# Monkey-patch the encoder to trace all symbols
_orig_encode_symbol = AV1SymbolEncoder.encode_symbol
_orig_encode_bool = AV1SymbolEncoder.encode_bool
_orig_encode_bool_adapt = AV1SymbolEncoder.encode_bool_adapt

_trace = []


def traced_encode_symbol(self, symbol, cdf, nsyms, update=True):
    _trace.append(('sym', symbol, nsyms, list(cdf[:nsyms+1])))
    return _orig_encode_symbol(self, symbol, cdf, nsyms, update)


def traced_encode_bool(self, val, f_q15, cdf=None):
    if cdf is not None:
        _trace.append(('bool_cdf', val, list(cdf)))
    else:
        _trace.append(('bool', val, f_q15))
    return _orig_encode_bool(self, val, f_q15, cdf)


def traced_encode_bool_adapt(self, bit, cdf, offset=0):
    _trace.append(('bool_adapt', bit, cdf[offset], cdf[offset+1]))
    return _orig_encode_bool_adapt(self, bit, cdf, offset)


AV1SymbolEncoder.encode_symbol = traced_encode_symbol
AV1SymbolEncoder.encode_bool = traced_encode_bool
AV1SymbolEncoder.encode_bool_adapt = traced_encode_bool_adapt


from golden.av1_tile import encode_flat_tile, encode_real_tile


def trace_tile(label, tile_func, *args):
    global _trace
    _trace = []
    data = tile_func(*args)
    print(f"\n=== {label} ===")
    print(f"Tile data: {data.hex()} ({len(data)} bytes)")
    print(f"Symbols: {len(_trace)}")
    return data, list(_trace)


# Flat 12x4
flat_data, flat_trace = trace_tile("Flat 12x4", encode_flat_tile, 12, 4, 100)

# Real 12x4 with DC=1 at block(0,0)
block_coeffs = {(0,0): [1]+[0]*15, (0,1): [0]*16, (0,2): [0]*16}
real_data, real_trace = trace_tile("Real 12x4", encode_real_tile, 12, 4, 100, block_coeffs)

# Compare traces
print(f"\n=== Trace comparison ===")
print(f"Flat: {len(flat_trace)} symbols")
print(f"Real: {len(real_trace)} symbols")

max_len = max(len(flat_trace), len(real_trace))
for i in range(max_len):
    ft = flat_trace[i] if i < len(flat_trace) else None
    rt = real_trace[i] if i < len(real_trace) else None
    marker = ""
    if ft != rt:
        marker = " <--- DIFFERENT"
    print(f"  [{i:2d}] flat={ft}")
    print(f"       real={rt}{marker}")
    if ft != rt and i > 0:
        # Show a few more after divergence
        for j in range(i+1, min(i+5, max_len)):
            ft2 = flat_trace[j] if j < len(flat_trace) else None
            rt2 = real_trace[j] if j < len(real_trace) else None
            print(f"  [{j:2d}] flat={ft2}")
            print(f"       real={rt2}")
        break
