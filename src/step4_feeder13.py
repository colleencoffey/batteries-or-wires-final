"""Step 4: the IEEE 13-node feeder.

     Builds the single-phase tree tables with the same readers and builder as the 123 bus system
     (ieee_feeders.py and tree.build_tables). 
"""

import copy

import networkx as nx
import numpy as np
import pandas as pd

from opendss import line_name
from config import PROC, RESULTS, load_params, path
from data import make_data
from ieee_feeders import read_caps, read_impedances, read_lines, read_loads
from milp import build_milp, solve, fix_plan, simultaneous_charge_discharge
from tree import build_tables

OUT = PROC / "feeder13"

# Phases of each line configuration (from config data.xls and UG config.xls)
PHASES = {601: "ABC", 602: "ABC", 603: "BC", 604: "AC", 605: "C", 606: "ABC", 607: "A"}

# The study's parameters
p = load_params()
p13 = copy.deepcopy(p)
p13["feeder"]["xls_dir"] = p["feeder13"]["xls_dir"]
p13["feeder"]["head_bus"] = p["feeder13"]["head_bus"]
p13["feeder"]["v_ll_kv"] = p["feeder13"]["v_ll_kv"]
p13["ratings"]["ampacity_by_config"] = p["feeder13"]["ampacity_by_config"]
HEAD = p13["feeder"]["head_bus"]


def read_distributed_load():
    """The 632-671 distributed load, as two half-size spot loads at its ends."""
    sheet = pd.read_excel(
        path(p13["feeder"]["xls_dir"]) / "Distributed Load Data.xls", header=None
    )
    row = sheet.iloc[4]
    node_a = str(int(row[0]))
    node_b = str(int(row[1]))
    conn = str(row[2]).strip().upper()[0]         
    half = dict(
        conn=conn,
        p1=row[3] / 2,
        q1=row[4] / 2,
        p2=row[5] / 2,
        q2=row[6] / 2,
        p3=row[7] / 2,
        q3=row[8] / 2,
    )
    return pd.DataFrame([dict(node=node_a, **half), dict(node=node_b, **half)])


def feeder13_network():
    """The 13-node feeder in the same dict shape as ieee_feeders.network()."""
    lines = read_lines(p13, PHASES)
    # The regulator sits at 650 on line 650-632. The line now starts at the regulator's node
    lines.loc[lines.a == HEAD, "a"] = "rg60"
    regulator = dict(name="RG60", at=HEAD, own_node="rg60", phases="ABC")

    # 500 kVA, R 1.1 %, X 2 % (Transformer data.xls), converted to the 1 MVA base
    transformer = dict(a="633", b="634", r_pu=0.011 / 0.5, x_pu=0.02 / 0.5)
    if p["feeder13"]["limit_transformer"]:
        transformer["rating_mva"] = 0.5

    # Spot loads plus the distributed load. load_rows keeps one row per load with its
    # connection;
    # loads has one row per node, for the tree's base loads.
    columns = ["node", "conn", "p1", "q1", "p2", "q2", "p3", "q3"]
    load_rows = pd.concat([read_loads(p13)[columns], read_distributed_load()[columns]])
    loads = load_rows.drop(columns="conn").groupby("node", as_index=False).sum()

    return dict(
        lines=lines,
        switches=pd.DataFrame([dict(a="671", b="692")]),
        regs=[regulator],
        xfmrs=[transformer],
        loads=loads,
        load_rows=load_rows,
        caps=read_caps(p13),
        Z=read_impedances("impedances13.csv"),
    )


# Nominal phase voltages (p.u. magnitude, balanced): A at 0, B at -120, C at +120 degrees
V_PHASE = np.exp(1j * np.radians([0.0, -120.0, 120.0]))
DELTA_PAIRS = [(0, 1), (1, 2), (2, 0)]  # p1/p2/p3 of a delta load: AB, BC, CA


def node_currents(net):
    """Phase currents (3 complex values, arbitrary units) drawn at each node at nominal
    voltage: I = conj(S / V). A wye load on phase k draws its current on phase k. A delta
    load between phases x and y draws I_xy on phase x and -I_xy on phase y. Capacitors are
    wye and inject current (negative kvar)."""
    current = {}

    def add(node, i3):
        current[node] = current.get(node, np.zeros(3, complex)) + i3

    for _, row in net["load_rows"].iterrows():
        s3 = np.array([row.p1 + 1j * row.q1, row.p2 + 1j * row.q2, row.p3 + 1j * row.q3])
        i3 = np.zeros(3, complex)
        if row.conn == "D":
            for k, (x, y) in enumerate(DELTA_PAIRS):
                i_xy = np.conj(s3[k] / (V_PHASE[x] - V_PHASE[y]))
                i3[x] += i_xy
                i3[y] -= i_xy
        else:
            i3 = np.conj(s3 / V_PHASE)
        add(row.node, i3)
    for _, row in net["caps"].iterrows():
        s3 = -1j * np.array([row.qa, row.qb, row.qc])
        add(row.node, np.conj(s3 / V_PHASE))
    return current


def imbalance_factors(net):
    """Max / mean phase current through each line (and the transformer), from the currents
    of every load downstream of it.

    The 123 gets this ratio from an OpenDSS power flow. The 13-node has no OpenDSS model,
    so this comes from the loads' phase currents at nominal voltage, which ignores
    losses and voltage drop.
    Returns ({line name: factor}, transformer factor)."""
    # the feeder as a tree rooted at the head
    edges = list(zip(net["lines"].a, net["lines"].b))
    edges += [(HEAD, "rg60"), ("671", "692"), ("633", "634")]
    tree = nx.bfs_tree(nx.Graph(edges), HEAD)
    current = node_currents(net)

    def factor(top, phases):
        downstream = np.zeros(3, complex)
        for node in [top] + list(nx.descendants(tree, top)):
            downstream += current.get(node, np.zeros(3, complex))
        magnitudes = np.abs(downstream[["ABC".index(ph) for ph in phases]])
        return magnitudes.max() / magnitudes.mean() if magnitudes.mean() > 0 else 1.0

    lines = {
        line_name(line.a, line.b): factor(line.b, line.phases)
        for _, line in net["lines"].iterrows()
    }
    return lines, factor("634", "ABC")


# ---------------------------------------------------------------- 1. tables
net = feeder13_network()
line_factors, xfm_factor = imbalance_factors(net)
net["xfmrs"][0]["unbalance"] = xfm_factor
OUT.mkdir(parents=True, exist_ok=True)
lines, buses = build_tables(p13, net, line_factors, OUT)
print("(IEEE's published total: 3466 kW)\n")
show = [
    "from",
    "to",
    "kind",
    "phases",
    "length_mi",
    "rating_mva",
    "new_rating_mva",
    "unbalance",
    "upgrade_type",
]
print(lines[show].round(3).to_string(index=False))

# ---------------------------------------------------------------- 2. dispatch-only test
BATT_BUS = "675"
BATT_MWH = 1.0
D = make_data(1.0, U=[], B=[BATT_BUS], params=p, proc=OUT)
m, V = build_milp(D, allow_upg=False)
fix_plan(V, {"E": {BATT_BUS: BATT_MWH}, "upgrades": []})
assert solve(m), "dispatch-only model infeasible at g = 1.0"
hours = [(d, t) for d in D["days"] for t in range(D["nT"])]

# (a) lossless power balance: head import = total load + battery charging - discharging
balance_err = 0.0
for d, t in hours:
    head_import = sum(V["P"][child, d, t].X for child in D["children"][D["head"]])
    total_load = sum(D["Pd"][bus][d][t] for bus in D["Pd"])
    battery = V["pc"][BATT_BUS, d, t].X - V["pd"][BATT_BUS, d, t].X
    balance_err = max(balance_err, abs(head_import - total_load - battery))

# (b) with power flowing away from the substation, voltage cannot rise along a line
# (regulators are skipped: they are allowed to raise voltage)
voltage_rises = 0
for bus, parent in D["parent"].items():
    if bus in D["reg_range"]:
        continue
    for d, t in hours:
        forward = V["P"][bus, d, t].X >= 0 and V["Q"][bus, d, t].X >= 0
        if forward and V["v"][bus, d, t].X > V["v"][parent, d, t].X + 1e-6:
            voltage_rises += 1

# (c) the battery should buy cheap energy and sell it back when prices are higher
charged = charge_cost = discharged = discharge_value = 0.0
for d, t in hours:
    weight, price = D["w"][d], D["lam"][d][t]
    charged += weight * V["pc"][BATT_BUS, d, t].X
    charge_cost += weight * V["pc"][BATT_BUS, d, t].X * price
    discharged += weight * V["pd"][BATT_BUS, d, t].X
    discharge_value += weight * V["pd"][BATT_BUS, d, t].X * price
price_charge = charge_cost / charged
price_discharge = discharge_value / discharged

# (d) never charging and discharging in the same hour
both = simultaneous_charge_discharge(V)

checks = pd.DataFrame(
    [
        dict(
            check="a: head import = load + battery (lossless)",
            value=f"{balance_err:.1e} MW",
            passed=balance_err < 1e-6,
        ),
        dict(
            check="b: voltage never rises along forward flow",
            value=voltage_rises,
            passed=voltage_rises == 0,
        ),
        dict(
            check="c: charge price < discharge price ($/MWh)",
            value=f"{price_charge:.1f} < {price_discharge:.1f}",
            passed=price_charge < price_discharge,
        ),
        dict(
            check="d: no simultaneous charge/discharge",
            value=len(both),
            passed=len(both) == 0,
        ),
    ]
)
checks.to_csv(RESULTS / "step4_dispatch_checks.csv", index=False)
print(
    f"\nDispatch-only test, {BATT_MWH} MWh battery at {BATT_BUS}, no upgrades, g = 1.0"
)
print(checks.to_string(index=False))
assert checks.passed.all(), "a dispatch check failed"
