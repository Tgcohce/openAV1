// ============================================================================
// recon_pipeline_v2_synth.sv — Reconstruction Pipeline (Synthesis-Compatible)
// ============================================================================
// Variant of recon_pipeline_synth.sv that accepts per-pixel prediction
// (pred_packed, 128-bit) instead of scalar pred_val (8-bit).
// Required for intra_encode_v2_top which uses directional prediction.
// ============================================================================

module recon_pipeline_v2 #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16,
    parameter int PIXEL_WIDTH = 16
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        valid_in,
    input  logic [16*QOUT_WIDTH-1:0] qcoeff_packed,
    input  logic [7:0]  qindex,
    input  logic [16*8-1:0] pred_packed,          // 16 x 8-bit prediction pixels
    output logic        valid_out,
    output logic [16*8-1:0] recon_packed
);

    // Inverse Quantizer -> Inverse DCT pipeline (3-cycle latency)
    logic        iqidct_valid;
    logic [16*PIXEL_WIDTH-1:0] iqidct_pixel_packed;

    inverse_quant_idct_pipe #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH),
        .PIXEL_WIDTH (PIXEL_WIDTH)
    ) u_inv_pipe (
        .clk              (clk),
        .rst_n            (rst_n),
        .valid_in         (valid_in),
        .qcoeff_in_packed (qcoeff_packed),
        .qindex           (qindex),
        .valid_out        (iqidct_valid),
        .pixel_out        (iqidct_pixel_packed)
    );

    // Prediction delay line: 3 cycles to align with IDCT output
    logic [16*8-1:0] pred_pipe_d1, pred_pipe_d2, pred_pipe_d3;

    always @(posedge clk) begin
        if (!rst_n) begin
            pred_pipe_d1 <= {128{1'b0}};
            pred_pipe_d2 <= {128{1'b0}};
            pred_pipe_d3 <= {128{1'b0}};
        end else begin
            pred_pipe_d1 <= pred_packed;
            pred_pipe_d2 <= pred_pipe_d1;
            pred_pipe_d3 <= pred_pipe_d2;
        end
    end

    // Unpack delayed prediction for per-pixel add
    logic [7:0] pred_pixel [0:15];
    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_pred
            assign pred_pixel[g] = pred_pipe_d3[g*8 +: 8];
        end
    endgenerate

    // Add prediction + clamp to [0,255] (combinational)
    logic signed [PIXEL_WIDTH-1:0] idct_residual [0:15];
    logic [7:0] recon_clamped [0:15];

    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_idct
            assign idct_residual[g] = iqidct_pixel_packed[g*PIXEL_WIDTH +: PIXEL_WIDTH];
        end
    endgenerate

    logic signed [16:0] recon_sum [0:15];

    always @(*) begin
        for (int i = 0; i < 16; i++) begin
            recon_sum[i] = $signed({1'b0, pred_pixel[i]}) + idct_residual[i];
            if (recon_sum[i] < 0)
                recon_clamped[i] = 8'd0;
            else if (recon_sum[i] > 255)
                recon_clamped[i] = 8'd255;
            else
                recon_clamped[i] = recon_sum[i][7:0];
        end
    end

    // Output pipeline register (adds 1 cycle = total 4)
    logic [7:0] recon_out_reg [0:15];

    always @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++)
                recon_out_reg[i] <= 8'd0;
        end else begin
            valid_out <= iqidct_valid;
            if (iqidct_valid)
                for (int i = 0; i < 16; i++)
                    recon_out_reg[i] <= recon_clamped[i];
        end
    end

    // Pack output
    generate
        for (g = 0; g < 16; g++) begin : gen_pack_out
            assign recon_packed[g*8 +: 8] = recon_out_reg[g];
        end
    endgenerate

endmodule
