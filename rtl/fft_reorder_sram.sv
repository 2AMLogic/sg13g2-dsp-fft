// SPDX-License-Identifier: Apache-2.0
// FFT reorder buffer in two IHP 256x48 single-port SRAM macros, one per bank.
// Replaces both the upstream flip-flop `fft_reorder` and the FFT output
// register that follows it: the macro's synchronous read is that register.
//
// cw[8] selects the bank being written, in counter order; the other bank is
// read at the bit-reversed address. The data is valid after the enabled edge
// that presents the address, and holds while `en` is low. Bits 47:40 of each
// word are unused. A_DLY = 1, BIST off. The macros are not reset: the core
// raises out_valid only after a bank has been rewritten.
module fft_reorder_sram (
    input  logic               clk,
    input  logic               en,
    input  logic        [8:0]  cw,
    input  logic signed [19:0] din_re,
    input  logic signed [19:0] din_im,
    output logic signed [19:0] dout_re,
    output logic signed [19:0] dout_im
);
  logic [7:0]  br;
  logic [47:0] q0, q1;
  logic        rsel;  // bank that answered the last enabled read

  assign br = {cw[0], cw[1], cw[2], cw[3], cw[4], cw[5], cw[6], cw[7]};

  for (genvar g = 0; g < 2; g++) begin : g_bank
    logic        wr;
    logic [47:0] dout;
    assign wr = cw[8] == g[0];
    RM_IHPSG13_1P_256x48_c2_bm_bist u_ram (
        .A_CLK(clk), .A_MEN(en), .A_WEN(wr), .A_REN(~wr),
        .A_ADDR(wr ? cw[7:0] : br), .A_DIN({8'd0, din_im, din_re}), .A_DLY(1'b1),
        .A_DOUT(dout), .A_BM({48{1'b1}}),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(48'd0), .A_BIST_BM(48'd0));
  end

  always_ff @(posedge clk) if (en) rsel <= ~cw[8];

  assign q0 = g_bank[0].dout;
  assign q1 = g_bank[1].dout;
  assign {dout_im, dout_re} = rsel ? q1[39:0] : q0[39:0];
endmodule
