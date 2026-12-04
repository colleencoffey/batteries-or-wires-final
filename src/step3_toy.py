"""Step 3: the toy example

Builds Table 3's parameters in the same format make_data() returns, runs
build_milp(), and checks the answers against the hand calculation.
"""

import math

import pandas as pd

from config import RESULTS
from milp import build_milp, solve, extract

COS = math.cos(math.pi / 16)

SCENARIOS = {
    "do-nothing": dict(allow_batt=False, allow_upg=False),
    "wires": dict(allow_batt=False),
    "battery": dict(allow_upg=False),
    "co-opt": dict(),
}


def toy_data():
    return dict(
        buses=["0", "1"],
        head="0",
        children={"0": ["1"], "1": []},
        parent={"1": "0"},
        r={"1": 0.01 / 100},        # 0.01 p.u. on 100 MVA, converted to the 1 MVA base
        x={"1": 0.0},               # unity power factor: Q = 0, so x has no effect
        reg_range={},
        S={"1": 10 / COS},          # rating 10/cos(pi/16) ~ 10.2 MVA
        dS={"1": 5 / COS},          # upgrade adds 5/cos(pi/16) ~ 5.1 MVA
        CU={"1": 200.0},            # upgrade cost, $/day
        U=["1"],
        B=["1"],
        days=[0],
        w={0: 1},                   # one day, so every cost is $/day
        nT=2,
        lam={0: [20.0, 50.0]},      # price, $/MWh: off-peak, peak
        Pd={"1": {0: [6.0, 12.0]}}, # load, MW: off-peak, peak
        Qd={"1": {0: [0.0, 0.0]}},
        Qcap={},
        cE=50.0,                    # battery energy cost, $/MWh per day
        F={"1": 0.0},               # no site cost
        Ebar={"1": 10.0},           # at most 10 MWh
        etac=1.0,
        etad=1.0,
        cdeg=0.0,
        h=1,                        # 1-hour battery
        V0=1.0,
        vmin=0.95**2,               # squared voltage limits, as in the full model
        vmax=1.05**2,
        K=16,
    )


# solve every scenario
D = toy_data()
rows = []
for scenario, flags in SCENARIOS.items():
    m, V = build_milp(D, **flags)
    row: dict = dict(scenario=scenario, feasible=solve(m))
    if row["feasible"]:
        plan = extract(V)
        E = plan["E"].get("1", 0.0)
        z = len(plan["upgrades"])
        P_off = V["P"]["1", 0, 0].X
        P_peak = V["P"]["1", 0, 1].X
        row.update(
            z=z,
            E_MWh=E,
            P_off_MW=P_off,
            P_peak_MW=P_peak,
            battery_cost=D["cE"] * E,
            upgrade_cost=D["CU"]["1"] * z,
            energy_cost=D["lam"][0][0] * P_off + D["lam"][0][1] * P_peak,
            total=m.ObjVal,
            v_peak=V["v"]["1", 0, 1].X,          # squared voltage at bus 1, peak hour
        )
    rows.append(row)

results = pd.DataFrame(rows).set_index("scenario")
results.to_csv(RESULTS / "step3_toy.csv")
print("Table 4 from the model code ($/day; MW; v is squared voltage at bus 1 at peak):")
print(results.round(4).to_string())

# compare with proposal answers in Table 4
TABLE4 = {
    #             z  E  P_off P_peak battery upgrade energy total
    "wires":    (1, 0, 6, 12, 0, 200, 720, 920),
    "battery":  (0, 2, 8, 10, 100, 0, 660, 760),
    "co-opt":   (0, 2, 8, 10, 100, 0, 660, 760),
}
columns = ["z", "E_MWh", "P_off_MW", "P_peak_MW", "battery_cost", "upgrade_cost",
           "energy_cost", "total"]
assert not results.loc["do-nothing", "feasible"], "do-nothing should be infeasible"
for scenario, expected in TABLE4.items():
    for column, value in zip(columns, expected):
        got = float(results.loc[scenario, column])
        assert abs(got - value) < 1e-4, f"{scenario} {column}: got {got}, Table 4 says {value}"

# Voltage: 1 - 2(0.01)(0.12 p.u. on 100 MVA) = 0.9976
assert abs(results.loc["wires", "v_peak"] - 0.9976) < 1e-6, "voltage drop differs from the proposal"

print("\nAll toy checks pass (do nothing infeasible, "
      "wires $920, battery and co-opt $760 with a 2 MWh battery), and the peak voltage "
      "matches the proposal's 0.9976.")
