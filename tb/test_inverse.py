"""
Cocotb testbench for the inverse quantizer + inverse DCT pipeline.

DUT: inverse_quant_idct_pipe (inverse_quantizer → idct4x4)
     3-cycle latency: 1 (inv_quant) + 2 (IDCT)

Tests:
    test_reset              — Verify reset clears outputs
    test_all_zeros          — Zero block → zero output
    test_idct_only          — IDCT of known DCT output (bypass quant by setting qindex=0)
    test_roundtrip_single   — Single block forward→inverse roundtrip
    test_roundtrip_random   — 200 random blocks, various qindex values
    test_pipeline_throughput — Back-to-back blocks, check valid timing
    test_edge_cases         — Max-value coefficients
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

QOUT_WIDTH = 16
PIXEL_WIDTH = 16


def pack_qcoeffs(qblock):
    """Pack a 4x4 block of quantized coefficients into a single integer."""
    packed = 0
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            val = qblock[r][c] & ((1 << QOUT_WIDTH) - 1)
            packed |= (val << (idx * QOUT_WIDTH))
    return packed


def unpack_pixels(packed_val, width=PIXEL_WIDTH):
    """Unpack a packed bus into a 4x4 block of signed values."""
    mask = (1 << width) - 1
    sign_bit = 1 << (width - 1)
    block = [[0] * 4 for _ in range(4)]
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            val = (packed_val >> (idx * width)) & mask
            if val & sign_bit:
                val -= (1 << width)
            block[r][c] = val
    return block


def golden_inverse(qblock, qindex):
    """Golden model: inverse quantize → inverse DCT."""
    dq = dequantize_block(qblock, qindex)
    return inverse_dct4x4(dq)


async def reset_dut(dut, cycles=5):
    """Assert reset, clear inputs, release."""
    dut.rst_n.value = 0
    dut.valid_in.value = 0
    dut.qindex.value = 0
    for i in range(16):
        dut.qcoeff_in[i].value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def drive_block(dut, qblock, qindex):
    """Drive one block into the pipeline."""
    dut.valid_in.value = 1
    dut.qindex.value = qindex
    for r in range(4):
        for c in range(4):
            idx = r * 4 + c
            val = qblock[r][c]
            if val < 0:
                val += (1 << QOUT_WIDTH)
            dut.qcoeff_in[idx].value = val
    await RisingEdge(dut.clk)
    dut.valid_in.value = 0


async def wait_valid_out(dut, timeout=20):
    """Wait for valid_out and return the unpacked pixel block."""
    for _ in range(timeout):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if dut.valid_out.value == 1:
            packed = int(dut.pixel_out.value)
            return unpack_pixels(packed)
    raise TimeoutError("valid_out not asserted within timeout")


# ===========================================================================
# Tests
# ===========================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify reset clears all outputs."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.rst_n.value = 0
    dut.valid_in.value = 0
    dut.qindex.value = 0
    for i in range(16):
        dut.qcoeff_in[i].value = 0
    await ClockCycles(dut.clk, 5)
    await Timer(1, unit="ns")

    assert dut.valid_out.value == 0, "valid_out should be 0 during reset"

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_all_zeros(dut):
    """Zero quantized block → zero pixel output."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    qblock = [[0] * 4 for _ in range(4)]
    await drive_block(dut, qblock, 128)
    result = await wait_valid_out(dut)

    for r in range(4):
        for c in range(4):
            assert result[r][c] == 0, f"[{r}][{c}] = {result[r][c]}, expected 0"

    dut._log.info("test_all_zeros PASSED")


@cocotb.test()
async def test_idct_only(dut):
    """Test IDCT path with known DCT output (qindex=0, quant=4).

    Forward DCT of [[1,0,0,0],[0]*4,[0]*4,[0]*4] produces known coefficients.
    Quantize with qindex=0 (quant=4), then inverse should recover original.
    """
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    test_blocks = [
        [[1, 0, 0, 0], [0]*4, [0]*4, [0]*4],
        [[1]*4 for _ in range(4)],
        [[128]*4 for _ in range(4)],
    ]

    for i, block in enumerate(test_blocks):
        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, 0)
        golden = golden_inverse(qblock, 0)

        await drive_block(dut, qblock, 0)
        result = await wait_valid_out(dut)

        max_err = max(abs(result[r][c] - golden[r][c])
                      for r in range(4) for c in range(4))
        assert max_err == 0, (
            f"Block {i} golden mismatch: max_err={max_err}\n"
            f"  Golden: {golden}\n  RTL:    {result}"
        )

        # Check reconstruction quality
        recon_err = max(abs(result[r][c] - block[r][c])
                        for r in range(4) for c in range(4))
        dut._log.info(f"  Block {i}: recon error = {recon_err}")

    dut._log.info("test_idct_only PASSED")


@cocotb.test()
async def test_roundtrip_single(dut):
    """Single block forward→inverse roundtrip at various qindex values."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    block = [[10, -5, 3, -1], [-2, 4, -6, 8], [7, -9, 1, -3], [5, -7, 2, -4]]

    for qi in [0, 10, 50, 100, 150, 200, 255]:
        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, qi)
        golden = golden_inverse(qblock, qi)

        await drive_block(dut, qblock, qi)
        result = await wait_valid_out(dut)

        max_err = max(abs(result[r][c] - golden[r][c])
                      for r in range(4) for c in range(4))
        assert max_err == 0, (
            f"qindex={qi} golden mismatch: max_err={max_err}\n"
            f"  Golden: {golden}\n  RTL:    {result}"
        )

        recon_err = max(abs(result[r][c] - block[r][c])
                        for r in range(4) for c in range(4))
        dut._log.info(f"  qindex={qi}: golden match, recon error = {recon_err}")

    dut._log.info("test_roundtrip_single PASSED")


@cocotb.test()
async def test_roundtrip_random(dut):
    """200 random blocks with random qindex, bit-exact golden comparison."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(42)
    worst_recon_err = 0

    for t in range(200):
        block = [[random.randint(-255, 255) for _ in range(4)] for _ in range(4)]
        qi = random.randint(0, 255)

        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, qi)
        golden = golden_inverse(qblock, qi)

        await drive_block(dut, qblock, qi)
        result = await wait_valid_out(dut)

        # Bit-exact match with golden model
        max_err = max(abs(result[r][c] - golden[r][c])
                      for r in range(4) for c in range(4))
        assert max_err == 0, (
            f"Trial {t} (qi={qi}) golden mismatch: max_err={max_err}\n"
            f"  Block:  {block}\n"
            f"  QBlock: {qblock}\n"
            f"  Golden: {golden}\n"
            f"  RTL:    {result}"
        )

        # Track reconstruction quality
        recon_err = max(abs(result[r][c] - block[r][c])
                        for r in range(4) for c in range(4))
        worst_recon_err = max(worst_recon_err, recon_err)

        if (t + 1) % 50 == 0:
            dut._log.info(f"  {t+1}/200 passed")

    dut._log.info(f"test_roundtrip_random PASSED — worst recon error: {worst_recon_err}")


@cocotb.test()
async def test_pipeline_throughput(dut):
    """Drive back-to-back blocks, verify all results arrive correctly."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(7777)
    N = 10
    goldens = []

    # Concurrent result collector
    results = []

    async def collector():
        while len(results) < N:
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            if dut.valid_out.value == 1:
                packed = int(dut.pixel_out.value)
                results.append(unpack_pixels(packed))

    # Start collector concurrently
    collect_task = cocotb.start_soon(collector())

    # Drive N blocks back-to-back
    for i in range(N):
        block = [[random.randint(-100, 100) for _ in range(4)] for _ in range(4)]
        qi = random.randint(0, 100)
        dct = forward_dct4x4(block)
        qblock = quantize_block_recip(dct, qi)
        golden = golden_inverse(qblock, qi)
        goldens.append(golden)

        await drive_block(dut, qblock, qi)

    # Wait for all results to be collected
    for _ in range(30):
        if len(results) >= N:
            break
        await RisingEdge(dut.clk)
    await Timer(1, unit="ns")

    assert len(results) == N, f"Expected {N} results, got {len(results)}"

    for i in range(N):
        max_err = max(abs(results[i][r][c] - goldens[i][r][c])
                      for r in range(4) for c in range(4))
        assert max_err == 0, f"Block {i} mismatch"

    dut._log.info(f"test_pipeline_throughput PASSED — {N} back-to-back blocks")


@cocotb.test()
async def test_edge_cases(dut):
    """Edge cases: large coefficient values, extreme qindex."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    edge_cases = [
        # (qblock, qindex, description)
        ([[32767, 0, 0, 0], [0]*4, [0]*4, [0]*4], 0, "max positive DC, qi=0"),
        ([[-32767, 0, 0, 0], [0]*4, [0]*4, [0]*4], 0, "max negative DC, qi=0"),
        ([[1, 0, 0, 0], [0]*4, [0]*4, [0]*4], 255, "small DC, max qi"),
        ([[1]*4 for _ in range(4)], 128, "all ones, mid qi"),
        ([[-1]*4 for _ in range(4)], 128, "all neg ones, mid qi"),
    ]

    for qblock, qi, desc in edge_cases:
        golden = golden_inverse(qblock, qi)

        await drive_block(dut, qblock, qi)
        result = await wait_valid_out(dut)

        max_err = max(abs(result[r][c] - golden[r][c])
                      for r in range(4) for c in range(4))
        assert max_err == 0, (
            f"{desc}: golden mismatch max_err={max_err}\n"
            f"  Golden: {golden}\n  RTL:    {result}"
        )
        dut._log.info(f"  {desc}: PASS")

    dut._log.info("test_edge_cases PASSED")
