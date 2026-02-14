// ============================================================================
// bool_encoder.sv — AV1 Bool Encoder (Binary Arithmetic Coder)
// ============================================================================
//
// Accumulation-based boolean arithmetic encoder.  Accepts one symbol per
// clock cycle, then flushes the compressed byte stream on request.
//
// Architecture:
//   - 16-bit range, wide accumulator for `low` (default 512 bits)
//   - Single-cycle symbol processing (split + update + CLZ + renorm)
//   - On flush: position data at top of register, extract bytes MSB-first
//   - Produces byte-identical output to golden/bool_coder.py
//
// Pipeline:
//   sym_valid → 1-cycle encode → ... → flush → N-cycle byte output → done
//
// ============================================================================

module bool_encoder #(
    parameter LOW_WIDTH = 1024
) (
    input  wire         clk,
    input  wire         rst_n,

    // Symbol input (1 symbol per cycle when sym_ready)
    input  wire         sym_valid,
    input  wire         sym_bit,
    input  wire  [7:0]  sym_prob,    // P(bit=0)*256, range [1,255]
    output wire         sym_ready,

    // Flush control
    input  wire         flush,
    output reg          flush_done,

    // Byte output (active during flush output phase)
    output reg          byte_valid,
    output reg   [7:0]  byte_out,

    // Status
    output reg  [15:0]  total_bytes
);

    // -----------------------------------------------------------------
    // State machine
    // -----------------------------------------------------------------
    localparam [2:0] S_IDLE       = 3'd0,
                     S_FLUSH_INIT = 3'd1,
                     S_FLUSH_OUT  = 3'd2,
                     S_DONE       = 3'd3;

    reg [2:0] state;

    // -----------------------------------------------------------------
    // Encoder registers
    // -----------------------------------------------------------------
    reg [LOW_WIDTH-1:0] low;
    reg [15:0]          range_reg;
    reg [15:0]          nbits;

    // -----------------------------------------------------------------
    // Flush registers
    // -----------------------------------------------------------------
    reg [LOW_WIDTH-1:0] flush_reg;
    reg [15:0]          flush_num_bytes;
    reg [15:0]          flush_byte_idx;

    // -----------------------------------------------------------------
    // Combinational: split computation
    // -----------------------------------------------------------------
    wire [23:0] prod;
    wire [15:0] split;
    wire [15:0] range_updated;
    wire [LOW_WIDTH-1:0] low_updated;

    assign prod  = ({8'd0, range_reg - 16'd1}) * ({16'd0, sym_prob});
    assign split = 16'd1 + prod[23:8];

    assign range_updated = sym_bit ? (range_reg - split) : split;
    assign low_updated   = sym_bit ? (low + {{(LOW_WIDTH-16){1'b0}}, split})
                                   : low;

    // -----------------------------------------------------------------
    // CLZ16 for renormalization shift
    // -----------------------------------------------------------------
    wire [4:0] shift;

    clz16 u_clz (
        .value_in  (range_updated),
        .count_out (shift)
    );

    // -----------------------------------------------------------------
    // Flush byte-count computation (combinational)
    // -----------------------------------------------------------------
    wire [15:0] total_bits     = 16'd16 + nbits;
    wire [2:0]  tb_remainder   = total_bits[2:0];
    wire [15:0] total_padded   = (tb_remainder == 3'd0)
                                 ? total_bits
                                 : total_bits + {13'd0, (3'd0 - tb_remainder)};
    wire [15:0] raw_num_bytes  = {3'd0, total_padded[15:3]};
    wire [15:0] num_bytes_comb = (raw_num_bytes < 16'd2) ? 16'd2 : raw_num_bytes;

    // Shift amount to position MSBit of data at bit LOW_WIDTH-1
    wire [15:0] flush_shift_amt = (LOW_WIDTH - 16) - nbits;

    // -----------------------------------------------------------------
    // sym_ready: accept symbols only in IDLE when not flushing
    // -----------------------------------------------------------------
    assign sym_ready = (state == S_IDLE) && !flush;

    // -----------------------------------------------------------------
    // Sequential logic
    // -----------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_n) begin
            state           <= S_IDLE;
            low             <= {LOW_WIDTH{1'b0}};
            range_reg       <= 16'hFFFF;
            nbits           <= 16'd0;
            flush_done      <= 1'b0;
            byte_valid      <= 1'b0;
            byte_out        <= 8'd0;
            total_bytes     <= 16'd0;
            flush_reg       <= {LOW_WIDTH{1'b0}};
            flush_num_bytes <= 16'd0;
            flush_byte_idx  <= 16'd0;
        end else begin
            // Defaults
            byte_valid <= 1'b0;
            flush_done <= 1'b0;

            case (state)
                // ─── IDLE: accept symbols or start flush ─────────
                S_IDLE: begin
                    if (flush) begin
                        state <= S_FLUSH_INIT;
                    end else if (sym_valid) begin
                        range_reg <= range_updated << shift;
                        low       <= low_updated << shift;
                        nbits     <= nbits + {11'd0, shift};
                    end
                end

                // ─── FLUSH_INIT: compute positioning, num_bytes ──
                S_FLUSH_INIT: begin
                    flush_reg       <= low << flush_shift_amt;
                    flush_num_bytes <= num_bytes_comb;
                    flush_byte_idx  <= 16'd0;
                    state           <= S_FLUSH_OUT;
                end

                // ─── FLUSH_OUT: emit one byte per cycle ──────────
                S_FLUSH_OUT: begin
                    byte_valid <= 1'b1;
                    byte_out   <= flush_reg[LOW_WIDTH-1 -: 8];
                    flush_reg  <= flush_reg << 8;
                    flush_byte_idx <= flush_byte_idx + 16'd1;

                    if (flush_byte_idx + 16'd1 >= flush_num_bytes) begin
                        total_bytes <= flush_byte_idx + 16'd1;
                        state       <= S_DONE;
                    end
                end

                // ─── DONE: signal completion, reset for next block
                S_DONE: begin
                    flush_done <= 1'b1;
                    // Reset encoder for next block
                    low       <= {LOW_WIDTH{1'b0}};
                    range_reg <= 16'hFFFF;
                    nbits     <= 16'd0;
                    state     <= S_IDLE;
                end

                default: state <= S_IDLE;
            endcase
        end
    end

endmodule
