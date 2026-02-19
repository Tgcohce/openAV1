// ============================================================================
// openav1_v2_synth_top.sv — OpenAV1 V2 Synthesis Top-Level Wrapper
// ============================================================================
//
// Thin wrapper around intra_encode_v2_top for ASIC synthesis via OpenLane.
//
// Key differences from simulation:
//   - LOW_WIDTH reduced to 256 (from 1024) for practical silicon area
//   - Uses *_synth.sv submodule variants (case-based ROMs, packed ports)
//
// This is the Phase 9 top module with directional prediction support
// (9 AV1 intra modes, SAD-based mode decision).
//
// ============================================================================

module openav1_v2_synth_top (
    input  wire         clk,
    input  wire         rst_n,

    // Block input
    input  wire         block_valid,
    input  wire [127:0] original_packed,     // 16 x 8-bit pixels
    input  wire [7:0]   qindex,

    // Neighbor interface (extended for directional prediction)
    input  wire         has_above,
    input  wire         has_left,
    input  wire [7:0]   above_left,          // corner pixel
    input  wire [63:0]  above_packed,        // 8 x 8-bit
    input  wire [63:0]  left_packed,         // 8 x 8-bit

    // Flush control
    input  wire         flush,
    output wire         flush_done,

    // Compressed output
    output wire         byte_valid,
    output wire [7:0]   byte_out,

    // Reconstructed output
    output wire         recon_valid,
    output wire [127:0] recon_packed,        // 16 x 8-bit

    // Status
    output wire         busy,
    output wire [15:0]  total_bytes,
    output wire         block_done,
    output wire [3:0]   chosen_mode
);

    intra_encode_v2_top #(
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
        .above_left       (above_left),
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
        .block_done       (block_done),
        .chosen_mode      (chosen_mode)
    );

endmodule
