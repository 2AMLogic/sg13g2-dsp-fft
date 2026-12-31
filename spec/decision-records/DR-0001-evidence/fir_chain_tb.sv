// SPDX-License-Identifier: Apache-2.0
// Zero-delay behavioural FIR fixture driving the pinned FFT stream wrapper.
// The direct sum verifies arithmetic and scheduling. It is not a P&R candidate.
`timescale 1ns/1ps
module fir_chain_tb #(
    // Fraction bits on the FIR output and FFT input/output. 0 is DR-0001's
    // 16-bit format; DR-0002 uses 4.
    parameter integer FRAC = 0
);
  localparam integer W = 16 + FRAC;
  localparam integer LATENCY = 532;
  localparam integer TAPS = 32;
  logic clk = 0;
  always #5 clk = !clk;

  logic rst, in_valid, in_ready, out_ready, out_valid, out_first, out_last;
  logic signed [15:0] in_re, in_im;
  logic signed [W-1:0] fir_re, fir_im, out_re, out_im;
  // In bypass the integer samples enter the FFT with zero fraction bits.
  logic signed [W-1:0] direct_re, direct_im;
  assign direct_re = $signed(in_re) * (1 << FRAC);
  assign direct_im = $signed(in_im) * (1 << FRAC);
  logic signed [15:0] active_bank [0:TAPS-1], shadow_bank [0:TAPS-1];
  logic signed [15:0] history_re [1:TAPS-1], history_im [1:TAPS-1];
  logic [7:0] phase;
  logic pending, apply_bank;
  integer command, address, coefficient;
  bit bypass, early, clear_history, corrupt_output;
  wire accepted = in_valid && in_ready;

  fft256_stream fft (
      .clk(clk), .rst(rst), .in_valid(in_valid), .in_ready(in_ready),
      .in_re(bypass ? direct_re : fir_re), .in_im(bypass ? direct_im : fir_im),
      .out_valid(out_valid), .out_ready(out_ready), .out_re(out_re),
      .out_im(out_im), .out_first(out_first), .out_last(out_last)
  );

  // Arithmetic right shift gives the floor. Bits discarded by that shift
  // determine whether to round up, including the ties on negative inputs.
  function automatic signed [W-1:0] round_saturate(input logic signed [36:0] sum);
    localparam integer DROP = 15 - FRAC;
    localparam integer MAX = (1 << (W - 1)) - 1;
    logic signed [36:0] result;
    logic sticky;
    result = sum >>> DROP;
    sticky = |(sum & ((37'sd1 << (DROP - 1)) - 1));
    if (sum[DROP-1] && (sticky || result[0])) result = result + 1;
    if (result > MAX) return MAX;
    if (result < -MAX - 1) return -MAX - 1;
    return result[W-1:0];
  endfunction

  assign apply_bank = pending && phase == (early ? 8'hff : 8'h00);
  always @* begin : evaluate_fir
    logic signed [36:0] sum_re, sum_im;
    logic signed [15:0] tap;
    tap = apply_bank ? shadow_bank[0] : active_bank[0];
    sum_re = in_re * tap;
    sum_im = in_im * tap;
    if (!(apply_bank && clear_history)) begin
      for (integer i = 1; i < TAPS; i++) begin
        tap = apply_bank ? shadow_bank[i] : active_bank[i];
        sum_re = sum_re + history_re[i] * tap;
        sum_im = sum_im + history_im[i] * tap;
      end
    end
    fir_re = round_saturate(sum_re);
    fir_im = round_saturate(sum_im);
  end

  always @(posedge clk) begin
    if (rst) begin
      phase <= 0;
      pending <= 0;
      for (integer i = 0; i < TAPS; i++) begin
        active_bank[i] <= 0;
        shadow_bank[i] <= 0;
      end
      for (integer i = 1; i < TAPS; i++) begin
        history_re[i] <= 0;
        history_im[i] <= 0;
      end
    end else begin
      if (!pending) begin
        if (command == 1) shadow_bank[address] <= coefficient[15:0];
        if (command == 2) pending <= 1;
      end
      if (accepted) begin
        phase <= phase + 1'b1;
        for (integer i = TAPS - 1; i > 1; i--) begin
          history_re[i] <= apply_bank && clear_history ? 16'd0 : history_re[i-1];
          history_im[i] <= apply_bank && clear_history ? 16'd0 : history_im[i-1];
        end
        history_re[1] <= in_re;
        history_im[1] <= in_im;
        if (apply_bank) begin
          for (integer i = 0; i < TAPS; i++) active_bank[i] <= shadow_bank[i];
          pending <= 0;
        end
      end
    end
  end

  integer stimulus, expected, rc, cycles = 0, sent = 0, received = 0;
  integer total_fir = 0, total_fft = 0, gaps = 0, stalls = 0;
  integer check_pending, fir_gold_re, fir_gold_im;
  logic signed [W-1:0] fft_gold_re, fft_gold_im, observed_re;
  logic ready, valid, held;
  logic [2*W-1:0] held_data;
  reg [8*128-1:0] stimulus_line;
  string stimulus_path, expected_path;
  initial begin
    bypass = $test$plusargs("bypass");
    early = $test$plusargs("early");
    clear_history = $test$plusargs("clear_history");
    corrupt_output = $test$plusargs("corrupt_output");
    if (!$value$plusargs("stimulus=%s", stimulus_path) ||
        !$value$plusargs("expected=%s", expected_path)) $fatal(1, "missing bench input files");
    stimulus = $fopen(stimulus_path, "r");
    expected = $fopen(expected_path, "r");
    if (!stimulus || !expected) $fatal(1, "cannot open bench input files");
    rst = 1;
    in_valid = 0;
    out_ready = 0;
    forever begin
      @(negedge clk);
      if (!$fgets(stimulus_line, stimulus)) break;
      rc = $sscanf(stimulus_line, "%d%d%d%d%d%d%d%d%d%d%d", rst, in_valid, out_ready,
                   in_re, in_im, command, address, coefficient, check_pending, fir_gold_re, fir_gold_im);
      if (rc == -1) break;
      if (rc != 11) $fatal(1, "malformed stimulus at cycle %0d", cycles);
      @(posedge clk);
      cycles++;
      if (rst) begin
        sent = 0;
        received = 0;
        held = 0;
      end else begin
        ready = out_ready || sent < LATENCY;
        valid = in_valid && sent >= LATENCY;
        if (in_ready !== ready || out_valid !== valid ||
            out_first !== (valid && received % 256 == 0) ||
            out_last !== (valid && received % 256 == 255))
          $fatal(1, "handshake or frame markers differ at cycle %0d, input %0d", cycles, sent);
        if (check_pending >= 0 && pending !== check_pending[0])
          $fatal(1, "pending differs at cycle %0d, input %0d", cycles, sent);
        if (held && (!out_valid || {out_re, out_im} !== held_data))
          $fatal(1, "FFT output changed while stalled at output %0d", received);
        held = out_valid && !out_ready;
        if (held) held_data = {out_re, out_im};
        if (sent >= LATENCY && !in_valid) gaps++;
        if (in_valid && !ready) stalls++;
        if (in_valid && ready) begin
          if (!bypass) begin
            if (int'(fir_re) !== fir_gold_re || int'(fir_im) !== fir_gold_im)
              $fatal(1, "FIR data mismatch at accepted input %0d: (%0d,%0d) != (%0d,%0d)",
                     sent, fir_re, fir_im, fir_gold_re, fir_gold_im);
            total_fir++;
          end
          sent++;
        end
        if (valid && out_ready) begin
          if ($fscanf(expected, "%d%d", fft_gold_re, fft_gold_im) != 2)
            $fatal(1, "unexpected FFT transfer at output %0d", received);
          observed_re = out_re;
          if (corrupt_output && total_fft == 0) observed_re = out_re ^ 'h0010;
          if (observed_re !== fft_gold_re || out_im !== fft_gold_im)
            $fatal(1, "FFT data mismatch at output %0d: (%0d,%0d) != (%0d,%0d)",
                   received, observed_re, out_im, fft_gold_re, fft_gold_im);
          received++;
          total_fft++;
        end
      end
    end
    rc = $fscanf(expected, "%d%d", fft_gold_re, fft_gold_im);
    if (!($feof(expected) && rc <= 0) || total_fft == 0)
      $fatal(1, "missing FFT transfers");
    $display("PASS: %0d FIR samples, %0d FFT bins, %0d input gaps, %0d output stalls",
             total_fir, total_fft, gaps, stalls);
    $finish;
  end
endmodule
