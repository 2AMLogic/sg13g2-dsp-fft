# SPDX-License-Identifier: Apache-2.0
"""Wrap one twiddle path from the pinned generator's fft256.v for block STA."""
from pathlib import Path
import re
import sys


def extract(top, stage):
    # The generator labels the start of the decode. Keep everything through
    # the multiplier instance, including the ROM wiring and its parameters.
    start = top.index(f"  // twiddle multiplier after stage {stage} (")
    end_marker = f".p_im(m{stage}_im));"
    end = top.index(end_marker, start) + len(end_marker)
    body = top[start:end]

    def width(prefix):
        decl = rf"wire signed (\[\d+:0\]) {prefix}{stage}_re, {prefix}{stage}_im;"
        match = re.search(decl, top)
        if not match:
            raise ValueError(f"missing stage {stage} {prefix} operand declaration")
        return match[1]

    input_width = width("s")
    output_width = width("m")
    return f"""`default_nettype none
module tw_s{stage}(input clk, input signed {input_width} a_re, a_im,
                output signed {output_width} p_re, p_im);
  wire en = 1'b1;
  reg [9:0] cnt;
  reg signed {input_width} s{stage}_re, s{stage}_im;
  always @(posedge clk) begin
    cnt <= cnt + 1'b1;
    s{stage}_re <= a_re;
    s{stage}_im <= a_im;
  end
{body}
  assign p_re = m{stage}_re;
  assign p_im = m{stage}_im;
endmodule
`default_nettype wire"""


if __name__ == "__main__":
    print(extract(Path(sys.argv[1]).read_text(), int(sys.argv[2])))
