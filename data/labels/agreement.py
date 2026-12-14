"""Agreement on station-day labels (protocol section 3).
label_A = draft labels from applying the written rule (make_label_sheet.py, AI-assisted).
label_B, label_C = two team members, each labelling blind on a separate sheet, the station-days whose
staff note reports anything. Prints percentage agreement and Cohen's kappa for each pair, and every
disagreement; the final label is decided by the protocol's rule (section 2)."""
import csv, os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
rows = list(csv.DictReader(open(os.path.join(ROOT, "data/labels/station_day_labels.csv"), encoding="utf-8-sig")))
done = [r for r in rows if r["label_B"].strip() != "" and r["label_C"].strip() != ""]
if not done:
    print("label_B / label_C are empty: two team members must fill them first."); raise SystemExit

def compare(x, y):
    a = [int(r[x]) for r in done]; b = [int(r[y]) for r in done]
    agree = sum(i == j for i, j in zip(a, b)) / len(done)
    pa, pb = sum(a) / len(a), sum(b) / len(b)
    pe = pa * pb + (1 - pa) * (1 - pb)
    kappa = (agree - pe) / (1 - pe) if pe < 1 else 1.0
    return sum(i == j for i, j in zip(a, b)), agree, kappa

print(f"double-labelled: {len(done)}/{len(rows)} station-days ({len(done)/len(rows):.0%})")
for x, y in [("label_B", "label_C"), ("label_B", "label_A"), ("label_C", "label_A")]:
    n, agree, kappa = compare(x, y)
    print(f"{x} vs {y}: {n}/{len(done)} agree ({agree:.1%}), Cohen's kappa {kappa:.2f}")
for r in done:
    if len({r["label_A"], r["label_B"].strip(), r["label_C"].strip()}) > 1:
        print("DISAGREE:", r["date"], r["station"], r["staff_note"], "| A", r["label_A"], "B", r["label_B"], "C", r["label_C"])
