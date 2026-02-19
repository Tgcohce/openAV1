// ============================================================================
// mode_decision.sv — SAD-based intra mode selection for 4×4 blocks
//
// Iterates through up to 9 prediction modes, computes SAD for each,
// and outputs the mode with lowest SAD along with its prediction.
//
// Interface:
//   - Pulse `start` to begin. Provide original block + reference pixels.
//   - Module drives directional_predictor and sad_4x4 internally.
//   - Asserts `done` with best_mode and best_pred_packed when finished.
//   - Latency: 9 modes × 2 cycles/mode = 18 cycles worst case.
//     (1 cycle to set mode + read pred, 1 cycle for SAD result)
//
// Mode candidate order (matches golden model):
//   Always:  DC(0)
//   +above:  V(1), D45(3), D67(8)
//   +left:   H(2), D203(7)
//   +both:   D135(4), D113(5), D157(6)
// ============================================================================

module mode_decision (
    input  wire        clk,
    input  wire        rst_n,

    // Control
    input  wire        start,
    output reg         done,
    output wire        busy,

    // Original block (16 pixels, 8-bit each, packed)
    input  wire [16*8-1:0] original_packed,

    // Reference pixels (same format as directional_predictor)
    input  wire [7:0]      above_left,
    input  wire [8*8-1:0]  above_packed,
    input  wire [8*8-1:0]  left_packed,
    input  wire            has_above,
    input  wire            has_left,

    // Results
    output reg  [3:0]      best_mode,
    output reg  [16*8-1:0] best_pred_packed,
    output reg  [13:0]     best_sad
);

    // ── Mode candidate list (up to 9 modes) ────────────────────────────
    // Stored as a flat ROM; actual count depends on has_above/has_left.
    reg [3:0] candidates [0:8];
    reg [3:0] num_candidates;

    always @(*) begin
        // Default: fill with DC
        candidates[0] = 4'd0;  // DC_PRED (always)
        candidates[1] = 4'd0;
        candidates[2] = 4'd0;
        candidates[3] = 4'd0;
        candidates[4] = 4'd0;
        candidates[5] = 4'd0;
        candidates[6] = 4'd0;
        candidates[7] = 4'd0;
        candidates[8] = 4'd0;
        num_candidates = 4'd1;

        if (has_above && has_left) begin
            // All 9 modes
            candidates[1] = 4'd1;  // V
            candidates[2] = 4'd3;  // D45
            candidates[3] = 4'd8;  // D67
            candidates[4] = 4'd2;  // H
            candidates[5] = 4'd7;  // D203
            candidates[6] = 4'd4;  // D135
            candidates[7] = 4'd5;  // D113
            candidates[8] = 4'd6;  // D157
            num_candidates = 4'd9;
        end else if (has_above) begin
            // DC + V + D45 + D67
            candidates[1] = 4'd1;
            candidates[2] = 4'd3;
            candidates[3] = 4'd8;
            num_candidates = 4'd4;
        end else if (has_left) begin
            // DC + H + D203
            candidates[1] = 4'd2;
            candidates[2] = 4'd7;
            num_candidates = 4'd3;
        end
        // else: just DC (num_candidates = 1)
    end

    // ── State machine ───────────────────────────────────────────────────
    localparam S_IDLE    = 2'd0;
    localparam S_PREDICT = 2'd1;  // drive mode to predictor, wait 1 cycle
    localparam S_SAD     = 2'd2;  // SAD computes, compare result
    localparam S_DONE    = 2'd3;

    reg [1:0] state;
    reg [3:0] cand_idx;     // current candidate index
    reg [3:0] cur_mode;     // current mode being tested

    // ── Instantiate directional predictor ───────────────────────────────
    wire [16*8-1:0] pred_out;

    directional_predictor u_pred (
        .above_left   (above_left),
        .above_packed (above_packed),
        .left_packed  (left_packed),
        .has_above    (has_above),
        .has_left     (has_left),
        .mode         (cur_mode),
        .pred_packed  (pred_out)
    );

    // ── Instantiate SAD ─────────────────────────────────────────────────
    wire        sad_valid;
    wire [13:0] sad_value;
    reg         sad_start;

    sad_4x4 u_sad (
        .clk            (clk),
        .rst_n          (rst_n),
        .start          (sad_start),
        .block_a_packed (original_packed),
        .block_b_packed (pred_out),
        .sad_valid      (sad_valid),
        .sad_value      (sad_value),
        .busy           ()
    );

    // ── Registered prediction snapshot ──────────────────────────────────
    // Capture pred_out when we start SAD, so it's stable for comparison
    reg [16*8-1:0] cur_pred_snapshot;

    // ── Main FSM ────────────────────────────────────────────────────────
    assign busy = (state != S_IDLE);

    always @(posedge clk) begin
        if (!rst_n) begin
            state            <= S_IDLE;
            done             <= 1'b0;
            best_mode        <= 4'd0;
            best_pred_packed <= {128{1'b0}};
            best_sad         <= 14'h3FFF;
            cand_idx         <= 4'd0;
            cur_mode         <= 4'd0;
            sad_start        <= 1'b0;
            cur_pred_snapshot <= {128{1'b0}};
        end else begin
            done      <= 1'b0;
            sad_start <= 1'b0;

            case (state)
                S_IDLE: begin
                    if (start) begin
                        cand_idx  <= 4'd0;
                        best_sad  <= 14'h3FFF;
                        best_mode <= 4'd0;
                        cur_mode  <= candidates[0];
                        state     <= S_PREDICT;
                    end
                end

                S_PREDICT: begin
                    // Predictor output is now valid (combinational).
                    // Start SAD computation.
                    sad_start         <= 1'b1;
                    cur_pred_snapshot <= pred_out;
                    state             <= S_SAD;
                end

                S_SAD: begin
                    if (sad_valid) begin
                        // Compare with best
                        if (sad_value < best_sad) begin
                            best_sad         <= sad_value;
                            best_mode        <= cur_mode;
                            best_pred_packed <= cur_pred_snapshot;
                        end

                        // Next candidate or done
                        if (cand_idx + 1 >= num_candidates) begin
                            done  <= 1'b1;
                            state <= S_IDLE;
                        end else begin
                            cand_idx <= cand_idx + 4'd1;
                            cur_mode <= candidates[cand_idx + 1];
                            state    <= S_PREDICT;
                        end
                    end
                end

                default: state <= S_IDLE;
            endcase
        end
    end

endmodule
