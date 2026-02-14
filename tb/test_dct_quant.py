"""
Cocotb testbench for the full DCT → Quantizer pipeline (dct_quant_pipe).

This testbench drives raw pixel residuals through the complete pipeline and
compares quantized output coefficients bit-exactly against the Python golden
model chain: forward_dct4x4 → quantize_block_recip.

Test list:
    test_reset             — Verify reset clears all outputs
    test_all_zeros         — All-zeros pixels → all-zeros output
    test_dc_only           — Uniform pixels → only DC survives quantization
    test_known_vectors     — Specific inputs with pre-computed expected outputs
    test_random_blocks     — 1000 random blocks, bit-exact comparison
    test_pipeline          — Back-to-back blocks, verify no stalls
    test_qindex_sweep      — Sweep qindex 0..255 for a fixed block
"""

import sys
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles, Timer

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from golden.dct4x4 import forward_dct4x4
from golden.quantize import quantize_block_recip

QOUT_WIDTH = 16
PIPE_LATENCY = 4  # 2 (DCT) + 2 (quantizer)


def to_signed_16(val):
    """Convert a Python int to 16-bit two's complement unsigned representation."""
    return val & 0xFFFF


def from_signed(val, width):
    """Convert an unsigned integer to signed, given the bit-width."""
    if val >= (1 << (width - 1)):
        val -= (1 << width)
    return val


def read_quant_out_arr(dut):
    """Read quant_out unpacked array elements via VPI and return a 4x4 block.

    The wrapper's quant_out is an unpacked array output port driven by
    generate assigns. Cocotb reads each element via VPI (internal access).
    """
    result = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            raw = int(dut.quant_out[r * 4 + c].value)
            result[r][c] = from_signed(raw, QOUT_WIDTH)
    return result


def golden_dct_quant(block, qindex):
    """Full golden model: DCT then quantize."""
    dct_out = forward_dct4x4(block)
    return quantize_block_recip(dct_out, qindex)


async def reset_dut(dut, cycles=5):
    """Assert reset for the given number of clock cycles, then release."""
    dut.rst_n.value = 0
    dut.valid_in.value = 0
    dut.qindex.value = 0
    for i in range(16):
        dut.pixel_in[i].value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def drive_and_capture(dut, block, qindex):
    """Drive pixel block + qindex through the full pipeline and capture output.

    Pipeline latency is 4 cycles (2 DCT + 2 quantizer).
    """
    dut.valid_in.value = 1
    dut.qindex.value = qindex
    for r in range(4):
        for c in range(4):
            dut.pixel_in[r * 4 + c].value = to_signed_16(block[r][c])
    await RisingEdge(dut.clk)   # Cycle 0 → 1
    dut.valid_in.value = 0

    # Wait remaining cycles for pipeline to complete
    for _ in range(PIPE_LATENCY - 1):
        await RisingEdge(dut.clk)
    await Timer(1, unit="ns")   # Let NBA updates propagate

    assert dut.valid_out.value == 1, (
        f"valid_out not asserted after {PIPE_LATENCY} cycles"
    )

    return read_quant_out_arr(dut)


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
        dut.pixel_in[i].value = 0
    await ClockCycles(dut.clk, 5)
    await Timer(1, unit="ns")  # Let NBA updates propagate

    assert dut.valid_out.value == 0, "valid_out should be 0 during reset"
    for i in range(16):
        raw = int(dut.quant_out[i].value)
        assert raw == 0, f"quant_out[{i}] should be 0 during reset, got {raw:#x}"

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_all_zeros(dut):
    """All-zero pixel input → output should be all zeros."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [[0] * 4 for _ in range(4)]
    for qi in [0, 128, 255]:
        expected = golden_dct_quant(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"all_zeros qindex={qi}")
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_all_zeros PASSED")


@cocotb.test()
async def test_dc_only(dut):
    """Uniform pixel values → only DC coefficient should survive quantization."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    for val in [1, 50, 128, 255]:
        block = [[val] * 4 for _ in range(4)]
        for qi in [0, 50, 128]:
            expected = golden_dct_quant(block, qi)
            actual = await drive_and_capture(dut, block, qi)
            compare_blocks(expected, actual, f"dc_only val={val} qi={qi}")

            # AC coefficients should be 0 for uniform input
            for r in range(4):
                for c in range(4):
                    if (r, c) != (0, 0):
                        assert actual[r][c] == 0, (
                            f"AC[{r}][{c}] should be 0 for uniform input, "
                            f"got {actual[r][c]}"
                        )
            await ClockCycles(dut.clk, 2)

    dut._log.info("test_dc_only PASSED")


@cocotb.test()
async def test_known_vectors(dut):
    """Run specific known test vectors through the full pipeline."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    test_cases = [
        ([[1] * 4 for _ in range(4)], 50),
        ([[1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], 100),
        ([[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16]], 0),
        ([[255, -255, 255, -255],
          [-255, 255, -255, 255],
          [255, -255, 255, -255],
          [-255, 255, -255, 255]], 200),
        ([[31, -36, -47, 44],
          [-15, -19, -22, -33],
          [44, -37, 36, 44],
          [19, -39, 25, 4]], 128),
    ]

    for i, (block, qi) in enumerate(test_cases):
        expected = golden_dct_quant(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"known_vector_{i}")
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_known_vectors PASSED — all 5 vectors matched bit-exact")


@cocotb.test()
async def test_random_blocks(dut):
    """Generate 1000 random pixel blocks and verify bit-exact through pipeline."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(67890)
    num_blocks = 1000

    for i in range(num_blocks):
        block = [
            [random.randint(-255, 255) for _ in range(4)]
            for _ in range(4)
        ]
        qindex = random.randint(0, 255)

        expected = golden_dct_quant(block, qindex)
        actual = await drive_and_capture(dut, block, qindex)
        compare_blocks(expected, actual, f"random_block_{i} qi={qindex}")
        await ClockCycles(dut.clk, 2)

        if (i + 1) % 100 == 0:
            dut._log.info(f"  Random block {i+1}/{num_blocks} passed")

    dut._log.info(f"test_random_blocks PASSED — all {num_blocks} blocks matched")


@cocotb.test()
async def test_pipeline(dut):
    """Send blocks back-to-back through the full pipeline."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(11111)
    num_blocks = 20
    blocks = [
        [[random.randint(-100, 100) for _ in range(4)] for _ in range(4)]
        for _ in range(num_blocks)
    ]
    qindices = [random.randint(0, 255) for _ in range(num_blocks)]
    expected_outputs = [
        golden_dct_quant(blocks[i], qindices[i]) for i in range(num_blocks)
    ]

    collected = []

    # Drive blocks and capture outputs simultaneously
    for cycle in range(num_blocks + PIPE_LATENCY + 2):
        # Check for output
        if dut.valid_out.value == 1:
            collected.append(read_quant_out_arr(dut))

        # Drive input
        if cycle < num_blocks:
            dut.valid_in.value = 1
            dut.qindex.value = qindices[cycle]
            for r in range(4):
                for c in range(4):
                    dut.pixel_in[r * 4 + c].value = to_signed_16(
                        blocks[cycle][r][c]
                    )
        else:
            dut.valid_in.value = 0

        await RisingEdge(dut.clk)

    # Check remaining (after last RisingEdge, need Timer for NBA)
    await Timer(1, unit="ns")
    if dut.valid_out.value == 1:
        collected.append(read_quant_out_arr(dut))

    assert len(collected) == num_blocks, (
        f"Expected {num_blocks} outputs, got {len(collected)}"
    )

    for i in range(num_blocks):
        compare_blocks(expected_outputs[i], collected[i], f"pipeline_block_{i}")

    dut._log.info(
        f"test_pipeline PASSED — {num_blocks} back-to-back blocks matched"
    )


@cocotb.test()
async def test_qindex_sweep(dut):
    """Sweep all 256 qindex values for a fixed pixel block."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [
        [100, -50,  25, -12],
        [ 75, -37,  18,  -9],
        [ 50, -25,  12,  -6],
        [ 25, -12,   6,  -3],
    ]

    for qi in range(256):
        expected = golden_dct_quant(block, qi)
        actual = await drive_and_capture(dut, block, qi)
        compare_blocks(expected, actual, f"qindex_sweep qi={qi}")
        await ClockCycles(dut.clk, 2)

        if (qi + 1) % 64 == 0:
            dut._log.info(f"  qindex sweep: {qi+1}/256 passed")

    dut._log.info("test_qindex_sweep PASSED — all 256 qindex values matched")
