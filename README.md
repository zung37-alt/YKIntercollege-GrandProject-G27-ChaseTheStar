# Chase the Star — ACDT Project 2, team G27 (B-2)

RFID quiz stations for Seoul Children's Museum. At each station an ESP32 predicts a child's chance of a
correct first try (logistic regression, 11 numbers, 44 bytes) and keeps a running tally of
"observed minus expected" for the day. When children there answer clearly below what the model
expects, the station turns on its status LED and logs a flag for staff.

Decision rule: when a station has at least 30 answers today, its first-try accuracy is at least
10 points below the model's expectation, the upper end of the z = 2.33 interval is below 0, and this
holds for 5 answers in a row, the status LED turns on. If no answer comes within 30 s the cycle is left
out of the tally; a restart turns the LED off.

One-minute video (real station, card tap to LED): https://drive.google.com/file/d/13W-sSoprEYxvegsPIBkP6U3BMi5pXT9C/view

> **Data notice.** All child play in sessions S1–S4 is **simulated** (`source = SIMULATED`), with our
> professor's approval. The only real data are S0: adults using our stations at the joint presentation
> (8–9 Dec, names removed) and our own hardware runs on 14 Dec.
>
> **Confidential file not included.** `sim/institutional_params.py` holds the museum's statistics under
> an NDA and is not in this repository, so `run_all.sh` cannot regenerate S1–S4 without it. Every
> generated file (raw logs, processed answers, models, results, loop logs) is included, so all
> numbers in the report can be checked from what is here. Course staff can ask the team for the file.

## Folders
| Folder | What |
| --- | --- |
| `data/` | `raw/` simulated server logs per session day, `processed/` one row per first-try answer, `labels/` station-day labels and agreement script, `s0_presentation/` real presentation logs (8–9 Dec, names removed), Data Sheet, labelling protocol |
| `sim/` | play simulator (same message flow as our hardware); museum parameters withheld (see above) |
| `baseline/` | B0 (station mean, raw accuracy < 55%) and B1 (station × time of day), fitted on S1 |
| `model/` | `train.py`, models v1/v2/v3 (`model.json` = deployed v3), `model.h`, decision-rule files, model card |
| `eval/` | threshold choice (S2), fix choice (S1+S2), locked-test evaluation, `results_S3.json`, `results_S4.json` |
| `logs/` | `loop_log.csv` (S3) and `loop_log_S4.csv`, one row per cycle. The flagged state is still called `HINT` in these logs, its name from an earlier design; it only turns on the LED |
| `device/esp32/` | `cts_decision.h` (rule), `cts_model.h` (weights), `test_harness.cpp` (C++ vs Python on all 2,226 S3+S4 cycles) |
| `device/station_cts_final/` | ESP32 firmware used for every 14 Dec hardware measurement (on-device model + LED, standalone over USB) |
| `device/station_cts_final_fixed/` | same firmware with the fix for failure F12 (card taps ignored while the TFT shows its result screen) |
| `device/host_test/` | runs the firmware on a laptop: 210-cycle replay check and the F12 test (`run_tests.sh`) |
| `launchpad/` | the system shown at the presentation: Python server, kiosk/big-screen pages, gate reader, station ESP32 + Uno firmware, end-to-end test. Wi-Fi settings are placeholders |
| `measure/` | `recorder.html` (Chrome Web Serial recorder used on 14 Dec), `runs/` measured CSVs, `analyse_presentation.py` |
| `docs/` | pre-registration, failure log, safety and privacy check, `numbers.md` |

## Checks anyone can run (no hardware)
```bash
pip install -r requirements.txt
python3 eval/evaluate.py S3            # re-scores the locked test from data/processed
(cd device/esp32 && g++ -O2 -std=c++17 test_harness.cpp -o harness \
   && ./harness ../../logs/loop_log.csv 1.96 1 && ./harness ../../logs/loop_log_S4.csv 2.33 5)
                                       # expect: 1,176 + 1,050 rows, max diff about 0.0001, 0 flag mismatches
bash device/host_test/run_tests.sh     # firmware on the laptop: 210 cycles, 3/3 flags; F12 test ALL PASS
python3 measure/analyse_presentation.py data/s0_presentation/S0_presentation_answers_20261208-09.csv \
        data/s0_presentation/S0_presentation_events_20261208-09.csv
```

## Rebuilding the hardware
- **Station for the measurements (ST1):** RC522 → ESP32 SPI (SDA 5, SCK 18, MOSI 23, MISO 19, RST 22, 3.3 V, GND);
  ESP32 GPIO17 → Uno A5; Uno D11 → 1 kΩ → ESP32 GPIO16, with 2 kΩ from GPIO16 to GND; shared GND;
  status LED on GPIO2 through a series resistor to GND (our ESP32 board has no on-board user LED).
  Uno + 2.4" TFT runs `launchpad/firmware/station_uno`. Flash `device/station_cts_final` to the ESP32
  (board "ESP32 Dev Module", no extra libraries), open `measure/recorder.html` in Chrome and connect.
- **Full presented system:** see `launchpad/README.md` and the step-by-step Korean guide `launchpad/README_setup_KO.md`.

## Measurements (S0)
- `measure/runs/G27_S0_2026-12-14_1_video_take.csv`: the one-minute video take (33 preloaded simulated answers, then a real card tap).
- `measure/runs/G27_S0_2026-12-14_2_staged_30_trials.csv`: 30 staged card trials on ST1.
- `measure/runs/G27_S0_2026-12-14_3_failsafe_5_trials.csv`: the 5 fail-safe trials.
- `measure/runs/G27_S0_2026-12-14_4_unattended_70min.csv`: unattended run, 210 replayed S4 cycles, 10:47-11:57, plus heartbeats until 12:08.
- `measure/runs/G27_S0_2026-12-14_5_failsafe3_retry_SCK.csv`: fail-safe 3 again, with the reader's clock wire (SCK, D18) pulled; the first try pulled 3.3 V and was not detected.
- `measure/runs/G27_S0_2026-12-14_6_F12_retest_fixed_firmware.csv`: F12 re-test after flashing `station_cts_final_fixed` (taps during the result screen are ignored).
- `measure/runs/G27_S0_2026-12-14_0_full_log.csv`: the recorder's whole log for 14 Dec until 12:31, files 1-5 in one.
- `data/s0_presentation/`: 42 answers from 22 adults at the joint presentation, server log of every tap.
