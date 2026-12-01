"""Step 9: print one summary of every step's results and save the figures.

Reads the CSVs written by steps 3-8. A step that has not been run yet is skipped.

Run:  uv run src/step9_summary.py
"""

import matplotlib.pyplot as plt
import pandas as pd

from config import PROC, RESULTS

pd.set_option("display.width", 160)


def read(name):
    """A results CSV, or None (with a note) if that step has not been run."""
    file = RESULTS / name
    if not file.exists():
        print(f"  ({name} not found: run that step first)")
        return None
    return pd.read_csv(file, dtype={"feeder": str, "sites": str, "upgrades": str})


def header(title):
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def cost_table(sweep):
    """Cost above the no-limits energy bill (k$/yr): one row per growth level, one column per
    scenario. '-' means infeasible."""
    table = pd.DataFrame(index=sorted(sweep.g.unique()), columns=["wires", "battery", "co-opt"])
    table.index.name = "g"
    for _, row in sweep.iterrows():
        if row.feasible:
            table.loc[row.g, row.scenario] = round(row.cost_above_energy / 1000, 1) + 0.0
        else:
            table.loc[row.g, row.scenario] = "-"
    return table


# ------------------------------------------------------------------ step 1
header("Step 3. 2-bus toy: model code vs. hand calculation ($/day)")
toy = read("step3_toy.csv")
if toy is not None:
    toy = toy.set_index(["rating", "scenario"])
    hand = {"do-nothing": "infeasible", "wires": 920.0, "battery": 760.0, "co-opt": 760.0}
    print(f"{'scenario':12s} {'16-gon (model)':>15s} {'exact circle':>13s} {'hand calc':>11s}")
    for scenario in ["do-nothing", "wires", "battery", "co-opt"]:
        if toy.loc[("polygon", scenario), "feasible"]:
            polygon = f"{toy.loc[('polygon', scenario), 'cost']:.1f}"
            exact = f"{toy.loc[('exact', scenario), 'cost']:.1f}"
        else:
            polygon = "infeasible"
            exact = "infeasible"
        print(f"{scenario:12s} {polygon:>15s} {exact:>13s} {str(hand[scenario]):>11s}")
    print("The polygon limits the line to cos(pi/16) x 10 = 9.81 MW, so the battery shaves 2.19 MW, not 2.")
    print("With the rating set on the true circle, the solver reproduces the hand calculation.")

# ------------------------------------------------------------------ step 2
header("Step 4. IEEE 13-node feeder: dispatch-only test (fixed plan, g = 1.0)")
checks = read("step4_dispatch_checks.csv")
if checks is not None:
    print(checks.to_string(index=False))

# ------------------------------------------------------------------ step 3
header("Step 6. Scenario sweep on the IEEE 13-node and IEEE 123 feeders")
all_feeders = read("step6_sweep.csv")
if all_feeders is not None:
    for feeder in ["13", "123"]:
        one = all_feeders[all_feeders.feeder == feeder]
        coopt = one[(one.scenario == "co-opt") & one.feasible]
        print(f"\nIEEE {feeder}: cost above energy bill (k$/yr)")
        print(cost_table(one).to_string())
        print(f"\nIEEE {feeder}: co-opt plan")
        print(coopt[["g", "batt_MWh", "sites", "upgrades"]].fillna("").round(2).to_string(index=False))

    # The rest of this section is about the 123
    sweep = all_feeders[all_feeders.feeder == "123"]
    coopt = sweep[(sweep.scenario == "co-opt") & sweep.feasible]

    # The screen: how many buses it keeps as battery sites
    last = sweep.iloc[-1]
    n_sites = int(last.n_candidate_sites)
    n_buses = int(last.n_buses) - 1
    print(f"\nScreen: keeps {n_sites} of {n_buses} non-head buses as battery sites.")
    print("The overloaded trunk leaves the substation, so every bus but the regulator output is downstream")
    print("of it. An unscreened run would add only that bus, which cannot relieve the trunk.")

    # Why wires-only fails at high growth: an overloaded line that one upgrade cannot fix.
    # Each line can be upgraded once, which multiplies its rating by new_rating / rating.
    lines = pd.read_csv(PROC / "lines.csv", dtype={"from": str, "to": str}).set_index("to")
    print("\nWhy wires-only becomes infeasible (AC screen peak loading vs. the most one upgrade can add):")
    for g in sorted(sweep.g.unique()):
        screen_file = RESULTS / f"screen_g{g:.2f}.csv"
        if g < 1.4 or not screen_file.exists():
            continue
        screen = pd.read_csv(screen_file, dtype={"line_to": str}).set_index("line_to")
        too_big = []
        for line in screen.index:
            needs = screen.loc[line, "peak_loading"]
            upgrade_gives = lines.loc[line, "new_rating_mva"] / lines.loc[line, "rating_mva"]
            if needs > upgrade_gives:
                too_big.append(f"line into {line}: needs x{needs:.3f}, upgrade gives x{upgrade_gives:.3f}")
        if too_big:
            print(f"  g={g:.2f}: " + "; ".join(too_big))
        else:
            print(f"  g={g:.2f}: every overload fits within one upgrade")

    # Figure 1: cost vs. growth for each scenario
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for scenario in ["wires", "battery", "co-opt"]:
        ok = sweep[(sweep.scenario == scenario) & sweep.feasible]
        ax.plot(ok.g, ok.cost_above_energy / 1000, marker="o", label=scenario)
    infeasible = sweep[~sweep.feasible]
    ax.scatter(infeasible.g, [0] * len(infeasible), marker="x", color="k")
    ax.set_xlabel("Load growth multiplier g")
    ax.set_ylabel("Annual cost above energy bill (k$/yr)")
    ax.set_title("Batteries vs. wires as load grows (x = infeasible)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS / "fig1_cost_vs_g.png", dpi=200)

    # Figure 4: what the co-optimized plan builds
    fig, ax1 = plt.subplots(figsize=(7, 4.5))
    ax1.plot(coopt.g, coopt.batt_MWh, marker="o", color="tab:blue")
    ax1.set_xlabel("Load growth multiplier g")
    ax1.set_ylabel("Battery energy (MWh)", color="tab:blue")
    ax2 = ax1.twinx()
    ax2.step(coopt.g, coopt.n_upgrades, where="mid", color="tab:red")
    ax2.set_ylabel("Line upgrades built", color="tab:red")
    ax1.set_title("Co-optimized plan: storage vs. wires")
    fig.tight_layout()
    fig.savefig(RESULTS / "fig4_plan_vs_g.png", dpi=200)
    print(f"\nSaved {RESULTS / 'fig1_cost_vs_g.png'} and {RESULTS / 'fig4_plan_vs_g.png'}")

# ------------------------------------------------------------------ step 4
header("Step 7. Battery-cost sensitivity (IEEE 123, co-opt)")
bcost = read("step7_battery_cost.csv")
if bcost is not None:
    bcost = bcost[bcost.feasible]
    print("Battery MWh built (rows: battery cost as a fraction of today's; columns: g):")
    table = bcost.pivot(index="batt_cost_scale", columns="g", values="batt_MWh")
    print(table.sort_index(ascending=False).round(2).to_string())
    print()
    for g in sorted(bcost.g.unique()):
        at_g = bcost[bcost.g == g]
        built = at_g[at_g.batt_MWh > 1e-6]
        if len(built) > 0:
            print(f"  g={g:.2f}: co-opt first builds a battery at {built.batt_cost_scale.max():.0%} of today's cost")
        else:
            print(f"  g={g:.2f}: no battery even at the lowest cost tested")

# ------------------------------------------------------------------ step 5
header("Step 8. AC checks of the linear model (IEEE 123)")
ac = read("step8_ac_checks.csv")
if ac is not None:
    print(ac.drop(columns=["infeasible_days"]).round(3).to_string(index=False))
