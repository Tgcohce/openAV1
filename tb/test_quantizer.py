"""
Cocotb testbench for the standalone quantizer module.

This testbench drives the SystemVerilog quantizer implementation and compares
every output coefficient bit-exactly against the Python golden model.

Test list:
    test_reset             — Verify reset clears all outputs
    test_all_zeros         — All-zeros coefficients → all-zeros output
    test_basic_quant       — Basic quantization with known values
    test_dc_vs_ac          — Verify DC and AC use different quant tables
    test_all_qindex        — Sweep all 256 qindex values
    test_random_blocks     — 1000 random blocks, bit-exact comparison
    test_edge_cases        — Maximum coefficients, saturation behavior
    test_pipeline          — Back-to-back blocks, verify no stalls
"""

import sys
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles, Timer

# Import golden models
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from golden.quantize import quantize_block_recip, compute_reciprocal, compute_round_offset
from golden.quant_tables import DC_QUANT, AC_QUANT
from golden.dct4x4 import forward_dct4x4

COEFF_WIDTH = 24
QOUT_WIDTH = 16


def to_signed_coeff(val):
    """Convert a Python int to COEFF_WIDTH-bit two's complement unsigned."""
    return val & ((1 << COEFF_WIDTH) - 1)


def from_signed(val, width):
    """Convert an unsigned integer to signed, given the bit-width."""
    if val >= (1 << (width - 1)):
        val -= (1 << width)
    return val


def read_quant_out(dut):
    """Read the packed quant_out bus and return a 4x4 block of signed ints."""
    packed = int(dut.quant_out.value)
    mask = (1 << QOUT_WIDTH) - 1
    flat = []
    for i in range(16):
        raw = (packed >> (i * QOUT_WIDTH)) & mask
        flat.append(from_signed(raw, QOUT_WIDTH))
    return [flat[r*4:(r+1)*4] for r in range(4)]


async def reset_dut(dut, cycles=5):
    """Assert reset for the given number of clock cycles, then release."""
    dut.rst_n.value = 0
    dut.valid_in.value = 0
    dut.qindex.value = 0
    for i in range(16):
        dut.coeff_in[i].value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def drive_and_capture(dut, block, qindex):
    """Drive a coefficient block + qindex, wait for output, return result.

    Quantizer pipeline latency is 2 cycles:
      Cycle 0: Drive valid_in + coeff_in + qindex
      Cycle 1: Stage 1 registers capture abs/sign/ROM values
      Cycle 2: Stage 2 registers capture quantized output

    After cycle 2's rising edge + NBA propagation, valid_out should be high.
    """
    dut.valid_in.value = 1
    dut.qindex.value = qindex
    for r in range(4):
        for c in range(4):
            dut.coeff_in[r * 4 + c].value = to_signed_coeff(block[r][c])
    await RisingEdge(dut.clk)   # Cycle 0 → 1
    dut.valid_in.value = 0
    await RisingEdge(dut.clk)   # Cycle 1 → 2
    await Timer(1, unit="ns")   # Let NBA updates propagate

    assert dut.valid_out.value == 1, "valid_out not asserted after 2 cycles"

    return read_quant_out(dut)


def compare_blocks(expected, actual, label=""):
    """Compare two 4x4 blocks and raise AssertionError on mismatch."""
    mismatches = []
    for r in range(4):
        for c in range(4):
            if expected[r][c] != actual[r][c]:
                mismatches.append(
                    f"  [{r}][{c}]: expected {expected[r][c]}, got {actual[r][c]}"
                )
    if mismatches:
        msg = f"Bit-exact mismatch{' (' + label + ')' if label else ''}:\n"
        msg += "\n".join(mismatches)
        msg += "\n\nExpected:\n"
        for row in expected:
            msg += "  " + str(row) + "\n"
        msg += "Actual:\n"
        for row in actual:
            msg += "  " + str(row) + "\n"
        raise AssertionError(msg)


# ===========================================================================
# Tests
# ===========================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify that reset clears all outputs to zero."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.rst_n.value = 0
    dut.valid_in.value = 0
    dut.qindex.value = 0
    for i in range(16):
        dut.coeff_in[i].value = 0
    await ClockCycles(dut.clk, 5)

    assert dut.valid_out.value == 0, "valid_out should be 0 during reset"
    packed = int(dut.quant_out.value)
    assert packed == 0, f"quant_out should be all zeros during reset, got {packed:#x}"

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    assert dut.valid_out.value == 0, "valid_out should be 0 after reset release"

    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_all_zeros(dut):
    """All-zero coefficients → output should be all zeros for any qindex."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [[0] * 4 for _ in range(4)]
    for qi in [0, 50, 128, 255]:
        expected = quantize_block_recip(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"all_zeros qindex={qi}")
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_all_zeros PASSED")


@cocotb.test()
async def test_basic_quant(dut):
    """Basic quantization with known coefficient values."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    # Simple block with small coefficients
    block = [
        [1000, -500,  250,  -125],
        [ 100,  -50,   25,   -12],
        [  10,   -5,    2,    -1],
        [   1,    0,    0,     0],
    ]

    for qi in [0, 10, 50, 100, 200, 255]:
        expected = quantize_block_recip(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"basic qindex={qi}")
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_basic_quant PASSED")


@cocotb.test()
async def test_dc_vs_ac(dut):
    """Verify that DC (position [0][0]) uses dc_quant and AC uses ac_quant."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    # Use a uniform coefficient value so DC/AC difference is visible
    val = 10000
    block = [[val] * 4 for _ in range(4)]

    # At qindex where dc_quant != ac_quant, DC and AC should differ
    for qi in [50, 100, 200]:
        expected = quantize_block_recip(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"dc_vs_ac qindex={qi}")

        dc_q = DC_QUANT[qi]
        ac_q = AC_QUANT[qi]
        if dc_q != ac_q:
            if actual[0][0] == actual[0][1]:
                dut._log.warning(
                    f"qindex={qi}: DC and AC gave same result despite "
                    f"dc_q={dc_q} != ac_q={ac_q} — coefficient may be too "
                    f"small to show difference"
                )
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_dc_vs_ac PASSED")


@cocotb.test()
async def test_all_qindex(dut):
    """Sweep all 256 qindex values with a fixed coefficient block."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    # A block with a spread of coefficient magnitudes
    block = [
        [100000,  50000,  -25000, 12500],
        [ -6250,   3125,   -1562,   781],
        [  -390,    195,     -97,    48],
        [    24,    -12,       6,    -3],
    ]

    for qi in range(256):
        expected = quantize_block_recip(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"all_qindex qi={qi}")
        await ClockCycles(dut.clk, 2)

        if (qi + 1) % 64 == 0:
            dut._log.info(f"  qindex sweep: {qi+1}/256 passed")

    dut._log.info("test_all_qindex PASSED — all 256 qindex values matched")


@cocotb.test()
async def test_random_blocks(dut):
    """Generate 1000 random coefficient blocks and verify bit-exact match."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(54321)
    num_blocks = 1000

    for i in range(num_blocks):
        # Random DCT-like coefficients (24-bit signed range, but realistic magnitudes)
        block = [
            [random.randint(-500000, 500000) for _ in range(4)]
            for _ in range(4)
        ]
        qindex = random.randint(0, 255)

        expected = quantize_block_recip(block, qindex)
        actual = await drive_and_capture(dut, block, qindex)
        compare_blocks(expected, actual, f"random_block_{i} qi={qindex}")
        await ClockCycles(dut.clk, 2)

        if (i + 1) % 100 == 0:
            dut._log.info(f"  Random block {i+1}/{num_blocks} passed")

    dut._log.info(f"test_random_blocks PASSED — all {num_blocks} blocks matched")


@cocotb.test()
async def test_edge_cases(dut):
    """Test extreme coefficient values and saturation behavior."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    edge_blocks = [
        # Max 24-bit positive
        [[4194304] * 4 for _ in range(4)],
        # Max 24-bit negative
        [[-4194304] * 4 for _ in range(4)],
        # Full range
        [[8388607] * 4 for _ in range(4)],
        [[-8388608] * 4 for _ in range(4)],
        # Single large value, rest zero
        [[4194304, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        # Alternating sign
        [[100000, -100000, 100000, -100000]] * 4,
        # Very small (should quantize to zero for large qindex)
        [[1, -1, 1, -1], [-1, 1, -1, 1], [1, -1, 1, -1], [-1, 1, -1, 1]],
    ]

    for i, block in enumerate(edge_blocks):
        for qi in [0, 128, 255]:
            expected = quantize_block_recip(block, qi)
            actual = await drive_and_capture(dut, block, qi)
            compare_blocks(expected, actual, f"edge_{i} qi={qi}")
            await ClockCycles(dut.clk, 2)

    dut._log.info(f"test_edge_cases PASSED — all edge cases matched")


@cocotb.test()
async def test_pipeline(dut):
    """Send blocks back-to-back to verify pipeline doesn't stall or corrupt."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(88888)
    num_blocks = 20
    blocks = [
        [[random.randint(-100000, 100000) for _ in range(4)] for _ in range(4)]
        for _ in range(num_blocks)
    ]
    qindices = [random.randint(0, 255) for _ in range(num_blocks)]
    expected_outputs = [
        quantize_block_recip(blocks[i], qindices[i]) for i in range(num_blocks)
    ]

    collected = []

    # Drive blocks and capture outputs simultaneously
    for cycle in range(num_blocks + 5):
        # Check for output before driving new input
        if dut.valid_out.value == 1:
            collected.append(read_quant_out(dut))

        # Drive input
        if cycle < num_blocks:
            dut.valid_in.value = 1
            dut.qindex.value = qindices[cycle]
            for r in range(4):
                for c in range(4):
                    dut.coeff_in[r * 4 + c].value = to_signed_coeff(
                        blocks[cycle][r][c]
                    )
        else:
            dut.valid_in.value = 0

        await RisingEdge(dut.clk)

    # Check remaining outputs
    if dut.valid_out.value == 1:
        collected.append(read_quant_out(dut))

    assert len(collected) == num_blocks, (
        f"Expected {num_blocks} outputs, got {len(collected)}"
    )

    for i in range(num_blocks):
        compare_blocks(expected_outputs[i], collected[i], f"pipeline_block_{i}")

    dut._log.info(
        f"test_pipeline PASSED — {num_blocks} back-to-back blocks, "
        f"all matched bit-exact"
    )
