#!/usr/bin/env python3
"""
Generate the full coeff_br and coeff_base CDF tables from token_cdfs_raw.h.
Writes them to av1_coeff_cdfs.py as Python data structures.
"""

import os
import sys

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_cdfs import parse_token_cdfs


def format_nested(data, indent=0, max_per_line=None):
    """Format nested list as Python source code."""
    prefix = "    " * indent
    if not isinstance(data, list):
        return str(data)
    if not isinstance(data[0], list):
        # Leaf list of numbers
        return "[" + ", ".join(str(x) for x in data) + "]"
    # Nested list
    lines = ["["]
    for i, item in enumerate(data):
        comma = "," if i < len(data) - 1 else ","
        sub = format_nested(item, indent + 1)
        lines.append(f"{prefix}    {sub}{comma}")
    lines.append(f"{prefix}]")
    return "\n".join(lines)


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    filepath = os.path.join(project_dir, 'token_cdfs_raw.h')

    if not os.path.exists(filepath):
        print(f"ERROR: {filepath} not found. Download it first.")
        sys.exit(1)

    tables = parse_token_cdfs(filepath)

    outpath = os.path.join(script_dir, 'av1_coeff_cdfs.py')
    with open(outpath, 'w') as f:
        f.write('#!/usr/bin/env python3\n')
        f.write('"""\n')
        f.write('AV1 Default Coefficient Coding CDF Tables.\n')
        f.write('Auto-generated from libaom token_cdfs.h.\n')
        f.write('\n')
        f.write('All values are cumulative probabilities in Q15 format (0-32768).\n')
        f.write('The last symbol always has cumulative prob = 32768 (implicit).\n')
        f.write('"""\n\n')

        # Coeff BR (LPS)
        if 'coeff_br' in tables:
            f.write('# Coeff BR (Level Reduction) CDF\n')
            f.write('# Dimensions: [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][LEVEL_CONTEXTS=21][3]\n')
            f.write('# 4 symbols (0,1,2,3), 3 CDF thresholds\n')
            f.write(f'Default_Coeff_Br_Cdf = {format_nested(tables["coeff_br"])}\n\n')

        # Coeff Base
        if 'coeff_base' in tables:
            f.write('# Coeff Base CDF\n')
            f.write('# Dimensions: [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][SIG_COEF_CONTEXTS=42][3]\n')
            f.write('# 4 symbols (0=zero, 1=one, 2=two, 3=more), 3 CDF thresholds\n')
            f.write(f'Default_Coeff_Base_Cdf = {format_nested(tables["coeff_base"])}\n\n')

        # Coeff Base EOB (already in av1_default_cdfs.py but include here too for completeness)
        if 'coeff_base_eob' in tables:
            f.write('# Coeff Base EOB CDF\n')
            f.write('# Dimensions: [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][SIG_COEF_CONTEXTS_EOB=4][2]\n')
            f.write('# 3 symbols (0=zero, 1=one, 2=more), 2 CDF thresholds\n')
            f.write(f'Default_Coeff_Base_Eob_Cdf = {format_nested(tables["coeff_base_eob"])}\n\n')

    print(f"Written to {outpath}")

    # Verify
    shapes = {
        'coeff_br': (4, 5, 2, 21, 3),
        'coeff_base': (4, 5, 2, 42, 3),
        'coeff_base_eob': (4, 5, 2, 4, 2),
    }
    for name, expected_shape in shapes.items():
        if name in tables:
            data = tables[name]
            actual_shape = []
            d = data
            while isinstance(d, list):
                actual_shape.append(len(d))
                d = d[0]
            actual_shape = tuple(actual_shape)
            status = "OK" if actual_shape == expected_shape else "MISMATCH"
            print(f"  {name}: expected {expected_shape}, got {actual_shape} [{status}]")


if __name__ == '__main__':
    main()
