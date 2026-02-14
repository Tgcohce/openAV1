// ============================================================================
// idct4x4.sv — 4x4 2D Inverse DCT (Pipelined)
// ============================================================================
//
// Computes the 2D inverse 4x4 DCT for the encoder's local decode loop.
// This is the counterpart to dct4x4.sv (forward DCT).
//
// Architecture — reverse order from forward:
//
//   coeff_in ──► [4× Col Inverse DCTs] ──► [Round/Shift] ──► REG
//                                                              │
//                                               (stage1_data)  │
//                                                              ▼
//                pixel_out ◄── REG ◄── [Round/Shift] ◄── [4× Row Inverse DCTs]
//
// Pipeline:
//   - Stage 1: Four parallel inverse 1D DCTs on columns, shift by 7, register.
//   - Stage 2: Four parallel inverse 1D DCTs on rows, shift by 12, register.
//
// Shift values:
//   SHIFT_INV_COL = 7   (first pass, columns)
//   SHIFT_INV_ROW = 12  (second pass, rows)
//   Total = 19, which cancels the forward DCT scale of 128^2/2^9 = 32:
//     16384 * 32 / 2^19 = 1
//
// Timing:
//   Latency:    2 clock cycles (valid_in → valid_out)
//   Throughput: 1 block per clock cycle (after pipeline fills)
//
// ============================================================================

module idct4x4 #(
    parameter int COEFF_WIDTH = 24,     // Input coefficient bit-width (signed)
    parameter int PIXEL_WIDTH = 16      // Output pixel bit-width (signed)
) (
    input  logic        clk,
    input  logic        rst_n,

    // Input: 4x4 block of signed DCT coefficients (packed bus)
    input  logic        valid_in,
    input  logic [16*COEFF_WIDTH-1:0] coeff_in,

    // Output: 4x4 block of signed pixel residuals (packed bus)
    output logic        valid_out,
    output logic [16*PIXEL_WIDTH-1:0] pixel_out
);

    // -----------------------------------------------------------------------
    // Bit-width parameters
    // -----------------------------------------------------------------------
    // Col IDCT:  24-bit in → 33-bit out  (IN_W + 9)
    // Shift 7:   33-bit → 26-bit intermediate
    // Row IDCT:  26-bit in → 35-bit out  (IN_W + 9)
    // Shift 12:  35-bit → 23-bit final (fits in 16-bit for valid data)
    // -----------------------------------------------------------------------
    localparam int COL_IDCT_OUT_W  = COEFF_WIDTH + 9;     // 33 bits
    localparam int SHIFT_INV_COL   = 7;
    localparam int STAGE1_WIDTH    = COL_IDCT_OUT_W - SHIFT_INV_COL + 1; // 27 bits (headroom)
    localparam int ROW_IDCT_OUT_W  = STAGE1_WIDTH + 9;    // 36 bits
    localparam int SHIFT_INV_ROW   = 12;

    // -----------------------------------------------------------------------
    // Unpack input coefficients
    // -----------------------------------------------------------------------
    logic signed [COEFF_WIDTH-1:0] coeff_unpacked [0:15];

    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_in
            assign coeff_unpacked[g] = coeff_in[g*COEFF_WIDTH +: COEFF_WIDTH];
        end
    endgenerate

    // -----------------------------------------------------------------------
    // Column inverse DCT outputs (combinational)
    // -----------------------------------------------------------------------
    logic signed [COL_IDCT_OUT_W-1:0] col_idct_out [0:15];

    // -----------------------------------------------------------------------
    // Rounded column results (combinational)
    // -----------------------------------------------------------------------
    logic signed [STAGE1_WIDTH-1:0] col_rounded [0:15];

    // ======================================================================
    // Column Inverse DCT instances (Stage 1 combinational)
    // ======================================================================
    // Four parallel inverse 1D DCTs, one per column.
    // Column c uses rows 0..3 at flat indices 0*4+c, 1*4+c, 2*4+c, 3*4+c.
    // ======================================================================
    genvar col;
    generate
        for (col = 0; col < 4; col++) begin : gen_col_idct
            idct4_1d #(
                .IN_W  (COEFF_WIDTH),
                .OUT_W (COL_IDCT_OUT_W)
            ) u_col_idct (
                .y0 (coeff_unpacked[0*4 + col]),
                .y1 (coeff_unpacked[1*4 + col]),
                .y2 (coeff_unpacked[2*4 + col]),
                .y3 (coeff_unpacked[3*4 + col]),
                .x0 (col_idct_out[0*4 + col]),
                .x1 (col_idct_out[1*4 + col]),
                .x2 (col_idct_out[2*4 + col]),
                .x3 (col_idct_out[3*4 + col])
            );
        end
    endgenerate

    // ======================================================================
    // Column rounding: round_shift(value, 7) = (value + 64) >>> 7
    // ======================================================================
    localparam signed [COL_IDCT_OUT_W-1:0] COL_ROUND_BIAS = 1 << (SHIFT_INV_COL - 1);

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            col_rounded[i] = (col_idct_out[i] + COL_ROUND_BIAS) >>> SHIFT_INV_COL;
        end
    end

    // ======================================================================
    // Stage 1 pipeline registers
    // ======================================================================
    logic signed [STAGE1_WIDTH-1:0] stage1_data_reg [0:15];
    logic                           stage1_valid_reg;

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
                    stage1_data_reg[i] <= col_rounded[i];
                end
            end
        end
    end

    // -----------------------------------------------------------------------
    // Row inverse DCT outputs (combinational)
    // -----------------------------------------------------------------------
    logic signed [ROW_IDCT_OUT_W-1:0] row_idct_out [0:15];

    // -----------------------------------------------------------------------
    // Rounded row results (combinational)
    // -----------------------------------------------------------------------
    logic signed [PIXEL_WIDTH-1:0] row_rounded [0:15];

    // ======================================================================
    // Row Inverse DCT instances (Stage 2 combinational)
    // ======================================================================
    // Four parallel inverse 1D DCTs, one per row.
    // Row r uses columns 0..3 at flat indices r*4+0, r*4+1, r*4+2, r*4+3.
    // ======================================================================
    genvar row;
    generate
        for (row = 0; row < 4; row++) begin : gen_row_idct
            idct4_1d #(
                .IN_W  (STAGE1_WIDTH),
                .OUT_W (ROW_IDCT_OUT_W)
            ) u_row_idct (
                .y0 (stage1_data_reg[row*4 + 0]),
                .y1 (stage1_data_reg[row*4 + 1]),
                .y2 (stage1_data_reg[row*4 + 2]),
                .y3 (stage1_data_reg[row*4 + 3]),
                .x0 (row_idct_out[row*4 + 0]),
                .x1 (row_idct_out[row*4 + 1]),
                .x2 (row_idct_out[row*4 + 2]),
                .x3 (row_idct_out[row*4 + 3])
            );
        end
    endgenerate

    // ======================================================================
    // Row rounding: round_shift(value, 12) = (value + 2048) >>> 12
    // ======================================================================
    localparam signed [ROW_IDCT_OUT_W-1:0] ROW_ROUND_BIAS = 1 << (SHIFT_INV_ROW - 1);

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            row_rounded[i] = (row_idct_out[i] + ROW_ROUND_BIAS) >>> SHIFT_INV_ROW;
        end
    end

    // ======================================================================
    // Output pipeline registers (Stage 2 output)
    // ======================================================================
    logic signed [PIXEL_WIDTH-1:0] pixel_out_reg [0:15];

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++) begin
                pixel_out_reg[i] <= '0;
            end
        end else begin
            valid_out <= stage1_valid_reg;
            if (stage1_valid_reg) begin
                for (int i = 0; i < 16; i++) begin
                    pixel_out_reg[i] <= row_rounded[i];
                end
            end
        end
    end

    // Pack output
    genvar gi;
    generate
        for (gi = 0; gi < 16; gi++) begin : gen_pack_out
            assign pixel_out[gi*PIXEL_WIDTH +: PIXEL_WIDTH] = pixel_out_reg[gi];
        end
    endgenerate

endmodule
