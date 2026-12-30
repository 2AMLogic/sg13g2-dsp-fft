// SPDX-License-Identifier: Apache-2.0
// Compare the timing block's ROM input with the selected generated FFT
// across one full period of the address counter.
module twiddle_address_tb;
  reg clk = 0;
  always #1 clk = ~clk;

  fft256 full_fft(.clk(clk), .rst(1'b0), .en(1'b1), .in_re(16'd0), .in_im(16'd0));
  `BLOCK probe(.clk(clk), .a_re('0), .a_im('0));

  initial begin
    full_fft.cnt = 0;
    probe.cnt = 0;
    for (int phase = 0; phase < 256; phase++) begin
      @(posedge clk);
      if ($isunknown(full_fft.`ROM.addr) || probe.`ROM.addr !== full_fft.`ROM.addr)
        $fatal(1, "ROM address at phase %0d: probe %0d, generated %0d",
               phase, probe.`ROM.addr, full_fft.`ROM.addr);
    end
    $display("ROM address matches generated FFT at all 256 phases");
    $finish(0);
  end
endmodule
