// ============================================================================
// inverse_quant_idct_pipe_synth.sv — Inverse Quantizer → Inverse DCT Pipeline
//                                     (Synthesis-Compatible)
// ============================================================================
// Drop-in replacement for inverse_quant_idct_pipe.sv with packed input port.
// ============================================================================

module inverse_quant_idct_pipe #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16,
    parameter int PIXEL_WIDTH = 16
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        valid_in,
    input  logic [16*QOUT_WIDTH-1:0] qcoeff_in_packed,  // Packed input (synth)
    input  logic [7:0]  qindex,
    output logic        valid_out,
    output logic [16*PIXEL_WIDTH-1:0] pixel_out
);

    logic        iq_valid;
    logic [16*COEFF_WIDTH-1:0] iq_dequant_packed;

    // Inverse Quantizer (synth version accepts packed input)
    inverse_quantizer #(
        .COEFF_WIDTH (COEFF_WIDTH),
        .QOUT_WIDTH  (QOUT_WIDTH)
    ) u_inv_quant (
        .clk             (clk),
        .rst_n           (rst_n),
        .valid_in        (valid_in),
        .qcoeff_in_packed(qcoeff_in_packed),
        .qindex          (qindex),
        .valid_out       (iq_valid),
        .dequant_out     (iq_dequant_packed)
    );

    // Inverse DCT (already uses packed ports)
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
