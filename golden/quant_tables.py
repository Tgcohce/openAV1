"""
AV1 Quantization Lookup Tables
===============================

These tables map a quantization index (qindex, 0–255) to a quantizer step size.
There are separate tables for DC and AC coefficients, as the AV1 spec uses
different quantizer curves for each.

Source: AV1 Specification, Section 7.12.1 (Quantization params),
        and libaom reference implementation (av1/common/quant_common.c).

The tables cover the full qindex range 0–255. qindex=0 means lossless (quant=1
for DC, quant=1 for AC), and qindex=255 is the coarsest quantization.

Note: These are the "base" quantizer values. In full AV1, per-segment and
per-plane delta_q offsets can modify the effective qindex, but for our Phase 2
encoder we use the base table directly.
"""

# fmt: off

# DC quantizer lookup (qindex 0..255 → quant step size)
# From libaom: av1_dc_quant_QTX[] for 8-bit
DC_QUANT = [
    4,    8,    8,    9,   10,   11,   12,   12,
   13,   14,   15,   16,   17,   18,   19,   19,
   20,   21,   22,   23,   24,   25,   26,   26,
   27,   28,   29,   30,   31,   32,   32,   33,
   34,   35,   36,   37,   38,   38,   39,   40,
   41,   42,   43,   43,   44,   45,   46,   47,
   48,   48,   49,   50,   51,   52,   53,   53,
   54,   55,   56,   57,   57,   58,   59,   60,
   61,   62,   62,   63,   64,   65,   66,   66,
   67,   68,   69,   70,   70,   71,   72,   73,
   74,   74,   75,   76,   77,   78,   78,   79,
   80,   81,   81,   82,   83,   84,   85,   85,
   87,   88,   90,   92,   93,   95,   96,   98,
   99,  101,  102,  104,  105,  107,  108,  110,
  111,  113,  114,  116,  117,  118,  120,  121,
  123,  125,  127,  129,  131,  134,  136,  138,
  140,  142,  144,  146,  148,  150,  152,  154,
  156,  158,  161,  164,  166,  169,  172,  174,
  177,  180,  182,  185,  187,  190,  192,  195,
  199,  202,  205,  208,  211,  214,  217,  220,
  223,  226,  230,  233,  237,  240,  243,  247,
  250,  253,  257,  261,  265,  269,  272,  276,
  280,  284,  288,  292,  296,  300,  304,  309,
  313,  317,  322,  326,  330,  335,  340,  344,
  349,  354,  359,  364,  369,  374,  379,  384,
  389,  395,  400,  406,  411,  417,  423,  429,
  435,  441,  447,  454,  461,  467,  475,  482,
  489,  497,  505,  513,  522,  530,  539,  549,
  559,  569,  579,  590,  602,  614,  626,  640,
  654,  668,  684,  700,  717,  736,  755,  775,
  796,  819,  843,  869,  896,  925,  955,  988,
 1022, 1058, 1098, 1139, 1184, 1232, 1282, 1336,
]

# AC quantizer lookup (qindex 0..255 → quant step size)
# From libaom: av1_ac_quant_QTX[] for 8-bit
AC_QUANT = [
    4,    8,    9,   10,   11,   12,   13,   14,
   15,   16,   17,   18,   19,   20,   21,   22,
   23,   24,   25,   26,   27,   28,   29,   30,
   31,   32,   33,   34,   35,   36,   37,   38,
   39,   40,   41,   42,   43,   44,   45,   46,
   47,   48,   49,   50,   51,   52,   53,   54,
   55,   56,   57,   58,   59,   60,   61,   62,
   63,   64,   65,   66,   67,   68,   69,   70,
   71,   72,   73,   74,   75,   76,   77,   78,
   79,   80,   81,   82,   83,   84,   85,   86,
   87,   88,   89,   90,   91,   92,   93,   94,
   95,   96,   97,   98,   99,  100,  101,  102,
  104,  106,  108,  110,  112,  114,  116,  118,
  120,  122,  124,  126,  128,  130,  132,  134,
  136,  138,  140,  142,  144,  146,  148,  150,
  152,  155,  158,  161,  164,  167,  170,  173,
  176,  179,  182,  185,  188,  191,  194,  197,
  200,  203,  207,  211,  215,  219,  223,  227,
  231,  235,  239,  243,  247,  251,  255,  260,
  265,  270,  275,  280,  285,  290,  295,  300,
  305,  311,  317,  323,  329,  335,  341,  347,
  353,  359,  366,  373,  380,  387,  394,  401,
  408,  416,  424,  432,  440,  448,  456,  465,
  474,  483,  492,  501,  510,  520,  530,  540,
  550,  560,  571,  582,  593,  604,  615,  627,
  639,  651,  663,  676,  689,  702,  715,  729,
  743,  757,  771,  786,  801,  816,  832,  848,
  864,  881,  898,  915,  933,  951,  969,  988,
 1007, 1026, 1046, 1066, 1087, 1108, 1129, 1151,
 1173, 1196, 1219, 1243, 1267, 1292, 1317, 1343,
 1369, 1396, 1424, 1452, 1481, 1511, 1541, 1572,
 1604, 1636, 1669, 1703, 1738, 1773, 1809, 1847,
]

# fmt: on

# Sanity checks
assert len(DC_QUANT) == 256, f"DC_QUANT has {len(DC_QUANT)} entries, expected 256"
assert len(AC_QUANT) == 256, f"AC_QUANT has {len(AC_QUANT)} entries, expected 256"
assert DC_QUANT[0] == 4, "DC_QUANT[0] should be 4"
assert AC_QUANT[0] == 4, "AC_QUANT[0] should be 4"
assert DC_QUANT[255] == 1336, f"DC_QUANT[255] should be 1336, got {DC_QUANT[255]}"
assert AC_QUANT[255] == 1847, f"AC_QUANT[255] should be 1847, got {AC_QUANT[255]}"

if __name__ == "__main__":
    print(f"DC_QUANT: {len(DC_QUANT)} entries, range [{min(DC_QUANT)}, {max(DC_QUANT)}]")
    print(f"AC_QUANT: {len(AC_QUANT)} entries, range [{min(AC_QUANT)}, {max(AC_QUANT)}]")
    print(f"Max quant value: {max(max(DC_QUANT), max(AC_QUANT))}")
