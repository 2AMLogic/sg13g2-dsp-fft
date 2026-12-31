#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run after run.sh: signoff_controls.sh <run.sh work dir>
# Requires klt, Python with klayout.db, standalone KLayout, jq and OpenROAD.
# Reduced fixtures for the DRC, ERC and timing checks in DR-0001.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$1"
export DR0001_SRAM_LIBERTY=sram_slow_1p08V_125C.lib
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
read_liberty $::env(DR0001_SRAM_LIBERTY)
read_verilog pulse.v
link_design pulse
create_clock -name clk -period 10 -waveform [list 0 $::env(HIGH_NS)] [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_transition 0.05 [get_ports clk]
set_input_delay -clock clk 2 [get_ports addr*]
set_output_delay -clock clk 2 [get_ports dout*]
report_checks -path_delay min_max
report_check_types -min_pulse_width
report_check_types -min_period -digits 3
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

echo "== SRAM minimum-period coverage"
for corner in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m55C; do
  lib="sram_$corner.lib"
  test -s "$lib"
  if grep -En '\b(min_period|minimum_period)\b' "$lib"; then
    echo "minimum-period coverage changed in $lib; review the new limit" >&2
    exit 1
  fi
  echo "$corner: no minimum-period limit in Liberty"
done
awk '
  $1 == "bank/A_CLK" && $2 ~ /^[0-9]/ { unexpected = 1 }
  END { exit unexpected }
' pulse-5.00.log

# Synthetic limits exercise the STA reporting path for both verdicts.
for minimum in 9.500 10.500; do
  sed "/pin(A_CLK)[[:space:]]*{/a\\        min_period : $minimum;" \
    "$DR0001_SRAM_LIBERTY" > period-control.lib
  log="period-$minimum.log"
  DR0001_SRAM_LIBERTY=period-control.lib HIGH_NS=5.00 \
    openroad -no_splash -exit pulse.tcl > "$log" 2>&1
  awk -v minimum="$minimum" '
    /^Path Type:/ { path = $3 }
    /slack \(MET\)/ { met[path] = 1 }
    $1 == "bank/A_CLK" && $2 == "(high)" && $6 == "(MET)" { pulse = 1 }
    $1 == "bank/A_CLK" && $2 == 10 && $3 == minimum &&
        $4 == 10 - minimum && $5 == (10 >= minimum ? "(MET)" : "(VIOLATED)") {
      period = 1
      print "delivered " $2 " ns, required " $3 " ns, slack " $4 " ns " $5
    }
    END {
      if (!met["min"] || !met["max"] || !pulse || !period) {
        print "missing expected data, pulse-width or period check in " FILENAME > "/dev/stderr"
        exit 1
      }
    }
  ' "$log"
done

echo "== slow SRAM output load control"
cat > sram_output_template.v <<'V'
module sram_output(input clk, input [7:0] addr, input bank_sel, output dout);
  wire [31:0] data;
  pulse source(.clk(clk), .addr(addr), .dout(data));
  OUTPUT_MUX mux(.A0(data[0]), .A1(data[1]), .S(bank_sel), .X(dout));
endmodule
V
cat > sram_output.tcl <<'TCL'
read_lef sg13g2_tech.lef
read_lef sg13g2_stdcell.lef
read_lef sram.lef
read_liberty std_slow_1p08V_125C.lib
read_liberty $::env(DR0001_SRAM_LIBERTY)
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
# Both Liberty files express capacitance in pF. Any illustrative parasitic
# load is lumped onto the port; this fixture has no routed net.
set_load $::env(OUTPUT_LOAD_PF) [get_ports dout]
report_checks -from [get_clocks clk] -to [get_ports dout] -path_delay min_max -digits 3
report_check_types -max_capacitance -net [get_nets dout] -format end -digits 3
TCL
# An illustrative 0.03 pF of additional load must break the minimum-size
# mux's capacitance limit while both data checks still pass.
output_load() {
  local drive=$1 load=$2 limit=$3 cap_slack=$4 log
  log="load-mux2_${drive}-$load.log"
  sed "s/OUTPUT_MUX/sg13g2_mux2_$drive/" sram_output_template.v > sram_output.v
  OUTPUT_LOAD_PF=$load openroad -no_splash -exit sram_output.tcl > "$log" 2>&1
  awk -v load="$load" -v limit="$limit" -v cap_slack="$cap_slack" -v drive="$drive" '
    /^Startpoint:/ { from_sram = $2 == "source/bank" }
    /^Path Type:/ { path = $3 }
    /slack \(MET\)/ && (path == "min" || from_sram) && $1 ~ /^[0-9]+\.[0-9]+$/ {
      timing[path] = $1
    }
    $1 == "mux/X" && $2 == limit && $3 == load && $4 == cap_slack &&
        $5 == (cap_slack < 0 ? "(VIOLATED)" : "(MET)") { cap = 1 }
    END {
      if (!("max" in timing) || !("min" in timing) || !cap) {
        print "missing expected SRAM setup, output hold or mux capacitance check in " FILENAME > "/dev/stderr"
        exit 1
      }
      printf "mux2_%s at %s pF: setup %s ns, hold %s ns, capacitance limit %s pF, slack %s pF\n",
             drive, load, timing["max"], timing["min"], limit, cap_slack
    }
  ' "$log"
}
output_load 1 0.00 0.300 0.300
output_load 1 0.30 0.300 0.000
output_load 1 0.33 0.300 -0.030
output_load 2 0.33 0.600 0.270
awk '
  /^Path Type:/ { path = $3 }
  /slack \(MET\)/ && path == "max" { setup[FILENAME] = $1 }
  END {
    if (!(ARGV[1] in setup) || !(ARGV[2] in setup) || setup[ARGV[2]] >= setup[ARGV[1]]) {
      print "expected SRAM setup slack to decrease under load" > "/dev/stderr"
      exit 1
    }
  }
' load-mux2_1-0.00.log load-mux2_1-0.30.log

echo "== SRAM output slew controls"
# Inflate one polarity at a time, leaving A_CLK->A_DOUT delay unchanged.
python3 - <<'PY'
import os
from pathlib import Path
import re

def widen(match):
    entries = match[2].split(",")
    return match[1] + ",".join(["1.5000"] * len(entries))


library = Path(os.environ["DR0001_SRAM_LIBERTY"]).read_text()
for edge in ("rise", "fall"):
    table = rf'(\b{edge}_transition\(SRAM_load_template\)\s*\{{[^}}]*?values\s*\(")([^"]+)'
    mutated, count = re.subn(table, widen, library)
    if count != 1:
        raise SystemExit(f"expected one {edge} output transition table, got {count}")
    Path(f"slew-{edge}.lib").write_text(mutated)
PY
sed 's/OUTPUT_MUX/sg13g2_mux2_2/' sram_output_template.v > sram_output.v
cat > sram_slew.tcl <<'TCL'
source sram_output.tcl
# Use the selected data path for both minimum and maximum reports.
set_case_analysis 0 [get_ports bank_sel]
foreach path {min_rise min_fall max_rise max_fall} {
  puts "SRAM path $path"
  report_checks -from [get_clocks clk] -to [get_ports dout] -path_delay $path -digits 3
}
report_check_types -max_slew -net [get_nets {data[0]}] -format end -digits 3
TCL
OUTPUT_LOAD_PF=0.30 openroad -no_splash -exit sram_slew.tcl > slew-baseline.log 2>&1
for edge in rise fall; do
  DR0001_SRAM_LIBERTY="slew-$edge.lib" OUTPUT_LOAD_PF=0.30 \
    openroad -no_splash -exit sram_slew.tcl > "slew-$edge.log" 2>&1
  awk -v edge="$edge" '
    /^SRAM path / { path = $3; from_sram = 0 }
    /^Startpoint: source\/bank / { from_sram = 1 }
    path != "" && from_sram && /slack \(MET\)/ { slack[FILENAME, path] = $1; path = "" }
    $1 == "source/bank/A_DOUT[0]" { slew[FILENAME] = $3; verdict[FILENAME] = $5 }
    END {
      base = ARGV[1]; mutation = ARGV[2]
      min_path = "min_" edge; max_path = "max_" edge
      if (verdict[base] != "(MET)" || verdict[mutation] != "(VIOLATED)" ||
          slew[mutation] != 1.5 || !((base, min_path) in slack) ||
          slack[mutation, min_path] <= slack[base, min_path] ||
          slack[mutation, max_path] <= 0 || slack[mutation, max_path] >= slack[base, max_path]) {
        print "missing expected SRAM slew violation or downstream timing change for " edge > "/dev/stderr"
        exit 1
      }
      printf "%s mutation: max pin slew %s -> %s ns %s, setup %s -> %s ns, hold %s -> %s ns\n",
             edge, slew[base], slew[mutation], verdict[mutation],
             slack[base, max_path], slack[mutation, max_path],
             slack[base, min_path], slack[mutation, min_path]
    }
  ' slew-baseline.log "slew-$edge.log"
done
