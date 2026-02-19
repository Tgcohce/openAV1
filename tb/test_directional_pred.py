"""
Cocotb testbench for directional_predictor — all 9 AV1 intra prediction modes.
Compares RTL output against the Python golden model for bit-exact matching.
"""

import cocotb
from cocotb.triggers import Timer
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from golden.directional_pred import (
    DC_PRED, V_PRED, H_PRED, D45_PRED, D135_PRED,
    D113_PRED, D157_PRED, D203_PRED, D67_PRED,
    predict_block, MODE_NAMES,
)


def pack_8(pixels):
    """Pack list of 8-bit pixels into a packed integer, LSB-first."""
    packed = 0
    for i, v in enumerate(pixels):
        packed |= (v & 0xFF) << (i * 8)
    return packed


def unpack_16(val):
    """Unpack 128-bit integer into list of 16 pixel values."""
    return [(val >> (i * 8)) & 0xFF for i in range(16)]


def pred_to_flat(pred_2d):
    """Convert 4x4 2D prediction to flat row-major list."""
    return [pred_2d[r][c] for r in range(4) for c in range(4)]


def drive_and_read(dut, mode, above_left, above_8, left_8, has_above, has_left):
    """Drive inputs and read combinational output (no clock needed)."""
    dut.mode.value = mode
    dut.above_left.value = above_left
    dut.above_packed.value = pack_8(above_8)
    dut.left_packed.value = pack_8(left_8)
    dut.has_above.value = 1 if has_above else 0
    dut.has_left.value = 1 if has_left else 0


def build_above_8(above, above_right=None):
    """Build 8-pixel above reference (4 above + 4 extension)."""
    ab = list(above[:4])
    if above_right:
        ab += list(above_right[:4])
    else:
        ab += [ab[3]] * 4
    return ab


def build_left_8(left, below_left=None):
    """Build 8-pixel left reference (4 left + 4 extension)."""
    lt = list(left[:4])
    if below_left:
        lt += list(below_left[:4])
    else:
        lt += [lt[3]] * 4
    return lt


async def settle(dut):
    """Wait for combinational logic to settle."""
    await Timer(1, unit='ns')


@cocotb.test()
async def test_dc_both_neighbors(dut):
    """DC prediction with both above and left neighbors."""
    above = [100, 100, 100, 100]
    left = [200, 200, 200, 200]
    al = 150

    drive_and_read(dut, DC_PRED, al, build_above_8(above), build_left_8(left),
                   True, True)
    await settle(dut)

    expected = (400 + 800 + 4) >> 3  # = 150
    result = unpack_16(int(dut.pred_packed.value))
    for i in range(16):
        assert result[i] == expected, \
            f"DC both: pixel {i} = {result[i]}, expected {expected}"
    dut._log.info("test_dc_both_neighbors PASSED")


@cocotb.test()
async def test_dc_above_only(dut):
    """DC prediction with only above neighbors."""
    above = [80, 80, 80, 80]
    left = [0, 0, 0, 0]  # ignored
    al = 80

    drive_and_read(dut, DC_PRED, al, build_above_8(above), build_left_8(left),
                   True, False)
    await settle(dut)

    expected = (320 + 2) >> 2  # = 80
    result = unpack_16(int(dut.pred_packed.value))
    for i in range(16):
        assert result[i] == expected, \
            f"DC above: pixel {i} = {result[i]}, expected {expected}"
    dut._log.info("test_dc_above_only PASSED")


@cocotb.test()
async def test_dc_no_neighbors(dut):
    """DC prediction with no neighbors -> 128."""
    drive_and_read(dut, DC_PRED, 128, [128]*8, [128]*8, False, False)
    await settle(dut)

    result = unpack_16(int(dut.pred_packed.value))
    for i in range(16):
        assert result[i] == 128, f"DC none: pixel {i} = {result[i]}"
    dut._log.info("test_dc_no_neighbors PASSED")


@cocotb.test()
async def test_v_pred(dut):
    """V_PRED: copy above row into every row."""
    above = [100, 120, 140, 160]
    drive_and_read(dut, V_PRED, 90, build_above_8(above), [0]*8, True, True)
    await settle(dut)

    result = unpack_16(int(dut.pred_packed.value))
    for r in range(4):
        for c in range(4):
            assert result[r*4+c] == above[c], \
                f"V_PRED [{r}][{c}] = {result[r*4+c]}, expected {above[c]}"
    dut._log.info("test_v_pred PASSED")


@cocotb.test()
async def test_h_pred(dut):
    """H_PRED: copy left column into every column."""
    left = [50, 60, 70, 80]
    drive_and_read(dut, H_PRED, 65, [0]*8, build_left_8(left), True, True)
    await settle(dut)

    result = unpack_16(int(dut.pred_packed.value))
    for r in range(4):
        for c in range(4):
            assert result[r*4+c] == left[r], \
                f"H_PRED [{r}][{c}] = {result[r*4+c]}, expected {left[r]}"
    dut._log.info("test_h_pred PASSED")


@cocotb.test()
async def test_d45_pred(dut):
    """D45_PRED: diagonal prediction with dx=64 (no interpolation)."""
    above = [10, 20, 30, 40]
    above_right = [50, 60, 70, 80]
    al = 0

    drive_and_read(dut, D45_PRED, al, build_above_8(above, above_right),
                   build_left_8([0]*4), True, True)
    await settle(dut)

    golden = predict_block(D45_PRED, above, [0]*4, above_left=al,
                           has_above_right=True, above_right=above_right)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D45 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d45_pred PASSED")


@cocotb.test()
async def test_d135_pred(dut):
    """D135_PRED: reverse diagonal with dx=dy=64."""
    above = [10, 20, 30, 40]
    left = [50, 60, 70, 80]
    al = 5

    drive_and_read(dut, D135_PRED, al, build_above_8(above),
                   build_left_8(left), True, True)
    await settle(dut)

    golden = predict_block(D135_PRED, above, left, above_left=al)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D135 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d135_pred PASSED")


@cocotb.test()
async def test_d67_pred(dut):
    """D67_PRED: steep vertical with dx=27 (has interpolation)."""
    above = [0, 32, 64, 96]
    al = 0

    drive_and_read(dut, D67_PRED, al, build_above_8(above),
                   build_left_8([0]*4), True, True)
    await settle(dut)

    golden = predict_block(D67_PRED, above, [0]*4, above_left=al)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D67 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d67_pred PASSED")


@cocotb.test()
async def test_d203_pred(dut):
    """D203_PRED: near-horizontal using left with dy=27."""
    left = [0, 32, 64, 96]
    al = 0

    drive_and_read(dut, D203_PRED, al, build_above_8([0]*4),
                   build_left_8(left), True, True)
    await settle(dut)

    golden = predict_block(D203_PRED, [0]*4, left, above_left=al)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D203 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d203_pred PASSED")


@cocotb.test()
async def test_d113_pred(dut):
    """D113_PRED: zone 2, near-vertical tilted left."""
    above = [100, 120, 140, 160]
    left = [80, 90, 100, 110]
    al = 95

    drive_and_read(dut, D113_PRED, al, build_above_8(above),
                   build_left_8(left), True, True)
    await settle(dut)

    golden = predict_block(D113_PRED, above, left, above_left=al)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D113 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d113_pred PASSED")


@cocotb.test()
async def test_d157_pred(dut):
    """D157_PRED: zone 2, near-horizontal tilted up."""
    above = [100, 120, 140, 160]
    left = [80, 90, 100, 110]
    al = 95

    drive_and_read(dut, D157_PRED, al, build_above_8(above),
                   build_left_8(left), True, True)
    await settle(dut)

    golden = predict_block(D157_PRED, above, left, above_left=al)
    expected = pred_to_flat(golden)
    result = unpack_16(int(dut.pred_packed.value))

    for i in range(16):
        assert result[i] == expected[i], \
            f"D157 pixel {i}: RTL={result[i]}, golden={expected[i]}"
    dut._log.info("test_d157_pred PASSED")


@cocotb.test()
async def test_flat_all_modes(dut):
    """All modes with flat (128) refs should produce 128."""
    for mode in range(9):
        drive_and_read(dut, mode, 128, [128]*8, [128]*8, True, True)
        await settle(dut)

        result = unpack_16(int(dut.pred_packed.value))
        for i in range(16):
            assert result[i] == 128, \
                f"Mode {mode} flat: pixel {i} = {result[i]}"
    dut._log.info("test_flat_all_modes PASSED")


@cocotb.test()
async def test_random_500(dut):
    """500 random inputs, all 9 modes, compare vs golden model."""
    random.seed(42)
    mismatches = 0

    for trial in range(500):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        above_right = [random.randint(0, 255) for _ in range(4)]
        below_left = [random.randint(0, 255) for _ in range(4)]
        mode = random.randint(0, 8)

        above_8 = build_above_8(above, above_right)
        left_8 = build_left_8(left, below_left)

        drive_and_read(dut, mode, al, above_8, left_8, True, True)
        await settle(dut)

        golden = predict_block(
            mode, above, left, above_left=al,
            has_above_right=True, has_below_left=True,
            above_right=above_right, below_left=below_left
        )
        expected = pred_to_flat(golden)
        result = unpack_16(int(dut.pred_packed.value))

        for i in range(16):
            if result[i] != expected[i]:
                mismatches += 1
                if mismatches <= 5:
                    r, c = i // 4, i % 4
                    dut._log.error(
                        f"Trial {trial} mode {MODE_NAMES.get(mode, mode)} "
                        f"[{r}][{c}]: RTL={result[i]}, golden={expected[i]}")

    assert mismatches == 0, f"{mismatches} pixel mismatches in 500 random trials"
    dut._log.info("test_random_500 PASSED - all 500 trials match golden model")


@cocotb.test()
async def test_random_neighbor_avail(dut):
    """100 random inputs with varying has_above/has_left."""
    random.seed(99)
    mismatches = 0

    for trial in range(100):
        above = [random.randint(0, 255) for _ in range(4)]
        left = [random.randint(0, 255) for _ in range(4)]
        al = random.randint(0, 255)
        mode = random.randint(0, 8)
        ha = random.choice([True, False])
        hl = random.choice([True, False])

        above_8 = build_above_8(above)
        left_8 = build_left_8(left)

        drive_and_read(dut, mode, al, above_8, left_8, ha, hl)
        await settle(dut)

        golden = predict_block(
            mode,
            above if ha else None,
            left if hl else None,
            above_left=al,
            has_above=ha, has_left=hl
        )
        expected = pred_to_flat(golden)
        result = unpack_16(int(dut.pred_packed.value))

        for i in range(16):
            if result[i] != expected[i]:
                mismatches += 1
                if mismatches <= 5:
                    dut._log.error(
                        f"Trial {trial} mode={mode} ha={ha} hl={hl} "
                        f"pixel {i}: RTL={result[i]}, golden={expected[i]}")

    assert mismatches == 0, f"{mismatches} mismatches in neighbor availability test"
    dut._log.info("test_random_neighbor_avail PASSED")
