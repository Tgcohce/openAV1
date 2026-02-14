// ============================================================================
// coeff_encoder.sv — Coefficient-to-Symbol State Machine
// ============================================================================
//
// Converts a 4x4 block of quantized coefficients into a stream of
// (bit, prob) symbols for the bool encoder.
//
// Encoding scheme (matches golden/coeff_encode.py):
//   For each position i (raster scan, 0..15):
//     1. Emit has_more flag: 1 if non-zero coefficients exist at pos >= i
//     2. Emit is_nonzero flag: 1 if coeff[i] != 0
//     3. If nonzero: emit sign (0=pos, 1=neg)
//     4. If nonzero: emit |coeff|-1 in unary (ones + zero terminator)
//     5. If has_more=0: stop (EOB)
//
// Interface:
//   - block_valid + qcoeffs_packed: load a new block
//   - sym_valid/sym_bit/sym_prob/sym_ready: handshake with bool_encoder
//   - block_done: pulses when all symbols for a block have been emitted
//
// ============================================================================

module coeff_encoder #(
    parameter int QOUT_WIDTH  = 16,
    parameter int MAX_MAG_BITS = 15
) (
    input  wire                       clk,
    input  wire                       rst_n,

    // Block input (packed bus for Icarus compatibility)
    input  wire                       block_valid,
    input  wire [16*QOUT_WIDTH-1:0]   qcoeffs_packed,

    // Symbol output to bool_encoder
    output reg                        sym_valid,
    output reg                        sym_bit,
    output reg  [7:0]                 sym_prob,
    input  wire                       sym_ready,

    // Status
    output reg                        block_done,
    output wire                       busy
);

    localparam PROB = 8'd128;

    // -----------------------------------------------------------------
    // State machine
    // -----------------------------------------------------------------
    localparam [2:0] S_IDLE     = 3'd0,
                     S_HAS_MORE = 3'd1,
                     S_IS_NZ    = 3'd2,
                     S_SIGN     = 3'd3,
                     S_MAG      = 3'd4,
                     S_MAG_TERM = 3'd5,
                     S_DONE     = 3'd6;

    reg [2:0] state;

    // -----------------------------------------------------------------
    // Coefficient storage (unpacked from input bus)
    // -----------------------------------------------------------------
    reg signed [QOUT_WIDTH-1:0] coeffs [0:15];
    reg [3:0]  pos;         // Current scan position (0..15)
    reg [3:0]  last_nz;     // Last non-zero position
    reg        has_nonzero;  // Block has at least one non-zero coeff
    reg [3:0]  mag_count;   // Remaining unary magnitude bits to emit
    reg        coeff_sign;  // Sign of current coefficient

    assign busy = (state != S_IDLE);

    // -----------------------------------------------------------------
    // Unpack coefficients on block_valid
    // -----------------------------------------------------------------
    integer k;

    // Find last non-zero (combinational, on stored coefficients)
    reg [3:0]  last_nz_comb;
    reg        has_nz_comb;
    always @(*) begin
        last_nz_comb = 4'd0;
        has_nz_comb = 1'b0;
        for (k = 0; k < 16; k = k + 1) begin
            if (coeffs[k] != {QOUT_WIDTH{1'b0}}) begin
                last_nz_comb = k[3:0];
                has_nz_comb = 1'b1;
            end
        end
    end

    // -----------------------------------------------------------------
    // Coefficient magnitude helper
    // -----------------------------------------------------------------
    wire signed [QOUT_WIDTH-1:0] cur_coeff = coeffs[pos];
    wire [QOUT_WIDTH-1:0] cur_abs = cur_coeff[QOUT_WIDTH-1]
                                   ? (~cur_coeff + 1)
                                   : cur_coeff;
    wire cur_is_nz = (cur_coeff != {QOUT_WIDTH{1'b0}});

    // -----------------------------------------------------------------
    // Sequential logic
    // -----------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_n) begin
            state      <= S_IDLE;
            sym_valid  <= 1'b0;
            sym_bit    <= 1'b0;
            sym_prob   <= PROB;
            block_done <= 1'b0;
            pos        <= 4'd0;
            last_nz    <= 4'd0;
            has_nonzero <= 1'b0;
            mag_count  <= 4'd0;
            coeff_sign <= 1'b0;
            for (k = 0; k < 16; k = k + 1)
                coeffs[k] <= {QOUT_WIDTH{1'b0}};
        end else begin
            block_done <= 1'b0;

            // Symbol handshake: hold sym_valid until sym_ready
            if (sym_valid && !sym_ready) begin
                // Stall: keep outputs, wait for ready
            end else begin
                sym_valid <= 1'b0;  // default: clear unless we emit

                case (state)
                    // ─── IDLE: wait for new block ────────────────
                    S_IDLE: begin
                        if (block_valid) begin
                            // Unpack coefficients
                            for (k = 0; k < 16; k = k + 1)
                                coeffs[k] <= $signed(
                                    qcoeffs_packed[k*QOUT_WIDTH +: QOUT_WIDTH]
                                );
                            pos <= 4'd0;
                            state <= S_HAS_MORE;
                        end
                    end

                    // ─── HAS_MORE: emit has_more flag ────────────
                    S_HAS_MORE: begin
                        // Recompute last_nz from stored coefficients
                        last_nz    <= last_nz_comb;
                        has_nonzero <= has_nz_comb;

                        sym_valid <= 1'b1;
                        sym_prob  <= PROB;

                        if (has_nz_comb && pos <= last_nz_comb) begin
                            sym_bit <= 1'b1;  // more to come
                            state   <= S_IS_NZ;
                        end else begin
                            sym_bit <= 1'b0;  // EOB
                            state   <= S_DONE;
                        end
                    end

                    // ─── IS_NZ: emit is_nonzero flag ─────────────
                    S_IS_NZ: begin
                        sym_valid <= 1'b1;
                        sym_prob  <= PROB;
                        sym_bit   <= cur_is_nz ? 1'b1 : 1'b0;

                        if (cur_is_nz) begin
                            coeff_sign <= cur_coeff[QOUT_WIDTH-1];
                            // Compute magnitude-1, capped
                            if (cur_abs - 1 > MAX_MAG_BITS)
                                mag_count <= MAX_MAG_BITS[3:0];
                            else
                                mag_count <= cur_abs[3:0] - 4'd1;
                            state <= S_SIGN;
                        end else begin
                            // Zero coeff, advance position
                            if (pos == 4'd15)
                                state <= S_DONE;
                            else begin
                                pos   <= pos + 4'd1;
                                state <= S_HAS_MORE;
                            end
                        end
                    end

                    // ─── SIGN: emit sign bit ─────────────────────
                    S_SIGN: begin
                        sym_valid <= 1'b1;
                        sym_prob  <= PROB;
                        sym_bit   <= coeff_sign;

                        if (mag_count > 0)
                            state <= S_MAG;
                        else
                            state <= S_MAG_TERM;
                    end

                    // ─── MAG: emit unary 1-bits for magnitude ────
                    S_MAG: begin
                        sym_valid <= 1'b1;
                        sym_prob  <= PROB;
                        sym_bit   <= 1'b1;
                        mag_count <= mag_count - 4'd1;

                        if (mag_count == 4'd1)
                            state <= S_MAG_TERM;
                    end

                    // ─── MAG_TERM: emit unary terminator (0) ─────
                    S_MAG_TERM: begin
                        sym_valid <= 1'b1;
                        sym_prob  <= PROB;
                        sym_bit   <= 1'b0;

                        // Advance to next position
                        if (pos == 4'd15)
                            state <= S_DONE;
                        else begin
                            pos   <= pos + 4'd1;
                            state <= S_HAS_MORE;
                        end
                    end

                    // ─── DONE: signal block complete ─────────────
                    S_DONE: begin
                        block_done <= 1'b1;
                        state      <= S_IDLE;
                    end

                    default: state <= S_IDLE;
                endcase
            end
        end
    end

endmodule
