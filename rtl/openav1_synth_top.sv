// ============================================================================
// openav1_synth_top.sv — OpenAV1 Synthesis Top-Level Wrapper
// ============================================================================
//
// Thin wrapper around intra_encode_top for ASIC synthesis via OpenLane.
//
// Key differences from simulation:
//   - LOW_WIDTH reduced to 256 (from 1024) for practical silicon area
//   - This module is used with quantizer_synth.sv / inverse_quantizer_synth.sv
//     which replace 'initial' ROM blocks with synthesizable 'case' functions
//
// Port interface is identical to intra_encode_top.
//
// ============================================================================

module openav1_synth_top (
    input  wire         clk,
    input  wire         rst_n,

    // Block input
    input  wire         block_valid,
    input  wire [127:0] original_packed,     // 16 × 8-bit pixels
    input  wire [7:0]   qindex,

    // Neighbor interface
    input  wire         has_above,
    input  wire         has_left,
    input  wire [31:0]  above_packed,        // 4 × 8-bit
    input  wire [31:0]  left_packed,         // 4 × 8-bit

    // Flush control
    input  wire         flush,
    output wire         flush_done,

    // Compressed output
    output wire         byte_valid,
    output wire [7:0]   byte_out,

    // Reconstructed output
    output wire         recon_valid,
    output wire [127:0] recon_packed,        // 16 × 8-bit

    // Status
    output wire         busy,
    output wire [15:0]  total_bytes,
    output wire         block_done
);

    intra_encode_top #(
        .COEFF_WIDTH (24),
        .QOUT_WIDTH  (16),
        .LOW_WIDTH   (256)      // Reduced from 1024 for synthesis
    ) u_core (
        .clk              (clk),
        .rst_n            (rst_n),
        .block_valid      (block_valid),
        .original_packed  (original_packed),
        .qindex           (qindex),
        .has_above        (has_above),
        .has_left         (has_left),
        .above_packed     (above_packed),
        .left_packed      (left_packed),
        .flush            (flush),
        .flush_done       (flush_done),
        .byte_valid       (byte_valid),
        .byte_out         (byte_out),
        .recon_valid      (recon_valid),
        .recon_packed     (recon_packed),
        .busy             (busy),
        .total_bytes      (total_bytes),
        .block_done       (block_done)
    );

endmodule
