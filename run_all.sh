#!/usr/bin/env bash
# Rebuilds every number in the report from scratch (about 1 minute). Needs: python3, numpy, scikit-learn, g++.
set -e
cd "$(dirname "$0")"
python3 sim/simulate.py --sessions S1 S2                 # simulated training + validation days
python3 data/build_dataset.py && python3 data/labels/make_label_sheet.py   # raw logs -> answers; staff notes -> label sheet
python3 baseline/baseline.py                             # B0, B1 on S1
python3 model/train.py                                   # v1, v2 on S1, C chosen on S2, writes model.h
cp model/model.h device/esp32/cts_model.h
python3 eval/choose_threshold.py                         # pre-registered threshold check on S2
python3 sim/simulate.py --sessions S3 --live             # locked test, model in the loop, shadow baselines
python3 data/build_dataset.py && python3 data/labels/make_label_sheet.py
python3 eval/evaluate.py S3 > /dev/null
python3 eval/choose_fix_S1S2.py                          # fix after S3 failure F1, chosen on S1+S2 only
python3 sim/simulate.py --sessions S4 --live --rule model/decision_rule_S4.json --loop-out logs/loop_log_S4.csv
python3 data/build_dataset.py && python3 data/labels/make_label_sheet.py
python3 eval/evaluate.py S4 > /dev/null
(cd device/esp32 && g++ -O2 -std=c++17 test_harness.cpp -o harness && ./harness ../../logs/loop_log.csv 1.96 1 && ./harness ../../logs/loop_log_S4.csv 2.33 5)
python3 make_numbers.py > /dev/null && echo "done -> docs/numbers.md"
