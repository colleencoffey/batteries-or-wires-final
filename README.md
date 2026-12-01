# Batteries or Wires? (IEEE 123 node test feeder)

Battery siting and sizing versus line upgrades on the IEEE 123 feeder as load grows, built directly from Kersting's spreadsheets in `feeder123.zip`.

## Setup (once)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

1. Open this folder in VS Code (File → Open Folder). Install the recommended extensions and select the `.venv` interpreter (Ctrl/Cmd+Shift+P → "Python: Select Interpreter").
2. **Unzip `feeder123.zip` and copy the `.xls` files into `data/raw/feeder123/`**: `line data.xls`, `config data.xls`, `spot loads data.xls`, `switch data.xls`, `cap data.xls`, `Regulator Data.xls` (the others aren't needed).
3. Get a free Gurobi academic license (gurobi.com, then run `grbgetkey`). The license that comes with `pip install gurobipy` is capped at 2,000 constraints; the 123-bus model has several hundred thousand.

`data/reference/` already holds two tables transcribed from the zip's Word document, which Python can't read: the 12 line-configuration impedance matrices (`impedances.csv`) and Kersting's published node voltages (`published_voltages.csv`).

## Inputs you must supply

Fill every `TODO` in `params.yaml`. Scripts stop with a message if one is missing.

- **Ampacity of configuration 12** (1/0 AA concentric-neutral cable), and check the prefilled values for the other configurations (530 A for 336,400 ACSR, 230 A for 1/0 ACSR are approximate).
- **`loads.shape_csv`**: 8,760 hourly values in a column named `load`, any units. The code scales it so the peak is 1. PG&E-area hourly demand for 2018 from CAISO OASIS works.
- **`prices.lmp_csv`**: 8,760 rows with columns `hour_of_year` (0–8759) and `lmp` ($/MWh), on the same clock as the load shape.
- **Costs**: ATB battery numbers, site cost, degradation, DUPR reconductoring cost per mile, and the ampacity of the conductor used for upgrades (`upgrade_new_ampacity`).

## Run order

All steps are also in VS Code's Run and Debug panel (Ctrl/Cmd+Shift+D).

| Step | Command | What it does |
| --- | --- | --- |
| 1 | `python -m src.ieee123` | Reads the spreadsheets and prints a summary (3,490 kW of spot load) |
| 2 | `python -m src.build_dss` | Writes the OpenDSS model and compares it with Kersting's published results |
| 3 | `python -m src.reduce` | Builds the single-phase tree: impedances, ratings, regulators, base loads |
| 4 | `python -m src.profiles` | Load shape, LMPs, representative days |
| 6 | `python -m src.screen 1.4` | AC screening at one growth level |
| 9 | `python run_experiments.py` | Sweep `growth_levels`; three scenarios each |
| 8 | `python run_experiments.py --validate` | Adds checks 8a, 8b, 8c |
| Check | `python run_experiments.py --unscreened --g 1.4` | Batteries allowed at every bus |
| Plots | `python plot_results.py` | Cost vs. g, and storage vs. upgrades vs. g |

## How the IEEE 123 is modeled

**Network.** All 118 lines come from `line data.xls`, with impedances from the Word doc's matrices. Closed switches are near-zero-impedance links. Open switches (250–251, 450–451, 54–94, 151–300, 300–350) are removed so the feeder is radial. The 61–610 switch and the transformer XFM-1 are dropped, since nothing is connected beyond them.

**Single-phase equivalent.** Each line's impedance is self minus mutual (or the self impedance for one phase), times 3/n for an n-phase line. That gives the right per-phase voltage drop when a line carries total power P on fewer than three phases. Its rating is n × V_LN × ampacity.

**Unbalance.** With `derate_for_unbalance: true`, each line's rating is divided by its highest-phase current over its average-phase current, computed in OpenDSS. All loads share one shape, so this ratio is the same every hour. A three-phase line feeding only a single-phase load gets a factor of 3, which is correct: all its power is on one phase.

**Regulators.** OpenDSS uses regulator controls with the settings in `Regulator Data.xls`; at Kersting's loads they settle on exactly his published taps. In the MILP (`regulator_mode: range`), each regulator can pick any ratio between 0.9 and 1.1 each hour. This is linear: (0.9)² v_in ≤ v_out ≤ (1.1)² v_in. Fixing the taps at Kersting's values (`regulator_mode: fixed`) makes the MILP infeasible at light load: downstream of RG4 the voltage exceeds 1.05 p.u. at night.

**Loads.** Kersting's spot loads are treated as a future peak. Today's base load = published load / `published_load_growth` (1.3 by default), so g = 1.3 reproduces his case. Every node follows the same hourly shape. The MILP uses constant-power loads; the check against Kersting uses his ZIP load models.

## What was tested

- The OpenDSS model built from the spreadsheets matches Kersting's published solution. Feeder-head input is 3,621 kW (his 3,620 kW), and all 259 node-phase voltages are within 0.0003 p.u.
- With the spreadsheet regulator settings, OpenDSS picks exactly Kersting's taps: RG1 +7, RG2 −1, RG3 0/−1, RG4 +8/+1/+5.
- The full pipeline (Steps 1–9, with checks 8a and 8b) ran on the real 123-bus network, with a synthetic load shape, LMPs and placeholder costs. To fit the test environment it used fewer representative days, an 8-sided polygon and an open-source solver in place of Gurobi. At g = 1.4, all three scenarios solved. Check 8a showed flows within about 110 kW at peak (losses). Check 8b found small overvoltages (1.051 p.u.) at nodes 82–83 at light load, caused by the fixed 600 kvar capacitor.

## Things to expect

- **The first overloads are at the head of the trunk** (149→1→7→8→13). At Kersting's loads, the trunk's phase A carries 631 A against about 530 A of ampacity. With the default base scaling, overloads start at about g = 1.1.
- **The screen removes little on this feeder.** Every overload is on the trunk, and almost every bus is downstream of it, so B(g) contains about 125 of 126 buses. Report that honestly; the screen matters more on feeders where overloads are on branches.
- **Overvoltage at nodes 82–83 at light load** comes from the fixed capacitor at 83, not from your plan. Either note it, or switch the capacitor off at light load in `build_dss.py`.
- **The upgrade rating is tight.** Upgrading the trunk to 730 A only just carries the flow at g = 1.4 after unbalance derating and the 16-sided polygon. If wires-only is infeasible at high g, the upgrade conductor isn't big enough. That's a result to report, or a reason to allow a larger conductor.
- **Model size.** With 9 representative days and K = 16 it has about 600,000 constraints and about 130 binaries. Gurobi should handle it, but if it's slow, use `repdays.k: 4` while debugging.

## File map

```
params.yaml              every input, in one place
data/reference/          impedance matrices and published voltages from the Word doc
src/ieee123.py           reads the spreadsheets (lines, switches, loads, caps, regulators)
src/build_dss.py         writes the OpenDSS model; check vs Kersting
src/reduce.py            single-phase radial tree, ratings, unbalance factors
src/profiles.py          load shape, LMPs, representative days
src/data.py              costs (CRF) and the MILP's input dictionary
src/screen.py            AC screening: O(g), B(g)
src/milp.py              the MILP (constraint numbers as in the proposal)
src/validate.py          checks 8a, 8b, 8c
run_experiments.py       the sweep
plot_results.py          figures
```
