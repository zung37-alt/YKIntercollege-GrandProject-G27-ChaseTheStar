"""Percentage agreement between label_A and label_B (+ Cohen's kappa) and the adjudicated label.
Disagreements are printed; the team decides them together and writes 'final' in adjudicated.csv."""
import csv, os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
rows = list(csv.DictReader(open(os.path.join(ROOT, "data/labels/station_day_labels.csv"), encoding="utf-8-sig")))
done = [r for r in rows if r["label_B"].strip() != ""]
if not done:
    print("label_B is empty: ask a second team member to fill it first."); raise SystemExit
a = [int(r["label_A"]) for r in done]; b = [int(r["label_B"]) for r in done]
agree = sum(x == y for x, y in zip(a, b)) / len(done)
pa, pb = sum(a) / len(a), sum(b) / len(b)
pe = pa * pb + (1 - pa) * (1 - pb)
kappa = (agree - pe) / (1 - pe) if pe < 1 else 1.0
print(f"double-labelled: {len(done)}/{len(rows)} ({len(done)/len(rows):.0%}); agreement {agree:.1%}; kappa {kappa:.2f}")
for r in done:
    if r["label_A"] != r["label_B"].strip():
        print("DISAGREE:", r["date"], r["station"], r["staff_note"])
