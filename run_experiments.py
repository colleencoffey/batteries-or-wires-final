"""Step 9: sweep growth levels, solve the three scenarios, save results.

Run:  python run_experiments.py               (full sweep)
      python run_experiments.py --g 1.4       (one growth level)
      python run_experiments.py --validate    (adds checks 8a-8c)
      python run_experiments.py --unscreened  (batteries allowed at every bus)
"""
import argparse
import json

import pandas as pd

from src.config import RESULTS, load_params
from src.data import make_data, energy_baseline
from src.milp import build_milp, solve, extract, simultaneous_charge_discharge
from src.screen import Screener

SCENARIOS = [("wires", dict(allow_batt=False)),
             ("battery", dict(allow_upg=False)),
             ("co-opt", dict())]


def run_level(g, sc, p, validate=False, unscreened=False):
    O, B, table, info = sc.run(g)
    table.to_csv(RESULTS / f"screen_g{g:.2f}.csv", index=False)
    if unscreened:
        B = set(sc.buses.bus) - {sc.head}
    D = make_data(g, U=O, B=B, params=p)
    base_energy = energy_baseline(D)
    rows, plans = [], {}
    for name, flags in SCENARIOS:
        m, V = build_milp(D, **flags)
        ok = solve(m, p["model"]["mip_gap"], p["model"]["time_limit_s"])
        row = dict(g=g, scenario=name, feasible=ok, unscreened=unscreened,
                   n_candidate_lines=len(O), n_candidate_sites=len(B), solve_s=m.Runtime, **info)
        if ok:
            plan = extract(V)
            plans[name] = plan
            row.update(cost=m.ObjVal, cost_above_energy=m.ObjVal - base_energy,
                       batt_MWh=sum(plan["E"].values()), n_sites=len(plan["sites"]),
                       n_upgrades=len(plan["upgrades"]),
                       simul_cd=len(simultaneous_charge_discharge(V)))
        rows.append(row)
        print(f"g={g:.2f} {name:8s} feasible={ok} "
              + (f"cost above energy=${row['cost_above_energy']:,.0f}/yr "
                 f"batt={row['batt_MWh']:.2f} MWh sites={row['n_sites']} "
                 f"upgrades={row['n_upgrades']}" if ok else ""))

        if validate and ok:
            from src.validate import compare_flows, check_plan_in_ac, check_all_days
            if name == "wires":
                peak_day = D["days"][0]
                cf = compare_flows(sc, D, V, g, [(peak_day, t) for t in range(24)])
                cf.to_csv(RESULTS / f"8a_flows_g{g:.2f}.csv", index=False)
            if name == "co-opt":
                viol = check_plan_in_ac(sc, D, V, g)
                viol.to_csv(RESULTS / f"8b_ac_violations_g{g:.2f}.csv", index=False)
                sc.__init__(p)   # rebuild: 8b added battery loads to the circuit
                bad = check_all_days(g, plan, O, params=p)
                json.dump(bad, open(RESULTS / f"8c_infeasible_days_g{g:.2f}.json", "w"))

    tag = "_unscreened" if unscreened else ""
    with open(RESULTS / f"plans_g{g:.2f}{tag}.json", "w") as f:
        json.dump(plans, f, indent=1, default=str)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--g", type=float, nargs="*", help="growth levels (default: params.yaml)")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--unscreened", action="store_true")
    args = ap.parse_args()
    p = load_params()
    sc = Screener(p)
    rows = []
    for g in args.g or p["growth_levels"]:
        rows += run_level(g, sc, p, validate=args.validate, unscreened=args.unscreened)
    out = RESULTS / ("sweep_unscreened.csv" if args.unscreened else "sweep.csv")
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
