#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run after run.sh: signoff_controls.sh <run.sh work dir>
# Requires klt, Python with klayout.db, standalone KLayout, jq and OpenROAD.
# Reduced fixtures for the DRC, ERC and timing checks in DR-0001.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$1"
klt --version
klayout -v
openroad -version

echo "== hierarchical Metal1 area control"
python3 - <<'PY'
import klayout.db as db

layout = db.Layout()
layout.dbu = 0.001
child = layout.create_cell("CHILD")
child.shapes(layout.layer(8, 0)).insert(db.Box(0, 0, 200, 200))
layout.create_cell("TOP").insert(db.CellInstArray(child.cell_index(), db.Trans()))
options = db.SaveLayoutOptions()
options.gds2_write_timestamps = False
layout.write("m1-area.gds", options)
PY
pdk=https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/e73adb4045731ddec21634146d536380057f6a26
deck=sg13g2_maximal.drc
curl -fsSL -o "$deck" "$pdk/ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/$deck"
rc=0
klt drc m1-area.gds --engine klayout --deck-file "$deck" --deck-var topcell=TOP \
  --deck-var run_mode=deep --deck-var threads=1 --deck-var "log=$PWD/maximal.log" \
  --format json > m1-area.json || rc=$?
if [[ $rc != 3 ]]; then
  echo "expected the native deck to return violations (exit 3), got $rc" >&2
  exit 1
fi
jq -e '.status == "violations" and .rule_counts["M1.d"] == 1' m1-area.json >/dev/null
jq -c '{deck, status, rule_counts, top: .provenance.deck.options.topcell,
        deck_hash: .provenance.deck.content_hash, gds_hash: .provenance.input.content_hash}' m1-area.json

echo "== SG13G2 supply and well-tie controls"
python3 "$here/erc_controls.py"

echo "== slow SRAM pulse-width control"
cat > pulse.v <<'V'
module pulse(input clk, input [7:0] addr, output [31:0] dout);
  RM_IHPSG13_1P_256x32_c2_bm_bist bank(.A_CLK(clk), .A_ADDR(addr), .A_DOUT(dout),
    .A_MEN(1'b1), .A_REN(1'b1), .A_WEN(1'b0), .A_DLY(1'b1),
    .A_DIN(32'd0), .A_BM(32'd0), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0),
    .A_BIST_MEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_WEN(1'b0),
    .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
endmodule
V
cat > pulse.tcl <<'TCL'
read_lef sg13g2_tech.lef
read_lef sram.lef
read_liberty sram_slow_1p08V_125C.lib
read_verilog pulse.v
link_design pulse
create_clock -name clk -period 10 -waveform [list 0 $::env(HIGH_NS)] [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_transition 0.05 [get_ports clk]
set_input_delay -clock clk 2 [get_ports addr*]
set_output_delay -clock clk 2 [get_ports dout*]
report_checks -path_delay min_max
report_check_types -min_pulse_width
TCL
for high in 5.00 0.30; do
  log="pulse-$high.log"
  HIGH_NS=$high openroad -no_splash -exit pulse.tcl > "$log" 2>&1
  verdict='(MET)'
  if [[ $high == 0.30 ]]; then verdict='(VIOLATED)'; fi
  awk -v width="$high" -v verdict="$verdict" '
    /^Path Type:/ { path = $3 }
    /slack \(MET\)/ { met[path] = 1; print path " data slack (ns): " $1 }
    $1 == "bank/A_CLK" && $2 == "(high)" && $3 == 0.40 && $4 == width && $6 == verdict {
      print $0; found = 1
    }
    END {
      if (!met["min"] || !met["max"] || !found) {
        print "missing expected data or pulse-width check in " FILENAME > "/dev/stderr"
        exit 1
      }
    }
  ' "$log"
done

echo "== slow SRAM output load control"
cat > sram_output.v <<'V'
module sram_output(input clk, input [7:0] addr, input bank_sel, output dout);
  wire [31:0] data;
  pulse source(.clk(clk), .addr(addr), .dout(data));
  sg13g2_mux2_1 mux(.A0(data[0]), .A1(data[1]), .S(bank_sel), .X(dout));
endmodule
V
cat > sram_output.tcl <<'TCL'
read_lef sg13g2_tech.lef
read_lef sg13g2_stdcell.lef
read_lef sram.lef
read_liberty std_slow_1p08V_125C.lib
read_liberty sram_slow_1p08V_125C.lib
read_verilog pulse.v
read_verilog sram_output.v
link_design sram_output
create_clock -name clk -period 10 -waveform {0 5} [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_transition 0.05 [all_inputs]
set_clock_uncertainty -setup 0.20 [get_clocks clk]
set_clock_uncertainty -hold 0.05 [get_clocks clk]
set_input_delay -clock clk 2 [get_ports {addr* bank_sel}]
set_output_delay -clock clk 2 [get_ports dout]
# Both Liberty files express capacitance in pF.
set_load $::env(OUTPUT_LOAD_PF) [get_ports dout]
report_checks -from [get_clocks clk] -to [get_ports dout] -path_delay max -digits 3
TCL
for load in 0.00 0.30; do
  OUTPUT_LOAD_PF=$load openroad -no_splash -exit sram_output.tcl > "load-$load.log" 2>&1
done
awk '
  /^Startpoint: source\/bank / { sram_path[FILENAME] = 1 }
  /slack \((MET|VIOLATED)\)/ && $1 ~ /^-?[0-9]+\.[0-9]+$/ { slack[FILENAME] = $1 }
  END {
    if (!sram_path[ARGV[1]] || !sram_path[ARGV[2]] ||
        !(ARGV[1] in slack) || !(ARGV[2] in slack) ||
        slack[ARGV[2]] < 0 || slack[ARGV[2]] >= slack[ARGV[1]]) {
      print "expected positive SRAM output setup slack to decrease under load" > "/dev/stderr"
      exit 1
    }
    print "0.00 pF output load: setup slack (ns): " slack[ARGV[1]]
    print "0.30 pF output load: setup slack (ns): " slack[ARGV[2]]
  }
' load-0.00.log load-0.30.log
