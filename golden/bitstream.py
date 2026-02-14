"""
golden/bitstream.py — AV1 Bitstream Assembly

Low-level infrastructure for building AV1 bitstreams:
  - BitstreamWriter: bit-level MSB-first writer
  - LEB128 encoding/decoding
  - OBU (Open Bitstream Unit) construction
  - Sequence header builder (still picture, monochrome)
  - Frame header builder
"""

import struct


# ── BitstreamWriter ─────────────────────────────────────────────────

class BitstreamWriter:
    """Bit-level writer that packs bits MSB-first into bytes.

    Usage::

        w = BitstreamWriter()
        w.write_bits(0b101, 3)   # write 3 bits: 1, 0, 1
        w.write_bit(1)
        w.byte_align()
        data = w.get_bytes()
    """

    def __init__(self):
        self._buf = bytearray()
        self._byte = 0       # Current byte being assembled
        self._bit_pos = 7    # Next bit position (7 = MSB, 0 = LSB)

    def write_bit(self, bit):
        """Write a single bit (0 or 1)."""
        assert bit in (0, 1), f"bit must be 0 or 1, got {bit}"
        self._byte |= (bit << self._bit_pos)
        self._bit_pos -= 1
        if self._bit_pos < 0:
            self._buf.append(self._byte)
            self._byte = 0
            self._bit_pos = 7

    def write_bits(self, value, n):
        """Write n bits from value, MSB first."""
        assert n >= 0
        if n == 0:
            return
        assert 0 <= value < (1 << n), f"value {value} doesn't fit in {n} bits"
        for i in range(n - 1, -1, -1):
            self.write_bit((value >> i) & 1)

    def write_uvlc(self, value):
        """Write an unsigned variable-length code as defined in AV1 spec."""
        if value == 0:
            self.write_bit(1)
            return
        value += 1
        n = value.bit_length()
        for _ in range(n - 1):
            self.write_bit(0)
        self.write_bits(value, n)

    def byte_align(self):
        """Pad with zeros to the next byte boundary."""
        while self._bit_pos != 7:
            self.write_bit(0)

    def trailing_bits(self):
        """Write AV1 trailing bits: a 1 followed by zeros to byte boundary."""
        self.write_bit(1)
        self.byte_align()

    def get_bytes(self):
        """Return the written data as bytes. Flushes partial byte with zero padding."""
        result = bytearray(self._buf)
        if self._bit_pos != 7:
            result.append(self._byte)
        return bytes(result)

    def bit_count(self):
        """Return total number of bits written."""
        return len(self._buf) * 8 + (7 - self._bit_pos)

    def byte_count(self):
        """Return number of complete bytes written (rounds up if partial)."""
        return len(self._buf) + (1 if self._bit_pos != 7 else 0)


# ── LEB128 ──────────────────────────────────────────────────────────

def encode_leb128(value):
    """Encode an unsigned integer as LEB128 (AV1 OBU size encoding).

    Returns: bytes
    """
    assert value >= 0
    if value == 0:
        return bytes([0])
    result = bytearray()
    while value > 0:
        byte = value & 0x7F
        value >>= 7
        if value > 0:
            byte |= 0x80   # More bytes follow
        result.append(byte)
    return bytes(result)


def decode_leb128(data):
    """Decode a LEB128 value from bytes.

    Returns: (value, bytes_consumed)
    """
    value = 0
    for i, byte in enumerate(data):
        value |= (byte & 0x7F) << (7 * i)
        if not (byte & 0x80):
            return value, i + 1
    raise ValueError("LEB128 not terminated")


# ── OBU Construction ────────────────────────────────────────────────

# OBU types (AV1 spec Section 6.2.2)
OBU_SEQUENCE_HEADER    = 1
OBU_TEMPORAL_DELIMITER = 2
OBU_FRAME_HEADER       = 3
OBU_TILE_GROUP         = 4
OBU_FRAME              = 6   # Combined frame header + tile group


def make_obu(obu_type, payload, has_size=True):
    """Build a complete OBU (header + optional size + payload).

    Args:
        obu_type: OBU type code (1-8)
        payload:  bytes payload
        has_size: if True, include LEB128 size field (required for IVF)

    Returns: bytes
    """
    # OBU header byte:
    #   forbidden           (1 bit) = 0
    #   obu_type            (4 bits)
    #   obu_extension_flag  (1 bit) = 0
    #   obu_has_size_field  (1 bit)
    #   obu_reserved_1bit   (1 bit) = 0
    has_size_bit = 1 if has_size else 0
    header_byte = (obu_type << 3) | (has_size_bit << 1)

    result = bytearray([header_byte])
    if has_size:
        result.extend(encode_leb128(len(payload)))
    result.extend(payload)
    return bytes(result)


# ── Sequence Header (Still Picture, Monochrome) ────────────────────

def build_sequence_header(width, height):
    """Build an AV1 sequence header OBU payload for a still monochrome image.

    Uses reduced_still_picture_header = 1.
    Profile 0, 8-bit, monochrome, 64x64 superblocks.
    No film grain, superres, CDEF, or loop restoration.

    Args:
        width:  frame width in pixels
        height: frame height in pixels

    Returns: bytes (OBU payload, without OBU header/size)
    """
    w = BitstreamWriter()

    # seq_profile (3 bits) = 0 (Main profile: 8/10-bit, 4:2:0 or mono)
    w.write_bits(0, 3)

    # still_picture (1 bit) = 1
    w.write_bit(1)

    # reduced_still_picture_header (1 bit) = 1
    w.write_bit(1)

    # When reduced_still_picture_header = 1, the following are inferred:
    #   timing_info_present_flag = 0
    #   decoder_model_info_present_flag = 0
    #   initial_display_delay_present_flag = 0
    #   operating_points_cnt_minus_1 = 0
    #   operating_point_idc[0] = 0

    # seq_level_idx[0] (5 bits) — level 2.0 (small resolution)
    w.write_bits(0, 5)

    # Inferred: seq_tier[0] = 0, no decoder model, no display delay

    # frame_width_bits_minus_1 (4 bits)
    width_bits = max(1, (width - 1).bit_length())
    height_bits = max(1, (height - 1).bit_length())
    w.write_bits(width_bits - 1, 4)

    # frame_height_bits_minus_1 (4 bits)
    w.write_bits(height_bits - 1, 4)

    # max_frame_width_minus_1 (width_bits bits)
    w.write_bits(width - 1, width_bits)

    # max_frame_height_minus_1 (height_bits bits)
    w.write_bits(height - 1, height_bits)

    # frame_id_numbers_present_flag: not present (inferred = 0)

    # use_128x128_superblock (1 bit) = 0 (use 64x64)
    w.write_bit(0)

    # enable_filter_intra (1 bit) = 0
    w.write_bit(0)

    # enable_intra_edge_filter (1 bit) = 0
    w.write_bit(0)

    # Inferred (reduced_still_picture_header = 1):
    #   enable_interintra_compound = 0
    #   enable_masked_compound = 0
    #   enable_warped_motion = 0
    #   enable_dual_filter = 0
    #   enable_order_hint = 0
    #   enable_jnt_comp = 0
    #   enable_ref_frame_mvs = 0
    #   seq_force_screen_content_tools = SELECT_SCREEN_CONTENT_TOOLS (2)
    #   seq_force_integer_mv = SELECT_INTEGER_MV (2)
    #   OrderHintBits = 0

    # enable_superres (1 bit) = 0
    w.write_bit(0)

    # enable_cdef (1 bit) = 0
    w.write_bit(0)

    # enable_restoration (1 bit) = 0
    w.write_bit(0)

    # ── color_config() ──
    # high_bitdepth (1 bit) = 0 (8-bit)
    w.write_bit(0)

    # mono_chrome (1 bit) = 1 (signaled for profile 0)
    w.write_bit(1)

    # color_description_present_flag (1 bit) = 0
    w.write_bit(0)

    # Since mono_chrome = 1:
    #   color_range (1 bit) = 1 (full range)
    w.write_bit(1)
    #   subsampling_x = 1, subsampling_y = 1 (inferred)
    #   chroma_sample_position = CSP_UNKNOWN (inferred)
    #   separate_uv_delta_q = 0 (inferred)
    # ── end color_config ──

    # film_grain_params_present (1 bit) = 0
    w.write_bit(0)

    # trailing_bits: 1 bit followed by zeros to byte boundary
    w.trailing_bits()

    return w.get_bytes()


# ── Frame Header (for reduced_still_picture_header) ─────────────────

def build_frame_header_bits(w, width, height, qindex):
    """Write the uncompressed frame header bits into a BitstreamWriter.

    With reduced_still_picture_header = 1, most fields are inferred:
      - frame_type = KEY_FRAME, FrameIsIntra = 1
      - show_frame = 1, error_resilient_mode = 1
      - disable_cdf_update = 0 (CDF updates enabled)
      - refresh_frame_flags = 0xFF (all slots)

    Args:
        w:      BitstreamWriter to write into
        width:  frame width in pixels
        height: frame height in pixels
        qindex: base quantization index (0-255)
    """
    # --- Fields inferred by reduced_still_picture_header ---
    # show_existing_frame = 0
    # frame_type = KEY_FRAME (0)
    # FrameIsIntra = 1
    # show_frame = 1
    # showable_frame = 0
    # error_resilient_mode = 1
    # refresh_frame_flags = 0xFF (inferred for KEY_FRAME)

    # disable_cdf_update: always read unconditionally (dav1d: first field)
    w.write_bit(0)   # disable_cdf_update = 0

    # allow_screen_content_tools:
    #   For reduced_still_picture_header, dav1d sets
    #   seqhdr->screen_content_tools = DAV1D_ADAPTIVE (2),
    #   so this field IS read from the bitstream.
    w.write_bit(0)   # allow_screen_content_tools = 0

    # force_integer_mv: NOT read (allow_screen_content_tools = 0)
    #   (would be read if allow_screen_content_tools = 1)

    # frame_size_override_flag: NOT read (reduced_still_picture_header → stays 0)
    # frame_size(): nothing read (override=0, enable_superres=0)

    # ── render_size() ──
    # render_and_frame_size_different (1 bit) = 0
    w.write_bit(0)

    # allow_intrabc: only read if allow_screen_content_tools=1, skip

    # ── tile_info() ──
    # For small frames fitting in one superblock, there's exactly 1 tile.
    # AV1 spec: MiCols = 2 * ((FrameWidth + 7) >> 3)
    # Rounds up to 8-pixel boundary, then divides by 4.
    # sbCols = (MiCols + 15) // 16  (for 64x64 SB: 16 MI per SB)
    # sbRows = (MiRows + 15) // 16
    mi_cols = 2 * ((width + 7) >> 3)
    mi_rows = 2 * ((height + 7) >> 3)
    sb_cols = (mi_cols + 15) // 16
    sb_rows = (mi_rows + 15) // 16

    # uniform_tile_spacing_flag (1 bit) = 1
    w.write_bit(1)

    # increment_tile_cols_log2: write 0 bits until TileColsLog2 reaches target
    # For 1 tile column: TileColsLog2 = 0, write a single 0
    # MaxTileWidthSb = Max_Tile_Width_B / sbSize = 4096 / 64 = 64
    # minLog2TileCols computed from ceil(sbCols / maxTileWidthSb)
    max_tile_width_sb = 4096 // 64   # = 64 SB per tile column max
    min_log2_tile_cols = 0
    while (sb_cols >> min_log2_tile_cols) > max_tile_width_sb:
        min_log2_tile_cols += 1

    # We want TileColsLog2 = max(min_log2_tile_cols, 0) = 0
    # Write 0 bits to stay at min (each bit=0 means "don't increment")
    # Need to write one 0 to indicate "no more increments"
    # The spec reads f(1) bits, incrementing TileColsLog2 while bit=1
    tile_cols_log2 = min_log2_tile_cols
    max_log2_tile_cols = tile_cols_log2  # max for our frame
    # Compute max
    while (sb_cols >> (max_log2_tile_cols + 1)) >= 1:
        max_log2_tile_cols += 1
    # Write increment bits: for each level from min to max, write 0 to stop
    if tile_cols_log2 < max_log2_tile_cols:
        w.write_bit(0)  # don't increment beyond current
    # If min == max, no bits written

    # Same for rows
    max_tile_height_sb = 4096 // 64  # = 64
    min_log2_tile_rows = 0
    tile_rows_log2 = min_log2_tile_rows
    max_log2_tile_rows = tile_rows_log2
    while (sb_rows >> (max_log2_tile_rows + 1)) >= 1:
        max_log2_tile_rows += 1
    if tile_rows_log2 < max_log2_tile_rows:
        w.write_bit(0)

    # context_update_tile_id: not written (1 tile)
    # tile_size_bytes_minus_1: not written (1 tile)
    # ── end tile_info ──

    # ── quantization_params() ──
    # base_q_idx (8 bits)
    w.write_bits(qindex, 8)

    # DeltaQYDc: read_delta_q() → delta_coded (1 bit)
    w.write_bit(0)   # no Y DC delta

    # Since mono_chrome = 1: no U/V delta_q fields

    # using_qmatrix (1 bit) = 0
    w.write_bit(0)
    # ── end quantization_params ──

    # ── segmentation_params() ──
    # segmentation_enabled (1 bit) = 0
    w.write_bit(0)
    # ── end segmentation_params ──

    # ── delta_q_params() ──
    # delta_q_present: only read when base_q_idx > 0
    if qindex > 0:
        w.write_bit(0)   # delta_q_present = 0
    # ── end delta_q_params ──

    # delta_lf_params: skipped (delta_q_present = 0)

    # ── Lossless computation ──
    # CodedLossless = 1 if qindex == 0 (and no segment deltas)
    coded_lossless = (qindex == 0)

    # ── loop_filter_params() ──
    # If CodedLossless or allow_intrabc: skip entirely
    if not coded_lossless:
        w.write_bits(0, 6)   # loop_filter_level[0] = 0
        w.write_bits(0, 6)   # loop_filter_level[1] = 0
        # NumPlanes = 1 (mono) → no U/V levels
        w.write_bits(0, 3)   # loop_filter_sharpness = 0
        w.write_bit(0)       # loop_filter_delta_enabled = 0
    # ── end loop_filter_params ──

    # cdef_params: enable_cdef = 0 → skip
    # lr_params: enable_restoration = 0 → skip

    # ── read_tx_mode() ──
    if not coded_lossless:
        w.write_bit(0)   # tx_mode_select = 0 → TX_MODE_LARGEST
    # If lossless: TX_MODE = ONLY_4X4 (inferred, nothing written)
    # ── end tx_mode ──

    # frame_reference_mode: FrameIsIntra → skip (SINGLE_REFERENCE)
    # skip_mode_params: FrameIsIntra → skip
    # allow_warped_motion: not present (FrameIsIntra)

    # reduced_tx_set (1 bit) = 1
    w.write_bit(1)

    # global_motion_params: FrameIsIntra → skip
    # film_grain_params: film_grain_params_present = 0 → skip


# ── Frame OBU Construction ──────────────────────────────────────────

def build_frame_obu(width, height, qindex, tile_data):
    """Build a complete Frame OBU payload (frame header + tile group).

    Args:
        width:     frame width in pixels
        height:    frame height in pixels
        qindex:    base quantization index (0-255)
        tile_data: bytes of entropy-coded tile data

    Returns: bytes (the full OBU payload)
    """
    w = BitstreamWriter()

    # Write uncompressed header
    build_frame_header_bits(w, width, height, qindex)

    # Byte alignment between header and tile data (AV1 spec Section 5.11.1)
    # Frame OBU uses byte_alignment() (all zero bits), NOT trailing_bits()
    w.byte_align()

    header_bytes = w.get_bytes()

    # Tile group OBU:
    # NumTiles = 1, so no tile_start_and_end_present_flag
    # No tile_size field for the last (only) tile
    # Tile data follows immediately

    return header_bytes + tile_data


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

    # ── 1. BitstreamWriter basics ──
    print("1. BitstreamWriter basics")
    w = BitstreamWriter()
    w.write_bits(0b10110, 5)
    w.write_bits(0b011, 3)
    data = w.get_bytes()
    check(data == bytes([0b10110011]), f"expected 0xB3, got {data.hex()}")

    w = BitstreamWriter()
    w.write_bit(1)
    w.write_bits(0, 7)
    data = w.get_bytes()
    check(data == bytes([0x80]), f"expected 0x80, got {data.hex()}")

    w = BitstreamWriter()
    w.write_bits(0xFF, 8)
    w.write_bits(0x00, 8)
    data = w.get_bytes()
    check(data == bytes([0xFF, 0x00]), f"expected FF00, got {data.hex()}")

    w = BitstreamWriter()
    w.write_bits(0b101, 3)
    data = w.get_bytes()
    check(data == bytes([0b10100000]), f"3-bit partial: {data.hex()}")
    check(w.bit_count() == 3, f"bit_count: {w.bit_count()}")

    # ── 2. Byte alignment and trailing bits ──
    print("2. Byte alignment and trailing bits")
    w = BitstreamWriter()
    w.write_bits(0b11, 2)
    w.byte_align()
    data = w.get_bytes()
    check(data == bytes([0b11000000]), f"align: {data.hex()}")

    w = BitstreamWriter()
    w.write_bits(0b11, 2)
    w.trailing_bits()
    data = w.get_bytes()
    check(data == bytes([0b11100000]), f"trailing: {data.hex()}")

    w = BitstreamWriter()
    w.write_bits(0xFF, 8)
    w.trailing_bits()
    data = w.get_bytes()
    check(data == bytes([0xFF, 0x80]), f"trailing at boundary: {data.hex()}")

    # ── 3. LEB128 encode/decode ──
    print("3. LEB128 encode/decode")
    for val in [0, 1, 127, 128, 255, 256, 16383, 16384, 1000000]:
        encoded = encode_leb128(val)
        decoded, nbytes = decode_leb128(encoded)
        check(decoded == val, f"LEB128 roundtrip: {val} → {encoded.hex()} → {decoded}")
        check(nbytes == len(encoded), f"LEB128 size: {nbytes} vs {len(encoded)}")

    # Specific known values
    check(encode_leb128(0) == b'\x00', "LEB128(0)")
    check(encode_leb128(127) == b'\x7f', "LEB128(127)")
    check(encode_leb128(128) == b'\x80\x01', "LEB128(128)")

    # ── 4. OBU construction ──
    print("4. OBU construction")
    obu = make_obu(OBU_TEMPORAL_DELIMITER, b'')
    # Header: type=2 → (2<<3)|0x02 = 0x12, size=0x00
    check(obu[0] == 0x12, f"TD OBU header: {obu[0]:#04x}")
    check(obu[1] == 0x00, f"TD OBU size: {obu[1]}")
    check(len(obu) == 2, f"TD OBU length: {len(obu)}")

    obu = make_obu(OBU_SEQUENCE_HEADER, b'\xAB\xCD')
    check(obu[0] == (1 << 3) | 0x02, f"SH OBU header: {obu[0]:#04x}")
    check(obu[1] == 2, f"SH OBU size")
    check(obu[2:] == b'\xAB\xCD', "SH OBU payload")

    # ── 5. Sequence header ──
    print("5. Sequence header")
    sh = build_sequence_header(16, 16)
    check(len(sh) > 0, "sequence header not empty")
    check(len(sh) < 20, f"sequence header reasonable size: {len(sh)} bytes")

    # Decode first few bits to verify
    class BitReader:
        def __init__(self, data):
            self.bits = int.from_bytes(data, 'big')
            self.total = len(data) * 8
        def read(self, n):
            val = (self.bits >> (self.total - n)) & ((1 << n) - 1)
            self.total -= n
            return val

    br = BitReader(sh)
    seq_profile = br.read(3)
    check(seq_profile == 0, f"seq_profile: {seq_profile}")
    still_picture = br.read(1)
    check(still_picture == 1, f"still_picture: {still_picture}")
    reduced = br.read(1)
    check(reduced == 1, f"reduced_still_picture_header: {reduced}")
    level = br.read(5)
    check(level == 0, f"seq_level_idx: {level}")

    print(f"  Sequence header: {len(sh)} bytes = {sh.hex()}")

    # ── 6. Frame header ──
    print("6. Frame header")
    w = BitstreamWriter()
    build_frame_header_bits(w, 16, 16, 100)
    w.trailing_bits()
    fh = w.get_bytes()
    check(len(fh) > 0, "frame header not empty")
    check(len(fh) < 10, f"frame header reasonable size: {len(fh)} bytes")
    print(f"  Frame header (qindex=100): {len(fh)} bytes = {fh.hex()}")

    # Lossless case
    w = BitstreamWriter()
    build_frame_header_bits(w, 16, 16, 0)
    w.trailing_bits()
    fh0 = w.get_bytes()
    print(f"  Frame header (qindex=0): {len(fh0)} bytes = {fh0.hex()}")
    check(len(fh0) < len(fh), "lossless header shorter (no LF/TX)")

    # ── 7. Complete OBU assembly ──
    print("7. Complete OBU assembly")
    td = make_obu(OBU_TEMPORAL_DELIMITER, b'')
    sh_obu = make_obu(OBU_SEQUENCE_HEADER, build_sequence_header(16, 16))
    frame_obu = make_obu(OBU_FRAME, build_frame_obu(16, 16, 100, b'\x00' * 10))
    full = td + sh_obu + frame_obu
    check(len(full) > 0, "full bitstream assembled")
    print(f"  Full frame: {len(full)} bytes")
    print(f"    TD:    {len(td)} bytes")
    print(f"    SH:    {len(sh_obu)} bytes")
    print(f"    Frame: {len(frame_obu)} bytes")

    # ── Summary ──
    print(f"\n{'='*50}")
    if failed == 0:
        print(f"ALL {passed} TESTS PASSED")
    else:
        print(f"FAILED: {failed}/{passed + failed} tests failed")
    print(f"{'='*50}")
