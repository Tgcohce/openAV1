# OpenAV1

An open-source hardware AV1 intra encoder, built from scratch in SystemVerilog and verified bit-exact against Python golden models. Currently supports monochrome still-picture encoding with 4x4 DCT and DC prediction (up to 64x64 pixels). Designed as both a functional encoder and an educational resource for learning hardware design through real-world video codec implementation.

## Current Status: Phase 6 — Chip Layout (SkyWater 130nm)

The complete encoder RTL has been synthesized into a physical chip layout on the **SkyWater 130nm** open-source PDK using OpenLane 2. The design passes LVS and DRC with zero violations at the nominal process corner.

![OpenAV1 Chip Layout](docs/openav1_layout.png)

### Synthesis Results

| Metric | Value |
|--------|-------|
| Process | SkyWater SKY130 (130nm) |
| Die Size | 1.50 x 1.50 mm (2.25 mm²) |
| Logic Cells | 129,436 |
| Flip-Flops | 3,531 |
| Core Utilization | 50.3% |
| Max Frequency | 64.1 MHz (nominal) |
| Power | 775 mW @ 50 MHz |
| DRC | 0 violations |
| LVS | Passed |

### Encoder Pipeline

```
pixels ──► [DC predict] ──► [DCT] ──► [Quant] ──► [Entropy] ──► bytes
                  ▲                                    │
                  └──── [IDCT] ◄── [Inv Quant] ◄───────┘  (reconstruction feedback)
```

- **Phase 1 (complete):** Pipelined 4x4 2D DCT (2-cycle latency, 1 block/cycle)
- **Phase 2 (complete):** AV1 quantizer with multiply-by-reciprocal (2-cycle latency)
- **Phase 3 (complete):** Bool encoder + coefficient encoder (variable latency)
- **Phase 4 (complete):** DC intra prediction + reconstruction feedback loop
- **Phase 5 (complete):** AV1 bitstream assembly — OBUs, headers, tile encoding, IVF output
- **Phase 6 (complete):** Chip layout — OpenLane 2 synthesis, LVS/DRC clean, GDS-II output
- **Full pipeline:** 8-cycle latency (input to reconstructed output), variable for entropy
- **Verification:** 57 Cocotb RTL tests + ffmpeg/dav1d decode validation (5 frame sizes + 4 qindex values)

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
│   ├── phase6_synthesis.md          # Chip synthesis results + methodology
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
│   └── encode_frame.py              # Full frame encoder → IVF output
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
│   ├── recon_pipeline.sv            # Reconstruction: inv path + add pred (4-cycle)
│   ├── intra_encode_top.sv          # Full intra encode pipeline top module
│   ├── openav1_synth_top.sv         # Synthesis top wrapper (LOW_WIDTH=256)
│   ├── *_synth.sv                   # Synthesis variants (packed ports + case ROMs)
├── tb/
│   ├── test_dct4x4.py              # DCT testbench (7 tests)
│   ├── test_quantizer.py           # Quantizer testbench (8 tests)
│   ├── test_dct_quant.py           # DCT+Quant pipeline testbench (7 tests)
│   ├── test_bool_encoder.py        # Bool encoder testbench (10 tests)
│   ├── test_coeff_encoder.py       # Entropy integration testbench (6 tests)
│   ├── test_inverse.py             # Inverse path testbench (7 tests)
│   ├── test_predictor.py           # DC predictor testbench (5 tests)
│   ├── test_intra_encode.py        # Full pipeline testbench (7 tests)
│   ├── Makefile                    # DCT test build
│   ├── Makefile.quant              # Quantizer test build
│   ├── Makefile.pipe               # DCT+Quant pipeline test build
│   ├── Makefile.bool               # Bool encoder test build
│   ├── Makefile.coeff_enc          # Entropy integration test build
│   ├── Makefile.inv                # Inverse path test build
│   ├── Makefile.pred               # DC predictor test build
│   └── Makefile.intra              # Full pipeline test build
├── scripts/
│   ├── encode_image.py              # CLI tool: encode images to AV1 IVF
│   ├── gen_synth_roms.py            # Generate synthesis-compatible ROM modules
│   └── render_gds.py                # Render GDS-II layout to PNG
├── synth/
│   ├── config.json                  # OpenLane 2 synthesis configuration
│   ├── results/                     # Timing, area, power reports
│   └── runs/.../final/              # GDS-II, DEF, netlist outputs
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
# Run all 57 RTL tests across Phases 1-4
cat sim/run_phase4.sh | wsl bash

# Run Phase 5 bitstream tests + ffmpeg decode validation
cat sim/run_phase5.sh | wsl bash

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
| **intra_encode_top** | **8 cycles** | **1 block/8 cycles** | **8-bit pixels + qindex** | **bytes + recon** |

## Quality vs Compression (16x16 random image)

| qindex | Compressed | Ratio | PSNR |
|--------|-----------|-------|------|
| 10 | 585 bytes | 0.44x | 69.2 dB |
| 50 | 524 bytes | 0.49x | 52.2 dB |
| 100 | 450 bytes | 0.57x | 46.7 dB |
| 150 | 299 bytes | 0.86x | 39.3 dB |
| 200 | 177 bytes | 1.45x | 31.6 dB |

Compression ratio improves with larger images where DC prediction is more effective.

## Roadmap

- [x] **Phase 1:** 4x4 DCT Transform Unit
- [x] **Phase 2:** Coefficient Quantizer (multiply-by-reciprocal)
- [x] **Phase 3:** Entropy Coding (bool encoder + coefficient encoder)
- [x] **Phase 4:** Intra Prediction (DC mode + reconstruction feedback)
- [x] **Phase 5:** AV1 Bitstream Assembly (OBU framing, tile encoding, IVF output, ffmpeg-verified)
- [x] **Phase 6:** Chip Layout (SkyWater 130nm synthesis, LVS/DRC clean, 64 MHz, 1.5x1.5 mm)
- [ ] **Phase 7:** Multi-block streaming (row/frame-level encoding with neighbor feedback)
- [ ] **Phase 8:** 8x8, 16x16, 32x32 transform sizes
- [ ] **Phase 9:** Motion estimation (integer-pel search)

## License

MIT License. See [LICENSE](LICENSE) for details.
