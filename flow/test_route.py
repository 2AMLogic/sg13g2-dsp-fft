# SPDX-License-Identifier: Apache-2.0
"""Controls for the SRAM supply audit and the route gates that must fail. Needs no EDA tool or PDK."""

import tempfile
import unittest
from pathlib import Path

import route
import sram_power

LEF = """MACRO RAM
  PIN VDD!
    USE POWER ;
    PORT
      LAYER Metal4 ;
        RECT 10 10 12.81 20 ;
    END
  END VDD!
END RAM
"""
# Database units are 1/1000 um. Bank b sits at (100, 200) um, so its one pin
# figure spans (110, 210) to (112.81, 220) um.
DEF = """UNITS DISTANCE MICRONS 1000 ;
COMPONENTS 1 ;
    - b RAM + FIXED ( 100000 200000 ) N ;
END COMPONENTS
SPECIALNETS 2 ;
    - VDD ( * VDD ) + USE POWER
      + ROUTED %s ;
    - VSS ( * VSS ) + USE GROUND
      + ROUTED %s ;
END SPECIALNETS
"""
FAR = "Metal4 1200 + SHAPE STRIPE ( 0 0 ) ( 0 1000 )"
SUPPLIES = {"POWER": "VDD", "GROUND": "VSS"}


def vertical(end, start=150000):
    return f"Metal4 1200 + SHAPE STRIPE ( 111000 {start} ) ( * {end} )"


def horizontal(end, start=50000):
    return f"Metal4 1200 + SHAPE STRIPE ( {start} 215000 ) ( {end} * )"


class SupplyAudit(unittest.TestCase):
    def audit(self, vdd, vss=FAR, opened=None):
        with tempfile.TemporaryDirectory() as tmp:
            lef, layout = Path(tmp, "ram.lef"), Path(tmp, "top.def")
            lef.write_text(LEF)
            layout.write_text(DEF % (vdd, vss))
            return sram_power.audit(layout, lef, SUPPLIES, opened)

    def test_strap_ending_short_of_the_pin_fails(self):
        for gap in (1, 100, 500, 599, 700):
            wires = {"below": vertical(210000 - gap), "above": vertical(220000 + gap, 250000),
                     "left": horizontal(110000 - gap), "right": horizontal(112810 + gap, 150000)}
            for side, wire in wires.items():
                with self.subTest(gap_nm=gap, side=side):
                    self.assertFalse(self.audit(wire)["all_figures_reached"])

    def test_strap_ending_inside_the_pin_passes(self):
        for wire in (vertical(210001), vertical(219999, 250000), horizontal(110001), horizontal(112809, 150000)):
            with self.subTest(wire=wire):
                self.assertTrue(self.audit(wire)["all_figures_reached"])

    def test_width_still_counts_across_the_strap(self):
        # The centre line is 0.5 um outside the pin and the strap 0.6 um to each side.
        beside = "Metal4 1200 + SHAPE STRIPE ( 109500 150000 ) ( * 250000 )"
        self.assertTrue(self.audit(beside)["all_figures_reached"])
        self.assertFalse(self.audit(beside.replace("109500", "109400"))["all_figures_reached"])

    def test_other_supply_fails_only_when_it_lands(self):
        self.assertTrue(self.audit(vertical(212000), vertical(220500, 250000))["all_figures_reached"])
        self.assertFalse(self.audit(vertical(212000), vertical(219000, 250000))["all_figures_reached"])

    def test_open_control_fails(self):
        self.assertFalse(self.audit(vertical(212000), opened="b:VDD!")["all_figures_reached"])


class RouteGates(unittest.TestCase):
    def sta(self, text, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "typ.log")
            if text is not None:
                log.write_text(text)
            return route.sta_ok(code, log, "typ")

    def test_sta_session(self):
        done = "=== area ===\n=== end area ===\nTiming reports complete for typ\n"
        self.assertTrue(self.sta(done))
        self.assertFalse(self.sta(done, code=1))
        self.assertFalse(self.sta("SECTION ERROR area: no such command\n" + done))
        self.assertFalse(self.sta(done.replace("for typ", "for slow")))
        self.assertFalse(self.sta("=== area ===\n"))
        self.assertFalse(self.sta(""))
        self.assertFalse(self.sta(None))

    def test_recorded_harness_sessions_pass(self):
        for cells in route.CORNERS:
            log = route.FLOW / f"results/20270101-route/harness/timing/{cells}.log"
            self.assertTrue(route.sta_ok(0, log, cells))

    def test_checks_after_klt_start_failed(self):
        late = {"final_gds_has_both_sram_layouts", "sram_supply_figures_reached",
                "sram_supply_open_control_fails", "spef_written", *(f"sta.{cells}" for cells in route.CORNERS)}
        checks = route.gates({}, "route")
        self.assertEqual({name: checks.get(name) for name in late}, dict.fromkeys(late, False))
        self.assertFalse(late & set(route.gates({}, "floorplan")))


if __name__ == "__main__":
    unittest.main()
