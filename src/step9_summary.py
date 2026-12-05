"""Step 9: prints a summary of every step's results and saves the figures.
"""

import matplotlib.pyplot as plt
import pandas as pd

from config import PROC, RESULTS, load_params

pd.set_option("display.width", 160)


def read(name):
    """A results CSV, or None if that step has not been run."""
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
header("Step 3. 2-bus toy: model code vs. the proposal's Table 4 ($/day)")
toy = read("step3_toy.csv")
if toy is not None:
    toy = toy.set_index("scenario")
    hand = {"do-nothing": "infeasible", "wires": 920.0, "battery": 760.0, "co-opt": 760.0}
    print(f"{'scenario':12s} {'model':>11s} {'Table 4':>11s} {'battery MWh':>12s}")
    for scenario in ["do-nothing", "wires", "battery", "co-opt"]:
        if toy.loc[scenario, "feasible"]:
            model = f"{toy.loc[scenario, 'total']:.1f}"
            mwh = f"{toy.loc[scenario, 'E_MWh']:.2f}"
        else:
            model, mwh = "infeasible", ""
        print(f"{scenario:12s} {model:>11s} {str(hand[scenario]):>11s} {mwh:>12s}")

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

    # 123 node system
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

    # Figure 1 (IEEE 123) and Figure 2 (IEEE 13): cost vs. growth for each scenario.
    def cost_figure(rows_all, title, path):
        fig, ax = plt.subplots(figsize=(7, 4.5))
        style = {
            "wires":   dict(color="tab:blue",   lw=5, alpha=0.5, marker="o", ms=9),
            "battery": dict(color="tab:orange", lw=2, marker="o"),
            "co-opt":  dict(color="tab:green",  lw=2, ls="--", marker="o", ms=5),
        }
        top = rows_all.loc[rows_all.feasible, "cost_above_energy"].max() / 1000
        offset = {"wires": 0.03 * top, "battery": 0.0, "co-opt": -0.03 * top}
        for scenario in ["wires", "battery", "co-opt"]:
            rows = rows_all[rows_all.scenario == scenario]
            ok = rows[rows.feasible]
            ax.plot(ok.g, ok.cost_above_energy / 1000, label=scenario, **style[scenario])
            bad = rows[~rows.feasible]
            ax.scatter(bad.g, [offset[scenario]] * len(bad), marker="x",
                       color=style[scenario]["color"], zorder=3)
        ax.set_xlabel("Load growth multiplier g")
        ax.set_ylabel("Added annual cost (k$/yr)")
        ax.set_title(title)
        ax.legend()
        fig.tight_layout()
        fig.savefig(path, dpi=200)

    cost_figure(sweep, "IEEE 123: batteries vs. wires as load grows (x = infeasible)",
                RESULTS / "fig1_cost_vs_g.png")
    cost_figure(all_feeders[all_feeders.feeder == "13"],
                "IEEE 13: batteries vs. wires as load grows (x = infeasible)",
                RESULTS / "fig2_cost_vs_g_13node.png")

    # Figure 3: peak loading of the trunk segments vs. growth (AC screen, no upgrades or batteries)
    trunk = ["1", "7", "8", "13"]                     # 149-1, 1-7, 7-8, 8-13
    loading = {j: [] for j in trunk}
    gs = []
    for g in sorted(sweep.g.unique()):
        screen_file = RESULTS / f"screen_g{g:.2f}.csv"
        if not screen_file.exists():
            continue
        screen = pd.read_csv(screen_file, dtype={"line_to": str}).set_index("line_to")
        gs.append(g)
        for j in trunk:
            loading[j].append(screen.loc[j, "peak_loading"])
    one_upgrade = lines.loc["1", "new_rating_mva"] / lines.loc["1", "rating_mva"]
    margin = load_params()["screen"]["margin"]
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for j, mk in zip(trunk, ["o", "s", "^", "D"]):
        ax.plot(gs, loading[j], marker=mk, label=f"line {lines.loc[j, 'from']}-{j}")
    ax.axhline(one_upgrade, color="k", ls="--", lw=1)
    ax.text(gs[-1], one_upgrade + 0.02, f"after one upgrade (x{one_upgrade:.2f})", ha="right", va="bottom")
    ax.axhline(1.0, color="grey", ls=":", lw=1)
    ax.text(gs[-1], 1.02, "existing rating", ha="right", va="bottom", color="grey")
    ax.axhline(margin, color="grey", ls="-", lw=0.6, alpha=0.6)
    ax.text(gs[-1], margin - 0.02, f"screen threshold ({margin:.2f})", ha="right", va="top", color="grey")
    ax.set_xlabel("Load growth multiplier g")
    ax.set_ylabel("Peak loading / existing rating (AC power flow)")
    ax.set_title("IEEE 123 Node Feeder")
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(RESULTS / "fig3_trunk_loading_vs_g.png", dpi=200)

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
    print(f"\nSaved {RESULTS / 'fig1_cost_vs_g.png'}, {RESULTS / 'fig2_cost_vs_g_13node.png'}, "
          f"{RESULTS / 'fig3_trunk_loading_vs_g.png'} "
          f"and {RESULTS / 'fig4_plan_vs_g.png'}")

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
