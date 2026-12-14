"""Chooses the gap threshold on S2 only (validation). Pre-registered default -0.10 is kept unless another
candidate catches more problem station-days without adding false alarms."""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eval.replay import load_rows, probs, replay, labels, confusion
model = json.load(open(os.path.join(ROOT, "model/model.json")))
base = json.load(open(os.path.join(ROOT, "baseline/baseline.json")))
rows = load_rows("S2"); P = probs(rows, model, base); lab = labels()
dates = {r["date"] for r in rows}
table = {}
for g in [-0.06, -0.08, -0.10, -0.12, -0.15]:
    res = replay(rows, P, g)
    table[g] = {"model": confusion(res, lab, "model", dates), "b1": confusion(res, lab, "b1", dates)}
b0 = confusion(replay(rows, P, -0.10), lab, "b0", dates)
chosen = -0.10
for g, c in table.items():
    m, d = c["model"], table[chosen]["model"]
    if m["TP"] > d["TP"] and m["FP"] <= d["FP"]:
        chosen = g
json.dump({"gap_threshold": chosen, "n_min": 30}, open(os.path.join(ROOT, "model/decision_rule.json"), "w"))
json.dump({"S2_by_threshold": {str(k): v for k, v in table.items()}, "S2_b0": b0, "chosen": chosen},
          open(os.path.join(ROOT, "eval/threshold_choice_S2.json"), "w"), indent=1)
for g, c in table.items(): print(g, c)
print("B0 on S2:", b0, "-> chosen", chosen)
