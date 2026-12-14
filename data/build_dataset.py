"""Raw server logs -> one row per first-try answer, with the features known at tap time.
Usage: python data/build_dataset.py            (all sessions found in data/raw)"""
import csv, glob, json, os, sys
from datetime import datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

COLS = ["session", "date", "ts", "station", "card_hash", "age_band", "group", "order_k", "dwell_min",
        "prior_n", "prior_correct", "late", "weekend", "hint", "offline", "y_first", "y_second", "rt_ms"]

def build(folder):
    session, date = os.path.basename(folder).split("_")
    weekend = int(datetime.strptime(date, "%Y-%m-%d").weekday() >= 5)
    kids, rows, pending, timeouts = {}, [], {}, 0
    for line in open(os.path.join(folder, "server_log.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        ts = datetime.fromisoformat(r["ts"])
        if r["event"] == "join":
            kids[r["card_hash"]] = dict(band=r["age_band"], group=int(bool(r["group_id"])), last=ts, n=0, c=0)
        elif r["event"] == "tag":
            k = kids[r["card_hash"]]
            late = int(ts.hour > 16 or (ts.hour == 16 and ts.minute >= 30))
            pending[r["card_hash"]] = dict(session=session, date=date, ts=r["ts"], station=r["station"],
                card_hash=r["card_hash"], age_band=k["band"], group=k["group"], order_k=k["n"] + 1,
                dwell_min=round((ts - k["last"]).total_seconds() / 60, 2), prior_n=k["n"], prior_correct=k["c"],
                late=late, weekend=weekend)
            k["last"] = ts
        elif r["event"] == "timeout":
            timeouts += 1
            pending.pop(r["card_hash"], None)
        elif r["event"] == "answer":
            k = kids[r["card_hash"]]
            if r["attempt"] == 1:
                row = pending.pop(r["card_hash"])
                row.update(hint=r["hint"], offline=r["offline"], y_first=r["correct"], y_second="", rt_ms=r["rt_ms"])
                rows.append(row)
                if not r["offline"]:
                    k["n"] += 1; k["c"] += r["correct"]
            else:
                rows[[i for i, x in enumerate(rows) if x["card_hash"] == r["card_hash"]][-1]]["y_second"] = r["correct"]
    return session, rows, timeouts

def main():
    out = {}
    tout = {}
    for folder in sorted(glob.glob(os.path.join(ROOT, "data/raw/S*_*"))):
        s, rows, t = build(folder)
        out.setdefault(s, []).extend(rows); tout[s] = tout.get(s, 0) + t
    os.makedirs(os.path.join(ROOT, "data/processed"), exist_ok=True)
    for s, rows in out.items():
        with open(os.path.join(ROOT, f"data/processed/answers_{s}.csv"), "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS); w.writeheader(); w.writerows(rows)
        print(s, "answers:", len(rows), "children:", len({r['card_hash'] for r in rows}), "timeouts excluded:", tout[s])

if __name__ == "__main__":
    main()
