# Phase 1: 4x4 DCT Transform Unit — Architecture Document

## What is the DCT and Why Does It Matter?

The **Discrete Cosine Transform (DCT)** is the mathematical heart of almost every video codec (H.264, H.265, VP9, AV1). Here's the intuition:

Raw video has a lot of redundancy. When you subtract a predicted frame from the actual frame, you get **residual pixels** — small differences that are mostly near zero, with occasional larger values. These residuals are spatially correlated: neighboring pixels tend to have similar residual values.

The DCT converts a block of spatially correlated residual pixels into **frequency coefficients**. Low-frequency coefficients capture the smooth gradients (which carry most of the energy), while high-frequency coefficients capture sharp edges and noise (which are usually small). This "energy compaction" means we can quantize (round down) the small high-frequency coefficients to zero without visible quality loss — and that's where the compression comes from.

In software terms: the DCT is like a hash function for spatial patterns, except it's perfectly invertible. It doesn't compress by itself, but it rearranges the data so that the subsequent quantization step can throw away the least important parts.

## The Transform Matrix

The AV1 4-point DCT uses integer approximations of scaled cosine basis functions:

```
T = | 64   64   64   64 |     ← DC basis (all same sign = captures average)
    | 83   36  -36  -83 |     ← Low-frequency AC (one zero crossing)
    | 64  -64  -64   64 |     ← Mid-frequency AC (two zero crossings)
    | 36  -83   83  -36 |     ← High-frequency AC (three zero crossings)
```

These constants come from:
- `64` ≈ cos(0) · scale factor (represents √2/2 · 2⁷ ≈ 90.5, rounded to 64 for power-of-2 efficiency)
- `83` ≈ cos(π/8) · 64·√2 ≈ 83.9
- `36` ≈ cos(3π/8) · 64·√2 ≈ 34.6 (rounded to 36)

The 2D transform is **separable**: we apply the 1D transform to each row, then to each column. This is mathematically equivalent to the full matrix operation `T · block · Tᵀ` but requires far fewer multiplications and maps naturally to a pipelined hardware architecture.

## Butterfly Decomposition

The 4-point DCT can be decomposed into a "butterfly" structure that reduces the number of multiplications from 16 (naive matrix multiply) to 4:

```
         x[0] ──────┬──────(+)── s0 ──┬── ×64 ──(+)── y[0]  (DC)
                     │                  │          │
         x[1] ──┬───│──(+)── s1 ──────┘── ×64 ──(-)── y[2]  (2nd AC)
                │   │
         x[2] ──┘───│──(-)── s2 ──┬── ×36 ──(+)── y[1]  (1st AC)
                     │              │          │
         x[3] ──────┘──────(-)── s3 ──┘── ×83 ──     │
                                        ── ×36 ──(-)── y[3]  (3rd AC)
                                        ── ×83 ──     │
                                   s2 ──┘              │
                                                       (uses s2×83 subtracted)
```

In code:
```
Stage 1: s0 = x[0]+x[3],  s1 = x[1]+x[2],  s2 = x[1]-x[2],  s3 = x[0]-x[3]
Stage 2: y[0] = 64·s0 + 64·s1
         y[1] = 83·s3 + 36·s2
         y[2] = 64·s0 - 64·s1
         y[3] = 36·s3 - 83·s2
```

## Bit-Width Analysis

This is the most critical analysis for hardware design. Every signal must be wide enough to hold the worst-case value, or the hardware silently produces wrong results.

**Assumptions:** Input is signed 16-bit (range -32768 to +32767).

| Stage | Description | Formula | Max |Value| | Signed Bits |
|-------|-------------|---------|----------------|-------------|
| Input | pixel_in | — | 32,768 | 16 |
| Butterfly add | s0 = x0+x3 | 32767+32767 | 65,536 | 17 |
| Butterfly sub | s3 = x0-x3 | 32767-(-32768) | 65,535 | 17 |
| Mul (64×s) | 64 · s0 | 64 × 65,536 | 4,194,304 | 23 |
| Mul (83×s) | 83 · s3 | 83 × 65,535 | 5,439,405 | 23 |
| Add (64+64) | y[0] = 64·s0+64·s1 | 2 × 4,194,304 | 8,388,608 | 24 |
| Add (83+36) | y[1] = 83·s3+36·s2 | 83×65535+36×65535 | 7,798,665 | 24 |
| **Row DCT out** | **before shift** | | **8,388,608** | **24** |
| Row round | (val+1)>>>1 | (8,388,608+1)/2 | 4,194,304 | 23 |
| **Stage1 reg** | **after row shift** | | **4,194,304** | **23 (use 24)** |
| Col butterfly | s0 = r0+r3 | 2 × 4,194,304 | 8,388,608 | 24 |
| Col mul (64×s) | 64 · s0 | 64 × 8,388,608 | 536,870,912 | 30 |
| Col add (64+64) | y[0] | 2 × 536,870,912 | 1,073,741,824 | 31 |
| Col add (83+36) | y[1] | 119 × 8,388,608 | 998,244,352 | 31 |
| **Col DCT out** | **before shift** | | **1,073,741,824** | **31** |
| Col round | (val+128)>>>8 | 1,073,741,824/256 | 4,194,304 | 23 |
| **Output** | **coeff_out** | | **4,194,304** | **23 (use 24)** |

**Design choice:** We use **24-bit signed** output width. The theoretical minimum is 23 bits, but 24 provides 1 bit of headroom and is a cleaner number for a bus width.

For the 1D DCT submodule, output width = IN_W + 9 (sufficient for all cases above).

## Pipeline Diagram

```
    Clock  ──┬────┬────┬────┬────┬────
             0    1    2    3    4    5
             │    │    │    │    │    │
Block A ─────╢════╗    │    │    │    │
valid_in=1   ║Row ║    │    │    │    │
             ║DCTs║    │    │    │    │
             ╠════╝    │    │    │    │
             │  ┌──────╢    │    │    │
             │  │ REG  ║Col │    │    │
             │  │ (24b)║DCTs║    │    │
             │  └──────╠════╝    │    │
             │         │  ┌──────╢    │
             │         │  │ REG  ║    │
             │         │  │(out) ║    │
             │         │  └──────╢    │
             │         │         │ valid_out=1 (Block A output ready)
             │         │         │    │
Block B ─────│─────────╢════╗    │    │
valid_in=1   │         ║Row ║    │    │
             │         ║DCTs║    │    │
             │         ╠════╝    │    │
             │         │  ┌──────╢    │
             │         │  │ REG  ║Col │
             │         │  │ (24b)║DCTs║
             │         │  └──────╠════╝
             │         │         │  ┌──────╢
             │         │         │  │ REG  ║
             │         │         │  │(out) ║
             │         │         │  └──────╢
             │         │         │         │ valid_out=1 (Block B output ready)
```

### Timing Summary

| Parameter | Value |
|-----------|-------|
| **Latency** | 2 clock cycles (valid_in → valid_out) |
| **Throughput** | 1 block per clock cycle (pipelined) |
| **Blocks/sec @ 100 MHz** | 100,000,000 |
| **Blocks/sec @ 250 MHz** | 250,000,000 |
| **4K frames/sec @ 250 MHz** | ~960 fps (4K has ~260,000 4x4 blocks) |

## Rounding Convention

After each 1D transform pass, we normalize by right-shifting with rounding:

```
round_shift(value, shift) = (value + (1 << (shift-1))) >>> shift
```

- **Row shift:** shift=1 → add 1, arithmetic right-shift by 1
- **Column shift:** shift=8 → add 128, arithmetic right-shift by 8

These shift values come from the HEVC/AV1 convention:
- `shift_row = log₂(N) + bitDepth - 9 = 2 + 8 - 9 = 1`
- `shift_col = log₂(N) + 6 = 2 + 6 = 8`

The `>>>` operator is **arithmetic** right shift (preserves the sign bit), which matches Python's `>>` behavior on negative numbers. Both round toward negative infinity for negative values.

## Design Decisions

1. **24-bit output width:** 23 bits is the theoretical minimum, but 24 gives headroom and is a standard bus width.

2. **Flat 1D array interface:** The module uses `pixel_in[0:15]` instead of `pixel_in[0:3][0:3]` for maximum simulator compatibility. Index mapping: `flat_index = row * 4 + col`.

3. **Parameterized 1D DCT:** The `dct4_1d` module takes `IN_W` as a parameter so the same module works for both row transforms (16-bit input) and column transforms (24-bit input).

4. **Combinational transforms, registered boundaries:** The actual DCT math is purely combinational. Registers only appear at pipeline stage boundaries. This gives the synthesis tool maximum freedom to optimize the logic.

5. **No multiplier optimization:** We use explicit `64 * s0` rather than shift-based tricks like `s0 << 6`. The synthesis tool will optimize these automatically, and the explicit form is clearer for an educational project.

6. **Arithmetic shift for rounding:** We use `>>>` (Verilog arithmetic right shift) which preserves the sign bit. This matches Python's `>>` behavior exactly, ensuring bit-exact correspondence.
