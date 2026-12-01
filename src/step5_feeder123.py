"""Step 5: the IEEE 123-node feeder, from Kersting's spreadsheets to the tables the MILP reads.

  1. Read the spreadsheets and print a summary (3,490 kW of spot load).
  2. Write the three-phase OpenDSS model and check it against Kersting's published
     voltages and regulator taps.
  3. Build the single-phase tree tables (impedances, ratings, regulators, base loads)
     in data/processed/lines.csv and buses.csv.

Needs data/raw/feeder123/ (unzipped feeder123.zip) and params.yaml.

Run:  uv run src/step5_feeder123.py
"""

from config import PROC, load_params
from kersting import network
from opendss import Feeder, compare_published, regulator_taps
from tree import build_tables, unbalance_factors

p = load_params()

# ---------------------------------------------------------------- 1. read the spreadsheets
net = network(p)
loads = net["loads"]
caps = net["caps"]
print(f"Lines: {len(net['lines'])} | closed switches: {len(net['switches'])} | "
      f"open switches: {len(net['open_switches'])} | load nodes: {len(loads)}")
print(f"Total spot load: {loads[['p1', 'p2', 'p3']].sum().sum():.0f} kW, "
      f"{loads[['q1', 'q2', 'q3']].sum().sum():.0f} kvar (Kersting: 3490 kW)")
print(f"Capacitors: {caps[['qa', 'qb', 'qc']].sum().sum():.0f} kvar")
for reg in net["regs"]:
    print(f"{reg['name']}: {reg['at']} -> {reg['own_node']}, ratios {reg['ratios']}")

# ---------------------------------------------------------------- 2. OpenDSS model vs. Kersting
print()
compare_published(p)

# With regulator controls on, the taps should settle near Kersting's values
feeder = Feeder(p, constant_power=False, regcontrol=True)
feeder.set_loads(1.0)
feeder.solve()
print("\nTaps chosen by the regulator controls at the published loads "
      "(Kersting: RG1 7, RG2 -1, RG3 0/-1, RG4 8/1/5):")
for name, ratio in regulator_taps().items():
    print(f"  {name}: tap {round((ratio - 1) / 0.00625):+d}")

# ---------------------------------------------------------------- 3. single-phase tree tables
print()
if p["ratings"]["derate_for_unbalance"]:
    unbalance = unbalance_factors(p)
else:
    unbalance = {}
build_tables(p, net, unbalance, PROC)
print(f"Saved {PROC / 'lines.csv'} and {PROC / 'buses.csv'}")
