// ============================================================================
// sad_4x4.sv — Sum of Absolute Differences for 4×4 blocks
//
// Computes SAD = Σ|a[i] - b[i]| for 16 pixel pairs.
// 1-cycle latency: combinational adder tree, registered output.
// Max SAD = 16 × 255 = 4080, fits in 12 bits (14-bit output for headroom).
// ============================================================================

module sad_4x4 (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        start,
    input  wire [16*8-1:0] block_a_packed,   // 4×4 original pixels
    input  wire [16*8-1:0] block_b_packed,   // 4×4 predicted pixels

    output reg         sad_valid,
    output reg  [13:0] sad_value,
    output wire        busy
);

    // ── Unpack pixels ─────────────────────────────────────────────────
    wire [7:0] a [0:15];
    wire [7:0] b [0:15];

    genvar g;
    generate
        for (g = 0; g < 16; g = g + 1) begin : gen_unpack
            assign a[g] = block_a_packed[g*8 +: 8];
            assign b[g] = block_b_packed[g*8 +: 8];
        end
    endgenerate

    // ── Absolute difference for each pair ─────────────────────────────
    // Extend to 9-bit signed, subtract, take absolute value
    wire [8:0] abs_diff [0:15];

    generate
        for (g = 0; g < 16; g = g + 1) begin : gen_abs
            wire signed [8:0] diff;
            assign diff = {1'b0, a[g]} - {1'b0, b[g]};
            assign abs_diff[g] = diff[8] ? (~diff + 9'd1) : diff;
        end
    endgenerate

    // ── 4-level adder tree: 16 → 8 → 4 → 2 → 1 ─────────────────────
    // Level 1: 16 → 8 (9-bit + 9-bit = 10-bit)
    wire [9:0] sum_l1 [0:7];
    generate
        for (g = 0; g < 8; g = g + 1) begin : gen_l1
            assign sum_l1[g] = {1'b0, abs_diff[g*2]} + {1'b0, abs_diff[g*2+1]};
        end
    endgenerate

    // Level 2: 8 → 4 (10-bit + 10-bit = 11-bit)
    wire [10:0] sum_l2 [0:3];
    generate
        for (g = 0; g < 4; g = g + 1) begin : gen_l2
            assign sum_l2[g] = {1'b0, sum_l1[g*2]} + {1'b0, sum_l1[g*2+1]};
        end
    endgenerate

    // Level 3: 4 → 2 (11-bit + 11-bit = 12-bit)
    wire [11:0] sum_l3 [0:1];
    assign sum_l3[0] = {1'b0, sum_l2[0]} + {1'b0, sum_l2[1]};
    assign sum_l3[1] = {1'b0, sum_l2[2]} + {1'b0, sum_l2[3]};

    // Level 4: 2 → 1 (12-bit + 12-bit = 13-bit)
    wire [12:0] total_sad;
    assign total_sad = {1'b0, sum_l3[0]} + {1'b0, sum_l3[1]};

    // ── Registered output ─────────────────────────────────────────────
    reg active;

    always @(posedge clk) begin
        if (!rst_n) begin
            sad_valid <= 1'b0;
            sad_value <= 14'd0;
            active    <= 1'b0;
        end else begin
            sad_valid <= 1'b0;
            if (start && !active) begin
                active <= 1'b1;
            end
            if (active) begin
                sad_value <= {1'b0, total_sad};
                sad_valid <= 1'b1;
                active    <= 1'b0;
            end
        end
    end

    assign busy = active;

endmodule
