"""Library: battery siting/sizing + line upgrade MILP over LinDistFlow.

The feeder is radial, so every non-head bus j has exactly one incoming line.
Lines are indexed by their child bus: P[j], Q[j], r[j], S[j], z[j] all mean
"the line into bus j". Constraint numbers match the proposal. The one change
is constraint (3) on regulator edges (see below).
"""

import math

import gurobipy as gp
from gurobipy import GRB


def build_milp(D, allow_batt=True, allow_upg=True, quiet=True):
    m = gp.Model("batteries_or_wires")
    if quiet:
        m.Params.OutputFlag = 0
    H, T = D["head"], range(D["nT"])
    N = [j for j in D["buses"] if j != H]
    DT = [(d, t) for d in D["days"] for t in T]
    B = list(D["B"]) if allow_batt else []
    U = list(D["U"]) if allow_upg else []
    Bset = set(B)
    ch, par = D["children"], D["parent"]

    # variables
    P = m.addVars(N, DT, lb=-GRB.INFINITY, name="P")
    Q = m.addVars(N, DT, lb=-GRB.INFINITY, name="Q")
    v = m.addVars(D["buses"], DT, lb=D["vmin"], ub=D["vmax"], name="v")
    E = m.addVars(B, lb=0, name="E")
    y = m.addVars(B, vtype=GRB.BINARY, name="y")
    z = m.addVars(U, vtype=GRB.BINARY, name="z")
    pc = m.addVars(B, DT, lb=0, name="pc")
    pd = m.addVars(B, DT, lb=0, name="pd")
    s = m.addVars(B, DT, lb=0, name="s")

    # objective: battery investment + upgrades + energy at the head LMP + wear
    head = {(d, t): gp.quicksum(P[k, d, t] for k in ch[H]) for (d, t) in DT}
    m.setObjective(
        gp.quicksum(D["cE"] * E[n] + D["F"][n] * y[n] for n in B)
        + gp.quicksum(D["CU"][j] * z[j] for j in U)
        + gp.quicksum(
            D["w"][d]
            * (
                D["lam"][d][t] * head[d, t]
                + D["cdeg"] * gp.quicksum(pd[n, d, t] for n in B)
            )
            for (d, t) in DT
        ),
        GRB.MINIMIZE,
    )

    cK = math.cos(math.pi / D["K"])
    facets = [
        (math.cos(2 * math.pi * k / D["K"]), math.sin(2 * math.pi * k / D["K"]))
        for k in range(D["K"])
    ]
    Uset = set(U)
    for d, t in DT:
        m.addConstr(v[H, d, t] == D["V0"] ** 2, name=f"vhead[{d},{t}]")
        for j in N:
            batt = (pc[j, d, t] - pd[j, d, t]) if j in Bset else 0
            # (1) active power balance
            m.addConstr(
                P[j, d, t] - gp.quicksum(P[k, d, t] for k in ch[j])
                == D["Pd"][j][d][t] + batt,
                name=f"pbal[{j},{d},{t}]",
            )
            # (2) reactive power balance (fixed capacitors inject Q)
            m.addConstr(
                Q[j, d, t] - gp.quicksum(Q[k, d, t] for k in ch[j])
                == D["Qd"][j][d][t] - D["Qcap"].get(j, 0.0),
                name=f"qbal[{j},{d},{t}]",
            )
            # (3) voltage drop. On a regulator edge, the regulator may pick any ratio
            #     in [lo, hi] each hour (two linear inequalities) instead.
            if j in D["reg_range"]:
                lo, hi = D["reg_range"][j]
                m.addConstr(
                    v[j, d, t] >= lo**2 * v[par[j], d, t], name=f"reglo[{j},{d},{t}]"
                )
                m.addConstr(
                    v[j, d, t] <= hi**2 * v[par[j], d, t], name=f"reghi[{j},{d},{t}]"
                )
            else:
                m.addConstr(
                    v[j, d, t]
                    == v[par[j], d, t]
                    - 2 * (D["r"][j] * P[j, d, t] + D["x"][j] * Q[j, d, t]),
                    name=f"vdrop[{j},{d},{t}]",
                )
            # (4) polygonal thermal limit, raised if the upgrade is built
            cap = D["S"][j] + (D["dS"][j] * z[j] if j in Uset else 0)
            for k, (c, sn) in enumerate(facets):
                m.addConstr(
                    c * P[j, d, t] + sn * Q[j, d, t] <= cK * cap,
                    name=f"therm[{j},{d},{t},{k}]",
                )

    last = D["nT"] - 1
    for n in B:
        m.addConstr(E[n] <= D["Ebar"][n] * y[n], name=f"site[{n}]")  # (7)
        for d, t in DT:
            prev = s[n, d, last] if t == 0 else s[n, d, t - 1]  # cyclic day
            m.addConstr(
                s[n, d, t] == prev + D["etac"] * pc[n, d, t] - pd[n, d, t] / D["etad"],
                name=f"soc[{n},{d},{t}]",
            )  # (5)
            m.addConstr(s[n, d, t] <= E[n])  # (6)
            m.addConstr(pc[n, d, t] <= E[n] / D["h"])
            m.addConstr(pd[n, d, t] <= E[n] / D["h"])

    m.update()
    return m, dict(E=E, y=y, z=z, P=P, Q=Q, v=v, pc=pc, pd=pd, s=s)


def solve(m, mip_gap=1e-4, time_limit=None):
    m.Params.MIPGap = mip_gap
    if time_limit:
        m.Params.TimeLimit = time_limit
    m.optimize()
    return m.Status in (GRB.OPTIMAL, GRB.TIME_LIMIT) and m.SolCount > 0


def fix_plan(V, plan):
    """Pin the investments (E, y, z) to a plan from extract(), leaving only dispatch free."""
    for n in V["E"]:
        e = plan["E"].get(n, 0.0)
        V["E"][n].LB = V["E"][n].UB = e
        V["y"][n].LB = V["y"][n].UB = 1 if e > 0 else 0
    for j in V["z"]:
        V["z"][j].LB = V["z"][j].UB = 1 if j in plan["upgrades"] else 0


def extract(V) -> dict:
    """Investment decisions from a solved model."""
    return dict(
        E={n: V["E"][n].X for n in V["E"] if V["E"][n].X > 1e-6},
        sites=[n for n in V["y"] if V["y"][n].X > 0.5],
        upgrades=[j for j in V["z"] if V["z"][j].X > 0.5],
    )


def simultaneous_charge_discharge(V, tol=1e-6):
    """Hours where a battery both charges and discharges (should be none)."""
    return [k for k in V["pc"] if V["pc"][k].X > tol and V["pd"][k].X > tol]
