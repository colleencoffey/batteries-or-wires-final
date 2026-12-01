"""Step 2: write an OpenDSS model of the IEEE 123 feeder from the spreadsheets,
then check it against Kersting's published voltages.

Regulators are transformers whose starting taps come from params.yaml (Kersting's
published taps). For screening and validation they also get RegControls with the
settings in 'Regulator Data.xls', so taps follow the load as they would in the
field. The comparison with Kersting's results uses fixed taps.

Run:  python -m src.build_dss
Writes data/processed/dss/*.dss and prints the comparison with published results.
"""
import math

import numpy as np
import pandas as pd
import opendssdirect as dss

from .config import PROC, load_params
from .ieee123 import network, REF, PH_IDX, PHASES_BY_CONFIG

DSS_DIR = PROC / "dss"
MODEL_CODE = {"PQ": 1, "Z": 2, "I": 5}
DELTA_PAIRS = {1: "1.2", 2: "2.3", 3: "3.1"}          # delta load positions: AB, BC, CA


def _nodes(phases):
    return ".".join(str(PH_IDX[ph] + 1) for ph in phases)


def _tri(M):
    """Lower-triangular OpenDSS matrix string."""
    n = M.shape[0]
    return "(" + " | ".join(" ".join(f"{M[i, j]:.6g}" for j in range(i + 1)) for i in range(n)) + ")"


def line_name(a, b):
    return f"l_{a}_{b}".lower()


def switch_name(a, b):
    return f"sw_{a}_{b}".lower()


def _regcontrol(name, xfmr, st, k):
    """OpenDSS RegControl for one transformer; k picks the per-phase setting."""
    pick = lambda lst: lst[min(k, len(lst) - 1)]
    return (f"New RegControl.c{name} transformer={xfmr} winding=2 vreg={pick(st['vreg'])} "
            f"band={st['band']} ptratio={st['pt']} CTprim={st['ct']} R={pick(st['R'])} X={pick(st['X'])}")


def write_model(p=None, regcontrol=True):
    p = p or load_params()
    net = network(p)
    v_ll = p["feeder"]["v_ll_kv"]
    v_ln = v_ll / math.sqrt(3)
    DSS_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    w = out.append

    w("Clear")
    w(f"New Circuit.ieee123 basekv={v_ll} bus1={p['feeder']['head_bus']} pu=1.0 "
      "R1=0 X1=0.0001 R0=0 X0=0.0001")

    # line codes, keeping only the phases each configuration uses
    used = set(net["lines"].config)
    for cfg in sorted(used):
        Z, B = net["Z"][cfg]
        idx = [PH_IDX[ph] for ph in PHASES_BY_CONFIG[cfg]]
        Zs = Z[np.ix_(idx, idx)]
        Cs = B[np.ix_(idx, idx)] * 1e3 / (2 * math.pi * 60)     # micro-S/mi -> nF/mi
        w(f"New Linecode.c{cfg} nphases={len(idx)} units=mi rmatrix={_tri(Zs.real)} "
          f"xmatrix={_tri(Zs.imag)} cmatrix={_tri(Cs)}")

    # regulators as fixed-tap transformers
    for r in net["regs"]:
        if r["name"] == "RG1":
            ratio = r["ratio_avg"]
            w(f"New Transformer.{r['name']} phases=3 windings=2 buses=[{r['at']} {r['own_node']}] "
              f"conns=[wye wye] kvs=[{v_ll} {v_ll}] kvas=[5000 5000] XHL=0.001 "
              f"%loadloss=0.00001 taps=[1.0 {ratio:.5f}]")
            if regcontrol:
                w(_regcontrol(r["name"], r["name"], r["settings"], 0))
        else:
            for k_ph, (ph, ratio) in enumerate(r["ratios"].items()):
                k = PH_IDX[ph] + 1
                w(f"New Transformer.{r['name']}{ph} phases=1 windings=2 "
                  f"buses=[{r['at']}.{k} {r['own_node']}.{k}] conns=[wye wye] "
                  f"kvs=[{v_ln:.4f} {v_ln:.4f}] kvas=[2000 2000] XHL=0.001 "
                  f"%loadloss=0.00001 taps=[1.0 {ratio:.5f}]")
                if regcontrol:
                    w(_regcontrol(f"{r['name']}{ph}", f"{r['name']}{ph}", r["settings"], k_ph))

    for _, l in net["lines"].iterrows():
        n = _nodes(l.phases)
        w(f"New Line.{line_name(l.a, l.b)} phases={len(l.phases)} bus1={l.a}.{n} bus2={l.b}.{n} "
          f"linecode=c{l.config} length={l.length_ft} units=ft")
    for _, s in net["switches"].iterrows():
        w(f"New Line.{switch_name(s.a, s.b)} phases=3 bus1={s.a} bus2={s.b} switch=yes")

    for _, c in net["caps"].iterrows():
        q = [c.qa, c.qb, c.qc]
        if all(x > 0 for x in q) and len(set(q)) == 1:
            w(f"New Capacitor.cap_{c.node} bus1={c.node} phases=3 kvar={sum(q)} kV={v_ll}")
        else:
            for k, x in enumerate(q, start=1):
                if x > 0:
                    w(f"New Capacitor.cap_{c.node}_{k} bus1={c.node}.{k} phases=1 kvar={x} kV={v_ln:.4f}")

    # loads: one OpenDSS load per loaded phase position
    load_rows = []
    for _, L in net["loads"].iterrows():
        code = MODEL_CODE[L.model.split("-")[1]]
        for k in (1, 2, 3):
            kw, kvar = L[f"p{k}"], L[f"q{k}"]
            if kw == 0 and kvar == 0:
                continue
            name = f"ld_{L.node}_{k}"
            if L.conn == "Y":
                w(f"New Load.{name} bus1={L.node}.{k} phases=1 conn=wye kV={v_ln:.4f} "
                  f"kW={kw} kvar={kvar} model={code}")
            else:
                w(f"New Load.{name} bus1={L.node}.{DELTA_PAIRS[k]} phases=1 conn=delta kV={v_ll} "
                  f"kW={kw} kvar={kvar} model={code}")
            load_rows.append(dict(load=name, node=L.node, kw=kw, kvar=kvar, model=code))

    w(f"Set voltagebases=[{v_ll}]")
    w("Calcvoltagebases")
    (DSS_DIR / "Master.dss").write_text("\n".join(out) + "\n")
    pd.DataFrame(load_rows).to_csv(PROC / "dss_loads.csv", index=False)
    return DSS_DIR / "Master.dss"


# ----------------------------------------------------------------------------
# Using the model
# ----------------------------------------------------------------------------
class Feeder:
    """The compiled OpenDSS model plus helpers to scale loads."""

    def __init__(self, p=None, constant_power=True, regcontrol=True):
        self.p = p or load_params()
        master = write_model(self.p, regcontrol=regcontrol)
        dss.Text.Command("Clear")
        dss.Text.Command(f'Redirect "{master}"')
        dss.Text.Command("Set mode=snapshot")
        dss.Text.Command("Set controlmode=static" if regcontrol else "Set controlmode=off")
        dss.Text.Command("Set maxcontroliter=50")
        self.loads = pd.read_csv(PROC / "dss_loads.csv")
        if constant_power:
            for name in self.loads["load"]:
                dss.Loads.Name(name)
                dss.Loads.Model(1)

    def set_loads(self, factor):
        """Scale every load to `factor` x its published value."""
        for name, kw, kvar in zip(self.loads["load"], self.loads.kw, self.loads.kvar):
            dss.Loads.Name(name)
            dss.Loads.kW(float(factor * kw))
            dss.Loads.kvar(float(factor * kvar))

    @staticmethod
    def solve():
        dss.Solution.Solve()
        if not dss.Solution.Converged():
            raise RuntimeError("OpenDSS power flow did not converge")

    @staticmethod
    def line_currents():
        """name -> (max phase current, mean phase current) in A, terminal 1."""
        out = {}
        i = dss.Lines.First()
        while i:
            n = dss.Lines.Phases()
            a = dss.CktElement.CurrentsMagAng()[0:2 * n:2]
            out[dss.Lines.Name().lower()] = (max(a), float(np.mean(a)))
            i = dss.Lines.Next()
        return out

    @staticmethod
    def phase_voltages():
        """node -> {phase index 1..3: p.u. magnitude}."""
        out = {}
        for name, mag in zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu()):
            bus, ph = name.split(".")
            out.setdefault(bus.lower(), {})[int(ph)] = mag
        return out


def compare_published(p=None):
    """Solve at Kersting's published loads (with his ZIP load models) and compare voltages."""
    f = Feeder(p, constant_power=False, regcontrol=False)
    f.set_loads(1.0)
    f.solve()
    kw, kvar = dss.Circuit.TotalPower()
    pub = pd.read_csv(REF / "published_voltages.csv", dtype={"node": str})
    ours = f.phase_voltages()
    rows = []
    for _, r in pub.iterrows():
        if r.node.lower() not in ours:
            continue
        for k, col in ((1, "va"), (2, "vb"), (3, "vc")):
            if pd.notna(r[col]) and k in ours[r.node.lower()]:
                rows.append(dict(node=r.node, phase=col[-1].upper(), published=r[col],
                                 ours=ours[r.node.lower()][k]))
    df = pd.DataFrame(rows)
    df["diff"] = df.ours - df.published
    print(f"Feeder-head input: {-kw:.0f} kW, {-kvar:.0f} kvar (Kersting: 3620 kW, 1325 kvar)")
    print(f"Compared {len(df)} node-phase voltages: max |diff| {df['diff'].abs().max():.4f} p.u., "
          f"mean |diff| {df['diff'].abs().mean():.4f} p.u.")
    print("Largest differences:")
    print(df.reindex(df['diff'].abs().sort_values(ascending=False).index).head(5).to_string(index=False))
    return df


def regulator_taps():
    """Current tap ratio of every regulator transformer."""
    out = {}
    i = dss.Transformers.First()
    while i:
        dss.Transformers.Wdg(2)
        out[dss.Transformers.Name()] = dss.Transformers.Tap()
        i = dss.Transformers.Next()
    return out


if __name__ == "__main__":
    compare_published()
    # with regulator controls on, the taps should settle near Kersting's values
    f = Feeder(constant_power=False, regcontrol=True)
    f.set_loads(1.0)
    f.solve()
    print("\nTaps chosen by the regulator controls at the published loads "
          "(Kersting: RG1 7, RG2 -1, RG3 0/-1, RG4 8/1/5):")
    for name, ratio in regulator_taps().items():
        print(f"  {name}: tap {round((ratio - 1) / 0.00625):+d}")
