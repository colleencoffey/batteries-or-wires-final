"""Re-solve only the 10% battery-cost cases of step 7 with more time, a 0.1% gap and a
starting plan (the trunk upgrades), then update those rows of step7_battery_cost.csv.
This is because they ran out of time on the first solve.
"""

import numpy as np
import pandas as pd

from config import RESULTS, load_params
from data import make_data, energy_baseline
from milp import build_milp, solve, extract
from screen import Screener

SCALE = 0.1
GROWTH = [1.4, 1.6]
TIME_LIMIT = 3600   # seconds per solve
GAP = 1e-3          # stop within 0.1% of optimal

p = load_params()
sc = Screener(p)
out = pd.read_csv(RESULTS / "step7_battery_cost.csv", dtype={"sites": str, "upgrades": str})

for g in GROWTH:
    O, B, _, _ = sc.run(g)
    D = make_data(g, U=O, B=B, params=p)
    base_energy = energy_baseline(D)
    D["cE"] *= SCALE
    m, V = build_milp(D, quiet=False)      # show Gurobi's progress
    for j in V["z"]:                        # starting plan: upgrade every candidate line
        V["z"][j].Start = 1
    ok = solve(m, GAP, TIME_LIMIT)

    row = (np.isclose(out.g, g)) & (np.isclose(out.batt_cost_scale, SCALE))
    out.loc[row, "feasible"] = ok
    if ok:
        plan = extract(V)
        out.loc[row, "cost_above_energy"] = round(m.ObjVal - base_energy)
        out.loc[row, "batt_MWh"] = sum(plan["E"].values())
        out.loc[row, "sites"] = " ".join(plan["sites"])
        out.loc[row, "upgrades"] = " ".join(plan["upgrades"])
        print(f"\ng={g:.2f} x{SCALE}: ${m.ObjVal - base_energy:,.0f}/yr, "
              f"batt {sum(plan['E'].values()):.2f} MWh, upgrades [{' '.join(plan['upgrades'])}], "
              f"gap {m.MIPGap:.2%}\n")
    else:
        print(f"\ng={g:.2f} x{SCALE}: no solution (Gurobi status {m.Status}; "
              f"3 = infeasible, 9 = time limit)\n")

out.to_csv(RESULTS / "step7_battery_cost.csv", index=False)
print(f"Updated {RESULTS / 'step7_battery_cost.csv'}")
