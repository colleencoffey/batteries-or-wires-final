"""Step 7: battery-cost sensitivity on the IEEE 123.

Scales the annualized battery energy cost cE (capex + fixed O&M) and re-solves the
co-optimized model. The site fixed cost F is not scaled. The question: how cheap must
batteries get before co-opt picks them over wires?

Run:  uv run src/step7_battery_cost.py      (12 co-opt solves, a few minutes)
"""

import pandas as pd

from config import RESULTS, load_params
from data import make_data, energy_baseline
from milp import build_milp, solve, extract
from screen import Screener

SCALES = [1.0, 0.5, 0.25, 0.1]
GROWTH = [1.2, 1.4, 1.6]

p = load_params()
sc = Screener(p)
rows = []
for g in GROWTH:
    O, B, _, _ = sc.run(g)
    D = make_data(g, U=O, B=B, params=p)
    base_energy = energy_baseline(D)
    cE_full = D["cE"]
    for s in SCALES:
        D["cE"] = cE_full * s
        m, V = build_milp(D)  # co-opt: batteries and upgrades both allowed
        ok = solve(m, p["model"]["mip_gap"], p["model"]["time_limit_s"])
        row: dict = dict(g=g, batt_cost_scale=s, cE_per_MWh_yr=D["cE"], feasible=ok)
        if ok:
            plan = extract(V)
            row["cost_above_energy"] = round(m.ObjVal - base_energy)
            row["batt_MWh"] = sum(plan["E"].values())
            row["sites"] = " ".join(plan["sites"])
            row["upgrades"] = " ".join(plan["upgrades"])
            print(f"g={g:.2f} battery cost x{s:<4} cost above energy ${row['cost_above_energy']:,}/yr  "
                  f"batt {row['batt_MWh']:.2f} MWh  upgrades [{row['upgrades']}]")
        else:
            print(f"g={g:.2f} battery cost x{s:<4} infeasible")
        rows.append(row)

pd.DataFrame(rows).to_csv(RESULTS / "step7_battery_cost.csv", index=False)
print(f"Saved {RESULTS / 'step7_battery_cost.csv'}")
