"""writes one C2E weather year over a copy of a milestone's inputs

pathway_step.py copies the milestone's inputs into a folder per realisation,
then calls write() on it. write() replaces the demand and the solar and wind
capacity factors with those of one C2E weather year. The file names stay the
same, so GAMS reads them as usual.

Hydro, run-of-river and every zone C2E has no data for keep the milestone's
values.
"""

from pathlib import Path

import gams.transfer as gt
import numpy as np
import pandas as pd

# C2E names countries in English in the capacity factor files
CODES = {
    "Austria": "AT", "Belgium": "BE", "Bulgaria": "BG", "Switzerland": "CH",
    "Czech Republic": "CZ", "Germany": "DE", "Denmark": "DK", "Estonia": "EE",
    "Spain": "ES", "Finland": "FI", "France": "FR", "Greece": "GR",
    "Croatia": "HR", "Hungary": "HU", "Ireland": "IE", "Italy": "IT",
    "Lithuania": "LT", "Latvia": "LV", "Netherlands": "NL", "Norway": "NO",
    "Poland": "PL", "Portugal": "PT", "Romania": "RO", "Sweden": "SE",
    "Slovenia": "SI", "Slovakia": "SK", "United Kingdom": "UK",
}


def in_range(index, date_range):
    """hours whose month and day are inside date_range, ends included"""
    md = index.strftime("%m-%d")
    return (md >= date_range[0]) & (md <= date_range[1])


def read_cf(path, date_range):
    """capacity factors, one column per zone, hours numbered from 0"""
    df = pd.read_csv(path, index_col=0).T.rename(columns=CODES)
    df.index = pd.to_datetime(df.index)
    return df[in_range(df.index, date_range)].reset_index(drop=True)


def read_demand(path, date_range):
    """demand in MW, one column per zone, hours numbered from 0"""
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    # GWh in one hour is GW
    return df[in_range(df.index, date_range)].reset_index(drop=True) * 1000


def write_demand(path, demand):
    """replace the values of the zones in demand, keep the other lines"""
    lines, hours = [], set()
    for line in path.read_text().splitlines():
        key, _, _ = line.strip().partition(" ")
        zone, _, hour = key.partition(".")
        if hour.isdigit() and zone in demand.columns:
            hours.add(int(hour))
            line = f"{key} {demand.at[int(hour), zone]:.8f}"
        lines.append(line)
    if hours != set(demand.index):
        raise SystemExit(f"{path.name} has {len(hours)} hours, C2E has "
                         f"{len(demand)} in the date range")
    path.write_text("\n".join(lines) + "\n")


def write_vre(path, cfs, af, gams):
    """replace vre_gen(h, technology, zone) where C2E has the zone.
    returns the technology and zone pairs kept from the milestone"""
    c = gt.Container(str(path), system_directory=gams)
    rec = c["vre_gen"].records
    h = rec.iloc[:, 0].astype(str).astype(int).to_numpy()
    tech = rec.iloc[:, 1].astype(str).to_numpy()
    zone = rec.iloc[:, 2].astype(str).to_numpy()
    value = rec["value"].to_numpy().copy()

    kept = []
    for t, df in cfs.items():
        for z in sorted(set(zone[tech == t])):
            if z not in df.columns:
                kept.append(f"{t} {z}")
                continue
            rows = (tech == t) & (zone == z)
            v = df[z].to_numpy()[h[rows]] * af.get(t, 1.0)
            # a zero is stored as EPS, as in the milestone's file, so the
            # records stay the same
            value[rows] = np.where(v == 0, gt.SpecialValues.EPS, v)
    rec["value"] = value
    c.write(str(path), compress=True, eps_to_zero=False)
    return kept


def write(d, c2e, milestone, weather_year, electrification, turbine, af,
          date_range, demand_dd, vre_gdx, gams):
    """write one C2E weather year into the realisation folder d"""
    cf_dir = Path(c2e) / "capacity_factor_profiles" / "future_ssp245"
    wind = f"Wind-power_{weather_year}_{turbine}_onshore_{{}}_density_corrected.csv"
    files = {
        "Solar": cf_dir / f"PV_{weather_year}.csv",
        "Windonshore": cf_dir / wind.format("True"),
        "Windoffshore": cf_dir / wind.format("False"),
        "WindoffshoreFloat": cf_dir / wind.format("False"),
    }
    cfs = {t: read_cf(f, date_range) for t, f in files.items()}
    demand = read_demand(Path(c2e) / "demand_profiles" /
                         f"demand_GWh_{electrification}_MY{milestone}_WY{weather_year}.csv",
                         date_range)
    write_demand(d / demand_dd, demand)
    return write_vre(d / vre_gdx, cfs, af, gams)
