# SPDX-License-Identifier: Apache-2.0
"""Exercise the SG13G2 supply and well-tie gate on three reduced layouts."""

import json
import subprocess
from pathlib import Path

from klayout import db

spec = {
    "stackup": [
        {"name": "GatPoly", "layer": "5/0", "role": "gate"},
        {"name": "Metal1", "layer": "8/0", "label_layer": "8/25"},
    ],
    "vias": [{"name": "Cont", "layer": "6/0", "between": ["GatPoly", "Metal1"]}],
    "nets": [{"name": rail, "kind": "supply"} for rail in ("VDD", "VSS")],
    "ties": [
        {
            "name": "nwell_tap",
            "well_layer": "31/0",
            "tap_layer": "1/0",
            "tap_excludes": ["14/0"],
            "through": "Cont",
            "connect_to": "Metal1",
            "net": "VDD",
        },
        {
            "name": "substrate_tap",
            "well_layer": None,
            "well_complement_of": ["31/0"],
            "tap_layer": "1/0",
            "tap_requires": ["14/0"],
            "through": "Cont",
            "connect_to": "Metal1",
            "net": "VSS",
        },
    ],
}


def write_fixture(path, *, substrate_contact, bridge):
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("TOP")
    active = top.shapes(layout.layer(1, 0))
    contacts = top.shapes(layout.layer(6, 0))
    metal = top.shapes(layout.layer(8, 0))
    labels = top.shapes(layout.layer(8, 25))
    implants = top.shapes(layout.layer(14, 0))
    top.shapes(layout.layer(31, 0)).insert(db.Box(0, 0, 10000, 4000))
    implants.insert(db.Box(1400, 5400, 2600, 6600))
    # Extra diffusion in each body exercises the implant-based tap selectors.
    active.insert(db.Box(8100, 1700, 8900, 2300))
    implants.insert(db.Box(8000, 1600, 9000, 2400))
    active.insert(db.Box(8100, 5400, 8900, 6000))
    for rail, y, has_contact in (("VDD", 2000, True), ("VSS", 6000, substrate_contact)):
        active.insert(db.Box(1600, y - 400, 2400, y + 400))
        metal.insert(db.Box(1000, y - 300, 7000, y + 300))
        labels.insert(db.Text(rail, db.Trans(3000, y)))
        if has_contact:
            contacts.insert(db.Box(1900, y - 100, 2100, y + 100))
    if bridge:
        metal.insert(db.Box(4800, 2000, 5200, 6000))
    options = db.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    layout.write(str(path), options)


def check_fixture(name, *, substrate_contact=True, bridge=False, expected_findings=()):
    gds = Path(f"{name}.gds")
    report_path = Path(f"{name}.json")
    write_fixture(gds, substrate_contact=substrate_contact, bridge=bridge)
    command = ["klt", "erc", str(gds), "well-ties.json", "--deck", "sg13g2"]
    command.extend(["--findings-only", "--format", "json"])
    with report_path.open("w") as output:
        result = subprocess.run(command, stdout=output, check=False)
    # Findings-only skips antenna grading. ERC violations still return exit 3.
    expected_exit = 3 if expected_findings else 4
    if result.returncode != expected_exit:
        raise SystemExit(
            f"{name}: expected findings-only exit {expected_exit}, got {result.returncode}"
        )
    report = json.loads(report_path.read_text())
    coverage = report["erc_coverage"]
    required_checks = {
        'erc.missing_tie:["nwell_tap"]',
        'erc.missing_tie:["substrate_tap"]',
        "erc.supply_short",
    }
    skipped_checks = {
        entry["id"]
        for state in ("skipped", "inapplicable")
        for entry in coverage[state]
    }
    if (
        not coverage["missing_tie_checked"]
        or not required_checks.issubset(coverage["checked"])
        or required_checks.intersection(skipped_checks)
        or "erc.missing_tie" in skipped_checks
    ):
        raise SystemExit(f"{name}: incomplete ERC coverage, see {report_path}")

    islands = {net["name"]: net["matched_islands"] for net in report["nets"]}
    findings = []
    for finding in report["erc_findings"]:
        rails = sorted(finding[key] for key in ("net", "other_net") if finding.get(key))
        findings.append((finding["rule"], "/".join(rails)))
    expected_status = "violations" if expected_findings else "clean"
    if (
        islands != {"VDD": 1, "VSS": 1}
        or tuple(findings) != expected_findings
        or report["erc_status"] != expected_status
    ):
        raise SystemExit(f"{name}: unexpected ERC verdict, see {report_path}")
    findings_text = ", ".join(f"{rule} ({rails})" for rule, rails in findings) or "none"
    print(
        f"{name}: {report['erc_status']}; islands VDD=1 VSS=1; findings {findings_text}"
    )


def main():
    Path("well-ties.json").write_text(json.dumps(spec, indent=2) + "\n")
    check_fixture("ties-intact")
    check_fixture(
        "ties-no-substrate-contact",
        substrate_contact=False,
        expected_findings=(("erc.missing_tie", "VSS"),),
    )
    check_fixture(
        "ties-shorted-rails",
        bridge=True,
        expected_findings=(("erc.supply_short", "VDD/VSS"),),
    )


if __name__ == "__main__":
    main()
