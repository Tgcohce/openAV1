#!/usr/bin/env python3
"""
scripts/encode_image.py — AV1 Encode CLI

Encodes a raw grayscale image to an AV1 IVF file, or generates built-in
test patterns. The output is a valid AV1 bitstream decodable by ffmpeg/dav1d.

Usage:
    # Encode a raw gray file
    python scripts/encode_image.py --width 16 --height 16 input.raw output.ivf

    # Generate and encode a flat gray pattern
    python scripts/encode_image.py --width 16 --height 16 --pattern gray output.ivf

    # Generate a gradient pattern
    python scripts/encode_image.py --width 16 --height 16 --pattern gradient output.ivf

    # Specify quantization index (0-255, default 100)
    python scripts/encode_image.py --width 4 --height 4 -q 50 --pattern gray out.ivf

    # Decode with ffmpeg to verify
    ffmpeg -i output.ivf -f rawvideo -pix_fmt gray decoded.raw
"""

import argparse
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from golden.encode_frame import encode_ivf, encode_real_ivf


def generate_pattern(name, width, height):
    """Generate a test pattern as bytes (row-major, 8-bit grayscale).

    Patterns:
        gray:     all pixels = 128
        gradient: horizontal gradient 0..255
        checker:  8x8 checkerboard (light=192, dark=64)
    """
    if name == "gray":
        return bytes([128] * (width * height))
    elif name == "gradient":
        pixels = bytearray()
        for y in range(height):
            for x in range(width):
                val = int(255 * x / max(width - 1, 1))
                pixels.append(val)
        return bytes(pixels)
    elif name == "checker":
        pixels = bytearray()
        for y in range(height):
            for x in range(width):
                cell = ((x // 8) + (y // 8)) % 2
                pixels.append(192 if cell == 0 else 64)
        return bytes(pixels)
    else:
        raise ValueError(f"Unknown pattern: {name}")


def main():
    parser = argparse.ArgumentParser(
        description="Encode a grayscale image to AV1 IVF",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --width 16 --height 16 --pattern gray output.ivf
  %(prog)s --width 16 --height 16 input.raw output.ivf
  %(prog)s --width 64 --height 64 -q 50 --pattern gradient out.ivf
""",
    )
    parser.add_argument("input", nargs="?", help="Input raw grayscale file")
    parser.add_argument("output", help="Output IVF file")
    parser.add_argument("--width", "-W", type=int, required=True,
                        help="Frame width in pixels (multiple of 4, max 64)")
    parser.add_argument("--height", "-H", type=int, required=True,
                        help="Frame height in pixels (multiple of 4, max 64)")
    parser.add_argument("--qindex", "-q", type=int, default=100,
                        help="Quantization index 0-255 (default: 100)")
    parser.add_argument("--pattern", "-p", choices=["gray", "gradient", "checker"],
                        help="Generate a test pattern instead of reading input")

    args = parser.parse_args()

    # Validate dimensions
    if args.width < 4 or args.width > 64 or args.width % 4 != 0:
        parser.error(f"width must be 4-64 and a multiple of 4, got {args.width}")
    if args.height < 4 or args.height > 64 or args.height % 4 != 0:
        parser.error(f"height must be 4-64 and a multiple of 4, got {args.height}")
    if args.qindex < 0 or args.qindex > 255:
        parser.error(f"qindex must be 0-255, got {args.qindex}")

    if args.pattern:
        if args.input:
            parser.error("cannot specify both input file and --pattern")
        pixels = generate_pattern(args.pattern, args.width, args.height)
        print(f"Generated {args.pattern} pattern: {args.width}x{args.height}")
    elif args.input:
        expected = args.width * args.height
        with open(args.input, "rb") as f:
            pixels = f.read()
        if len(pixels) != expected:
            parser.error(
                f"Input file is {len(pixels)} bytes, expected {expected} "
                f"({args.width}x{args.height})"
            )
        print(f"Read {args.input}: {args.width}x{args.height}")
    else:
        parser.error("must specify either input file or --pattern")

    # Encode with real pixel data through the full pipeline
    encode_real_ivf(args.output, args.width, args.height, args.qindex, pixels)

    size = os.path.getsize(args.output)
    print(f"Encoded to {args.output}: {size} bytes (qindex={args.qindex})")
    print(f"Decode: ffmpeg -i {args.output} -f rawvideo -pix_fmt gray decoded.raw")


if __name__ == "__main__":
    main()
