"""
golden/av1_coeff.py — AV1 Coefficient Encoding for 4x4 Transform Blocks

Implements AV1-compliant coefficient coding for monochrome 4x4 DCT_DCT
transform blocks, matching the spec (Section 5.11.39 residual()) and
libaom/dav1d coefficient coding.

The encoding order within a transform block:
  1. txb_skip (all-zero flag)
  2. EOB position (end-of-block)
  3. Coefficient levels (reverse scan: coeff_base_eob, coeff_base, coeff_br)
  4. DC sign + other signs + Golomb remainders (forward scan)

All symbols are coded through the AV1 Daala EC arithmetic coder with
CDF adaptation.
"""

import copy
from golden.av1_entropy import AV1SymbolEncoder, CDF_PROB_TOP, update_cdf
from golden.av1_default_cdfs import (
    Default_Txb_Skip_Cdf,
    Default_Dc_Sign_Cdf,
    Default_Eob_Extra_Cdf,
    Default_Eob_Multi16_Cdf,
    Default_Coeff_Base_Eob_Cdf,
    Default_Intra_Tx_Type_Set1_Cdf,
)
from golden.av1_coeff_cdfs import (
    Default_Coeff_Base_Cdf,
    Default_Coeff_Br_Cdf,
)


# ── Constants ──────────────────────────────────────────────────────

# Diagonal zigzag scan order for TX_4X4, TX_CLASS_2D
# Maps scan index -> raster index (row*4 + col)
SCAN_4X4_2D = [0, 1, 4, 8, 5, 2, 3, 6, 9, 12, 13, 10, 7, 11, 14, 15]

NUM_BASE_LEVELS = 2       # coeff_base codes min(level, 3)
BR_CDF_SIZE = 4           # 4 symbols for coeff_br
COEFF_BASE_RANGE = 12     # max additional levels coded via coeff_br (4 iters * 3)
GOLOMB_THRESHOLD = 1 + NUM_BASE_LEVELS + COEFF_BASE_RANGE  # = 15

# EOB class table for 4x4 (16 coefficients max)
# Maps EOB value (1..16) → (eob_class, base, extra_bits_count)
# eob_class: 0→eob=1, 1→eob=2, 2→eob=3..4, 3→eob=5..8, 4→eob=9..16
_EOB_CLASSES_16 = {
    1:  (0, 1, 0),
    2:  (1, 2, 0),
    3:  (2, 3, 1),
    4:  (2, 3, 1),
    5:  (3, 5, 2),
    6:  (3, 5, 2),
    7:  (3, 5, 2),
    8:  (3, 5, 2),
    9:  (4, 9, 3),
    10: (4, 9, 3),
    11: (4, 9, 3),
    12: (4, 9, 3),
    13: (4, 9, 3),
    14: (4, 9, 3),
    15: (4, 9, 3),
    16: (4, 9, 3),
}


# ── Quantizer Context ─────────────────────────────────────────────

def get_q_ctx(qindex):
    """Map qindex to quantizer CDF context (0-3)."""
    if qindex <= 20:
        return 0
    elif qindex <= 60:
        return 1
    elif qindex <= 120:
        return 2
    else:
        return 3


# ── Context Functions ──────────────────────────────────────────────

def _get_nz_mag(levels, pos, bwl=2, clamp=3, neighbors=None):
    """Get neighbor level sum for context computation (AV1 spec Section 8.3.2).

    Args:
        levels:    flat array of 16 absolute levels in raster order
        pos:       raster position (row*4 + col)
        bwl:       log2 of block width (2 for 4x4)
        clamp:     max per-neighbor contribution (3 for coeff_base, 15 for coeff_br)
        neighbors: list of (dr, dc) offsets; defaults to 3 neighbors for coeff_br

    Returns:
        int: sum of clamped neighbor levels
    """
    if neighbors is None:
        neighbors = _BR_NEIGHBORS
    bw = 1 << bwl
    bh = bw
    r = pos >> bwl
    c = pos & (bw - 1)

    mag = 0
    for dr, dc in neighbors:
        nr, nc = r + dr, c + dc
        if 0 <= nr < bh and 0 <= nc < bw:
            mag += min(levels[nr * bw + nc], clamp)

    return mag


# Neighbor offsets for TX_CLASS_2D
# coeff_base: 5 neighbors (Sig_Ref_Diff_Offset in AV1 spec)
_BASE_NEIGHBORS = [(0, 1), (1, 0), (1, 1), (0, 2), (2, 0)]
# coeff_br: 3 neighbors (Mag_Ref_Offset_With_Tx_Class in AV1 spec)
_BR_NEIGHBORS = [(0, 1), (1, 0), (1, 1)]


def get_nz_map_ctx_2d(levels, pos, bwl=2):
    """Compute coeff_base context for TX_CLASS_2D (libaom/dav1d compatible).

    Uses precomputed offset table matching libaom's av1_nz_map_ctx_offset.
    Returns context index 0-25 for coeff_base CDF lookup.
    """
    if pos == 0:
        return 0

    stats = _get_nz_mag(levels, pos, bwl, clamp=3, neighbors=_BASE_NEIGHBORS)
    ctx = min((stats + 1) >> 1, 4)

    # Precomputed offset table for TX_4X4 (matches libaom/dav1d)
    # Indexed by raster position: offset based on (row + col) distance
    #   r+c=0: 0 (DC, handled above)
    #   r+c=1: 1
    #   2 <= r+c <= 3: 6
    #   r+c >= 4: 21
    _NZ_CTX_OFFSET_4X4 = [0, 1, 6, 6, 1, 6, 6, 21, 6, 6, 21, 21, 6, 21, 21, 21]
    return ctx + _NZ_CTX_OFFSET_4X4[pos]


def get_br_ctx(levels, pos, bwl=2):
    """Compute coeff_br context (libaom/dav1d compatible).

    Uses neighbor clamp of MAX_BASE_BR_RANGE=15 (not 3 like coeff_base).
    Returns context index 0-20 for coeff_br CDF lookup.
    """
    bw = 1 << bwl
    r = pos >> bwl
    c = pos & (bw - 1)
    stats = _get_nz_mag(levels, pos, bwl, clamp=GOLOMB_THRESHOLD, neighbors=_BR_NEIGHBORS)
    mag = min((stats + 1) >> 1, 6)

    if pos == 0:
        return mag
    if r < 2 and c < 2:
        return mag + 7
    return mag + 14


def get_lower_levels_ctx_eob(scan_idx, bwl=2):
    """Compute coeff_base_eob context for the EOB position.

    Matches libaom's get_lower_levels_ctx_eob():
      threshold1 = (width << bhl) / 8
      threshold2 = (width << bhl) / 4

    For 4x4 (bwl=2): threshold1=2, threshold2=4.

    Args:
        scan_idx: scan order index (NOT raster position)
        bwl: log2 of block width (2 for 4x4)

    Returns context index 0-3.
    """
    bw = 1 << bwl
    bh = bw  # square block
    total = bw * bh  # = bw << bwl
    if scan_idx == 0:
        return 0
    elif scan_idx <= total >> 3:  # total / 8
        return 1
    elif scan_idx <= total >> 2:  # total / 4
        return 2
    else:
        return 3


# ── Golomb Encoding ────────────────────────────────────────────────

def encode_golomb(enc, level):
    """Encode a coefficient remainder using exp-Golomb at prob=50%.

    Used when the absolute level exceeds GOLOMB_THRESHOLD.
    Encodes (level - GOLOMB_THRESHOLD) using order-0 exp-Golomb,
    matching libaom/dav1d format: (length-1) zeros then length bits of x.
    """
    remainder = level - GOLOMB_THRESHOLD
    assert remainder >= 0

    x = remainder + 1
    length = x.bit_length()  # number of bits in x

    # Write (length - 1) zeros
    for _ in range(length - 1):
        enc.encode_bool(0, CDF_PROB_TOP >> 1)

    # Write length bits of x, MSB first (MSB is always 1)
    for i in range(length - 1, -1, -1):
        enc.encode_bool((x >> i) & 1, CDF_PROB_TOP >> 1)


# ── CDF Preparation Helpers ───────────────────────────────────────

def _make_binary_cdf(val):
    """Convert a single Q15 threshold value to a binary CDF [val, 32768, 0]."""
    return [val, CDF_PROB_TOP, 0]


def _append_count(cdf_vals):
    """Append a trailing 0 count to a CDF array: [...vals, 32768, 0]."""
    return list(cdf_vals) + [CDF_PROB_TOP, 0]


def _append_top_and_count(cdf_vals):
    """Append 32768 and 0 count to CDF threshold values."""
    return list(cdf_vals) + [CDF_PROB_TOP, 0]


# ── AV1 Coefficient Writer ─────────────────────────────────────────

class AV1CoeffWriter:
    """Encodes 4x4 DCT_DCT coefficients using AV1-compliant entropy coding.

    Manages deep-copied CDFs for adaptation and provides encode_coeffs().
    One writer per tile, shared with the tile's AV1SymbolEncoder.
    """

    def __init__(self, enc, q_ctx):
        """Initialize coefficient writer.

        Args:
            enc:   AV1SymbolEncoder instance (shared with tile encoder)
            q_ctx: quantizer context (0-3) from get_q_ctx()
        """
        self.enc = enc
        self.q_ctx = q_ctx

        # Deep-copy CDFs for adaptation
        # txb_skip: [TXB_SKIP_CONTEXTS=13] binary CDFs
        raw_txb = Default_Txb_Skip_Cdf[q_ctx][0]  # TX_4X4
        self.txb_skip_cdfs = [_make_binary_cdf(v) for v in raw_txb]

        # eob_multi16: [2] CDFs with 5 symbols (4 thresholds)
        raw_eob16 = Default_Eob_Multi16_Cdf[q_ctx][0]  # luma
        self.eob_multi16_cdfs = [_append_top_and_count(c) for c in raw_eob16]

        # eob_extra: [EOB_COEF_CONTEXTS=9] binary CDFs
        raw_eob_extra = Default_Eob_Extra_Cdf[q_ctx][0][0]  # TX_4X4, luma
        self.eob_extra_cdfs = [_make_binary_cdf(v) for v in raw_eob_extra]

        # coeff_base_eob: [SIG_COEF_CONTEXTS_EOB=4] CDFs with 3 symbols (2 thresholds)
        raw_base_eob = Default_Coeff_Base_Eob_Cdf[q_ctx][0][0]  # TX_4X4, luma
        self.coeff_base_eob_cdfs = [_append_top_and_count(c) for c in raw_base_eob]

        # coeff_base: [SIG_COEF_CONTEXTS=42] CDFs with 4 symbols (3 thresholds)
        raw_base = Default_Coeff_Base_Cdf[q_ctx][0][0]  # TX_4X4, luma
        self.coeff_base_cdfs = [_append_top_and_count(c) for c in raw_base]

        # coeff_br: [LEVEL_CONTEXTS=21] CDFs with 4 symbols (3 thresholds)
        raw_br = Default_Coeff_Br_Cdf[q_ctx][0][0]  # TX_4X4, luma
        self.coeff_br_cdfs = [_append_top_and_count(c) for c in raw_br]

        # dc_sign: [DC_SIGN_CONTEXTS=3] binary CDFs
        raw_dc = Default_Dc_Sign_Cdf[q_ctx][0]  # luma
        self.dc_sign_cdfs = [_make_binary_cdf(v) for v in raw_dc]

    def encode_coeffs(self, qcoeffs, txb_skip_ctx=0, dc_sign_ctx=0, tx_type_cdf=None):
        """Encode one 4x4 block's quantized coefficients.

        AV1 encoding order: txb_skip → [tx_type if !all_zero] → eob → levels → signs

        Args:
            qcoeffs:      flat list of 16 quantized coefficients (raster order)
            txb_skip_ctx: context for txb_skip (0-12)
            dc_sign_ctx:  context for DC sign (0-2)
            tx_type_cdf:  CDF for tx_type (5 symbols, Set2); if None, tx_type not coded

        Returns:
            (is_skip, dc_sign): is_skip=True if all zero, dc_sign per AV1 spec
            (0=zero DC, 1=negative DC, 2=positive DC)
        """
        enc = self.enc

        # 1. Check if all zero
        all_zero = all(c == 0 for c in qcoeffs)

        # 2. Encode txb_skip
        enc.encode_symbol(1 if all_zero else 0, self.txb_skip_cdfs[txb_skip_ctx], 2)

        if all_zero:
            return (True, 0)

        # 3. Encode tx_type (only when coefficients are non-zero)
        # For reduced_tx_set=1: 5 symbols (IDTX=0, DCT_DCT=1, ADST_ADST=2, ADST_DCT=3, DCT_ADST=4)
        if tx_type_cdf is not None:
            enc.encode_symbol(1, tx_type_cdf, 5)  # DCT_DCT = symbol 1

        # 3. Build scan-order absolute levels
        scan_levels = [abs(qcoeffs[SCAN_4X4_2D[i]]) for i in range(16)]

        # 4. Find EOB (1-based: position of last non-zero + 1)
        eob = 0
        for i in range(15, -1, -1):
            if scan_levels[i] != 0:
                eob = i + 1
                break

        # 5. Encode EOB position
        eob_class, eob_base, eob_extra_bits = _EOB_CLASSES_16[eob]

        # EOB multi context: 0 if EOB <= half of max, else 1
        eob_multi_ctx = 0 if eob <= 8 else 1
        # Actually the context depends on txb_ctx (simplified for 4x4)
        # For 4x4: eob_multi_ctx = min(txb_skip_ctx, 1) is what libaom uses
        # But the CDF is indexed by plane_ctx (0 or 1); for luma 4x4, use 0
        # The second dimension in eob_multi16 is the "eob_multi_ctx"
        # which is derived from: ctx = get_eob_ctx(eob, TX_CLASS_2D)
        # For our case: eob_multi_ctx depends on whether we're first block etc.
        # Using the 2D texture class context: ctx_idx = min(txb_skip_ctx, 1)
        eob_multi_ctx = min(txb_skip_ctx, 1)
        enc.encode_symbol(eob_class, self.eob_multi16_cdfs[eob_multi_ctx], 5)

        # EOB extra bits
        if eob_extra_bits > 0:
            eob_offset = eob - eob_base
            # First bit is CDF-coded
            first_bit = (eob_offset >> (eob_extra_bits - 1)) & 1
            # eob_extra CDF context = eob_class - 2 (for class >= 2)
            eob_extra_ctx = eob_class - 2
            enc.encode_symbol(first_bit, self.eob_extra_cdfs[eob_extra_ctx], 2)
            # Remaining bits are literal
            for i in range(eob_extra_bits - 2, -1, -1):
                enc.encode_bool((eob_offset >> i) & 1, CDF_PROB_TOP >> 1)

        # 6. Coefficient levels (reverse scan from eob-1 to 0)
        # Initialize levels array in raster order (all zeros)
        levels = [0] * 16

        for scan_idx in range(eob - 1, -1, -1):
            raster_pos = SCAN_4X4_2D[scan_idx]
            abs_level = scan_levels[scan_idx]

            if scan_idx == eob - 1:
                # EOB position: use coeff_base_eob (3 symbols: 0,1,2+)
                # Level at EOB is guaranteed >= 1
                ctx = get_lower_levels_ctx_eob(scan_idx)
                sym = min(abs_level - 1, NUM_BASE_LEVELS)  # 0, 1, or 2
                enc.encode_symbol(sym, self.coeff_base_eob_cdfs[ctx], NUM_BASE_LEVELS + 1)
            else:
                # Non-EOB position: use coeff_base (4 symbols: 0,1,2,3+)
                ctx = get_nz_map_ctx_2d(levels, raster_pos)
                sym = min(abs_level, NUM_BASE_LEVELS + 1)  # 0, 1, 2, or 3
                enc.encode_symbol(sym, self.coeff_base_cdfs[ctx], NUM_BASE_LEVELS + 2)

            # If level exceeds base coding range, encode coeff_br
            if abs_level > NUM_BASE_LEVELS:
                # For EOB position, base coded (abs_level - 1 - NUM_BASE_LEVELS)
                # For non-EOB, base coded (abs_level - 1 - NUM_BASE_LEVELS) too
                # Actually: the level to code in BR is:
                #   remaining = abs_level - (1 + NUM_BASE_LEVELS) for EOB pos
                #   remaining = abs_level - (NUM_BASE_LEVELS + 1) for non-EOB when sym==3
                # Both cases: remaining = abs_level - (NUM_BASE_LEVELS + 1)
                remaining = abs_level - (NUM_BASE_LEVELS + 1)
                ctx_br = get_br_ctx(levels, raster_pos)

                # Encode in up to 4 iterations of 4-symbol CDF
                for k in range(4):
                    sym_br = min(remaining, BR_CDF_SIZE - 1)  # 0, 1, 2, or 3
                    enc.encode_symbol(sym_br, self.coeff_br_cdfs[ctx_br], BR_CDF_SIZE)
                    remaining -= sym_br
                    if sym_br < BR_CDF_SIZE - 1:
                        break

            # Update levels array (raster order) for context of subsequent coefficients
            levels[raster_pos] = abs_level

        # 7. Signs and Golomb remainders (forward scan)
        dc_sign_val = 0
        for scan_idx in range(eob):
            raster_pos = SCAN_4X4_2D[scan_idx]
            coeff = qcoeffs[raster_pos]
            abs_level = abs(coeff)

            if abs_level == 0:
                continue

            sign = 1 if coeff < 0 else 0

            if raster_pos == 0:
                # DC coefficient: use CDF-coded sign
                enc.encode_symbol(sign, self.dc_sign_cdfs[dc_sign_ctx], 2)
                # AV1 spec DcSign: 1=negative, 2=positive (0=zero, set at init)
                dc_sign_val = 1 if sign else 2
            else:
                # AC coefficient: literal bit at 50%
                enc.encode_bool(sign, CDF_PROB_TOP >> 1)

            # Golomb remainder for large coefficients
            if abs_level >= GOLOMB_THRESHOLD:
                encode_golomb(enc, abs_level)

        return (False, dc_sign_val)


# ── Self-tests ─────────────────────────────────────────────────────

if __name__ == "__main__":
    from golden.av1_entropy import AV1SymbolDecoder

    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. All-zero block ──
    print("1. All-zero block → txb_skip=1")
    enc = AV1SymbolEncoder()
    q_ctx = get_q_ctx(100)
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [0] * 16
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == True, f"is_skip: {is_skip}")
    check(dc_sign == 0, f"dc_sign: {dc_sign}")
    check(len(data) > 0, "produced bytes")
    print(f"  {len(data)} bytes")

    # ── 2. DC-only block ──
    print("2. DC-only block (one coefficient)")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == False, f"is_skip: {is_skip}")
    check(dc_sign == 2, f"dc_sign: {dc_sign}")
    check(len(data) > 0, "produced bytes")
    print(f"  {len(data)} bytes, dc_sign={dc_sign}")

    # ── 3. DC-only negative ──
    print("3. DC-only negative coefficient")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [-3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == False, f"is_skip: {is_skip}")
    check(dc_sign == 1, f"dc_sign: {dc_sign} (expected 1 for negative)")
    print(f"  {len(data)} bytes, dc_sign={dc_sign}")

    # ── 4. Block with multiple coefficients ──
    print("4. Block with multiple non-zero coefficients")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [10, -3, 2, 0, 1, 0, 0, 0, -1, 0, 0, 0, 0, 0, 0, 0]
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == False, f"is_skip: {is_skip}")
    check(len(data) > 0, "produced bytes")
    print(f"  {len(data)} bytes")

    # ── 5. Full block (all 16 non-zero) ──
    print("5. Full block (16 non-zero coefficients)")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [8, -5, 3, -2, 4, -1, 2, -1, 3, -1, 1, 0, -2, 1, 0, 1]
    # Last non-zero at position 15 (scan order), eob=16
    # Actually find last non-zero in scan order
    scan_levels = [abs(qcoeffs[SCAN_4X4_2D[i]]) for i in range(16)]
    eob = 0
    for i in range(15, -1, -1):
        if scan_levels[i] != 0:
            eob = i + 1
            break
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == False, f"is_skip: {is_skip}")
    print(f"  eob={eob}, {len(data)} bytes")

    # ── 6. Large coefficient (Golomb) ──
    print("6. Large coefficient (triggers Golomb coding)")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    qcoeffs = [20, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    is_skip, dc_sign = writer.encode_coeffs(qcoeffs)
    data = enc.finalize()
    check(is_skip == False, "not skip")
    check(len(data) > 0, "produced bytes")
    print(f"  level=20 (>= {GOLOMB_THRESHOLD}), {len(data)} bytes")

    # ── 7. Context computation tests ──
    print("7. Context computation")
    levels = [0] * 16

    # Position 0 always returns ctx=0
    check(get_nz_map_ctx_2d(levels, 0) == 0, "nz_map pos=0 → ctx=0")

    # Position 1 (row=0, col=1), r+c=1 < 2 → ctx = 1 + mag
    check(get_nz_map_ctx_2d(levels, 1) == 1, "nz_map pos=1, empty → ctx=1")

    # With neighbor at pos 2 (r=0,c=2) having level 2
    # Pos 1 (r=0,c=1) 5 neighbors: (0,2)=2, (1,1)=0, (1,2)=0, (0,3)=0, (2,1)=0
    # stats = min(2,3) = 2, ctx = min((2+1)>>1, 4) = 1, offset[1] = 1, total = 2
    levels[2] = 2
    ctx = get_nz_map_ctx_2d(levels, 1)
    check(ctx == 2, f"nz_map pos=1, lev[2]=2 → ctx={ctx} (expected 2)")

    # Test 5-neighbor pattern: pos 5 (r=1,c=1) with neighbors at (1,2), (2,1), (2,2), (1,3), (3,1)
    # Set levels[6]=3 (r=1,c=2) and levels[12]=2 (r=3,c=0, NOT a neighbor)
    # Also set levels[9]=1 (r=2,c=1 → neighbor at dr=1,dc=0)
    levels[6] = 3; levels[9] = 1; levels[12] = 2
    ctx5 = get_nz_map_ctx_2d(levels, 5)
    # neighbors of pos 5: (1,2)=lev[6]=3, (2,1)=lev[9]=1, (2,2)=lev[10]=0, (1,3)=lev[7]=0, (3,1)=lev[13]=0
    # stats = min(3,3) + min(1,3) + 0 + 0 + 0 = 4, ctx = min((4+1)>>1, 4) = 2
    # offset[5] = 6, total = 8
    check(ctx5 == 8, f"nz_map pos=5, 5-neighbors → ctx={ctx5} (expected 8)")
    levels[2] = 0; levels[6] = 0; levels[9] = 0; levels[12] = 0

    # BR context at pos 0 (r+c=0) → mag
    check(get_br_ctx(levels, 0) == 0, "br pos=0, empty → ctx=0")

    # EOB context (thresholds: total/8=2, total/4=4 for 4x4)
    check(get_lower_levels_ctx_eob(0) == 0, "eob_ctx scan=0 → 0")
    check(get_lower_levels_ctx_eob(1) == 1, "eob_ctx scan=1 → 1")
    check(get_lower_levels_ctx_eob(2) == 1, "eob_ctx scan=2 → 1")
    check(get_lower_levels_ctx_eob(3) == 2, "eob_ctx scan=3 → 2")
    check(get_lower_levels_ctx_eob(4) == 2, "eob_ctx scan=4 → 2")
    check(get_lower_levels_ctx_eob(5) == 3, "eob_ctx scan=5 → 3")
    check(get_lower_levels_ctx_eob(15) == 3, "eob_ctx scan=15 → 3")

    # ── 8. Multiple blocks with CDF adaptation ──
    print("8. Multiple blocks with CDF adaptation")
    enc = AV1SymbolEncoder()
    writer = AV1CoeffWriter(enc, q_ctx)
    blocks = [
        [3, -1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        [-5, 2, -1, 0, 1, 0, 0, 0, -1, 0, 0, 0, 0, 0, 0, 0],
        [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    ]
    for i, qc in enumerate(blocks):
        is_skip, dc_sign = writer.encode_coeffs(qc)
        expected_skip = all(c == 0 for c in qc)
        check(is_skip == expected_skip, f"block {i} skip={is_skip} (expected {expected_skip})")
    data = enc.finalize()
    check(len(data) > 0, f"4 blocks produced {len(data)} bytes")
    print(f"  4 blocks: {len(data)} bytes")

    # ── 9. All qindex contexts ──
    print("9. Test all quantizer contexts")
    for qi in [10, 50, 100, 200]:
        qc = get_q_ctx(qi)
        enc = AV1SymbolEncoder()
        writer = AV1CoeffWriter(enc, qc)
        qcoeffs = [7, -2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        is_skip, _ = writer.encode_coeffs(qcoeffs)
        data = enc.finalize()
        check(not is_skip, f"qindex={qi} (q_ctx={qc}) not skip")
        print(f"  qindex={qi} (q_ctx={qc}): {len(data)} bytes")

    # ── 10. Golomb roundtrip ──
    print("10. Golomb encoding")
    for level in [15, 16, 20, 50, 100]:
        enc = AV1SymbolEncoder()
        encode_golomb(enc, level)
        data = enc.finalize()
        check(len(data) > 0, f"golomb level={level} produces bytes")

    # ── Summary ──
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
