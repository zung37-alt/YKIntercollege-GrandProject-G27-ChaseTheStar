"""Non-ML baselines, fitted as plain averages on S1 only.
B0: P(correct) = station mean.  Decision: flag if running raw accuracy < 55% (n >= 30).
B1: P(correct) = station x time slot mean (weekday morning / weekday afternoon / weekend). Decision: same gap rule
    as the model. (Pre-registered B1 was age band x station; our ticket desk does not ask age, so that table is kept
    only as an offline reference, B1a, and is not run live.)"""
import csv, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from common.features import time_slot
rows = list(csv.DictReader(open(os.path.join(ROOT, "data/processed/answers_S1.csv"))))
def mean(xs): return sum(xs) / len(xs)
st = sorted({r["station"] for r in rows})
p_station = {s: mean([int(r["y_first"]) for r in rows if r["station"] == s]) for s in st}
p_age = {}
for b in ["6-7", "8-9", "10-12"]:
    for s in st:
        ys = [int(r["y_first"]) for r in rows if r["station"] == s and r["age_band"] == b]
        p_age[b + "|" + s] = (sum(ys) + 2 * p_station[s]) / (len(ys) + 2)   # shrink tiny cells toward station mean
p_slot = {}
for sl in ["am", "pm", "we"]:
    for s in st:
        ys = [int(r["y_first"]) for r in rows if r["station"] == s and time_slot(r["ts"], r["weekend"]) == sl]
        p_slot[sl + "|" + s] = (sum(ys) + 2 * p_station[s]) / (len(ys) + 2)   # same shrinkage as the age table
json.dump({"fitted_on": "S1", "p_station": p_station, "p_slot_station": p_slot, "p_age_station_reference_only": p_age,
           "b0_rule": {"rate_threshold": 0.55, "n_min": 30}}, open(os.path.join(ROOT, "baseline/baseline.json"), "w"), indent=1)
print(json.dumps(p_station, indent=1))
