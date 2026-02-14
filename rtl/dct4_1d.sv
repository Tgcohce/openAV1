// ============================================================================
// dct4_1d.sv — 4-Point 1D DCT Butterfly (Combinational)
// ============================================================================
//
// This module computes a single 4-point Type-II DCT using the butterfly
// decomposition. It is purely combinational — no clock, no state. The
// top-level dct4x4 module instantiates this 8 times (4 for rows, 4 for
// columns) and handles all pipeline registers.
//
// The butterfly has two stages:
//
//   Stage 1 (add/subtract):
//       s0 = x0 + x3
//       s1 = x1 + x2
//       s2 = x1 - x2
//       s3 = x0 - x3
//
//   Stage 2 (multiply by DCT basis constants and combine):
//       y0 = 64*s0 + 64*s1    (DC)
//       y1 = 83*s3 + 36*s2    (1st AC)
//       y2 = 64*s0 - 64*s1    (2nd AC)
//       y3 = 36*s3 - 83*s2    (3rd AC)
//
// The constants 64, 83, 36 are the AV1/HEVC integer approximations of
// scaled cosine basis functions.
//
// Parameterization:
//   IN_W  — bit-width of each input sample (signed).
//   OUT_W — bit-width of each output coefficient (signed).
//           Defaults to IN_W + 9, which is the minimum to guarantee no
//           overflow. See the bit-width analysis in docs/phase1_transform.md.
//
// ============================================================================

module dct4_1d #(
    parameter int IN_W  = 16,                // Input sample width (signed)
    parameter int OUT_W = IN_W + 9           // Output coefficient width (signed)
) (
    // Four input samples (one row or one column of the 4x4 block)
    input  logic signed [IN_W-1:0]  x0,
    input  logic signed [IN_W-1:0]  x1,
    input  logic signed [IN_W-1:0]  x2,
    input  logic signed [IN_W-1:0]  x3,

    // Four output DCT coefficients (before rounding/shift normalization)
    output logic signed [OUT_W-1:0] y0,
    output logic signed [OUT_W-1:0] y1,
    output logic signed [OUT_W-1:0] y2,
    output logic signed [OUT_W-1:0] y3
);

    // -----------------------------------------------------------------------
    // Internal signal widths
    // -----------------------------------------------------------------------
    // After the add/subtract butterfly, values grow by 1 bit.
    localparam int SW = IN_W + 1;

    // Butterfly stage 1 outputs: sums and differences
    logic signed [SW-1:0] s0, s1, s2, s3;

    // -----------------------------------------------------------------------
    // Combinational logic — the entire butterfly
    // -----------------------------------------------------------------------
    always_comb begin
        // ===================================================================
        // Stage 1: Even/odd butterfly decomposition
        // ===================================================================
        // These four add/subtract operations split the input into even and
        // odd components. In hardware, each of these is a single adder.
        //
        // Bit growth: IN_W → IN_W+1 (one extra bit for the carry/borrow)
        // ===================================================================
        s0 = x0 + x3;   // Even-even: sum of outer pair
        s1 = x1 + x2;   // Even-even: sum of inner pair
        s2 = x1 - x2;   // Even-odd:  diff of inner pair
        s3 = x0 - x3;   // Even-odd:  diff of outer pair

        // ===================================================================
        // Stage 2: Multiply by DCT basis constants and combine
        // ===================================================================
        // Each output is the dot product of one basis vector with the
        // butterfly outputs. The constants come from the AV1/HEVC spec:
        //
        //   64 ≈ cos(0)·scale        (DC / Nyquist terms)
        //   83 ≈ cos(π/8)·scale      (low-frequency AC)
        //   36 ≈ cos(3π/8)·scale     (high-frequency AC)
        //
        // In hardware, these become 4 multiplier pairs + 4 adders.
        //
        // Bit growth: SW + 7 bits (max constant is 83, needs 7 bits) + 1
        //             for the final add = OUT_W = IN_W + 9 total
        //
        // We use SystemVerilog's signed arithmetic throughout. All signals
        // are declared `logic signed`, and the integer literals (64, 83, 36)
        // are 32-bit signed by default. The expression width is context-
        // determined by the OUT_W-bit signed target, so all operands are
        // sign-extended to OUT_W bits before the multiply/add operations.
        //
        // IMPORTANT: We avoid `(N)'(expr)` size casts because they produce
        // unsigned results (IEEE 1800-2017 §6.24.1), which would break
        // signed multiplication for negative butterfly outputs. Instead we
        // rely on context-determined sizing from the signed LHS.
        // ===================================================================
        y0 = 64 * s0 + 64 * s1;
        y1 = 83 * s3 + 36 * s2;
        y2 = 64 * s0 - 64 * s1;
        y3 = 36 * s3 - 83 * s2;
    end

endmodule
