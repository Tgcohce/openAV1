// ============================================================================
// intra_encode_v2_top.sv — Intra Encode with Directional Mode Decision
// ============================================================================
//
// Upgraded from intra_encode_top (DC-only) to support all 9 AV1 intra
// prediction modes via SAD-based mode decision.
//
// Pipeline:
//   original ──► [Mode Decision] ──► residual ──► [DCT] ──► [Quant] ──┬──► [Entropy] ──► bytes
//                 ~18 cyc                          2 cyc     2 cyc     │
//                                                                     └──► [Recon] ──► recon pixels
//                                                                          4 cyc
//
// Extended neighbor interface: 8 above pixels (4 + extension), 8 left pixels,
// plus above_left corner pixel for directional prediction.
//
// ============================================================================

module intra_encode_v2_top #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16,
    parameter int LOW_WIDTH   = 1024
) (
    input  wire         clk,
    input  wire         rst_n,

    // Block input
    input  wire         block_valid,
    input  wire [16*8-1:0]  original_packed,    // 4x4 × 8-bit unsigned pixels
    input  wire [7:0]   qindex,

    // Neighbor pixels (extended for directional prediction)
    input  wire         has_above,
    input  wire         has_left,
    input  wire [7:0]   above_left,             // corner pixel
    input  wire [8*8-1:0]  above_packed,        // 8 × 8-bit (4 above + 4 extension)
    input  wire [8*8-1:0]  left_packed,         // 8 × 8-bit (4 left + 4 extension)

    // Flush control (passed to bool encoder)
    input  wire         flush,
    output wire         flush_done,

    // Compressed output (from bool encoder)
    output wire         byte_valid,
    output wire [7:0]   byte_out,

    // Reconstructed output
    output wire         recon_valid,
    output wire [16*8-1:0]  recon_packed,

    // Status
    output wire         busy,
    output wire [15:0]  total_bytes,
    output wire         block_done,
    output wire [3:0]   chosen_mode             // best mode for bitstream
);

    // =====================================================================
    // 1. Mode Decision (iterates 9 modes, picks lowest SAD)
    // =====================================================================
    wire        md_done;
    wire        md_busy;
    wire [3:0]  md_best_mode;
    wire [16*8-1:0] md_best_pred;
    wire [13:0] md_best_sad;
    reg         md_start;

    mode_decision u_mode_dec (
        .clk            (clk),
        .rst_n          (rst_n),
        .start          (md_start),
        .done           (md_done),
        .busy           (md_busy),
        .original_packed(original_packed),
        .above_left     (above_left),
        .above_packed   (above_packed),
        .left_packed    (left_packed),
        .has_above      (has_above),
        .has_left       (has_left),
        .best_mode      (md_best_mode),
        .best_pred_packed(md_best_pred),
        .best_sad       (md_best_sad)
    );

    // =====================================================================
    // 2. State Machine: mode_decision → encode pipeline
    // =====================================================================
    localparam S_IDLE    = 2'd0;
    localparam S_MODE    = 2'd1;  // running mode decision
    localparam S_ENCODE  = 2'd2;  // encoding block through pipeline
    localparam S_WAIT    = 2'd3;  // waiting for entropy + recon

    reg [1:0] state;
    reg [16*8-1:0] pred_packed_reg;  // latched best prediction
    reg [3:0]      mode_reg;         // latched best mode
    reg            encode_start;     // pulse to start encode pipeline

    // Unpack original pixels
    logic [7:0] original [0:15];
    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_orig
            assign original[g] = original_packed[g*8 +: 8];
        end
    endgenerate

    // =====================================================================
    // 3. Residual computation: original - prediction (combinational)
    // =====================================================================
    logic [7:0] pred_pixel [0:15];
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_pred
            assign pred_pixel[g] = pred_packed_reg[g*8 +: 8];
        end
    endgenerate

    logic signed [15:0] residual [0:15];
    always @(*) begin
        for (int i = 0; i < 16; i++) begin
            residual[i] = $signed({1'b0, original[i]})
                        - $signed({1'b0, pred_pixel[i]});
        end
    end

    // =====================================================================
    // 4. Forward DCT (2-cycle pipeline)
    // =====================================================================
    logic        dct_valid;
    logic [16*COEFF_WIDTH-1:0] dct_coeff_packed;

    dct4x4 #(
        .COEFF_WIDTH (COEFF_WIDTH)
    ) u_dct (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (encode_start),
        .pixel_in  (residual),
        .valid_out (dct_valid),
        .coeff_out (dct_coeff_packed)
    );

    // =====================================================================
    // 5. Quantizer (2-cycle pipeline)
    // =====================================================================
    logic signed [COEFF_WIDTH-1:0] dct_coeff [0:15];
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_dct
            assign dct_coeff[g] = dct_coeff_packed[g*COEFF_WIDTH +: COEFF_WIDTH];
        end
    endgenerate

    // qindex delay: 2 cycles to align with DCT output
    logic [7:0] qindex_reg;
    logic [7:0] qindex_d1, qindex_d2;
    always @(posedge clk) begin
        if (!rst_n) begin
            qindex_d1 <= 8'd0;
            qindex_d2 <= 8'd0;
        end else begin
            qindex_d1 <= qindex_reg;
            qindex_d2 <= qindex_d1;
        end
    end

    logic        quant_valid;
    logic [16*QOUT_WIDTH-1:0] quant_out_packed;

    quantizer #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH),
        .RECIP_BITS  (33)
    ) u_quant (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (dct_valid),
        .coeff_in  (dct_coeff),
        .qindex    (qindex_d2),
        .valid_out (quant_valid),
        .quant_out (quant_out_packed)
    );

    // =====================================================================
    // 6. Entropy Encoder
    // =====================================================================
    wire entropy_block_done;
    wire entropy_busy;

    coeff_bool_top #(
        .QOUT_WIDTH   (QOUT_WIDTH),
        .MAX_MAG_BITS (15),
        .LOW_WIDTH    (LOW_WIDTH)
    ) u_entropy (
        .clk            (clk),
        .rst_n          (rst_n),
        .block_valid    (quant_valid),
        .qcoeffs_packed (quant_out_packed),
        .flush          (flush),
        .flush_done     (flush_done),
        .byte_valid     (byte_valid),
        .byte_out       (byte_out),
        .total_bytes    (total_bytes),
        .block_done     (entropy_block_done),
        .busy           (entropy_busy)
    );

    // =====================================================================
    // 7. Reconstruction Pipeline
    // =====================================================================
    logic [7:0] qindex_d3, qindex_d4;
    logic [16*8-1:0] pred_packed_d1, pred_packed_d2, pred_packed_d3, pred_packed_d4;

    always @(posedge clk) begin
        if (!rst_n) begin
            qindex_d3      <= 8'd0;
            qindex_d4      <= 8'd0;
            pred_packed_d1 <= {128{1'b0}};
            pred_packed_d2 <= {128{1'b0}};
            pred_packed_d3 <= {128{1'b0}};
            pred_packed_d4 <= {128{1'b0}};
        end else begin
            qindex_d3      <= qindex_d2;
            qindex_d4      <= qindex_d3;
            pred_packed_d1 <= pred_packed_reg;
            pred_packed_d2 <= pred_packed_d1;
            pred_packed_d3 <= pred_packed_d2;
            pred_packed_d4 <= pred_packed_d3;
        end
    end

    recon_pipeline #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH),
        .PIXEL_WIDTH (16)
    ) u_recon (
        .clk            (clk),
        .rst_n          (rst_n),
        .valid_in       (quant_valid),
        .qcoeff_packed  (quant_out_packed),
        .qindex         (qindex_d4),
        .pred_packed    (pred_packed_d4),
        .valid_out      (recon_valid),
        .recon_packed   (recon_packed)
    );

    // =====================================================================
    // 8. Control FSM
    // =====================================================================
    reg active_reg;
    reg entropy_done_reg;
    reg recon_done_reg;
    reg block_done_reg;

    wire both_done = (entropy_done_reg || entropy_block_done) &&
                     (recon_done_reg || recon_valid);

    always @(posedge clk) begin
        if (!rst_n) begin
            state            <= S_IDLE;
            md_start         <= 1'b0;
            encode_start     <= 1'b0;
            pred_packed_reg  <= {128{1'b0}};
            mode_reg         <= 4'd0;
            qindex_reg       <= 8'd0;
            active_reg       <= 1'b0;
            entropy_done_reg <= 1'b0;
            recon_done_reg   <= 1'b0;
            block_done_reg   <= 1'b0;
        end else begin
            md_start     <= 1'b0;
            encode_start <= 1'b0;
            block_done_reg <= 1'b0;

            case (state)
                S_IDLE: begin
                    if (block_valid) begin
                        md_start   <= 1'b1;
                        qindex_reg <= qindex;
                        state      <= S_MODE;
                        active_reg <= 1'b1;
                        entropy_done_reg <= 1'b0;
                        recon_done_reg   <= 1'b0;
                    end
                end

                S_MODE: begin
                    if (md_done) begin
                        pred_packed_reg <= md_best_pred;
                        mode_reg        <= md_best_mode;
                        encode_start    <= 1'b1;
                        state           <= S_ENCODE;
                    end
                end

                S_ENCODE: begin
                    // encode_start was pulsed, now wait for pipeline
                    state <= S_WAIT;
                end

                S_WAIT: begin
                    // Track entropy completion
                    if (entropy_block_done)
                        entropy_done_reg <= 1'b1;
                    if (recon_valid)
                        recon_done_reg <= 1'b1;

                    if (both_done) begin
                        active_reg     <= 1'b0;
                        block_done_reg <= 1'b1;
                        state          <= S_IDLE;
                    end
                end
            endcase
        end
    end

    assign busy = active_reg;
    assign block_done = block_done_reg;
    assign chosen_mode = mode_reg;

endmodule
