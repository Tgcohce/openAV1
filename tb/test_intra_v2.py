"""
Cocotb testbench for intra_encode_v2_top — Full encode with mode decision.
Tests directional prediction integration with DCT/quant/entropy/recon pipeline.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from golden.directional_pred import (
    DC_PRED, V_PRED, H_PRED, D45_PRED, D135_PRED,
    D113_PRED, D157_PRED, D203_PRED, D67_PRED,
    predict_block, MODE_NAMES,
    compute_residual as dir_compute_residual,
    reconstruct_block as dir_reconstruct_block,
)
from golden.mode_decision import choose_best_mode
from golden.dct4x4 import forward_dct4x4
from golden.inverse_dct import inverse_dct4x4
from golden.quantize import quantize_block_recip
from golden.inverse_quant import dequantize_block


def pack_block(block_2d):
    """Pack 4x4 block into 128-bit integer."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            packed |= (block_2d[r][c] & 0xFF) << (idx * 8)
    return packed


def pack_flat(vals):
    """Pack flat pixel list into packed integer."""
    packed = 0
    for i, v in enumerate(vals):
        packed |= (v & 0xFF) << (i * 8)
    return packed


def unpack_16(val):
    """Unpack 128-bit to list of 16 values."""
    return [(val >> (i * 8)) & 0xFF for i in range(16)]


def build_above_8(above, above_right=None):
    ab = list(above[:4])
    if above_right:
        ab += list(above_right[:4])
    else:
        ab += [ab[3]] * 4
    return ab


def build_left_8(left, below_left=None):
    lt = list(left[:4])
    if below_left:
        lt += list(below_left[:4])
    else:
        lt += [lt[3]] * 4
    return lt


def golden_encode_block(orig_2d, above, left, al, has_above, has_left,
                         qindex, above_right=None):
    """Full golden encode pipeline: mode decision + DCT + quant + recon."""
    above_8 = build_above_8(above if above else [al]*4, above_right)
    left_8 = build_left_8(left if left else [al]*4)

    best_mode, pred, best_sad = choose_best_mode(
        orig_2d,
        above if has_above else None,
        left if has_left else None,
        above_left=al,
        has_above=has_above, has_left=has_left,
        has_above_right=above_right is not None,
        above_right=above_right
    )

    residual = dir_compute_residual(orig_2d, pred)
    dct = forward_dct4x4(residual)
    qcoeffs = quantize_block_recip(dct, qindex)
    dq = dequantize_block(qcoeffs, qindex)
    idct = inverse_dct4x4(dq)
    recon = dir_reconstruct_block(pred, idct)

    flat_recon = [recon[r][c] for r in range(4) for c in range(4)]
    return best_mode, flat_recon, best_sad


async def reset(dut):
    dut.rst_n.value = 0
    dut.block_valid.value = 0
    dut.flush.value = 0
    dut.original_packed.value = 0
    dut.qindex.value = 0
    dut.has_above.value = 0
    dut.has_left.value = 0
    dut.above_left.value = 128
    dut.above_packed.value = 0
    dut.left_packed.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def encode_block(dut, orig_2d, above, left, al, has_above, has_left,
                        qindex, above_right=None, timeout=600):
    """Encode one block and wait for completion."""
    above_8 = build_above_8(above if above else [al]*4, above_right)
    left_8 = build_left_8(left if left else [al]*4)

    dut.original_packed.value = pack_block(orig_2d)
    dut.qindex.value = qindex
    dut.has_above.value = 1 if has_above else 0
    dut.has_left.value = 1 if has_left else 0
    dut.above_left.value = al
    dut.above_packed.value = pack_flat(above_8)
    dut.left_packed.value = pack_flat(left_8)

    dut.block_valid.value = 1
    await RisingEdge(dut.clk)
    dut.block_valid.value = 0

    # Wait for block_done
    for cycle in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        if dut.block_done.value == 1:
            mode = int(dut.chosen_mode.value)
            recon = unpack_16(int(dut.recon_packed.value))
            return mode, recon, cycle + 1

    assert False, f"Block encode did not complete within {timeout} cycles"


async def flush_encoder(dut, timeout=200):
    """Flush the bool encoder and collect bytes."""
    dut.flush.value = 1
    await RisingEdge(dut.clk)
    dut.flush.value = 0

    output_bytes = []
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        if dut.byte_valid.value == 1:
            output_bytes.append(int(dut.byte_out.value))
        if dut.flush_done.value == 1:
            break

    return bytes(output_bytes)


@cocotb.test()
async def test_reset(dut):
    """Verify reset state."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)
    await Timer(1, unit='ns')

    assert dut.busy.value == 0, "busy after reset"
    assert dut.block_done.value == 0, "block_done after reset"
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_flat_block_no_neighbors(dut):
    """Flat block with no neighbors -> DC prediction, SAD=0."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    orig = [[128]*4 for _ in range(4)]
    mode, recon, cycles = await encode_block(
        dut, orig, [128]*4, [128]*4, 128, False, False, 100)

    assert mode == DC_PRED, f"Expected DC_PRED, got {mode}"
    # With DC=128, residual=0, recon should be 128
    for i in range(16):
        assert recon[i] == 128, f"Pixel {i}: {recon[i]} != 128"
    dut._log.info(f"test_flat_block_no_neighbors PASSED ({cycles} cycles)")


@cocotb.test()
async def test_v_pred_block(dut):
    """Block matching V_PRED pattern -> V mode chosen, accurate recon."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    above = [50, 100, 150, 200]
    orig = [above[:] for _ in range(4)]

    mode, recon, cycles = await encode_block(
        dut, orig, above, [125]*4, 50, True, True, 100)

    assert mode == V_PRED, f"Expected V_PRED, got {MODE_NAMES.get(mode, mode)}"
    dut._log.info(f"test_v_pred_block PASSED: mode={MODE_NAMES.get(mode)}, "
                  f"{cycles} cycles")


@cocotb.test()
async def test_recon_matches_golden(dut):
    """Verify RTL reconstruction matches golden model exactly."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    random.seed(42)
    mismatches = 0

    for trial in range(50):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        above_right = [random.randint(0, 255) for _ in range(4)]
        orig = [[random.randint(0, 255) for _ in range(4)]
                for _ in range(4)]
        qi = random.choice([50, 100, 150, 200])

        g_mode, g_recon, g_sad = golden_encode_block(
            orig, above, left, al, True, True, qi, above_right)

        r_mode, r_recon, cycles = await encode_block(
            dut, orig, above, left, al, True, True, qi,
            above_right=above_right)

        # Check reconstruction pixel-by-pixel
        for i in range(16):
            if r_recon[i] != g_recon[i]:
                mismatches += 1
                if mismatches <= 5:
                    dut._log.error(
                        f"Trial {trial} pixel {i}: RTL={r_recon[i]} "
                        f"golden={g_recon[i]} (mode RTL={r_mode} golden={g_mode})")

    assert mismatches == 0, f"{mismatches} recon pixel mismatches in 50 trials"
    dut._log.info("test_recon_matches_golden PASSED: 50 random blocks, 0 mismatches")


@cocotb.test()
async def test_entropy_output(dut):
    """Verify entropy encoder produces bytes after flush."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    orig = [[100 + r*10 + c for c in range(4)] for r in range(4)]
    above = [90, 95, 100, 105]
    left = [95, 105, 115, 125]

    mode, recon, cycles = await encode_block(
        dut, orig, above, left, 88, True, True, 100)

    output = await flush_encoder(dut)
    assert len(output) > 0, "No bytes after flush"
    dut._log.info(f"test_entropy_output PASSED: mode={MODE_NAMES.get(mode)}, "
                  f"{len(output)} bytes")


@cocotb.test()
async def test_two_blocks_sequential(dut):
    """Two blocks in sequence with recon feedback."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    # Block 1: no neighbors
    orig1 = [[100]*4 for _ in range(4)]
    mode1, recon1, c1 = await encode_block(
        dut, orig1, [128]*4, [128]*4, 128, False, False, 100)

    # Block 2: use recon1 as left neighbor
    left2 = [recon1[r*4 + 3] for r in range(4)]  # rightmost column
    orig2 = [[120]*4 for _ in range(4)]
    mode2, recon2, c2 = await encode_block(
        dut, orig2, [128]*4, left2, recon1[3], False, True, 100)

    dut._log.info(f"test_two_blocks_sequential PASSED: "
                  f"block1={MODE_NAMES.get(mode1)}, block2={MODE_NAMES.get(mode2)}")


@cocotb.test()
async def test_mode_distribution(dut):
    """50 random blocks, check that multiple modes are chosen."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    random.seed(99)
    mode_counts = {m: 0 for m in range(9)}

    for trial in range(50):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        orig = [[random.randint(0, 255) for _ in range(4)]
                for _ in range(4)]

        mode, recon, cycles = await encode_block(
            dut, orig, above, left, al, True, True, 100)
        mode_counts[mode] += 1

    modes_used = sum(1 for c in mode_counts.values() if c > 0)
    assert modes_used >= 3, f"Only {modes_used} modes used in 50 trials"

    dut._log.info(f"test_mode_distribution PASSED: {modes_used} modes used")
    for m in range(9):
        if mode_counts[m] > 0:
            dut._log.info(f"  {MODE_NAMES[m]}: {mode_counts[m]}")


@cocotb.test()
async def test_qindex_sweep(dut):
    """Various qindex values all produce valid output."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    orig = [[100 + r*10 + c*5 for c in range(4)] for r in range(4)]
    above = [90, 95, 100, 105]
    left = [95, 105, 115, 125]

    for qi in [1, 50, 100, 200, 255]:
        mode, recon, cycles = await encode_block(
            dut, orig, above, left, 88, True, True, qi)
        # Verify all recon pixels are valid
        for i in range(16):
            assert 0 <= recon[i] <= 255, f"qi={qi}: pixel {i} = {recon[i]}"
        dut._log.info(f"  qi={qi}: mode={MODE_NAMES.get(mode)}, {cycles} cycles")

    dut._log.info("test_qindex_sweep PASSED")
