// ============================================================================
// dct4x4_synth.sv — 4x4 2D Forward DCT (Synthesis-Compatible)
// ============================================================================
// Drop-in replacement for dct4x4.sv with packed input port (Yosys compatible).
// Generated for OpenLane synthesis — DO NOT EDIT MANUALLY.
// ============================================================================

module dct4x4 #(
    parameter int COEFF_WIDTH = 24
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        valid_in,
    input  logic [16*16-1:0] pixel_in_packed,   // 16 × 16-bit signed (packed)
    output logic        valid_out,
    output logic [16*COEFF_WIDTH-1:0] coeff_out
);

    localparam int PIXEL_WIDTH    = 16;
    localparam int ROW_DCT_OUT_W  = PIXEL_WIDTH + 9;
    localparam int STAGE1_WIDTH   = COEFF_WIDTH;
    localparam int COL_DCT_OUT_W  = STAGE1_WIDTH + 9;
    localparam int SHIFT_ROW      = 1;
    localparam int SHIFT_COL      = 8;

    // Unpack input
    logic signed [15:0] pixel_in [0:15];
    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_in
            assign pixel_in[g] = pixel_in_packed[g*16 +: 16];
        end
    endgenerate

    logic signed [ROW_DCT_OUT_W-1:0] row_dct_out [0:15];
    logic signed [STAGE1_WIDTH-1:0] row_rounded [0:15];
    logic signed [STAGE1_WIDTH-1:0] stage1_data_reg [0:15];
    logic                           stage1_valid_reg;
    logic signed [COL_DCT_OUT_W-1:0] col_dct_out [0:15];
    logic signed [COEFF_WIDTH-1:0] col_rounded [0:15];

    // Row DCTs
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

    // Row rounding
    localparam signed [ROW_DCT_OUT_W-1:0] ROW_ROUND_BIAS = 1 << (SHIFT_ROW - 1);
    localparam signed [COL_DCT_OUT_W-1:0] COL_ROUND_BIAS = 1 << (SHIFT_COL - 1);

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            row_rounded[i] = (row_dct_out[i] + ROW_ROUND_BIAS) >>> SHIFT_ROW;
        end
    end

    // Stage 1 registers
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            stage1_valid_reg <= 1'b0;
            for (int i = 0; i < 16; i++)
                stage1_data_reg[i] <= '0;
        end else begin
            stage1_valid_reg <= valid_in;
            if (valid_in)
                for (int i = 0; i < 16; i++)
                    stage1_data_reg[i] <= row_rounded[i];
        end
    end

    // Column DCTs
    genvar col;
    generate
        for (col = 0; col < 4; col++) begin : gen_col_dct
            dct4_1d #(
                .IN_W  (STAGE1_WIDTH),
                .OUT_W (COL_DCT_OUT_W)
            ) u_col_dct (
                .x0 (stage1_data_reg[0*4 + col]),
                .x1 (stage1_data_reg[1*4 + col]),
                .x2 (stage1_data_reg[2*4 + col]),
                .x3 (stage1_data_reg[3*4 + col]),
                .y0 (col_dct_out[0*4 + col]),
                .y1 (col_dct_out[1*4 + col]),
                .y2 (col_dct_out[2*4 + col]),
                .y3 (col_dct_out[3*4 + col])
            );
        end
    endgenerate

    // Column rounding
    always_comb begin
        for (int i = 0; i < 16; i++)
            col_rounded[i] = (col_dct_out[i] + COL_ROUND_BIAS) >>> SHIFT_COL;
    end

    // Output registers
    logic signed [COEFF_WIDTH-1:0] coeff_out_reg [0:15];

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++)
                coeff_out_reg[i] <= '0;
        end else begin
            valid_out <= stage1_valid_reg;
            if (stage1_valid_reg)
                for (int i = 0; i < 16; i++)
                    coeff_out_reg[i] <= col_rounded[i];
        end
    end

    // Pack output
    genvar gi;
    generate
        for (gi = 0; gi < 16; gi++) begin : gen_pack_out
            assign coeff_out[gi*COEFF_WIDTH +: COEFF_WIDTH] = coeff_out_reg[gi];
        end
    endgenerate

endmodule
