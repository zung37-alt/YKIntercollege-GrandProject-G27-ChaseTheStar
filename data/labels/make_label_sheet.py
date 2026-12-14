"""Builds the station-day labelling sheet from staff notes (all sessions).
label_A = draft labels prepared with an AI assistant by applying the written protocol to each note.
label_B, label_C = two team members label the noted station-days independently (kept when this script is re-run).
Then run: python data/labels/agreement.py"""
import csv, glob, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "data/labels/station_day_labels.csv")
keep = {}
if os.path.exists(OUT):     # never overwrite labels a team member already entered
    keep = {(r["date"], r["station"]): (r.get("label_B", ""), r.get("label_C", "")) for r in csv.DictReader(open(OUT, encoding="utf-8-sig"))}
rows = []
for f in sorted(glob.glob(os.path.join(ROOT, "data/raw/S*_*/staff_notes.csv"))):
    rows += list(csv.DictReader(open(f, encoding="utf-8")))
UNAVAILABLE = re.compile(r"(정지|고장|꺼짐|막힘|철거|떨어짐|사용 불가|안 흐름|안 맞음)")
for r in rows:
    # protocol rule 1: the exhibit's learning element was unavailable or changed for >= 1 hour
    win = re.search(r"(\d\d):(\d\d)-(\d\d):(\d\d)", r["staff_note"])
    hours = (int(win.group(3)) * 60 + int(win.group(4)) - int(win.group(1)) * 60 - int(win.group(2))) / 60 if win else 0
    r["label_A"] = int(bool(UNAVAILABLE.search(r["staff_note"])) and hours >= 1)
    r["label_B"], r["label_C"] = keep.get((r["date"], r["station"]), ("", ""))
with open(OUT, "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=["session", "date", "station", "staff_note", "label_A", "label_B", "label_C"])
    w.writeheader(); w.writerows(rows)
print(len(rows), "station-days;", sum(r["label_A"] for r in rows), "labelled problem by A")
