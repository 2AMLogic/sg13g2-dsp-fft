#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# DR-0001 evidence: regenerate the figures in results-*.txt.
# usage: run.sh <sky130-dsp-fft checkout at 8f494934> <empty work dir>
# Needs yosys, openroad, iverilog, python3, curl, and uv (for a throwaway numpy).
# Exploratory: pre-layout, no wire load, no SRAM macro timed in a design. Not signoff.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
up="$(cd "$1" && pwd)"
mkdir -p "$2"; cd "$2"
[ "$(git -C "$up" rev-parse HEAD)" = 8f494934badf32b5900df83c4e80617b8ca66405 ] || { echo "wrong upstream commit" >&2; exit 1; }
base=https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.ref
for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
  curl -sfL -o "std_$c.lib" "$base/sg13g2_stdcell/lib/sg13g2_stdcell_$c.lib"
done
for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m55C; do
  curl -sfL -o "sram_$c.lib" "$base/sg13g2_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_$c.lib"
done
for f in sg13g2_stdcell.lef sg13g2_tech.lef; do curl -sfL -o "$f" "$base/sg13g2_stdcell/lef/$f"; done
curl -sfL -o sram.lef "$base/sg13g2_sram/lef/RM_IHPSG13_1P_256x32_c2_bm_bist.lef"

echo "== tools"; yosys -V; openroad -version
echo "== sqnr (simulated, FFT only)"
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with numpy python -I "$here/sqnr.py" "$up"

(cd "$up" && PYTHONDONTWRITEBYTECODE=1 python3 -m rtl.gen rtl/params/fft256.pipeline4.params "$OLDPWD/p4" >/dev/null)
p1="$up/rtl/generated"
lib=std_slow_1p08V_125C.lib
printf 'set_driving_cell sg13g2_buf_1\nset_load 5\n' > abc.constr

echo "== reorder buffer in SRAM, synchronous read (behavioural, no timing)"
v=https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.ref/sg13g2_sram/verilog
for f in RM_IHPSG13_1P_256x32_c2_bm_bist.v RM_IHPSG13_1P_core_behavioral_bm_bist.v; do curl -sfL -o "$f" "$v/$f"; done
iverilog -g2012 -DFUNCTIONAL -o tb.vvp "$here/sram_reorder_tb.sv" "$up/rtl/generated/fft_reorder.v" RM_IHPSG13_1P_*.v
vvp -n tb.vvp | grep -E '^(frames|PASS)'
if vvp -n tb.vvp +mutate >mutate.log 2>&1; then echo "negative control passed: FAIL" >&2; exit 1; fi
echo "negative control (+mutate) failed as required"

echo "== full FFT, pipeline=1, all flops, flat, mapped with no timing constraint"
yosys -q -l full.log -p "read_verilog -sv $p1/*.v $up/rtl/wrapper/fft256_stream.sv; synth -top fft256_stream -flatten; dfflibmap -liberty $lib; abc -liberty $lib; opt_clean -purge; stat -liberty $lib"
grep -E 'Chip area|of which|sg13g2_dfrbpq_1$' full.log | tail -3

echo "== full FFT, pipeline=4, all flops, flat, mapped with no timing constraint"
yosys -q -l full4.log -p "read_verilog -sv p4/*.v $up/rtl/wrapper/fft256_stream.sv; synth -top fft256_stream -flatten; dfflibmap -liberty $lib; abc -liberty $lib; opt_clean -purge; stat -liberty $lib"
grep -E 'Chip area|of which|sg13g2_dfrbpq_1$' full4.log | tail -3

# block <name> <top> <sources...>
block() {
  local name=$1 top=$2; shift 2
  yosys -q -l "$name.log" -p "read_verilog -sv $*; hierarchy -top $top; synth -top $top -flatten; dfflibmap -liberty $lib; abc -liberty $lib -constr abc.constr -D 10000; hilomap -hicell sg13g2_tiehi L_HI -locell sg13g2_tielo L_LO; opt_clean -purge; stat -liberty $lib; write_verilog -noattr $name.v"
  sed -i 's/ signed / /' "$name.v"   # OpenSTA's netlist reader rejects "signed"
  echo "== block $name"; grep -E 'Chip area|of which' "$name.log" | tail -2
  for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
    cat > sta.tcl <<T
read_lef sg13g2_tech.lef
read_lef sg13g2_stdcell.lef
read_liberty std_$c.lib
read_verilog $name.v
link_design $top
create_clock -period 10 [get_ports clk]
report_checks -path_delay max
report_check_types -max_slew -max_capacitance -violators
T
    openroad -no_splash -exit sta.tcl > "sta_${name}_$c.log" 2>&1
    # Both figures must be numbers: a "No paths found" log is a failure.
    awk -v c="$c" '
      /data arrival time/ && a == "" { a = $1 }
      /slack/ && s == "" { s = $1 }
      END { n = "^-?[0-9]+(\\.[0-9]+)?$"
            if (a !~ n || s !~ n) { print c ": no numeric arrival/slack in " FILENAME > "/dev/stderr"; exit 1 }
            print c " arrival_ns=" a " setup_slack_ns=" s }' "sta_${name}_$c.log"
  done
}
# Compile the probe against a separately elaborated, complete FFT.
compile_address_check() {
  local rtl=$1 stage=$2 probe=$3
  iverilog -g2012 -s twiddle_address_tb -DBLOCK="tw_s$stage" -DROM="u_tw$stage" \
    -o address.vvp "$here/twiddle_address_tb.sv" "$probe" "$rtl"/*.v
}

for pipeline in 1 4; do
  rtl="$p1"
  if [[ $pipeline == 4 ]]; then rtl=p4; fi
  rom_sources=("$rtl/fft_twrom.v" "$rtl/fft_cmul.v" "$rtl/fft_rnd.v")
  block "cm_pipeline$pipeline" cm_top "$here/blocks.v" "${rom_sources[@]}"
  for s in 1 3 5; do
    top="tw_s$s"
    name="${top}_pipeline$pipeline"
    python3 "$here/twiddle_block.py" "$rtl/fft256.v" "$s" > "${name}_rtl.v"
    echo "== address check $name"
    compile_address_check "$rtl" "$s" "${name}_rtl.v"
    vvp -n address.vvp
    block "$name" "$top" "${name}_rtl.v" "${rom_sources[@]}"
  done
done

# Reproduce the previous runner's use of pipeline=1 offsets in pipeline=4.
for s in 3 5; do
  compile_address_check p4 "$s" "tw_s${s}_pipeline1_rtl.v"
  if vvp -n address.vvp > mismatch.log 2>&1; then
    echo "stage $s accepted the other pipeline's decoder" >&2
    exit 1
  fi
  grep -q 'ROM address at phase' mismatch.log
  echo "stage $s: pipeline=1 decoder rejected against pipeline=4 as required"
done
block fir_tap mac_top "$here/blocks.v"
block reorder_flops ro_top "$here/blocks.v" "$p1/fft_reorder.v"

echo "== SRAM 1P 256x32: LEF size (um) and Liberty clk->out / setup table ranges (ns)"
grep -m1 'SIZE ' sram.lef
python3 -I - <<'P'
import re
for c in ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m55C"):
    t = open(f"sram_{c}.lib").read()
    out = [c]
    for kind in ("rising_edge", "setup_rising"):
        vals = []
        for seg in re.split(r"timing_type\s*:\s*", t)[1:]:
            if seg.strip('"').startswith(kind):
                for v in re.findall(r'(?:cell_rise|cell_fall|rise_constraint|fall_constraint)[^{]*\{[^}]*?values\s*\(([^)]*)\)', seg):
                    vals += [float(x) for x in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", v)]
        out.append(f"{kind}={min(vals):.3f}..{max(vals):.3f}")
    print(*out)
P
