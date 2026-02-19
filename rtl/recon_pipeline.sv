// ============================================================================
// recon_pipeline.sv — Reconstruction Pipeline (Inverse Path + Prediction Add)
// ============================================================================
//
// Chains: Inverse Quantizer → Inverse DCT → Add Prediction → Clamp [0,255]
//
// This is the encoder's local decode loop.  After forward-encoding a block
// (DCT → Quantize → Entropy), the quantized coefficients also go through
// this reconstruction pipeline to produce the "reconstructed" pixels that
// the decoder would see.  These are used as neighbors for the next block.
//
// Pipeline:
//   qcoeff_packed ──► [inverse_quantizer] ──► [idct4x4] ──► add pred ──► clamp ──► recon_packed
//                      1 cyc                   2 cyc          (comb)     1 cyc reg
//
// Timing:
//   Latency:    4 clock cycles (1 inv_quant + 2 IDCT + 1 add/clamp)
//   Throughput: 1 block per clock cycle (after pipeline fills)
//
// ============================================================================

module recon_pipeline #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16,
    parameter int PIXEL_WIDTH = 16
) (
    input  logic        clk,
    input  logic        rst_n,

    // Input
    input  logic        valid_in,
    input  logic [16*QOUT_WIDTH-1:0] qcoeff_packed,   // 16 × 16-bit quantized coefficients
    input  logic [7:0]  qindex,
    input  logic [16*8-1:0] pred_packed,                 // 16 × 8-bit prediction pixels

    // Output
    output logic        valid_out,
    output logic [16*8-1:0] recon_packed               // 16 × 8-bit reconstructed pixels
);

    // -----------------------------------------------------------------------
    // Unpack quantized coefficients for inverse_quantizer input
    // (Icarus: unpacked array INPUT ports work fine through hierarchy)
    // -----------------------------------------------------------------------
    logic signed [QOUT_WIDTH-1:0] qcoeff_unpacked [0:15];

    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_qcoeff
            assign qcoeff_unpacked[g] = qcoeff_packed[g*QOUT_WIDTH +: QOUT_WIDTH];
        end
    endgenerate

    // -----------------------------------------------------------------------
    // Inverse Quantizer → Inverse DCT pipeline (3-cycle latency)
    // -----------------------------------------------------------------------
    logic        iqidct_valid;
    logic [16*PIXEL_WIDTH-1:0] iqidct_pixel_packed;

    inverse_quant_idct_pipe #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH),
        .PIXEL_WIDTH (PIXEL_WIDTH)
    ) u_inv_pipe (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (valid_in),
        .qcoeff_in (qcoeff_unpacked),
        .qindex    (qindex),
        .valid_out (iqidct_valid),
        .pixel_out (iqidct_pixel_packed)
    );

    // -----------------------------------------------------------------------
    // Prediction delay line: 3 cycles to align with IDCT output
    // -----------------------------------------------------------------------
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
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_pred
            assign pred_pixel[g] = pred_pipe_d3[g*8 +: 8];
        end
    endgenerate

    // -----------------------------------------------------------------------
    // Add prediction + clamp to [0,255] (combinational)
    // -----------------------------------------------------------------------
    logic signed [PIXEL_WIDTH-1:0] idct_residual [0:15];
    logic [7:0] recon_clamped [0:15];

    // Unpack IDCT output
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack_idct
            assign idct_residual[g] = iqidct_pixel_packed[g*PIXEL_WIDTH +: PIXEL_WIDTH];
        end
    endgenerate

    // Combinational add + clamp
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

    // -----------------------------------------------------------------------
    // Output pipeline register (adds 1 cycle = total 4)
    // -----------------------------------------------------------------------
    logic [7:0] recon_out_reg [0:15];

    always @(posedge clk) begin
        if (!rst_n) begin
            valid_out <= 1'b0;
            for (int i = 0; i < 16; i++)
                recon_out_reg[i] <= 8'd0;
        end else begin
            valid_out <= iqidct_valid;
            if (iqidct_valid) begin
                for (int i = 0; i < 16; i++)
                    recon_out_reg[i] <= recon_clamped[i];
            end
        end
    end

    // Pack output
    generate
        for (g = 0; g < 16; g++) begin : gen_pack_out
            assign recon_packed[g*8 +: 8] = recon_out_reg[g];
        end
    endgenerate

endmodule
