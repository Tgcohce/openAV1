#!/usr/bin/env python3
"""
scripts/validate_bitstream.py — AV1 Bitstream Structural Validator

Validates the structure of an AV1 IVF file by parsing OBU headers,
sequence header, and frame header. Does NOT decode tile data (that
requires a full AV1 decoder) but verifies everything else matches.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.bitstream import decode_leb128
from golden.ivf import read_ivf_header, read_ivf_frame


def parse_obus(data):
    """Parse an OBU chain and return list of (type, payload_bytes)."""
    obus = []
    pos = 0
    while pos < len(data):
        hdr_byte = data[pos]
        forbidden = (hdr_byte >> 7) & 1
        obu_type = (hdr_byte >> 3) & 0xF
        has_extension = (hdr_byte >> 2) & 1
        has_size = (hdr_byte >> 1) & 1
        reserved = hdr_byte & 1
        pos += 1

        if has_extension:
            ext_byte = data[pos]
            pos += 1

        if has_size:
            size, nbytes = decode_leb128(data[pos:])
            pos += nbytes
            payload = data[pos:pos + size]
            pos += size
        else:
            payload = data[pos:]
            pos = len(data)

        obu_name = {1: 'SH', 2: 'TD', 3: 'FH', 4: 'TG', 6: 'Frame'}.get(obu_type, f'?{obu_type}')
        obus.append((obu_type, obu_name, payload, forbidden, reserved))

    return obus


class BitReader:
    """Read bits from a byte array, MSB-first."""
    def __init__(self, data):
        self.data = data
        self.bit_pos = 0

    def read_bits(self, n):
        val = 0
        for _ in range(n):
            byte_idx = self.bit_pos >> 3
            bit_idx = 7 - (self.bit_pos & 7)
            if byte_idx < len(self.data):
                val = (val << 1) | ((self.data[byte_idx] >> bit_idx) & 1)
            else:
                val <<= 1
            self.bit_pos += 1
        return val

    def read_bit(self):
        return self.read_bits(1)

    def read_uvlc(self):
        """Read AV1 unsigned variable-length code."""
        leading_zeros = 0
        while self.read_bit() == 0:
            leading_zeros += 1
            if leading_zeros > 32:
                raise ValueError("UVLC too long")
        if leading_zeros == 0:
            return 0
        value = self.read_bits(leading_zeros)
        return value + (1 << leading_zeros) - 1


def validate_sequence_header(payload):
    """Parse and validate a reduced still picture sequence header."""
    br = BitReader(payload)

    seq_profile = br.read_bits(3)
    still_picture = br.read_bit()
    reduced_still_picture_header = br.read_bit()

    print(f"    seq_profile: {seq_profile}")
    print(f"    still_picture: {still_picture}")
    print(f"    reduced_still_picture: {reduced_still_picture_header}")

    if not reduced_still_picture_header:
        print("    WARNING: Not reduced still picture, can't parse further")
        return

    # seq_level_idx[0]
    seq_level = br.read_bits(5)
    print(f"    seq_level: {seq_level}")

    # Frame dimensions
    frame_width_bits_minus_1 = br.read_bits(4)
    frame_height_bits_minus_1 = br.read_bits(4)
    width = br.read_bits(frame_width_bits_minus_1 + 1) + 1
    height = br.read_bits(frame_height_bits_minus_1 + 1) + 1
    print(f"    frame_size: {width}x{height}")

    # use_128x128_superblock (0 = 64x64)
    use_128x128 = br.read_bit()
    print(f"    use_128x128_superblock: {use_128x128}")

    # enable_filter_intra
    enable_filter_intra = br.read_bit()
    print(f"    enable_filter_intra: {enable_filter_intra}")

    # enable_intra_edge_filter
    enable_intra_edge_filter = br.read_bit()
    print(f"    enable_intra_edge_filter: {enable_intra_edge_filter}")

    # enable_superres
    enable_superres = br.read_bit()
    print(f"    enable_superres: {enable_superres}")

    # enable_cdef
    enable_cdef = br.read_bit()
    print(f"    enable_cdef: {enable_cdef}")

    # enable_restoration
    enable_restoration = br.read_bit()
    print(f"    enable_restoration: {enable_restoration}")

    # Color config
    high_bitdepth = br.read_bit()
    print(f"    high_bitdepth: {high_bitdepth}")

    mono_chrome = br.read_bit()
    print(f"    mono_chrome: {mono_chrome}")

    # color_description_present_flag
    color_desc = br.read_bit()
    print(f"    color_description_present: {color_desc}")

    if mono_chrome:
        color_range = br.read_bit()
        print(f"    color_range: {color_range} ({'full' if color_range else 'limited'})")

    # film_grain_params_present
    film_grain = br.read_bit()
    print(f"    film_grain_params_present: {film_grain}")

    return {"width": width, "height": height, "mono_chrome": mono_chrome}


def validate_frame_obu(payload, seq_info):
    """Parse frame OBU header (reduced still picture)."""
    br = BitReader(payload)

    print(f"    Frame OBU payload: {len(payload)} bytes")

    # Uncompressed header fields for reduced_still_picture_header
    disable_cdf_update = br.read_bit()
    print(f"    disable_cdf_update: {disable_cdf_update}")

    # allow_screen_content_tools
    allow_sct = br.read_bit()
    print(f"    allow_screen_content_tools: {allow_sct}")

    # render_and_frame_size_different
    render_diff = br.read_bit()
    print(f"    render_and_frame_size_different: {render_diff}")

    # Tile info
    uniform_tile_spacing = br.read_bit()
    print(f"    uniform_tile_spacing_flag: {uniform_tile_spacing}")

    if uniform_tile_spacing:
        # Read tile column/row increments (each terminated by 0)
        tile_cols_log2 = 0
        while br.read_bit():
            tile_cols_log2 += 1
        tile_rows_log2 = 0
        while br.read_bit():
            tile_rows_log2 += 1
        print(f"    tile_cols_log2: {tile_cols_log2}, tile_rows_log2: {tile_rows_log2}")

    # base_q_idx
    base_q_idx = br.read_bits(8)
    print(f"    base_q_idx: {base_q_idx}")

    # DeltaQYDc
    delta_q_y_dc_present = br.read_bit()
    print(f"    delta_q_y_dc_present: {delta_q_y_dc_present}")

    # using_qmatrix
    using_qmatrix = br.read_bit()
    print(f"    using_qmatrix: {using_qmatrix}")

    # segmentation_enabled
    segmentation = br.read_bit()
    print(f"    segmentation_enabled: {segmentation}")

    # delta_q_present (if qindex > 0)
    if base_q_idx > 0:
        delta_q_present = br.read_bit()
        print(f"    delta_q_present: {delta_q_present}")

    # Loop filter
    lf_level0 = br.read_bits(6)
    lf_level1 = br.read_bits(6)
    lf_sharpness = br.read_bits(3)
    lf_delta_enabled = br.read_bit()
    print(f"    lf: level=[{lf_level0},{lf_level1}], sharpness={lf_sharpness}, delta={lf_delta_enabled}")

    # tx_mode_select
    tx_mode_select = br.read_bit()
    print(f"    tx_mode_select: {tx_mode_select}")

    # reduced_tx_set
    reduced_tx_set = br.read_bit()
    print(f"    reduced_tx_set: {reduced_tx_set}")

    header_bits = br.bit_pos
    print(f"    Header bits: {header_bits}")

    # Byte alignment (all zeros to next byte boundary)
    while br.bit_pos % 8 != 0:
        align_bit = br.read_bit()
        assert align_bit == 0, f"byte_alignment bit should be 0, got {align_bit}"

    tile_data_start = br.bit_pos // 8
    tile_data = payload[tile_data_start:]
    print(f"    Tile data starts at byte {tile_data_start}, {len(tile_data)} bytes")

    return {"base_q_idx": base_q_idx, "tile_data_size": len(tile_data)}


def validate_ivf(filename):
    """Validate an IVF file containing AV1 frames."""
    print(f"Validating: {filename}")
    print(f"File size: {os.path.getsize(filename)} bytes")

    with open(filename, 'rb') as f:
        hdr = read_ivf_header(f)
        print(f"IVF header: codec={hdr['codec']}, {hdr['width']}x{hdr['height']}, "
              f"fps={hdr['fps_num']}/{hdr['fps_den']}, frames={hdr['num_frames']}")

        for i in range(hdr['num_frames']):
            frame_data, timestamp = read_ivf_frame(f)
            print(f"\nFrame {i} (ts={timestamp}): {len(frame_data)} bytes")

            obus = parse_obus(frame_data)
            seq_info = None
            for obu_type, name, payload, forbidden, reserved in obus:
                print(f"  OBU {name} (type={obu_type}): {len(payload)} bytes")
                if forbidden:
                    print(f"    WARNING: forbidden bit set")
                if obu_type == 1:  # Sequence Header
                    seq_info = validate_sequence_header(payload)
                elif obu_type == 6:  # Frame
                    if seq_info:
                        validate_frame_obu(payload, seq_info)
                    else:
                        print("    WARNING: Frame OBU before Sequence Header")

    print(f"\nValidation complete.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        # Default: encode and validate a test image
        import tempfile
        from golden.encode_frame import encode_real_ivf

        # Generate gradient test image
        pixels = []
        for y in range(16):
            for x in range(16):
                pixels.append(int(255 * x / 15))

        with tempfile.NamedTemporaryFile(suffix='.ivf', delete=False) as tmp:
            ivf_path = tmp.name

        try:
            encode_real_ivf(ivf_path, 16, 16, 100, pixels)
            validate_ivf(ivf_path)
        finally:
            os.unlink(ivf_path)
    else:
        validate_ivf(sys.argv[1])
