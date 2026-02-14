// ============================================================================
// clz16.sv — 16-bit Count Leading Zeros (combinational)
// ============================================================================
//
// Pure combinational module.  Returns the number of leading zeros in a
// 16-bit unsigned input.
//
//   value_in = 0x0000  →  count_out = 16  (special case: all zeros)
//   value_in = 0x8000  →  count_out = 0
//   value_in = 0x0001  →  count_out = 15
//
// Implementation uses a divide-and-conquer approach:
//   1. Check upper 8 bits  → if zero, add 8 and look at lower 8
//   2. Check upper 4 bits  → if zero, add 4 and look at lower 4
//   3. Check upper 2 bits  → if zero, add 2 and look at lower 2
//   4. Check upper 1 bit   → if zero, add 1
//
// Synthesizes to a small LUT tree.  No registers, no clock.
//
// ============================================================================

module clz16 (
    input  wire [15:0] value_in,
    output wire [4:0]  count_out   // 0 to 16
);

    // Stage 1: check upper 8 bits
    wire       s1_zero = (value_in[15:8] == 8'd0);
    wire [7:0] s1_val  = s1_zero ? value_in[7:0] : value_in[15:8];

    // Stage 2: check upper 4 bits of remaining 8
    wire       s2_zero = (s1_val[7:4] == 4'd0);
    wire [3:0] s2_val  = s2_zero ? s1_val[3:0] : s1_val[7:4];

    // Stage 3: check upper 2 bits of remaining 4
    wire       s3_zero = (s2_val[3:2] == 2'd0);
    wire [1:0] s3_val  = s3_zero ? s2_val[1:0] : s2_val[3:2];

    // Stage 4: check upper 1 bit of remaining 2
    wire       s4_zero = (s3_val[1] == 1'b0);

    // Assemble count
    // Special case: if entire input is zero, count = 16
    // Otherwise: count = {s1_zero, s2_zero, s3_zero, s4_zero}
    assign count_out = (value_in == 16'd0) ? 5'd16
                     : {1'b0, s1_zero, s2_zero, s3_zero, s4_zero};

endmodule
