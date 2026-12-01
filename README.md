# Batteries or Wires? (IEEE 123 node test feeder)

Battery siting and sizing versus line upgrades on the IEEE 123 feeder as load grows, built directly from spreadsheets in `feeder123.zip`.

## Setup (once)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run order

| Step  | Command                                          | What it does                                                               |
| ----- | ------------------------------------------------ | -------------------------------------------------------------------------- |
| 1     | `python -m src.ieee123`                          | Reads the spreadsheets and prints a summary (3,490 kW of spot load)        |
| 2     | `python -m src.build_dss`                        | Writes the OpenDSS model and compares it with Kersting's published results |
| 3     | `python -m src.reduce`                           | Builds the single-phase tree: impedances, ratings, regulators, base loads  |
| 4     | `python -m src.profiles`                         | Load shape, LMPs, representative days                                      |
| 6     | `python -m src.screen 1.4`                       | AC screening at one growth level                                           |
| 9     | `python run_experiments.py`                      | Sweep `growth_levels`; three scenarios each                                |
| 8     | `python run_experiments.py --validate`           | Adds checks 8a, 8b, 8c                                                     |
| Check | `python run_experiments.py --unscreened --g 1.4` | Batteries allowed at every bus                                             |
| Plots | `python plot_results.py`                         | Cost vs. g, and storage vs. upgrades vs. g                                 |

