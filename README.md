# Batteries or Wires? (IEEE 13 and 123 node test feeders)

Battery siting and sizing versus line upgrades as load grows, tested on a 2-bus toy, then the IEEE 13-node feeder, then the IEEE 123-node feeder. Both feeders are built directly from Kersting's spreadsheets (`feeder13.zip`, `feeder123.zip`).

## Setup (once)

```bash
uv sync
```

(Without uv: create a virtual environment, `pip install .`, and use `python` in place of `uv run` below.)

## Run order

Everything is in `src/`. Run the steps in order from the project folder; each one saves its output to `data/processed/` or `results/`.

| Step | Command                            | What it does                                                                           | Time    |
| ---- | ---------------------------------- | -------------------------------------------------------------------------------------- | ------- |
| 1    | `uv run src/step1_caiso_data.py`   | Downloads CAISO 2025 prices and PG&E-area load (skips if already downloaded)           | ~6 min  |
| 2    | `uv run src/step2_profiles.py`     | Load shape, LMPs, representative days                                                  | seconds |
| 3    | `uv run src/step3_toy.py`          | The proposal's 2-bus toy, solved with the model code and checked against the hand calc | seconds |
| 4    | `uv run src/step4_feeder13.py`     | IEEE 13-node: builds its tables, then a dispatch-only test                             | seconds |
| 5    | `uv run src/step5_feeder123.py`    | IEEE 123-node: OpenDSS model checked against Kersting, then its tables                 | ~1 min  |
| 6    | `uv run src/step6_sweep.py`        | Wires vs. batteries vs. co-optimized over load growth, on the 13-node then the 123     | ~15 min |
| 7    | `uv run src/step7_battery_cost.py` | Battery-cost sensitivity: when does co-opt pick batteries over wires?                  | minutes |
| 8    | `uv run src/step8_ac_checks.py`    | AC power-flow checks of the linear model (8a flows, 8b limits, 8c all days)            | ~30 min |
| 9    | `uv run src/step9_summary.py`      | Prints a summary of every step and saves the figures                                   | seconds |

Inputs and settings are in `params.yaml`.

## Files in `src/`

The numbered `stepN_*.py` files are the steps above, each run top to bottom. The others are shared code the steps import:

| File          | What it holds                                                               |
| ------------- | --------------------------------------------------------------------------- |
| `config.py`   | Paths and `params.yaml` loading                                             |
| `kersting.py` | Readers for Kersting's feeder spreadsheets (both feeders)                   |
| `opendss.py`  | The three-phase OpenDSS model of the 123                                    |
| `tree.py`     | Turns a three-phase feeder into the single-phase tree the optimization uses |
| `data.py`     | Builds the optimization's inputs (loads, prices, costs) at a growth level   |
| `milp.py`     | The optimization model: battery siting and sizing plus line upgrades        |
| `screen.py`   | AC screening: which lines overload, which buses could host a battery        |
| `validate.py` | AC checks of an optimized plan                                              |
