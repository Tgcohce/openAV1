// ============================================================================
// intra_encode_top.sv — Full Intra Encode Pipeline with Reconstruction Loop
// ============================================================================
//
// Top-level module for encoding a single 4x4 intra-predicted block.
//
// Pipeline:
//
//   original ──► [DC predict] ──► residual ──► [DCT] ──► [Quantizer] ──┬──► [Coeff+Bool Encoder] ──► bytes
//                   (comb)                      2 cyc      2 cyc       │
//                                                                      └──► [Recon Pipeline] ──► recon pixels
//                                                                             4 cyc
//
// DC prediction is inlined (not a submodule) to avoid Icarus unpacked
// output port bugs.
//
// Total latency:
//   Forward path to quantized coefficients: 4 cycles
//   Entropy encoding: variable (depends on coefficient magnitudes)
//   Reconstruction: 4 cycles after quantizer = 8 cycles from input
//
// The module is "busy" from block_valid until both entropy and reconstruction
// are complete.  Flush control is passed through to the bool encoder.
//
// ============================================================================

module intra_encode_top #(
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

    // Neighbor pixels
    input  wire         has_above,
    input  wire         has_left,
    input  wire [4*8-1:0]  above_packed,        // 4 × 8-bit above neighbors
    input  wire [4*8-1:0]  left_packed,         // 4 × 8-bit left neighbors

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
    output wire         block_done              // Entropy + recon both complete
);

    // =====================================================================
    // 1. Unpack inputs
    // =====================================================================
    logic [7:0] original [0:15];
    logic [7:0] above [0:3];
    logic [7:0] left  [0:3];

    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_orig
            assign original[g] = original_packed[g*8 +: 8];
        end
        for (g = 0; g < 4; g++) begin : gen_unpack_neigh
            assign above[g] = above_packed[g*8 +: 8];
            assign left[g]  = left_packed[g*8 +: 8];
        end
    endgenerate

    // =====================================================================
    // 2. DC Prediction (combinational — inlined to avoid Icarus output bug)
    // =====================================================================
    logic [9:0] sum_above;    // sum of 4 × 8-bit = max 1020
    logic [9:0] sum_left;
    logic [10:0] sum_total;
    logic [7:0] pred_val;

    always @(*) begin
        sum_above = {2'b0, above[0]} + {2'b0, above[1]}
                  + {2'b0, above[2]} + {2'b0, above[3]};
        sum_left  = {2'b0, left[0]}  + {2'b0, left[1]}
                  + {2'b0, left[2]}  + {2'b0, left[3]};
        sum_total = {1'b0, sum_above} + {1'b0, sum_left};

        if (has_above && has_left)
            pred_val = (sum_total + 11'd4) >> 3;
        else if (has_above)
            pred_val = (sum_above + 10'd2) >> 2;
        else if (has_left)
            pred_val = (sum_left + 10'd2) >> 2;
        else
            pred_val = 8'd128;
    end

    // =====================================================================
    // 3. Residual computation (combinational): original - prediction
    // =====================================================================
    logic signed [15:0] residual [0:15];

    always @(*) begin
        for (int i = 0; i < 16; i++) begin
            residual[i] = $signed({1'b0, original[i]}) - $signed({1'b0, pred_val});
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
        .valid_in  (block_valid),
        .pixel_in  (residual),
        .valid_out (dct_valid),
        .coeff_out (dct_coeff_packed)
    );

    // =====================================================================
    // 5. Quantizer (2-cycle pipeline)
    // =====================================================================
    // Unpack DCT output for quantizer input (unpacked input ports OK in Icarus)
    logic signed [COEFF_WIDTH-1:0] dct_coeff [0:15];

    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_dct
            assign dct_coeff[g] = dct_coeff_packed[g*COEFF_WIDTH +: COEFF_WIDTH];
        end
    endgenerate

    // qindex delay: 2 cycles to align with DCT output
    logic [7:0] qindex_d1, qindex_d2;

    always @(posedge clk) begin
        if (!rst_n) begin
            qindex_d1 <= 8'd0;
            qindex_d2 <= 8'd0;
        end else begin
            qindex_d1 <= qindex;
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
    // 6. Entropy Encoder (Coefficient Encoder + Bool Encoder)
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
    // 7. Reconstruction Pipeline (Inverse Quant → IDCT → Add Pred → Clamp)
    // =====================================================================
    // Additional delay lines for qindex and pred (4 cycles from input)
    logic [7:0] qindex_d3, qindex_d4;
    logic [16*8-1:0] pred_packed_d1, pred_packed_d2, pred_packed_d3, pred_packed_d4;

    // Replicate DC pred_val into all 16 pixels
    wire [16*8-1:0] pred_packed_dc = {16{pred_val}};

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
            pred_packed_d1 <= pred_packed_dc;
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
    // 8. Busy / Block-Done Tracking
    // =====================================================================
    // The module is busy from block_valid until both:
    //   a) Coefficient encoder has finished (entropy_block_done)
    //   b) Reconstruction pipeline has produced output (recon_valid)
    //
    // block_done is registered (1-cycle pulse) to avoid combinational race
    // with active_reg clearing in the same cycle.
    // =====================================================================
    reg active_reg;
    reg entropy_done_reg;
    reg recon_done_reg;
    reg block_done_reg;

    // Combinational: both paths are now complete
    wire both_done = (entropy_done_reg || entropy_block_done) &&
                     (recon_done_reg || recon_valid);

    always @(posedge clk) begin
        if (!rst_n) begin
            active_reg       <= 1'b0;
            entropy_done_reg <= 1'b0;
            recon_done_reg   <= 1'b0;
            block_done_reg   <= 1'b0;
        end else begin
            // Default: clear block_done pulse after one cycle
            block_done_reg <= 1'b0;

            // Start processing on block_valid
            if (block_valid && !active_reg) begin
                active_reg       <= 1'b1;
                entropy_done_reg <= 1'b0;
                recon_done_reg   <= 1'b0;
            end

            // Track entropy completion
            if (active_reg && entropy_block_done)
                entropy_done_reg <= 1'b1;

            // Track reconstruction completion
            if (active_reg && recon_valid)
                recon_done_reg <= 1'b1;

            // Both done → fire block_done pulse, go idle
            if (active_reg && both_done) begin
                active_reg     <= 1'b0;
                block_done_reg <= 1'b1;
            end
        end
    end

    assign busy = active_reg;
    assign block_done = block_done_reg;

endmodule
