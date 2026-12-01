"""Paths and parameter loading shared by every step."""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
RESULTS = ROOT / "results"
for _p in (PROC, RESULTS):
    _p.mkdir(parents=True, exist_ok=True)


def load_params():
    with open(ROOT / "params.yaml") as f:
        return yaml.safe_load(f)


def path(rel):
    """Resolve a path from params.yaml relative to the project root."""
    return ROOT / rel


def require(d, *keys):
    """Fetch a nested param and fail loudly if it is still a TODO."""
    v = d
    for k in keys:
        v = v[k]
    if v is None or (isinstance(v, str) and v.strip().upper() == "TODO"):
        raise ValueError(f"params.yaml: fill in {'.'.join(map(str, keys))} before running this step")
    return v
