"""Step 3: the proposal's 2-bus toy (Table 3), solved with the real model code.

Builds the toy's data in the same dict format make_data() returns, passes it to
build_milp(), and compares each scenario with the hand calculation (Table 4).

The model's thermal limit is a 16-sided polygon drawn INSIDE the circle, so the line
can carry at most cos(pi/16) x 10 = 9.808 MW, not 10 MW. The battery then has to
shave 2.19 MW instead of 2, which moves the battery cases from 760 to 763.8 $/day.
Solving again with the rating raised by 1/cos(pi/16), so the polygon touches the
true 10 MW circle, reproduces the hand numbers exactly.

Run:  uv run src/step3_toy.py
"""

import math

import pandas as pd

from config import RESULTS
from milp import build_milp, solve, extract

POLYGON = 10.0                              # the 10 MW rating, as the model uses it
EXACT = 10.0 / math.cos(math.pi / 16)       # rating that puts the polygon's edge at 10 MW

SCENARIOS = {
    "do-nothing": dict(allow_batt=False, allow_upg=False),
    "wires": dict(allow_batt=False),
    "battery": dict(allow_upg=False),
    "co-opt": dict(),
}


def toy_data(rating_mw):
    """Table 3: bus 0 (substation) -> bus 1, one day of two 1-hour periods (off-peak, peak)."""
    return dict(
        buses=["0", "1"],
        head="0",
        children={"0": ["1"], "1": []},
        parent={"1": "0"},
        r={"1": 0.01},
        x={"1": 0.01},
        reg_range={},
        S={"1": rating_mw},         # line rating (MW, unity power factor)
        dS={"1": 4.0},              # the upgrade adds 4 MW
        CU={"1": 200.0},            # upgrade cost, $/day
        U=["1"],
        B=["1"],
        days=[0],
        w={0: 1},
        nT=2,
        lam={0: [20.0, 50.0]},      # price, $/MWh: off-peak, peak
        Pd={"1": {0: [6.0, 12.0]}}, # load, MW: off-peak, peak
        Qd={"1": {0: [0.0, 0.0]}},
        Qcap={},
        cE=50.0,                    # battery cost, $/MWh per day
        F={"1": 0.0},               # no site cost
        Ebar={"1": 10.0},           # at most 10 MWh
        etac=1.0,
        etad=1.0,
        cdeg=0.0,
        h=1,                        # 1-hour battery
        V0=1.0,
        vmin=0.0,                   # voltage never binds in the toy
        vmax=4.0,
        K=16,
    )


# ---------------------------------------------------------------- solve every case
rows = []
for rating_name, rating_mw in [("polygon", POLYGON), ("exact", EXACT)]:
    for scenario, flags in SCENARIOS.items():
        m, V = build_milp(toy_data(rating_mw), **flags)
        row: dict = dict(rating=rating_name, scenario=scenario, feasible=solve(m))
        if row["feasible"]:
            plan = extract(V)
            row["cost"] = m.ObjVal
            row["battery_MWh"] = plan["E"].get("1", 0.0)
            row["upgrade"] = len(plan["upgrades"])
            row["line_offpeak_MW"] = V["P"]["1", 0, 0].X
            row["line_peak_MW"] = V["P"]["1", 0, 1].X
        rows.append(row)

results = pd.DataFrame(rows).set_index(["rating", "scenario"])
results.to_csv(RESULTS / "step3_toy.csv")
print(results.round(3).to_string())

# ---------------------------------------------------------------- compare with the hand calculation
# With the polygon, the battery shaves 12 - 9.808 = 2.19 MW at peak and recharges it off-peak.
shave = 12 - 10 * math.cos(math.pi / 16)
polygon_battery_cost = 50 * shave + 20 * (6 + shave) + 50 * (12 - shave)

expected = {
    ("polygon", "wires"): 920.0,
    ("polygon", "battery"): polygon_battery_cost,
    ("polygon", "co-opt"): polygon_battery_cost,
    ("exact", "wires"): 920.0,
    ("exact", "battery"): 760.0,           # the proposal's Table 4
    ("exact", "co-opt"): 760.0,
}
for case, cost in expected.items():
    got = float(results.loc[case, "cost"])
    assert abs(got - cost) < 1e-3, f"{case}: got {got}, expected {cost}"
assert not results.loc[("polygon", "do-nothing"), "feasible"], "do-nothing should be infeasible"
assert not results.loc[("exact", "do-nothing"), "feasible"], "do-nothing should be infeasible"

print(f"\nAll toy checks pass. Wires: 920. Battery and co-opt: 760 with the exact rating, "
      f"{polygon_battery_cost:.1f} with the 16-sided polygon.")
