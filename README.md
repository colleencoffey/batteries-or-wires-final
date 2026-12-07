# Batteries or Wires?

Both feeders are built directly from IEEE spreadsheets (`feeder13.zip`, `feeder123.zip`).

## Requirements

- Python 3.13 or later
- A full Gurobi license

## Setup (once)

With [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```

Without uv:

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install .
```

Then use `python` in place of `uv run` in the commands below.

## Run order

Everything is in `src/`. Run the steps in order. Each one saves its output to `data/processed/` or `results/`.

## Steps, Commands, and Functions:
| Step | Command | What it does |
| ---- | ------- | ------------ |
| 1    | `uv run src/step1_caiso_data.py`   | Downloads CAISO 2025 prices and PG&E-area load (skips if already downloaded)        
| 2    | `uv run src/step2_profiles.py`     | Load shape, LMPs, representative days                                                
| 3    | `uv run src/step3_toy.py`          | The proposal's toy example, solved with the model code and checked against the hand calc 
| 4    | `uv run src/step4_feeder13.py`     | IEEE 13-node: builds its tables, then a dispatch-only test                           
| 5    | `uv run src/step5_feeder123.py`    | IEEE 123-node: OpenDSS model checked against Kersting solution, then its tables              
| 6    | `uv run src/step6_sweep.py`        | Wires vs. batteries vs. co-optimized over load growth, on the 13-node then the 123    
| 7    | `uv run src/step7_battery_cost.py` | Battery-cost sensitivity to show at what cost does co-opt pick batteries over wires?
| 7b | `uv run src/step7_rerun.py` | Re-solves the two 10%-cost cases of step 7 with a 1-hour limit, a 0.1% gap and a starting plan, and updates their rows. Run this if step 7 reports a time limit or "infeasible" for those cases.                
| 8    | `uv run src/step8_ac_checks.py`    | AC power-flow checks of the linear model (8a flows, 8b limits, 8c all days)           
| 9    | `uv run src/step9_summary.py`      | Prints a summary of every step and saves the figures                                  

Inputs and settings are in `params.yaml`.

## Notes on reproducing the results

- **Run times** (recent laptop): steps 1–5 and 9 take under a minute each; step 6 about 45–60 min; step 7 10–30 min (or use step 7b if needed); step 8 30–60 min.
- **Step 8 at g = 1.8.** Several battery buses give the same cost, so Gurobi may choose a different one on another computer. Costs, battery sizes and upgrades do not change, but the AC results at g = 1.8 depend on the battery's bus.

## Files in `src/`

The numbered `stepN_*.py` files are the steps above. Other files:

| File          | Contents                                                                    |
| ------------- | --------------------------------------------------------------------------- |
| `config.py`   | Paths and `params.yaml` loading                                             |
| `ieee_feeders.py` | Readers for IEEE feeder spreadsheets (both feeders)                     |
| `opendss.py`  | The three-phase OpenDSS model of the 123                                    |
| `tree.py`     | Turns a three-phase feeder into the single-phase tree the optimization uses |
| `data.py`     | Builds the optimization's inputs (loads, prices, costs) at a growth level   |
| `milp.py`     | The optimization model: battery siting and sizing plus line upgrades        |
| `screen.py`   | AC screening: which lines overload, which buses could host a battery        |
| `validate.py` | AC checks of an optimized plan                                              |
