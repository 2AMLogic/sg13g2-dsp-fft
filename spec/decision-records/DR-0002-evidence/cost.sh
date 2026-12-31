#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# DR-0002 evidence: cost of four fraction bits, next to the pinned 16-bit FFT.
# usage: cost.sh <sky130-dsp-fft checkout at 8f494934> <empty work dir>
# Needs yosys, openroad, iverilog, python3 and curl.
# Exploratory, as DR-0001's run.sh: pre-layout, no wire load. Not signoff.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
old="$repo/spec/decision-records/DR-0001-evidence"
up="$(cd "$1" && pwd)"
mkdir -p "$2"; cd "$2"
[ "$(git -C "$up" rev-parse HEAD)" = 8f494934badf32b5900df83c4e80617b8ca66405 ] || { echo "wrong upstream commit" >&2; exit 1; }
base=https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.ref
for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
  curl -sfL -o "std_$c.lib" "$base/sg13g2_stdcell/lib/sg13g2_stdcell_$c.lib"
done
for f in sg13g2_stdcell.lef sg13g2_tech.lef; do curl -sfL -o "$f" "$base/sg13g2_stdcell/lef/$f"; done
for m in 256x32 256x48; do
  curl -sfL -o "sram_$m.lef" "$base/sg13g2_sram/lef/RM_IHPSG13_1P_${m}_c2_bm_bist.lef"
  for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m55C; do
    curl -sfL -o "sram_${m}_$c.lib" "$base/sg13g2_sram/lib/RM_IHPSG13_1P_${m}_c2_bm_bist_$c.lib"
  done
done
for f in RM_IHPSG13_1P_256x48_c2_bm_bist.v RM_IHPSG13_1P_core_behavioral_bm_bist.v; do
  curl -sfL -o "$f" "$base/sg13g2_sram/verilog/$f"
done
export PYTHONDONTWRITEBYTECODE=1
(cd "$up" && python3 -m rtl.gen rtl/params/fft256.pipeline4.params "$OLDPWD/p16" >/dev/null &&
  python3 -m rtl.gen "$repo/rtl/params/fft256.pipeline4.q4.params" "$OLDPWD/p20" >/dev/null)
sed 's/\[15:0\]/[19:0]/g' "$up/rtl/wrapper/fft256_stream.sv" > wrap20.sv
cp "$up/rtl/wrapper/fft256_stream.sv" wrap16.sv
lib=std_slow_1p08V_125C.lib
printf 'set_driving_cell sg13g2_buf_1\nset_load 5\n' > abc.constr
echo "== tools"; yosys -V; openroad -version

echo "== reorder buffer, 20-bit I/Q in two 256x48 macros (behavioural, no timing)"
iverilog -g2012 -DFUNCTIONAL -DQ4 -o tb.vvp "$old/sram_reorder_tb.sv" p20/fft_reorder.v RM_IHPSG13_1P_*.v
vvp -n tb.vvp | grep -E '^(frames|PASS)'
if vvp -n tb.vvp +mutate >mutate.log 2>&1; then echo "negative control passed: FAIL" >&2; exit 1; fi
echo "negative control (+mutate) failed as required"

for w in 16 20; do
  echo "== full FFT, $w-bit, all flops, flat, mapped with no timing constraint"
  yosys -q -l "full$w.log" -p "read_verilog -sv p$w/*.v wrap$w.sv; synth -top fft256_stream -flatten; dfflibmap -liberty $lib; abc -liberty $lib; opt_clean -purge; stat -liberty $lib"
  grep -E 'Chip area|of which|sg13g2_dfrbpq_1$' "full$w.log" | tail -3
done

for w in 16 20; do
  for s in 1 3 5; do
    top="tw_s$s"; name="${top}_$w"
    python3 "$old/twiddle_block.py" "p$w/fft256.v" "$s" > "${name}_rtl.v"
    iverilog -g2012 -s twiddle_address_tb -DBLOCK="$top" -DROM="u_tw$s" \
      -o address.vvp "$old/twiddle_address_tb.sv" "${name}_rtl.v" "p$w"/*.v 2>address.log
    echo "== $w-bit $top"; vvp -n address.vvp
    yosys -q -l "$name.log" -p "read_verilog -sv ${name}_rtl.v p$w/fft_twrom.v p$w/fft_cmul.v p$w/fft_rnd.v; hierarchy -top $top; synth -top $top -flatten; dfflibmap -liberty $lib; abc -liberty $lib -constr abc.constr -D 10000; hilomap -hicell sg13g2_tiehi L_HI -locell sg13g2_tielo L_LO; opt_clean -purge; stat -liberty $lib; write_verilog -noattr $name.v"
    sed -i 's/ signed / /' "$name.v"
    grep -E 'Chip area' "$name.log" | tail -1
    for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
      cat > sta.tcl <<T
read_lef sg13g2_tech.lef
read_lef sg13g2_stdcell.lef
read_liberty std_$c.lib
read_verilog $name.v
link_design $top
create_clock -period 10 [get_ports clk]
report_checks -path_delay max
T
      openroad -no_splash -exit sta.tcl > "sta_${name}_$c.log" 2>&1
      awk -v c="$c" '
        /data arrival time/ && a == "" { a = $1 }
        /slack/ && s == "" { s = $1 }
        END { n = "^-?[0-9]+(\\.[0-9]+)?$"
              if (a !~ n || s !~ n) { print c ": no numeric arrival/slack" > "/dev/stderr"; exit 1 }
              print c " arrival_ns=" a " setup_slack_ns=" s }' "sta_${name}_$c.log"
    done
  done
done

echo "== SRAM macros: LEF size (um) and Liberty clk->out / setup table ranges (ns)"
python3 -I - <<'P'
import re
for m in ("256x32", "256x48"):
    print(m, re.search(r"SIZE [^;]*", open(f"sram_{m}.lef").read())[0])
    for c in ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m55C"):
        t = open(f"sram_{m}_{c}.lib").read()
        out = [m, c]
        for kind in ("rising_edge", "setup_rising"):
            vals = []
            for seg in re.split(r"timing_type\s*:\s*", t)[1:]:
                if seg.strip('"').startswith(kind):
                    for v in re.findall(r'(?:cell_rise|cell_fall|rise_constraint|fall_constraint)[^{]*\{[^}]*?values\s*\(([^)]*)\)', seg):
                        vals += [float(x) for x in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", v)]
            out.append(f"{kind}={min(vals):.3f}..{max(vals):.3f}")
        print(*out)
P
