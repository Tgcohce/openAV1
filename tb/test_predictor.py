"""
Cocotb testbench for the dc_predictor module.

DUT: dc_predictor (combinational DC prediction, residual, reconstruction)

Tests:
    test_dc_normal        — Normal prediction (both above and left available)
    test_dc_edge_cases    — Top-only, left-only, corner
    test_residual         — Residual = original - prediction
    test_reconstruction   — clip(prediction + idct_residual, 0, 255)
    test_random           — 200 random cases, bit-exact golden comparison
"""

import sys
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from golden.predictor import dc_predict, compute_residual, reconstruct_block


async def settle(dut):
    """Wait for combinational logic to settle."""
    await Timer(1, unit="ns")


def set_above(dut, vals):
    for i in range(4):
        dut.above[i].value = vals[i]


def set_left(dut, vals):
    for i in range(4):
        dut.left[i].value = vals[i]


def set_original(dut, block):
    for r in range(4):
        for c in range(4):
            dut.original[r * 4 + c].value = block[r][c]


def set_idct_residual(dut, block):
    for r in range(4):
        for c in range(4):
            val = block[r][c]
            if val < 0:
                val += (1 << 16)
            dut.idct_residual[r * 4 + c].value = val


def get_residual(dut):
    block = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            val = int(dut.residual[r * 4 + c].value)
            if val >= (1 << 15):
                val -= (1 << 16)
            block[r][c] = val
    return block


def get_reconstructed(dut):
    block = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            block[r][c] = int(dut.reconstructed[r * 4 + c].value)
    return block


@cocotb.test()
async def test_dc_normal(dut):
    """Normal DC prediction with both above and left available."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    cases = [
        ([100, 100, 100, 100], [100, 100, 100, 100], 100),
        ([200, 200, 200, 200], [0, 0, 0, 0], 100),
        ([255, 255, 255, 255], [255, 255, 255, 255], 255),
        ([0, 0, 0, 0], [0, 0, 0, 0], 0),
        ([10, 20, 30, 40], [50, 60, 70, 80], 45),  # (100+260+4)/8=45
    ]

    for above, left, expected in cases:
        dut.has_above.value = 1
        dut.has_left.value = 1
        set_above(dut, above)
        set_left(dut, left)
        set_original(dut, [[0]*4 for _ in range(4)])
        set_idct_residual(dut, [[0]*4 for _ in range(4)])
        await settle(dut)

        pred = int(dut.pred_val.value)
        golden = dc_predict(above, left)
        assert pred == golden, f"above={above}, left={left}: got {pred}, expected {golden}"

    dut._log.info("test_dc_normal PASSED")


@cocotb.test()
async def test_dc_edge_cases(dut):
    """Edge cases: top-only, left-only, corner."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    set_original(dut, [[0]*4 for _ in range(4)])
    set_idct_residual(dut, [[0]*4 for _ in range(4)])

    # Top-left corner
    dut.has_above.value = 0
    dut.has_left.value = 0
    set_above(dut, [0, 0, 0, 0])
    set_left(dut, [0, 0, 0, 0])
    await settle(dut)
    assert int(dut.pred_val.value) == 128, f"Corner: got {int(dut.pred_val.value)}"

    # Top row (left only)
    dut.has_above.value = 0
    dut.has_left.value = 1
    set_left(dut, [100, 100, 100, 100])
    await settle(dut)
    golden = dc_predict(None, [100, 100, 100, 100])
    assert int(dut.pred_val.value) == golden

    # Left column (above only)
    dut.has_above.value = 1
    dut.has_left.value = 0
    set_above(dut, [200, 200, 200, 200])
    await settle(dut)
    golden = dc_predict([200, 200, 200, 200], None)
    assert int(dut.pred_val.value) == golden

    dut._log.info("test_dc_edge_cases PASSED")


@cocotb.test()
async def test_residual(dut):
    """Residual computation: original - prediction."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    set_idct_residual(dut, [[0]*4 for _ in range(4)])

    # Uniform block: residual should be original - pred
    dut.has_above.value = 1
    dut.has_left.value = 1
    set_above(dut, [100, 100, 100, 100])
    set_left(dut, [100, 100, 100, 100])
    original = [[150] * 4 for _ in range(4)]
    set_original(dut, original)
    await settle(dut)

    pred = int(dut.pred_val.value)
    assert pred == 100
    residual = get_residual(dut)
    for r in range(4):
        for c in range(4):
            assert residual[r][c] == 50, f"[{r}][{c}] = {residual[r][c]}, expected 50"

    # Negative residuals
    original = [[50] * 4 for _ in range(4)]
    set_original(dut, original)
    await settle(dut)
    residual = get_residual(dut)
    for r in range(4):
        for c in range(4):
            assert residual[r][c] == -50, f"[{r}][{c}] = {residual[r][c]}, expected -50"

    dut._log.info("test_residual PASSED")


@cocotb.test()
async def test_reconstruction(dut):
    """Reconstruction with clipping."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    set_original(dut, [[0]*4 for _ in range(4)])

    # Normal reconstruction (no clipping)
    dut.has_above.value = 1
    dut.has_left.value = 1
    set_above(dut, [100, 100, 100, 100])
    set_left(dut, [100, 100, 100, 100])
    set_idct_residual(dut, [[50]*4 for _ in range(4)])
    await settle(dut)
    recon = get_reconstructed(dut)
    for r in range(4):
        for c in range(4):
            assert recon[r][c] == 150, f"[{r}][{c}] = {recon[r][c]}"

    # Clip to 255
    set_idct_residual(dut, [[200]*4 for _ in range(4)])
    await settle(dut)
    recon = get_reconstructed(dut)
    for r in range(4):
        for c in range(4):
            assert recon[r][c] == 255, f"Clip high: [{r}][{c}] = {recon[r][c]}"

    # Clip to 0
    set_above(dut, [10, 10, 10, 10])
    set_left(dut, [10, 10, 10, 10])
    set_idct_residual(dut, [[-50]*4 for _ in range(4)])
    await settle(dut)
    recon = get_reconstructed(dut)
    for r in range(4):
        for c in range(4):
            assert recon[r][c] == 0, f"Clip low: [{r}][{c}] = {recon[r][c]}"

    dut._log.info("test_reconstruction PASSED")


@cocotb.test()
async def test_random(dut):
    """200 random cases, bit-exact golden comparison."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    random.seed(42)

    for t in range(200):
        # Random configuration
        has_above = random.choice([True, False])
        has_left = random.choice([True, False])
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        original = [[random.randint(0, 255) for _ in range(4)] for _ in range(4)]
        idct_res = [[random.randint(-100, 100) for _ in range(4)] for _ in range(4)]

        # Drive DUT
        dut.has_above.value = 1 if has_above else 0
        dut.has_left.value = 1 if has_left else 0
        set_above(dut, above)
        set_left(dut, left)
        set_original(dut, original)
        set_idct_residual(dut, idct_res)
        await settle(dut)

        # Golden model
        g_above = above if has_above else None
        g_left = left if has_left else None
        g_pred = dc_predict(g_above, g_left)
        g_pred_block = [[g_pred] * 4 for _ in range(4)]
        g_residual = compute_residual(original, g_pred_block)
        g_recon = reconstruct_block(g_pred_block, idct_res)

        # Compare prediction
        rtl_pred = int(dut.pred_val.value)
        assert rtl_pred == g_pred, (
            f"Trial {t}: pred mismatch: RTL={rtl_pred}, golden={g_pred}"
        )

        # Compare residual
        rtl_residual = get_residual(dut)
        for r in range(4):
            for c in range(4):
                assert rtl_residual[r][c] == g_residual[r][c], (
                    f"Trial {t}: residual[{r}][{c}] RTL={rtl_residual[r][c]}, "
                    f"golden={g_residual[r][c]}"
                )

        # Compare reconstruction
        rtl_recon = get_reconstructed(dut)
        for r in range(4):
            for c in range(4):
                assert rtl_recon[r][c] == g_recon[r][c], (
                    f"Trial {t}: recon[{r}][{c}] RTL={rtl_recon[r][c]}, "
                    f"golden={g_recon[r][c]}"
                )

        if (t + 1) % 50 == 0:
            dut._log.info(f"  {t+1}/200 passed")

    dut._log.info("test_random PASSED — all 200 matched")
