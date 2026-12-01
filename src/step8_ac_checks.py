"""Step 8: do the linear model's answers hold in full AC power flow? (IEEE 123)

For each growth level, one row with:
  8a  wires-only plan: worst gap between LinDistFlow and OpenDSS line flows (peak day)
  8b  co-opt plan put into the three-phase OpenDSS model: overloads and voltage violations
  8c  co-opt investments fixed, each of the 365 days solved alone: days that are infeasible

Run:  uv run src/step8_ac_checks.py      (several minutes per growth level; 8c solves 365 days)
"""

import pandas as pd

from config import RESULTS, load_params
from data import make_data
from milp import build_milp, solve, extract
from screen import Screener
from validate import compare_flows, check_plan_in_ac, check_all_days

GROWTH = [1.2, 1.4, 1.6, 1.8]

p = load_params()
rows = []
for g in GROWTH:
    sc = Screener(p)  # fresh circuit (8b adds battery loads to it)
    O, B, _, _ = sc.run(g)
    D = make_data(g, U=O, B=B, params=p)
    row: dict = dict(g=g)

    # 8a: flows, using the wires-only solution (no batteries, so flows depend only on load)
    m, V = build_milp(D, allow_batt=False)
    row["wires_feasible"] = solve(m, p["model"]["mip_gap"], p["model"]["time_limit_s"])
    if row["wires_feasible"]:
        peak_day = D["days"][0]
        cf = compare_flows(sc, D, V, g, [(peak_day, t) for t in range(24)])
        row["max_flow_err_kw"] = cf.p_err_mw.abs().max() * 1000
        row["max_flow_err_pct_of_head"] = (
            100 * cf.p_err_mw.abs().max() / cf.p_ac.abs().max()
        )

    # 8b and 8c: the co-optimized plan
    m, V = build_milp(D)
    if solve(m, p["model"]["mip_gap"], p["model"]["time_limit_s"]):
        plan = extract(V)
        row["coopt_batt_MWh"] = sum(plan["E"].values())
        row["coopt_upgrades"] = len(plan["upgrades"])
        viol = check_plan_in_ac(sc, D, V, g)
        row["n_overload_hours"] = 0
        row["worst_loading"] = None
        row["n_voltage_violations"] = 0
        row["worst_voltage"] = None
        row["voltage_buses"] = ""
        if len(viol) > 0:
            overloads = viol[viol.kind == "overload"]
            voltages = viol[viol.kind == "voltage"]
            row["n_overload_hours"] = len(overloads)
            if len(overloads) > 0:
                row["worst_loading"] = overloads.value.max()
            row["n_voltage_violations"] = len(voltages)
            if len(voltages) > 0:
                # report the voltage furthest outside 0.95-1.05
                if voltages.value.max() > 1.05:
                    row["worst_voltage"] = voltages.value.max()
                else:
                    row["worst_voltage"] = voltages.value.min()
                row["voltage_buses"] = " ".join(sorted(set(voltages.element)))
        bad = check_all_days(g, plan, O, params=p)
        row["n_infeasible_days"] = len(bad)
        row["infeasible_days"] = " ".join(str(day) for day in bad)
    rows.append(row)
    print(row)

pd.DataFrame(rows).to_csv(RESULTS / "step8_ac_checks.csv", index=False)
print(f"Saved {RESULTS / 'step8_ac_checks.csv'}")
