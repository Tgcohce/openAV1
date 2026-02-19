# Phase 7: Directional Intra Prediction

## Overview

Phase 7 adds the 8 AV1 nominal directional prediction modes to OpenAV1,
upgrading from DC-only (1 mode) to a full 9-mode predictor. This is the
single biggest compression quality improvement to the encoder.

For 4x4 blocks, AV1 does NOT signal angle deltas (only blocks >= 8x8
use the +/-9 degree fine-tuning), so we implement exactly the 8 nominal
angles plus DC.

## The 9 Intra Prediction Modes

| Mode | ID | Angle | Zone | dx  | dy  | Description |
|------|----|-------|------|-----|-----|-------------|
| DC_PRED   | 0 | N/A  | -    | -   | -   | Average of neighbors |
| V_PRED    | 1 | 90   | -    | -   | -   | Copy above row |
| H_PRED    | 2 | 180  | -    | -   | -   | Copy left column |
| D45_PRED  | 3 | 45   | 1    | 64  | -   | Diagonal, top-right to bottom-left |
| D135_PRED | 4 | 135  | 2    | 64  | 64  | Diagonal, top-left to bottom-right |
| D113_PRED | 5 | 113  | 2    | 27  | 151 | Near-vertical, tilted left |
| D157_PRED | 6 | 157  | 2    | 151 | 27  | Near-horizontal, tilted up |
| D203_PRED | 7 | 203  | 3    | -   | 27  | Near-horizontal, tilted down |
| D67_PRED  | 8 | 67   | 1    | 27  | -   | Near-vertical, tilted right |

dx/dy values are from the AV1 `dr_intra_derivative` table (libaom reconintra.h).

## How Directional Prediction Works

### Zone Classification

- **Zone 1** (angle < 90): D45, D67 -- uses above reference pixels only
- **Zone 2** (90 < angle < 180): D113, D135, D157 -- uses both above and left
- **Zone 3** (angle > 180): D203 -- uses left reference pixels only
- **Special**: V_PRED (90) = direct copy of above; H_PRED (180) = direct copy of left

### Bilinear Interpolation

For each pixel (r, c) in the 4x4 block, the prediction traces a line backward
at the specified angle to the reference edge. The intersection is usually
between two reference pixels, so a 2-tap interpolation is used:

```
pred[r][c] = ((32 - weight) * ref[idx] + weight * ref[idx+1] + 16) >> 5
```

where `weight` is the 5-bit fractional position (0-31).

### Reference Pixel Extension

For a 4x4 block, up to 8 reference pixels are needed per edge (4 direct
neighbors + 4 extension). When the extension pixels are not available
(e.g., at the right edge of the frame), the last available pixel is repeated.

## Mode Decision

The encoder uses a SAD (Sum of Absolute Differences) heuristic:

1. Try all available modes (based on neighbor availability)
2. For each mode, compute the prediction block
3. Compute SAD = sum of |original - prediction| over all 16 pixels
4. Pick the mode with lowest SAD

This is a simple heuristic, not full rate-distortion optimization.
It produces valid AV1 bitstreams with reasonable mode choices.

## Bitstream Changes

The prediction mode is signaled per block using the `y_mode` syntax element
with CDF-based arithmetic coding. The CDF is context-dependent:

- Context = (above_block_mode_ctx, left_block_mode_ctx)
- Each context maps to a 5-element group via `Intra_Mode_Context[]`
- CDF table: `Default_Intra_Frame_Y_Mode_Cdf[5][5]` (13 symbols)

The CDF table and context derivation were already implemented in Phase 5
(`av1_tile.py`), but always used with DC_PRED. Phase 7 passes the actual
chosen mode through the pipeline.

## Compression Results

| Image | DC-only | Mode Decision | Savings |
|-------|---------|---------------|---------|
| Horizontal gradient 16x16 | 49 B | 35 B | **28.6%** |
| Vertical gradient 16x16 | 49 B | 34 B | **30.6%** |
| Checkerboard 16x16 | 101 B | 60 B | **40.6%** |
| Diagonal gradient 16x16 | 52 B | 46 B | **11.5%** |
| Random noise 16x16 | 189 B | 195 B | -3.2% |
| Random noise 64x64 | 2481 B | 2581 B | -4.0% |

Mode decision significantly improves compression for structured images.
Random noise shows slight overhead because mode signaling costs bits when
all modes are equally bad (no exploitable structure).

## Mode Distribution (200 random images, 10871 blocks)

```
DC_PRED     : 34.8%  (still dominant for random content)
V_PRED      :  6.5%
H_PRED      :  6.3%
D45_PRED    :  7.7%
D135_PRED   :  5.2%
D113_PRED   :  9.3%
D157_PRED   :  9.2%
D203_PRED   :  9.9%
D67_PRED    : 11.2%
```

## Verification

- 200 random images across 5 frame sizes (4x4 to 64x64)
- Random qindex values (1-255)
- All decode successfully with ffmpeg (libdav1d)
- Dual-decoder verification: ffmpeg and dav1d produce identical output
- 0 decode failures, 0 dual-decoder mismatches
- All existing 7 RTL intra_encode tests pass (no regression)

## File Changes

### New Files
- `golden/directional_pred.py` -- All 9 prediction modes + reference extension
- `golden/mode_decision.py` -- SAD-based mode selection heuristic
- `test_phase7.py` -- Comprehensive test suite (39 tests)
- `docs/phase7_directional.md` -- This document

### Modified Files
- `golden/encode_frame.py` -- Mode decision integration in encode pipeline
- `golden/av1_tile.py` -- Pass y_mode through block_data to tile encoder

## Known Limitations

1. No angle deltas for 4x4 blocks (spec-correct: AV1 only signals deltas for >= 8x8)
2. No SMOOTH/PAETH modes (modes 9-12 in AV1) -- could be added later
3. SAD heuristic, not full RDO -- simple but effective
4. RTL not yet updated -- Python golden model only for now
5. Below-left extension pixels not available in raster scan order
