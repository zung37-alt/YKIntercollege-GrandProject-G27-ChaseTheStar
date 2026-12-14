"""Replays the station decision rules over a processed session, in time order, per station-day.
Used for threshold choice on S2 and as a cross-check of the live S3 loop log."""
import csv, json, os, sys
from collections import defaultdict
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from common.features import feature_row, predict, time_slot
from common.decision import StationMonitor, RawRateMonitor

def load_rows(session):
    rows = list(csv.DictReader(open(os.path.join(ROOT, f"data/processed/answers_{session}.csv"))))
    rows.sort(key=lambda r: r["ts"])
    return rows

def probs(rows, model, base):
    out = []
    for r in rows:
        f = feature_row(r["station"], r["age_band"], int(r["group"]), float(r["dwell_min"]), int(r["order_k"]),
                        int(r["prior_n"]), int(r["prior_correct"]), int(r["late"]), int(r["weekend"]))
        out.append(dict(model=predict(model, f), b0=base["p_station"][r["station"]],
                        b1=base["p_slot_station"][time_slot(r["ts"], r["weekend"]) + "|" + r["station"]],
                        b1a=base["p_age_station_reference_only"][r["age_band"] + "|" + r["station"]]))
    return out

def replay(rows, P, gap_threshold=-0.10, n_min=30, z=1.96, confirm=1):
    """returns {(date, station): {'model': flag_ts or None, 'b0': ..., 'b1': ..., 'n': answers}}"""
    res = defaultdict(lambda: {"model": None, "b0": None, "b1": None, "n": 0})
    mons = {}
    for r, p in zip(rows, P):
        key = (r["date"], r["station"])
        if key not in mons:
            mons[key] = (StationMonitor(gap_threshold, n_min, z, confirm), RawRateMonitor(0.55, n_min), StationMonitor(gap_threshold, n_min, z, confirm))
        if int(r["offline"]):
            continue          # fail-safe: no prediction reached the station, no update
        m, b0, b1 = mons[key]; y = int(r["y_first"])
        res[key]["n"] += 1
        for name, mon, e in (("model", m, p["model"]), ("b1", b1, p["b1"])):
            _, ev = mon.update(y, e)
            if ev == "FLAG_ON": res[key][name] = r["ts"]
        _, ev = b0.update(y)
        if ev == "FLAG_ON": res[key]["b0"] = r["ts"]
    return res

def labels():
    return {(r["date"], r["station"]): int(r["label_A"]) for r in
            csv.DictReader(open(os.path.join(ROOT, "data/labels/station_day_labels.csv"), encoding="utf-8-sig"))}

def confusion(res, lab, who, dates):
    c = dict(TP=0, FP=0, FN=0, TN=0)
    for (d, s), v in res.items():
        if d not in dates: continue
        f, t = v[who] is not None, lab[(d, s)]
        c["TP" if f and t else "FP" if f else "FN" if t else "TN"] += 1
    return c
