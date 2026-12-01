"""Read Kersting's IEEE 123 spreadsheets (from feeder123.zip) into clean tables.

The impedance matrices and published voltages live in the Word document, which
Python can't read easily, so they were transcribed into data/reference/*.csv.

Run:  python -m src.ieee123     (prints a summary of what was read)
"""

import numpy as np
import pandas as pd

from .config import ROOT, load_params, path

REF = ROOT / "data" / "reference"
PHASES_BY_CONFIG = {
    1: "ABC",
    2: "ABC",
    3: "ABC",
    4: "ABC",
    5: "ABC",
    6: "ABC",
    7: "AC",
    8: "AB",
    9: "A",
    10: "B",
    11: "C",
    12: "ABC",
}
PH_IDX = {"A": 0, "B": 1, "C": 2}


def _xls(name, p):
    f = path(p["feeder"]["xls_dir"]) / name
    if not f.exists():
        raise FileNotFoundError(f"{f} not found. Unzip feeder123.zip into {f.parent}")
    return pd.read_excel(f, header=None, engine="xlrd")


def _node(x):
    """Node ids as strings ('1', '149', ...)."""
    return (
        str(int(x))
        if isinstance(x, (int, float, np.integer, np.floating))
        else str(x).strip()
    )


def read_lines(p):
    df = _xls("line data.xls", p).iloc[3:, :4]
    df.columns = ["a", "b", "length_ft", "config"]
    df = df.dropna(subset=["a", "b"])
    df["a"] = df.a.map(_node)
    df["b"] = df.b.map(_node)
    df["length_ft"] = df.length_ft.astype(float)
    df["config"] = df.config.astype(int)
    df["phases"] = df.config.map(PHASES_BY_CONFIG)
    return df.reset_index(drop=True)


def read_switches(p):
    df = _xls("switch data.xls", p).iloc[3:, :3]
    df.columns = ["a", "b", "normal"]
    df = df.dropna(subset=["a", "b"])
    df["a"] = df.a.map(_node)
    df["b"] = df.b.map(_node)
    df["normal"] = df.normal.str.strip().str.lower()
    return df.reset_index(drop=True)


def read_loads(p):
    """One row per node: model (e.g. 'Y-PQ'), conn ('Y'/'D'), kW and kvar on
    phase positions 1-3 (for delta loads these are AB, BC, CA)."""
    df = _xls("spot loads data.xls", p).iloc[4:, :8]
    df.columns = ["node", "model", "p1", "q1", "p2", "q2", "p3", "q3"]
    df = df[df.node.astype(str).str.strip().str.lower() != "total"].dropna(
        subset=["node"]
    )
    df["node"] = df.node.map(_node)
    df["model"] = (
        df.model.str.strip().str.upper().replace({"Y-PR": "Y-PQ"})
    )  # typo in the sheet
    df["conn"] = df.model.str[0]
    for c in ["p1", "q1", "p2", "q2", "p3", "q3"]:
        df[c] = df[c].fillna(0).astype(float)
    return df.reset_index(drop=True)


def read_caps(p):
    df = _xls("cap data.xls", p).iloc[4:, :4]
    df.columns = ["node", "qa", "qb", "qc"]
    df = df[df.node.astype(str).str.strip().str.lower() != "total"].dropna(
        subset=["node"]
    )
    df["node"] = df.node.map(_node)
    for c in ["qa", "qb", "qc"]:
        df[c] = df[c].fillna(0).astype(float)
    return df.reset_index(drop=True)


def read_impedances():
    """config -> (Z 3x3 complex ohm/mile, B 3x3 micro-S/mile), full symmetric."""
    z = pd.read_csv(REF / "impedances.csv")
    out = {}
    for cfg, g in z.groupby("config"):
        Z = np.zeros((3, 3), complex)
        B = np.zeros((3, 3))
        for _, r in g.iterrows():
            i, j = int(r.i), int(r.j)
            Z[i, j] = Z[j, i] = r.r_ohm_mi + 1j * r.x_ohm_mi
            B[i, j] = B[j, i] = r.b_uS_mi
        out[int(cfg)] = (Z, B)
    return out


def _num(x):
    """'2.0 volts' -> 2.0, 120 -> 120.0"""
    return float(str(x).split()[0])


def read_regulator_settings(p):
    """Control settings per regulator from 'Regulator Data.xls':
    {'RG1': dict(band, pt, ct, vreg=[...], R=[...], X=[...])} with one entry per
    controlled phase in the lists (a single value applies to all phases)."""
    df = _xls("Regulator Data.xls", p)
    out, cur = {}, None
    for _, row in df.iterrows():
        label = str(row[0]).strip().lower()
        vals = [v for v in row[2:5] if pd.notna(v)]
        if label.startswith("regulator id"):
            cur = f"RG{int(vals[0])}"
            out[cur] = {}
        elif cur is None or not vals:
            continue
        elif label.startswith("bandwidth"):
            out[cur]["band"] = _num(vals[0])
        elif label.startswith("pt ratio"):
            out[cur]["pt"] = _num(vals[0])
        elif label.startswith("primary ct"):
            out[cur]["ct"] = _num(vals[0])
        elif label.startswith("r - setting"):
            out[cur]["R"] = [_num(v) for v in vals]
        elif label.startswith("x - setting"):
            out[cur]["X"] = [_num(v) for v in vals]
        elif label.startswith("voltage level"):
            out[cur]["vreg"] = [_num(v) for v in vals]
    return out


def regulators(p):
    """Regulator placement in Kersting's feeder. Each regulator sits at `at` on the
    segment at -> to. We model it as at -> at_r (the regulator) then at_r -> to (the line),
    except RG1, which replaces the 150-149 switch."""
    taps = p["feeder"]["regulator_taps"]
    regs = [
        dict(name="RG1", at="150", to="149", phases="ABC", own_node="149"),
        dict(name="RG2", at="9", to="14", phases="A", own_node="9r"),
        dict(name="RG3", at="25", to="26", phases="AC", own_node="25r"),
        dict(name="RG4", at="160", to="67", phases="ABC", own_node="160r"),
    ]
    settings = read_regulator_settings(p)
    for r in regs:
        r["settings"] = settings[r["name"]]
        r["taps"] = {ph: taps[r["name"]][ph] for ph in r["phases"]}
        r["ratios"] = {ph: 1 + 0.00625 * t for ph, t in r["taps"].items()}
        r["ratio_avg"] = float(np.mean(list(r["ratios"].values())))
    return regs


def network(p=None):
    """Everything in one dict, with regulators spliced in and the unused parts dropped:
    open switches, and the 61-610 switch + XFM-1 (no load beyond them)."""
    p = p or load_params()
    lines = read_lines(p)
    sw = read_switches(p)
    loads = read_loads(p)
    caps = read_caps(p)
    regs = regulators(p)

    # splice regulators into the line list
    for r in regs:
        if r["name"] == "RG1":
            continue
        m = ((lines.a == r["at"]) & (lines.b == r["to"])) | (
            (lines.a == r["to"]) & (lines.b == r["at"])
        )
        if m.sum() != 1:
            raise RuntimeError(
                f"{r['name']}: expected one line {r['at']}-{r['to']}, found {m.sum()}"
            )
        lines.loc[m, "a"] = r["own_node"]
        lines.loc[m, "b"] = r["to"]

    closed = sw[
        (sw.normal == "closed")
        & ~((sw.a == "150") & (sw.b == "149"))  # RG1 sits here
        & ~((sw.a == "61") & (sw.b == "610"))
    ]  # XFM-1 branch, no load
    return dict(
        lines=lines,
        switches=closed.reset_index(drop=True),
        loads=loads,
        caps=caps,
        regs=regs,
        Z=read_impedances(),
        open_switches=sw[sw.normal == "open"],
    )


def main():
    net = network()
    L = net["loads"]
    print(
        f"Lines: {len(net['lines'])} | closed switches: {len(net['switches'])} | "
        f"open switches: {len(net['open_switches'])} | load nodes: {len(L)}"
    )
    print(
        f"Total spot load: {L[['p1', 'p2', 'p3']].sum().sum():.0f} kW, "
        f"{L[['q1', 'q2', 'q3']].sum().sum():.0f} kvar (Kersting: 3490 kW)"
    )
    print(f"Capacitors: {net['caps'][['qa', 'qb', 'qc']].sum().sum():.0f} kvar")
    for r in net["regs"]:
        print(f"{r['name']}: {r['at']} -> {r['own_node']}, ratios {r['ratios']}")


if __name__ == "__main__":
    main()
