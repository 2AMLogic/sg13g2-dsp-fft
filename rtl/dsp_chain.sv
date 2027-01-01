// SPDX-License-Identifier: Apache-2.0
// Streaming FIR -> 256-point FFT chain (top level).
//
// Input: signed 16-bit I/Q, one complex sample per clock when in_valid and
// in_ready. Output: signed 20-bit Q16.4 I/Q FFT bins in natural order with
// frame first/last markers. Input frames are counted from reset; there is no
// flush. The handshake is the upstream stream wrapper's: once the pipeline is
// full, an input transfer and an output transfer happen on the same edge.
// Bin 0 of frame 0 transfers on the edge that accepts input sample 538
// (532 for the FFT plus 6 FIR stages). `rst` is synchronous, active high.
// See fir32.sv for the register map.
//
// `fft256_stream`, `fft256` and their sub-modules come from the pinned
// upstream generator through rtl/build.py.
module dsp_chain (
    input  logic               clk,
    input  logic               rst,
    input  logic               in_valid,
    output logic               in_ready,
    input  logic signed [15:0] in_re,
    input  logic signed [15:0] in_im,
    output logic               out_valid,
    input  logic               out_ready,
    output logic signed [19:0] out_re,
    output logic signed [19:0] out_im,
    output logic               out_first,
    output logic               out_last,
    input  logic               cfg_we,
    input  logic        [5:0]  cfg_addr,
    input  logic        [15:0] cfg_wdata,
    output logic        [15:0] cfg_rdata
);
  logic               fir_valid;
  logic signed [19:0] fir_re, fir_im;

  fir32 u_fir (
      .clk(clk), .rst(rst), .en(in_valid && in_ready),
      .x_re(in_re), .x_im(in_im),
      .y_valid(fir_valid), .y_re(fir_re), .y_im(fir_im),
      .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .cfg_rdata(cfg_rdata));

  // Until the FIR is full the FFT is held, and it reports ready because it has
  // no live output, so the FIR alone takes the first samples.
  fft256_stream u_fft (
      .clk(clk), .rst(rst), .in_valid(in_valid && fir_valid), .in_ready(in_ready),
      .in_re(fir_re), .in_im(fir_im),
      .out_valid(out_valid), .out_ready(out_ready), .out_re(out_re), .out_im(out_im),
      .out_first(out_first), .out_last(out_last));
endmodule
