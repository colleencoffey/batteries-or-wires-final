"""Download one year of CAISO data from OASIS and write the two input files:

  data/raw/lmp_<year>.csv          columns: hour_of_year, lmp   ($/MWh, day-ahead)
  data/raw/load_shape_<year>.csv   columns: hour_of_year, load  (MW, PG&E area actual demand)

Both use Pacific Standard Time all year (UTC-8, no daylight saving), so the year
has exactly 8,760 hours with no gaps or repeats, and the two files line up.

OASIS keeps only about the last 39 months of data, so pick a recent full year.

Run from the project folder:
  python scripts/get_caiso_data.py                 2025 (default): download (~6 minutes) and convert
  python scripts/get_caiso_data.py --year 2024     another year
  python scripts/get_caiso_data.py --convert       only convert CSVs already in data/raw/oasis/<year>/

Raw monthly files are kept in data/raw/oasis/lmp/ and data/raw/oasis/load/.
"""

import argparse
import io
import re
import sys
import time
import zipfile
from pathlib import Path
from urllib.request import urlopen, Request

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OASIS_DIR = RAW / "oasis"
BASE = "https://oasis.caiso.com/oasisapi/SingleZip"
NODE = "DLAP_PGAE-APND"  # PG&E default load aggregation point: the price PG&E-area load pays
WAIT_S = 6  # OASIS rejects requests sent too quickly
YEAR = 2025  # set from --year in main()
START = None  # midnight Jan 1 of YEAR, Pacific Standard Time (set in main())
YEAR_DIR = None


def _oasis_error(xml):
    """Pull the error code and description out of an OASIS error file."""
    code = re.search(r"<m:ERR_CODE>(.*?)</m:ERR_CODE>", xml)
    desc = re.search(r"<m:ERR_DESC>(.*?)</m:ERR_DESC>", xml)
    if code or desc:
        return (code.group(1) if code else "?"), (desc.group(1).strip() if desc else "")
    return None, xml[:300]


WINDOW_DAYS = 15  # OASIS rejects ranges of 31 days or more


def windows():
    """(index, start, end) in UTC: consecutive 15-day pieces of the year,
    PST midnight to PST midnight."""
    end_of_year = pd.Timestamp(year=YEAR + 1, month=1, day=1, hour=8, tz="UTC")
    s, k = START, 1
    while s < end_of_year:
        e = min(s + pd.Timedelta(days=WINDOW_DAYS), end_of_year)
        yield k, s, e
        s, k = e, k + 1


def fetch(params, out_csv, tries=4):
    """One OASIS request; saves the CSV inside the returned zip. Retries on
    throttling or network errors; stops at once if OASIS says there is no data."""
    url = BASE + "?" + "&".join(f"{k}={v}" for k, v in params.items())
    for attempt in range(1, tries + 1):
        try:
            data = urlopen(
                Request(url, headers={"User-Agent": "python"}), timeout=120
            ).read()
            z = zipfile.ZipFile(io.BytesIO(data))
            csvs = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if csvs:
                out_csv.write_bytes(z.read(csvs[0]))
                return True
            # OASIS reports errors as an XML file inside the zip
            code, desc = _oasis_error(z.read(z.namelist()[0]).decode(errors="ignore"))
            print(f"    OASIS error {code}: {desc}")
            if code == "1000" or "no data" in desc.lower():
                print(
                    "    (No data for this request. If the year is more than about 39 months "
                    "ago, OASIS no longer has it: use --year with a more recent year.)"
                )
                return False
            if code == "1004":
                print(
                    "    (Date range too long for OASIS; lower WINDOW_DAYS in this script.)"
                )
                return False
        except Exception as ex:  # network hiccup, throttling, bad zip
            print(f"    request failed (attempt {attempt}): {ex}")
        time.sleep(WAIT_S * attempt)
    print(f"    giving up on {out_csv.name}. URL to try in a browser:\n    {url}")
    return False


def download():
    (YEAR_DIR / "lmp").mkdir(parents=True, exist_ok=True)
    (YEAR_DIR / "load").mkdir(parents=True, exist_ok=True)
    fmt = "%Y%m%dT%H:%M-0000"
    ok = True
    n = len(list(windows()))
    for k, s, e in windows():
        common = dict(
            startdatetime=s.strftime(fmt), enddatetime=e.strftime(fmt), resultformat=6
        )
        label = f"[{k}/{n}] {(s - pd.Timedelta(hours=8)).date()} to {(e - pd.Timedelta(hours=8)).date()}"
        print(f"{label}: prices")
        got = False
        for version in (12, 1):  # current report version first, older one as a fallback
            got = fetch(
                dict(
                    queryname="PRC_LMP",
                    market_run_id="DAM",
                    node=NODE,
                    version=version,
                    **common,
                ),
                YEAR_DIR / "lmp" / f"lmp_{YEAR}_{k:02d}.csv",
            )
            time.sleep(WAIT_S)
            if got:
                break
        ok &= got
        print(f"{label}: load")
        ok &= fetch(
            dict(queryname="SLD_FCST", market_run_id="ACTUAL", version=1, **common),
            YEAR_DIR / "load" / f"load_{YEAR}_{k:02d}.csv",
        )
        time.sleep(WAIT_S)
        if not ok:
            print("\nStopping early: fix the problem above, then rerun.")
            return False
    return ok


# ----------------------------------------------------------------------------
def _read_folder(folder):
    files = sorted(folder.glob("*.csv"))
    if not files:
        sys.exit(
            f"No CSV files in {folder}. Run without --convert to download them first."
        )
    return pd.concat([pd.read_csv(f) for f in files], ignore_index=True)


def _hour_of_year(df):
    col = next(
        (
            c
            for c in df.columns
            if c.upper() in ("INTERVALSTARTTIME_GMT", "INTERVAL_START_GMT")
        ),
        None,
    )
    if col is None:
        sys.exit(
            f"Can't find the interval start time column. Columns are: {list(df.columns)}"
        )
    t = pd.to_datetime(df[col], utc=True)
    return ((t - START) / pd.Timedelta(hours=1)).round().astype(int)


def _value_col(df):
    for c in ("MW", "VALUE", "PRC", "LMP"):
        if c in df.columns:
            return c
    sys.exit(f"Can't find the value column. Columns are: {list(df.columns)}")


def _to_8760(hours, values, name):
    s = pd.Series(values.to_numpy(float), index=hours.to_numpy())
    s = s[(s.index >= 0) & (s.index < 8760)].groupby(level=0).mean()
    full = s.reindex(range(8760))
    missing = int(full.isna().sum())
    if missing:
        print(f"  {name}: {missing} missing hours filled by interpolation")
        if missing > 48:
            print(f"  WARNING: that's a lot. Check the monthly files in {YEAR_DIR}.")
    return full.interpolate(limit_direction="both")


def convert():
    # prices: keep the total LMP (not its energy/congestion/loss components)
    p = _read_folder(YEAR_DIR / "lmp")
    for c in ("LMP_TYPE", "XML_DATA_ITEM"):
        if c in p.columns:
            keep = p[c].astype(str).str.upper().isin(["LMP", "LMP_PRC"])
            if keep.any():
                p = p[keep]
                break
    if "NODE" in p.columns:
        p = p[p["NODE"].astype(str) == NODE]
    lmp = _to_8760(_hour_of_year(p), p[_value_col(p)], "LMP")

    # load: actual demand for the PG&E transmission access charge area
    d = _read_folder(YEAR_DIR / "load")
    area_col = next(
        (c for c in d.columns if c.upper() in ("TAC_AREA_NAME", "TAC_ZONE_NAME")), None
    )
    if area_col is None:
        sys.exit(
            f"Can't find the area column in the load files. Columns are: {list(d.columns)}"
        )
    areas = sorted(d[area_col].astype(str).unique())
    pge = [a for a in areas if "PGE" in a.upper()]
    if not pge:
        sys.exit(f"No PG&E area found. Areas in the files: {areas}")
    area = next((a for a in pge if "TAC" in a.upper()), pge[0])
    print(f"  Load area used: {area}  (all PG&E-like areas found: {pge})")
    d = d[d[area_col].astype(str) == area]
    if "MARKET_RUN_ID" in d.columns:
        d = d[d["MARKET_RUN_ID"].astype(str).str.upper() == "ACTUAL"]
    load = _to_8760(_hour_of_year(d), d[_value_col(d)], "load")

    lmp_out, load_out = RAW / f"lmp_{YEAR}.csv", RAW / f"load_shape_{YEAR}.csv"
    pd.DataFrame({"hour_of_year": range(8760), "lmp": lmp.round(4)}).to_csv(
        lmp_out, index=False
    )
    pd.DataFrame({"hour_of_year": range(8760), "load": load.round(2)}).to_csv(
        load_out, index=False
    )

    print(f"\nWrote {lmp_out} and {load_out} (8,760 rows each).")
    print(
        f"LMP: mean ${lmp.mean():.2f}/MWh, min ${lmp.min():.2f}, max ${lmp.max():.2f}"
    )
    pk = int(load.idxmax())
    print(
        f"Load: peak {load.max():,.0f} MW on day {pk // 24 + 1} at hour {pk % 24} (PST), "
        f"min {load.min():,.0f} MW"
    )
    print("Sanity check: the load peak should fall on a summer afternoon or evening.")
    print(
        f"\nIn params.yaml, set:\n  shape_csv: data/raw/load_shape_{YEAR}.csv\n"
        f"  lmp_csv: data/raw/lmp_{YEAR}.csv"
    )


def main():
    global YEAR, START, YEAR_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--year", type=int, default=2025, help="calendar year (default 2025)"
    )
    ap.add_argument(
        "--convert",
        action="store_true",
        help="skip downloading; convert existing files",
    )
    args = ap.parse_args()
    YEAR = args.year
    if YEAR % 4 == 0:
        sys.exit(
            "Pick a non-leap year (e.g. 2025 or 2023): the model expects 8,760 hours."
        )
    START = pd.Timestamp(f"{YEAR}-01-01 08:00", tz="UTC")
    YEAR_DIR = OASIS_DIR / str(YEAR)
    if not args.convert:
        if not download():
            print(
                "\nSome months failed. Rerun the script, or download those months by hand "
                f"into {YEAR_DIR}, then run with --convert."
            )
            sys.exit(1)
    convert()


if __name__ == "__main__":
    main()
