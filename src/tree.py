"""Library: turn a three-phase feeder into the single-phase radial tree the MILP uses.

build_tables() writes, to the folder it is given (data/processed/ for the 123,
data/processed/feeder13/ for the 13-node):
  lines.csv  one row per edge, keyed by its child bus 'to':
             from, to, kind (line/switch/reg/xfm), dss_name, phases, config, length_mi,
             r_pu, x_pu, rating_mva, new_rating_mva, unbalance, upgrade_type

Upgrades: a line whose conductor is smaller than the upgrade conductor
(costs.upgrade_new_ampacity) is reconductored with it. A line that already has that
conductor or a larger one gets a second, parallel circuit of it instead, which adds its ampacity 
buses.csv  bus, parent, is_head, p_base_mw, q_base_mvar, qcap_mvar
"""

import math

import networkx as nx
import numpy as np
import pandas as pd

from opendss import Feeder, line_name, switch_name
from config import require

BIG = 1e3  # MVA rating for switches and regulators
TINY = 1e-6  # p.u. impedance for switches and regulators


def equiv_z(Z, phases):
    """Single-phase-equivalent impedance per mile (ohms) for a line.
    """
    idx = ["ABC".index(ph) for ph in phases]
    Zs = Z[np.ix_(idx, idx)]
    n = len(idx)
    if n == 1:
        z = Zs[0, 0]
    else:
        z = np.mean(np.diag(Zs)) - (Zs.sum() - np.trace(Zs)) / (n * n - n)
    return z * 3 / n


def unbalance_factors(p):
    """Max phase current / mean phase current for each line at the published loads.
    Every load follows the same shape over time, so this ratio is the same every hour."""
    f = Feeder(p, constant_power=True)
    f.set_loads(1.0)
    f.solve()
    return {
        k: (mx / mean if mean > 0 else 1.0)
        for k, (mx, mean) in f.line_currents().items()
    }


def upgrade_for(amps, new_amps):
    """(ampacity after the upgrade, upgrade type) for a line with ampacity `amps`."""
    if amps < new_amps:
        return new_amps, "reconductor"
    return amps + new_amps, "parallel"


def build_tables(p, net, unb, out_dir):
    """Single-phase tree from a network dict shaped like ieee_feeders.network(): lines, closed
    switches, regulators, optional in-line transformers ('xfmrs': a, b, r_pu, x_pu, and
    optionally rating_mva and unbalance), loads, caps.
    unb: phase-imbalance factor per line dss_name. Writes lines.csv and buses.csv to out_dir."""
    head = p["feeder"]["head_bus"]
    v_ll = p["feeder"]["v_ll_kv"]
    v_ln = v_ll / math.sqrt(3)
    z_base = v_ll**2 / p["base"]["s_base_mva"]
    amp = {int(k): v for k, v in p["ratings"]["ampacity_by_config"].items()}
    missing = [
        c
        for c in sorted(set(net["lines"].config))
        if not isinstance(amp.get(c), (int, float))
    ]
    if missing:
        raise ValueError(
            f"params.yaml: fill in ratings.ampacity_by_config for configuration(s) {missing}"
        )
    new_amps = require(p, "costs", "upgrade_new_ampacity")
    derate = p["ratings"]["derate_for_unbalance"]

    # edges of the undirected graph
    G = nx.Graph()
    for _, l in net["lines"].iterrows():
        n = len(l.phases)
        z = equiv_z(net["Z"][l.config][0], l.phases)
        mi = l.length_ft / 5280
        name = line_name(l.a, l.b)
        upg_amps, upg_type = upgrade_for(amp[l.config], new_amps)
        G.add_edge(
            l.a,
            l.b,
            kind="line",
            dss_name=name,
            phases=l.phases,
            config=l.config,
            length_mi=mi,
            r_pu=z.real * mi / z_base,
            x_pu=z.imag * mi / z_base,
            rating_mva=n * v_ln * amp[l.config] / 1000,
            new_rating_mva=n * v_ln * upg_amps / 1000,
            unbalance=unb.get(name, 1.0),
            upgrade_type=upg_type,
        )
    for _, s in net["switches"].iterrows():
        G.add_edge(
            s.a,
            s.b,
            kind="switch",
            dss_name=switch_name(s.a, s.b),
            phases="ABC",
            config=0,
            length_mi=0.0,
            r_pu=TINY,
            x_pu=TINY,
            rating_mva=BIG,
            new_rating_mva=BIG,
            unbalance=1.0,
        )
    for r in net["regs"]:
        G.add_edge(
            r["at"],
            r["own_node"],
            kind="reg",
            dss_name=r["name"].lower(),
            phases=r["phases"],
            config=0,
            length_mi=0.0,
            r_pu=TINY,
            x_pu=TINY,
            rating_mva=BIG,
            new_rating_mva=BIG,
            unbalance=1.0,
        )
    for x in net.get("xfmrs", []):
        # thermal limit only if the network gives a rating; no upgrade option either way
        rating = x.get("rating_mva", BIG)
        G.add_edge(
            x["a"],
            x["b"],
            kind="xfm",
            dss_name="",
            phases="ABC",
            config=0,
            length_mi=0.0,
            r_pu=x["r_pu"],
            x_pu=x["x_pu"],
            rating_mva=rating,
            new_rating_mva=rating,
            unbalance=x.get("unbalance", 1.0),
        )

    if not nx.is_tree(G):
        raise RuntimeError(f"Not radial; cycle: {nx.find_cycle(G)}")
    parent = {c: par for par, c in nx.bfs_edges(G, head)}
    missing = set(G.nodes) - set(parent) - {head}
    if missing:
        raise RuntimeError(f"Nodes not connected to {head}: {missing}")

    rows = []
    for child, par in parent.items():
        e = dict(G[par][child])
        if derate and (e["kind"] == "line" or (e["kind"] == "xfm" and e["rating_mva"] < BIG)):
            e["rating_mva"] /= e["unbalance"]
            e["new_rating_mva"] /= e["unbalance"]
        rows.append({"from": par, "to": child, **e})
    lines = pd.DataFrame(rows)
    lines["upgrade_type"] = lines["upgrade_type"].fillna("") if "upgrade_type" in lines else ""
    lines.to_csv(out_dir / "lines.csv", index=False)

    # bus loads at today's base (published / published_load_growth)
    gpub = p["loads"]["published_load_growth"]
    L = net["loads"].set_index("node")
    C = net["caps"].set_index("node")
    buses = pd.DataFrame({"bus": [head] + list(parent)})
    buses["parent"] = buses.bus.map(parent)
    buses["is_head"] = buses.bus == head
    buses["p_base_mw"] = (
        buses.bus.map(L[["p1", "p2", "p3"]].sum(axis=1)).fillna(0) / 1000 / gpub
    )
    buses["q_base_mvar"] = (
        buses.bus.map(L[["q1", "q2", "q3"]].sum(axis=1)).fillna(0) / 1000 / gpub
    )
    buses["qcap_mvar"] = (
        buses.bus.map(C[["qa", "qb", "qc"]].sum(axis=1)).fillna(0) / 1000
    )
    buses.to_csv(out_dir / "buses.csv", index=False)

    ln = lines[lines.kind == "line"]
    print(
        f"Buses: {len(buses)} | edges: {len(lines)} "
        f"({len(ln)} lines, {(lines.kind == 'switch').sum()} switches, {(lines.kind == 'reg').sum()} regulators)"
    )
    print(
        f"Base-year peak load: {buses.p_base_mw.sum():.3f} MW "
        f"(published {buses.p_base_mw.sum() * gpub:.3f} MW / {gpub})"
    )
    print(
        f"Line ratings: {ln.rating_mva.min():.2f}-{ln.rating_mva.max():.2f} MVA"
        + (
            f" after unbalance derating (largest factor {ln.unbalance.max():.2f})"
            if derate
            else ""
        )
    )
    return lines, buses
