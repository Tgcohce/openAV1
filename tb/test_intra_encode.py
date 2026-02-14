"""
Cocotb testbench for the intra_encode_top module.

DUT: intra_encode_top (full intra encode pipeline with reconstruction)

Pipeline latency:
    Forward path (DCT + Quant): 4 cycles from block_valid
    Reconstruction: 8 cycles from block_valid (4 forward + 4 recon)
    Entropy: variable (depends on coefficient magnitudes)

Tests:
    test_reset              — Reset clears outputs
    test_single_block_no_neighbors  — Top-left corner block (pred=128)
    test_single_block_with_left     — Block with left neighbor
    test_reconstruction_accuracy    — 100 random blocks, bit-exact recon
    test_two_blocks_sequential      — Feedback loop: recon → next block's neighbor
    test_row_of_four_blocks         — 4 consecutive blocks simulating 16x4 row
    test_sweep_qindex               — Fixed block, sweep qindex, verify bytes + recon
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
from golden.inverse_quant import dequantize_block
from golden.inverse_dct import inverse_dct4x4
from golden.predictor import dc_predict, predict_block, compute_residual, reconstruct_block
from golden.coeff_encode import coeff_block_to_symbols
from golden.bool_coder import BoolEncoder
from golden.encode_pipeline import encode_single_block, extract_right_col


# ======================================================================
# Helper functions
# ======================================================================

def pack_pixels(block):
    """Pack a 4x4 block of 8-bit unsigned pixels into a single integer."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            packed |= (block[r][c] & 0xFF) << (idx * 8)
    return packed


def pack_4pixels(vals):
    """Pack 4 × 8-bit unsigned values into a 32-bit integer."""
    packed = 0
    for i in range(4):
        packed |= (vals[i] & 0xFF) << (i * 8)
    return packed


def unpack_recon(packed_val):
    """Unpack a packed bus into a 4x4 block of 8-bit unsigned values."""
    block = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            block[r][c] = (packed_val >> (idx * 8)) & 0xFF
    return block


async def reset_dut(dut, cycles=5):
    """Assert reset, clear inputs, release."""
    dut.rst_n.value = 0
    dut.block_valid.value = 0
    dut.original_packed.value = 0
    dut.qindex.value = 0
    dut.has_above.value = 0
    dut.has_left.value = 0
    dut.above_packed.value = 0
    dut.left_packed.value = 0
    dut.flush.value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def drive_block(dut, original, qindex, above=None, left=None):
    """Drive one block into the pipeline.

    Args:
        original: 4x4 list of pixel values (0-255)
        qindex: quantization index
        above: 4 pixel values from above, or None
        left: 4 pixel values from left, or None
    """
    dut.block_valid.value = 1
    dut.original_packed.value = pack_pixels(original)
    dut.qindex.value = qindex
    dut.has_above.value = 1 if above is not None else 0
    dut.has_left.value = 1 if left is not None else 0
    dut.above_packed.value = pack_4pixels(above if above else [0, 0, 0, 0])
    dut.left_packed.value = pack_4pixels(left if left else [0, 0, 0, 0])
    await RisingEdge(dut.clk)
    dut.block_valid.value = 0


async def wait_block_done(dut, timeout=500):
    """Wait for block_done signal."""
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.block_done.value == 1:
            return
    raise TimeoutError("block_done not asserted within timeout")


async def wait_recon_valid(dut, timeout=50):
    """Wait for recon_valid and return unpacked reconstruction."""
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.recon_valid.value == 1:
            packed = int(dut.recon_packed.value)
            return unpack_recon(packed)
    raise TimeoutError("recon_valid not asserted within timeout")


async def flush_and_collect(dut, timeout=500):
    """Flush the bool encoder and collect all output bytes."""
    dut.flush.value = 1
    await RisingEdge(dut.clk)
    dut.flush.value = 0

    collected = bytearray()
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.byte_valid.value == 1:
            collected.append(int(dut.byte_out.value))
        if dut.flush_done.value == 1:
            break
    else:
        raise TimeoutError("flush_done not asserted within timeout")

    return bytes(collected)


async def encode_block_and_wait(dut, original, qindex, above=None, left=None):
    """Drive a block, wait for block_done, return reconstruction."""
    # Capture recon_valid concurrently
    recon_result = [None]

    async def recon_catcher():
        for _ in range(100):
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            if dut.recon_valid.value == 1:
                packed = int(dut.recon_packed.value)
                recon_result[0] = unpack_recon(packed)
                return

    catcher = cocotb.start_soon(recon_catcher())

    await drive_block(dut, original, qindex, above, left)
    await wait_block_done(dut)

    # Ensure catcher has completed
    for _ in range(5):
        await RisingEdge(dut.clk)
    await Timer(1, unit="ns")

    return recon_result[0]


# ======================================================================
# Golden model helper
# ======================================================================

def golden_encode_block(original, above, left, qindex):
    """Run the Python golden model for a single block.

    Returns: (recon, pred, qcoeffs, symbols, compressed_bytes)
    """
    enc = BoolEncoder()
    recon, pred = encode_single_block(original, above, left, qindex, enc)
    data = enc.finalize()

    # Also compute intermediate values for debugging
    residual = compute_residual(original, pred)
    dct = forward_dct4x4(residual)
    qcoeffs = quantize_block_recip(dct, qindex)
    symbols = coeff_block_to_symbols(qcoeffs)

    return recon, pred, qcoeffs, symbols, data


# ======================================================================
# Tests
# ======================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify reset clears all outputs."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.rst_n.value = 0
    dut.block_valid.value = 0
    dut.flush.value = 0
    dut.original_packed.value = 0
    dut.qindex.value = 0
    dut.has_above.value = 0
    dut.has_left.value = 0
    dut.above_packed.value = 0
    dut.left_packed.value = 0
    await ClockCycles(dut.clk, 5)
    await Timer(1, unit="ns")

    assert dut.busy.value == 0, "busy should be 0 during reset"
    assert dut.recon_valid.value == 0, "recon_valid should be 0 during reset"

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_single_block_no_neighbors(dut):
    """Encode one block at top-left corner (pred=128, no neighbors)."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    original = [[128] * 4 for _ in range(4)]
    qindex = 50

    # Golden model
    g_recon, g_pred, g_qcoeffs, g_symbols, g_bytes = golden_encode_block(
        original, None, None, qindex
    )

    # Drive RTL
    recon = await encode_block_and_wait(dut, original, qindex)

    # Wait a bit for busy to deassert
    await ClockCycles(dut.clk, 3)
    await Timer(1, unit="ns")

    assert recon is not None, "recon_valid never fired"

    # Compare reconstruction
    for r in range(4):
        for c in range(4):
            assert recon[r][c] == g_recon[r][c], (
                f"recon[{r}][{c}] RTL={recon[r][c]}, golden={g_recon[r][c]}"
            )

    # Flush and compare compressed bytes
    rtl_bytes = await flush_and_collect(dut)
    assert rtl_bytes == g_bytes, (
        f"Byte mismatch:\n  RTL:    {rtl_bytes.hex()}\n  Golden: {g_bytes.hex()}"
    )

    dut._log.info(
        f"test_single_block_no_neighbors PASSED — "
        f"recon OK, {len(rtl_bytes)} bytes match"
    )


@cocotb.test()
async def test_single_block_with_left(dut):
    """Encode one block with left neighbor available."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    original = [[200] * 4 for _ in range(4)]
    left = [180, 180, 180, 180]
    qindex = 50

    g_recon, g_pred, _, _, g_bytes = golden_encode_block(
        original, None, left, qindex
    )

    recon = await encode_block_and_wait(dut, original, qindex, left=left)
    await ClockCycles(dut.clk, 3)

    assert recon is not None, "recon_valid never fired"
    for r in range(4):
        for c in range(4):
            assert recon[r][c] == g_recon[r][c], (
                f"recon[{r}][{c}] RTL={recon[r][c]}, golden={g_recon[r][c]}"
            )

    rtl_bytes = await flush_and_collect(dut)
    assert rtl_bytes == g_bytes, (
        f"Byte mismatch:\n  RTL:    {rtl_bytes.hex()}\n  Golden: {g_bytes.hex()}"
    )

    dut._log.info(
        f"test_single_block_with_left PASSED — "
        f"pred={g_pred[0][0]}, {len(rtl_bytes)} bytes match"
    )


@cocotb.test()
async def test_reconstruction_accuracy(dut):
    """100 random blocks, verify RTL reconstruction matches Python bit-exact."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(42)

    for t in range(100):
        original = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        qi = random.randint(0, 200)
        has_above = random.choice([True, False])
        has_left = random.choice([True, False])
        above = [random.randint(0, 255) for _ in range(4)] if has_above else None
        left = [random.randint(0, 255) for _ in range(4)] if has_left else None

        # Golden
        g_recon, _, _, _, _ = golden_encode_block(original, above, left, qi)

        # RTL
        recon = await encode_block_and_wait(dut, original, qi, above=above, left=left)
        assert recon is not None, f"Trial {t}: recon_valid never fired"

        for r in range(4):
            for c in range(4):
                assert recon[r][c] == g_recon[r][c], (
                    f"Trial {t}: recon[{r}][{c}] RTL={recon[r][c]}, "
                    f"golden={g_recon[r][c]}"
                )

        # Must flush + reset bool encoder between blocks (each is independent)
        rtl_bytes = await flush_and_collect(dut)

        if (t + 1) % 25 == 0:
            dut._log.info(f"  {t+1}/100 passed")

    dut._log.info("test_reconstruction_accuracy PASSED — all 100 bit-exact")


@cocotb.test()
async def test_two_blocks_sequential(dut):
    """Encode two blocks: use first block's recon as second block's left neighbor."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block1 = [[100] * 4 for _ in range(4)]
    block2 = [[110] * 4 for _ in range(4)]
    qi = 30

    # Golden: block 1 (no neighbors)
    g_enc = BoolEncoder()
    g_recon1, _ = encode_single_block(block1, None, None, qi, g_enc)
    g_left1 = extract_right_col(g_recon1)

    # Golden: block 2 (left = recon1's right column)
    g_recon2, _ = encode_single_block(block2, None, g_left1, qi, g_enc)
    g_bytes = g_enc.finalize()

    # RTL: block 1
    recon1 = await encode_block_and_wait(dut, block1, qi)
    assert recon1 is not None

    # Extract right column from RTL recon for next block
    rtl_left1 = [recon1[r][3] for r in range(4)]

    # Verify recon1 matches golden
    for r in range(4):
        for c in range(4):
            assert recon1[r][c] == g_recon1[r][c], (
                f"Block 1: recon[{r}][{c}] RTL={recon1[r][c]}, golden={g_recon1[r][c]}"
            )

    # RTL: block 2 (don't flush between blocks — same encoder instance)
    recon2 = await encode_block_and_wait(dut, block2, qi, left=rtl_left1)
    assert recon2 is not None

    for r in range(4):
        for c in range(4):
            assert recon2[r][c] == g_recon2[r][c], (
                f"Block 2: recon[{r}][{c}] RTL={recon2[r][c]}, golden={g_recon2[r][c]}"
            )

    # Flush and compare total bitstream
    rtl_bytes = await flush_and_collect(dut)
    assert rtl_bytes == g_bytes, (
        f"Byte mismatch:\n  RTL:    {rtl_bytes.hex()}\n  Golden: {g_bytes.hex()}"
    )

    dut._log.info(
        f"test_two_blocks_sequential PASSED — "
        f"feedback loop verified, {len(rtl_bytes)} bytes match"
    )


@cocotb.test()
async def test_row_of_four_blocks(dut):
    """Encode 4 consecutive blocks (16x4 image row), each using previous recon as left."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(99)
    qi = 50
    blocks = [
        [[random.randint(80, 180) for _ in range(4)] for _ in range(4)]
        for _ in range(4)
    ]

    # Golden
    g_enc = BoolEncoder()
    g_recons = []
    g_left = None
    for block in blocks:
        recon, _ = encode_single_block(block, None, g_left, qi, g_enc)
        g_recons.append(recon)
        g_left = extract_right_col(recon)
    g_bytes = g_enc.finalize()

    # RTL
    rtl_recons = []
    rtl_left = None
    for i, block in enumerate(blocks):
        recon = await encode_block_and_wait(dut, block, qi, left=rtl_left)
        assert recon is not None, f"Block {i}: recon_valid never fired"

        for r in range(4):
            for c in range(4):
                assert recon[r][c] == g_recons[i][r][c], (
                    f"Block {i}: recon[{r}][{c}] RTL={recon[r][c]}, "
                    f"golden={g_recons[i][r][c]}"
                )

        rtl_recons.append(recon)
        rtl_left = [recon[r][3] for r in range(4)]

    # Flush and compare
    rtl_bytes = await flush_and_collect(dut)
    assert rtl_bytes == g_bytes, (
        f"Byte mismatch ({len(rtl_bytes)} vs {len(g_bytes)} bytes):\n"
        f"  RTL:    {rtl_bytes.hex()}\n  Golden: {g_bytes.hex()}"
    )

    dut._log.info(
        f"test_row_of_four_blocks PASSED — "
        f"4 blocks with feedback, {len(rtl_bytes)} bytes match"
    )


@cocotb.test()
async def test_sweep_qindex(dut):
    """Fixed block, sweep qindex, verify recon + bytes match golden at each."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    original = [[100, 120, 140, 160],
                [110, 130, 150, 170],
                [105, 125, 145, 165],
                [115, 135, 155, 175]]
    above = [128, 128, 128, 128]
    left = [128, 128, 128, 128]

    for qi in [20, 50, 80, 100, 150, 200]:
        # Golden
        g_enc = BoolEncoder()
        g_recon, _, _, _, g_bytes = golden_encode_block(
            original, above, left, qi
        )

        # RTL
        recon = await encode_block_and_wait(dut, original, qi, above=above, left=left)
        assert recon is not None, f"qi={qi}: recon_valid never fired"

        for r in range(4):
            for c in range(4):
                assert recon[r][c] == g_recon[r][c], (
                    f"qi={qi}: recon[{r}][{c}] RTL={recon[r][c]}, golden={g_recon[r][c]}"
                )

        rtl_bytes = await flush_and_collect(dut)
        assert rtl_bytes == g_bytes, (
            f"qi={qi}: byte mismatch\n  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {g_bytes.hex()}"
        )

        dut._log.info(f"  qi={qi}: {len(rtl_bytes)} bytes, recon match — PASS")

    dut._log.info("test_sweep_qindex PASSED — all qindex values match")
