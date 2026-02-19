# OpenAV1

An open-source hardware AV1 intra encoder, built from scratch in SystemVerilog and verified bit-exact against Python golden models. Supports monochrome still-picture encoding with 4x4 DCT and 9 intra prediction modes (DC + 8 angular) with SAD-based mode decision (up to 64x64 pixels). Synthesized to a physical chip layout (GDS-II) on SkyWater 130nm with zero DRC/LVS violations. Designed as both a functional encoder and an educational resource for learning hardware design through real-world video codec implementation.

## Current Status: Phase 9 — V2 Chip Layout (Directional Prediction Silicon)

The V2 encoder — with 9 intra prediction modes (DC + 8 angular) and SAD-based mode decision — has been synthesized into a physical chip layout (GDS-II) on **SkyWater 130nm** using OpenLane 2. The design passes LVS and DRC with zero violations.

![OpenAV1 V2 Chip Layout](docs/openav1_layout.png)

### Synthesis Results

| Metric | V1 (Phase 6, DC-only) | V2 (Phase 9, Directional) |
|--------|----------------------|--------------------------|
| Process | SkyWater SKY130 (130nm) | SkyWater SKY130 (130nm) |
| Die Size | 1.50 x 1.50 mm | 1.50 x 1.50 mm |
| Logic Cells | 129,436 | 143,396 (+10.8%) |
| Flip-Flops | 3,531 | 4,819 (+36.5%) |
| Core Utilization | 50.3% | 58.5% |
| Max Frequency | 64.1 MHz | 28.6 MHz |
| Power | 775 mW | 97.4 mW |
| DRC | 0 violations | 0 violations |
| LVS | Passed | Passed |

The V2 frequency reduction is expected: the directional predictor computes 16 pixels of interpolation in a single combinational stage with 8-bit multipliers, followed by a 4-level SAD adder tree. This ~20.7ns critical path requires a 35ns clock period (vs 15.6ns for DC-only). The power reduction reflects the lower clock frequency and more accurate post-route parasitic extraction.

### Encoder Pipeline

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

- **Phase 1 (complete):** Pipelined 4x4 2D DCT (2-cycle latency, 1 block/cycle)
- **Phase 2 (complete):** AV1 quantizer with multiply-by-reciprocal (2-cycle latency)
- **Phase 3 (complete):** Bool encoder + coefficient encoder (variable latency)
- **Phase 4 (complete):** DC intra prediction + reconstruction feedback loop
- **Phase 5 (complete):** AV1 bitstream assembly — OBUs, headers, tile encoding, IVF output
- **Phase 6 (complete):** V1 chip layout — OpenLane 2 synthesis, LVS/DRC clean, 64 MHz
- **Phase 7 (complete):** Directional prediction golden model — 9 AV1 intra modes + SAD mode decision
- **Phase 8 (complete):** RTL directional predictor + mode decision + SAD — 34 new tests (91 total RTL)
- **Phase 9 (complete):** V2 chip layout — directional prediction silicon, 28.6 MHz, DRC/LVS clean
- **Full pipeline:** Mode decision (~18 cycles) + encode (4 cycles) + entropy (variable) + reconstruction (4 cycles)
- **Verification:** 2331+ golden model tests + 91 RTL tests across 12 suites

## Project Structure

```
openav1/
├── README.md
├── LICENSE
├── .gitignore
├── requirements.txt
├── docs/
│   ├── phase1_transform.md          # DCT architecture doc
│   ├── phase2_quantizer.md          # Quantizer architecture doc
│   ├── phase4_predictor.md          # Intra prediction + full pipeline doc
│   ├── phase5_bitstream.md          # AV1 bitstream format + tile encoding doc
│   ├── phase6_synthesis.md          # V1 chip synthesis results + methodology
│   ├── phase7_directional.md        # Directional prediction golden model doc
│   ├── phase9_synthesis.md          # V2 chip synthesis results + methodology
│   └── openav1_layout.png           # Chip layout image
├── golden/
│   ├── dct4x4.py                    # Forward DCT golden model
│   ├── quant_tables.py              # AV1 DC/AC quant lookup tables
│   ├── quantize.py                  # Quantizer golden model
│   ├── bool_coder.py                # Bool encoder/decoder golden model
│   ├── coeff_encode.py              # Coefficient-to-symbol mapping
│   ├── inverse_quant.py             # Inverse quantizer golden model
│   ├── inverse_dct.py               # Inverse DCT golden model
│   ├── predictor.py                 # DC intra predictor golden model
│   ├── encode_pipeline.py           # Full intra encode pipeline golden model
│   ├── bitstream.py                 # BitstreamWriter + OBU + seq/frame headers
│   ├── ivf.py                       # IVF container writer/reader
│   ├── av1_entropy.py               # AV1 Daala EC entropy encoder
│   ├── av1_coeff.py                 # AV1 coefficient coding (Golomb + CDF)
│   ├── av1_tile.py                  # AV1 tile data encoder
│   ├── encode_frame.py              # Full frame encoder → IVF output
│   ├── directional_pred.py          # 9-mode directional prediction golden model
│   └── mode_decision.py             # SAD-based mode decision golden model
├── rtl/
│   ├── dct4_1d.sv                   # 4-point 1D DCT butterfly (combinational)
│   ├── dct4x4.sv                    # 4x4 2D DCT (2-cycle pipeline)
│   ├── quantizer.sv                 # Coefficient quantizer (2-cycle pipeline)
│   ├── dct_quant_pipe.sv            # DCT → Quantizer wrapper (4-cycle)
│   ├── clz16.sv                     # 16-bit count-leading-zeros
│   ├── bool_encoder.sv              # Bool encoder (1024-bit accumulator)
│   ├── coeff_encoder.sv             # Coefficient → symbol state machine
│   ├── coeff_bool_top.sv            # Entropy encoder wrapper
│   ├── idct4_1d.sv                  # 4-point 1D inverse DCT butterfly
│   ├── idct4x4.sv                   # 4x4 2D inverse DCT (2-cycle pipeline)
│   ├── inverse_quantizer.sv         # Inverse quantizer (1-cycle)
│   ├── inverse_quant_idct_pipe.sv   # Inv quant → IDCT wrapper (3-cycle)
│   ├── dc_predictor.sv              # DC predictor (combinational, unit test)
│   ├── recon_pipeline.sv            # V1 reconstruction: inv path + add pred (4-cycle)
│   ├── intra_encode_top.sv          # V1 full intra encode pipeline top module
│   ├── directional_predictor.sv     # 9-mode directional interpolation (combinational)
│   ├── sad_4x4.sv                   # 4x4 SAD computation (16 abs-diff + adder tree)
│   ├── mode_decision.sv             # SAD-based mode selection FSM (9 modes)
│   ├── intra_encode_v2_top.sv       # V2 full intra encode with directional prediction
│   ├── openav1_synth_top.sv         # V1 synthesis top wrapper (LOW_WIDTH=256)
│   ├── openav1_v2_synth_top.sv      # V2 synthesis top wrapper (LOW_WIDTH=256)
│   └── *_synth.sv                   # Synthesis variants (packed ports + case ROMs)
├── tb/
│   ├── test_dct4x4.py              # DCT testbench (7 tests)
│   ├── test_quantizer.py           # Quantizer testbench (8 tests)
│   ├── test_dct_quant.py           # DCT+Quant pipeline testbench (7 tests)
│   ├── test_bool_encoder.py        # Bool encoder testbench (10 tests)
│   ├── test_coeff_encoder.py       # Entropy integration testbench (6 tests)
│   ├── test_inverse.py             # Inverse path testbench (7 tests)
│   ├── test_predictor.py           # DC predictor testbench (5 tests)
│   ├── test_intra_encode.py        # Full pipeline testbench (7 tests)
│   ├── test_sad.py                 # SAD computation testbench (5 tests)
│   ├── test_directional_pred.py    # Directional predictor testbench (14 tests)
│   ├── test_mode_decision.py       # Mode decision testbench (7 tests)
│   ├── test_intra_v2.py            # V2 full pipeline testbench (8 tests)
│   ├── Makefile                    # DCT test build
│   ├── Makefile.quant              # Quantizer test build
│   ├── Makefile.pipe               # DCT+Quant pipeline test build
│   ├── Makefile.bool               # Bool encoder test build
│   ├── Makefile.coeff_enc          # Entropy integration test build
│   ├── Makefile.inv                # Inverse path test build
│   ├── Makefile.pred               # DC predictor test build
│   ├── Makefile.intra              # Full pipeline test build
│   ├── Makefile.sad                # SAD test build
│   ├── Makefile.dir_pred           # Directional predictor test build
│   ├── Makefile.mode_dec           # Mode decision test build
│   └── Makefile.intra_v2           # V2 full pipeline test build
├── scripts/
│   ├── encode_image.py              # CLI tool: encode images to AV1 IVF
│   ├── gen_synth_roms.py            # Generate synthesis-compatible ROM modules
│   ├── render_chip.py               # Render GDS-II layout to PNG
│   └── run_hardened_tests.py        # Run full 2331+ test suite
├── synth/
│   ├── config.json                  # OpenLane 2 synthesis configuration
│   └── runs/.../final/              # GDS-II, DEF, netlist, SDF, SPEF outputs
├── sim/
│   ├── run_wsl.sh                  # Phase 1 WSL simulation script
│   ├── run_phase2.sh               # Phase 2 simulation script
│   ├── run_phase3.sh               # Phase 3 simulation script
│   ├── run_phase4.sh               # Phase 4 simulation script (all 57 tests)
│   └── run_phase5.sh               # Phase 5 bitstream tests + ffmpeg decode
└── tools/
    └── compare.py                  # Bit-exact comparison utility
```

## Prerequisites

### Required

- **Python 3.9+** — for the golden model and testbench
- **Cocotb 2.0+** — Python-based hardware testbench framework
- **Icarus Verilog 12.x** — SystemVerilog simulator (recommended for this project)

### Optional

- **GTKWave** — waveform viewer for debugging

### Installation

```bash
# Python packages
pip install -r requirements.txt

# Icarus Verilog (Ubuntu/Debian via WSL)
sudo apt install iverilog make

# GTKWave (optional)
sudo apt install gtkwave
```

## Running the Simulation

### Quick start (WSL recommended on Windows)

```bash
# Run all 57 V1 RTL tests across Phases 1-4
cat sim/run_phase4.sh | wsl bash

# Run Phase 5 bitstream tests + ffmpeg decode validation
cat sim/run_phase5.sh | wsl bash

# Run Phase 8 directional prediction tests (34 tests)
wsl bash -lc "cd /mnt/c/Users/tolga/cursor/openAV1/tb && make -f Makefile.sad SIM=icarus"
wsl bash -lc "cd /mnt/c/Users/tolga/cursor/openAV1/tb && make -f Makefile.dir_pred SIM=icarus"
wsl bash -lc "cd /mnt/c/Users/tolga/cursor/openAV1/tb && make -f Makefile.mode_dec SIM=icarus"
wsl bash -lc "cd /mnt/c/Users/tolga/cursor/openAV1/tb && make -f Makefile.intra_v2 SIM=icarus"

# Encode a test image to IVF (decodable by ffmpeg)
python scripts/encode_image.py --width 16 --height 16 --pattern gray output.ivf
ffmpeg -i output.ivf -f rawvideo -pix_fmt gray decoded.raw

# Run golden models standalone
python -m golden.encode_frame       # Full encoder + ffmpeg test
python -m golden.bitstream          # Bitstream writer + OBU tests
python -m golden.av1_entropy        # Daala EC entropy coder tests
python -m golden.av1_tile           # Tile encoder tests
python golden/encode_pipeline.py    # RTL pipeline golden model

# Run individual RTL test suites
cd tb && make SIM=icarus                         # Phase 1: DCT
cd tb && make -f Makefile.quant SIM=icarus       # Phase 2a: Quantizer
cd tb && make -f Makefile.pipe SIM=icarus        # Phase 2b: DCT+Quant pipeline
cd tb && make -f Makefile.bool SIM=icarus        # Phase 3a: Bool encoder
cd tb && make -f Makefile.coeff_enc SIM=icarus   # Phase 3b: Entropy integration
cd tb && make -f Makefile.inv SIM=icarus         # Phase 4a: Inverse path
cd tb && make -f Makefile.pred SIM=icarus        # Phase 4b: DC predictor
cd tb && make -f Makefile.intra SIM=icarus       # Phase 4c: Full pipeline
cd tb && make -f Makefile.sad SIM=icarus         # Phase 8a: SAD computation
cd tb && make -f Makefile.dir_pred SIM=icarus    # Phase 8b: Directional predictor
cd tb && make -f Makefile.mode_dec SIM=icarus    # Phase 8c: Mode decision
cd tb && make -f Makefile.intra_v2 SIM=icarus    # Phase 8d: V2 full pipeline
```

## Key Design Metrics

| Module | Latency | Throughput | Input | Output |
|--------|---------|------------|-------|--------|
| dct4x4 | 2 cycles | 1 block/cycle | 16-bit signed | 24-bit signed |
| quantizer | 2 cycles | 1 block/cycle | 24-bit signed + qindex | 16-bit signed |
| inverse_quantizer | 1 cycle | 1 block/cycle | 16-bit signed + qindex | 24-bit signed |
| idct4x4 | 2 cycles | 1 block/cycle | 24-bit signed | 16-bit signed |
| bool_encoder | 1 sym/cycle | — | bit + probability | byte stream |
| recon_pipeline | 4 cycles | 1 block/cycle | 16-bit qcoeffs + pred | 8-bit pixels |
| directional_predictor | combinational | — | 8-bit pixels + mode | 8-bit predicted |
| sad_4x4 | combinational | — | 2x 4x4 blocks | 16-bit SAD |
| mode_decision | ~18 cycles | 1 block/18 cycles | pixels + neighbors | best mode + pred |
| **intra_encode_v2_top** | **~26 cycles** | **1 block/26 cycles** | **8-bit pixels + qindex** | **bytes + recon** |

## Quality vs Compression (16x16 random image)

| qindex | Compressed | Ratio | PSNR |
|--------|-----------|-------|------|
| 10 | 585 bytes | 0.44x | 69.2 dB |
| 50 | 524 bytes | 0.49x | 52.2 dB |
| 100 | 450 bytes | 0.57x | 46.7 dB |
| 150 | 299 bytes | 0.86x | 39.3 dB |
| 200 | 177 bytes | 1.45x | 31.6 dB |

Compression ratio improves with larger images where directional prediction is more effective than DC-only.

## Verification

OpenAV1 bitstreams are validated against **two independent AV1 decoders**:

- **ffmpeg** (libdav1d backend)
- **dav1d** (VideoLAN's production decoder used by Firefox, VLC, and mpv)

Both decoders produce **identical pixel output** across all test configurations:

| Test Suite | Count | Result |
|---|---|---|
| Multi-decoder agreement (deterministic) | 120 | 120 pass |
| Multi-decoder agreement (random images) | 1000 | 1000 pass |
| Encoder-decoder reconstruction agreement | 1111 | 1111 pass |
| Bitstream structure (ffprobe) | 16 | 16 pass |
| Compression sanity checks | 17 | 17 pass |
| Golden model integration | 27 | 27 pass |
| Adversarial inputs | 40 | 40 pass |
| RTL simulation — V1 pipeline (Cocotb) | 57 | 57 pass |
| RTL simulation — SAD (Cocotb) | 5 | 5 pass |
| RTL simulation — Directional predictor (Cocotb) | 14 | 14 pass |
| RTL simulation — Mode decision (Cocotb) | 7 | 7 pass |
| RTL simulation — V2 pipeline (Cocotb) | 8 | 8 pass |

Total: **2422+ tests** across 12 test suites.

## Roadmap

- [x] **Phase 1:** 4x4 DCT Transform Unit
- [x] **Phase 2:** Coefficient Quantizer (multiply-by-reciprocal)
- [x] **Phase 3:** Entropy Coding (bool encoder + coefficient encoder)
- [x] **Phase 4:** Intra Prediction (DC mode + reconstruction feedback)
- [x] **Phase 5:** AV1 Bitstream Assembly (OBU framing, tile encoding, IVF output, ffmpeg-verified)
- [x] **Phase 6:** V1 Chip Layout (SkyWater 130nm, DC-only, 64 MHz, 1.5x1.5 mm)
- [x] **Phase 7:** Directional Prediction Golden Model (9 AV1 intra modes + SAD mode decision)
- [x] **Phase 8:** RTL Directional Prediction (predictor + SAD + mode decision, 34 new RTL tests)
- [x] **Phase 9:** V2 Chip Layout (SkyWater 130nm, directional prediction, 28.6 MHz, DRC/LVS clean)
- [ ] **Phase 10:** Multi-block streaming (row/frame-level encoding with neighbor feedback)
- [ ] **Phase 11:** Larger transform sizes (8x8, 16x16, 32x32)
- [ ] **Phase 12:** Motion estimation (integer-pel search)

## License

MIT License. See [LICENSE](LICENSE) for details.
