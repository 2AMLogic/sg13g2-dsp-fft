// SPDX-License-Identifier: Apache-2.0
// 32-tap programmable FIR, one bank of signed Q1.15 coefficients on I and Q.
//
// Direct form, pipelined in six registers: sample history, 32 products, three
// adder-tree levels (4 + 4 + 2 inputs), then convergent rounding by 2^-11 and
// saturation to signed 20-bit Q16.4.
//
// Lock-step: every register advances only on `en` (one accepted input sample),
// so gaps and back-pressure cannot change the data. The output registered after
// accepting sample n+5 is y[n]; `y_valid` marks that it is a real sample, and
// the consumer takes it on the next `en` (the acceptance of sample n+6).
//
// Coefficient update: writes go to the shadow bank and a commit sets
// `pending`. The whole shadow bank becomes active on the edge that accepts
// input sample 0 of a frame (count modulo 256, from reset) with `pending`
// already set. That edge also shifts the sample into the history, so the next
// product stage sees the new sample and the new bank together. The history is
// kept across an update. Writes and commits while `pending` are ignored.
//
// Register map (synchronous to clk, no wait states):
//   0..31  write: shadow coefficient h[address]
//   32     write: bit 0 = 1 commits. Read: bit 0 = pending
//   other  writes ignored, reads zero
module fir32 (
    input  logic               clk,
    input  logic               rst,
    input  logic               en,
    input  logic signed [15:0] x_re,
    input  logic signed [15:0] x_im,
    output logic               y_valid,
    output logic signed [19:0] y_re,
    output logic signed [19:0] y_im,
    input  logic               cfg_we,
    input  logic        [5:0]  cfg_addr,
    input  logic        [15:0] cfg_wdata,
    output logic        [15:0] cfg_rdata
);
  localparam logic [5:0] CTRL = 6'd32;
  localparam logic [2:0] DEPTH = 3'd6;  // accepted samples until y is valid

  logic signed [15:0] shadow [0:31];
  logic signed [15:0] active [0:31];
  logic signed [15:0] hist_re[0:31];  // hist[i] is x[n-i]
  logic signed [15:0] hist_im[0:31];
  logic signed [31:0] prod_re[0:31];
  logic signed [31:0] prod_im[0:31];
  logic signed [33:0] sum1_re[0:7];
  logic signed [33:0] sum1_im[0:7];
  logic signed [35:0] sum2_re[0:1];
  logic signed [35:0] sum2_im[0:1];
  logic signed [36:0] sum3_re, sum3_im;

  logic       pending;
  logic [7:0] phase;  // input sample index within the frame
  logic [2:0] fill;
  logic       apply_bank;

  assign apply_bank = en && pending && phase == 8'd0;
  assign cfg_rdata  = {15'd0, pending && cfg_addr == CTRL};
  assign y_valid    = fill == DEPTH;

  // Floor by arithmetic shift, round up above half or at a tie with an odd
  // floor, then saturate.
  function automatic logic signed [19:0] round_saturate(input logic signed [36:0] sum);
    logic signed [36:0] result;
    logic               up;
    result = sum >>> 11;
    up = sum[10] && (result[0] || |sum[9:0]);
    result = result + $signed({36'd0, up});
    if (result > 37'sd524287) round_saturate = 20'sh7FFFF;
    else if (result < -37'sd524288) round_saturate = 20'sh80000;
    else round_saturate = result[19:0];
  endfunction

  // Control, coefficient banks and history: all cleared by reset.
  always_ff @(posedge clk) begin
    if (rst) begin
      pending <= 1'b0;
      phase <= 8'd0;
      fill <= 3'd0;
      for (integer i = 0; i < 32; i++) begin
        shadow[i] <= 16'sd0;
        active[i] <= 16'sd0;
        hist_re[i] <= 16'sd0;
        hist_im[i] <= 16'sd0;
      end
    end else begin
      if (cfg_we && !pending) begin
        if (!cfg_addr[5]) shadow[cfg_addr[4:0]] <= cfg_wdata;
        if (cfg_addr == CTRL && cfg_wdata[0]) pending <= 1'b1;
      end
      if (apply_bank) begin
        pending <= 1'b0;
        for (integer i = 0; i < 32; i++) active[i] <= shadow[i];
      end
      if (en) begin
        phase <= phase + 8'd1;
        if (!y_valid) fill <= fill + 3'd1;
        hist_re[0] <= x_re;
        hist_im[0] <= x_im;
        for (integer i = 1; i < 32; i++) begin
          hist_re[i] <= hist_re[i-1];
          hist_im[i] <= hist_im[i-1];
        end
      end
    end
  end

  // Arithmetic pipeline: no reset needed, `y_valid` gates the fill.
  always_ff @(posedge clk) begin
    if (en) begin
      for (integer i = 0; i < 32; i++) begin
        prod_re[i] <= hist_re[i] * active[i];
        prod_im[i] <= hist_im[i] * active[i];
      end
      for (integer i = 0; i < 8; i++) begin
        sum1_re[i] <= (34'(prod_re[4*i]) + 34'(prod_re[4*i+1]))
                      + (34'(prod_re[4*i+2]) + 34'(prod_re[4*i+3]));
        sum1_im[i] <= (34'(prod_im[4*i]) + 34'(prod_im[4*i+1]))
                      + (34'(prod_im[4*i+2]) + 34'(prod_im[4*i+3]));
      end
      for (integer i = 0; i < 2; i++) begin
        sum2_re[i] <= (36'(sum1_re[4*i]) + 36'(sum1_re[4*i+1]))
                      + (36'(sum1_re[4*i+2]) + 36'(sum1_re[4*i+3]));
        sum2_im[i] <= (36'(sum1_im[4*i]) + 36'(sum1_im[4*i+1]))
                      + (36'(sum1_im[4*i+2]) + 36'(sum1_im[4*i+3]));
      end
      sum3_re <= 37'(sum2_re[0]) + 37'(sum2_re[1]);
      sum3_im <= 37'(sum2_im[0]) + 37'(sum2_im[1]);
      y_re <= round_saturate(sum3_re);
      y_im <= round_saturate(sum3_im);
    end
  end
endmodule
