// ============================================================================
// directional_predictor.sv — AV1 Intra Prediction for 4×4 blocks (all 9 modes)
//
// Combinational module: mode + reference pixels -> 16 predicted pixels.
// Modes: DC(0), V(1), H(2), D45(3), D135(4), D113(5), D157(6), D203(7), D67(8)
//
// Reference pixel layout:
//   above_packed: 8 pixels [above[0..3] + extension[0..3]], LSB-first
//   left_packed:  8 pixels [left[0..3] + extension[0..3]], LSB-first
//   above_left:   single corner pixel
//
// Parent module is responsible for building correct extension pixels
// (repeat last pixel when above-right or below-left unavailable).
// ============================================================================

module directional_predictor (
    input  wire [7:0]       above_left,
    input  wire [8*8-1:0]   above_packed,   // 8 above+extension pixels
    input  wire [8*8-1:0]   left_packed,    // 8 left+extension pixels
    input  wire             has_above,
    input  wire             has_left,
    input  wire [3:0]       mode,
    output wire [16*8-1:0]  pred_packed     // 16 predicted pixels, row-major
);

    // ── Interpolation function ──────────────────────────────────────────
    // pred = ((32 - shift) * a + shift * b + 16) >> 5
    // Operands widened to 14-bit to prevent truncation.
    function [7:0] interp;
        input [4:0] sh;
        input [7:0] a;
        input [7:0] b;
        reg [13:0] pa, pb, s;
        begin
            pa = ({8'd0, 6'd32 - {1'b0, sh}}) * ({6'd0, a});
            pb = ({8'd0, {1'b0, sh}})          * ({6'd0, b});
            s  = pa + pb + 14'd16;
            interp = s[12:5];
        end
    endfunction

    // ── Unpack reference pixels ─────────────────────────────────────────
    wire [7:0] above_raw [0:7];
    wire [7:0] left_raw  [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : gen_unpack
            assign above_raw[g] = above_packed[g*8 +: 8];
            assign left_raw[g]  = left_packed[g*8 +: 8];
        end
    endgenerate

    // ── Build ref arrays: [0]=AL, [1..8]=pixels, [9]=repeat of [8] ────
    wire [7:0] above_ref [0:9];
    wire [7:0] left_ref  [0:9];

    assign above_ref[0] = above_left;
    assign left_ref[0]  = above_left;

    generate
        for (g = 0; g < 8; g = g + 1) begin : gen_ref
            assign above_ref[g+1] = has_above ? above_raw[g] : above_left;
            assign left_ref[g+1]  = has_left  ? left_raw[g]  : above_left;
        end
    endgenerate

    assign above_ref[9] = above_ref[8];
    assign left_ref[9]  = left_ref[8];

    // ── DC prediction ───────────────────────────────────────────────────
    wire [9:0] dc_sum_a = {2'b0, above_ref[1]} + {2'b0, above_ref[2]} +
                           {2'b0, above_ref[3]} + {2'b0, above_ref[4]};
    wire [9:0] dc_sum_l = {2'b0, left_ref[1]} + {2'b0, left_ref[2]} +
                           {2'b0, left_ref[3]} + {2'b0, left_ref[4]};
    wire [10:0] dc_both_r = {1'b0, dc_sum_a} + {1'b0, dc_sum_l} + 11'd4;
    wire [9:0]  dc_a_r    = dc_sum_a + 10'd2;
    wire [9:0]  dc_l_r    = dc_sum_l + 10'd2;
    wire [7:0]  dc_val    = (has_above && has_left) ? dc_both_r[10:3] :
                             has_above              ? dc_a_r[9:2] :
                             has_left               ? dc_l_r[9:2] :
                             8'd128;

    // ── dx/dy/zone lookup ───────────────────────────────────────────────
    //  Zone 1: angle < 90  (D45, D67)  — above only
    //  Zone 2: 90 < angle < 180 (D113, D135, D157) — both
    //  Zone 3: angle > 180 (D203) — left only
    reg [7:0] dx, dy;
    reg [1:0] zone;

    always @(*) begin
        case (mode)
            4'd3:    begin dx = 8'd64;  dy = 8'd0;   zone = 2'd1; end // D45
            4'd8:    begin dx = 8'd27;  dy = 8'd0;   zone = 2'd1; end // D67
            4'd5:    begin dx = 8'd27;  dy = 8'd151; zone = 2'd2; end // D113
            4'd4:    begin dx = 8'd64;  dy = 8'd64;  zone = 2'd2; end // D135
            4'd6:    begin dx = 8'd151; dy = 8'd27;  zone = 2'd2; end // D157
            4'd7:    begin dx = 8'd0;   dy = 8'd27;  zone = 2'd3; end // D203
            default: begin dx = 8'd0;   dy = 8'd0;   zone = 2'd0; end
        endcase
    end

    // ── Per-pixel prediction (generate one block per pixel) ─────────────
    generate
        for (g = 0; g < 16; g = g + 1) begin : gen_pred
            localparam R = g / 4;
            localparam C = g % 4;

            // ── Zone 1: above_ref, dx ──
            wire [9:0] z1_x;
            assign z1_x = {2'b0, dx} * (R + 1);
            wire [3:0] z1_base = z1_x[9:6] + C;
            wire [4:0] z1_shift = z1_x[5:1];
            wire       z1_clamp = (z1_base >= 4'd7);
            wire [7:0] z1_pred = z1_clamp ? above_ref[8] :
                       interp(z1_shift, above_ref[z1_base + 1],
                                        above_ref[z1_base + 2]);

            // ── Zone 3: left_ref, dy ──
            wire [9:0] z3_y;
            assign z3_y = {2'b0, dy} * (C + 1);
            wire [3:0] z3_base = z3_y[9:6] + R;
            wire [4:0] z3_shift = z3_y[5:1];
            wire       z3_clamp = (z3_base >= 4'd7);
            wire [7:0] z3_pred = z3_clamp ? left_ref[8] :
                       interp(z3_shift, left_ref[z3_base + 1],
                                        left_ref[z3_base + 2]);

            // ── Zone 2: both refs, dx and dy ──
            // x = (C << 6) - (R+1) * dx  (signed)
            wire [9:0]        z2_rdx;
            assign z2_rdx = {2'b0, dx} * (R + 1);
            wire signed [10:0] z2_x = $signed({3'b0, 8'(C * 64)})
                                     - $signed({1'b0, z2_rdx});
            wire signed [4:0]  z2_bx = z2_x[10:6];  // arith right shift 6
            wire [4:0]         z2_sx = z2_x[5:1];
            wire               z2_use_above = !z2_bx[4] |
                                              (z2_bx == 5'sb11111); // >= -1

            // y = (R << 6) - (C+1) * dy  (signed)
            wire [9:0]        z2_rdy;
            assign z2_rdy = {2'b0, dy} * (C + 1);
            wire signed [10:0] z2_y = $signed({3'b0, 8'(R * 64)})
                                     - $signed({1'b0, z2_rdy});
            wire signed [4:0]  z2_by = z2_y[10:6];
            wire [4:0]         z2_sy = z2_y[5:1];

            // Ref array indices (modular arithmetic handles -1 case)
            wire [3:0] z2_ai_a = z2_bx[3:0] + 4'd1;
            wire [3:0] z2_ai_b = z2_bx[3:0] + 4'd2;
            wire [3:0] z2_li_a = z2_by[3:0] + 4'd1;
            wire [3:0] z2_li_b = z2_by[3:0] + 4'd2;

            wire [7:0] z2_pred = z2_use_above ?
                       interp(z2_sx, above_ref[z2_ai_a], above_ref[z2_ai_b]) :
                       interp(z2_sy, left_ref[z2_li_a],  left_ref[z2_li_b]);

            // ── Final mode mux ──
            assign pred_packed[g*8 +: 8] =
                (mode == 4'd0) ? dc_val :
                (mode == 4'd1) ? (has_above ? above_ref[C + 1] : 8'd128) :
                (mode == 4'd2) ? (has_left  ? left_ref[R + 1]  : 8'd128) :
                (zone == 2'd1) ? z1_pred :
                (zone == 2'd2) ? z2_pred :
                (zone == 2'd3) ? z3_pred :
                dc_val;
        end
    endgenerate

endmodule
