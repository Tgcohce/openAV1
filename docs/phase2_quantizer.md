# Phase 2: AV1 Coefficient Quantizer

## Overview

The quantizer divides each DCT coefficient by a quality-dependent step size,
reducing precision to achieve compression. It sits immediately after the
4x4 DCT from Phase 1 in the encoder pipeline.

## Quantization Formula

For each coefficient `x` with quantizer step size `q`:

```
sign       = (x < 0) ? -1 : 1
abs_x      = |x|
round_off  = (q * 21 + 32) >> 6      // ≈ q/3 rounding bias
dividend   = abs_x + round_off
quantized  = dividend / q
result     = sign * saturate(quantized, 32767)
```

- DC coefficient `[0][0]` uses `dc_quant[qindex]`
- AC coefficients (all others) use `ac_quant[qindex]`
- `qindex` ranges from 0 (finest/lossless-like) to 255 (coarsest)

## Multiply-by-Reciprocal

Hardware division is expensive. We replace it with:

```
reciprocal = ceil(2^33 / quant)
quantized  = (dividend * reciprocal) >> 33
```

With `RECIP_BITS = 33`, this gives **bit-exact** results for all inputs in
our operating range:

- Max |DCT coefficient| = 4,194,304 (24-bit signed)
- Max quant step = 1,847 (AC at qindex=255)
- Max dividend = 4,194,304 + 606 = 4,194,910

Proof that N=33 suffices: for correctness we need
`dividend * (quant - 1) < 2^N` for all dividends and quants.
Worst case: 4,194,910 * 1,846 = 7,743,803,860 < 8,589,934,592 = 2^33. ✓

## Architecture

```
coeff_in ──► [Stage 1: abs/sign + ROM lookup] ──► REG
                                                     │
                              quant_out ◄── REG ◄── [Stage 2: multiply + shift + saturate + sign]
```

### Stage 1 (Combinational → Register)
- Compute `abs(coeff)` and extract sign bit for all 16 coefficients
- ROM lookup: `dc_quant`, `ac_quant`, `dc_recip`, `ac_recip` from `qindex`
- Compute rounding offsets: `(quant * 21 + 32) >> 6`

### Stage 2 (Combinational → Register)
- Compute dividend: `abs + round_offset` (25 bits)
- Multiply: `dividend * reciprocal` (59-bit product)
- Shift: `product >> 33` (26-bit quotient)
- Saturate: clamp to [0, 32767] (15-bit unsigned magnitude)
- Sign restore: negate if original coefficient was negative
- Output: 16-bit signed

### ROM Tables
| ROM | Entries | Width | Source |
|-----|---------|-------|--------|
| DC_QUANT_ROM | 256 | 11 bits | AV1 spec dc_quant[] |
| AC_QUANT_ROM | 256 | 11 bits | AV1 spec ac_quant[] |
| DC_RECIP_ROM | 256 | 34 bits | ceil(2^33 / dc_quant) |
| AC_RECIP_ROM | 256 | 34 bits | ceil(2^33 / ac_quant) |

## Bit-Width Analysis

| Signal | Width | Range |
|--------|-------|-------|
| coeff_in | 24-bit signed | [-8,388,608, +8,388,607] |
| abs_coeff | 24-bit unsigned | [0, 8,388,608] |
| round_offset | 10-bit unsigned | [0, 606] |
| dividend | 25-bit unsigned | [0, 8,389,214] |
| reciprocal | 34-bit unsigned | [4,650,750, 2,147,483,648] |
| product | 59-bit unsigned | [0, ~1.8 × 10^16] |
| quotient | 26-bit unsigned | [0, ~2,097,304] |
| quant_out | 16-bit signed | [-32,767, +32,767] |

## Pipeline Timing

| Module | Latency | Throughput |
|--------|---------|------------|
| quantizer (standalone) | 2 cycles | 1 block/cycle |
| dct_quant_pipe (DCT + quant) | 4 cycles | 1 block/cycle |

## Full Pipeline (dct_quant_pipe)

```
pixel_in ──► [dct4x4] ──► [quantizer] ──► quant_out
  + qindex    2 cyc         2 cyc
              │
              └── qindex delay line (2 FF stages)
```

The `qindex` input is delayed by 2 clock cycles internally so it arrives
at the quantizer aligned with the DCT output.

## File Map

| File | Description |
|------|-------------|
| `golden/quant_tables.py` | AV1 DC/AC quant lookup tables (256 entries each) |
| `golden/quantize.py` | Python golden model + reciprocal verification |
| `rtl/quantizer.sv` | Multiply-by-reciprocal quantizer (2-cycle pipeline) |
| `rtl/dct_quant_pipe.sv` | DCT → Quantizer wrapper (4-cycle pipeline) |
| `tb/test_quantizer.py` | Standalone quantizer Cocotb testbench (8 tests) |
| `tb/test_dct_quant.py` | Full pipeline Cocotb testbench (7 tests) |
| `tb/Makefile.quant` | Build for standalone quantizer tests |
| `tb/Makefile.pipe` | Build for full pipeline tests |
| `sim/run_phase2.sh` | WSL simulation script (runs all Phase 2 tests) |

## Verification

The golden model (`golden/quantize.py`) includes exhaustive reciprocal
verification that tests all boundary cases (multiples of quant ± 1) for
every quant value in the AV1 tables. This ensures the multiply-by-reciprocal
approach matches true integer division for all possible inputs.

The RTL testbenches verify:
- 1000+ random blocks, bit-exact against golden model
- All 256 qindex values
- Back-to-back pipeline operation
- Edge cases (saturation, maximum coefficients, zero inputs)
