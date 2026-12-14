"""Chase the Star play simulator  -> data/raw/<session>_<date>/server_log.jsonl + staff_notes.csv

SIMULATED DATA. Children did not play at the museum. Our professor allowed simulated child
play because on-site testing with children was not possible this term. The simulator follows
the exact message flow of our hardware (kiosk join -> station tag -> TFT quiz -> answer),
uses our 5 real stations and questions, and draws visitor volume, timing and group visits from
the museum's own statistics (sim/institutional_params.py).

Usage:
  python sim/simulate.py --sessions S1 S2              # training + validation days, no controller
  python sim/simulate.py --sessions S3 --live          # locked-test days, model controls hint mode
"""
import argparse, csv, hashlib, json, math, os, random, sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sim import institutional_params as IP
from common.features import age_band, feature_row, predict, time_slot, STATIONS
from common.decision import StationMonitor, RawRateMonitor

FLOOR = {"ST1": 1, "ST5": 1, "ST2": 2, "ST3": 3, "ST4": 3}
ANSWER_KEY = {"ST1": 1, "ST2": 2, "ST3": 3, "ST4": 2, "ST5": 2}   # 1-based, as in the station firmware

# ---- hidden "true" behaviour of children (never shown to the models) ----
A_STATION = {"ST1": 1.3, "ST2": 0.2, "ST3": 0.9, "ST4": 1.5, "ST5": 2.0}   # logit at age 9
B_AGE, B_DWELL, B_GROUP, B_ORDER, B_LATE = 0.32, 0.50, -0.30, -0.05, -0.15
SD_ABILITY, HINT_EFFECT, SECOND_TRY_BONUS = 0.7, 0.0, 0.4

# ---- operating-day plan: sessions, group bookings, planted problems, staff notes ----
# problems: (station, start "HH:MM", end "HH:MM", logit shift, note)
DAYS = {
 "S1": [
  ("2026-11-10", [("kinder", 26, "10:05")], [], {}),
  ("2026-11-11", [], [("ST3", "10:00", "13:30", -1.4, "ST3 물 펌프 정지 - 물줄기가 안 흐름. 13:30 시설팀 재가동")], {}),
  ("2026-11-12", [("kinder", 24, "10:10"), ("elem", 22, "11:00")], [], {"ST2": "오전 단체 두 팀 몰림. 아이들이 질문이 어렵다고 함. 전시물 정상"}),
  ("2026-11-13", [], [("ST2", "12:00", "18:00", -1.2, "ST2 손잡이 발전기 고장 - 버스 모형 불이 안 켜짐. 다음날 교체")], {}),
  ("2026-11-14", [], [], {"ST5": "화면이 어둡다는 보호자 문의. 확인 결과 밝기 정상"}),
  ("2026-11-15", [], [("ST4", "14:00", "18:00", -1.0, "ST4 분리수거 패널 청소로 철거, 18:00 재설치")], {}),
 ],
 "S2": [
  ("2026-11-17", [("kinder", 28, "10:05")], [("ST1", "10:00", "15:00", -1.2, "ST1 수어 영상 모니터 꺼짐. 15:00 재부팅")], {}),
  ("2026-11-18", [("kinder", 25, "10:00"), ("kinder", 21, "10:20")], [], {"ST2": "유치원 두 팀 연속 방문, 대기 줄 김. 전시물 이상 없음"}),
  ("2026-11-21", [], [("ST3", "13:00", "18:00", -1.4, "ST3 수로 막힘 - 물이 위쪽 칸에 고여 흐르지 않음")], {"ST4": "텐트 지퍼 고장 신고, 체험에는 지장 없음"}),
 ],
 "S3": [
  ("2026-11-24", [("kinder", 27, "10:05")], [("ST3", "10:00", "14:00", -1.4, "ST3 물 펌프 정지 - 오전 내내 물 안 흐름. 14:00 재가동")], {}),
  ("2026-11-26", [("kinder", 26, "10:00"), ("kinder", 23, "10:15")], [], {"ST2": "유치원 7세반 두 팀, 질문 어려워함. 전시물 정상", "ST1": "대기 줄 길었음"}),
  ("2026-11-27", [("elem", 24, "10:00")], [("ST4", "10:00", "18:00", -1.0, "ST4 분리수거 안내판 교체 작업으로 철거 - 퀴즈 내용과 전시가 안 맞음")], {}),
  ("2026-11-28", [], [("ST1", "12:00", "18:00", -1.2, "ST1 그림 카드 판 떨어짐 - 몸짓 따라하기 코너 사용 불가")], {}),
  ("2026-11-29", [], [], {"ST5": "보호자 한 분이 정답이 애매하다고 함. 확인 결과 문항 정상"}),
 ],
}
NETWORK_DROPS = {"2026-11-28": ("14:10", "14:14"), "2026-12-04": ("11:30", "11:33")}

# S4 = fresh re-test session generated AFTER the S3 fix was chosen. Its groups and problems are drawn at
# random from a fixed seed, so nobody hand-placed them where the new rule would look good.
PROBLEM_TEXT = {"ST1": "수어 영상 모니터 꺼짐", "ST2": "손잡이 발전기 고장 - 버스 모형 불 안 켜짐",
                "ST3": "물 펌프 정지 - 물줄기 안 흐름", "ST4": "분리수거 패널 철거 - 퀴즈와 전시가 안 맞음",
                "ST5": "다정함 그림책 영상 꺼짐"}
def _make_s4():
    r = random.Random("2026-S4-plan")
    days = []
    for date in ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"]:
        wd = datetime.strptime(date, "%Y-%m-%d").weekday() < 5
        groups = []
        if wd:
            for gi in range(np_poisson(r, 1.0)):
                kind = "kinder" if r.random() < 0.85 else "elem"
                groups.append((kind, r.randint(18, 30), f"10:{r.choice(['00', '05', '10', '20'])}" if gi == 0 else "11:00"))
        probs = []
        for st in STATIONS:
            if r.random() < 0.15:
                h0 = r.randint(10, 14); h1 = min(18, h0 + r.randint(3, 8))
                probs.append((st, f"{h0:02d}:00", f"{h1:02d}:00", r.choice([-1.0, -1.2, -1.4]), "ST" + st[2] + " " + PROBLEM_TEXT[st]))
        days.append((date, groups, probs, {}))
    return days
# S3 and S4 Wi-Fi loss windows above exercise the fail-safe path

def hm(date, s):
    return datetime.strptime(date + " " + s, "%Y-%m-%d %H:%M")

def sig(z):
    return 1 / (1 + math.exp(-z))

def make_children(date, groups, rng):
    d = datetime.strptime(date, "%Y-%m-%d")
    weekend = d.weekday() >= 5
    kids = []
    eligible = IP.CHILD_SHARE_INDIVIDUAL * IP.SHARE_AGE_6_12_AMONG_CHILDREN * IP.CARD_UPTAKE
    if weekend:
        per_hour = {h: v * eligible for h, v in IP.WEEKEND_ENTRY_PER_DAY.items()}
    else:
        per_hour = {h: v / IP.WEEKDAYS_2025 * eligible for h, v in IP.WEEKDAY_INDIVIDUAL_TOTAL.items()}
    ages, w = zip(*IP.FAMILY_AGE_WEIGHTS.items())
    for h, lam in per_hour.items():
        n = np_poisson(rng, lam)
        for _ in range(n):
            t = d.replace(hour=h) + timedelta(minutes=rng.uniform(0, 59))
            kids.append(dict(age=rng.choices(ages, w)[0], group=0, gid="", checkin=t))
    for gi, (kind, size, start) in enumerate(groups):
        t0 = hm(date, start)
        for _ in range(size):
            age = rng.choice([6, 6, 6, 7]) if kind == "kinder" else rng.choice([8, 9, 9, 10])
            kids.append(dict(age=age, group=1, gid=f"G{gi+1}", checkin=t0 + timedelta(minutes=rng.uniform(0, 12))))
    for k in kids:
        k["ability"] = rng.gauss(0, SD_ABILITY)
    return kids, weekend

def np_poisson(rng, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    if lam > 30:
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1

def plan_route(kid, rng):
    if kid["group"]:
        n = rng.choices([5, 4, 3], [.75, .20, .05])[0]
        order = sorted(STATIONS, key=lambda s: (FLOOR[s], rng.random()))[:n]
        med_first, med_gap, sd = 7, 9, .35
    else:
        n = rng.choices([1, 2, 3, 4, 5], [.08, .12, .20, .25, .35])[0]
        order = rng.sample(STATIONS, n)
        med_first, med_gap, sd = 9, 13, .5
    t, taps = kid["checkin"], []
    for k, st in enumerate(order):
        dwell = rng.lognormvariate(math.log(med_first if k == 0 else med_gap), sd)
        t = t + timedelta(minutes=dwell)
        if t.hour >= 18 or (t.hour == 17 and t.minute > 50):
            break
        taps.append((t, st, dwell))
        t = t + timedelta(minutes=1)
    return taps

def card_uid(rng):
    return " ".join(f"{rng.randrange(256):02X}" for _ in range(4))

def simulate_day(session, date, groups, problems, notes, rng, live=None, out_dir=None):
    kids, weekend = make_children(date, groups, rng)
    events, log = [], []
    for i, k in enumerate(kids):
        k["profile"] = f"P-{date[5:7]}{date[8:]}-{i:04d}"
        k["uid"] = card_uid(rng)
        k["card_hash"] = hashlib.sha256((date + k["uid"] + k["profile"]).encode()).hexdigest()[:10]
        log.append(dict(ts=k["checkin"].isoformat(timespec="seconds"), event="join", profile=k["profile"],
                        card_hash=k["card_hash"], age_band=age_band(k["age"]), group_id=k["gid"]))
        k["prior_n"] = 0; k["prior_correct"] = 0; k["last_t"] = k["checkin"]
        for (t, st, dwell) in plan_route(k, rng):
            events.append((t, st, dwell, k))
    events.sort(key=lambda e: e[0])
    prob = [(s, hm(date, a), hm(date, b), shift) for s, a, b, shift, _ in problems]
    drop = NETWORK_DROPS.get(date)
    mon = {s: StationMonitor(**(live["rule"] if live else {})) for s in STATIONS}
    b0 = {s: RawRateMonitor() for s in STATIONS}
    b1 = {s: StationMonitor(**(live["rule"] if live else {})) for s in STATIONS}
    loop_rows = []
    for (t, st, dwell, k) in events:
        order_k = k["prior_n"] + 1
        dwell_min = (t - k["last_t"]).total_seconds() / 60
        late = 1 if (t.hour > 16 or (t.hour == 16 and t.minute >= 30)) else 0
        log.append(dict(ts=t.isoformat(timespec="seconds"), event="tag", station=st, card_hash=k["card_hash"]))
        offline = bool(drop and hm(date, drop[0]) <= t < hm(date, drop[1]))
        hint_on = bool(live and not offline and mon[st].hint)
        z = (A_STATION[st] + B_AGE * (k["age"] - 9) + k["ability"] + B_DWELL * math.log(max(1, min(40, dwell_min)) / 10)
             + B_GROUP * k["group"] + B_ORDER * (order_k - 1) + B_LATE * late)
        for s, a, b, shift in prob:
            if s == st and a <= t < b:
                z += shift
        if hint_on:
            z += HINT_EFFECT
        p1 = sig(z)
        rt = rng.lognormvariate(math.log(6.5 + (1.5 if k["age"] <= 7 else 0)), .55)
        if rng.random() < (0.025 if k["age"] <= 7 else 0.012):
            rt = 30.1
        if rt > 30:
            log.append(dict(ts=(t + timedelta(seconds=32)).isoformat(timespec="seconds"), event="timeout", station=st,
                            card_hash=k["card_hash"], hint=int(hint_on)))
            k["last_t"] = t
            continue
        y1 = 1 if rng.random() < p1 else 0
        key = ANSWER_KEY[st]
        choice1 = key if y1 else rng.choice([c for c in (1, 2, 3) if c != key])
        log.append(dict(ts=(t + timedelta(seconds=3 + rt)).isoformat(timespec="seconds"), event="answer", station=st,
                        card_hash=k["card_hash"], attempt=1, choice=choice1, correct=y1, rt_ms=int(rt * 1000),
                        hint=int(hint_on), offline=int(offline)))
        y2 = ""
        if not y1:
            y2 = 1 if rng.random() < max(0.5, sig(z + SECOND_TRY_BONUS)) else 0
            choice2 = key if y2 else [c for c in (1, 2, 3) if c not in (key, choice1)][0]
            log.append(dict(ts=(t + timedelta(seconds=8 + rt)).isoformat(timespec="seconds"), event="answer", station=st,
                            card_hash=k["card_hash"], attempt=2, choice=choice2, correct=y2,
                            rt_ms=int(rng.lognormvariate(math.log(4.5), .5) * 1000), hint=int(hint_on), offline=int(offline)))
        if live:
            # the server knows only what the card did today: no age band, no group flag (the desk asks neither)
            f = feature_row(st, "", 0, dwell_min, order_k, k["prior_n"], k["prior_correct"], late, int(weekend))
            e = predict(live["model"], f)
            pb0 = live["b0"]["p_station"][st]
            pb1 = live["b1"]["p_slot_station"][time_slot(t, weekend) + "|" + st]
            if offline:
                state, event = ("HINT" if mon[st].hint else "OBSERVE"), "FAILSAFE_NORMAL_QUIZ"
            else:
                state, event = mon[st].update(y1, e)
            s0, ev0 = b0[st].update(y1) if not offline else (("HINT" if b0[st].hint else "OBSERVE"), "")
            s1, ev1 = b1[st].update(y1, pb1) if not offline else (("HINT" if b1[st].hint else "OBSERVE"), "")
            g, lo, hi = mon[st].gap()
            loop_rows.append(dict(
                cycle_id=f"{date}-{len(loop_rows)+1:04d}", ts=t.isoformat(timespec="seconds"), session=session, date=date,
                station=st, card_hash=k["card_hash"], order_k=order_k,
                dwell_min=round(dwell_min, 2), prior_n=k["prior_n"], prior_correct=k["prior_correct"], late=late,
                weekend=int(weekend), e_model=round(e, 4), p_b0=round(pb0, 4), p_b1=round(pb1, 4), y_first=y1,
                y_second=y2, hint_shown=int(hint_on), n=mon[st].n, O=round(mon[st].O, 1), E=round(mon[st].E, 3),
                V=round(mon[st].V, 3), gap=round(g, 4), ci_lo=round(lo, 4), ci_hi=round(hi, 4),
                model_state=state, model_event=event, b0_shadow_state=s0, b0_event=ev0, b1_shadow_state=s1, b1_event=ev1,
                fail_safe=int(offline), source="SIMULATED", latency_ms=""))
            if event == "FLAG_ON":
                log.append(dict(ts=t.isoformat(timespec="seconds"), event="hint_mode_on", station=st, gap=round(g, 4),
                                ci_hi=round(hi, 4), n=mon[st].n))
        if not offline:
            k["prior_n"] += 1; k["prior_correct"] += y1
        k["last_t"] = t
    # staff notes: one row per station-day
    note_rows = []
    for st in STATIONS:
        txt = notes.get(st, "")
        for s, a, b, shift, msg in problems:
            if s == st:
                txt = (txt + " / " if txt else "") + f"{a}-{b} {msg}"
        note_rows.append(dict(session=session, date=date, station=st, staff_note=txt or "특이사항 없음",
                              true_problem=int(any(p[0] == st for p in problems))))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "server_log.jsonl"), "w", encoding="utf-8") as fh:
            for r in sorted(log, key=lambda r: r["ts"]):
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return note_rows, loop_rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", nargs="+", default=["S1", "S2"])
    ap.add_argument("--live", action="store_true", help="run model + shadow baselines in the loop (S3)")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--rule", default="model/decision_rule.json")
    ap.add_argument("--loop-out", default="logs/loop_log.csv")
    a = ap.parse_args()
    live = None
    if a.live:
        live = dict(model=json.load(open(os.path.join(ROOT, "model/model.json"))),
                    b0=json.load(open(os.path.join(ROOT, "baseline/baseline.json"))),
                    rule=json.load(open(os.path.join(ROOT, a.rule))))
        live["b1"] = live["b0"]
    if "S4" in a.sessions:
        DAYS["S4"] = _make_s4()
    truth_rows, loop_all = [], []
    for s in a.sessions:
        rng = random.Random(f"{a.seed}-{s}")
        for (date, groups, problems, notes) in DAYS[s]:
            out = os.path.join(ROOT, "data/raw", f"{s}_{date}")
            nr, lr = simulate_day(s, date, groups, problems, notes, rng, live=live, out_dir=out)
            with open(os.path.join(out, "staff_notes.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["session", "date", "station", "staff_note"])
                w.writeheader(); [w.writerow({k: r[k] for k in w.fieldnames}) for r in nr]
            truth_rows += nr; loop_all += lr
    # simulation key (ground truth of planted problems): kept apart from the labellers
    key_path = os.path.join(ROOT, "sim/answer_key_problems.csv")
    old = []
    if os.path.exists(key_path):
        old = [r for r in csv.DictReader(open(key_path, encoding="utf-8")) if r["session"] not in a.sessions]
    with open(key_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["session", "date", "station", "true_problem"])
        w.writeheader()
        for r in old + truth_rows:
            w.writerow({k: r[k] for k in w.fieldnames})
    if live:
        with open(os.path.join(ROOT, a.loop_out), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(loop_all[0].keys()))
            w.writeheader(); w.writerows(loop_all)
    print("days:", sum(len(DAYS[s]) for s in a.sessions), "loop rows:", len(loop_all))

if __name__ == "__main__":
    main()
