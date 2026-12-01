"""Figures 1 and 4 from results/sweep.csv.

Run:  python plot_results.py
"""

import matplotlib.pyplot as plt
import pandas as pd

from src.config import RESULTS

df = pd.read_csv(RESULTS / "sweep.csv")
ok = df[df.feasible]

fig, ax = plt.subplots(figsize=(7, 4.5))
for name, grp in ok.groupby("scenario"):
    ax.plot(grp.g, grp.cost_above_energy / 1e3, marker="o", label=name)
for name, grp in df[~df.feasible].groupby("scenario"):
    ax.scatter(grp.g, [0] * len(grp), marker="x", color="k")
ax.set_xlabel("Load growth multiplier g")
ax.set_ylabel("Annual cost above energy bill (k$/yr)")
ax.set_title("Batteries vs. wires as load grows (x = infeasible)")
ax.legend()
fig.tight_layout()
fig.savefig(RESULTS / "fig1_cost_vs_g.png", dpi=200)

co = ok[ok.scenario == "co-opt"]
fig, ax1 = plt.subplots(figsize=(7, 4.5))
ax1.plot(co.g, co.batt_MWh, marker="o", color="tab:blue")
ax1.set_xlabel("Load growth multiplier g")
ax1.set_ylabel("Battery energy (MWh)", color="tab:blue")
ax2 = ax1.twinx()
ax2.step(co.g, co.n_upgrades, where="mid", color="tab:red")
ax2.set_ylabel("Line upgrades built", color="tab:red")
ax1.set_title("Co-optimized plan: storage vs. wires")
fig.tight_layout()
fig.savefig(RESULTS / "fig4_plan_vs_g.png", dpi=200)
print("Saved figures to results/")
