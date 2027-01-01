#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Map and prove dsp_chain. Run from a clean checkout as described in README.md."""

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import equiv

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "rtl"), str(REPO / "layout")]
from build import UPSTREAM_HEAD, build
from toolchain_pin import check_klt

PDK = "e73adb4045731ddec21634146d536380057f6a26"
CORNER = "slow_1p08V_125C"
MACRO = equiv.MACRO
VIEWS = {
    f"sg13g2_stdcell/lib/sg13g2_stdcell_{CORNER}.lib":
        "1ac6a0301184b3a8aa1a4a01910967f624c8e869517777f529985f11f04588c3",
    f"sg13g2_sram/lib/{MACRO}_{CORNER}.lib":
        "357710ff1d4cb5d0f84264a7d07d3473ee584441cab363314cf70529912028e4",
    f"sg13g2_sram/lef/{MACRO}.lef":
        "5d6da80c6cb9266cdc2810695899a068f93bdfcd819f7cb4bef5320ed0eb2598",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def stage_views(work, pdk_root):
    # klt detects the variant by libs.tech. Only these three libs.ref files
    # participate in synthesis, inventory and proof.
    (work / "pdk/ihp-sg13g2/libs.tech").mkdir(parents=True)
    paths = []
    for name, digest in VIEWS.items():
        relative = Path("ihp-sg13g2/libs.ref") / name
        path = Path("pdk") / relative
        out = work / path
        out.parent.mkdir(parents=True, exist_ok=True)
        if pdk_root:
            shutil.copyfile(pdk_root / relative, out)
        else:
            url = f"https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{PDK}/{relative}"
            with urllib.request.urlopen(url, timeout=90) as response, out.open("wb") as dest:
                shutil.copyfileobj(response, dest)
        if sha(out) != digest:
            raise ValueError(f"wrong PDK file: {relative}")
        paths.append(str(path))
    return paths


def synthesize(work, sources, sram, lef):
    pin = check_klt()
    # Remove unused frontend temporaries (e.g. FIR loop counters) before
    # requesting one physical flip-flop per independently stored RTL bit.
    equiv.yosys(work, "elaborate", [f"read_liberty -lib {sram}",
                                    "read_verilog -sv " + " ".join(sources),
                                    "hierarchy -check -top dsp_chain", "proc", "opt",
                                    "memory", "opt", "check -assert -noinit",
                                    "write_verilog -noattr elaborated.v"])
    request = {
        "sources": ["elaborated.v"], "hdl_toplevel": "dsp_chain",
        "synthesis": {"preserve_state": True},
        "pdk": {"cell_library": "sg13g2_stdcell", "corner": CORNER},
        "constraints": {"clock_period_ns": 10},
        "macros": [{"lef": lef, "lib": {CORNER: sram}}],
    }
    save(work / "synth.json", request)
    with (work / "synthesis.json").open("w") as result:
        subprocess.run(["klt", "synthesize", "synth.json", "--pdk", "ihp-sg13g2",
                        "--pdk-root", str(work / "pdk"), "--yosys-timeout-s", "3600",
                        "--format", "json"], cwd=work, stdout=result, check=True)
    report = json.loads((work / "synthesis.json").read_text())
    if (report["status"] != "ok" or report["structural"]["has_critical"]
            or report["macro_instance_counts_by_type"] != {MACRO: 2}
            or report["sources_unused"] or report["provenance"]["klt_git_commit"] != pin
            or report["synthesis"].get("preserve_state") is not True):
        raise ValueError("synthesis failed inventory, source or tool pin check; see synthesis.json")
    run = work / ".klt/synthesize" / report["run_id"]
    shutil.copyfile(run / "dsp_chain_synth.v", work / "dsp_chain.v")
    if report["netlist_sha256"] != sha(work / "dsp_chain.v"):
        raise ValueError("klt output digest differs from synthesis.json")
    return report


def inventory(work, std, sram):
    equiv.yosys(work, "inventory", [
        f"read_liberty -lib {std}", f"read_liberty -lib {sram}", "read_verilog dsp_chain.v",
        "hierarchy -check -top dsp_chain", "flatten -noscopeinfo", "check -assert -mapped",
        f"tee -q -o inventory.json stat -json -top dsp_chain -liberty {std}",
    ])
    stats = json.loads((work / "inventory.json").read_text())["design"]
    counts = stats["num_cells_by_type"]
    if (counts.get(MACRO) != 2 or stats["num_memories"] or stats["num_processes"]
            or any(k != MACRO and not k.startswith("sg13g2_") for k in counts)
            or stats["num_cells"] != sum(counts.values())):
        raise ValueError(f"unexpected mapped inventory: {counts}")
    return stats


def corrupt(work):
    # Change just bank 1's BIST enable, including when klt renumbers its tie.
    pat = rf"({MACRO}\s+\\g_bank\[1\]\.u_ram\s*\([^;]*?\.A_BIST_EN\()([^)]+)(\))"
    original = (work / "dsp_chain.v").read_text()
    hits = list(re.finditer(pat, original))
    if len(hits) != 1:
        raise ValueError("expected one bank 1 BIST enable connection")
    hit, = hits
    (work / "mutant.v").write_text(original[:hit.start(2)] + "1'b1" + original[hit.end(2):])
    return {"instance": equiv.BANKS[1], "pin": "A_BIST_EN", "old": hit[2], "new": "1'b1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("work", type=Path, help="new or empty output directory")
    parser.add_argument("--pdk-root", type=Path, help="copy the three pinned views locally")
    parser.add_argument("--netlist", type=Path, help="re-prove an existing mapped dsp_chain.v")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()):
        parser.error(f"output directory must be empty: {work}")
    if subprocess.check_output(["git", "status", "--porcelain", "--", "rtl"], cwd=REPO):
        parser.error("local RTL differs from the recorded Git source")
    start = time.monotonic()
    sources = [p.relative_to(work).as_posix() for p in build(args.upstream, work / "rtl")]
    std, sram, lef = stage_views(work, args.pdk_root)
    synthesis = None
    if args.netlist:
        shutil.copyfile(args.netlist, work / "dsp_chain.v")
    else:
        synthesis = synthesize(work, sources, sram, lef)
    stats = inventory(work, std, sram)
    if synthesis and (stats["num_cells_by_type"] != synthesis["instance_counts_by_type"]
                      or abs(synthesis["area_um2"] - stats["area"]) > 1e-4):
        raise ValueError("mapped netlist readback disagrees with synthesis")
    size = re.findall(r"^\s*SIZE ([\d.]+) BY ([\d.]+) ;", (work / lef).read_text(), re.M)
    (width, height), = size
    summary = {
        "repository": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
        "rtl_tree": subprocess.check_output(["git", "rev-parse", "HEAD:rtl"], cwd=REPO, text=True).strip(),
        "upstream": UPSTREAM_HEAD, "pdk": PDK, "view_sha256": VIEWS, "corner": CORNER,
        "source_sha256": {s: sha(work / s) for s in sources},
        "tools": {"python": platform.python_version(),
                  "yosys": subprocess.check_output(["yosys", "-V"], text=True).strip(),
                  "abc": subprocess.check_output(["yosys-abc", "-c", "version"], text=True).splitlines()[-1],
                  "abc_binary_sha256": sha(Path(shutil.which("yosys-abc")))},
        "netlist_sha256": sha(work / "dsp_chain.v"),
        "instance_counts": stats["num_cells_by_type"], "stdcell_count": stats["num_cells"] - 2,
        "stdcell_area_um2": stats["area"], "sram_size_um": [float(width), float(height)],
        "area_per_sram_um2": round(float(width) * float(height), 6),
    }
    if synthesis:
        summary["elaborated_sha256"] = sha(work / "elaborated.v")
        summary["tools"].update({k: synthesis["provenance"][k] for k in
                                 ("klt_version", "klt_git_commit", "klayout_version")})
    flops = stats["num_cells_by_type"]["sg13g2_dfrbpq_1"]
    equiv.lower_rtl(work, sources, sram)
    summary["nominal"] = equiv.prove(work, std, sram, "dsp_chain.v", flops)
    summary["change"] = corrupt(work)
    summary["mutant_sha256"] = sha(work / "mutant.v")
    summary["mutation"] = equiv.prove(work, std, sram, "mutant.v", flops)
    summary["elapsed_seconds"] = round(time.monotonic() - start, 2)
    save(work / "result.json", summary)
    print(f"Proven {summary['netlist_sha256']}; mutation detected. Evidence: {work / 'result.json'}")


if __name__ == "__main__":
    main()
