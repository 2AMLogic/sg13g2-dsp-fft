#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Count the rows and the Metal1 followpin rails of a DEF, and the rails in a box.

Usage: rails.py DESIGN.def X0,Y0,X1,Y1 [X0,Y0,X1,Y1 ...]   (boxes in micrometres)

A rail runs through a box when its centreline lies strictly inside the box in
y and its span overlaps the box in x. A rail touches a box when only its
drawn width overlaps it.
"""

import json
import re
import sys

SEGMENT = re.compile(
    r"Metal1 (\d+) \+ SHAPE FOLLOWPIN \( (-?\d+) (-?\d+) \) \( (-?\d+|\*) (-?\d+|\*) \)")


def count(def_path, boxes_um):
    with open(def_path, encoding="ascii") as stream:
        text = stream.read()
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", text)[1])
    boxes = [[round(value * dbu) for value in box] for box in boxes_um]
    through, touching, crossings, rails = set(), set(), 0, 0
    for found in SEGMENT.finditer(text, text.index("SPECIALNETS"), text.index("END SPECIALNETS")):
        width, x1, y = (int(found[index]) for index in (1, 2, 3))
        if found[5] not in ("*", found[3]):
            raise SystemExit(f"followpin segment is not horizontal: {found[0]}")
        low, high = sorted((x1, x1 if found[4] == "*" else int(found[4])))
        rails += 1
        for x0, y0, x1_box, y1 in boxes:
            if low >= x1_box or high <= x0:
                continue
            if y0 < y < y1:
                through.add((y, low))
                crossings += 1
            elif y - width // 2 < y1 and y + width // 2 > y0:
                touching.add((y, low))
    return {
        "row_statements": len(re.findall(r"^ROW ", text, re.MULTILINE)),
        "metal1_followpin_rails": rails,
        "rails_through_a_box": len(through),
        "rail_box_crossings": crossings,
        "rails_touching_a_box_edge_only": len(touching - through),
    }


if __name__ == "__main__":
    print(json.dumps(count(sys.argv[1], [[float(value) for value in box.split(",")]
                                         for box in sys.argv[2:]]), indent=2))
