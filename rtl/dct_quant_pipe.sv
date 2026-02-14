// ============================================================================
// dct_quant_pipe.sv — DCT → Quantizer Pipeline Wrapper
// ============================================================================
//
// This module connects the 4x4 DCT (Phase 1) and the quantizer (Phase 2)
// into a single pipeline. It takes raw pixel residuals and a quantization
// index, and produces quantized DCT coefficients.
//
// Pipeline:
//   pixel_in ──► [dct4x4] ──► [quantizer] ──► quant_out
//                 2 cyc         2 cyc
//
// Timing:
//   Latency:    4 clock cycles total (2 DCT + 2 quantizer)
//   Throughput: 1 block per clock cycle (after pipeline fills)
//
// The qindex input is sampled at valid_in time and passed through a delay
// line to arrive at the quantizer simultaneously with the DCT output.
//
// NOTE: Submodule output ports use packed buses to work around Icarus
// Verilog 12.x limitation where unpacked array output port connections
// through module hierarchy produce X values. Input-direction unpacked
// array port connections work fine.
//
// ============================================================================

module dct_quant_pipe #(
    parameter int COEFF_WIDTH = 24,
    parameter int QOUT_WIDTH  = 16
) (
    input  logic        clk,
    input  logic        rst_n,

    // Input: 4x4 block of signed 16-bit pixel residuals
    input  logic        valid_in,
    input  logic signed [15:0] pixel_in [0:15],
    input  logic [7:0]  qindex,

    // Output: 4x4 block of quantized DCT coefficients
    output logic        valid_out,
    output logic signed [QOUT_WIDTH-1:0] quant_out [0:15]
);

    // -----------------------------------------------------------------------
    // Internal signals
    // -----------------------------------------------------------------------
    logic        dct_valid;

    // Packed buses for inter-module connections (Icarus workaround)
    logic [16*COEFF_WIDTH-1:0] dct_coeff_packed;
    logic [16*QOUT_WIDTH-1:0]  quant_out_packed;

    // Unpack DCT output → quantizer input (input-direction, works in Icarus)
    logic signed [COEFF_WIDTH-1:0] dct_coeff [0:15];

    // Unpack quantizer output → wrapper output (assign to output port elements)
    genvar g;
    generate
        for (g = 0; g < 16; g++) begin : gen_unpack
            assign dct_coeff[g] = dct_coeff_packed[g*COEFF_WIDTH +: COEFF_WIDTH];
            assign quant_out[g] = quant_out_packed[g*QOUT_WIDTH +: QOUT_WIDTH];
        end
    endgenerate

    // -----------------------------------------------------------------------
    // qindex delay line: 2-cycle delay to align with DCT output
    // -----------------------------------------------------------------------
    logic [7:0] qindex_d1, qindex_d2;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            qindex_d1 <= 8'd0;
            qindex_d2 <= 8'd0;
        end else begin
            qindex_d1 <= qindex;
            qindex_d2 <= qindex_d1;
        end
    end

    // -----------------------------------------------------------------------
    // DCT module instantiation
    // -----------------------------------------------------------------------
    // pixel_in: input-direction unpacked array port connection (works in Icarus)
    // coeff_out: packed bus output (Icarus workaround)
    // -----------------------------------------------------------------------
    dct4x4 #(
        .COEFF_WIDTH (COEFF_WIDTH)
    ) u_dct (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (valid_in),
        .pixel_in  (pixel_in),
        .valid_out (dct_valid),
        .coeff_out (dct_coeff_packed)
    );

    // -----------------------------------------------------------------------
    // Quantizer module instantiation
    // -----------------------------------------------------------------------
    // coeff_in: input-direction unpacked array port connection (works in Icarus)
    // quant_out: packed bus output (Icarus workaround)
    // -----------------------------------------------------------------------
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
        .valid_out (valid_out),
        .quant_out (quant_out_packed)
    );

endmodule
