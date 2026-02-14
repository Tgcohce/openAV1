#!/usr/bin/env python3
"""
Parse AV1 default CDF tables from libaom token_cdfs.h and spec tables.
Converts from AOM_ICDF format (32768 - cdf) to regular CDF format.

AOM_CDF2(a)   -> stored values are cumulative probs: [a, 32768]
AOM_CDF3(a,b) -> [a, b, 32768]
AOM_CDF4(a,b,c) -> [a, b, c, 32768]
etc.

These ARE already cumulative probabilities in Q15 format.
The AOM_ICDF format in the spec doc stores 32768-prob, but the
AOM_CDFn macros in the C source store the actual cumulative prob directly.
"""

import re
import sys
import os

def parse_aom_cdf_values(text, macro_pattern):
    """Extract all AOM_CDFn(...) values from text."""
    results = []
    for m in re.finditer(macro_pattern, text):
        nums = [int(x.strip()) for x in m.group(1).split(',')]
        results.append(nums)
    return results


def parse_token_cdfs(filepath):
    """Parse token_cdfs.h and extract all CDF arrays."""
    with open(filepath, 'r') as f:
        content = f.read()

    tables = {}

    # --- DC Sign CDF ---
    # av1_default_dc_sign_cdfs[TOKEN_CDF_Q_CTXS=4][PLANE_TYPES=2][DC_SIGN_CONTEXTS=3][CDF_SIZE(2)]
    # Values are AOM_CDF2(128 * N) = 128*N
    dc_sign_match = re.search(
        r'av1_default_dc_sign_cdfs.*?=\s*\{(.*?)\};',
        content, re.DOTALL
    )
    if dc_sign_match:
        vals = re.findall(r'AOM_CDF2\(\s*128\s*\*\s*(\d+)\s*\)', dc_sign_match.group(1))
        dc_vals = [128 * int(v) for v in vals]
        # Shape: [4][2][3] -> 4 q_ctxs, 2 plane_types, 3 dc_sign_ctxs
        dc_sign = []
        idx = 0
        for q in range(4):
            q_list = []
            for p in range(2):
                p_list = []
                for c in range(3):
                    p_list.append(dc_vals[idx])
                    idx += 1
                q_list.append(p_list)
            dc_sign.append(q_list)
        tables['dc_sign'] = dc_sign

    # --- TXB Skip CDF ---
    # [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][TXB_SKIP_CONTEXTS=13][CDF_SIZE(2)]
    txb_skip_match = re.search(
        r'av1_default_txb_skip_cdfs.*?=\s*\{(.*?)\};\s*\nstatic',
        content, re.DOTALL
    )
    if txb_skip_match:
        vals = re.findall(r'AOM_CDF2\(\s*(\d+)\s*\)', txb_skip_match.group(1))
        vals = [int(v) for v in vals]
        # Shape: [4][5][13]
        txb_skip = []
        idx = 0
        for q in range(4):
            q_list = []
            for t in range(5):
                t_list = []
                for c in range(13):
                    t_list.append(vals[idx])
                    idx += 1
                q_list.append(t_list)
            txb_skip.append(q_list)
        tables['txb_skip'] = txb_skip

    # --- EOB Extra CDF ---
    # [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][EOB_COEF_CONTEXTS=9][CDF_SIZE(2)]
    eob_extra_match = re.search(
        r'av1_default_eob_extra_cdfs.*?=\s*\{(.*?)\};\s*\nstatic',
        content, re.DOTALL
    )
    if eob_extra_match:
        vals = re.findall(r'AOM_CDF2\(\s*(\d+)\s*\)', eob_extra_match.group(1))
        vals = [int(v) for v in vals]
        # Shape: [4][5][2][9]
        eob_extra = []
        idx = 0
        for q in range(4):
            q_list = []
            for t in range(5):
                t_list = []
                for p in range(2):
                    p_list = []
                    for c in range(9):
                        p_list.append(vals[idx])
                        idx += 1
                    t_list.append(p_list)
                q_list.append(t_list)
            eob_extra.append(q_list)
        tables['eob_extra'] = eob_extra

    # --- EOB Multi CDFs ---
    for nbits, name, cdf_n in [
        (16, 'eob_multi16', 5),
        (32, 'eob_multi32', 6),
        (64, 'eob_multi64', 7),
        (128, 'eob_multi128', 8),
        (256, 'eob_multi256', 9),
        (512, 'eob_multi512', 10),
        (1024, 'eob_multi1024', 11),
    ]:
        pattern = rf'av1_default_eob_multi{nbits}_cdfs.*?=\s*\{{(.*?)\}};\s*\nstatic'
        match = re.search(pattern, content, re.DOTALL)
        if match:
            macro = rf'AOM_CDF{cdf_n}\(([\d\s,]+)\)'
            raw = re.findall(macro, match.group(1))
            parsed = []
            for r in raw:
                nums = [int(x.strip()) for x in r.split(',')]
                parsed.append(nums)
            # Shape: [4][2][2] -> 4 q_ctxs, 2 plane_types, 2 eob_multi_ctxs
            eob_table = []
            idx = 0
            for q in range(4):
                q_list = []
                for p in range(2):
                    p_list = []
                    for c in range(2):
                        p_list.append(parsed[idx])
                        idx += 1
                    q_list.append(p_list)
                eob_table.append(q_list)
            tables[name] = eob_table

    # --- Coeff LPS (BR) CDF ---
    # [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][LEVEL_CONTEXTS=21][CDF_SIZE(BR_CDF_SIZE=4)]
    coeff_lps_match = re.search(
        r'av1_default_coeff_lps_multi_cdfs.*?=\s*\{(.*?)\};\s*\nstatic',
        content, re.DOTALL
    )
    if coeff_lps_match:
        raw = re.findall(r'AOM_CDF4\(([\d\s,]+)\)', coeff_lps_match.group(1))
        parsed = []
        for r in raw:
            nums = [int(x.strip()) for x in r.split(',')]
            parsed.append(nums)
        # Shape: [4][5][2][21]
        coeff_br = []
        idx = 0
        for q in range(4):
            q_list = []
            for t in range(5):
                t_list = []
                for p in range(2):
                    p_list = []
                    for c in range(21):
                        p_list.append(parsed[idx])
                        idx += 1
                    t_list.append(p_list)
                q_list.append(t_list)
            coeff_br.append(q_list)
        tables['coeff_br'] = coeff_br

    # --- Coeff Base CDF ---
    # [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][SIG_COEF_CONTEXTS=42][CDF_SIZE(4)]
    coeff_base_match = re.search(
        r'av1_default_coeff_base_multi_cdfs.*?=\s*\{(.*?)\};\s*\nstatic',
        content, re.DOTALL
    )
    if coeff_base_match:
        raw = re.findall(r'AOM_CDF4\(([\d\s,]+)\)', coeff_base_match.group(1))
        parsed = []
        for r in raw:
            nums = [int(x.strip()) for x in r.split(',')]
            parsed.append(nums)
        # Shape: [4][5][2][42]
        coeff_base = []
        idx = 0
        for q in range(4):
            q_list = []
            for t in range(5):
                t_list = []
                for p in range(2):
                    p_list = []
                    for c in range(42):
                        p_list.append(parsed[idx])
                        idx += 1
                    t_list.append(p_list)
                q_list.append(t_list)
            coeff_base.append(q_list)
        tables['coeff_base'] = coeff_base

    # --- Coeff Base EOB CDF ---
    # [TOKEN_CDF_Q_CTXS=4][TX_SIZES=5][PLANE_TYPES=2][SIG_COEF_CONTEXTS_EOB=4][CDF_SIZE(3)]
    coeff_base_eob_match = re.search(
        r'av1_default_coeff_base_eob_multi_cdfs.*?=\s*\{(.*?)\};\s*$',
        content, re.DOTALL | re.MULTILINE
    )
    if coeff_base_eob_match:
        raw = re.findall(r'AOM_CDF3\(([\d\s,]+)\)', coeff_base_eob_match.group(1))
        parsed = []
        for r in raw:
            nums = [int(x.strip()) for x in r.split(',')]
            parsed.append(nums)
        # Shape: [4][5][2][4]
        coeff_base_eob = []
        idx = 0
        for q in range(4):
            q_list = []
            for t in range(5):
                t_list = []
                for p in range(2):
                    p_list = []
                    for c in range(4):
                        p_list.append(parsed[idx])
                        idx += 1
                    t_list.append(p_list)
                q_list.append(t_list)
            coeff_base_eob.append(q_list)
        tables['coeff_base_eob'] = coeff_base_eob

    return tables


if __name__ == '__main__':
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    filepath = os.path.join(project_dir, 'token_cdfs_raw.h')
    tables = parse_token_cdfs(filepath)

    for name, data in tables.items():
        if isinstance(data[0], list) and isinstance(data[0][0], list):
            # Multi-dimensional
            total = 1
            shape = []
            d = data
            while isinstance(d, list):
                shape.append(len(d))
                d = d[0]
            print(f"{name}: shape={shape}")
        else:
            print(f"{name}: {data}")

    print(f"\nParsed {len(tables)} tables successfully.")

    # Verify dc_sign
    if 'dc_sign' in tables:
        print("\nDC Sign CDF (all q_ctxs identical):")
        for q in range(4):
            for p in range(2):
                print(f"  q={q} plane={p}: {tables['dc_sign'][q][p]}")

    # Print txb_skip sample
    if 'txb_skip' in tables:
        print(f"\nTXB Skip sample [0][0]: {tables['txb_skip'][0][0]}")

    # Print coeff_base_eob sample
    if 'coeff_base_eob' in tables:
        print(f"\nCoeff Base EOB sample [0][0][0]: {tables['coeff_base_eob'][0][0][0]}")
        print(f"Coeff Base EOB sample [0][0][1]: {tables['coeff_base_eob'][0][0][1]}")
