// ============================================================================
// inverse_quant_idct_pipe.sv — Inverse Quantizer → Inverse DCT Pipeline
// ============================================================================
//
// Connects inverse_quantizer and idct4x4 into a single pipeline for the
// encoder's local reconstruction loop.
//
// Pipeline:
//   qcoeff_in ──► [inverse_quantizer] ──► [idct4x4] ──► pixel_out
//                    1 cyc                  2 cyc
//
// Timing:
//   Latency:    3 clock cycles total (1 inv_quant + 2 IDCT)
//   Throughput: 1 block per clock cycle (after pipeline fills)
//
// ============================================================================

module inverse_quant_idct_pipe #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16,
    parameter int PIXEL_WIDTH = 16
) (
    input  logic        clk,
    input  logic        rst_n,

    // Input: quantized coefficients + qindex
    input  logic        valid_in,
    input  logic signed [QOUT_WIDTH-1:0] qcoeff_in [0:15],
    input  logic [7:0]  qindex,

    // Output: reconstructed pixel residuals (packed bus)
    output logic        valid_out,
    output logic [16*PIXEL_WIDTH-1:0] pixel_out
);

    // -----------------------------------------------------------------------
    // Internal signals
    // -----------------------------------------------------------------------
    logic        iq_valid;
    logic [16*COEFF_WIDTH-1:0] iq_dequant_packed;

    // Unpack inverse quantizer output → IDCT input
    // (Not needed: IDCT takes packed bus directly)

    // -----------------------------------------------------------------------
    // qindex delay: none needed — inverse_quantizer samples qindex at valid_in
    // and produces output 1 cycle later. The IDCT takes its packed bus input.
    // -----------------------------------------------------------------------

    // -----------------------------------------------------------------------
    // Inverse Quantizer
    // -----------------------------------------------------------------------
    inverse_quantizer #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH)
    ) u_inv_quant (
        .clk         (clk),
        .rst_n       (rst_n),
        .valid_in    (valid_in),
        .qcoeff_in   (qcoeff_in),
        .qindex      (qindex),
        .valid_out   (iq_valid),
        .dequant_out (iq_dequant_packed)
    );

    // -----------------------------------------------------------------------
    // Inverse DCT
    // -----------------------------------------------------------------------
    idct4x4 #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .PIXEL_WIDTH (PIXEL_WIDTH)
    ) u_idct (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (iq_valid),
        .coeff_in  (iq_dequant_packed),
        .valid_out (valid_out),
        .pixel_out (pixel_out)
    );

endmodule
