#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write a small dsp_chain with both SRAM banks, for a harness check of route.py.

Usage: smoke_netlist.py OUT.v

The module, port and macro instance names match the mapped netlist, so
`route.py --netlist OUT.v` exercises the same floorplan, power grid, routing,
extraction and timing steps in minutes. Its results are not design evidence.
"""
import sys

MACRO = "RM_IHPSG13_1P_256x48_c2_bm_bist"
BITS = 16


def flop(name, d, q):
    return f"  sg13g2_dfrbpq_1 {name} (.CLK(clk), .D({d}), .Q({q}), .RESET_B(hi));\n"


def bank(index, addr):
    # OpenSTA's structural Verilog reader takes no replication operator.
    low, high = ("{" + ", ".join([net] * 48) + "}" for net in ("lo", "hi"))
    low8 = "{" + ", ".join(["lo"] * 8) + "}"
    return (f"  {MACRO} \\g_bank[{index}].u_ram (\n"
            f"    .A_CLK(clk), .A_MEN(en), .A_WEN(wr[{index}]), .A_REN(wr[{1 - index}]), .A_DLY(hi),\n"
            f"    .A_ADDR({addr}), .A_DIN({{din, din, din}}), .A_BM({high}), .A_DOUT(dout{index}),\n"
            f"    .A_BIST_CLK(lo), .A_BIST_EN(lo), .A_BIST_MEN(lo), .A_BIST_WEN(lo), .A_BIST_REN(lo),\n"
            f"    .A_BIST_ADDR({low8}), .A_BIST_DIN({low}), .A_BIST_BM({low}));\n")


def main():
    text = ("module fft_reorder_sram(clk, en, wr, din, dout);\n  input clk, en;\n  input [1:0] wr;\n"
            f"  input [{BITS - 1}:0] din;\n  output [{BITS - 1}:0] dout;\n  wire hi, lo;\n"
            "  wire [7:0] addr;\n  wire [47:0] dout0, dout1;\n"
            "  sg13g2_tiehi t1 (.L_HI(hi));\n  sg13g2_tielo t0 (.L_LO(lo));\n")
    for bit in range(8):
        text += flop(f"a{bit}", f"din[{bit}]", f"addr[{bit}]")
    text += bank(0, "addr") + bank(1, "{addr[0], addr[1], addr[2], addr[3], addr[4], addr[5], addr[6], addr[7]}")
    for bit in range(BITS):
        text += f"  sg13g2_xor2_1 x{bit} (.A(dout0[{bit}]), .B(dout1[{bit}]), .X(dout[{bit}]));\n"
    text += "endmodule\n"
    for name, child, inst in (("fft256", "fft_reorder_sram", "u_ro"), ("fft256_stream", "fft256", "u_core")):
        text += (f"module {name}(clk, en, wr, din, dout);\n  input clk, en;\n  input [1:0] wr;\n"
                 f"  input [{BITS - 1}:0] din;\n  output [{BITS - 1}:0] dout;\n"
                 f"  {child} {inst} (.clk(clk), .en(en), .wr(wr), .din(din), .dout(dout));\nendmodule\n")
    text += ("module dsp_chain(clk, rst, in_valid, in_re, out_ready, out_re);\n  input clk, rst, in_valid, out_ready;\n"
             f"  input [{BITS - 1}:0] in_re;\n  output [{BITS - 1}:0] out_re;\n  wire hi, en;\n"
             f"  wire [1:0] wr;\n  wire [{BITS - 1}:0] din, dout;\n  sg13g2_tiehi t1 (.L_HI(hi));\n")
    text += flop("f_en", "in_valid", "en") + flop("f_w0", "rst", "wr[0]") + flop("f_w1", "out_ready", "wr[1]")
    for bit in range(BITS):
        text += flop(f"f_i{bit}", f"in_re[{bit}]", f"din[{bit}]") + flop(f"f_o{bit}", f"dout[{bit}]", f"out_re[{bit}]")
    text += "  fft256_stream u_fft (.clk(clk), .en(en), .wr(wr), .din(din), .dout(dout));\nendmodule\n"
    with open(sys.argv[1], "w") as out:
        out.write(text)


if __name__ == "__main__":
    main()
