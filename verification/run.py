#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run every production RTL check (see verification/README.md).

usage: uv run --no-project --python 3.12 --with numpy==2.6.0 --with cocotb==2.0.1 \\
           python verification/run.py UPSTREAM WORK [--jobs 2] [--sram-dir DIR]

Exit status is nonzero if the upstream revision or an SRAM model is not the
pinned one, any nominal check fails, any negative control does not fail as
required, or a binding SQNR figure is below 60 dB.
"""

import argparse
import hashlib
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
EVIDENCE = REPO / "spec/decision-records/DR-0001-evidence"
sys.path[:0] = [str(REPO / "rtl"), str(EVIDENCE)]

import cocotb  # noqa: E402
import numpy as np  # noqa: E402
from cocotb_tools.runner import get_runner  # noqa: E402

import build  # noqa: E402
import fir_model  # noqa: E402
from fir_chain import complex_samples, report_sqnr, score  # noqa: E402
from sqnr import N, suites  # noqa: E402

PDK_REV = "e73adb4045731ddec21634146d536380057f6a26"
PDK_URL = (f"https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{PDK_REV}/"
           "ihp-sg13g2/libs.ref/sg13g2_sram/verilog/")
SRAM_MODELS = {
    "RM_IHPSG13_1P_256x48_c2_bm_bist.v":
        "33d6b764b5f04b63337a4329a2cd9f97b6faadfdd4c0c1327e3e99336d9c9797",
    "RM_IHPSG13_1P_core_behavioral_bm_bist.v":
        "d0a6258f8e9c93d1d5b1f78c0a1d66f30d28b1ad8037e5e07f53d1a4e3670b12",
}

# name: (file, ((old, new), ...), required failure text)
MUTANTS = {
    "early_switch": ("fir32.sv", (
        ("pending && phase == 8'd0;", "pending && phase == (fill == 3'd0 ? 8'd0 : 8'hff);"),
    ), "FIR data mismatch at input 511:"),
    "clear_history": ("fir32.sv", (
        ("hist_re[i] <= hist_re[i-1];", "hist_re[i] <= apply_bank ? 16'sd0 : hist_re[i-1];"),
        ("hist_im[i] <= hist_im[i-1];", "hist_im[i] <= apply_bank ? 16'sd0 : hist_im[i-1];"),
    ), "FIR data mismatch at input 512:"),
    "bank_select": ("fft_reorder_sram.sv", (
        ("rsel <= ~cw[8];", "rsel <= cw[8];"),
    ), "FFT data mismatch"),
}


def sram_models(directory, work):
    """The two PDK behavioural models, verified against the pinned revision."""
    paths = []
    for name, digest in SRAM_MODELS.items():
        if directory:
            path = directory / name
        else:
            path = work / "pdk" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(PDK_URL + name, timeout=60) as response:
                path.write_bytes(response.read())
        found = hashlib.sha256(path.read_bytes()).hexdigest()
        if found != digest:
            raise SystemExit(f"{path}: sha256 {found} is not IHP-Open-PDK {PDK_REV}")
        paths.append(path)
    return paths


def revision_control(upstream):
    """The build must refuse another revision, even one with identical files."""
    with tempfile.TemporaryDirectory() as temporary:
        other = Path(temporary) / "upstream"
        subprocess.run(["git", "clone", "-q", str(upstream), str(other)], check=True)
        subprocess.run(["git", "-C", str(other), "checkout", "-q", "--detach", build.UPSTREAM_HEAD],
                       check=True)
        subprocess.run(["git", "-C", str(other), "-c", "user.name=control", "-c",
                        "user.email=control@invalid", "-c", "commit.gpgsign=false", "commit", "-q",
                        "--no-verify", "--allow-empty", "-m", "another revision"], check=True)
        result = subprocess.run(
            [sys.executable, str(REPO / "rtl/build.py"), str(other), str(Path(temporary) / "out")],
            capture_output=True, text=True, check=False)
    if result.returncode == 0 or "wrong upstream revision" not in result.stderr:
        raise SystemExit(f"wrong-revision control did not fail:\n{result.stderr}")
    print("control wrong upstream revision: rejected", flush=True)


def compile_rtl(sources, top, directory):
    runner = get_runner("icarus")
    runner.build(sources=sources, hdl_toplevel=top, build_dir=directory, always=True,
                 defines={"FUNCTIONAL": 1}, timescale=("1ns", "10ps"),
                 log_file=directory.with_suffix(".build.log"))
    return directory


def simulate(compiled, top, work, label, testcase, env=None, fails_with=None):
    """Run one cocotb test. Returns its one-line summary."""
    directory = work / "runs" / label
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / "out.npz"
    log = directory / "sim.log"
    for stale in (out, out.with_suffix(".txt"), log, directory / "results.xml"):
        stale.unlink(missing_ok=True)
    started = time.monotonic()
    results = get_runner("icarus").test(
        test_module="test_dsp", hdl_toplevel=top, hdl_toplevel_lang="verilog",
        build_dir=compiled, test_dir=directory, testcase=testcase, log_file=log,
        results_xml=str(directory / "results.xml"),
        extra_env={"DSP_OUT": str(out), **(env or {})})
    # Testcases filtered out of this run are listed as skipped.
    ran = [case for case in ElementTree.parse(results).iter("testcase")
           if case.find("skipped") is None]
    tests, failed = len(ran), sum(case.find("failure") is not None for case in ran)
    text = log.read_text()
    if fails_with is not None:
        if (tests, failed) != (1, 1) or fails_with not in text:
            raise RuntimeError(f"{label}: control did not fail with {fails_with!r}, see {log}")
        return f"rejected ({next(l for l in text.splitlines() if fails_with in l).strip()[:110]})"
    if (tests, failed) != (1, 0):
        raise RuntimeError(f"{label} failed, see {log}")
    print(f"  [{label} {time.monotonic() - started:.0f} s]", file=sys.stderr, flush=True)
    return out.with_suffix(".txt").read_text().strip()


def sqnr_results(work, name, frames):
    """Score RTL output samples against the double-precision references."""
    a, b = fir_model.coefficient_sets()
    x = np.stack((frames.real, frames.imag), axis=-1).astype(np.int64).reshape(-1, 2)
    results = []
    for bank, taps in (("FFT", None), ("A", a), ("B", b)):
        data = np.load(work / "runs" / f"{name}_{bank}" / "out.npz")
        reference = frames
        if taps is not None:
            reference = complex_samples(fir_model.ideal(x, taps)).reshape(-1, N)
            actual = complex_samples(data["fir"]).reshape(-1, N) / 16
            results.append((name, f"FIR {bank}", *score(reference, actual)))
        bins = complex_samples(data["bins"].reshape(-1, N, 2)) * N / 16
        configuration = "FFT alone" if taps is None else f"chain {bank}"
        results.append((name, configuration, *score(np.fft.fft(reference), bins)))
    return results


def versions():
    first = subprocess.run(["iverilog", "-V"], capture_output=True, text=True, check=False)
    return (f"{first.stdout.splitlines()[0]}; cocotb {cocotb.__version__}; "
            f"NumPy {np.__version__}; Python {platform.python_version()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--jobs", type=int, default=2, help="parallel simulations")
    parser.add_argument("--sram-dir", type=Path, help="local copy of the two pinned SRAM models")
    args = parser.parse_args()
    upstream, work = args.upstream.resolve(), args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)

    sources = build.build(upstream, work / "rtl")
    models = sram_models(args.sram_dir and args.sram_dir.resolve(), work)
    params = build.PARAMS
    revision = subprocess.run(["git", "-C", str(REPO), "describe", "--always", "--dirty"],
                              capture_output=True, text=True, check=True).stdout.strip()
    print("command: python verification/run.py UPSTREAM WORK", *sys.argv[3:])
    print(f"repository: {revision}")
    print(f"upstream: {build.UPSTREAM_HEAD}")
    print(f"IHP PDK: {PDK_REV}")
    print(f"tools: {versions()}")
    print(f"params sha256: {hashlib.sha256(params.read_bytes()).hexdigest()}")
    for path in (REPO / "rtl" / name for name in build.LOCAL):
        print(f"{path.name} sha256: {hashlib.sha256(path.read_bytes()).hexdigest()}")
    revision_control(upstream)

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    paths = [str(HERE), str(EVIDENCE), str(upstream)]
    sys.path.extend(paths)  # the runner passes sys.path to the simulator
    env = {"DSP_UPSTREAM": str(upstream), "DSP_PARAMS": str(params)}
    os.environ.update(env)

    chain = compile_rtl(sources + models, "dsp_chain", work / "sim_chain")
    fft = compile_rtl(sources + models, "fft256_stream", work / "sim_fft")

    print(simulate(chain, "dsp_chain", work, "controls", "controls"), flush=True)
    for name, (filename, edits, failure) in MUTANTS.items():
        mutant_dir = work / "mutants" / name
        mutant_dir.mkdir(parents=True, exist_ok=True)
        mutant = mutant_dir / filename
        mutant.write_text(build.substitute((work / "rtl" / filename).read_text(),
                                           [(old, new, 1) for old, new in edits], name))
        compiled = compile_rtl([mutant if p.name == filename else p for p in sources] + models,
                               "dsp_chain", work / f"sim_{name}")
        verdict = simulate(compiled, "dsp_chain", work, name, "controls",
                           {"DSP_NO_PENDING_CHECK": "1"}, fails_with=failure)
        print(f"mutation {name}: {verdict}", flush=True)

    sys.path.append(str(upstream))
    from sim import vectors

    stimuli = {name: np.asarray(frames) for name, frames in suites(vectors)}
    jobs = []
    for name in stimuli:
        for bank in ("FFT", "A", "B"):
            compiled, top = (fft, "fft256_stream") if bank == "FFT" else (chain, "dsp_chain")
            jobs.append((f"{name}_{bank}", compiled, top,
                         {"DSP_SUITE": name, "DSP_BANK": bank}, None))
        jobs.append((f"{name}_corrupt", chain, "dsp_chain",
                     {"DSP_SUITE": name, "DSP_BANK": "A", "DSP_CORRUPT": "1"}, "data mismatch"))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [(label, failure, pool.submit(simulate, compiled, top, work, label, "suite",
                                                extra, failure))
                   for label, compiled, top, extra, failure in jobs]
        for label, failure, future in futures:
            kind = "corrupted coefficient h0" if failure else "bit-exact"
            print(f"{label}: {kind}: {future.result()}", flush=True)

    results = [row for name, frames in stimuli.items() for row in sqnr_results(work, name, frames)]
    status = report_sqnr(results)
    print(f"production RTL verification: {'FAIL' if status else 'PASS'}")
    return status


if __name__ == "__main__":
    sys.exit(main())
