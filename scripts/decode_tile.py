#!/usr/bin/env python3
"""Decode our tile data using our own decoder to verify roundtrip.
Then attempt to decode following dav1d's exact order."""
import sys, os, copy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.av1_entropy import AV1SymbolDecoder, AV1SymbolEncoder, CDF_PROB_TOP, update_cdf
from golden.av1_coeff import (
    AV1CoeffWriter, get_q_ctx, SCAN_4X4_2D,
    get_nz_map_ctx_2d, get_br_ctx, get_lower_levels_ctx_eob,
    _EOB_CLASSES_16, NUM_BASE_LEVELS, BR_CDF_SIZE, GOLOMB_THRESHOLD,
    _get_nz_mag, encode_golomb
)
from golden.av1_default_cdfs import (
    Default_Txb_Skip_Cdf,
    Default_Dc_Sign_Cdf,
    Default_Eob_Extra_Cdf,
    Default_Eob_Multi16_Cdf,
    Default_Coeff_Base_Eob_Cdf,
    Default_Intra_Tx_Type_Set2_Cdf,
)
from golden.av1_coeff_cdfs import (
    Default_Coeff_Base_Cdf,
    Default_Coeff_Br_Cdf,
)
from golden.av1_tile import (
    Default_Partition_W8_Cdf, Default_Partition_W16_Cdf,
    Default_Partition_W32_Cdf, Default_Partition_W64_Cdf,
    Default_Skip_Cdf, Default_Intra_Frame_Y_Mode_Cdf,
    PARTITION_SPLIT, DC_PRED, INTRA_MODES,
)

def _make_binary_cdf(val):
    return [val, CDF_PROB_TOP, 0]

def _append_top_and_count(cdf_vals):
    return list(cdf_vals) + [CDF_PROB_TOP, 0]


def decode_4x4_tile(tile_data, qindex, qcoeffs_expected):
    """Decode a 4x4 tile following AV1/dav1d decoding order.

    Returns the decoded quantized coefficients for comparison.
    """
    q_ctx = get_q_ctx(qindex)
    dec = AV1SymbolDecoder(tile_data)

    # Initialize CDFs (same as encoder)
    partition_cdfs = {
        1: copy.deepcopy(Default_Partition_W8_Cdf),
        2: copy.deepcopy(Default_Partition_W16_Cdf),
        3: copy.deepcopy(Default_Partition_W32_Cdf),
        4: copy.deepcopy(Default_Partition_W64_Cdf),
    }
    skip_cdf = copy.deepcopy(Default_Skip_Cdf)
    intra_mode_cdf = copy.deepcopy(Default_Intra_Frame_Y_Mode_Cdf)
    tx_type_cdfs = [
        [list(cdf) + [0] for cdf in ctx_cdfs]
        for ctx_cdfs in Default_Intra_Tx_Type_Set2_Cdf
    ]

    # Coefficient CDFs
    raw_txb = Default_Txb_Skip_Cdf[q_ctx][0]
    txb_skip_cdfs = [_make_binary_cdf(v) for v in raw_txb]
    raw_eob16 = Default_Eob_Multi16_Cdf[q_ctx][0]
    eob_multi16_cdfs = [_append_top_and_count(c) for c in raw_eob16]
    raw_eob_extra = Default_Eob_Extra_Cdf[q_ctx][0][0]
    eob_extra_cdfs = [_make_binary_cdf(v) for v in raw_eob_extra]
    raw_base_eob = Default_Coeff_Base_Eob_Cdf[q_ctx][0][0]
    coeff_base_eob_cdfs = [_append_top_and_count(c) for c in raw_base_eob]
    raw_base = Default_Coeff_Base_Cdf[q_ctx][0][0]
    coeff_base_cdfs = [_append_top_and_count(c) for c in raw_base]
    raw_br = Default_Coeff_Br_Cdf[q_ctx][0][0]
    coeff_br_cdfs = [_append_top_and_count(c) for c in raw_br]
    raw_dc = Default_Dc_Sign_Cdf[q_ctx][0]
    dc_sign_cdfs = [_make_binary_cdf(v) for v in raw_dc]

    step = [0]

    def log(msg):
        print("  [%2d] %s" % (step[0], msg))
        step[0] += 1

    # --- Partition tree for 4x4 frame ---
    # 4x4 frame = 2x2 MI = 1 superblock (64x64)
    # The partition tree: 64→split, 32→split, 16→split, 8→split, then 4x4 blocks
    # For a 4x4 frame (mi_rows=2, mi_cols=2):
    # bsize=64: neither half fits, implicit SPLIT
    # bsize=32: neither half fits, implicit SPLIT
    # bsize=16: neither half fits, implicit SPLIT
    # bsize=8: has_rows=(0+1<2)=True, has_cols=(0+1<2)=True → code PARTITION_SPLIT

    sym = dec.decode_symbol(partition_cdfs[1][0], 4)
    log("partition_8x8 ctx=0: sym=%d (expect 3=SPLIT)" % sym)

    # Now we're at bsize=4x4, block (0,0)
    # Skip flag
    sym_skip = dec.decode_symbol(skip_cdf[0], 2)
    log("skip ctx=0: sym=%d" % sym_skip)

    # Intra mode (y_mode)
    sym_mode = dec.decode_symbol(intra_mode_cdf[0][0], INTRA_MODES)
    log("y_mode above=0,left=0: sym=%d (expect 0=DC_PRED)" % sym_mode)

    if sym_skip == 0:
        # Coefficient data
        # 1. txb_skip
        sym_txb = dec.decode_symbol(txb_skip_cdfs[0], 2)
        log("txb_skip ctx=0: sym=%d" % sym_txb)

        if sym_txb == 0:
            # Has coefficients
            # 2. tx_type
            tx_type_cdf = tx_type_cdfs[0][0]  # tx_size_ctx=0, y_mode=0
            sym_tx = dec.decode_symbol(tx_type_cdf, 5)
            log("tx_type: sym=%d (expect 1=DCT_DCT)" % sym_tx)

            # 3. EOB
            eob_multi_ctx = 0  # min(txb_skip_ctx, 1) = 0
            sym_eob = dec.decode_symbol(eob_multi16_cdfs[eob_multi_ctx], 5)
            log("eob_multi16 ctx=%d: sym=%d (class)" % (eob_multi_ctx, sym_eob))

            eob_class = sym_eob
            eob_base = [1, 2, 3, 5, 9][eob_class]
            eob_extra_bits = [0, 0, 1, 2, 3][eob_class]

            eob = eob_base
            if eob_extra_bits > 0:
                eob_extra_ctx = eob_class - 2
                first_bit = dec.decode_symbol(eob_extra_cdfs[eob_extra_ctx], 2)
                log("eob_extra ctx=%d: first_bit=%d" % (eob_extra_ctx, first_bit))
                eob += first_bit << (eob_extra_bits - 1)
                for i in range(eob_extra_bits - 2, -1, -1):
                    bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                    log("eob_literal bit=%d" % bit)
                    eob += bit << i

            log("EOB = %d" % eob)

            # 4. Coefficient levels (reverse scan)
            levels = [0] * 16
            for scan_idx in range(eob - 1, -1, -1):
                raster_pos = SCAN_4X4_2D[scan_idx]

                if scan_idx == eob - 1:
                    ctx = get_lower_levels_ctx_eob(scan_idx)
                    sym_lev = dec.decode_symbol(coeff_base_eob_cdfs[ctx], NUM_BASE_LEVELS + 1)
                    abs_level = 1 + sym_lev
                    log("coeff_base_eob scan=%d raster=%d ctx=%d: sym=%d → level>=%d" %
                        (scan_idx, raster_pos, ctx, sym_lev, abs_level))
                else:
                    ctx = get_nz_map_ctx_2d(levels, raster_pos)
                    sym_lev = dec.decode_symbol(coeff_base_cdfs[ctx], NUM_BASE_LEVELS + 2)
                    abs_level = sym_lev
                    log("coeff_base scan=%d raster=%d ctx=%d: sym=%d → level>=%d" %
                        (scan_idx, raster_pos, ctx, sym_lev, abs_level))

                if abs_level > NUM_BASE_LEVELS:
                    ctx_br = get_br_ctx(levels, raster_pos)
                    for k in range(4):
                        sym_br = dec.decode_symbol(coeff_br_cdfs[ctx_br], BR_CDF_SIZE)
                        abs_level += sym_br
                        log("  coeff_br k=%d ctx=%d: sym=%d → level>=%d" %
                            (k, ctx_br, sym_br, abs_level))
                        if sym_br < BR_CDF_SIZE - 1:
                            break

                levels[raster_pos] = abs_level

            log("Decoded levels (raster): %s" % levels)

            # 5. Signs and Golomb
            qcoeffs_decoded = [0] * 16
            for scan_idx in range(eob):
                raster_pos = SCAN_4X4_2D[scan_idx]
                abs_level = levels[raster_pos]
                if abs_level == 0:
                    continue

                if raster_pos == 0:
                    sign = dec.decode_symbol(dc_sign_cdfs[0], 2)
                    log("dc_sign: %d" % sign)
                else:
                    sign = dec.decode_bool(CDF_PROB_TOP >> 1)
                    log("ac_sign scan=%d: %d" % (scan_idx, sign))

                if abs_level >= GOLOMB_THRESHOLD:
                    # Decode Golomb
                    length = 1
                    while True:
                        bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                        if bit == 1:
                            break
                        length += 1
                    x = 1
                    for i in range(length - 1):
                        bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                        x = (x << 1) | bit
                    remainder = x - 1
                    abs_level = GOLOMB_THRESHOLD + remainder
                    log("golomb: length=%d remainder=%d level=%d" % (length, remainder, abs_level))

                qcoeffs_decoded[raster_pos] = -abs_level if sign else abs_level

            log("Decoded qcoeffs: %s" % qcoeffs_decoded)
            log("Expected qcoeffs: %s" % list(qcoeffs_expected))

            match = qcoeffs_decoded == list(qcoeffs_expected)
            log("MATCH: %s" % match)
            return qcoeffs_decoded

    return None


# Test both cases
from golden.av1_tile import encode_real_tile

for label, qcoeffs in [
    ("EOB=3 DC=3 scan2=1 (PASS)", None),
    ("EOB=4 DC=3 scan3=1 (FAIL)", None),
    ("DC=3 AC1=4 (PASS)", [3, 4] + [0]*14),
    ("DC=3 AC1=5 (FAIL)", [3, 5] + [0]*14),
]:
    if qcoeffs is None:
        if "EOB=3" in label:
            qcoeffs = [3] + [0]*15; qcoeffs[SCAN_4X4_2D[2]] = 1
        else:
            qcoeffs = [3] + [0]*15; qcoeffs[SCAN_4X4_2D[3]] = 1

    print("\n" + "=" * 60)
    print(label)
    print("qcoeffs: %s" % qcoeffs)
    print("=" * 60)

    block_coeffs = {(0, 0): list(qcoeffs)}
    tile_data = encode_real_tile(4, 4, 100, block_coeffs)
    print("Tile data (%d bytes): %s" % (len(tile_data),
          ' '.join('%02x' % b for b in tile_data)))

    decoded = decode_4x4_tile(tile_data, 100, qcoeffs)
