# ============================================================================
# Cocotb + Verilator Makefile for dct4x4 testbench
# ============================================================================
#
# Usage:
#   make                 — Run all tests
#   make SIM=icarus      — Use Icarus Verilog instead of Verilator
#   make WAVES=1         — Enable VCD waveform dump
#
# ============================================================================

# ============================================================================
# Cocotb Makefile for dct4x4 testbench
# ============================================================================
#
# Usage:
#   make                 — Run all tests (default: icarus)
#   make SIM=verilator   — Use Verilator (requires 5.036+)
#   make SIM=icarus      — Use Icarus Verilog
#
# ============================================================================

# Simulator selection
SIM ?= icarus

# Language of the top-level module
TOPLEVEL_LANG = verilog

# SystemVerilog source files (order matters — submodules before top-level)
VERILOG_SOURCES = \
    $(shell pwd)/../rtl/dct4_1d.sv \
    $(shell pwd)/../rtl/dct4x4.sv

# Name of the top-level module in the RTL
TOPLEVEL = dct4x4

# Cocotb 2.0 uses COCOTB_TEST_MODULES instead of MODULE
COCOTB_TEST_MODULES = test_dct4x4

# Add project root to PYTHONPATH so the testbench can import golden.dct4x4
export PYTHONPATH := $(shell pwd)/..

# Verilator-specific flags
ifeq ($(SIM),verilator)
    EXTRA_ARGS += --trace --timing -Wno-fatal --x-assign 0
    EXTRA_ARGS += -GCOEFF_WIDTH=24
endif

# Icarus Verilog specific flags
# COMPILE_ARGS go to iverilog (compiler), not vvp (runtime)
ifeq ($(SIM),icarus)
    COMPILE_ARGS += -g2012
endif

# Results file
export COCOTB_RESULTS_FILE = results.xml
SIM_BUILD = sim_build

# Include the Cocotb makefile
include $(shell cocotb-config --makefiles)/Makefile.sim
