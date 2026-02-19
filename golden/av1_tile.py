"""
golden/av1_tile.py — AV1 Tile Data Encoder

Encodes the entropy-coded tile data for a monochrome still image
(up to 64x64) using 4x4 blocks with DC intra prediction.

The tile data contains:
  - Partition symbols (splitting superblock down to 4x4)
  - For each 4x4 block: skip flag + intra prediction mode
  - For non-skipped blocks: coefficient data (not yet implemented)

This module uses the AV1 arithmetic coder (av1_entropy.py) with default CDFs
matching the AV1 spec / libaom / dav1d.
"""

import copy
from golden.av1_entropy import (
    AV1SymbolEncoder, CDF_PROB_TOP, update_cdf, uniform_cdf
)
from golden.av1_coeff import AV1CoeffWriter, get_q_ctx
from golden.av1_default_cdfs import Default_Intra_Tx_Type_Set2_Cdf

# ── AV1 Constants ───────────────────────────────────────────────────

# Partition types
PARTITION_NONE   = 0
PARTITION_HORZ   = 1
PARTITION_VERT   = 2
PARTITION_SPLIT  = 3
# Extended (16x16+): HORZ_A=4, HORZ_B=5, VERT_A=6, VERT_B=7, HORZ_4=8, VERT_4=9

# Intra prediction modes
DC_PRED     = 0
V_PRED      = 1
H_PRED      = 2
# ... (3-8 are angular, 9-11 are smooth, 12 is Paeth)
INTRA_MODES = 13

# Intra_Mode_Context: maps 13 intra modes to 5 contexts (0-4)
Intra_Mode_Context = [0, 1, 2, 3, 4, 4, 4, 4, 3, 0, 1, 2, 0]

# TX sizes
TX_4X4   = 0
TX_8X8   = 1
TX_16X16 = 2
TX_32X32 = 3
TX_64X64 = 4

# ── Default CDF Tables (from libaom entropymode.c) ──────────────────
# Format: regular CDF (cumulative Q15 probabilities), last entry = 32768,
# followed by adaptation count (initially 0).
# These MUST match the decoder's default CDFs exactly.

# Partition CDFs indexed by [context], context = left*2 + above
# W8: 4 partition types (NONE, HORZ, VERT, SPLIT)
Default_Partition_W8_Cdf = [
    [19132, 25510, 30392, 32768, 0],
    [13928, 19855, 28540, 32768, 0],
    [12522, 23679, 28629, 32768, 0],
    [ 9896, 18783, 25853, 32768, 0],
]

# W16: 10 partition types
Default_Partition_W16_Cdf = [
    [15597, 20929, 24571, 26706, 27664, 28821, 29601, 30571, 31902, 32768, 0],
    [ 7925, 11043, 16785, 22470, 23971, 25043, 26651, 28701, 29834, 32768, 0],
    [ 5414, 13269, 15111, 20488, 22360, 24500, 25537, 26336, 32117, 32768, 0],
    [ 2662,  6362,  8614, 20860, 23053, 24778, 26436, 27829, 31171, 32768, 0],
]

# W32: 10 partition types
Default_Partition_W32_Cdf = [
    [18462, 20920, 23124, 27647, 28227, 29049, 29519, 30178, 31544, 32768, 0],
    [ 7689,  9060, 12056, 24992, 25660, 26182, 26951, 28041, 29052, 32768, 0],
    [ 6015,  9009, 10062, 24544, 25409, 26545, 27071, 27526, 32047, 32768, 0],
    [ 1394,  2208,  2796, 28614, 29061, 29466, 29840, 30185, 31899, 32768, 0],
]

# W64: 10 partition types
Default_Partition_W64_Cdf = [
    [20137, 21547, 23078, 29566, 29837, 30261, 30524, 30892, 31724, 32768, 0],
    [ 6732,  7490,  9497, 27944, 28250, 28515, 28969, 29630, 30104, 32768, 0],
    [ 5945,  7663,  8348, 28683, 29117, 29749, 30064, 30298, 32238, 32768, 0],
    [  870,  1212,  1487, 31198, 31394, 31574, 31743, 31881, 32332, 32768, 0],
]

# Partition CDF lookup by bsize_log2 (bsl)
# bsl=1 → W8 (4 types), bsl=2 → W16 (10 types), bsl=3 → W32, bsl=4 → W64
_PARTITION_CDF_BY_BSL = {
    1: (Default_Partition_W8_Cdf, 4),
    2: (Default_Partition_W16_Cdf, 10),
    3: (Default_Partition_W32_Cdf, 10),
    4: (Default_Partition_W64_Cdf, 10),
}

# Skip CDF indexed by [context], context = num_skipping_neighbors (0-2)
Default_Skip_Cdf = [
    [31671, 32768, 0],
    [16515, 32768, 0],
    [ 4576, 32768, 0],
]

# Intra Frame Y Mode CDF indexed by [above_mode_ctx][left_mode_ctx]
# Each has 13 entries + 32768 + count = 14 elements
# From libaom default_kf_y_mode_cdf
Default_Intra_Frame_Y_Mode_Cdf = [
    # above_ctx = 0 (DC_PRED context)
    [
        [15588, 17027, 19338, 20218, 20682, 21110, 21825, 23244, 24189, 28165, 29093, 30466, 32768, 0],
        [12016, 18066, 19516, 20303, 20719, 21444, 21888, 23032, 24434, 28658, 30172, 31409, 32768, 0],
        [10052, 10771, 22296, 22788, 23055, 23239, 24133, 25620, 26160, 29336, 29929, 31567, 32768, 0],
        [14091, 15406, 16442, 18808, 19136, 19546, 19998, 22096, 24746, 29585, 30958, 32462, 32768, 0],
        [12122, 13265, 15603, 16501, 18609, 20033, 22391, 25583, 26437, 30261, 31073, 32475, 32768, 0],
    ],
    # above_ctx = 1 (V_PRED context)
    [
        [10023, 19585, 20848, 21440, 21832, 22760, 23089, 24023, 25381, 29014, 30482, 31436, 32768, 0],
        [ 5983, 24099, 24560, 24886, 25066, 25795, 25913, 26423, 27610, 29905, 31276, 31794, 32768, 0],
        [ 7444, 12781, 20177, 20728, 21077, 21607, 22170, 23405, 24469, 27915, 29090, 30492, 32768, 0],
        [ 8537, 14689, 15432, 17087, 17408, 18172, 18408, 19825, 24649, 29153, 31096, 32210, 32768, 0],
        [ 7543, 14231, 15496, 16195, 17905, 20717, 21984, 24516, 26001, 29675, 30981, 31994, 32768, 0],
    ],
    # above_ctx = 2 (H_PRED context)
    [
        [12613, 13591, 21383, 22004, 22312, 22577, 23401, 25055, 25729, 29538, 30305, 32077, 32768, 0],
        [ 9687, 13470, 18506, 19230, 19604, 20147, 20695, 22062, 23219, 27743, 29211, 30907, 32768, 0],
        [ 6183,  6505, 26024, 26252, 26366, 26434, 27082, 28354, 28555, 30467, 30794, 32086, 32768, 0],
        [10718, 11734, 14954, 17224, 17565, 17924, 18561, 21523, 23878, 28975, 30287, 32252, 32768, 0],
        [ 9194,  9858, 16501, 17263, 18424, 19171, 21563, 25961, 26561, 30072, 30737, 32463, 32768, 0],
    ],
    # above_ctx = 3 (angular context)
    [
        [12602, 14399, 15488, 18381, 18778, 19315, 19724, 21419, 25060, 29696, 30917, 32409, 32768, 0],
        [ 8203, 13821, 14524, 17105, 17439, 18131, 18404, 19468, 25225, 29485, 31158, 32342, 32768, 0],
        [ 8451,  9731, 15004, 17643, 18012, 18425, 19070, 21538, 24605, 29118, 30078, 32018, 32768, 0],
        [ 7714,  9048,  9516, 16667, 16817, 16994, 17153, 18767, 26743, 30389, 31536, 32528, 32768, 0],
        [ 8843, 10280, 11496, 15317, 16652, 17943, 19108, 22718, 25769, 29953, 30983, 32485, 32768, 0],
    ],
    # above_ctx = 4 (smooth context)
    [
        [12578, 13671, 15979, 16834, 19075, 20913, 22989, 25449, 26219, 30214, 31150, 32477, 32768, 0],
        [ 9563, 13626, 15080, 15892, 17756, 20863, 22207, 24236, 25380, 29653, 31143, 32277, 32768, 0],
        [ 8356,  8901, 17616, 18256, 19350, 20106, 22598, 25947, 26466, 29900, 30523, 32261, 32768, 0],
        [10835, 11815, 13124, 16042, 17018, 18039, 18947, 22753, 24615, 29489, 30883, 32482, 32768, 0],
        [ 7618,  8288,  9859, 10509, 15386, 18657, 22903, 28776, 29180, 31355, 31802, 32593, 32768, 0],
    ],
]


# ── Tile State ──────────────────────────────────────────────────────

class TileState:
    """Tracks decoder state during tile encoding.

    Maintains the arrays that the decoder updates as it processes blocks:
    MiSizes, YModes, Skips — needed for context computation.
    """

    def __init__(self, mi_rows, mi_cols):
        self.mi_rows = mi_rows
        self.mi_cols = mi_cols
        # MiSizes[r][c] = block size log2 at MI position (r,c)
        # Initialize to -1 (unset)
        self.mi_sizes_log2 = [[-1] * mi_cols for _ in range(mi_rows)]
        # YModes[r][c] = intra mode at MI position
        self.y_modes = [[DC_PRED] * mi_cols for _ in range(mi_rows)]
        # Skips[r][c] = skip flag
        self.skips = [[0] * mi_cols for _ in range(mi_rows)]
        # DC sign tracking (AV1 DcSign): 0=zero DC, 1=negative, 2=positive
        self.dc_signs = [[0] * mi_cols for _ in range(mi_rows)]

    def set_block(self, r, c, bsize_log2, y_mode, skip, dc_sign=0):
        """Set state for a decoded block."""
        mi_w = 1 << bsize_log2
        mi_h = 1 << bsize_log2
        for dr in range(mi_h):
            for dc in range(mi_w):
                if r + dr < self.mi_rows and c + dc < self.mi_cols:
                    self.mi_sizes_log2[r + dr][c + dc] = bsize_log2
                    self.y_modes[r + dr][c + dc] = y_mode
                    self.skips[r + dr][c + dc] = skip
                    self.dc_signs[r + dr][c + dc] = dc_sign

    def get_partition_ctx(self, r, c, bsl):
        """Compute partition context.

        ctx = left * 2 + above
        above = AvailU && (Mi_Width_Log2[MiSizes[r-1][c]] < bsl)
        left  = AvailL && (Mi_Height_Log2[MiSizes[r][c-1]] < bsl)
        """
        above = 0
        if r > 0 and self.mi_sizes_log2[r - 1][c] >= 0:
            above = 1 if self.mi_sizes_log2[r - 1][c] < bsl else 0
        left = 0
        if c > 0 and self.mi_sizes_log2[r][c - 1] >= 0:
            left = 1 if self.mi_sizes_log2[r][c - 1] < bsl else 0
        return left * 2 + above

    def get_skip_ctx(self, r, c):
        """Compute skip context = number of skipping neighbors (0-2)."""
        ctx = 0
        if r > 0 and self.skips[r - 1][c]:
            ctx += 1
        if c > 0 and self.skips[r][c - 1]:
            ctx += 1
        return ctx

    def get_dc_sign_ctx(self, r, c):
        """Compute DC sign context from neighbor DC signs.

        Uses AV1 spec 3-state DcSign: 0=zero DC (no contribution),
        1=negative DC, 2=positive DC.

        Returns 0 (balanced/no neighbors), 1 (more negative), or 2 (more positive).
        """
        s = 0
        if r > 0:
            dc_sign_above = self.dc_signs[r - 1][c]
            if dc_sign_above == 1:
                s -= 1  # negative DC
            elif dc_sign_above == 2:
                s += 1  # positive DC
            # dc_sign_above == 0: zero DC, no contribution
        if c > 0:
            dc_sign_left = self.dc_signs[r][c - 1]
            if dc_sign_left == 1:
                s -= 1  # negative DC
            elif dc_sign_left == 2:
                s += 1  # positive DC
        if s < 0:
            return 1  # more negative
        elif s > 0:
            return 2  # more positive
        else:
            return 0  # balanced

    def get_intra_mode_ctx(self, r, c):
        """Compute intra frame Y mode contexts (above_ctx, left_ctx)."""
        if r > 0:
            above_mode = self.y_modes[r - 1][c]
        else:
            above_mode = DC_PRED
        if c > 0:
            left_mode = self.y_modes[r][c - 1]
        else:
            left_mode = DC_PRED
        return Intra_Mode_Context[above_mode], Intra_Mode_Context[left_mode]


# ── Partition Gather Functions (for edge decisions at bsl >= 2) ─────
#
# When a block extends beyond the frame boundary, libaom creates a gathered
# 2-element CDF from the full 10-symbol partition CDF and decodes a 2-way
# HORZ-vs-SPLIT or VERT-vs-SPLIT decision via aom_read_cdf(r, cdf, 2, ...).
#
# See libaom: partition_gather_vert_alike / partition_gather_horz_alike
# in av1/common/av1_common_int.h
#
# Partition type indices (10-symbol CDF):
#   0=NONE, 1=HORZ, 2=VERT, 3=SPLIT,
#   4=HORZ_A, 5=HORZ_B, 6=VERT_A, 7=VERT_B,
#   8=HORZ_4, 9=VERT_4

def _gather_vert_alike(cdf):
    """Gather CDF for bottom edge (!has_rows, has_cols).

    Creates a 2-element CDF where:
      symbol 0 = HORZ (non-split): P(NONE) + P(HORZ) + P(HORZ_B) + P(HORZ_4)
      symbol 1 = SPLIT

    Matches libaom partition_gather_vert_alike().
    """
    # In our increasing CDF: P(i) = cdf[i] - cdf[i-1], with cdf[-1] = 0
    p_none = cdf[0]
    p_horz = cdf[1] - cdf[0]
    p_horz_b = cdf[5] - cdf[4]
    p_horz_4 = cdf[8] - cdf[7]
    p_nonsplit = p_none + p_horz + p_horz_b + p_horz_4
    return [p_nonsplit, CDF_PROB_TOP, 0]


def _gather_horz_alike(cdf):
    """Gather CDF for right edge (has_rows, !has_cols).

    Creates a 2-element CDF where:
      symbol 0 = VERT (non-split): P(NONE) + P(VERT) + P(VERT_B) + P(VERT_4)
      symbol 1 = SPLIT

    Matches libaom partition_gather_horz_alike().
    """
    p_none = cdf[0]
    p_vert = cdf[2] - cdf[1]
    p_vert_b = cdf[7] - cdf[6]
    p_vert_4 = cdf[9] - cdf[8]
    p_nonsplit = p_none + p_vert + p_vert_b + p_vert_4
    return [p_nonsplit, CDF_PROB_TOP, 0]


# ── Tile Encoder ────────────────────────────────────────────────────

class AV1TileEncoder:
    """Encodes AV1 tile data for a monochrome still image.

    Handles partition tree, block modes, and coefficient coding.
    """

    def __init__(self, width, height, qindex):
        self.width = width
        self.height = height
        self.qindex = qindex

        # AV1 spec: MiCols = 2 * ((FrameWidth + 7) >> 3)
        # Rounds up to the nearest 8-pixel boundary, then divides by 4.
        self.mi_cols = 2 * ((width + 7) >> 3)
        self.mi_rows = 2 * ((height + 7) >> 3)

        self.enc = AV1SymbolEncoder()
        self.state = TileState(self.mi_rows, self.mi_cols)

        # Deep copy CDFs so adaptation doesn't affect defaults
        self.partition_cdfs = {
            1: copy.deepcopy(Default_Partition_W8_Cdf),
            2: copy.deepcopy(Default_Partition_W16_Cdf),
            3: copy.deepcopy(Default_Partition_W32_Cdf),
            4: copy.deepcopy(Default_Partition_W64_Cdf),
        }
        self.skip_cdf = copy.deepcopy(Default_Skip_Cdf)
        self.intra_frame_y_mode_cdf = copy.deepcopy(Default_Intra_Frame_Y_Mode_Cdf)

        # TX type CDFs for reduced_tx_set=1: EXT_TX_SET_DTT4_IDTX (5 types)
        # Set2 indexed by [tx_size_ctx][y_mode], 5 symbols each
        # Symbol order: IDTX=0, DCT_DCT=1, ADST_ADST=2, ADST_DCT=3, DCT_ADST=4
        # Append trailing 0 count to each CDF for adaptation
        self.tx_type_cdfs = [
            [list(cdf) + [0] for cdf in ctx_cdfs]
            for ctx_cdfs in Default_Intra_Tx_Type_Set2_Cdf
        ]

        # Coefficient writer (shared AV1SymbolEncoder)
        q_ctx = get_q_ctx(qindex)
        self.coeff_writer = AV1CoeffWriter(self.enc, q_ctx)

    def _encode_partition(self, r, c, bsl, partition):
        """Encode a partition symbol.

        Args:
            r, c: MI position of block top-left
            bsl:  block size log2 (1=8x8, 2=16x16, 3=32x32, 4=64x64)
            partition: partition type (NONE, HORZ, VERT, SPLIT, etc.)
        """
        ctx = self.state.get_partition_ctx(r, c, bsl)
        _, nsyms = _PARTITION_CDF_BY_BSL[bsl]
        cdf = self.partition_cdfs[bsl][ctx]
        self.enc.encode_symbol(partition, cdf, nsyms)

    def _encode_block(self, r, c, skip, y_mode=DC_PRED, qcoeffs=None):
        """Encode a single 4x4 block's mode info and coefficients."""
        # 1. Skip flag
        skip_ctx = self.state.get_skip_ctx(r, c)
        self.enc.encode_symbol(skip, self.skip_cdf[skip_ctx], 2)

        # 2. Intra frame Y mode
        above_ctx, left_ctx = self.state.get_intra_mode_ctx(r, c)
        cdf = self.intra_frame_y_mode_cdf[above_ctx][left_ctx]
        self.enc.encode_symbol(y_mode, cdf, INTRA_MODES)

        dc_sign = 0

        if not skip:
            # 3. Coefficient data (tx_type is coded inside, after txb_skip)
            # AV1 order: txb_skip → [tx_type if !all_zero] → eob → levels → signs
            if qcoeffs is not None:
                txb_skip_ctx = 0  # For 4x4 coding block == tx block
                dc_sign_ctx = self.state.get_dc_sign_ctx(r, c)
                tx_size_ctx = 0  # TX_4X4
                tx_type_cdf = self.tx_type_cdfs[tx_size_ctx][y_mode]
                is_skip, dc_sign = self.coeff_writer.encode_coeffs(
                    qcoeffs, txb_skip_ctx, dc_sign_ctx, tx_type_cdf
                )

        # Update tile state
        self.state.set_block(r, c, 0, y_mode, skip, dc_sign)  # bsize_log2=0 for 4x4

    def _process_partition(self, r, c, bsize_log2, block_data):
        """Recursively process the partition tree.

        Follows the AV1 spec Section 6.4.18 decode_partition() logic:
          - Both halves fit:     full partition symbol (4 or 10 types)
          - Only cols fit:       2-way bool: HORZ(0) vs SPLIT(1)
          - Only rows fit:       2-way bool: VERT(0) vs SPLIT(1)
          - Neither fits:        implicit SPLIT (no symbol coded)

        Args:
            r, c:         MI row, col of top-left corner
            bsize_log2:   log2 of block size in MI units
                          (0=4x4, 1=8x8, 2=16x16, 3=32x32, 4=64x64)
            block_data:   dict mapping (r,c) -> (skip, qcoeffs) for each 4x4 block
        """
        mi_size = 1 << bsize_log2   # width/height in MI units

        # Out of frame -> skip
        if r >= self.mi_rows or c >= self.mi_cols:
            return

        # 4x4 block: encode the block directly (no partition symbol)
        if bsize_log2 == 0:
            entry = block_data.get((r, c), (1, None, DC_PRED))
            skip = entry[0]
            qcoeffs = entry[1] if len(entry) > 1 else None
            y_mode = entry[2] if len(entry) > 2 else DC_PRED
            self._encode_block(r, c, skip, y_mode, qcoeffs)
            return

        # Check if the block extends beyond the frame
        half = mi_size >> 1
        has_rows = (r + half) < self.mi_rows
        has_cols = (c + half) < self.mi_cols

        sub_log2 = bsize_log2 - 1

        if has_rows and has_cols:
            # Block fits in frame -> code full partition symbol
            self._encode_partition(r, c, bsize_log2, PARTITION_SPLIT)
        elif has_cols:
            # Has width but not height -> 2-way: HORZ(0) vs SPLIT(1)
            ctx = self.state.get_partition_ctx(r, c, bsize_log2)
            cdf = self.partition_cdfs[bsize_log2][ctx]
            if bsize_log2 == 1:
                # 4-type CDF: use decode_bool_adapt at &cdf[PARTITION_HORZ]
                self.enc.encode_bool_adapt(1, cdf, PARTITION_HORZ)
            else:
                # 10-type CDF: gather into 2-element CDF, use aom_read_cdf
                gathered = _gather_vert_alike(cdf)
                self.enc.encode_symbol(1, gathered, 2, update=False)
        elif has_rows:
            # Has height but not width -> 2-way: VERT(0) vs SPLIT(1)
            ctx = self.state.get_partition_ctx(r, c, bsize_log2)
            cdf = self.partition_cdfs[bsize_log2][ctx]
            if bsize_log2 == 1:
                # 4-type CDF: use decode_bool_adapt at &cdf[PARTITION_VERT]
                self.enc.encode_bool_adapt(1, cdf, PARTITION_VERT)
            else:
                # 10-type CDF: gather into 2-element CDF, use aom_read_cdf
                gathered = _gather_horz_alike(cdf)
                self.enc.encode_symbol(1, gathered, 2, update=False)
        # else: neither fits -> implicit SPLIT, no symbol coded

        # Always recurse into 4 sub-blocks for SPLIT
        self._process_partition(r,        c,        sub_log2, block_data)
        self._process_partition(r,        c + half, sub_log2, block_data)
        self._process_partition(r + half, c,        sub_log2, block_data)
        self._process_partition(r + half, c + half, sub_log2, block_data)

    def encode_tile(self, block_data):
        """Encode the complete tile data.

        Args:
            block_data: dict mapping (mi_row, mi_col) → (skip, qcoeffs)
                        qcoeffs is a flat list of 16 quantized coefficients,
                        or None if skip=1.

        Returns:
            bytes: the entropy-coded tile data
        """
        # Start with the 64x64 superblock at (0, 0)
        # bsize_log2 = 4 (64x64 = 16x16 MI)
        self._process_partition(0, 0, 4, block_data)

        return self.enc.finalize()


# ── Convenience Functions ───────────────────────────────────────────

def encode_flat_tile(width, height, qindex):
    """Encode a tile where all blocks have skip=1 (all-zero coefficients).

    This is the simplest possible tile: DC prediction with zero residual.

    Args:
        width:  frame width (multiple of 4)
        height: frame height (multiple of 4)
        qindex: quantization index (not actually used since skip=1)

    Returns:
        bytes: entropy-coded tile data
    """
    # AV1 spec: MiCols = 2 * ((FrameWidth + 7) >> 3)
    mi_cols = 2 * ((width + 7) >> 3)
    mi_rows = 2 * ((height + 7) >> 3)

    # All blocks are skip=1 with no coefficients
    block_data = {}
    for r in range(mi_rows):
        for c in range(mi_cols):
            block_data[(r, c)] = (1, None)

    encoder = AV1TileEncoder(width, height, qindex)
    return encoder.encode_tile(block_data)


def encode_real_tile(width, height, qindex, block_coeffs, block_modes=None):
    """Encode a tile with real coefficient data.

    Args:
        width:        frame width (multiple of 4)
        height:       frame height (multiple of 4)
        qindex:       quantization index (0-255)
        block_coeffs: dict mapping (mi_row, mi_col) -> flat list of 16 qcoeffs
        block_modes:  dict mapping (mi_row, mi_col) -> y_mode (0-8), or None for DC

    Returns:
        bytes: entropy-coded tile data
    """
    mi_cols = 2 * ((width + 7) >> 3)
    mi_rows = 2 * ((height + 7) >> 3)

    block_data = {}
    for r in range(mi_rows):
        for c in range(mi_cols):
            if (r, c) in block_coeffs:
                qcoeffs = block_coeffs[(r, c)]
                skip = 1 if all(q == 0 for q in qcoeffs) else 0
                y_mode = DC_PRED
                if block_modes and (r, c) in block_modes:
                    y_mode = block_modes[(r, c)]
                block_data[(r, c)] = (skip, qcoeffs, y_mode)
            else:
                block_data[(r, c)] = (1, None, DC_PRED)

    encoder = AV1TileEncoder(width, height, qindex)
    return encoder.encode_tile(block_data)


# ── Self-tests ──────────────────────────────────────────────────────

if __name__ == "__main__":
    passed = 0
    failed = 0

    def check(cond, msg):
        global passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    # ── 1. TileState basics ──
    print("1. TileState basics")
    ts = TileState(4, 4)
    check(ts.get_partition_ctx(0, 0, 2) == 0, "top-left ctx=0")
    ts.set_block(0, 0, 0, DC_PRED, 1)
    check(ts.skips[0][0] == 1, "skip set")
    check(ts.y_modes[0][0] == DC_PRED, "mode set")
    check(ts.get_skip_ctx(0, 1) == 1, "skip_ctx with left=1")
    check(ts.get_skip_ctx(1, 0) == 1, "skip_ctx with above=1")

    # ── 2. Partition context ──
    print("2. Partition context")
    ts2 = TileState(4, 4)
    for r in range(4):
        for c in range(4):
            ts2.set_block(r, c, 0, DC_PRED, 1)
    ctx = ts2.get_partition_ctx(2, 2, 1)
    check(ctx == 3, f"partition ctx (2,2) bsl=1: {ctx} (above+left smaller)")

    # ── 3. Encode flat tiles of various sizes ──
    for w, h in [(4, 4), (8, 8), (16, 16), (32, 32), (64, 64)]:
        print(f"3. Encode flat {w}x{h} tile (all skip=1)")
        tile_data = encode_flat_tile(w, h, 100)
        check(len(tile_data) > 0, f"{w}x{h} tile not empty: {len(tile_data)} bytes")
        check(len(tile_data) < 500, f"{w}x{h} tile reasonable size: {len(tile_data)} bytes")
        print(f"  Flat {w}x{h} tile: {len(tile_data)} bytes")

    # ── 4. Verify CDF table structure ──
    print("4. CDF table structure")
    for bsl in [1, 2, 3, 4]:
        cdfs, nsyms = _PARTITION_CDF_BY_BSL[bsl]
        check(len(cdfs) == 4, f"W{8 << (bsl-1)} has 4 contexts")
        for ctx_idx, cdf in enumerate(cdfs):
            check(len(cdf) == nsyms + 1, f"W{8 << (bsl-1)} ctx{ctx_idx} length={len(cdf)}")
            check(cdf[nsyms - 1] == 32768, f"W{8 << (bsl-1)} ctx{ctx_idx} last CDF=32768")

    # ── 5. Verify partition symbols for 16x16 ──
    print("5. Verify symbol counts for 16x16")
    encoder = AV1TileEncoder(16, 16, 100)
    block_data = {}
    for r in range(4):
        for c in range(4):
            block_data[(r, c)] = (1, None)
    tile = encoder.encode_tile(block_data)
    check(len(tile) > 0, "16x16 tile encoded successfully")

    # ── Summary ──
    print(f"\n{'='*50}")
    total = passed + failed
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{total} tests failed")
    print(f"{'='*50}")
