# Phase 4: Intra Prediction + Full Encode Pipeline

## Overview

Phase 4 closes the encoder loop. An encoder doesn't just transform and quantize — it must also **locally decode** each block to produce the exact pixels the decoder will see. These reconstructed pixels (not the originals) become the neighbors for predicting the next block. Without this feedback loop, encoder and decoder predictions diverge, and quality collapses.

Phase 4 adds three things:

1. **Inverse path** — inverse quantizer + inverse DCT (undoes the forward path)
2. **DC intra predictor** — fills a 4x4 block with the average of its neighbors
3. **Full intra_encode_top** — wires prediction, forward path, entropy, and reconstruction into a single module

## What Is Intra Prediction?

In video coding, "intra" means encoding a block using only information from the current frame (no motion estimation). The simplest intra mode is **DC prediction**: fill the entire 4x4 block with a single value computed from already-reconstructed neighbors.

```
  ┌─────────────┐
  │  above[0:3] │  ← 4 pixels from the row above (reconstructed)
  ├─┬───────────┤
  │L│           │
  │e│  4×4      │  ← DC prediction fills all 16 pixels
  │f│  block    │     with avg(above + left)
  │t│           │
  └─┴───────────┘
```

The prediction is subtracted from the original to produce a residual:

```
residual = original - prediction
```

Residuals are typically small (the prediction is close), so DCT + quantization can compress them efficiently. The smaller the residual, the more coefficients quantize to zero, and the fewer bytes the entropy coder needs.

### DC Prediction Formula

```
Both neighbors:   pred = (sum(above[0:3]) + sum(left[0:3]) + 4) >> 3
Above only:       pred = (sum(above[0:3]) + 2) >> 2
Left only:        pred = (sum(left[0:3]) + 2) >> 2
No neighbors:     pred = 128  (mid-gray)
```

The `+4` and `+2` are rounding biases for unbiased division.

## The Reconstruction Feedback Loop

This is the core insight of Phase 4. The encoder must maintain a "local decode" that mirrors the decoder exactly:

```
original ──► [predict] ──► residual ──► [DCT] ──► [quant] ──┬──► [entropy] ──► bytes
                ▲                                             │
                │                                             │
                │         ┌───────────────────────────────────┘
                │         │
                │         ▼
                │    [inv quant] ──► [inv DCT] ──► decoded residual
                │                                        │
                │                                        ▼
                └──────── recon = clip(pred + decoded_residual, 0, 255)
                          │
                          └──► neighbors for NEXT block
```

**Critical rule**: the next block's prediction uses the *reconstructed* pixels, not the originals. If the encoder used originals but the decoder used reconstructed pixels, predictions would differ, errors would accumulate, and quality would degrade catastrophically.

## Inverse Path Architecture

### Inverse Quantizer (`inverse_quantizer.sv`)

Simple multiplication — undoes the divide-by-reciprocal:

```
dequant_coeff = qcoeff × quant_step
```

where `quant_step` comes from the same AV1 ROM tables used in the forward quantizer. This is exact — no approximation needed.

- **Latency:** 1 cycle (combinational multiply → registered output)
- **Bit-widths:** 16-bit signed input × 11-bit unsigned quant → 24-bit signed output

### Inverse DCT (`idct4x4.sv`)

The inverse DCT uses the transposed transform matrix T^T:

```
T^T = | 64   83   64   36 |
      | 64   36  -64  -83 |
      | 64  -36  -64   83 |
      | 64  -83   64  -36 |
```

Applied in reverse order compared to forward:
1. Column inverse transforms (shift by 7)
2. Row inverse transforms (shift by 12)

Total inverse shift = 7 + 12 = 19, which cancels the forward DCT's scaling factor.

- **Latency:** 2 cycles (same pipeline structure as forward DCT)
- **Roundtrip accuracy:** max error ≤ 1 LSB across all tested inputs

### Inverse Pipeline (`inverse_quant_idct_pipe.sv`)

Chains inverse quantizer → inverse DCT:

```
qcoeff_in ──► [inv_quant: 1 cyc] ──► [idct4x4: 2 cyc] ──► pixel_out
              Total: 3 cycles
```

## Reconstruction Pipeline (`recon_pipeline.sv`)

Adds prediction and clamping after the inverse pipeline:

```
qcoeff_packed ──► [inv_quant_idct_pipe: 3 cyc] ──► decoded_residual
                                                         │
pred_val ─────► [3-cycle delay line] ──► pred_d3 ───────(+)
                                                         │
                                                    clip [0,255]
                                                         │
                                                    [output reg: 1 cyc]
                                                         │
                                                    recon_packed
```

- **Latency:** 4 cycles total (3 inverse + 1 output register)
- **Clamping:** `recon = max(0, min(255, pred + decoded_residual))`

## Full Intra Encode Top (`intra_encode_top.sv`)

### Block Diagram

```
                            ┌──────────────────────────────────────────────────────┐
                            │                 intra_encode_top                      │
                            │                                                      │
original_packed ──► [unpack] ──► [DC predict] ──► [residual] ──► [DCT] ──► [quant]─┤
                            │     (comb)          (comb)        2 cyc    2 cyc     │
above_packed ───────────────┤                                                      │
left_packed  ───────────────┤         ┌────────────────────────────────────────────┘
has_above ──────────────────┤         │                     │
has_left  ──────────────────┤         │                     │
                            │         ▼                     ▼
qindex ─────────────────────┤   [coeff_bool_top]    [recon_pipeline]
                            │    (entropy enc)        4 cycles
flush ──────────────────────┤         │                     │
                            │         ▼                     ▼
                            │    byte_valid/out       recon_valid/packed
                            │    flush_done           recon_packed
                            │    total_bytes                │
                            │         │                     │
                            │         └───┬─────────────────┘
                            │             ▼
                            │        block_done (both paths complete)
                            │        busy
                            └──────────────────────────────────────────────────────┘
```

### Pipeline Timing

| Stage | Cycle | Description |
|-------|-------|-------------|
| DC Predict | 0 | Combinational: compute pred_val from neighbors |
| Residual | 0 | Combinational: original - pred_val |
| DCT Row | 0→1 | Row butterflies → register |
| DCT Col | 1→2 | Column butterflies → register |
| Quant Stage 1 | 2→3 | abs/sign + ROM lookup → register |
| Quant Stage 2 | 3→4 | multiply + shift + saturate → register |
| **Forward path done** | **4** | **quant_valid fires** |
| Inv Quant | 4→5 | ROM lookup + multiply → register |
| IDCT Col | 5→6 | Column inverse butterflies → register |
| IDCT Row | 6→7 | Row inverse butterflies → register |
| Add + Clamp | 7→8 | pred + residual + clamp → register |
| **Recon done** | **8** | **recon_valid fires** |

Entropy encoding starts at cycle 4 and takes a variable number of cycles depending on the magnitudes of the quantized coefficients.

### Delay Lines

The `qindex` and `pred_val` inputs must be delayed to align with their consumers:

| Signal | Delay | Consumer |
|--------|-------|----------|
| `qindex_d1/d2` | 2 cycles | Quantizer (aligns with DCT output) |
| `qindex_d3/d4` | 4 cycles | Recon pipeline (aligns with quant output) |
| `pred_d1..d4` | 4 cycles | Recon pipeline (aligns with quant output) |

### DC Prediction Inlining

DC prediction is implemented as inline combinational logic in `intra_encode_top.sv`, not as a `dc_predictor` submodule instantiation. This avoids Icarus Verilog's unpacked array output port bug (see Phase 1 docs). The standalone `dc_predictor.sv` module exists for unit testing.

### Block-Done Tracking

The module tracks completion of both the entropy path and reconstruction path:

```verilog
wire both_done = (entropy_done_reg || entropy_block_done) &&
                 (recon_done_reg   || recon_valid);
```

`block_done` is a **registered one-cycle pulse** (not combinational) to avoid race conditions with `active_reg` clearing in the same NBA region.

## Quality Metrics

### PSNR at Various Quality Levels

Measured on a 16x16 random image (pixels in [20, 235]):

| qindex | Compressed Bytes | Ratio | PSNR |
|--------|-----------------|-------|------|
| 10 | 585 | 0.44x | 69.2 dB |
| 50 | 524 | 0.49x | 52.2 dB |
| 100 | 450 | 0.57x | 46.7 dB |
| 150 | 299 | 0.86x | 39.3 dB |
| 200 | 177 | 1.45x | 31.6 dB |

At low qindex (high quality), compressed size exceeds raw size because the entropy coder overhead dominates for small images. Compression ratio improves with larger images and higher qindex.

For a 16x16 smooth gradient image at qindex=50: **170 bytes** (1.51x compression), **53.8 dB** PSNR.

### DCT ↔ IDCT Roundtrip Accuracy

The forward DCT → inverse DCT roundtrip (without quantization) has a maximum error of **≤ 1 LSB** across all tested inputs. This is due to integer rounding in the shift operations. The rounding is deterministic and matches between Python and RTL bit-exactly.

## File Map

| File | Description |
|------|-------------|
| `golden/inverse_quant.py` | Inverse quantizer golden model |
| `golden/inverse_dct.py` | Inverse DCT golden model |
| `golden/predictor.py` | DC predictor + residual + reconstruct golden model |
| `golden/encode_pipeline.py` | Full intra encode pipeline golden model |
| `rtl/inverse_quantizer.sv` | Inverse quantizer (1-cycle, signed multiply) |
| `rtl/idct4_1d.sv` | 4-point 1D inverse DCT butterfly (combinational) |
| `rtl/idct4x4.sv` | 4x4 2D inverse DCT (2-cycle pipeline) |
| `rtl/inverse_quant_idct_pipe.sv` | Inv quant → IDCT wrapper (3-cycle) |
| `rtl/dc_predictor.sv` | DC predictor (combinational, for unit testing) |
| `rtl/recon_pipeline.sv` | Reconstruction: inv pipe + pred add + clamp (4-cycle) |
| `rtl/intra_encode_top.sv` | Full intra encode pipeline top module |
| `tb/test_inverse.py` | Inverse path Cocotb testbench (7 tests) |
| `tb/test_predictor.py` | DC predictor Cocotb testbench (5 tests) |
| `tb/test_intra_encode.py` | Full pipeline Cocotb testbench (7 tests) |
| `tb/Makefile.inv` | Build for inverse path tests |
| `tb/Makefile.pred` | Build for predictor tests |
| `tb/Makefile.intra` | Build for full pipeline tests |

## Verification

### Test Coverage (19 tests total)

**Inverse path (7 tests):**
- Zero block, single DC, all-ones, random 1000 blocks, max coefficients, qindex sweep, lossless at qindex=0

**DC predictor (5 tests):**
- All neighbor combinations, rounding edge cases, 1000 random blocks, residual computation, reconstruction with clipping

**Full pipeline integration (7 tests):**
- Reset, single block (no neighbors), single block (with left), 100 random blocks reconstruction accuracy, two sequential blocks with feedback, row of 4 blocks with neighbor propagation, qindex sweep

All tests verify bit-exact match between RTL and Python golden model.

## Known Limitations

1. **DC prediction only** — AV1 supports 13 intra modes (DC, vertical, horizontal, 10 angular). Only DC is implemented.
2. **4x4 blocks only** — AV1 supports transform sizes up to 64x64.
3. **No rate-distortion optimization** — qindex is user-specified, not adaptively chosen.
4. **Entropy coder overhead** — the simple probability-128 bool coder compresses poorly for small images. Context-adaptive probabilities would improve this significantly.
5. **Unary magnitude cap** — coefficient magnitudes are capped at 2^15-1 by the unary coding scheme (MAX_MAG_BITS=15).
