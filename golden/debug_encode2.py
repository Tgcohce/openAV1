"""Debug: show full real trace for 12x4."""
import copy
from golden.av1_entropy import AV1SymbolEncoder, CDF_PROB_TOP

_orig_encode_symbol = AV1SymbolEncoder.encode_symbol
_orig_encode_bool = AV1SymbolEncoder.encode_bool
_orig_encode_bool_adapt = AV1SymbolEncoder.encode_bool_adapt

_trace = []
_labels = []

def traced_encode_symbol(self, symbol, cdf, nsyms, update=True):
    _trace.append(('sym', symbol, nsyms, cdf[:nsyms]))
    return _orig_encode_symbol(self, symbol, cdf, nsyms, update)

def traced_encode_bool(self, val, f_q15, cdf=None):
    if cdf is not None:
        _trace.append(('bool_cdf', val))
    else:
        _trace.append(('bool_raw', val, f_q15))
    return _orig_encode_bool(self, val, f_q15, cdf)

def traced_encode_bool_adapt(self, bit, cdf, offset=0):
    _trace.append(('bool_adapt', bit))
    return _orig_encode_bool_adapt(self, bit, cdf, offset)

AV1SymbolEncoder.encode_symbol = traced_encode_symbol
AV1SymbolEncoder.encode_bool = traced_encode_bool
AV1SymbolEncoder.encode_bool_adapt = traced_encode_bool_adapt

from golden.av1_tile import encode_real_tile

_trace = []
block_coeffs = {(0,0): [1]+[0]*15, (0,1): [0]*16, (0,2): [0]*16}
data = encode_real_tile(12, 4, 100, block_coeffs)
print(f"Real 12x4 tile: {data.hex()} ({len(data)} bytes)")
print(f"Total symbols: {len(_trace)}")
print()

# Annotate what each symbol is
# Partition tree: 64x64 superblock → ... → 8x8 blocks
# For mi 2x4:
#   bsl=4: (0,0) → neither fits → implicit SPLIT
#   bsl=3: (0,0) → neither fits → implicit SPLIT
#   bsl=2: (0,0) → has_cols only (0+2 < 4, 0+2 not < 2) → encode bool_adapt
#     sub-bsl=1 blocks:
#       (0,0): has_rows && has_cols → full partition SPLIT
#       (0,2): has_rows && has_cols → full partition SPLIT
#       (1,0): r >= mi_rows → skip
#       (1,2): r >= mi_rows → skip

annotations = [
    "W16 partition bool_adapt (HORZ/SPLIT)",
    "W8 partition (0,0) SPLIT",
    "Block(0,0) skip=0",
    "Block(0,0) y_mode=0 (DC_PRED)",
    "Block(0,0) txb_skip=0 (non-zero)",
    "Block(0,0) tx_type=1 (DCT_DCT, 5 syms)",
    "Block(0,0) eob_class=0 (eob=1)",
    "Block(0,0) coeff_base_eob ctx=0",
    "Block(0,0) dc_sign=0 (positive)",
    "Block(0,1) skip=1",
    "Block(0,1) y_mode=0 (DC_PRED)",
    "Block(1,0) skip=1",
    "Block(1,0) y_mode=0 (DC_PRED)",
    "Block(1,1) skip=1",
    "Block(1,1) y_mode=0 (DC_PRED)",
    "W8 partition (0,2) SPLIT",
    "Block(0,2) skip=1",
    "Block(0,2) y_mode=0 (DC_PRED)",
    "Block(0,3) skip=1",
    "Block(0,3) y_mode=0 (DC_PRED)",
    "Block(1,2) skip=1",
    "Block(1,2) y_mode=0 (DC_PRED)",
    "Block(1,3) skip=1",
    "Block(1,3) y_mode=0 (DC_PRED)",
]

for i, t in enumerate(_trace):
    ann = annotations[i] if i < len(annotations) else "???"
    print(f"  [{i:2d}] {str(t):60s}  # {ann}")
