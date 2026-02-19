"""
Cocotb testbench for mode_decision — SAD-based intra mode selection.
Compares RTL best_mode against Python golden model.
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
)
from golden.mode_decision import choose_best_mode


def pack_pixels(block_2d):
    """Pack 4x4 block into 128-bit integer."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            packed |= (block_2d[r][c] & 0xFF) << (idx * 8)
    return packed


def pack_8(pixels):
    """Pack list of 8 pixels into 64-bit integer."""
    packed = 0
    for i, v in enumerate(pixels):
        packed |= (v & 0xFF) << (i * 8)
    return packed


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


async def reset(dut):
    dut.rst_n.value = 0
    dut.start.value = 0
    dut.original_packed.value = 0
    dut.above_left.value = 128
    dut.above_packed.value = 0
    dut.left_packed.value = 0
    dut.has_above.value = 0
    dut.has_left.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def run_mode_decision(dut, original_2d, above, left, al,
                            has_above, has_left,
                            above_right=None, below_left=None):
    """Run one mode decision and return (best_mode, best_sad)."""
    above_8 = build_above_8(above if above else [al]*4,
                            above_right)
    left_8 = build_left_8(left if left else [al]*4,
                           below_left)

    dut.original_packed.value = pack_pixels(original_2d)
    dut.above_left.value = al
    dut.above_packed.value = pack_8(above_8)
    dut.left_packed.value = pack_8(left_8)
    dut.has_above.value = 1 if has_above else 0
    dut.has_left.value = 1 if has_left else 0
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0

    # Wait for done
    for _ in range(50):
        await RisingEdge(dut.clk)
        await Timer(1, unit='ns')
        if dut.done.value == 1:
            return int(dut.best_mode.value), int(dut.best_sad.value)

    assert False, "Mode decision did not complete within 50 cycles"


@cocotb.test()
async def test_flat_block(dut):
    """Flat block with matching neighbors -> SAD=0, DC wins."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    flat = [[100]*4 for _ in range(4)]
    above = [100]*4
    left = [100]*4

    mode, sad = await run_mode_decision(dut, flat, above, left, 100,
                                         True, True)
    assert sad == 0, f"Flat: SAD={sad}, expected 0"
    dut._log.info(f"test_flat_block PASSED: mode={MODE_NAMES.get(mode, mode)}")


@cocotb.test()
async def test_v_pred_wins(dut):
    """Vertical pattern -> V_PRED should win with SAD=0."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    above = [50, 100, 150, 200]
    original = [above[:] for _ in range(4)]
    left = [125]*4

    mode, sad = await run_mode_decision(dut, original, above, left, 50,
                                         True, True)
    assert mode == V_PRED, f"Expected V_PRED, got {MODE_NAMES.get(mode, mode)}"
    assert sad == 0, f"V_PRED SAD={sad}"
    dut._log.info("test_v_pred_wins PASSED")


@cocotb.test()
async def test_h_pred_wins(dut):
    """Horizontal pattern -> H_PRED should win with SAD=0."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    left = [50, 100, 150, 200]
    original = [[left[r]]*4 for r in range(4)]
    above = [125]*4

    mode, sad = await run_mode_decision(dut, original, above, left, 50,
                                         True, True)
    assert mode == H_PRED, f"Expected H_PRED, got {MODE_NAMES.get(mode, mode)}"
    assert sad == 0, f"H_PRED SAD={sad}"
    dut._log.info("test_h_pred_wins PASSED")


@cocotb.test()
async def test_d45_wins(dut):
    """D45 diagonal pattern -> D45_PRED should win."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    above = [10, 20, 30, 40]
    above_right = [50, 60, 70, 80]
    original = [
        [20, 30, 40, 50],
        [30, 40, 50, 60],
        [40, 50, 60, 70],
        [50, 60, 70, 80],
    ]

    mode, sad = await run_mode_decision(dut, original, above, [0]*4, 0,
                                         True, True,
                                         above_right=above_right)
    assert mode == D45_PRED, f"Expected D45_PRED, got {MODE_NAMES.get(mode, mode)}"
    assert sad == 0, f"D45 SAD={sad}"
    dut._log.info("test_d45_wins PASSED")


@cocotb.test()
async def test_no_neighbors(dut):
    """No neighbors -> only DC available."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    original = [[128]*4 for _ in range(4)]
    mode, sad = await run_mode_decision(dut, original, [128]*4, [128]*4, 128,
                                         False, False)
    assert mode == DC_PRED, f"Expected DC_PRED, got {mode}"
    assert sad == 0, f"SAD={sad}"
    dut._log.info("test_no_neighbors PASSED")


@cocotb.test()
async def test_random_vs_golden(dut):
    """200 random blocks, compare RTL mode choice vs golden model."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    random.seed(42)
    mismatches = 0
    sad_mismatches = 0

    for trial in range(200):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        above_right = [random.randint(0, 255) for _ in range(4)]
        original = [[random.randint(0, 255) for _ in range(4)]
                     for _ in range(4)]

        # Golden model
        g_mode, g_pred, g_sad = choose_best_mode(
            original, above, left, above_left=al,
            has_above_right=True, above_right=above_right
        )

        # RTL
        r_mode, r_sad = await run_mode_decision(
            dut, original, above, left, al, True, True,
            above_right=above_right)

        if r_mode != g_mode:
            # Modes differ — check if SADs are the same (tie-breaking)
            if r_sad != g_sad:
                mismatches += 1
                if mismatches <= 5:
                    dut._log.error(
                        f"Trial {trial}: RTL mode={r_mode} sad={r_sad}, "
                        f"golden mode={g_mode} sad={g_sad}")

        if r_sad != g_sad:
            sad_mismatches += 1

    # Allow mode ties (different mode, same SAD) but require same best SAD
    assert sad_mismatches == 0, \
        f"{sad_mismatches} SAD mismatches in 200 trials"
    dut._log.info(f"test_random_vs_golden PASSED: "
                  f"{mismatches} mode ties (allowed), 0 SAD mismatches")


@cocotb.test()
async def test_back_to_back(dut):
    """Two consecutive mode decisions without extra delay."""
    cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())
    await reset(dut)

    for trial in range(5):
        flat = [[100 + trial*10]*4 for _ in range(4)]
        above = [100 + trial*10]*4
        left = [100 + trial*10]*4

        mode, sad = await run_mode_decision(dut, flat, above, left,
                                             100 + trial*10, True, True)
        assert sad == 0, f"Trial {trial}: SAD={sad}"

    dut._log.info("test_back_to_back PASSED")
