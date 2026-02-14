"""
Cocotb testbench for the coeff_encoder module integrated with bool_encoder.

This testbench instantiates coeff_encoder → bool_encoder as a combined
DUT (coeff_bool_top wrapper), drives quantized coefficient blocks, captures
the compressed byte output, and verifies bit-exact match against the
Python golden model chain: coeff_block_to_symbols → BoolEncoder.

Test list:
    test_reset          — Verify reset state
    test_all_zeros      — All-zero block → minimal output
    test_single_dc      — Single DC coefficient
    test_known_blocks   — Specific known coefficient blocks
    test_random_blocks  — 100 random blocks, bit-exact comparison
    test_back_to_back   — Multiple blocks in sequence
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

from golden.bool_coder import BoolEncoder, BoolDecoder
from golden.coeff_encode import coeff_block_to_symbols, symbols_to_coeff_block

QOUT_WIDTH = 16


def pack_coeffs(qblock):
    """Pack a 4x4 block into a single integer (packed bus format)."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            val = qblock[r][c] & ((1 << QOUT_WIDTH) - 1)  # to unsigned
            packed |= (val << (idx * QOUT_WIDTH))
    return packed


def golden_encode_block(qblock):
    """Full golden model: coefficients → symbols → compressed bytes."""
    symbols = coeff_block_to_symbols(qblock)
    enc = BoolEncoder()
    for bit, prob in symbols:
        enc.encode_bool(bit, prob)
    return enc.finalize()


async def reset_dut(dut, cycles=5):
    """Assert reset, clear inputs, release."""
    dut.rst_n.value = 0
    dut.block_valid.value = 0
    dut.qcoeffs_packed.value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def encode_block_and_capture(dut, qblock, timeout=5000):
    """Drive a coefficient block, wait for completion, return bytes."""
    packed = pack_coeffs(qblock)

    # Drive block_valid for one cycle
    dut.block_valid.value = 1
    dut.qcoeffs_packed.value = packed
    await RisingEdge(dut.clk)
    dut.block_valid.value = 0

    # Wait for block_done (coeff_encoder finished emitting symbols)
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.block_done.value == 1:
            break
    else:
        raise TimeoutError("block_done not asserted within timeout")

    # Now flush the bool encoder
    dut.flush.value = 1
    await RisingEdge(dut.clk)
    dut.flush.value = 0

    # Capture byte output
    captured = bytearray()
    for _ in range(2000):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.byte_valid.value == 1:
            captured.append(int(dut.byte_out.value))
        if dut.flush_done.value == 1:
            break
    else:
        raise TimeoutError("flush_done not asserted within timeout")

    return bytes(captured)


# ===========================================================================
# Tests
# ===========================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify reset clears all outputs."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.rst_n.value = 0
    dut.block_valid.value = 0
    dut.qcoeffs_packed.value = 0
    await ClockCycles(dut.clk, 5)
    await Timer(1, unit="ns")

    assert dut.flush_done.value == 0
    assert dut.byte_valid.value == 0
    assert dut.block_done.value == 0

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_all_zeros(dut):
    """All-zero coefficient block → minimal compressed output."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [[0] * 4 for _ in range(4)]
    rtl_bytes = await encode_block_and_capture(dut, block)
    golden_bytes = golden_encode_block(block)

    assert rtl_bytes == golden_bytes, (
        f"All-zeros mismatch:\n  RTL:    {rtl_bytes.hex()}\n"
        f"  Golden: {golden_bytes.hex()}"
    )
    dut._log.info(f"test_all_zeros PASSED — {len(rtl_bytes)} bytes")


@cocotb.test()
async def test_single_dc(dut):
    """Single DC coefficient with various values."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    for val in [1, -1, 5, -3, 100, -100]:
        block = [[val, 0, 0, 0], [0]*4, [0]*4, [0]*4]
        rtl_bytes = await encode_block_and_capture(dut, block)
        golden_bytes = golden_encode_block(block)
        assert rtl_bytes == golden_bytes, (
            f"DC={val} mismatch:\n  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_single_dc PASSED — 6 values matched")


@cocotb.test()
async def test_known_blocks(dut):
    """Specific known coefficient blocks."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    blocks = [
        [[1, 2, 3, 4], [0]*4, [0]*4, [0]*4],
        [[1, -2, 0, 3], [0, 0, -1, 0], [0]*4, [0]*4],
        [[5, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, -2]],
        [[1]*4 for _ in range(4)],
        [[-1]*4 for _ in range(4)],
        [[10, -5, 3, -1], [-2, 4, -6, 8], [7, -9, 1, -3], [5, -7, 2, -4]],
    ]

    for i, block in enumerate(blocks):
        rtl_bytes = await encode_block_and_capture(dut, block)
        golden_bytes = golden_encode_block(block)
        assert rtl_bytes == golden_bytes, (
            f"Known block {i} mismatch:\n  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        await ClockCycles(dut.clk, 2)

    dut._log.info(f"test_known_blocks PASSED — all {len(blocks)} matched")


@cocotb.test()
async def test_random_blocks(dut):
    """100 random coefficient blocks, bit-exact comparison."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(12345)

    for t in range(100):
        block = [[random.randint(-15, 15) for _ in range(4)] for _ in range(4)]
        rtl_bytes = await encode_block_and_capture(dut, block)
        golden_bytes = golden_encode_block(block)
        assert rtl_bytes == golden_bytes, (
            f"Random block {t} mismatch:\n"
            f"  Block: {block}\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )

        # Verify decoder roundtrip
        symbols = coeff_block_to_symbols(block)
        dec = BoolDecoder(rtl_bytes)
        dec_syms = [(dec.decode_bool(128), 128) for _ in range(len(symbols))]
        recovered = symbols_to_coeff_block(dec_syms)
        assert recovered == block, (
            f"Random block {t} decoder roundtrip failed:\n"
            f"  Expected: {block}\n"
            f"  Got:      {recovered}"
        )

        if (t + 1) % 25 == 0:
            dut._log.info(f"  Random: {t+1}/100 passed")

    dut._log.info("test_random_blocks PASSED — all 100 matched")


@cocotb.test()
async def test_back_to_back(dut):
    """Multiple blocks encoded in sequence without reset."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(9999)

    for i in range(10):
        block = [[random.randint(-10, 10) for _ in range(4)] for _ in range(4)]
        rtl_bytes = await encode_block_and_capture(dut, block)
        golden_bytes = golden_encode_block(block)
        assert rtl_bytes == golden_bytes, (
            f"Back-to-back block {i} mismatch:\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_back_to_back PASSED — 10 blocks matched")
