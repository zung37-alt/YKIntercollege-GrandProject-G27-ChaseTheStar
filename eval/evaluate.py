"""Locked-test evaluation. Usage: python eval/evaluate.py S3
Primary: Brier of P(first-try correct); Delta = Brier(baseline) - Brier(model), child-level cluster bootstrap.
Secondary: station-day flag decisions from the live loop log vs adjudicated labels."""
import csv, json, os, sys
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eval.replay import load_rows, probs, replay, labels, confusion
from common.features import feature_row, predict

S = sys.argv[1] if len(sys.argv) > 1 else "S3"
B = 2000
model = json.load(open(os.path.join(ROOT, "model/model.json")))
v1 = json.load(open(os.path.join(ROOT, "model/model_v1.json")))
v2 = json.load(open(os.path.join(ROOT, "model/model_v2.json")))
base = json.load(open(os.path.join(ROOT, "baseline/baseline.json")))
rows = load_rows(S)
P = probs(rows, model, base)
y = np.array([int(r["y_first"]) for r in rows])
pv3 = np.array([p["model"] for p in P]); pb0 = np.array([p["b0"] for p in P]); pb1 = np.array([p["b1"] for p in P])
pb1a = np.array([p["b1a"] for p in P])
def F(r): return feature_row(r["station"], r["age_band"], int(r["group"]), float(r["dwell_min"]), int(r["order_k"]),
                             int(r["prior_n"]), int(r["prior_correct"]), int(r["late"]), int(r["weekend"]))
pv1 = np.array([predict(v1, F(r)) for r in rows]); pv2 = np.array([predict(v2, F(r)) for r in rows])
# model_v1 / model_v2 / B1a need age band, which the real ticket desk does not collect: offline reference only
preds = {"model_v3": pv3, "model_v2": pv2, "model_v1": pv1, "B0_station_mean": pb0, "B1_station_x_timeslot": pb1,
         "B1a_age_x_station_reference": pb1a}
kids = np.array([r["card_hash"] for r in rows]); uk = np.unique(kids)
idx = {k: np.where(kids == k)[0] for k in uk}
rng = np.random.default_rng(2026)
boot = {k: [] for k in preds}
for _ in range(B):
    take = np.concatenate([idx[k] for k in rng.choice(uk, size=len(uk), replace=True)])
    for k, p in preds.items():
        boot[k].append(np.mean((p[take] - y[take]) ** 2))
boot = {k: np.array(v) for k, v in boot.items()}
def ci(a): return [round(float(np.percentile(a, 2.5)), 4), round(float(np.percentile(a, 97.5)), 4)]
res = {"session": S, "n_answers": int(len(y)), "n_children": int(len(uk)), "base_rate": round(float(y.mean()), 4),
       "brier": {k: {"value": round(float(np.mean((p - y) ** 2)), 4), "ci95": ci(boot[k])} for k, p in preds.items()},
       "delta": {}}
for b in ["B0_station_mean", "B1_station_x_timeslot", "B1a_age_x_station_reference", "model_v1", "model_v2"]:
    d = boot[b] - boot["model_v3"]
    res["delta"][b + "_minus_model_v3"] = {"value": round(float(np.mean((preds[b] - y) ** 2) - np.mean((pv3 - y) ** 2)), 4),
        "ci95": ci(d), "p5": round(float(np.percentile(d, 5)), 4), "reject_H0_alpha05": bool(np.percentile(d, 5) > 0),
        "share_boot_le_0": round(float(np.mean(d <= 0)), 4)}
# calibration bins (deciles of model probability)
bins = np.clip((pv3 * 10).astype(int), 0, 9)
res["calibration"] = [{"bin": int(b), "n": int((bins == b).sum()), "mean_pred": round(float(pv3[bins == b].mean()), 3),
                       "obs": round(float(y[bins == b].mean()), 3)} for b in range(10) if (bins == b).sum() >= 10]
# decisions: live loop log is the record of what the station did
lab = labels()
loop = [r for r in csv.DictReader(open(os.path.join(ROOT, f"logs/loop_log{'' if S == 'S3' else '_' + S}.csv"))) if r["session"] == S]
dates = sorted({r["date"] for r in loop})
flag = {}
for who, col in (("model", "model_event"), ("b0", "b0_event"), ("b1", "b1_event")):
    for r in loop:
        if r[col] == "FLAG_ON":
            flag.setdefault((r["date"], r["station"]), {})[who] = r["ts"]
units = sorted({(r["date"], r["station"]) for r in loop})
dec = {}
for who in ("model", "b0", "b1"):
    c = dict(TP=0, FP=0, FN=0, TN=0)
    for u in units:
        f = who in flag.get(u, {}); t = lab[u]
        c["TP" if f and t else "FP" if f else "FN" if t else "TN"] += 1
    c["false_alarms_per_day"] = round(c["FP"] / len(dates), 2)
    c["recall"] = round(c["TP"] / max(1, c["TP"] + c["FN"]), 3)
    dec[who] = c
res["decisions"] = dec
res["station_days"] = [{"date": d, "station": s, "label": lab[(d, s)], "n": sum(1 for r in loop if r["date"] == d and r["station"] == s),
                        **{w: flag.get((d, s), {}).get(w, "") for w in ("model", "b0", "b1")}} for (d, s) in units]
# consistency: replaying the rule offline must reproduce the live decisions
rule = json.load(open(os.path.join(ROOT, "model/decision_rule.json" if S == "S3" else f"model/decision_rule_{S}.json")))
rep = replay(rows, P, rule["gap_threshold"], rule["n_min"], rule.get("z", 1.96), rule.get("confirm", 1))
res["replay_matches_live"] = all((rep[u]["model"] is not None) == ("model" in flag.get(u, {})) for u in units)
# accuracy before / after hint mode switched on, on flagged station-days
ba = []
for u in units:
    if "model" in flag.get(u, {}):
        rs = [r for r in loop if (r["date"], r["station"]) == u]
        pre = [int(r["y_first"]) for r in rs if r["hint_shown"] == "0"]; post = [int(r["y_first"]) for r in rs if r["hint_shown"] == "1"]
        ba.append({"date": u[0], "station": u[1], "label": lab[u], "acc_before": round(np.mean(pre), 3) if pre else None, "n_before": len(pre),
                   "acc_after": round(np.mean(post), 3) if post else None, "n_after": len(post)})
res["hint_before_after"] = ba
res["fail_safe_cycles"] = sum(int(r["fail_safe"]) for r in loop)
json.dump(res, open(os.path.join(ROOT, f"eval/results_{S}.json"), "w"), indent=1, ensure_ascii=False)
print(json.dumps({k: res[k] for k in ("n_answers", "n_children", "base_rate", "brier", "delta", "decisions", "replay_matches_live", "hint_before_after", "fail_safe_cycles")}, indent=1))
