# Phase 5: AV1 Bitstream Assembly

## Overview

Phase 5 bridges the gap between the hardware encoder pipeline (Phases 1-4) and a real-world decodable video file. It implements the software golden models for AV1 bitstream construction: entropy coding, tile packaging, OBU framing, frame headers, sequence headers, and IVF container output.

The result: a complete Python encoder that produces `.ivf` files decodable by ffmpeg (libdav1d).

```
pixels ──► [tile encoder] ──► [frame OBU] ──► [IVF container] ──► .ivf file
            (partition +       (header +        (DKIF header +     decodable by
             entropy)           tile data)       frame wrapper)     ffmpeg/dav1d
```

## AV1 Bitstream Structure

### OBU (Open Bitstream Unit)

AV1 organizes data into OBUs, each with a 1-byte header and optional LEB128-encoded size:

```
┌─────────────────────────────────────────────────────┐
│  OBU Header (1 byte)                                │
│  ┌─────┬──────────┬───────────┬──────────┬────────┐ │
│  │ 0   │ type(4)  │ ext(1)    │ has_sz(1)│ rsv(1) │ │
│  │ fbd │          │ (always 0)│ (=1)     │ (=0)   │ │
│  └─────┴──────────┴───────────┴──────────┴────────┘ │
│  Size (LEB128, variable length)                     │
│  Payload (type-specific)                            │
└─────────────────────────────────────────────────────┘
```

A single AV1 frame in an IVF container consists of three OBUs concatenated:

| OBU Type | Code | Description |
|----------|------|-------------|
| Temporal Delimiter | 2 | Empty marker signaling frame boundary |
| Sequence Header | 1 | Codec configuration (resolution, features, color) |
| Frame | 6 | Combined frame header + tile group data |

### Sequence Header (reduced_still_picture_header)

For still pictures, AV1 provides a minimal header format that eliminates temporal coding fields:

```
seq_profile              (3 bits) = 0    (Main profile)
still_picture            (1 bit)  = 1
reduced_still_picture_hdr(1 bit)  = 1
seq_level_idx            (5 bits) = 0    (Level 2.0)
frame_width_bits_m1      (4 bits)
frame_height_bits_m1     (4 bits)
max_frame_width_m1       (N bits)
max_frame_height_m1      (N bits)
use_128x128_superblock   (1 bit)  = 0    (64x64 SBs)
enable_filter_intra      (1 bit)  = 0
enable_intra_edge_filter (1 bit)  = 0
enable_superres          (1 bit)  = 0
enable_cdef              (1 bit)  = 0
enable_restoration       (1 bit)  = 0
high_bitdepth            (1 bit)  = 0    (8-bit)
mono_chrome              (1 bit)  = 1
color_description_present(1 bit)  = 0
color_range              (1 bit)  = 1    (full range)
film_grain_params_present(1 bit)  = 0
trailing_bits
```

### Frame Header

With `reduced_still_picture_header = 1`, many fields are inferred (frame_type=KEY, show_frame=1, error_resilient=1, etc.). The bitstream reads only:

| # | Field | Bits | Notes |
|---|-------|------|-------|
| 1 | disable_cdf_update | 1 | Always read |
| 2 | allow_screen_content_tools | 1 | seq_force = ADAPTIVE(2) |
| 3 | render_and_frame_size_different | 1 | = 0 (no render size) |
| 4 | uniform_tile_spacing_flag | 1 | + increment bits if needed |
| 5 | base_q_idx | 8 | Quantization index |
| 6 | delta_q_y_dc | 1 | read_delta_q flag |
| 7 | using_qmatrix | 1 | = 0 |
| 8 | segmentation_enabled | 1 | = 0 |
| 9 | delta_q_present | 1 | Only if qindex > 0 |
| 10 | loop_filter_level[0] | 6 | Only if not lossless |
| 11 | loop_filter_level[1] | 6 | Only if not lossless |
| 12 | loop_filter_sharpness | 3 | Only if not lossless |
| 13 | loop_filter_delta_enabled | 1 | Only if not lossless |
| 14 | tx_mode_select | 1 | Only if not lossless |
| 15 | reduced_tx_set | 1 | Always read |

**Total: 34 bits** (non-lossless monochrome with single tile)

### Frame OBU vs Frame Header OBU

A critical detail: **Frame OBU (type 6)** uses `byte_alignment()` (all zero bits) between the header and tile data. **Frame Header OBU (type 3)** uses `trailing_bits()` (a 1-bit followed by zero padding). Mixing these up causes a `zero_bit out of range` decode error.

## AV1 Entropy Coding

### Daala EC (Asymmetric Numeral Systems variant)

AV1 uses a range coder derived from Daala, operating with:
- 15-bit range (32768 max)
- 16-bit low accumulator
- CDF-based probability tables

The encoder maintains `rng` (range) and `low` (accumulator), narrowing the interval for each symbol. When `rng < 32768`, it renormalizes by shifting both values left and emitting carry bits.

### Tile Data

For our simplified encoder (DC intra prediction, skip=1), the tile bitstream contains:

1. **Partition tree**: signals "no split" for each 64x64 → 32x32 → 16x16 → 8x8 → 4x4 level
2. **Block header per 4x4 block**: prediction mode (DC_PRED) + skip flag (=1)
3. **No transform coefficients**: skip=1 means all-zero residual

The partition tree and block headers are encoded using Daala EC with AV1's default CDFs from the specification.

## IVF Container

IVF (Indeo Video Format) is a simple container used for testing:

```
┌──────────────────────────────────────────────┐
│ IVF Header (32 bytes)                        │
│   signature: "DKIF"                          │
│   version: 0                                 │
│   header_size: 32                            │
│   codec: "AV01"                              │
│   width, height                              │
│   timebase_num, timebase_den                 │
│   num_frames                                 │
├──────────────────────────────────────────────┤
│ Frame 0 Header (12 bytes)                    │
│   frame_size (4 bytes, little-endian)        │
│   timestamp  (8 bytes, little-endian)        │
│ Frame 0 Data (concatenated OBUs)             │
│   [TD OBU][SH OBU][Frame OBU]               │
└──────────────────────────────────────────────┘
```

## Verification

All output files are verified by decoding with ffmpeg (libdav1d 1.4.2):

| Size | qindex | Pixels | Status |
|------|--------|--------|--------|
| 4x4 | 100 | 16, all=128 | PASS |
| 8x8 | 100 | 64, all=128 | PASS |
| 16x16 | 100 | 256, all=128 | PASS |
| 32x32 | 100 | 1024, all=128 | PASS |
| 64x64 | 100 | 4096, all=128 | PASS |
| 16x16 | 0 | 256, all=128 | PASS |
| 16x16 | 255 | 256, all=128 | PASS |

All decoded pixels are 128 (mid-gray), matching the DC prediction output for a flat image with no neighbors and skip=1.

## File Map

| File | Description |
|------|-------------|
| `golden/bitstream.py` | BitstreamWriter, LEB128, OBU construction, seq/frame headers |
| `golden/ivf.py` | IVF container writer/reader |
| `golden/av1_entropy.py` | AV1 Daala EC entropy encoder (CDF-based range coder) |
| `golden/av1_tile.py` | AV1 tile data encoder (partition tree + block modes) |
| `golden/encode_frame.py` | Full frame encoder: tile → OBUs → IVF |
| `scripts/encode_image.py` | CLI tool for encoding images to IVF |
| `sim/run_phase5.sh` | Phase 5 test runner |

## Known Limitations

1. **Flat output only** — current tile encoder uses skip=1 (zero residual), so all decoded pixels are 128 regardless of input. Actual pixel data encoding requires wiring the DCT+quantizer output into the tile bitstream.
2. **Single tile** — frames limited to one 64x64 superblock (max 64x64 pixels).
3. **Monochrome only** — no chroma plane support.
4. **No temporal coding** — still picture mode only (no inter prediction, no frame references).
5. **Default CDFs only** — no CDF adaptation or forward updates.
