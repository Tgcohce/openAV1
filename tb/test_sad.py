"""
Cocotb testbench for sad_4x4 — Sum of Absolute Differences.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


def pack_pixels(block):
    """Pack a 4x4 block (list of lists) into a 128-bit integer."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            packed |= (block[r][c] & 0xFF) << (idx * 8)
    return packed


def pack_flat(vals):
    """Pack a flat list of 16 values into a 128-bit integer."""
    packed = 0
    for i, v in enumerate(vals):
        packed |= (v & 0xFF) << (i * 8)
    return packed


def python_sad(block_a, block_b):
    """Compute SAD in Python for reference."""
    total = 0
    for r in range(4):
        for c in range(4):
            total += abs(block_a[r][c] - block_b[r][c])
    return total


async def reset(dut):
    dut.rst_n.value = 0
    dut.start.value = 0
    dut.block_a_packed.value = 0
    dut.block_b_packed.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def compute_sad(dut, block_a_packed, block_b_packed):
    """Drive inputs, wait for result, return SAD value."""
    dut.block_a_packed.value = block_a_packed
    dut.block_b_packed.value = block_b_packed
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0

    # Wait for sad_valid
    for _ in range(10):
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        if dut.sad_valid.value == 1:
            return int(dut.sad_value.value)

    assert False, "SAD did not complete within 10 cycles"


@cocotb.test()
async def test_identical_blocks(dut):
    """SAD of identical blocks should be 0."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    block = [[100, 120, 140, 160],
             [50, 60, 70, 80],
             [200, 210, 220, 230],
             [10, 20, 30, 40]]

    packed = pack_pixels(block)
    sad = await compute_sad(dut, packed, packed)
    assert sad == 0, f"Identical blocks: SAD={sad}, expected 0"
    dut._log.info("test_identical_blocks PASSED")


@cocotb.test()
async def test_known_values(dut):
    """Hand-computed SAD with known values."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    # Block A: all 100, Block B: all 90 -> SAD = 16 * 10 = 160
    a = [[100]*4 for _ in range(4)]
    b = [[90]*4 for _ in range(4)]
    sad = await compute_sad(dut, pack_pixels(a), pack_pixels(b))
    expected = python_sad(a, b)
    assert sad == expected == 160, f"Known: SAD={sad}, expected {expected}"
    dut._log.info("test_known_values PASSED")


@cocotb.test()
async def test_max_sad(dut):
    """Maximum SAD: all 255 vs all 0 -> 16 * 255 = 4080."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    a = [[255]*4 for _ in range(4)]
    b = [[0]*4 for _ in range(4)]
    sad = await compute_sad(dut, pack_pixels(a), pack_pixels(b))
    assert sad == 4080, f"Max SAD={sad}, expected 4080"
    dut._log.info("test_max_sad PASSED")


@cocotb.test()
async def test_single_pixel_diff(dut):
    """Only one pixel differs."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    a = [[128]*4 for _ in range(4)]
    b = [[128]*4 for _ in range(4)]
    b[2][3] = 200  # one pixel differs by 72

    sad = await compute_sad(dut, pack_pixels(a), pack_pixels(b))
    assert sad == 72, f"Single pixel: SAD={sad}, expected 72"
    dut._log.info("test_single_pixel_diff PASSED")


@cocotb.test()
async def test_random_500(dut):
    """500 random block pairs, compare vs Python."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    random.seed(42)
    for trial in range(500):
        a = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        b = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]

        expected = python_sad(a, b)
        sad = await compute_sad(dut, pack_pixels(a), pack_pixels(b))
        assert sad == expected, \
            f"Trial {trial}: SAD={sad}, expected {expected}"

    dut._log.info("test_random_500 PASSED - all 500 match Python")
