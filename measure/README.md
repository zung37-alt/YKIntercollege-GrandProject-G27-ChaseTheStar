# Measurements on the real station (S0)

- `recorder.html`: open in Chrome (Web Serial), press "ESP32 연결", choose the ESP32 port. Buttons mark the
  video, the 30 staged trials and each fail-safe trial in the log; "무인 가동 시작" replays the 210 recorded
  S4 ST1 cycles (12/1-12/5) every 20 s (about 70 min); "기록 저장 (CSV)" saves every line.
- CSV columns: `pc_time, kind, line`. `kind` = LOOP (one row per cycle), HB (heartbeat every 60 s), ERR,
  NOTE (markers), SENT (commands), TXT (readable lines).
- LOOP fields: ms, cycle, uid, station, dwell_min, order_k, prior_n, prior_correct, e (model probability),
  infer_us, tap_quiz_ms, result (F/S/X/T), y, n, gap, ci_hi, streak, led, event, decide_us, tap_decide_ms,
  fail_safe, input (tft/serial/replay).
- HB fields: ms, uptime_s, rfid_ok, uno_ok, cycles, errors, rfid_reinits, free_heap, led.
- `analyse_presentation.py`: reproduces every 8-9 Dec number in Section 6 from `data/s0_presentation/`.
