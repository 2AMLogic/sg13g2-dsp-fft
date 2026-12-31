// SPDX-License-Identifier: Apache-2.0
// DR-0001 evidence: the upstream reorder buffer plus output register against two
// PDK SRAM macros read synchronously (no early address), over back-to-back
// frames with random stalls and a forced stall on both sides of every swap.
// Behavioural model, zero delay. Not timing evidence and not the wrapper RTL.
// +mutate corrupts the bank select and must fail.
`timescale 1ns/10ps
module sram_reorder_tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg en = 0;
  reg [8:0] cw = 0;
  reg [31:0] din = 0;

  // Reference: pinned fft_reorder followed by the FFT's output register.
  wire signed [15:0] r_re, r_im;
  reg [31:0] ref_q;
  fft_reorder #(.NB(8), .W(16)) u_ref (.clk(clk), .en(en), .cw(cw),
      .din_re(din[15:0]), .din_im(din[31:16]), .dout_re(r_re), .dout_im(r_im));
  always @(posedge clk) if (en) ref_q <= {r_im, r_re};

  // Candidate: bank b writes when cw[8] == b, else reads at bit-reversed cw.
  wire [7:0] br;
  genvar g;
  generate for (g = 0; g < 8; g = g + 1) begin : g_br assign br[g] = cw[7-g]; end endgenerate
  wire [31:0] q [0:1];
  generate for (g = 0; g < 2; g = g + 1) begin : g_bank
    wire wr = (cw[8] == g);
    RM_IHPSG13_1P_256x32_c2_bm_bist u_ram (
        .A_CLK(clk), .A_MEN(en), .A_WEN(wr), .A_REN(~wr), .A_ADDR(wr ? cw[7:0] : br),
        .A_DIN(din), .A_DLY(1'b1), .A_DOUT(q[g]), .A_BM(32'hFFFFFFFF),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
  end endgenerate
  reg rsel;
  always @(posedge clk) if (en) rsel <= ~cw[8];
  reg mutate;
  wire [31:0] dut_q = q[mutate ? ~cw[8] : rsel];

  integer steps = 0, checks = 0, errors = 0, stalls_at_swap = 0, seed = 1;
  localparam FRAMES = 8;
  initial begin
    mutate = $test$plusargs("mutate");
    din = $random(seed);
    while (steps < 256 * FRAMES) begin
      @(negedge clk);
      // Stall 3 clocks before the last write of a frame and before the first of the next.
      if (cw[7:0] == 8'hFF || cw[7:0] == 8'h00) begin
        en = 0;
        repeat (3) begin @(negedge clk); stalls_at_swap = stalls_at_swap + 1; check; end
        en = 1;
      end else en = ($random(seed) & 3) != 0;
      @(posedge clk); #1;
      check;
      if (en) begin steps = steps + 1; cw <= cw + 1'b1; din <= $random(seed); end
    end
    $display("frames=%0d enabled_clocks=%0d checks=%0d swap_stall_clocks=%0d errors=%0d",
             FRAMES, steps, checks, stalls_at_swap, errors);
    if (errors != 0 || checks == 0) $fatal(1, "FAIL");
    $display("PASS");
    $finish;
  end
  // Outputs are defined once a whole bank has been written and read back once.
  task check;
    if (steps > 256) begin
      checks = checks + 1;
      if (dut_q !== ref_q) errors = errors + 1;
    end
  endtask
endmodule
