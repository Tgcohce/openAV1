// ============================================================================
// coeff_bool_top.sv — Coefficient Encoder + Bool Encoder Integration Wrapper
// ============================================================================
//
// Connects coeff_encoder → bool_encoder for testing the full coefficient
// encoding pipeline.  Drives a 4x4 block of quantized coefficients through
// coefficient-to-symbol mapping, then through binary arithmetic coding,
// producing a compressed byte stream.
//
// ============================================================================

module coeff_bool_top #(
    parameter int QOUT_WIDTH   = 16,
    parameter int MAX_MAG_BITS = 15,
    parameter int LOW_WIDTH    = 1024
) (
    input  wire                     clk,
    input  wire                     rst_n,

    // Block input
    input  wire                     block_valid,
    input  wire [16*QOUT_WIDTH-1:0] qcoeffs_packed,

    // Flush control (directly to bool_encoder)
    input  wire                     flush,
    output wire                     flush_done,

    // Byte output from bool_encoder
    output wire                     byte_valid,
    output wire [7:0]               byte_out,
    output wire [15:0]              total_bytes,

    // Status
    output wire                     block_done,
    output wire                     busy
);

    // Internal wires: coeff_encoder → bool_encoder
    wire        sym_valid;
    wire        sym_bit;
    wire [7:0]  sym_prob;
    wire        sym_ready;

    // -----------------------------------------------------------------
    // Coefficient Encoder
    // -----------------------------------------------------------------
    coeff_encoder #(
        .QOUT_WIDTH   (QOUT_WIDTH),
        .MAX_MAG_BITS (MAX_MAG_BITS)
    ) u_coeff (
        .clk            (clk),
        .rst_n          (rst_n),
        .block_valid    (block_valid),
        .qcoeffs_packed (qcoeffs_packed),
        .sym_valid      (sym_valid),
        .sym_bit        (sym_bit),
        .sym_prob       (sym_prob),
        .sym_ready      (sym_ready),
        .block_done     (block_done),
        .busy           (busy)
    );

    // -----------------------------------------------------------------
    // Bool Encoder
    // -----------------------------------------------------------------
    bool_encoder #(
        .LOW_WIDTH (LOW_WIDTH)
    ) u_bool (
        .clk         (clk),
        .rst_n       (rst_n),
        .sym_valid   (sym_valid),
        .sym_bit     (sym_bit),
        .sym_prob    (sym_prob),
        .sym_ready   (sym_ready),
        .flush       (flush),
        .flush_done  (flush_done),
        .byte_valid  (byte_valid),
        .byte_out    (byte_out),
        .total_bytes (total_bytes)
    );

endmodule
