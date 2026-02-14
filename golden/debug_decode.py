"""Debug script: decode a real tile with matching CDFs to verify roundtrip."""
import copy
from golden.av1_entropy import AV1SymbolEncoder, AV1SymbolDecoder, CDF_PROB_TOP, update_cdf
from golden.av1_tile import (
    AV1TileEncoder, TileState, DC_PRED, INTRA_MODES,
    Default_Partition_W8_Cdf, Default_Partition_W16_Cdf,
    Default_Partition_W32_Cdf, Default_Partition_W64_Cdf,
    Default_Skip_Cdf, Default_Intra_Frame_Y_Mode_Cdf,
    _PARTITION_CDF_BY_BSL, PARTITION_SPLIT,
    encode_real_tile,
)
from golden.av1_default_cdfs import (
    Default_Txb_Skip_Cdf, Default_Dc_Sign_Cdf,
    Default_Eob_Multi16_Cdf, Default_Eob_Extra_Cdf,
    Default_Coeff_Base_Eob_Cdf,
    Default_Intra_Tx_Type_Set2_Cdf,
)
from golden.av1_coeff_cdfs import Default_Coeff_Base_Cdf, Default_Coeff_Br_Cdf
from golden.av1_coeff import (
    SCAN_4X4_2D, NUM_BASE_LEVELS, BR_CDF_SIZE, COEFF_BASE_RANGE,
    GOLOMB_THRESHOLD,
    get_q_ctx, get_nz_map_ctx_2d, get_br_ctx,
    get_lower_levels_ctx_eob, _EOB_CLASSES_16,
    _make_binary_cdf, _append_top_and_count,
)


def make_decoder_cdfs(qindex):
    """Create all CDFs matching what AV1TileEncoder creates."""
    q_ctx = get_q_ctx(qindex)

    skip_cdf = copy.deepcopy(Default_Skip_Cdf)
    y_mode_cdf = copy.deepcopy(Default_Intra_Frame_Y_Mode_Cdf)

    # TX type: Set2, 5 symbols
    tx_type_cdfs = [
        [list(cdf) + [0] for cdf in ctx_cdfs]
        for ctx_cdfs in Default_Intra_Tx_Type_Set2_Cdf
    ]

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

    return dict(
        skip_cdf=skip_cdf,
        y_mode_cdf=y_mode_cdf,
        tx_type_cdfs=tx_type_cdfs,
        txb_skip_cdfs=txb_skip_cdfs,
        eob_multi16_cdfs=eob_multi16_cdfs,
        eob_extra_cdfs=eob_extra_cdfs,
        coeff_base_eob_cdfs=coeff_base_eob_cdfs,
        coeff_base_cdfs=coeff_base_cdfs,
        coeff_br_cdfs=coeff_br_cdfs,
        dc_sign_cdfs=dc_sign_cdfs,
    )


def decode_tile_traced(tile_data, width, height, qindex):
    """Decode tile data symbol by symbol, using CDFs matching the encoder."""
    mi_cols = 2 * ((width + 7) >> 3)
    mi_rows = 2 * ((height + 7) >> 3)
    cdfs = make_decoder_cdfs(qindex)

    dec = AV1SymbolDecoder(tile_data)
    state = TileState(mi_rows, mi_cols)

    # Partition CDFs
    partition_cdfs = {
        1: copy.deepcopy(Default_Partition_W8_Cdf),
        2: copy.deepcopy(Default_Partition_W16_Cdf),
        3: copy.deepcopy(Default_Partition_W32_Cdf),
        4: copy.deepcopy(Default_Partition_W64_Cdf),
    }

    block_count = [0]

    def decode_block(r, c):
        block_count[0] += 1
        # Skip
        skip_ctx = state.get_skip_ctx(r, c)
        skip = dec.decode_symbol(cdfs['skip_cdf'][skip_ctx], 2)
        print(f"  Block({r},{c}): skip={skip}")

        # Y mode
        above_ctx, left_ctx = state.get_intra_mode_ctx(r, c)
        y_cdf = cdfs['y_mode_cdf'][above_ctx][left_ctx]
        y_mode = dec.decode_symbol(y_cdf, INTRA_MODES)
        print(f"  Block({r},{c}): y_mode={y_mode}")

        dc_sign = 0

        if not skip:
            # txb_skip
            txb_skip = dec.decode_symbol(cdfs['txb_skip_cdfs'][0], 2)
            print(f"  Block({r},{c}): txb_skip={txb_skip}")

            if not txb_skip:
                # tx_type (Set2, 5 symbols)
                tx_cdf = cdfs['tx_type_cdfs'][0][y_mode]
                tx_type = dec.decode_symbol(tx_cdf, 5)
                tx_names = ['IDTX', 'DCT_DCT', 'ADST_ADST', 'ADST_DCT', 'DCT_ADST']
                print(f"  Block({r},{c}): tx_type={tx_type} ({tx_names[tx_type]})")

                # EOB
                eob_class = dec.decode_symbol(cdfs['eob_multi16_cdfs'][0], 5)
                eob_base_vals = [1, 2, 3, 5, 9]
                eob_extra_bits_vals = [0, 0, 1, 2, 3]
                eob_base = eob_base_vals[eob_class]
                eob_extra_bits = eob_extra_bits_vals[eob_class]

                eob_offset = 0
                if eob_extra_bits > 0:
                    eob_extra_ctx = eob_class - 2
                    first_bit = dec.decode_symbol(cdfs['eob_extra_cdfs'][eob_extra_ctx], 2)
                    eob_offset = first_bit << (eob_extra_bits - 1)
                    for i in range(eob_extra_bits - 2, -1, -1):
                        bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                        eob_offset |= (bit << i)

                eob = eob_base + eob_offset
                print(f"  Block({r},{c}): eob_class={eob_class}, eob={eob}")

                # Coefficient levels (reverse scan)
                levels = [0] * 16
                for scan_idx in range(eob - 1, -1, -1):
                    raster_pos = SCAN_4X4_2D[scan_idx]
                    if scan_idx == eob - 1:
                        ctx = get_lower_levels_ctx_eob(raster_pos)
                        sym = dec.decode_symbol(cdfs['coeff_base_eob_cdfs'][ctx], NUM_BASE_LEVELS + 1)
                        abs_level = 1 + sym
                    else:
                        ctx = get_nz_map_ctx_2d(levels, raster_pos)
                        sym = dec.decode_symbol(cdfs['coeff_base_cdfs'][ctx], NUM_BASE_LEVELS + 2)
                        abs_level = sym

                    if abs_level > NUM_BASE_LEVELS:
                        ctx_br = get_br_ctx(levels, raster_pos)
                        for k in range(4):
                            sym_br = dec.decode_symbol(cdfs['coeff_br_cdfs'][ctx_br], BR_CDF_SIZE)
                            abs_level += sym_br
                            if sym_br < BR_CDF_SIZE - 1:
                                break

                    levels[raster_pos] = abs_level

                print(f"  Block({r},{c}): levels={levels}")

                # Signs + Golomb (forward scan)
                coeffs = [0] * 16
                for scan_idx in range(eob):
                    raster_pos = SCAN_4X4_2D[scan_idx]
                    if levels[raster_pos] == 0:
                        continue
                    if raster_pos == 0:
                        sign = dec.decode_symbol(cdfs['dc_sign_cdfs'][0], 2)
                        dc_sign = sign
                    else:
                        sign = dec.decode_bool(CDF_PROB_TOP >> 1)

                    final_level = levels[raster_pos]
                    if final_level >= GOLOMB_THRESHOLD:
                        length = 0
                        while True:
                            bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                            if bit:
                                break
                            length += 1
                        remainder = 0
                        for i in range(length - 1, -1, -1):
                            bit = dec.decode_bool(CDF_PROB_TOP >> 1)
                            remainder |= (bit << i)
                        final_level += (1 << length) - 1 + remainder

                    coeffs[raster_pos] = -final_level if sign else final_level

                print(f"  Block({r},{c}): coeffs={coeffs}")

        state.set_block(r, c, 0, y_mode, skip, dc_sign)

    def decode_partition(r, c, bsize_log2):
        mi_size = 1 << bsize_log2
        if r >= mi_rows or c >= mi_cols:
            return
        if bsize_log2 == 0:
            decode_block(r, c)
            return

        half = mi_size >> 1
        has_rows = (r + half) < mi_rows
        has_cols = (c + half) < mi_cols

        if has_rows and has_cols:
            ctx = state.get_partition_ctx(r, c, bsize_log2)
            _, nsyms = _PARTITION_CDF_BY_BSL[bsize_log2]
            cdf = list(partition_cdfs[bsize_log2][ctx]) + [0]
            part = dec.decode_symbol(cdf, nsyms)
            print(f"  Partition({r},{c},bsl={bsize_log2}): sym={part}")
        elif has_cols:
            dec.decode_bool(0, cdf=None)  # placeholder
            print(f"  Partition({r},{c},bsl={bsize_log2}): HORZ/SPLIT")
        elif has_rows:
            dec.decode_bool(0, cdf=None)
            print(f"  Partition({r},{c},bsl={bsize_log2}): VERT/SPLIT")

        sub = bsize_log2 - 1
        decode_partition(r, c, sub)
        decode_partition(r, c + half, sub)
        decode_partition(r + half, c, sub)
        decode_partition(r + half, c + half, sub)

    print(f"Decoding {width}x{height} (mi: {mi_rows}x{mi_cols})")
    decode_partition(0, 0, 4)
    print(f"Decoded {block_count[0]} blocks")


if __name__ == "__main__":
    # Encode a 4x4 tile with DC=1 at block (0,0)
    block_coeffs = {(0, 0): [1, 0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0]}
    tile_data = encode_real_tile(4, 4, 100, block_coeffs)
    print(f"Tile data: {tile_data.hex()} ({len(tile_data)} bytes)\n")
    decode_tile_traced(tile_data, 4, 4, 100)
