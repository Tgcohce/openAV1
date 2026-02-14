"""
compare.py — Bit-exact comparison utility for OpenAV1.

Compares the output of the Python golden model against logged RTL simulation
results.  Can be used standalone or imported by other scripts.

Usage:
    python tools/compare.py golden_output.txt rtl_output.txt

File format (each file):
    Each 4x4 block is 4 lines of 4 space-separated signed integers,
    followed by a blank line.  Multiple blocks can appear in sequence.

Example:
    128 0 0 0
    0 0 0 0
    0 0 0 0
    0 0 0 0

    -8 -346 2216 1367
    -968 358 823 -1570
    24 -89 904 -248
    1750 -659 1541 409
"""

import sys
import os

# Allow importing the golden model
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from golden.dct4x4 import forward_dct4x4


def parse_blocks(text: str) -> list[list[list[int]]]:
    """Parse a text file containing 4x4 blocks into a list of blocks."""
    blocks = []
    current_block = []

    for line in text.strip().split("\n"):
        line = line.strip()
        if not line:
            if current_block:
                if len(current_block) == 4:
                    blocks.append(current_block)
                else:
                    print(f"WARNING: Skipping incomplete block with "
                          f"{len(current_block)} rows")
                current_block = []
            continue

        values = [int(x) for x in line.split()]
        if len(values) != 4:
            print(f"WARNING: Skipping line with {len(values)} values: {line}")
            continue
        current_block.append(values)

    # Don't forget the last block if file doesn't end with blank line
    if current_block and len(current_block) == 4:
        blocks.append(current_block)

    return blocks


def compare_blocks(expected: list[list[int]],
                   actual: list[list[int]],
                   block_idx: int = 0) -> list[str]:
    """Compare two 4x4 blocks. Returns list of mismatch descriptions."""
    mismatches = []
    for r in range(4):
        for c in range(4):
            if expected[r][c] != actual[r][c]:
                mismatches.append(
                    f"Block {block_idx}, [{r}][{c}]: "
                    f"expected {expected[r][c]}, got {actual[r][c]} "
                    f"(diff = {actual[r][c] - expected[r][c]})"
                )
    return mismatches


def compare_files(golden_path: str, rtl_path: str) -> bool:
    """Compare two files of 4x4 blocks. Returns True if all match."""
    with open(golden_path, "r") as f:
        golden_blocks = parse_blocks(f.read())
    with open(rtl_path, "r") as f:
        rtl_blocks = parse_blocks(f.read())

    if len(golden_blocks) != len(rtl_blocks):
        print(f"ERROR: Block count mismatch: "
              f"golden has {len(golden_blocks)}, RTL has {len(rtl_blocks)}")
        return False

    total_mismatches = 0
    for i in range(len(golden_blocks)):
        mismatches = compare_blocks(golden_blocks[i], rtl_blocks[i], i)
        if mismatches:
            for m in mismatches:
                print(f"  MISMATCH: {m}")
            total_mismatches += len(mismatches)

    total_coefficients = len(golden_blocks) * 16
    print(f"\nCompared {len(golden_blocks)} blocks "
          f"({total_coefficients} coefficients)")

    if total_mismatches == 0:
        print("RESULT: ALL MATCH (bit-exact)")
        return True
    else:
        print(f"RESULT: {total_mismatches} MISMATCHES found")
        return False


def generate_golden_output(input_path: str, output_path: str):
    """Run input blocks through the golden model and write output."""
    with open(input_path, "r") as f:
        input_blocks = parse_blocks(f.read())

    with open(output_path, "w") as f:
        for block in input_blocks:
            result = forward_dct4x4(block)
            for row in result:
                f.write(" ".join(str(v) for v in row) + "\n")
            f.write("\n")

    print(f"Generated golden output for {len(input_blocks)} blocks → {output_path}")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        golden_path, rtl_path = sys.argv[1], sys.argv[2]
        success = compare_files(golden_path, rtl_path)
        sys.exit(0 if success else 1)
    elif len(sys.argv) == 4 and sys.argv[1] == "--generate":
        generate_golden_output(sys.argv[2], sys.argv[3])
    else:
        print("Usage:")
        print("  python tools/compare.py <golden_output> <rtl_output>")
        print("  python tools/compare.py --generate <input_blocks> <output_file>")
        sys.exit(1)
