// ============================================================================
// idct4_1d.sv — 4-Point 1D Inverse DCT Butterfly (Combinational)
// ============================================================================
//
// This module computes a single 4-point inverse DCT using the transposed
// butterfly. It is purely combinational — no clock, no state. The top-level
// idct4x4 module instantiates this 8 times (4 for columns, 4 for rows).
//
// The inverse uses the transposed transform matrix T^T:
//
//   T^T = | 64   83   64   36 |
//         | 64   36  -64  -83 |
//         | 64  -36  -64   83 |
//         | 64  -83   64  -36 |
//
// Butterfly decomposition:
//
//   Even part (from y[0] and y[2]):
//       e0 = 64*y[0] + 64*y[2]
//       e1 = 64*y[0] - 64*y[2]
//
//   Odd part (from y[1] and y[3]):
//       o0 = 83*y[1] + 36*y[3]
//       o1 = 36*y[1] - 83*y[3]
//
//   Combine:
//       x[0] = e0 + o0
//       x[1] = e1 + o1
//       x[2] = e1 - o1
//       x[3] = e0 - o0
//
// Bit growth is identical to the forward butterfly: OUT_W = IN_W + 9.
//
// ============================================================================

module idct4_1d #(
    parameter int IN_W  = 24,               // Input coefficient width (signed)
    parameter int OUT_W = IN_W + 9          // Output sample width (signed)
) (
    // Four input DCT coefficients (one column or one row)
    input  logic signed [IN_W-1:0]  y0,
    input  logic signed [IN_W-1:0]  y1,
    input  logic signed [IN_W-1:0]  y2,
    input  logic signed [IN_W-1:0]  y3,

    // Four output spatial samples (before rounding/shift normalization)
    output logic signed [OUT_W-1:0] x0,
    output logic signed [OUT_W-1:0] x1,
    output logic signed [OUT_W-1:0] x2,
    output logic signed [OUT_W-1:0] x3
);

    // -----------------------------------------------------------------------
    // Internal signal widths
    // -----------------------------------------------------------------------
    // Even/odd products: IN_W + 7 bits (max constant 83 needs 7 bits)
    // Even/odd sums: IN_W + 8 bits
    // Final butterfly: IN_W + 9 bits
    localparam int EW = IN_W + 8;  // Even/odd intermediate width

    logic signed [EW-1:0] e0, e1, o0, o1;

    // -----------------------------------------------------------------------
    // Combinational logic — the entire inverse butterfly
    // -----------------------------------------------------------------------
    always_comb begin
        // ===================================================================
        // Even part: from DC (y[0]) and second AC (y[2])
        // ===================================================================
        e0 = 64 * y0 + 64 * y2;
        e1 = 64 * y0 - 64 * y2;

        // ===================================================================
        // Odd part: from first AC (y[1]) and third AC (y[3])
        // ===================================================================
        o0 = 83 * y1 + 36 * y3;
        o1 = 36 * y1 - 83 * y3;

        // ===================================================================
        // Butterfly combination: merge even and odd
        // ===================================================================
        x0 = e0 + o0;
        x1 = e1 + o1;
        x2 = e1 - o1;
        x3 = e0 - o0;
    end

endmodule
