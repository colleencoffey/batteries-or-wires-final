"""Step 8: validation.

compare_flows()     8a  LinDistFlow vs OpenDSS (and Kersting) at the same loads
check_plan_in_ac()  8b  put a plan's batteries and upgrades into OpenDSS, check limits
check_all_days()    8c  fix the investments, solve operations for all 365 days
"""

import math

import numpy as np
import pandas as pd
import opendssdirect as dss

from data import make_data
from milp import build_milp, solve, fix_plan


def _line_p_mw(name):
    dss.Lines.Name(name)
    nc = dss.CktElement.NumConductors()
    return sum(dss.CktElement.Powers()[0 : 2 * nc : 2]) / 1000.0


def compare_flows(sc, D, V, g, hours):
    """V from a model without batteries (wires-only). hours: (day, hour) pairs in D['days']."""
    rows = []
    lines = sc.lines[sc.lines.kind == "line"]
    for d, t in hours:
        sc.solve_hour(g, d, t)
        vac = sc.feeder.phase_voltages()
        for _, l in lines.iterrows():
            j = l.to
            rows.append(
                dict(
                    day=d,
                    hour=t,
                    line_to=j,
                    p_ac=_line_p_mw(l.dss_name),
                    p_lin=V["P"][j, d, t].X,
                    v_ac=np.mean(list(vac[j].values())),
                    v_lin=math.sqrt(max(V["v"][j, d, t].X, 0)),
                )
            )
    df = pd.DataFrame(rows)
    df["p_err_mw"] = df.p_lin - df.p_ac
    df["v_err"] = df.v_lin - df.v_ac
    print(
        f"8a: max |flow error| {df.p_err_mw.abs().max() * 1000:.1f} kW "
        f"(LinDistFlow ignores losses, so a few % low at the head is expected)"
    )
    print(
        f"    max |voltage error| {df.v_err.abs().max():.4f} p.u. (phase-average). The MILP "
        "picks its own regulator ratios each hour, so voltages are not directly comparable."
    )
    return df


def _add_battery_load(bus):
    dss.Circuit.SetActiveBus(bus)
    nodes = [n for n in dss.Bus.Nodes() if n > 0]
    v_ll = dss.Bus.kVBase() * math.sqrt(3)
    kv = v_ll if len(nodes) > 1 else v_ll / math.sqrt(3)
    name = f"batt_{bus}"
    dss.Text.Command(
        f"New Load.{name} bus1={bus}.{'.'.join(map(str, nodes))} phases={len(nodes)} "
        f"kV={kv:.4f} kW=0 kvar=0 model=1"
    )
    return name


def check_plan_in_ac(sc, D, V, g):
    """Returns a table of overloads and voltage violations on the three-phase model.
    Rebuild the Screener afterwards: this adds battery loads to the OpenDSS circuit."""
    upgraded = [j for j in V["z"] if V["z"][j].X > 0.5]
    batt = {n: _add_battery_load(n) for n in V["E"] if V["E"][n].X > 1e-6}
    viol = []
    for d in D["days"]:
        for t in range(D["nT"]):
            sc.feeder.set_loads(g * sc.alpha[d * 24 + t] / sc.gpub)
            for n, name in batt.items():
                dss.Loads.Name(name)
                dss.Loads.kW(1000 * (V["pc"][n, d, t].X - V["pd"][n, d, t].X))
            sc.feeder.solve()
            for j, val in sc.loadings(upgraded).items():
                if val > 1.0 + 1e-3:
                    viol.append(
                        dict(day=d, hour=t, kind="overload", element=j, value=val)
                    )
            for bus, ph in sc.feeder.phase_voltages().items():
                lo, hi = min(ph.values()), max(ph.values())
                if lo < 0.95 or hi > 1.05:
                    viol.append(
                        dict(
                            day=d,
                            hour=t,
                            kind="voltage",
                            element=bus,
                            value=lo if lo < 0.95 else hi,
                        )
                    )
    out = pd.DataFrame(viol)
    print(f"8b: {len(out)} violations on the three-phase AC model")
    return out


def check_all_days(g, plan, U_all, params=None):
    """Fix investments from milp.extract(); solve each day's operation alone."""
    sites, bad = list(plan["E"]), []
    for d in range(365):
        D = make_data(g, U=U_all, B=sites, days=[d], weights=[1], params=params)
        m, V = build_milp(D, allow_batt=bool(sites))
        fix_plan(V, plan)
        if not solve(m):
            bad.append(d)
    print(f"8c: {len(bad)} of 365 days infeasible with the fixed plan: {bad[:20]}")
    return bad
