# SPDX-License-Identifier: Apache-2.0
"""One-step induction over the flattened chain, with independently shared SRAM reads."""

import csv
import gzip
import json
import re
import subprocess
import time
from collections import defaultdict

MACRO = "RM_IHPSG13_1P_256x48_c2_bm_bist"
BANKS = [f"u_fft.u_core.u_ro.g_bank[{i}].u_ram" for i in range(2)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def yosys(work, name, commands):
    (work / f"{name}.ys").write_text("\n".join(commands) + "\n")
    subprocess.run(["yosys", "-Qq", "-l", f"{name}.log", f"{name}.ys"], cwd=work, check=True)


def lower_rtl(work, sources, sram):
    yosys(work, "gold", [
        f"read_liberty -lib {sram}", "read_verilog -sv " + " ".join(sources),
        "hierarchy -check -top dsp_chain", "proc", "opt", "memory", "opt",
        "alumacc", "techmap", "opt", "dffunmap", "flatten -noscopeinfo",
        "check -assert -noinit", "write_json gold.json",
    ])


def interface(ports):
    # Fixed-width bit-level interface. JSON lists bits from LSB to MSB.
    require(all(not p.get("offset") and not p.get("upto") for p in ports.values()),
            "expected descending zero-based port ranges")
    return {name: [port["direction"], len(port["bits"])] for name, port in ports.items()}


class Cut:
    def __init__(self, path):
        modules = json.loads(path.read_bytes())["modules"]
        require(modules.keys() == {MACRO, "dsp_chain"}, "unexpected flattened hierarchy")
        self.top = modules["dsp_chain"]
        self.cells = self.top["cells"]
        self.ports = self.top["ports"]
        self.external = interface(self.ports)
        self.pins = interface(modules[MACRO]["ports"])
        require(int(modules[MACRO]["attributes"]["blackbox"], 2) == 1,
                "expected an opaque Liberty SRAM")
        self.flops = {}
        banks = []
        for name, cell in list(self.cells.items()):
            kind = cell["type"]
            pins = cell["connections"]
            if kind == MACRO:
                require(name in BANKS and not cell["parameters"] and pins.keys() == self.pins.keys(),
                        f"unexpected SRAM instance or interface: {name}")
                bank = BANKS.index(name)
                banks.append(name)
                for pin, bits in pins.items():
                    direction, width = self.pins[pin]
                    require(len(bits) == width and direction in ("input", "output")
                            and cell["port_directions"][pin] == direction, f"{name}.{pin}")
                    self.add_port(f"bank{bank}_{pin}", "output" if direction == "input" else "input", bits)
            elif kind in ("$_DFF_P_", "$_DFF_PN0_"):
                require(pins["C"] == self.ports["clk"]["bits"], f"unexpected clock at {name}")
                if kind == "$_DFF_PN0_":
                    require(pins["R"] == ["1"], f"active asynchronous clear at {name}")
                q, = pins["Q"]
                d, = pins["D"]
                require(q not in self.flops, f"multiple state drivers: {name}")
                self.flops[q] = (d, name)
            else:
                require(kind in {"$_AND_", "$_OR_", "$_XOR_", "$_NOT_", "$_MUX_"},
                        f"unsupported logic or storage: {name} ({kind})")
                cell.pop("attributes", None)
                continue
            del self.cells[name]
        require(sorted(banks) == BANKS, "both SRAM banks must be present")
        self.names = defaultdict(set)
        for name, wire in self.top["netnames"].items():
            if not wire["hide_name"]:
                for index, bit in enumerate(wire["bits"]):
                    if bit in self.flops:
                        self.names[bit].add((name, index + wire.get("offset", 0)))
        self.top["netnames"] = {}

    def add_port(self, name, direction, bits):
        require(name not in self.ports, f"duplicate proof port {name}")
        self.ports[name] = {"direction": direction, "bits": bits}

    def next_id(self):
        vectors = [p["bits"] for p in self.ports.values()]
        for cell in self.cells.values():
            vectors.extend(cell["connections"].values())
        return 1 + max(b for bits in vectors for b in bits if isinstance(b, int))

    def inputs(self, aliases, allow_undef):
        # Apply the proven-state relation to every fanout. Each RTL don't-care
        # literal gets a *different* free PI, universally quantified by CEC.
        start = self.next_id()
        fresh = start
        nets = [p["bits"] for p in self.ports.values() if p["direction"] == "output"]
        for cell in self.cells.values():
            nets.extend(cell["connections"].values())
        for bits in nets:
            for i, bit in enumerate(bits):
                if bit == "x" and allow_undef:
                    bits[i] = fresh
                    fresh += 1
                elif bit in aliases:
                    bits[i] = aliases[bit]
                else:
                    require(isinstance(bit, int) or bit in ("0", "1"), f"unexpected bit {bit}")
        return list(range(start, fresh))

    def write_aig(self, work, side):
        inputs = [bit for p in self.ports.values() if p["direction"] == "input" for bit in p["bits"]]
        require(len(set(inputs)) == len(inputs) and all(isinstance(b, int) for b in inputs),
                "symbolic inputs must be independent wires")
        path = work / f"{side}-cut.json"
        path.write_text(json.dumps({"modules": {"dsp_chain": self.top}}, separators=(",", ":")))
        yosys(work, f"{side}-aig", [f"read_json {path.name}", "hierarchy -check -top dsp_chain",
                                   "check -assert", "aigmap", "check -assert",
                                   f"write_aiger -symbols {side}.aig"])
        # ABC &cec matches by position. Check every exported AIGER symbol,
        # including constants on outputs and unused bits on inputs.
        data = (work / f"{side}.aig").read_bytes()
        header = data.split(b"\n", 1)[0].split()
        require(header[0] == b"aig" and len(header) == 6 and int(header[3]) == 0,
                "expected a combinational AIG without assumptions")
        lines = data[data.rindex(b"i0 "):].split(b"\nc\n", 1)[0].decode().splitlines()
        symbols = dict(line.split(" ", 1) for line in lines)
        for direction, prefix, count in (("input", "i", int(header[2])), ("output", "o", int(header[4]))):
            expected = set()
            for name, port in self.ports.items():
                if port["direction"] == direction:
                    width = len(port["bits"])
                    expected.update([name] if width == 1 else [f"{name}[{i}]" for i in range(width)])
            require(count == len(expected) and {symbols[f"{prefix}{i}"] for i in range(count)} == expected,
                    f"incomplete {side} {direction} coverage")
        return symbols


def pair_state(gold, gate, work, name):
    gate_names = {alias: q for q, names in gate.names.items() for alias in names}
    groups = defaultdict(list)
    for q in gold.flops:
        matches = {gate_names[n] for n in gold.names[q] if n in gate_names}
        require(len(matches) == 1, f"missing or ambiguous gate register for {gold.names[q]}")
        groups[matches.pop()].append(q)
    require(groups.keys() == gate.flops.keys(), "gate state lacks RTL correspondence")

    gq, tq, gd, td = [], [], [], []
    aliases = {}
    joins = []
    with gzip.open(work / f"{name}-state.tsv.gz", "wt") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(["Q input bit", "D compare bit", "RTL signal", "bit", "mapped flop (Liberty Q)"])
        for tq_bit, bits in groups.items():
            tq.append(tq_bit)
            gq.append(bits[0])
            correspondences = []
            for bit in bits:
                signal, index = min(gold.names[bit] & gate.names[tq_bit])
                d_gate, cell = gate.flops[tq_bit]
                writer.writerow([len(tq) - 1, len(gd), signal, index, cell])
                correspondences.append(f"{signal}[{index}]")
                gd.append(gold.flops[bit][0])
                td.append(d_gate)
                if bit != bits[0]:
                    aliases[bit] = bits[0]
            if len(bits) > 1:
                joins.append(correspondences)
    for side, q, d in [(gold, gq, gd), (gate, tq, td)]:
        side.add_port("Q", "input", q)
        side.add_port("D", "output", d)
    return aliases, joins


def prove(work, std, sram, netlist, expected_flops):
    start = time.monotonic()
    nominal = netlist == "dsp_chain.v"
    name = "nominal" if nominal else "mutation"
    yosys(work, name, [
        f"read_liberty -lib {sram}", f"read_liberty -ignore_miss_func {std}",
        f"read_verilog {netlist}", "hierarchy -check -top dsp_chain",
        # Discard the unconnected IQN implementation *inside* the Liberty
        # model, then keep every physical flop, even with no top-level fanout.
        "opt_clean sg13g2_*", "flatten -noscopeinfo", "techmap", "opt_expr",
        "setattr -set keep 1 t:$_DFF*", "opt_clean", "check -assert -noinit",
        f"write_json {name}.json",
    ])
    gold = Cut(work / "gold.json")
    gate = Cut(work / f"{name}.json")
    require(list(gold.external.items()) == list(gate.external.items()) and gold.pins == gate.pins,
            "external or macro interfaces differ")
    require(len(gate.flops) == expected_flops > 0, "mapped storage count changed in preparation")
    aliases, joins = pair_state(gold, gate, work, name)
    undefs = gold.inputs(aliases, allow_undef=True)
    gate.inputs({}, allow_undef=False)
    if undefs:
        gold.add_port("gold_undef", "input", undefs)
        first = gate.next_id()
        gate.add_port("gold_undef", "input", list(range(first, first + len(undefs))))
    gold_symbols = gold.write_aig(work, "gold")
    gate_symbols = gate.write_aig(work, name)
    require(gold_symbols == gate_symbols, "AIG pin names/order differ")
    cmd = f"&r gold.aig; &cec -T 1800 {name}.aig"
    log = work / f"{name}-cec.log"
    with log.open("w") as out:
        subprocess.run(["yosys-abc", "-c", cmd], cwd=work, stdout=out, stderr=subprocess.STDOUT,
                       timeout=1860, check=True)
    result = log.read_text()
    if nominal:
        require(re.search(r"^Networks are equivalent\.", result, re.M), f"nominal proof failed: {log}")
        verdict = {"status": "equivalent", "unproven": 0, "unmatched": 0}
    else:
        match = re.search(r"^Networks are NOT EQUIVALENT\.\s+Output (\d+)\b", result, re.M)
        require(match and gate_symbols["o" + match[1]] == "bank1_A_BIST_EN",
                f"missing functional mismatch at bank 1 BIST enable: {log}")
        verdict = {"status": "counterexample", "violated": gate_symbols["o" + match[1]]}
    return dict(verdict, abc=cmd, rtl_state_bits=len(gold.flops), mapped_flops=len(gate.flops),
                joined_rtl_bits=joins, external_ports=gold.external, macro_instances=BANKS,
                macro_ports_per_instance=gold.pins, rtl_dont_care_inputs=len(undefs),
                symbolic_inputs=sum(k.startswith("i") for k in gold_symbols),
                compared_outputs=sum(k.startswith("o") for k in gold_symbols),
                elapsed_seconds=round(time.monotonic() - start, 2))
