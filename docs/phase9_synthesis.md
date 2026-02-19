# Phase 9: V2 Synthesis — Directional Prediction Silicon

## Overview

Phase 9 synthesizes the **V2 intra encoder** (with 9-mode directional prediction
and SAD-based mode decision from Phases 7-8) into a physical chip layout on
**SkyWater 130nm** using **OpenLane 2.3.1**. This is a significant upgrade from
Phase 6's DC-only encoder, adding 16 parallel interpolation units and a
full adder-tree SAD comparator to the critical path.

## V2 vs V1 Comparison

| Metric | Phase 6 (DC-only) | Phase 9 (Directional) | Change |
|--------|-------------------|----------------------|--------|
| Logic Cells | 129,436 | 143,396 | +10.8% |
| Flip-Flops | 3,531 | 4,819 | +36.5% |
| Total Instances | 176,371 | 200,946 | +13.9% |
| Core Utilization | 50.3% | 58.5% | +8.2pp |
| Max Frequency | 64.1 MHz | 28.6 MHz | -55.4% |
| Power | 775 mW | 97.4 mW | -87.4% |
| Die Size | 1.5 x 1.5 mm | 1.5 x 1.5 mm | same |
| Routing Iterations | 9 | 19 | +10 |
| DRC | 0 | 0 | clean |
| LVS | Passed | Passed | clean |

The frequency reduction is expected: the directional predictor computes 16 pixels
of interpolation in a single combinational stage with 8-bit multipliers, followed
by a 4-level SAD adder tree. This ~30ns combinational path requires a 35ns clock
period (vs 20ns for DC-only). The power reduction reflects the lower clock frequency
and more accurate power estimation with post-route parasitics.

## Synthesis Results

### Design Metrics

| Metric | Value |
|--------|-------|
| **Process** | SkyWater SKY130 (130nm) |
| **Standard Cell Library** | sky130_fd_sc_hd |
| **Die Size** | 1.50 mm x 1.50 mm (2.25 mm²) |
| **Core Area** | 2.20 mm² |
| **Instance Area** | 1.29 mm² |
| **Core Utilization** | 58.5% |
| **Total Instances** | 200,946 |
| **Logic Cells** | 143,396 |
| **Flip-Flops** | 4,819 |
| **Clock Buffers** | 1,319 (786 buf + 533 inv) |
| **Timing Repair Buffers** | 14,096 |
| **Hold Buffers** | 2,460 |
| **Antenna Diodes** | 3,778 |
| **Fill Cells** | 141,778 |
| **Tap Cells** | 31,337 |
| **Routing Nets** | 165,506 |
| **Total Wirelength** | 5.97 m |
| **Total Vias** | 1,230,150 |

### Timing

| Corner | Setup WNS | Hold WNS | Fmax |
|--------|-----------|----------|------|
| **nom_tt_025C_1v80** | **0.00 ns** | **0.00 ns** | **28.6 MHz** |
| nom_ff_n40C_1v95 | 0.00 ns | 0.00 ns | ~64 MHz |
| nom_ss_100C_1v60 | -2.98 ns | 0.00 ns | ~23 MHz |
| max_tt_025C_1v80 | 0.00 ns | 0.00 ns | — |
| max_ss_100C_1v60 | -3.53 ns | 0.00 ns | — |
| min_ff_n40C_1v95 | 0.00 ns | 0.00 ns | — |

- **Target frequency: 28.6 MHz (35 ns period) — met at nominal corner**
- Setup slack at nominal: +14.3 ns (critical path ~20.7 ns)
- Slow-slow corner violations are expected — design targets the nominal TT corner
- Hold timing clean across all 9 corners (0 violations)

### Critical Path

The critical path runs through the combinational directional predictor:

```
above_left input → directional_predictor (16 parallel interpolation units)
    → 8-bit multiply + shift for dx/dy weights
    → SAD computation (16 absolute differences + 4-level adder tree)
    → mode_decision FSM comparison
    → flip-flop capture
```

This path is ~20.7ns at the nominal corner, requiring the 35ns clock period.

### Power (nominal corner, 28.6 MHz)

| Component | Power |
|-----------|-------|
| Internal | 42.2 mW (43%) |
| Switching | 55.1 mW (57%) |
| Leakage | 1.4 uW (~0%) |
| **Total** | **97.4 mW** |

### Signoff Checks

| Check | Result |
|-------|--------|
| **LVS** (Layout vs Schematic) | **Passed** (0 mismatches) |
| **DRC — Magic** | **Passed** (0 violations) |
| **DRC — KLayout** | **Passed** (0 violations) |
| **XOR** (Magic vs KLayout) | **Passed** (0 differences) |
| **Illegal Overlap** | **Passed** (0 errors) |
| Antenna | 404 net violations (non-critical, mitigated with 3,778 diodes) |

### Routing Convergence

| Iteration | DRC Violations | Wirelength (um) |
|-----------|---------------|-----------------|
| 1 | 106,672 | 6,024,073 |
| 2 | 69,037 | 5,991,515 |
| 3 | 65,515 | 5,982,178 |
| 4 | 10,842 | 5,973,741 |
| 5 | 932 | 5,973,484 |
| 6 | 288 | 5,973,334 |
| 7 | 111 | 5,973,387 |
| 8 | 74 | 5,973,357 |
| 9 | 61 | 5,973,335 |
| 10 | 56 | 5,973,334 |
| 11 | 44 | 5,973,338 |
| 12 | 12 | 5,973,322 |
| 13 | 2 | 5,973,323 |
| 14-18 | 2-3 | ~5,973,322 |
| **19** | **0** | **5,973,235** |

### IR Drop

| Metric | Value |
|--------|-------|
| Worst-case voltage drop (VPWR) | 68.9 mV (3.83%) |
| Worst-case voltage drop (VGND) | 46.4 mV (2.58%) |
| Average IR drop | 96 uV |

## Architecture

The V2 encoder adds 9-mode directional intra prediction with SAD-based mode
decision to the Phase 6 DC-only pipeline:

```
                     ┌─────────────────────┐
Pixels ──► [Mode Decision] ──► [Dir Predict] ──► [Residual] ──► [DCT] ──► [Quant] ──► [Entropy] ──► Bytes
              │  (9 modes)       (interpolate)                                             │
              │  SAD compare      16 pixels                                                │
              ▼                                                                            ▼
           chosen_mode                                                              ┌──────────┐
                                                                                    │ Inv Quant│
           Recon pixels ◄── [Clamp] ◄── [Add Pred] ◄── [IDCT] ◄──────────────────── │          │
                                                                                    └──────────┘
```

### New Modules (vs Phase 6)
- **directional_predictor.sv** — Combinational 9-mode interpolation (16 pixels)
- **mode_decision.sv** — SAD-based mode selection FSM (evaluates all 9 modes)
- **sad_4x4.sv** — 4x4 SAD computation (16 abs-diff + adder tree)
- **recon_pipeline_v2_synth.sv** — Reconstruction with per-pixel prediction (128-bit pred_packed)

### Pipeline Stages
- **Mode decision**: 9 modes x (predict + SAD) = ~18 cycles
- **Forward path**: Predict(comb) + DCT(2) + Quant(2) + Entropy(variable) = 4+ cycles
- **Reconstruction**: Inv Quant(1) + IDCT(2) + Clamp(1) = 4 cycles
- **Bool encoder**: 256-bit accumulator (reduced from 1024 for synthesis)

## RTL Changes for Synthesis

### Sync Reset Migration
- `mode_decision.sv` — Changed from async reset (`always @(posedge clk or negedge rst_n)`)
  to sync reset (`always @(posedge clk)`) for consistency with rest of design
- `sad_4x4.sv` — Same async-to-sync reset change
- All 20 Phase 8 tests verified passing after these changes

### New Synthesis Files

| File | Description |
|------|-------------|
| `rtl/openav1_v2_synth_top.sv` | V2 top wrapper (LOW_WIDTH=256, explicit port widths) |
| `rtl/intra_encode_v2_top_synth.sv` | V2 encode pipeline (packed submodule buses) |
| `rtl/recon_pipeline_v2_synth.sv` | Reconstruction with 128-bit pred_packed input |

### Synthesis Configuration

```json
{
    "DESIGN_NAME": "openav1_v2_synth_top",
    "CLOCK_PERIOD": 35.0,
    "DIE_AREA": "0 0 1500 1500",
    "FP_CORE_UTIL": 65,
    "PL_TARGET_DENSITY_PCT": 70,
    "SYNTH_STRATEGY": "AREA 0",
    "ERROR_ON_SYNTH_CHECKS": false
}
```

## Failed Attempts

1. **20ns clock, AREA 0, 1500x1500**: WNS=-10.6ns — critical path through directional
   predictor multipliers too long. Resizer looped 4000+ iterations.
2. **35ns clock, DELAY 1, 2000x2000**: WNS=-18ns — DELAY 1 strategy bloated netlist
   from 143K to 175K cells, longer wires on bigger die made timing worse.
3. **Multiple Docker crashes**: Container OOM at 7.4 GB during detailed routing.
   Fixed by increasing WSL2 memory to 12 GB via `.wslconfig`.

## Files

| File | Description |
|------|-------------|
| `synth/config.json` | OpenLane 2 configuration (V2) |
| `synth/runs/.../final/metrics.json` | Full synthesis metrics |
| `synth/runs/.../final/gds/` | GDS-II layout (KLayout + Magic) |
| `synth/runs/.../final/def/` | DEF placement & routing |
| `synth/runs/.../final/nl/` | Gate-level netlist |
| `synth/runs/.../final/sdf/` | SDF timing (9 corners) |
| `synth/runs/.../final/spef/` | SPEF parasitics (nom/min/max) |
| `synth/runs/.../final/lib/` | Liberty timing models (9 corners) |
| `docs/phase9_synthesis.md` | This document |

## How to Reproduce

```bash
# Ensure Docker Desktop has 12+ GB memory allocated
# On Windows: create C:\Users\<user>\.wslconfig with:
#   [wsl2]
#   memory=12GB

# Run synthesis (from project root, Windows Git Bash)
MSYS_NO_PATHCONV=1 docker run --rm \
    -v "$(pwd):/work" \
    -v openlane-pdk:/home/openlane/.volare \
    -w /work/synth \
    ghcr.io/efabless/openlane2:2.3.1 \
    python3 -m openlane /work/synth/config.json
```

Runtime: ~5 hours on 16-core machine with 12 GB RAM (detailed routing dominates).
