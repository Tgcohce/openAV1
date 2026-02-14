// ============================================================================
// dct4x4.sv — 4x4 2D Forward DCT (Pipelined)
// ============================================================================
//
// This module computes the 2D forward 4x4 DCT for AV1 video encoding.
// It is the top-level module for Phase 1 of OpenAV1.
//
// Architecture:
//
//   pixel_in ──► [4× Row 1D DCTs] ──► [Round/Shift] ──► REG
//                                                         │
//                                          (stage1_data)  │
//                                                         ▼
//                   coeff_out ◄── REG ◄── [Round/Shift] ◄── [4× Col 1D DCTs]
//
// Pipeline:
//   - Stage 1: Four parallel 1D DCTs process the four rows simultaneously.
//              Results are rounded (shift right by 1) and registered.
//   - Stage 2: Four parallel 1D DCTs process the four columns of the
//              Stage 1 output simultaneously. Results are rounded (shift
//              right by 8) and registered as the final output.
//
// Timing:
//   - Latency:    2 clock cycles (valid_in → valid_out)
//   - Throughput: 1 block per clock cycle (after pipeline fills)
//
// Interface:
//   - pixel_in:  Flat array of 16 signed 16-bit values [row*4 + col]
//   - coeff_out: Flat array of 16 signed 24-bit DCT coefficients [row*4 + col]
//   - valid_in/valid_out: Handshake signals (active high)
//   - rst_n: Synchronous active-low reset
//
// ============================================================================

module dct4x4 #(
    parameter int COEFF_WIDTH = 24   // Output coefficient bit-width (signed)
) (
    input  logic        clk,
    input  logic        rst_n,          // Active-low synchronous reset

    // Input: 4x4 block of signed 16-bit pixel residuals
    // Flat indexing: pixel_in[row*4 + col], row-major order
    input  logic        valid_in,
    input  logic signed [15:0] pixel_in [0:15],

    // Output: 4x4 block of signed DCT coefficients (packed bus)
    // Element i occupies bits [i*COEFF_WIDTH +: COEFF_WIDTH], row-major order
    // Packed bus avoids Icarus Verilog limitation with unpacked array output ports
    output logic        valid_out,
    output logic [16*COEFF_WIDTH-1:0] coeff_out
);

    // -----------------------------------------------------------------------
    // Bit-width parameters
    // -----------------------------------------------------------------------
    // These are derived from the bit-width analysis (see docs/phase1_transform.md).
    //
    // Row 1D DCT:  16-bit in → 25-bit out  (IN_W + 9)
    // Round/shift: 25-bit → 24-bit intermediate (shift by 1)
    // Col 1D DCT:  24-bit in → 33-bit out  (IN_W + 9)
    // Round/shift: 33-bit → 24-bit final   (shift by 8)
    // -----------------------------------------------------------------------
    localparam int PIXEL_WIDTH    = 16;
    localparam int ROW_DCT_OUT_W  = PIXEL_WIDTH + 9;   // 25 bits
    localparam int STAGE1_WIDTH   = COEFF_WIDTH;        // 24 bits (post row-shift)
    localparam int COL_DCT_OUT_W  = STAGE1_WIDTH + 9;   // 33 bits
    localparam int SHIFT_ROW      = 1;                   // Rounding shift after rows
    localparam int SHIFT_COL      = 8;                   // Rounding shift after columns

    // -----------------------------------------------------------------------
    // Wires: Row DCT outputs (combinational, before rounding)
    // -----------------------------------------------------------------------
    logic signed [ROW_DCT_OUT_W-1:0] row_dct_out [0:15];  // 4 rows × 4 coefficients

    // -----------------------------------------------------------------------
    // Wires: Rounded row results (combinational, feeds into stage 1 registers)
    // -----------------------------------------------------------------------
    logic signed [STAGE1_WIDTH-1:0] row_rounded [0:15];

    // -----------------------------------------------------------------------
    // Stage 1 pipeline registers: Hold row-transformed, rounded data
    // -----------------------------------------------------------------------
    logic signed [STAGE1_WIDTH-1:0] stage1_data_reg [0:15];
    logic                           stage1_valid_reg;

    // -----------------------------------------------------------------------
    // Wires: Column DCT outputs (combinational, before rounding)
    // -----------------------------------------------------------------------
    logic signed [COL_DCT_OUT_W-1:0] col_dct_out [0:15];  // 4 cols × 4 coefficients

    // -----------------------------------------------------------------------
    // Wires: Rounded column results (combinational, feeds into output registers)
    // -----------------------------------------------------------------------
    logic signed [COEFF_WIDTH-1:0] col_rounded [0:15];

    // ======================================================================
    // Row DCT instances (Stage 1 combinational logic)
    // ======================================================================
    // Four parallel 1D DCTs, one per row.  Each takes 4 pixels from one row
    // and produces 4 un-normalized DCT coefficients.
    // ======================================================================
    genvar row;
    generate
        for (row = 0; row < 4; row++) begin : gen_row_dct
            dct4_1d #(
                .IN_W  (PIXEL_WIDTH),
                .OUT_W (ROW_DCT_OUT_W)
            ) u_row_dct (
                .x0 (pixel_in[row*4 + 0]),
                .x1 (pixel_in[row*4 + 1]),
                .x2 (pixel_in[row*4 + 2]),
                .x3 (pixel_in[row*4 + 3]),
                .y0 (row_dct_out[row*4 + 0]),
                .y1 (row_dct_out[row*4 + 1]),
                .y2 (row_dct_out[row*4 + 2]),
                .y3 (row_dct_out[row*4 + 3])
            );
        end
    endgenerate

    // ======================================================================
    // Row rounding (combinational)
    // ======================================================================
    // Apply round_shift(value, SHIFT_ROW) = (value + 1) >>> 1
    // This normalizes the row DCT output before passing to column stage.
    //
    // IMPORTANT: We wrap the sum in $signed() to ensure the >>> operator
    // performs arithmetic (sign-extending) right shift. Without $signed(),
    // mixing signed signals with unsigned size casts would make >>> behave
    // as logical right shift, corrupting negative values.
    // ======================================================================
    localparam signed [ROW_DCT_OUT_W-1:0] ROW_ROUND_BIAS = 1 << (SHIFT_ROW - 1);
    localparam signed [COL_DCT_OUT_W-1:0] COL_ROUND_BIAS = 1 << (SHIFT_COL - 1);

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            row_rounded[i] = (row_dct_out[i] + ROW_ROUND_BIAS) >>> SHIFT_ROW;
        end
    end

    // ======================================================================
    // Stage 1 pipeline registers
    // ======================================================================
    // On each rising clock edge, capture the rounded row transform results.
    // These registers form the boundary between pipeline Stage 1 and Stage 2.
    // ======================================================================
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            stage1_valid_reg <= 1'b0;
            for (int i = 0; i < 16; i++) begin
                stage1_data_reg[i] <= '0;
            end
        end else begin
            stage1_valid_reg <= valid_in;
            if (valid_in) begin
                for (int i = 0; i < 16; i++) begin
                    stage1_data_reg[i] <= row_rounded[i];
                end
            end
        end
    end

    // ======================================================================
    // Column DCT instances (Stage 2 combinational logic)
    // ======================================================================
    // Four parallel 1D DCTs, one per column.  Each takes 4 values from one
    // column of the stage 1 registers and produces 4 un-normalized coefficients.
    //
    // Note the index mapping:  column c, row r  →  flat index r*4 + c
    // So column 0 elements are at indices 0, 4, 8, 12
    //    column 1 elements are at indices 1, 5, 9, 13   etc.
    // ======================================================================
    genvar col;
    generate
        for (col = 0; col < 4; col++) begin : gen_col_dct
            dct4_1d #(
                .IN_W  (STAGE1_WIDTH),
                .OUT_W (COL_DCT_OUT_W)
            ) u_col_dct (
                .x0 (stage1_data_reg[0*4 + col]),   // Row 0, this column
                .x1 (stage1_data_reg[1*4 + col]),   // Row 1, this column
                .x2 (stage1_data_reg[2*4 + col]),   // Row 2, this column
                .x3 (stage1_data_reg[3*4 + col]),   // Row 3, this column
                .y0 (col_dct_out[0*4 + col]),       // Output row 0, this column
                .y1 (col_dct_out[1*4 + col]),       // Output row 1, this column
                .y2 (col_dct_out[2*4 + col]),       // Output row 2, this column
                .y3 (col_dct_out[3*4 + col])        // Output row 3, this column
            );
        end
    endgenerate

    // ======================================================================
    // Column rounding (combinational)
    // ======================================================================
    // Apply round_shift(value, SHIFT_COL) = (value + 128) >>> 8
    // This is the final normalization that produces the output coefficients.
    // ======================================================================
    always_comb begin
        for (int i = 0; i < 16; i++) begin
            col_rounded[i] = (col_dct_out[i] + COL_ROUND_BIAS) >>> SHIFT_COL;
        end
    end

    // ======================================================================
    // Output pipeline registers (Stage 2 output)
    // ======================================================================
    // On each rising clock edge, capture the rounded column transform results.
    // Internal unpacked array is packed into the output bus via generate assigns.
    // ======================================================================
    logic signed [COEFF_WIDTH-1:0] coeff_out_reg [0:15];

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++) begin
                coeff_out_reg[i] <= '0;
            end
        end else begin
            valid_out <= stage1_valid_reg;
            if (stage1_valid_reg) begin
                for (int i = 0; i < 16; i++) begin
                    coeff_out_reg[i] <= col_rounded[i];
                end
            end
        end
    end

    // Pack the internal unpacked array into the output packed bus
    genvar gi;
    generate
        for (gi = 0; gi < 16; gi++) begin : gen_pack_out
            assign coeff_out[gi*COEFF_WIDTH +: COEFF_WIDTH] = coeff_out_reg[gi];
        end
    endgenerate

endmodule
