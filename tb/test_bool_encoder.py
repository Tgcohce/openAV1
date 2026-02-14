"""
Cocotb testbench for the bool_encoder module.

Drives symbols through the RTL encoder, captures byte output during flush,
and compares bit-exactly against the Python golden model.

Test list:
    test_reset          — Verify reset clears state
    test_empty_flush    — Flush with no symbols → [0x00, 0x00]
    test_single_bit     — Single bit encode/decode for each bit×prob combo
    test_known_seq      — Known sequences verified by golden model
    test_varying_prob   — Symbols with different probabilities
    test_random_short   — 100 random sequences (1–50 symbols)
    test_random_long    — 10 random sequences (200–500 symbols)
    test_back_to_back   — Two blocks encoded back-to-back after flush
    test_extreme_prob   — Extreme probability values (1, 255)
    test_literal         — Multi-bit literal encode via bool sequence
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


async def reset_dut(dut, cycles=5):
    """Assert reset, clear inputs, release."""
    dut.rst_n.value = 0
    dut.sym_valid.value = 0
    dut.sym_bit.value = 0
    dut.sym_prob.value = 0
    dut.flush.value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def encode_and_flush(dut, symbols):
    """Drive symbols into the encoder, flush, and return captured bytes.

    Args:
        symbols: list of (bit, prob) tuples

    Returns:
        bytes: captured output byte sequence
    """
    # Drive symbols (1 per cycle)
    for bit, prob in symbols:
        dut.sym_valid.value = 1
        dut.sym_bit.value = bit
        dut.sym_prob.value = prob
        await RisingEdge(dut.clk)
    dut.sym_valid.value = 0

    # Assert flush for one cycle
    dut.flush.value = 1
    await RisingEdge(dut.clk)
    dut.flush.value = 0

    # Capture byte output and wait for flush_done
    captured = bytearray()
    for _ in range(2000):  # timeout
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")  # let NBA propagate
        if dut.byte_valid.value == 1:
            captured.append(int(dut.byte_out.value))
        if dut.flush_done.value == 1:
            break
    else:
        raise TimeoutError("flush_done not asserted within 2000 cycles")

    return bytes(captured)


def golden_encode(symbols):
    """Encode symbols using golden model, return bytes."""
    enc = BoolEncoder()
    for bit, prob in symbols:
        enc.encode_bool(bit, prob)
    return enc.finalize()


def golden_roundtrip(symbols, data):
    """Decode data using golden decoder, verify roundtrip."""
    dec = BoolDecoder(data)
    decoded = []
    for _, prob in symbols:
        decoded.append(dec.decode_bool(prob))
    expected_bits = [b for b, _ in symbols]
    assert decoded == expected_bits, (
        f"Decoder roundtrip failed:\n"
        f"  expected: {expected_bits[:20]}{'...' if len(expected_bits) > 20 else ''}\n"
        f"  decoded:  {decoded[:20]}{'...' if len(decoded) > 20 else ''}"
    )


# ===========================================================================
# Tests
# ===========================================================================

@cocotb.test()
async def test_reset(dut):
    """Verify that reset clears all outputs."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())

    dut.rst_n.value = 0
    dut.sym_valid.value = 0
    dut.flush.value = 0
    await ClockCycles(dut.clk, 5)
    await Timer(1, unit="ns")

    assert dut.flush_done.value == 0, "flush_done should be 0 during reset"
    assert dut.byte_valid.value == 0, "byte_valid should be 0 during reset"
    assert dut.total_bytes.value == 0, "total_bytes should be 0 during reset"

    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    dut._log.info("test_reset PASSED")


@cocotb.test()
async def test_empty_flush(dut):
    """Flush with no symbols encoded → [0x00, 0x00]."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    rtl_bytes = await encode_and_flush(dut, [])
    golden_bytes = golden_encode([])

    assert rtl_bytes == golden_bytes, (
        f"Empty flush mismatch:\n  RTL:    {rtl_bytes.hex()}\n"
        f"  Golden: {golden_bytes.hex()}"
    )
    dut._log.info(f"test_empty_flush PASSED — {rtl_bytes.hex()}")


@cocotb.test()
async def test_single_bit(dut):
    """Encode a single bit with various probabilities."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    for bit in [0, 1]:
        for prob in [1, 32, 64, 128, 192, 200, 255]:
            symbols = [(bit, prob)]
            rtl_bytes = await encode_and_flush(dut, symbols)
            golden_bytes = golden_encode(symbols)
            assert rtl_bytes == golden_bytes, (
                f"Single bit={bit} prob={prob}:\n"
                f"  RTL:    {rtl_bytes.hex()}\n"
                f"  Golden: {golden_bytes.hex()}"
            )
            golden_roundtrip(symbols, rtl_bytes)
            await ClockCycles(dut.clk, 2)

    dut._log.info("test_single_bit PASSED — all 14 combos matched")


@cocotb.test()
async def test_known_seq(dut):
    """Known sequences with uniform probability."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    sequences = [
        ([(0, 128), (1, 128)], "01_p128"),
        ([(1, 128), (0, 128), (1, 128)], "101_p128"),
        ([(0, 200)] * 4, "0000_p200"),
        ([(1, 50)] * 4, "1111_p50"),
        ([(0, 128), (1, 128)] * 3, "010101_p128"),
    ]

    for symbols, label in sequences:
        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Known seq '{label}':\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        golden_roundtrip(symbols, rtl_bytes)
        await ClockCycles(dut.clk, 2)

    dut._log.info(f"test_known_seq PASSED — all {len(sequences)} sequences matched")


@cocotb.test()
async def test_varying_prob(dut):
    """Symbols with different probabilities per symbol."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    symbol_lists = [
        [(0, 128), (1, 200), (0, 50), (1, 1), (0, 255), (1, 128)],
        [(1, 1)] * 10 + [(0, 255)] * 10,
        [(b, p) for b, p in zip(
            [0, 1, 1, 0, 1, 0, 0, 1],
            [10, 20, 50, 100, 150, 200, 240, 255]
        )],
    ]

    for i, symbols in enumerate(symbol_lists):
        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Varying prob list {i}:\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        golden_roundtrip(symbols, rtl_bytes)
        await ClockCycles(dut.clk, 2)

    dut._log.info(f"test_varying_prob PASSED — all {len(symbol_lists)} lists matched")


@cocotb.test()
async def test_random_short(dut):
    """100 random sequences, 1–50 symbols each."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(42)
    num_trials = 100

    for t in range(num_trials):
        length = random.randint(1, 50)
        symbols = [(random.randint(0, 1), random.randint(1, 255))
                    for _ in range(length)]

        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Random short trial {t} (len={length}):\n"
            f"  RTL:    {rtl_bytes[:20].hex()}{'...' if len(rtl_bytes) > 20 else ''}\n"
            f"  Golden: {golden_bytes[:20].hex()}{'...' if len(golden_bytes) > 20 else ''}"
        )
        golden_roundtrip(symbols, rtl_bytes)

        if (t + 1) % 25 == 0:
            dut._log.info(f"  Random short: {t+1}/{num_trials} passed")

    dut._log.info(f"test_random_short PASSED — all {num_trials} trials matched")


@cocotb.test()
async def test_random_long(dut):
    """10 random sequences, 200–500 symbols each."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(777)
    num_trials = 10

    for t in range(num_trials):
        length = random.randint(200, 500)
        symbols = [(random.randint(0, 1), random.randint(1, 255))
                    for _ in range(length)]

        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Random long trial {t} (len={length}):\n"
            f"  RTL ({len(rtl_bytes)} bytes): {rtl_bytes[:20].hex()}...\n"
            f"  Golden ({len(golden_bytes)} bytes): {golden_bytes[:20].hex()}..."
        )
        golden_roundtrip(symbols, rtl_bytes)
        dut._log.info(f"  Random long {t}: {length} symbols → {len(rtl_bytes)} bytes OK")

    dut._log.info(f"test_random_long PASSED — all {num_trials} trials matched")


@cocotb.test()
async def test_back_to_back(dut):
    """Two blocks encoded back-to-back (flush resets encoder state)."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    random.seed(5555)

    for block_idx in range(5):
        length = random.randint(10, 30)
        symbols = [(random.randint(0, 1), random.randint(1, 255))
                    for _ in range(length)]

        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Back-to-back block {block_idx}:\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )
        golden_roundtrip(symbols, rtl_bytes)
        # No explicit reset between blocks — flush_done resets encoder
        await ClockCycles(dut.clk, 2)

    dut._log.info("test_back_to_back PASSED — 5 blocks matched")


@cocotb.test()
async def test_extreme_prob(dut):
    """Test extreme probability values (1 and 255)."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    for prob in [1, 255]:
        for bit in [0, 1]:
            symbols = [(bit, prob)] * 50
            rtl_bytes = await encode_and_flush(dut, symbols)
            golden_bytes = golden_encode(symbols)
            assert rtl_bytes == golden_bytes, (
                f"Extreme prob={prob} bit={bit}:\n"
                f"  RTL:    {rtl_bytes[:20].hex()}\n"
                f"  Golden: {golden_bytes[:20].hex()}"
            )
            golden_roundtrip(symbols, rtl_bytes)
            await ClockCycles(dut.clk, 2)

    dut._log.info("test_extreme_prob PASSED — all 4 combos matched")


@cocotb.test()
async def test_literal(dut):
    """Encode multi-bit literals as bool sequences with prob=128."""
    clock = Clock(dut.clk, 10, unit="ns")
    cocotb.start_soon(clock.start())
    await reset_dut(dut)

    test_values = [(0, 8), (1, 8), (127, 8), (255, 8), (1023, 10), (42, 8)]

    for val, width in test_values:
        # Build symbol list: MSB-first, prob=128
        symbols = []
        for i in range(width - 1, -1, -1):
            symbols.append(((val >> i) & 1, 128))

        rtl_bytes = await encode_and_flush(dut, symbols)
        golden_bytes = golden_encode(symbols)
        assert rtl_bytes == golden_bytes, (
            f"Literal val={val} width={width}:\n"
            f"  RTL:    {rtl_bytes.hex()}\n"
            f"  Golden: {golden_bytes.hex()}"
        )

        # Verify decode recovers the value
        dec = BoolDecoder(rtl_bytes)
        decoded_val = dec.decode_literal(width)
        assert decoded_val == val, (
            f"Literal decode: expected {val}, got {decoded_val}"
        )
        await ClockCycles(dut.clk, 2)

    dut._log.info(f"test_literal PASSED — all {len(test_values)} values matched")
