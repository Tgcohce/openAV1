"""
Cocotb testbench for the dct4x4 module.

This testbench drives the SystemVerilog DCT implementation and compares
every output coefficient bit-exactly against the Python golden model.

Usage:
    Run via the Makefile in this directory (which invokes Cocotb + Verilator):
        cd tb && make

Test list:
    test_reset             — Verify reset clears all outputs
    test_all_zeros         — All-zeros input → all-zeros output
    test_dc_only           — Uniform input → only DC coefficient non-zero
    test_known_vectors     — Specific inputs with pre-computed expected outputs
    test_random_blocks     — 1000 random blocks, bit-exact comparison
    test_pipeline          — Back-to-back blocks, verify no stalls or corruption
    test_edge_cases        — Maximum values, alternating patterns
"""

import sys
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles, Timer

# ---------------------------------------------------------------------------
# Import the golden model
# ---------------------------------------------------------------------------
# Add project root to Python path so we can import golden.dct4x4
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from golden.dct4x4 import forward_dct4x4


# ===========================================================================
# Helper functions
# ===========================================================================

COEFF_WIDTH = 24  # Must match the RTL parameter


def to_signed_16(val):
    """Convert a Python int to 16-bit two's complement unsigned representation."""
    return val & 0xFFFF


def from_signed(val, width):
    """Convert an unsigned integer to signed, given the bit-width."""
    if val >= (1 << (width - 1)):
        val -= (1 << width)
    return val


def read_packed_block(packed_val, width, count=16):
    """Extract individual signed elements from a packed bus value.

    The packed bus stores element i at bits [i*width +: width].
    Returns a flat list of signed integers.
    """
    mask = (1 << width) - 1
    result = []
    for i in range(count):
        raw = (packed_val >> (i * width)) & mask
        result.append(from_signed(raw, width))
    return result


def read_coeff_out(dut):
    """Read the packed coeff_out bus and return a 4x4 block of signed ints."""
    packed = int(dut.coeff_out.value)
    flat = read_packed_block(packed, COEFF_WIDTH)
    return [flat[r*4:(r+1)*4] for r in range(4)]


async def reset_dut(dut, cycles=5):
    """Assert reset for the given number of clock cycles, then release."""
    dut.rst_n.value = 0
    dut.valid_in.value = 0
    for i in range(16):
        dut.pixel_in[i].value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def drive_block(dut, block):
    """Drive a 4x4 block into the DUT.

    Args:
        block: 4x4 list of signed integers.
    """
    dut.valid_in.value = 1
    for r in range(4):
        for c in range(4):
            dut.pixel_in[r * 4 + c].value = to_signed_16(block[r][c])
    await RisingEdge(dut.clk)
    dut.valid_in.value = 0


async def capture_output(dut):
    """Wait for valid_out and capture the 4x4 output block.

    Returns:
        4x4 list of signed integers (DCT coefficients).
    """
    # Wait until valid_out is asserted
    for _ in range(10):  # Timeout after 10 cycles
        await RisingEdge(dut.clk)
        if dut.valid_out.value == 1:
            return read_coeff_out(dut)
    raise TimeoutError("valid_out was not asserted within 10 clock cycles")


async def drive_and_capture(dut, block):
    """Drive a block, wait for the output, and return it.

    Because the pipeline has 2 clock cycles of latency:
      - Cycle 0: We drive valid_in + pixel_in
      - Cycle 1: (rising edge) row results registered via NBA
      - Cycle 2: (rising edge) column results registered via NBA
      - After cycle 2 NBA: valid_out is high, coeff_out has the result

    IMPORTANT: After the rising edge, non-blocking assignments (<=) haven't
    updated yet — we're in the Active region.  We wait for the Falling edge
    so the NBA region completes and output registers reflect the new values.
    """
    dut.valid_in.value = 1
    for r in range(4):
        for c in range(4):
            dut.pixel_in[r * 4 + c].value = to_signed_16(block[r][c])
    await RisingEdge(dut.clk)  # Cycle 0 → 1: row results captured
    dut.valid_in.value = 0
    await RisingEdge(dut.clk)  # Cycle 1 → 2: column results captured
    await Timer(1, unit="ns")  # Let NBA updates propagate

    # Now valid_out should be high
    assert dut.valid_out.value == 1, "valid_out not asserted after 2 cycles"

    return read_coeff_out(dut)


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


def format_block(block):
    """Format a 4x4 block for logging."""
    lines = []
    for row in block:
        lines.append("[" + ", ".join(f"{v:>8d}" for v in row) + "]")
    return "\n    ".join(lines)


# ===========================================================================
# Tests
# ===========================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify that reset clears all outputs to zero."""
    clock = Clock(dut.clk, 10, unit="ns")  # 100 MHz
    cocotb.start_soon(clock.start())

    # Assert reset
    dut.rst_n.value = 0
    dut.valid_in.value = 0
    for i in range(16):
        dut.pixel_in[i].value = 0
    await ClockCycles(dut.clk, 5)

    # Check outputs during reset
    assert dut.valid_out.value == 0, "valid_out should be 0 during reset"
    packed = int(dut.coeff_out.value)
    assert packed == 0, f"coeff_out should be all zeros during reset, got {packed:#x}"

    # Release reset
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    # Check outputs after reset release (should still be zero, no valid input)
    assert dut.valid_out.value == 0, "valid_out should be 0 after reset release"

    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_all_zeros(dut):
    """Input all zeros → output should be all zeros."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [[0] * 4 for _ in range(4)]
    expected = forward_dct4x4(block)
    actual = await drive_and_capture(dut, block)
    compare_blocks(expected, actual, "all_zeros")

    dut._log.info("test_all_zeros PASSED")


@cocotb.test()
async def test_dc_only(dut):
    """Input with all same value → only DC coefficient should be non-zero."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    for val in [1, 100, 255, -128]:
        block = [[val] * 4 for _ in range(4)]
        expected = forward_dct4x4(block)
        actual = await drive_and_capture(dut, block)
        compare_blocks(expected, actual, f"dc_only val={val}")

        # Verify only DC is non-zero
        assert actual[0][0] != 0, f"DC should be non-zero for uniform val={val}"
        for r in range(4):
            for c in range(4):
                if (r, c) != (0, 0):
                    assert actual[r][c] == 0, (
                        f"AC[{r}][{c}] should be 0 for uniform input, "
                        f"got {actual[r][c]}"
                    )

        # Need to wait for pipeline to flush between blocks
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_dc_only PASSED")


@cocotb.test()
async def test_known_vectors(dut):
    """Run specific known test vectors and compare bit-exact."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    test_cases = [
        # All ones
        [[1] * 4 for _ in range(4)],
        # Single pixel in corner
        [[1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        # Gradient
        [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16]],
        # Checkerboard
        [[255, -255, 255, -255],
         [-255, 255, -255, 255],
         [255, -255, 255, -255],
         [-255, 255, -255, 255]],
        # Random block (seed 42 from golden model)
        [[31, -36, -47, 44],
         [-15, -19, -22, -33],
         [44, -37, 36, 44],
         [19, -39, 25, 4]],
    ]

    for i, block in enumerate(test_cases):
        expected = forward_dct4x4(block)
        actual = await drive_and_capture(dut, block)
        compare_blocks(expected, actual, f"known_vector_{i}")
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_known_vectors PASSED — all 5 vectors matched bit-exact")


@cocotb.test()
async def test_random_blocks(dut):
    """Generate 1000 random blocks and verify bit-exact match for every one."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(12345)  # Reproducible
    num_blocks = 1000

    for i in range(num_blocks):
        block = [
            [random.randint(-255, 255) for _ in range(4)]
            for _ in range(4)
        ]
        expected = forward_dct4x4(block)
        actual = await drive_and_capture(dut, block)
        compare_blocks(expected, actual, f"random_block_{i}")
        # Allow pipeline to clear between blocks
        await ClockCycles(dut.clk, 2)

        if (i + 1) % 100 == 0:
            dut._log.info(f"  Random block {i+1}/{num_blocks} passed")

    dut._log.info(f"test_random_blocks PASSED — all {num_blocks} blocks matched")


@cocotb.test()
async def test_pipeline(dut):
    """Send blocks back-to-back to verify pipeline doesn't stall or corrupt."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    # Create a sequence of distinct blocks
    random.seed(99999)
    num_blocks = 20
    blocks = [
        [[random.randint(-100, 100) for _ in range(4)] for _ in range(4)]
        for _ in range(num_blocks)
    ]
    expected_outputs = [forward_dct4x4(b) for b in blocks]

    # Drive all blocks back-to-back (valid_in stays high)
    dut.valid_in.value = 1
    for i in range(num_blocks):
        for r in range(4):
            for c in range(4):
                dut.pixel_in[r * 4 + c].value = to_signed_16(blocks[i][r][c])
        await RisingEdge(dut.clk)

    dut.valid_in.value = 0

    # Now collect outputs — first output appears 2 cycles after first input
    # We already advanced num_blocks cycles while driving, so we need to
    # wait for the pipeline to drain.
    # The first valid_out should have appeared at cycle 2 (0-indexed),
    # and the last at cycle num_blocks + 1.
    #
    # Since we already consumed num_blocks clock edges above, and the first
    # output appeared at edge 2, we have already seen outputs for blocks
    # 0 through num_blocks-3 (if num_blocks > 2). We still need to capture
    # the last 2.

    # Let's re-approach: restart and properly capture each output in sequence.
    await reset_dut(dut)

    collected = []
    output_idx = 0

    # Drive blocks and capture outputs simultaneously
    for cycle in range(num_blocks + 5):  # Extra cycles to drain pipeline
        # Check for output before driving new input
        if dut.valid_out.value == 1:
            collected.append(read_coeff_out(dut))

        # Drive input
        if cycle < num_blocks:
            dut.valid_in.value = 1
            for r in range(4):
                for c in range(4):
                    dut.pixel_in[r * 4 + c].value = to_signed_16(
                        blocks[cycle][r][c]
                    )
        else:
            dut.valid_in.value = 0

        await RisingEdge(dut.clk)

    # Check for any remaining output after the last clock edge
    if dut.valid_out.value == 1:
        collected.append(read_coeff_out(dut))

    assert len(collected) == num_blocks, (
        f"Expected {num_blocks} outputs, got {len(collected)}"
    )

    for i in range(num_blocks):
        compare_blocks(expected_outputs[i], collected[i], f"pipeline_block_{i}")

    dut._log.info(
        f"test_pipeline PASSED — {num_blocks} back-to-back blocks, "
        f"all matched bit-exact"
    )


@cocotb.test()
async def test_edge_cases(dut):
    """Test extreme values: max positive, max negative, alternating patterns."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    edge_blocks = [
        # All max positive (8-bit residual range)
        [[255] * 4 for _ in range(4)],
        # All max negative
        [[-255] * 4 for _ in range(4)],
        # Alternating row: +255, -255, +255, -255
        [[255, -255, 255, -255]] * 4,
        # Alternating column
        [[255] * 4, [-255] * 4, [255] * 4, [-255] * 4],
        # Single max value
        [[255, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        # Single min value
        [[-255, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        # Full 16-bit range (if hardware supports it)
        [[32767, -32768, 32767, -32768],
         [-32768, 32767, -32768, 32767],
         [32767, -32768, 32767, -32768],
         [-32768, 32767, -32768, 32767]],
        # All max 16-bit
        [[32767] * 4 for _ in range(4)],
        # All min 16-bit
        [[-32768] * 4 for _ in range(4)],
    ]

    for i, block in enumerate(edge_blocks):
        expected = forward_dct4x4(block)
        actual = await drive_and_capture(dut, block)
        compare_blocks(expected, actual, f"edge_case_{i}")
        await ClockCycles(dut.clk, 2)

    dut._log.info(
        f"test_edge_cases PASSED — all {len(edge_blocks)} edge cases matched"
    )
