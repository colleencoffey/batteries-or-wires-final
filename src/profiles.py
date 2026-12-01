"""Step 4: hourly load shape, LMPs and representative days.

Every node follows the same normalized shape alpha_t (peak = 1), so the load
at node j in hour t is g x p_base_j x alpha_t.

Outputs in data/processed/: alpha.npy, lmp.npy (8760 each), repdays.csv
Run:  python -m src.profiles
"""

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans

from .config import PROC, load_params, path, require

HOURS = 8760


def read_shape(p):
    df = pd.read_csv(path(require(p, "loads", "shape_csv")))
    if len(df) != HOURS or "load" not in df:
        raise ValueError(
            f"load shape needs {HOURS} rows and a 'load' column; got {len(df)} rows, "
            f"columns {list(df.columns)}"
        )
    a = df["load"].to_numpy(float)
    return a / a.max()


def read_lmp(p):
    df = pd.read_csv(path(require(p, "prices", "lmp_csv")))
    if len(df) != HOURS:
        raise ValueError(f"LMP file has {len(df)} rows; need {HOURS}")
    return df.sort_values("hour_of_year")["lmp"].to_numpy(float)


def representative_days(total, lmp, k, seed=0):
    """Peak day on its own (weight 1) + k medoid days from k-means on
    standardized [24 h load, 24 h LMP] vectors."""
    L, C = total.reshape(365, 24), lmp.reshape(365, 24)
    z = lambda a: (a - a.mean()) / (a.std() + 1e-12)
    X = np.hstack([z(L), z(C)])
    peak = int(L.max(axis=1).argmax())
    rest = np.array([d for d in range(365) if d != peak])
    km = KMeans(n_clusters=k, n_init=20, random_state=seed).fit(X[rest])
    rows = [dict(day=peak, weight=1, cluster=-1, is_peak=True)]
    for c in range(k):
        members = rest[km.labels_ == c]
        dist = np.linalg.norm(X[members] - km.cluster_centers_[c], axis=1)
        rows.append(
            dict(
                day=int(members[dist.argmin()]),
                weight=len(members),
                cluster=c,
                is_peak=False,
            )
        )
    rd = pd.DataFrame(rows)
    assert rd.weight.sum() == 365
    return rd


def main():
    p = load_params()
    alpha = read_shape(p)
    lmp = read_lmp(p)
    np.save(PROC / "alpha.npy", alpha)
    np.save(PROC / "lmp.npy", lmp)
    print(
        f"Load peak at hour {alpha.argmax()} (hour of day {alpha.argmax() % 24}); "
        f"max LMP at hour of day {lmp.argmax() % 24}. These should look sensible together."
    )

    rd = representative_days(alpha, lmp, p["repdays"]["k"], p["repdays"]["seed"])
    rd.to_csv(PROC / "repdays.csv", index=False)
    print(rd.to_string(index=False))

    L, C = alpha.reshape(365, 24), lmp.reshape(365, 24)
    e = sum(w * L[d].sum() for d, w in zip(rd.day, rd.weight)) / L.sum() - 1
    c = (
        sum(w * (L[d] * C[d]).sum() for d, w in zip(rd.day, rd.weight)) / (L * C).sum()
        - 1
    )
    print(f"Representative days vs full year: energy {e:+.2%}, energy cost {c:+.2%}")


if __name__ == "__main__":
    main()
