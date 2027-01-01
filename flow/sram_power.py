#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit which supply wiring in a DEF lands on each SRAM supply pin figure.

Usage: sram_power.py DESIGN.def MACRO.lef [--open INSTANCE:PIN]

Every LEF PORT rectangle of a USE POWER/GROUND pin must be overlapped by a
special-net via pad or wire of its own net on the pin's layer, and by none of
the other supply. This reads geometry only; continuity back to the pads is the
LVS and ERC check. --open first deletes the wiring that lands on one pin, as a
control that must make the audit fail.
"""

import argparse
import json
import re
import sys

RECT = r"RECT ([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)"


def lef_pins(path):
    with open(path) as stream:
        text = stream.read()
    macro = re.search(r"^MACRO (\S+)", text, re.MULTILINE)[1]
    pins = {}
    for name, body in re.findall(r"^\s*PIN (\S+)(.*?)^\s*END \1", text, re.DOTALL | re.MULTILINE):
        use = re.search(r"USE (POWER|GROUND)", body)
        if not use:
            continue
        layer = None
        for line in body.splitlines():
            found = re.match(r"\s*LAYER (\S+)", line)
            if found:
                layer = found[1]
            box = re.search(RECT, line)
            if box:
                pins.setdefault(name, {"use": use[1], "figures": []})["figures"].append(
                    (layer, *[float(value) for value in box.groups()]))
    return macro, pins


def overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def read_def(path, macro):
    """Placed macro origins, and every special-net shape as (net, layer, box, line number)."""
    dbu, vias, places, shapes, net, section = 1000.0, {}, {}, [], None, None
    with open(path) as stream:
        for number, line in enumerate(stream, 1):
            head = line.split(None, 1)[0] if line.strip() else ""
            if head in ("VIAS", "COMPONENTS", "SPECIALNETS", "NETS"):
                section = head
            elif head == "END":
                section = None
            elif head == "UNITS":
                dbu = float(line.split()[3])
            if section == "VIAS" and "VIARULE" in line:
                name = line.split()[1]
                cut = [int(v) for v in re.search(r"CUTSIZE (\d+) (\d+)", line).groups()]
                gap = [int(v) for v in re.search(r"CUTSPACING (\d+) (\d+)", line).groups()]
                enc = [int(v) for v in re.search(r"ENCLOSURE (\d+) (\d+) (\d+) (\d+)", line).groups()]
                grid = re.search(r"ROWCOL (\d+) (\d+)", line)
                rows, cols = (int(grid[1]), int(grid[2])) if grid else (1, 1)
                bottom, _, top = re.search(r"LAYERS (\S+) (\S+) (\S+)", line).groups()
                span = (cols * cut[0] + (cols - 1) * gap[0], rows * cut[1] + (rows - 1) * gap[1])
                vias[name] = {bottom: (span[0] / 2 + enc[0], span[1] / 2 + enc[1]),
                              top: (span[0] / 2 + enc[2], span[1] / 2 + enc[3])}
            elif section == "COMPONENTS" and f" {macro} " in line:
                found = re.match(r"\s*- (\S+) \S+ .*\( (-?\d+) (-?\d+) \) (\w+)", line)
                if found:
                    if found[4] != "N":
                        raise SystemExit(f"{found[1]}: only R0 placement is supported, found {found[4]}")
                    places[found[1]] = (int(found[2]) / dbu, int(found[3]) / dbu)
            elif section == "SPECIALNETS":
                start = re.match(r"\s*- (\S+)", line)
                if start:
                    net = start[1]
                wire = re.search(r"(?:ROUTED|NEW) (\S+) (\d+) \+ SHAPE \w+ \( (-?\d+) (-?\d+) \) (.*)", line)
                if not wire:
                    continue
                layer, width, x, y, rest = wire[1], int(wire[2]), int(wire[3]), int(wire[4]), wire[5].strip()
                end = re.match(r"\( (-?\d+|\*) (-?\d+|\*) \)", rest)
                if end:
                    x2 = x if end[1] == "*" else int(end[1])
                    y2 = y if end[2] == "*" else int(end[2])
                    half = width / 2
                    # A special wire ends flush at its points, so only its width is added.
                    grow_x, grow_y = 0 if y == y2 else half, 0 if x == x2 else half
                    box = (min(x, x2) - grow_x, min(y, y2) - grow_y, max(x, x2) + grow_x, max(y, y2) + grow_y)
                    shapes.append((net, layer, tuple(v / dbu for v in box), number))
                elif rest.split() and rest.split()[0] in vias:
                    for via_layer, (half_x, half_y) in vias[rest.split()[0]].items():
                        box = (x - half_x, y - half_y, x + half_x, y + half_y)
                        shapes.append((net, via_layer, tuple(v / dbu for v in box), number))
    return places, shapes


def audit(def_path, lef_path, supplies, opened=None):
    macro, pins = lef_pins(lef_path)
    places, shapes = read_def(def_path, macro)
    layers = {figure[0] for pin in pins.values() for figure in pin["figures"]}
    near = [shape for shape in shapes if shape[1] in layers]
    report, dropped = [], set()
    if opened:
        instance, _, pin = opened.partition(":")
        ox, oy = places[instance]
        for layer, x1, y1, x2, y2 in pins[pin]["figures"]:
            box = (x1 + ox, y1 + oy, x2 + ox, y2 + oy)
            dropped |= {s[3] for s in near if s[1] == layer and overlap(s[2], box)}
        near = [shape for shape in near if shape[3] not in dropped]
    for instance, (ox, oy) in sorted(places.items()):
        for pin, data in sorted(pins.items()):
            own = supplies[data["use"]]
            row = {"instance": instance, "pin": pin, "net": own, "figures": len(data["figures"]),
                   "touched": 0, "contacts": 0, "foreign_contacts": 0}
            for layer, x1, y1, x2, y2 in data["figures"]:
                box = (x1 + ox, y1 + oy, x2 + ox, y2 + oy)
                hits = [s for s in near if s[1] == layer and overlap(s[2], box)]
                mine = sum(s[0] == own for s in hits)
                row["touched"] += bool(mine)
                row["contacts"] += mine
                row["foreign_contacts"] += len(hits) - mine
            report.append(row)
    ok = bool(report) and all(r["touched"] == r["figures"] and not r["foreign_contacts"] for r in report)
    return {"macro": macro, "instances": len(places), "pins": report, "dropped_def_lines": len(dropped),
            "opened": opened, "all_figures_reached": ok}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("def_path")
    parser.add_argument("lef_path")
    parser.add_argument("--open", help="control: drop the wiring on INSTANCE:PIN first")
    parser.add_argument("--power", default="VDD")
    parser.add_argument("--ground", default="VSS")
    args = parser.parse_args()
    result = audit(args.def_path, args.lef_path, {"POWER": args.power, "GROUND": args.ground}, args.open)
    json.dump(result, sys.stdout, indent=2)
    print()
    sys.exit(0 if result["all_figures_reached"] else 1)


if __name__ == "__main__":
    main()
