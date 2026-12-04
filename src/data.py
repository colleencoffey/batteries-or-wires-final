"""Step 5 (costs) and the data dictionary the MILP reads. Per unit on 1 MVA."""

import numpy as np
import pandas as pd

from config import PROC, load_params, require


def crf(r, n):
    return r * (1 + r) ** n / ((1 + r) ** n - 1)


def cost_inputs(p):
    c, h = p["costs"], p["model"]["h"]
    r = c["discount_rate"]
    capex_kwh = require(p, "costs", "battery_capex_per_kw") / h
    fom_kwh = require(p, "costs", "battery_fom_per_kw_yr") / h
    return dict(
        cE=(capex_kwh * crf(r, require(p, "costs", "battery_life_yr")) + fom_kwh)
        * 1000,  # $/MWh-yr
        eta=float(np.sqrt(require(p, "costs", "round_trip_efficiency"))),
        F=require(p, "costs", "site_fixed_cost_per_yr"),
        cdeg=require(p, "costs", "degradation_per_mwh"),
        upg_per_mile_yr=require(p, "costs", "upgrade_cost_per_mile")
        * crf(r, c["upgrade_life_yr"]),
        par_per_mile_yr=require(p, "costs", "parallel_cost_per_mile")
        * crf(r, c["upgrade_life_yr"]),
    )


def load_tables(proc=PROC):
    """Feeder tables written by step5_feeder123.py (123) or step4_feeder13.py (13-node, its own folder)."""
    lines = pd.read_csv(proc / "lines.csv", dtype={"from": str, "to": str, "upgrade_type": str})
    buses = pd.read_csv(proc / "buses.csv", dtype={"bus": str, "parent": str})
    head = buses.loc[buses.is_head, "bus"].iloc[0]
    return lines, buses, head


def make_data(g, U, B, days=None, weights=None, params=None, proc=PROC):
    """MILP inputs at growth level g. U: child buses of candidate upgrade lines.
    B: candidate battery buses. proc: folder with the feeder's lines.csv/buses.csv
    (load shape, prices and representative days always come from PROC)."""
    p = params or load_params()
    m = p["model"]
    lines, buses, head = load_tables(proc)
    alpha = np.load(PROC / "alpha.npy")
    lmp = np.load(PROC / "lmp.npy")
    if days is None:
        rd = pd.read_csv(PROC / "repdays.csv")
        days, weights = rd.day.tolist(), rd.weight.tolist()
    cost = cost_inputs(p)

    L = lines.set_index("to")
    bus_list = buses.bus.tolist()
    children = {b: [] for b in bus_list}
    for f, t in zip(lines["from"], lines["to"]):
        children[f].append(t)
    pb = dict(zip(buses.bus, buses.p_base_mw))
    qb = dict(zip(buses.bus, buses.q_base_mvar))
    nonhead = [j for j in bus_list if j != head]
    feeder_peak = g * sum(pb.values())

    return dict(
        buses=bus_list,
        head=head,
        children=children,
        parent=L["from"].to_dict(),
        r=L.r_pu.to_dict(),
        x=L.x_pu.to_dict(),
        # each regulator picks its ratio every hour within these limits
        reg_range={j: (m["reg_min_ratio"], m["reg_max_ratio"]) for j in L.index[L.kind == "reg"]},
        S=L.rating_mva.to_dict(),
        dS=(L.new_rating_mva - L.rating_mva).clip(lower=0).to_dict(),
        # reconductoring, or a parallel circuit where the line already has the upgrade conductor
        CU=(
            L.length_mi
            * L.upgrade_type.fillna("")
            .map({"parallel": cost["par_per_mile_yr"]})
            .fillna(cost["upg_per_mile_yr"])
        ).to_dict(),
        U=list(U),
        B=list(B),
        days=list(days),
        w=dict(zip(days, weights)),
        nT=24,
        lam={d: lmp[d * 24 : (d + 1) * 24].tolist() for d in days},
        Pd={
            j: {d: (g * pb[j] * alpha[d * 24 : (d + 1) * 24]).tolist() for d in days}
            for j in nonhead
        },
        Qd={
            j: {d: (g * qb[j] * alpha[d * 24 : (d + 1) * 24]).tolist() for d in days}
            for j in nonhead
        },
        Qcap=dict(zip(buses.bus, buses.qcap_mvar)),
        cE=cost["cE"],
        F={n: cost["F"] for n in B},
        Ebar={n: m["ebar_factor"] * feeder_peak for n in B},
        etac=cost["eta"],
        etad=cost["eta"],
        cdeg=cost["cdeg"],
        h=m["h"],
        V0=m["V0"],
        vmin=m["vmin"] ** 2,
        vmax=m["vmax"] ** 2,
        K=m["K"],
    )


def energy_baseline(D):
    """Energy cost of serving the load with no batteries and no limits (lossless)."""
    return sum(
        D["w"][d] * D["lam"][d][t] * sum(D["Pd"][j][d][t] for j in D["Pd"])
        for d in D["days"]
        for t in range(D["nT"])
    )
