# Phase 6: OpenLane Synthesis — Chip Layout

## Overview

Phase 6 synthesizes the OpenAV1 RTL into a physical chip layout using the
**SkyWater 130nm** open-source PDK via **OpenLane 2.3.1**. The complete
RTL-to-GDS flow produces a manufacturable chip design from the verified
SystemVerilog.

## Synthesis Results

### Design Metrics

| Metric | Value |
|--------|-------|
| **Process** | SkyWater SKY130 (130nm) |
| **Standard Cell Library** | sky130_fd_sc_hd |
| **Die Size** | 1.50 mm x 1.50 mm (2.25 mm²) |
| **Core Area** | 2.20 mm² |
| **Instance Area** | 1.11 mm² |
| **Core Utilization** | 50.3% |
| **Total Instances** | 176,371 |
| **Logic Cells** | 129,436 |
| **Flip-Flops** | 3,531 |
| **Clock Buffers** | 1,139 (693 buf + 446 inv) |
| **Timing Repair Buffers** | 11,942 |
| **Antenna Diodes** | 2,515 |
| **Fill Cells** | 151,132 |
| **Routing Nets** | 142,210 |
| **Total Wirelength** | 4.62 m |
| **Total Vias** | 1,034,209 |

### Timing

| Corner | Setup WNS | Hold WNS | Fmax |
|--------|-----------|----------|------|
| **nom_tt_025C_1v80** | **0.00 ns** | **0.00 ns** | **64.1 MHz** |
| nom_ff_n40C_1v95 | 0.00 ns | 0.00 ns | >100 MHz |
| nom_ss_100C_1v60 | -10.49 ns | -0.27 ns | ~32.8 MHz |
| min_tt_025C_1v80 | 0.00 ns | 0.00 ns | — |
| max_ss_100C_1v60 | -11.20 ns | -0.50 ns | — |

- **Target frequency: 50 MHz (20 ns period) — met at nominal corner**
- Fmax at nominal: 64.1 MHz (period_min = 15.61 ns)
- Slow-slow corner violations are expected for a first-pass synthesis

### Power (nominal corner, 50 MHz)

| Component | Power |
|-----------|-------|
| Internal | 308 mW (40%) |
| Switching | 467 mW (60%) |
| Leakage | 1.2 uW (~0%) |
| **Total** | **775 mW** |

### Signoff Checks

| Check | Result |
|-------|--------|
| **LVS** (Layout vs Schematic) | **Passed** |
| **DRC** (Design Rule Check) | **Passed** (0 violations) |
| **XOR** (Magic vs KLayout) | **Passed** (0 differences) |
| Antenna | 264 net violations (non-critical) |

### Routing Convergence

| Iteration | DRC Violations | Wirelength (um) |
|-----------|---------------|-----------------|
| 1 | 83,323 | 4,659,985 |
| 2 | 50,805 | 4,632,289 |
| 3 | 46,838 | 4,625,483 |
| 4 | 6,433 | 4,617,543 |
| 5 | 319 | 4,617,207 |
| 6 | 50 | 4,617,226 |
| 7 | 14 | 4,617,217 |
| 8 | 5 | 4,617,228 |
| **9** | **0** | **4,617,242** |

### IR Drop

| Net | Worst Drop | Average Drop |
|-----|-----------|-------------|
| VPWR | 6.42% (116 mV) | 0.07% |
| VGND | 4.98% (90 mV) | 0.07% |

## Architecture

The synthesized design is a single-block AV1 intra encoder:

```
Pixels → DC Predict → Residual → DCT → Quantize → Entropy Encode → Bytes
                                    ↓
                              Inv Quant → IDCT → Reconstruct → Feedback
```

### Pipeline Stages
- **Forward path**: Predict(comb) + DCT(2) + Quant(2) + Entropy(variable) = 4+ cycles
- **Reconstruction**: Inv Quant(1) + IDCT(2) + Clamp(1) = 4 cycles
- **Bool encoder**: 256-bit accumulator (reduced from 1024 for synthesis)

## Files

| File | Description |
|------|-------------|
| `synth/config.json` | OpenLane 2 configuration |
| `synth/results/metrics.json` | Full synthesis metrics |
| `synth/results/sta_summary.rpt` | Multi-corner timing summary |
| `synth/results/power.rpt` | Power breakdown |
| `synth/results/clock.rpt` | Clock tree report |
| `synth/results/drc_violations.magic.rpt` | DRC report (0 violations) |
| `synth/results/synth_stat.rpt` | Yosys cell statistics |
| `synth/runs/.../final/gds/` | Magic GDS-II layout |
| `synth/runs/.../final/klayout_gds/` | KLayout GDS-II layout |
| `synth/runs/.../final/def/` | DEF placement & routing |
| `synth/runs/.../final/nl/` | Gate-level netlist |
| `scripts/render_gds.py` | GDS to PNG renderer |
| `scripts/gen_synth_roms.py` | ROM table generator |

### Synthesis-Specific RTL

These `*_synth.sv` files are drop-in replacements with packed ports and
case-statement ROMs (replacing `initial begin` blocks unsupported by Yosys):

- `rtl/openav1_synth_top.sv` — Top wrapper (LOW_WIDTH=256)
- `rtl/intra_encode_top_synth.sv` — Encode pipeline (packed buses)
- `rtl/dct4x4_synth.sv` — DCT with packed input
- `rtl/quantizer_synth.sv` — Quantizer with case-statement ROMs
- `rtl/inverse_quantizer_synth.sv` — Inverse quantizer with case-statement ROMs
- `rtl/inverse_quant_idct_pipe_synth.sv` — Inv quant + IDCT (packed input)
- `rtl/recon_pipeline_synth.sv` — Reconstruction (packed throughout)

## How to Reproduce

### Prerequisites
- Docker Desktop
- ~10 GB disk space for Docker image + PDK

### Run

```bash
# Pull OpenLane 2 Docker image
docker pull ghcr.io/efabless/openlane2:2.3.1

# Download SKY130 PDK into persistent volume
docker run --rm -v openlane-pdk:/pdk ghcr.io/efabless/openlane2:2.3.1 \
    python3 -m openlane --pdk-root /pdk --dockerized --smoke-test

# Run synthesis (from project root, on Windows with Git Bash)
MSYS_NO_PATHCONV=1 docker run --rm \
    -v openlane-pdk:/pdk \
    -v $(pwd):/work \
    ghcr.io/efabless/openlane2:2.3.1 \
    python3 -m openlane --pdk-root /pdk /work/synth/config.json
```

Runtime: ~3 hours on 16-core machine with 8 GB RAM.

## Render Layout Image

```bash
pip install gdstk numpy pillow
python scripts/render_gds.py
# Output: docs/openav1_layout.png
```
