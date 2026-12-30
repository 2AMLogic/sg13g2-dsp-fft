// SPDX-License-Identifier: Apache-2.0
// DR-0001 evidence: block wrappers for exploratory synthesis and pre-layout STA.

// Counter -> twiddle index decode (as in the generated top, stage 5 width)
// -> twiddle ROM -> complex multiplier.
module cm_top (input clk, input [21:0] a_re, input [21:0] a_im,
               output [21:0] p_re, output [21:0] p_im);
  reg [9:0] cnt;
  reg [21:0] ar, ai;
  always @(posedge clk) begin cnt <= cnt + 1'b1; ar <= a_re; ai <= a_im; end
  wire [7:0] midx = cnt[7:0] - 8'd194;
  wire [1:0] q = midx[7:6];
  wire [5:0] mm = midx[5:0];
  wire [7:0] me = (q == 2'd1) ? {mm, 1'b0} : (q == 2'd2) ? mm : (q == 2'd3) ? (mm + {mm, 1'b0}) : 8'd0;
  wire signed [15:0] wr, wi;
  fft_twrom u_t (.addr(me), .w_re(wr), .w_im(wi));
  fft_cmul #(.W(22), .TW(16), .MULT3(1), .PIPE(1)) u_m (
      .clk(clk), .en(1'b1), .a_re(ar), .a_im(ai), .w_re(wr), .w_im(wi), .p_re(p_re), .p_im(p_im));
endmodule

// One FIR tap on one rail: 16x16 multiply plus 37-bit accumulate.
module mac_top (input clk, input signed [15:0] x, input signed [15:0] h,
                input signed [36:0] s, output reg signed [36:0] y);
  reg signed [15:0] xr, hr;
  reg signed [36:0] sr;
  always @(posedge clk) begin xr <= x; hr <= h; sr <= s; y <= sr + xr * hr; end
endmodule

// The reorder buffer in flops, with registered inputs and output.
module ro_top (input clk, input en, input [8:0] c, input [31:0] d, output reg [31:0] q);
  reg [8:0] cw;
  reg [31:0] dr;
  reg enr;
  wire signed [15:0] a, b;
  always @(posedge clk) begin cw <= c; dr <= d; enr <= en; q <= {b, a}; end
  fft_reorder #(.NB(8), .W(16)) u (
      .clk(clk), .en(enr), .cw(cw), .din_re(dr[15:0]), .din_im(dr[31:16]), .dout_re(a), .dout_im(b));
endmodule

// The three twiddle paths as generated, one per multiplier stage: that stage's
// decode constant, address shift and width. Index widths and offsets follow the
// upstream pipeline=1 top. Operands arrive from registers, as from the stage
// before the multiplier.
module tw_s1 (input clk, input [17:0] a_re, input [17:0] a_im,
              output [17:0] p_re, output [17:0] p_im);
  reg [9:0] cnt;
  reg [17:0] ar, ai;
  always @(posedge clk) begin cnt <= cnt + 1'b1; ar <= a_re; ai <= a_im; end
  wire [7:0] midx = cnt[7:0] - 8'd194;
  wire [1:0] q = midx[7:6];
  wire [5:0] mm = midx[5:0];
  wire [7:0] me = (q == 2'd1) ? {mm, 1'b0} : (q == 2'd2) ? mm : (q == 2'd3) ? (mm + {mm, 1'b0}) : 8'd0;
  wire [7:0] ma = me << 0;
  wire signed [15:0] wr, wi;
  fft_twrom u_t (.addr(ma), .w_re(wr), .w_im(wi));
  fft_cmul #(.W(18), .TW(16), .MULT3(1), .PIPE(1)) u_m (
      .clk(clk), .en(1'b1), .a_re(ar), .a_im(ai), .w_re(wr), .w_im(wi), .p_re(p_re), .p_im(p_im));
endmodule

module tw_s3 (input clk, input [19:0] a_re, input [19:0] a_im,
              output [19:0] p_re, output [19:0] p_im);
  reg [9:0] cnt;
  reg [19:0] ar, ai;
  always @(posedge clk) begin cnt <= cnt + 1'b1; ar <= a_re; ai <= a_im; end
  wire [7:0] midx = cnt[7:0] - 8'd245;
  wire [1:0] q = midx[5:4];
  wire [3:0] mm = midx[3:0];
  wire [7:0] me = (q == 2'd1) ? {mm, 1'b0} : (q == 2'd2) ? mm : (q == 2'd3) ? (mm + {mm, 1'b0}) : 8'd0;
  wire [7:0] ma = me << 2;
  wire signed [15:0] wr, wi;
  fft_twrom u_t (.addr(ma), .w_re(wr), .w_im(wi));
  fft_cmul #(.W(20), .TW(16), .MULT3(1), .PIPE(1)) u_m (
      .clk(clk), .en(1'b1), .a_re(ar), .a_im(ai), .w_re(wr), .w_im(wi), .p_re(p_re), .p_im(p_im));
endmodule

module tw_s5 (input clk, input [21:0] a_re, input [21:0] a_im,
              output [21:0] p_re, output [21:0] p_im);
  reg [9:0] cnt;
  reg [21:0] ar, ai;
  always @(posedge clk) begin cnt <= cnt + 1'b1; ar <= a_re; ai <= a_im; end
  wire [7:0] midx = cnt[7:0] - 8'd4;
  wire [1:0] q = midx[3:2];
  wire [1:0] mm = midx[1:0];
  wire [7:0] me = (q == 2'd1) ? {mm, 1'b0} : (q == 2'd2) ? mm : (q == 2'd3) ? (mm + {mm, 1'b0}) : 8'd0;
  wire [7:0] ma = me << 4;
  wire signed [15:0] wr, wi;
  fft_twrom u_t (.addr(ma), .w_re(wr), .w_im(wi));
  fft_cmul #(.W(22), .TW(16), .MULT3(1), .PIPE(1)) u_m (
      .clk(clk), .en(1'b1), .a_re(ar), .a_im(ai), .w_re(wr), .w_im(wi), .p_re(p_re), .p_im(p_im));
endmodule
