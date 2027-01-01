#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Place, route and time dsp_chain. Run from a clean checkout as described in README.md."""

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FLOW = REPO / "flow"
sys.path.insert(0, str(REPO / "layout"))
import sram_power
from toolchain_pin import check_klt

PDK = "e73adb4045731ddec21634146d536380057f6a26"
TOP = "dsp_chain"
MACRO = "RM_IHPSG13_1P_256x48_c2_bm_bist"
NETLIST_GZ = FLOW / "results/20270101/dsp_chain.v.gz"
NETLIST_SHA = (FLOW / "results/20270101/netlist.sha256").read_text().split()[0]
# Standard-cell corner -> SRAM Liberty view. Fast pairs -40 C cells with the
# PDK's only fast SRAM view (-55 C); spec/target-spec.md keeps that corner open.
CORNERS = {"slow_1p08V_125C": "slow_1p08V_125C", "typ_1p20V_25C": "typ_1p20V_25C",
           "fast_1p32V_m40C": "fast_1p32V_m55C"}
CELLS, SRAM, TECH = "sg13g2_stdcell", "sg13g2_sram", "ihp-sg13g2/libs.tech"
# SHA-256 of every PDK view the run reads, at IHP-Open-PDK commit PDK.
VIEWS = {
    f"ihp-sg13g2/libs.ref/{CELLS}/lef/sg13g2_tech.lef":
        "fb6f0aa5647efc822ad6551a11b57002a278d7d3f98ac20a12cb9f7a65e81d2d",
    f"ihp-sg13g2/libs.ref/{CELLS}/lef/sg13g2_stdcell.lef":
        "c9bbc02d0c2cba3b15cd89a208750d25de882f02a2927ae78ba6422109fb01d0",
    f"ihp-sg13g2/libs.ref/{CELLS}/lib/sg13g2_stdcell_slow_1p08V_125C.lib":
        "1ac6a0301184b3a8aa1a4a01910967f624c8e869517777f529985f11f04588c3",
    f"ihp-sg13g2/libs.ref/{CELLS}/lib/sg13g2_stdcell_typ_1p20V_25C.lib":
        "7677a8918689f452e80405ad16a83e744709342574f2aedcc507c2758986b396",
    f"ihp-sg13g2/libs.ref/{CELLS}/lib/sg13g2_stdcell_fast_1p32V_m40C.lib":
        "f191a3132d0f2f59ca2721884cdb1d8360c8fbf3e0012056af62583dd69ae701",
    f"ihp-sg13g2/libs.ref/{CELLS}/gds/sg13g2_stdcell.gds":
        "ab9f2802c78935d4463093c24860f9d3f244057a839179fb19fc0243a18cf3f4",
    f"ihp-sg13g2/libs.ref/{SRAM}/lef/{MACRO}.lef":
        "5d6da80c6cb9266cdc2810695899a068f93bdfcd819f7cb4bef5320ed0eb2598",
    f"ihp-sg13g2/libs.ref/{SRAM}/lib/{MACRO}_slow_1p08V_125C.lib":
        "357710ff1d4cb5d0f84264a7d07d3473ee584441cab363314cf70529912028e4",
    f"ihp-sg13g2/libs.ref/{SRAM}/lib/{MACRO}_typ_1p20V_25C.lib":
        "59039d282bd8120b718877303c6dd4db6e37dd3199f647349862f04269b7a5cc",
    f"ihp-sg13g2/libs.ref/{SRAM}/lib/{MACRO}_fast_1p32V_m55C.lib":
        "c6d26a426c327bef1675813060235052302f7dd714af1ea5e6578d8208e2de4c",
    f"ihp-sg13g2/libs.ref/{SRAM}/gds/{MACRO}.gds":
        "2b99aab0f9c140959455b56e9a5da2f639f8525286f2b82cf1ab597f27e6213b",
    f"{TECH}/librelane/openrcx/IHP_rcx_patterns.rules":
        "ffda02d57a6ecb39b02268be9511d89ef072911f17bd2dcd095f3f3cbeb5a905",
    f"{TECH}/klayout/tech/sg13g2.map":
        "7a359ddacd8f4517b5986e6cc46c436ba2232aaf6951f7d0f2849c920f338207",
    f"{TECH}/klayout/tech/sg13g2.lyt":
        "a366de210602b93ffa1e48fd83abfd8b8247c63af545f08180387f53fc09fe1b",
}

# Floorplan, in um. CoreSite is 0.48 x 3.78; the core is 5544 sites by 708 rows.
SITE_W, ROW_H = 0.48, 3.78
DIE = (2681.28, 2698.92)
CORE = (10.08, 11.34, 2671.20, 2687.58)
KEEPOUT = 12.0
MACRO_W, MACRO_H = 596.48, 118.78
# Both banks sit under the top core edge in R0, so their Metal2 signal pins
# (bottom edge) face the logic and their vertical Metal4 supply pins cross the
# horizontal Metal5 straps.
MACRO_Y = 2555.28
BANKS = {r"u_fft/u_core/u_ro/g_bank\[0\].u_ram": 690.24,
         r"u_fft/u_core/u_ro/g_bank\[1\].u_ram": 1394.88}


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def run(cmd, log, **kwargs):
    with open(log, "w") as stream:
        return subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, check=False, **kwargs).returncode


def stage_views(work, pdk_root):
    for name, digest in VIEWS.items():
        out = work / "pdk" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        if pdk_root:
            shutil.copyfile(pdk_root / name, out)
        else:
            url = f"https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{PDK}/{name}"
            with urllib.request.urlopen(url, timeout=300) as response, out.open("wb") as dest:
                shutil.copyfileobj(response, dest)
        if sha(out) != digest:
            raise SystemExit(f"wrong PDK file: {name}")


def netlist(work, override):
    out = work / f"{TOP}.v"
    if override:
        shutil.copyfile(override, out)
        return sha(out), False
    with gzip.open(NETLIST_GZ) as source, out.open("wb") as dest:
        shutil.copyfileobj(source, dest)
    if sha(out) != NETLIST_SHA:
        raise SystemExit("mapped netlist differs from flow/results/20270101/netlist.sha256")
    return NETLIST_SHA, True


def rows(work, ref):
    """Cut the CoreSite rows at the SRAM keep-outs so no Metal1 rail crosses a macro."""
    lines = [f"read_lef {ref}/{CELLS}/lef/sg13g2_tech.lef", f"read_lef {ref}/{CELLS}/lef/sg13g2_stdcell.lef",
             f"read_lef {ref}/{SRAM}/lef/{MACRO}.lef", f"read_verilog {TOP}.v", f"link_design {TOP}",
             "initialize_floorplan -die_area {0 0 %s %s} -core_area {%s %s %s %s} -site CoreSite" % (DIE + CORE)]
    lines += [f"place_macro -macro_name {{{name}}} -location {{{x} {MACRO_Y}}} -orientation R0 -exact"
              for name, x in BANKS.items()]
    lines += [f"cut_rows -halo_width_x {KEEPOUT} -halo_width_y {KEEPOUT}", "write_def placed.def"]
    (work / "rows.tcl").write_text("\n".join(lines) + "\n")
    if run(["openroad", "-no_init", "-exit", "rows.tcl"], work / "rows.log", cwd=work):
        raise SystemExit("row floorplan failed; see rows.log")
    keep = {"VERSION", "DIVIDERCHAR", "BUSBITCHARS", "DESIGN", "UNITS", "DIEAREA", "ROW"}
    with (work / "placed.def").open() as placed, (work / "rows.def").open("w") as out:
        out.writelines(line for line in placed if line.partition(" ")[0] in keep)
        out.write("END DESIGN\n")
    (work / "placed.def").unlink()


def request(ref, stage, threads):
    sram = f"{ref}/{SRAM}"
    lib = {cells: f"{sram}/lib/{MACRO}_{view}.lib" for cells, view in CORNERS.items()}
    return {
        "schema": "klt.place_and_route.request/1", "engine": "openroad",
        "hdl_toplevel": TOP, "netlist": f"{TOP}.v",
        "pdk": {"cell_library": CELLS, "corner": "slow_1p08V_125C",
                "repair_corners": ["fast_1p32V_m40C"], "sweep_corners": list(CORNERS)},
        "floorplan": {"method": "def", "def_path": "rows.def"},
        "io": {"layer_h": "Metal3", "layer_v": "Metal2"},
        "constraints": {"clock_port": "clk", "clock_period_ns": 10.0,
                        "clock_uncertainty_ns": {"setup_ns": 0.20, "hold_ns": 0.05},
                        "input_delay_ns": 2.0, "output_delay_ns": 2.0,
                        "input_transition_ns": 0.05, "output_load_pf": 0.30},
        # No "gds": the pinned klt rejects the SRAM stream's empty leaf cells
        # (klayout-tools#12389). merge_sram.py adds the layout after routing.
        "macros": [{"instance": name, "lef": f"{sram}/lef/{MACRO}.lef", "lib": lib, "x_um": x, "y_um": MACRO_Y, "orientation": "R0",
                    "halo": 0, "keepout": KEEPOUT} for name, x in BANKS.items()],
        "power": {
            "power_net": "VDD", "ground_net": "VSS", "require_connected_supplies": True,
            "global_connections": [{"net_role": "power", "pin_pattern": "^(VDD|VDDARRAY)!$"},
                                   {"net_role": "ground", "pin_pattern": "^VSS!$"}],
            # The sg13g2 preset plus Metal4/Metal5: Metal1 rails need a vertical
            # layer below the horizontal Metal5 straps that cross the SRAM pins.
            "straps": [
                {"layer": "Metal1", "width_um": 0.44, "pitch_um": 7.56, "followpins": True},
                {"layer": "Metal4", "width_um": 1.2, "spacing_um": 4, "pitch_um": 75.6, "offset_um": 13.6},
                {"layer": "Metal5", "width_um": 1.2, "spacing_um": 4, "pitch_um": 37.8, "offset_um": 13.6},
                {"layer": "TopMetal1", "width_um": 2.2, "spacing_um": 4, "pitch_um": 75.6, "offset_um": 13.6},
                {"layer": "TopMetal2", "width_um": 2.2, "spacing_um": 4, "pitch_um": 75.6, "offset_um": 13.6},
            ]},
        # Ten repair iterations bound a route that does not converge, so the
        # run still ends with a DEF, a violation count and timing to record.
        "placement_density": 0.5, "route_detailed_iterations": 10,
        "threads": threads, "seed": 1, "target_stage": stage,
        "outputs": {"dir": "par"}, "portable_paths": True,
    }


def special_nets(def_path):
    """Per supply in SPECIALNETS: bound pins, wire segments by layer and shape, vias by lower layer."""
    found, net, inside = {}, None, False
    with open(def_path) as stream:
        for line in stream:
            if line.startswith("SPECIALNETS"):
                inside = True
            elif line.startswith("END SPECIALNETS"):
                break
            elif inside:
                name = re.match(r"\s*- (\S+)", line)
                if name:
                    net = found.setdefault(name[1], {"pins": [], "wires": {}, "vias": {}})
                    net["pins"] += sorted(set(re.findall(r"\( \* (\S+) \)", line)))
                wire = re.search(r"(?:ROUTED|NEW) (\S+) \d+ \+ SHAPE (\w+) \( \S+ \S+ \) (\(|\S+)", line)
                if net and wire:
                    # A second point is a wire segment; a name is a via placed at the first point.
                    kind, key = ("wires", f"{wire[1]}:{wire[2]}") if wire[3] == "(" else ("vias", wire[1])
                    net[kind][key] = net[kind].get(key, 0) + 1
    return found


def sta_ok(code, log, cells):
    """A session passes if it exited 0, reported every section and reached its last line."""
    lines = log.read_text(errors="replace").split("\n") if log.is_file() else []
    last = next((line.strip() for line in reversed(lines) if line.strip()), None)
    return (code == 0 and last == f"Timing reports complete for {cells}"
            and not any("SECTION ERROR" in line for line in lines))


def gates(report, stage):
    """Every pass condition; False or None fails. Checks made after klt are False until they pass."""
    power = report.get("power") or {}
    placed, pins = power.get("placed") or {}, power.get("macro_pg_pins") or {}
    checks = {
        "status_ok": report.get("status") == "ok",
        "stage_reached": report.get("stage_reached") == stage,
        "power.pdn": power.get("pdn") is True,
        "power.global_connect": power.get("global_connect") is True,
        "power.tapless": power.get("tapless") is True,
        "power.tapcell_master_null": "tapcell_master" in power and power["tapcell_master"] is None,
        "power.unconnected_supplies_zero": (power.get("unconnected_supplies") or {}).get("count") == 0,
        "power.crossed_supplies_zero": (power.get("crossed_supplies") or {}).get("count") == 0,
    }
    if stage == "route":
        complete = (report.get("congestion") or {}).get("completeness") or {}
        checks.update({
            "route_drc_violation_count_zero": report.get("route_drc_violation_count") == 0,
            "unrouted_net_count_zero": complete.get("unrouted_net_count") == 0,
            "pin_connectivity_open_nets_empty": (complete.get("pin_connectivity") or {}).get("open_nets") == [],
            "power.placed.status_complete": placed.get("status") == "complete",
            "power.placed.fillers_positive": (placed.get("fillers") or 0) > 0,
            "power.macro_pg_pins.status_measured": pins.get("status") == "measured",
            "power.macro_pg_pins.untouched_empty": pins.get("untouched") == [],
            # main() sets these from files that a failed step may not have written.
            "final_gds_has_both_sram_layouts": False,
            "sram_supply_figures_reached": False,
            "sram_supply_open_control_fails": False,
            "spef_written": False,
            **{f"sta.{cells}": False for cells in CORNERS},
        })
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new or empty output directory")
    parser.add_argument("--stage", choices=("floorplan", "route"), default="route")
    parser.add_argument("--threads", default="max", help="OpenROAD threads: an integer or max")
    parser.add_argument("--pdk-root", type=Path, help="copy the pinned views from a local IHP-Open-PDK tree")
    parser.add_argument("--netlist", type=Path, help="harness check on another dsp_chain netlist; not evidence")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()):
        parser.error(f"output directory must be empty: {work}")
    threads = args.threads if args.threads == "max" else int(args.threads)
    start = time.monotonic()
    evidence = work / "evidence"
    evidence.mkdir()

    pin = check_klt()
    digest, recorded = netlist(work, args.netlist)
    stage_views(work, args.pdk_root)
    ref = "pdk/ihp-sg13g2/libs.ref"
    rows(work, ref)
    save(work / "par.json", request(ref, args.stage, threads))
    summary = {
        # A fleet job runs from an archive with a synthetic HEAD and exports the real commit.
        "repository": os.environ.get("RS_COMMIT") or subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
        "netlist_sha256": digest, "netlist_is_recorded_mapping": recorded,
        "pdk": PDK, "view_sha256": VIEWS, "klt_git_commit": pin,
        "openroad": subprocess.check_output(["openroad", "-version"], text=True).strip(),
        "target_stage": args.stage, "rows_def_sha256": sha(work / "rows.def"),
        "request_sha256": sha(work / "par.json"),
    }
    for name in ("par.json", "rows.def", "rows.tcl", "rows.log"):
        shutil.copyfile(work / name, evidence / name)
    save(evidence / "summary.json", summary)

    with (evidence / "par-response.json").open("w") as out, (evidence / "par-stderr.log").open("w") as err:
        code = subprocess.run(["klt", "place-and-route", "par.json", "--pdk", "ihp-sg13g2", "--pdk-root", "pdk",
                               "--format", "json"], cwd=work, stdout=out, stderr=err, check=False).returncode
    summary["klt_exit_code"] = code
    try:
        report = json.loads((evidence / "par-response.json").read_text())
    except ValueError:
        report = {}
    summary["gates"] = gates(report, args.stage)
    summary["route"] = {key: report.get(key) for key in (
        "status", "stage_reached", "route_drc_violation_count", "antenna_violation_count",
        "die_area_um2", "core_area_um2", "utilization_pct", "wirelength_um", "warnings", "error")}
    complete = (report.get("congestion") or {}).get("completeness") or {}
    audit = complete.get("pin_connectivity") or {}
    summary["route"]["completeness"] = {key: complete.get(key) for key in (
        "signal_net_count", "unrouted_net_count", "abutted_net_count", "partially_routed_net_count")}
    summary["route"]["detailed_route"] = (report.get("congestion") or {}).get("detailed_route")
    # Checks the run did not make. No density fill is inserted, so the
    # extracted parasitics behind the timing reports exclude fill.
    summary["skipped_checks"] = {
        "lef_rule_coverage": report.get("lef_rule_coverage"), "coverage": report.get("coverage"),
        "min_area_repair": report.get("min_area_repair"),
        "macro_pg_pins": (report.get("power") or {}).get("macro_pg_pins"),
        # "unchecked" means the pin audit could not compare every net; the
        # response lists the unresolved terminals.
        "pin_connectivity": {"status": audit.get("status"), "reason": audit.get("reason"),
                             "checked_net_count": audit.get("checked_net_count"),
                             "unresolved_net_count": len(audit.get("unresolved_nets") or [])},
    }
    summary["parasitics_include_fill"] = False
    summary["elapsed_seconds"] = round(time.monotonic() - start, 2)
    save(evidence / "summary.json", summary)

    # Keep what the run produced even when a gate fails: every miss is recorded.
    par = work / "par"
    artifacts = {}
    for key, suffix in (("def_path", "def"), ("gds_path", "gds"), ("verilog_path", "v")):
        # An error envelope names no files; the stage directory still has them.
        path = report.get(key) if isinstance(report.get(key), str) else par / f"{TOP}.{suffix}"
        if Path(path).is_file():
            artifacts[key] = Path(path)
    if "gds_path" in artifacts:
        final = par / f"{TOP}.final.gds"
        python = Path(shutil.which("klt")).parent / "python"
        merge = subprocess.run([str(python), str(FLOW / "merge_sram.py"), str(artifacts.pop("gds_path")),
                                str(work / ref / SRAM / "gds" / f"{MACRO}.gds"), str(final), MACRO, TOP],
                               capture_output=True, text=True, check=False)
        (evidence / "merge-sram.log").write_text(merge.stdout + merge.stderr)
        if merge.returncode == 0:
            summary["sram_layout"] = json.loads(merge.stdout)
            summary["gates"]["final_gds_has_both_sram_layouts"] = summary["sram_layout"]["instances"] == len(BANKS)
            artifacts["gds_path"] = final
    if "def_path" in artifacts:
        summary["special_nets"] = special_nets(artifacts["def_path"])
        pins = sram_power.audit(artifacts["def_path"], work / ref / SRAM / "lef" / f"{MACRO}.lef",
                                {"POWER": "VDD", "GROUND": "VSS"})
        control = sram_power.audit(artifacts["def_path"], work / ref / SRAM / "lef" / f"{MACRO}.lef",
                                   {"POWER": "VDD", "GROUND": "VSS"}, f"{next(iter(BANKS))}:VDDARRAY!")
        save(evidence / "sram-power.json", {"audit": pins, "open_control": control})
        summary["gates"]["sram_supply_figures_reached"] = pins["all_figures_reached"] and pins["instances"] == len(BANKS)
        summary["gates"]["sram_supply_open_control_fails"] = not control["all_figures_reached"]
    odb = par / f"{TOP}_route.odb"
    if args.stage == "route" and odb.is_file():
        timing = evidence / "timing"
        timing.mkdir()
        for name in ("dsp_chain.sdc", "sta.tcl"):
            shutil.copyfile(FLOW / name, timing / name)
        sta_threads = [] if threads == "max" else ["-threads", str(threads)]
        spef = f"par/{TOP}.rcx.spef"
        for cells, view in CORNERS.items():
            # Relative paths and a generated wrapper: a containerized openroad
            # sees only the run directory and may not inherit the environment.
            (timing / f"{cells}.tcl").write_text(
                f"set cells {cells}\nset sram_view {view}\nset macro {MACRO}\nset pdk pdk/ihp-sg13g2\n"
                f"set odb par/{TOP}_route.odb\nset spef {spef}\nset sdc evidence/timing/dsp_chain.sdc\n"
                "source evidence/timing/sta.tcl\n")
            status = run(["openroad", "-no_init", "-exit", *sta_threads, f"evidence/timing/{cells}.tcl"],
                         timing / f"{cells}.log", cwd=work)
            summary.setdefault("sta_exit_code", {})[cells] = status
            summary["gates"][f"sta.{cells}"] = sta_ok(status, timing / f"{cells}.log", cells)
        if (work / spef).is_file():
            artifacts["spef_path"] = work / spef
            summary["gates"]["spef_written"] = (work / spef).stat().st_size > 0
    summary["artifacts"] = {}
    for key, path in artifacts.items():
        packed = evidence / (path.name + ".gz")
        with path.open("rb") as source, gzip.GzipFile(packed, "wb", mtime=0) as dest:
            shutil.copyfileobj(source, dest)
        summary["artifacts"][key] = {"file": packed.name, "sha256": sha(path), "gz_sha256": sha(packed),
                                     "bytes": path.stat().st_size}
    for extra in sorted(par.glob("*.log")) + sorted(par.glob("*.rpt")) + sorted(par.glob("*metrics*.json")):
        shutil.copyfile(extra, evidence / extra.name)
    summary["elapsed_seconds"] = round(time.monotonic() - start, 2)
    save(evidence / "summary.json", summary)
    failed = sorted(name for name, ok in summary["gates"].items() if not ok)
    if failed or code:
        raise SystemExit(f"klt exit {code}; failed gates: {', '.join(failed) or 'none'}. See {evidence}")
    print(f"{args.stage} gates passed. Evidence: {evidence}")


if __name__ == "__main__":
    main()
