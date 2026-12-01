"""Step 6 (the proposal's Step 1): AC screening in OpenDSS.

For growth level g, solve every hour of every representative day and find
  O(g): lines whose highest phase current exceeds margin x ampacity  -> U(g)
  B(g): every bus at or below an overloaded line, plus the subtree of any
        bus whose lowest phase voltage drops below 0.95 p.u.

Run:  python -m src.screen 1.4
"""
import sys

import networkx as nx
import numpy as np
import pandas as pd

from .build_dss import Feeder
from .config import PROC, RESULTS, load_params
from .data import load_tables


def ampacities(p, lines, upgraded=()):
    """Ampacity (A) of each line edge, keyed by child bus; upgraded edges get the new conductor."""
    amp = {int(k): v for k, v in p["ratings"]["ampacity_by_config"].items()}
    new = p["costs"]["upgrade_new_ampacity"]
    out = {}
    for _, l in lines[lines.kind == "line"].iterrows():
        a = amp[int(l.config)]
        out[l.to] = max(a, new) if l.to in upgraded else a
    return out


class Screener:
    def __init__(self, p=None):
        self.p = p or load_params()
        self.feeder = Feeder(self.p, constant_power=True)
        self.lines, self.buses, self.head = load_tables()
        self.T = nx.DiGraph(list(zip(self.lines["from"], self.lines["to"])))
        self.alpha = np.load(PROC / "alpha.npy")
        self.days = pd.read_csv(PROC / "repdays.csv").day.tolist()
        self.gpub = self.p["loads"]["published_load_growth"]
        self.name = dict(zip(self.lines.to, self.lines.dss_name))

    def solve_hour(self, g, d, t):
        """Set loads for growth g on day d, hour t and solve."""
        self.feeder.set_loads(g * self.alpha[d * 24 + t] / self.gpub)
        self.feeder.solve()

    def loadings(self, upgraded=()):
        amps = ampacities(self.p, self.lines, upgraded)
        cur = self.feeder.line_currents()
        return {j: cur[self.name[j]][0] / a for j, a in amps.items()}

    def run(self, g, margin=None, days=None):
        margin = self.p["screen"]["margin"] if margin is None else margin
        days = self.days if days is None else days
        peak, hours_over, vmin = {}, {}, {}
        for d in days:
            for t in range(24):
                self.solve_hour(g, d, t)
                for j, val in self.loadings().items():
                    peak[j] = max(peak.get(j, 0.0), val)
                    hours_over[j] = hours_over.get(j, 0) + (val > 1.0)
                for bus, ph in self.feeder.phase_voltages().items():
                    vmin[bus] = min(vmin.get(bus, 9.9), min(ph.values()))

        O = [j for j, v in peak.items() if v > margin]
        low_v = [b for b, v in vmin.items() if v < 0.95 and b in self.T and b != self.head]
        B = set()
        for j in O + low_v:
            B |= {j} | nx.descendants(self.T, j)
        B.discard(self.head)
        table = pd.DataFrame({"line_to": list(peak), "peak_loading": list(peak.values()),
                              "hours_over": [hours_over[j] for j in peak]}
                             ).sort_values("peak_loading", ascending=False)
        info = dict(min_voltage=min(vmin.values()), n_overloaded=len(O),
                    n_low_voltage=len(low_v), n_candidates=len(B))
        return O, B, table, info


def main():
    g = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    O, B, table, info = Screener().run(g)
    table.to_csv(RESULTS / f"screen_g{g:.2f}.csv", index=False)
    print(info)
    print(table.head(12).to_string(index=False))
    print("\nFirst overloads appear near g = published_load_growth x (1 / highest loading at the "
          "published case). Use this to set growth_levels in params.yaml.")


if __name__ == "__main__":
    main()
