// ============================================================================
// dc_predictor.sv — DC Intra Prediction + Residual + Reconstruction
// ============================================================================
//
// Computes DC intra prediction for a 4x4 block:
//
//   Normal:     pred = (sum(above[0:3]) + sum(left[0:3]) + 4) >> 3
//   Top only:   pred = (sum(above[0:3]) + 2) >> 2
//   Left only:  pred = (sum(left[0:3]) + 2) >> 2
//   Corner:     pred = 128
//
// Also computes:
//   residual = original - prediction  (for encoder forward path)
//   reconstructed = clip(prediction + idct_residual, 0, 255)
//
// Pipeline: Combinational (no pipeline registers)
//   All outputs are available in the same cycle as inputs.
//
// ============================================================================

module dc_predictor #(
    parameter int PIXEL_WIDTH = 8     // Pixel bit-width (unsigned)
) (
    input  logic                   clk,          // Unused — combinational module.
                                                  // Present for cocotb testbench compatibility.

    // Neighbor pixels for prediction
    input  logic [PIXEL_WIDTH-1:0] above [0:3],    // Row above (or unused)
    input  logic [PIXEL_WIDTH-1:0] left  [0:3],    // Column to the left (or unused)
    input  logic                   has_above,        // 1 if above neighbors available
    input  logic                   has_left,         // 1 if left neighbors available

    // Original pixels (for residual computation)
    input  logic [PIXEL_WIDTH-1:0] original [0:15],

    // IDCT residual (for reconstruction)
    input  logic signed [15:0]     idct_residual [0:15],

    // Outputs
    output logic [PIXEL_WIDTH-1:0] pred_val,        // DC prediction value
    output logic signed [15:0]     residual [0:15], // original - pred
    output logic [PIXEL_WIDTH-1:0] reconstructed [0:15] // clip(pred + idct_residual)
);

    // -----------------------------------------------------------------------
    // DC prediction computation
    // -----------------------------------------------------------------------
    logic [PIXEL_WIDTH+1:0] sum_above;  // 10 bits for sum of 4 × 8-bit
    logic [PIXEL_WIDTH+1:0] sum_left;   // 10 bits
    logic [PIXEL_WIDTH+2:0] sum_total;  // 11 bits for sum of 8 values

    always_comb begin
        sum_above = {2'b0, above[0]} + {2'b0, above[1]}
                  + {2'b0, above[2]} + {2'b0, above[3]};
        sum_left  = {2'b0, left[0]}  + {2'b0, left[1]}
                  + {2'b0, left[2]}  + {2'b0, left[3]};
        sum_total = {1'b0, sum_above} + {1'b0, sum_left};

        if (has_above && has_left) begin
            // Normal: (sum_above + sum_left + 4) >> 3
            pred_val = (sum_total + 11'd4) >> 3;
        end else if (has_above) begin
            // Top row: (sum_above + 2) >> 2
            pred_val = (sum_above + 10'd2) >> 2;
        end else if (has_left) begin
            // Left column: (sum_left + 2) >> 2
            pred_val = (sum_left + 10'd2) >> 2;
        end else begin
            // Top-left corner: mid-gray
            pred_val = 8'd128;
        end
    end

    // -----------------------------------------------------------------------
    // Residual computation: original - prediction
    // -----------------------------------------------------------------------
    always_comb begin
        for (int i = 0; i < 16; i++) begin
            residual[i] = $signed({1'b0, original[i]}) - $signed({1'b0, pred_val});
        end
    end

    // -----------------------------------------------------------------------
    // Reconstruction: clip(prediction + idct_residual, 0, 255)
    // -----------------------------------------------------------------------
    logic signed [16:0] recon_sum [0:15];

    always_comb begin
        for (int i = 0; i < 16; i++) begin
            recon_sum[i] = $signed({1'b0, pred_val}) + idct_residual[i];
            if (recon_sum[i] < 0)
                reconstructed[i] = 8'd0;
            else if (recon_sum[i] > 255)
                reconstructed[i] = 8'd255;
            else
                reconstructed[i] = recon_sum[i][PIXEL_WIDTH-1:0];
        end
    end

endmodule
