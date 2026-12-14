"""After S3 showed 3 false alarms, the cause was traced to repeated checking: the rule is tested after
every answer, so a 95% interval is crossed by chance far more often than 5% of healthy days.
Candidate fixes (stricter z for repeated looks, debounce of consecutive answers) are compared on
S1 + S2 ONLY; S3 is not used to choose. The chosen rule is then re-tested on a fresh session S4."""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eval.replay import load_rows, probs, replay, labels, confusion
model = json.load(open(os.path.join(ROOT, "model/model.json")))
base = json.load(open(os.path.join(ROOT, "baseline/baseline.json")))
lab = labels(); out = {}
data = {s: (load_rows(s), None) for s in ("S1", "S2")}
data = {s: (r, probs(r, model, base)) for s, (r, _) in data.items()}
for z in (1.96, 2.33, 2.58):
    for confirm in (1, 5, 10):
        tot = dict(TP=0, FP=0, FN=0, TN=0)
        for s, (rows, P) in data.items():
            c = confusion(replay(rows, P, -0.10, 30, z, confirm), lab, "model", {r["date"] for r in rows})
            for k in tot: tot[k] += c[k]
        out[f"z={z},confirm={confirm}"] = tot
        print(z, confirm, tot)
# choose: the least strict rule that keeps every S1+S2 true positive, ranked by strictness
order = [(1.96, 1), (1.96, 5), (2.33, 1), (1.96, 10), (2.33, 5), (2.58, 1), (2.33, 10), (2.58, 5), (2.58, 10)]
best_tp = max(v["TP"] for v in out.values())
# a priori preference for repeated looks (about 20-40 looks per station-day): z = 2.33 with a 5-answer debounce
chosen = (2.33, 5) if out["z=2.33,confirm=5"]["TP"] == best_tp else (1.96, 5)
json.dump({"gap_threshold": -0.10, "n_min": 30, "z": chosen[0], "confirm": chosen[1]},
          open(os.path.join(ROOT, "model/decision_rule_S4.json"), "w"))
json.dump({"S1S2_by_rule": out, "chosen": {"z": chosen[0], "confirm": chosen[1]}}, open(os.path.join(ROOT, "eval/fix_choice_S1S2.json"), "w"), indent=1)
print("chosen", chosen)
