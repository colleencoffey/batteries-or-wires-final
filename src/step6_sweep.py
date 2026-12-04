"""Step 6: the three scenarios (wires only, batteries only, co-optimized) over load growth,
on the IEEE 13-node feeder and then the IEEE 123.

  13-node: small, and with no three-phase OpenDSS model here, so no AC screen (a deviation
           from the proposal's Step 1). Every line is a candidate upgrade (reconductoring, or a
           parallel circuit for the trunk, which already has the upgrade conductor), and every
           bus is a candidate battery site.
  123:     the AC screen picks the candidates at each growth level (its table is saved for
           step 9).

Needs steps 4 and 5 to have built the feeder tables.

Run:  uv run src/step6_sweep.py      (about 15 minutes; battery-only on the 123 is the slow one)
"""

import json

import pandas as pd

from config import PROC, RESULTS, load_params
from data import energy_baseline, load_tables, make_data
from milp import build_milp, extract, simultaneous_charge_discharge, solve
from screen import Screener

FEEDER13 = PROC / "feeder13"
SCENARIOS = [
    ("wires", dict(allow_batt=False)),
    ("battery", dict(allow_upg=False)),
    ("co-opt", dict()),
]

p = load_params()


def solve_scenarios(feeder, g, D):
    """Solve the three scenarios on one feeder at one growth level; return one row each."""
    base_energy = energy_baseline(D)
    rows = []
    plans = {}
    for name, flags in SCENARIOS:
        m, V = build_milp(D, **flags)
        ok = solve(m, p["model"]["mip_gap"], p["model"]["time_limit_s"])
        row: dict = dict(feeder=feeder, g=g, scenario=name, feasible=ok)
        row["n_candidate_lines"] = len(D["U"])
        row["n_candidate_sites"] = len(D["B"])
        row["n_buses"] = len(D["buses"])
        row["solve_s"] = m.Runtime
        if ok:
            plan = extract(V)
            plans[name] = plan
            row["cost"] = m.ObjVal
            row["cost_above_energy"] = m.ObjVal - base_energy
            row["batt_MWh"] = sum(plan["E"].values())
            row["n_sites"] = len(plan["sites"])
            row["n_upgrades"] = len(plan["upgrades"])
            row["sites"] = " ".join(plan["sites"])
            row["upgrades"] = " ".join(plan["upgrades"])
            row["simul_cd"] = len(simultaneous_charge_discharge(V))
            print(f"{feeder:>3s} g={g:.2f} {name:8s} cost above energy ${row['cost_above_energy']:,.0f}/yr  "
                  f"batt {row['batt_MWh']:.2f} MWh at [{row['sites']}]  upgrades [{row['upgrades']}]")
        else:
            print(f"{feeder:>3s} g={g:.2f} {name:8s} infeasible")
        rows.append(row)
    with open(RESULTS / f"plans_{feeder}_g{g:.2f}.json", "w") as f:
        json.dump(plans, f, indent=1)
    return rows


rows = []

# ---------------------------------------------------------------- IEEE 13-node
lines13, buses13, head13 = load_tables(FEEDER13)
upgradable = lines13[(lines13.kind == "line") & (lines13.new_rating_mva > lines13.rating_mva)]
U13 = upgradable["to"].tolist()
B13 = [bus for bus in buses13.bus if bus != head13]
for g in p["feeder13"]["growth_levels"]:
    D = make_data(g, U=U13, B=B13, params=p, proc=FEEDER13)
    rows += solve_scenarios("13", g, D)

# ---------------------------------------------------------------- IEEE 123
sc = Screener(p)
for g in p["growth_levels"]:
    # O: overloaded lines (candidate upgrades), B: buses downstream of them (candidate sites)
    O, B, table, info = sc.run(g)
    table.to_csv(RESULTS / f"screen_g{g:.2f}.csv", index=False)
    D = make_data(g, U=O, B=B, params=p)
    rows += solve_scenarios("123", g, D)

pd.DataFrame(rows).to_csv(RESULTS / "step6_sweep.csv", index=False)
print(f"Saved {RESULTS / 'step6_sweep.csv'}")
