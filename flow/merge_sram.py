#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fill the routed GDS's empty SRAM master with the PDK layout.

Usage: merge_sram.py ROUTED.gds SRAM.gds OUT.gds MASTER TOP

At the pinned klt, `macros[].gds` fails the DEF-to-GDS merge because the PDK
SRAM layout defines leaf cells with no shapes (klayout-tools#12389). The
request therefore leaves the master empty and this step reads the unmodified
PDK stream into it. Run it with the Python that has klt's `klayout` module.
"""
import json
import sys

from klayout import db


def main():
    routed, sram, out, master, top = sys.argv[1:6]
    vendor = db.Layout()
    vendor.read(sram)
    layout = db.Layout()
    layout.read(routed)
    cell = layout.cell(master)
    if cell is None or not cell.is_empty() or cell.child_cells():
        raise SystemExit(f"{master} must be an empty cell in {routed}")
    clash = sorted({c.name for c in vendor.each_cell()} & {c.name for c in layout.each_cell()} - {master})
    if clash:
        raise SystemExit(f"cell names in both streams: {clash}")
    if vendor.cell(master) is None or len(vendor.top_cells()) != 1 or vendor.top_cell().name != master:
        raise SystemExit(f"{sram} must have the single top cell {master}")
    options = db.LoadLayoutOptions()
    options.cell_conflict_resolution = db.LoadLayoutOptions.CellConflictResolution.AddToCell
    layout.read(sram, options)
    cell, root = layout.cell(master), layout.cell(top)
    placed = [inst for inst in root.each_inst() if inst.cell.name == master]
    children = {layout.cell(index).name for index in cell.called_cells()}
    expected = {vendor.cell(index).name for index in vendor.cell(master).called_cells()}
    box, want = cell.dbbox(), vendor.cell(master).dbbox()
    report = {
        "master": master, "top_cells": [c.name for c in layout.top_cells()],
        "instances": len(placed), "descendant_cells": len(children),
        "empty_descendants": sorted(name for name in children if layout.cell(name).is_empty()),
        "bbox_um": [box.left, box.bottom, box.right, box.top],
        "matches_pdk_hierarchy": children == expected and [box.left, box.bottom, box.right, box.top]
        == [want.left, want.bottom, want.right, want.top],
    }
    if not report["matches_pdk_hierarchy"] or report["top_cells"] != [top]:
        raise SystemExit(f"merged SRAM hierarchy is wrong: {json.dumps(report)}")
    layout.write(out)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
