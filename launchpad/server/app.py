"""
SangSang Launchpad 서버

  python server/app.py            (또는 uvicorn server.app:app --host 0.0.0.0 --port 8000)

구성
  ① 시리얼 리스너  ← USB ← 입구·퇴장 Uno (HELLO,GATE,n / TAG,UID)
  ② HTTP API       ← Wi-Fi ← ESP32 스테이션 (/api/station/*)
  ③ 웹소켓 허브    ↔ 등록 화면 · 퇴장 화면 · 빅스크린 (/ws/{screen})
  ④ SQLite DB      프로필 · 카드 · 답 · 증서 · 이벤트
  ⑤ 입구/퇴장 상태 머신

규칙 요약
  - 퀴즈는 스테이션당 방문 1회. 결과 F(첫 시도 정답) / S(두 번째 정답) / X(두 번 다 오답)
  - F와 S는 똑같이 '정답' → 우주선 전진. X는 방문으로는 인정하지만 전진 없음
  - 증서: 모든 스테이션 방문 = 완주 증서, 아니면 참여 증서. 등급은 정답 수(시뮬레이터와 같은 기준)
"""
import asyncio, csv, datetime as dt, io, json, logging, os, re, secrets, socket, sqlite3, threading, time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from pydantic import BaseModel

try:
    import serial, serial.tools.list_ports
except ImportError:          # pyserial 없이도 서버는 동작 (테스트용 /api/dev/tag 사용)
    serial = None
try:
    import qrcode, qrcode.image.svg
except ImportError:
    qrcode = None

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CFG_PATH = os.environ.get("SSL_CONFIG", os.path.join(ROOT, "config", "config.json"))
CFG = json.load(open(CFG_PATH, encoding="utf-8"))
STATIONS = CFG["stations"]
ST = {s["id"]: s for s in STATIONS}
N = len(STATIONS)
PAGES = os.path.join(BASE, "static", "pages")
log = logging.getLogger("launchpad")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

# ═════════ DB ═════════
DB_PATH = os.environ.get("SSL_DB") or os.path.join(ROOT, CFG["server"].get("db_path", "data/launchpad.db"))
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, name TEXT, shape TEXT, color TEXT, day TEXT,
  created_at REAL, finished_at REAL);
CREATE TABLE IF NOT EXISTS cards(uid TEXT PRIMARY KEY, profile_id TEXT, bound_at REAL);
CREATE TABLE IF NOT EXISTS card_log(id INTEGER PRIMARY KEY, uid TEXT, profile_id TEXT, bound_at REAL, released_at REAL);
CREATE TABLE IF NOT EXISTS answers(id INTEGER PRIMARY KEY, profile_id TEXT, uid TEXT, station TEXT, qid INTEGER,
  c1 INTEGER, c2 INTEGER, result TEXT, correct INTEGER, ms1 INTEGER, ms2 INTEGER, at REAL, offline INTEGER,
  UNIQUE(profile_id, station));
CREATE TABLE IF NOT EXISTS certificates(profile_id TEXT PRIMARY KEY, kind TEXT, rank TEXT, token TEXT UNIQUE,
  issued_at REAL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at REAL, source TEXT, type TEXT, payload TEXT);
""")
DBL = threading.Lock()


def q(sql, args=(), one=False):
    with DBL:
        cur = db.execute(sql, args)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def ev(source, type_, **payload):
    q("INSERT INTO events(at,source,type,payload) VALUES(?,?,?,?)", (time.time(), source, type_, json.dumps(payload, ensure_ascii=False)))
    log.info("%-8s %-18s %s", source, type_, json.dumps(payload, ensure_ascii=False)[:160])


def today():
    return dt.date.today().isoformat()


# ═════════ 상태 ═════════
class S:
    lang = CFG["server"].get("default_lang", "ko")
    entrance = {"waiting": False, "name": "", "rocket": None, "since": 0.0}
    exit_ready = True
    gates = {}          # port -> {gate, fw, ok, last}
    stations = {}       # id -> {last, ip, queue}
    loop = None
    exit_base = ""      # 퇴장 화면이 서버에 접속한 주소 (터널이면 https://….trycloudflare.com)


# ═════════ 카드·프로필 ═════════
def release_card(uid, why):
    row = q("SELECT profile_id FROM cards WHERE uid=?", (uid,), one=True)
    if row and row["profile_id"]:
        q("UPDATE cards SET profile_id=NULL WHERE uid=?", (uid,))
        q("UPDATE card_log SET released_at=? WHERE uid=? AND profile_id=? AND released_at IS NULL", (time.time(), uid, row["profile_id"]))
        ev("server", "card_release", uid=uid, profile=row["profile_id"], why=why)


def active_profile(uid):
    """카드에 연결된 오늘의 프로필. 어제 반납 안 된 카드는 여기서 자동으로 풀어요."""
    if not uid:
        return None
    row = q("SELECT p.* FROM cards c JOIN profiles p ON p.id=c.profile_id WHERE c.uid=?", (uid,), one=True)
    if not row:
        return None
    if row["day"] != today() or row["finished_at"]:
        release_card(uid, "stale")
        return None
    return row


def profile_for_uid_at(uid, ts):
    """오프라인으로 늦게 도착한 답: 그 시각에 카드를 갖고 있던 프로필"""
    if not ts:
        return active_profile(uid)
    row = q("""SELECT p.* FROM card_log l JOIN profiles p ON p.id=l.profile_id
               WHERE l.uid=? AND l.bound_at<=? AND (l.released_at IS NULL OR l.released_at>=?)
               ORDER BY l.bound_at DESC LIMIT 1""", (uid, ts + 5, ts - 5), one=True)
    return row


def stats(pid):
    rows = q("SELECT station, result, correct FROM answers WHERE profile_id=? ORDER BY at", (pid,))
    by = {r["station"]: r for r in rows}
    c = sum(r["correct"] for r in rows)
    streak = 0
    for r in reversed(rows):
        if r["correct"]:
            streak += 1
        else:
            break
    return by, len(rows), c, streak


def scaled(c):
    """정답 수를 시뮬레이터 화면의 0~5 단계로 바꿔요 (스테이션 수와 무관하게 모두 정답 = 5)"""
    if N <= 0:
        return 0
    return 5 if c >= N else min(4, c * 5 // N)


def rank_key(c, kind):
    if kind == "part":
        return "rankP"
    s = scaled(c)
    return "rank5" if s >= 5 else "rank3" if s >= 3 else "rank0"


def ex_names():
    return [[s["exhibit"]["ko"], s["exhibit"]["en"]] for s in STATIONS]


def exit_payload(p):
    by, v, c, _ = stats(p["id"])
    return {"id": p["id"], "name": p["name"], "rocket": {"shape": p["shape"], "color": p["color"]},
            "correct": c, "score": scaled(c),
            "visits": [{"name": s["exhibit"], "visited": s["id"] in by, "correct": bool(by.get(s["id"]) and by[s["id"]]["correct"])} for s in STATIONS]}


def orbit_of(c):
    return 5 if c >= N else scaled(c)


# ═════════ 웹소켓 허브 ═════════
SCREENS = ("register", "exit", "board", "admin")
hub = {k: set() for k in SCREENS}


async def send(screen, msg):
    dead = []
    for ws in list(hub[screen]):
        try:
            await ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:
            dead.append(ws)
    for ws in dead:
        hub[screen].discard(ws)


async def broadcast(msg, screens=SCREENS):
    for s in screens:
        await send(s, msg)


async def admin_push():
    await send("admin", {"type": "status", "status": status_dict()})


# ═════════ 입구·퇴장 상태 머신 ═════════
def entrance_waiting():
    e = S.entrance
    if e["waiting"] and time.time() - e["since"] > CFG["gate"].get("entrance_wait_s", 120):
        e["waiting"] = False
        ev("entrance", "wait_expired")
    return e["waiting"]


async def gate_tag(uid, gate_id, source="gate"):
    uid = re.sub(r"[^0-9A-F]", "", str(uid).upper())[:20]
    if not uid:
        return {"route": "invalid"}
    p = active_profile(uid)
    ev(source, "tag", uid=uid, gate=gate_id, bound=bool(p))
    if gate_id == 1:
        route = "entrance"
    elif gate_id == 2:
        route = "exit"
    else:   # 리더 1대 겸용: 입구가 카드를 기다리면 입구, 아니면 사용 중 카드는 퇴장
        route = "entrance" if entrance_waiting() else ("exit" if p else "none")
    if route == "entrance":
        await entrance_tap(uid, p)
    elif route == "exit":
        await exit_tap(uid, p)
    else:
        ev("server", "tag_ignored", uid=uid, why="free card, no one registering")
    await admin_push()
    return {"route": route}


async def entrance_tap(uid, p):
    if not entrance_waiting():
        ev("entrance", "tag_ignored", uid=uid, why="not waiting")
        return
    if not hub["register"]:
        ev("entrance", "no_screen", uid=uid)
        return
    await send("register", {"type": "card_tap", "reader": "kiosk", "uid": uid, "used": bool(p), "usedBy": p["name"] if p else ""})
    if not p:
        S.entrance["waiting"] = False      # 화면이 join을 보내요


async def exit_tap(uid, p):
    if not hub["exit"]:
        ev("exit", "no_screen", uid=uid)
        return
    if not S.exit_ready:
        ev("exit", "busy", uid=uid)
        return
    S.exit_ready = False
    await send("exit", {"type": "card_tap", "reader": "exit", "uid": uid, "profile": exit_payload(p) if p else None})


async def on_register(m):
    t = m.get("type")
    if t == "kiosk_wait":
        on = bool(m.get("on"))
        S.entrance.update(waiting=on, name=str(m.get("name", ""))[:14], rocket=m.get("rocket"), since=time.time())
        ev("entrance", "wait_on" if on else "wait_off", name=S.entrance["name"])
    elif t == "join":
        uid = m.get("card")
        name = str(m.get("name", ""))[:14] or "탐험가"
        rk = m.get("rocket") or {}
        pid = str(m.get("profile") or ("P-" + secrets.token_hex(3).upper()))[:20]
        if uid:
            uid = re.sub(r"[^0-9A-F]", "", str(uid).upper())[:20]
            if active_profile(uid):
                ev("entrance", "join_rejected", uid=uid, why="card in use")
                await send("register", {"type": "card_tap", "reader": "kiosk", "uid": uid, "used": True, "usedBy": active_profile(uid)["name"]})
                return
            release_card(uid, "rebind")
        now = time.time()
        q("INSERT OR REPLACE INTO profiles(id,name,shape,color,day,created_at,finished_at) VALUES(?,?,?,?,?,?,NULL)",
          (pid, name, str(rk.get("shape", "classic"))[:10], str(rk.get("color", "sky"))[:10], today(), now))
        if uid:
            q("INSERT INTO cards(uid,profile_id,bound_at) VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET profile_id=excluded.profile_id, bound_at=excluded.bound_at", (uid, pid, now))
            q("INSERT INTO card_log(uid,profile_id,bound_at) VALUES(?,?,?)", (uid, pid, now))
        S.entrance["waiting"] = False
        ev("entrance", "join", profile=pid, uid=uid, name=name)
        await send("board", {"type": "join", "profile": pid, "card": uid, "name": name,
                             "rocket": {"shape": rk.get("shape", "classic"), "color": rk.get("color", "sky")}, "time": dt.datetime.now().isoformat()})
    await admin_push()


async def on_exit(m):
    t = m.get("type")
    pid = m.get("profile")
    if t == "exit_ready":
        S.exit_ready = bool(m.get("on"))
    elif t == "cert_issued" and pid:
        p = q("SELECT * FROM profiles WHERE id=?", (pid,), one=True)
        if not p:
            return
        _, v, c, _ = stats(pid)
        kind = "full" if v >= N else "part"            # 서버 기준으로 다시 판단
        if m.get("kind") == "part":
            kind = "part"
        rk = rank_key(c, kind)
        old = q("SELECT token FROM certificates WHERE profile_id=?", (pid,), one=True)
        tok = old["token"] if old else secrets.token_urlsafe(9)
        q("INSERT OR REPLACE INTO certificates(profile_id,kind,rank,token,issued_at) VALUES(?,?,?,?,?)", (pid, kind, rk, tok, time.time()))
        ev("exit", "cert", profile=pid, kind=kind, rank=rk, visits=v, correct=c)
    elif t == "cert_print" and pid:
        ev("exit", "print", profile=pid)
    elif t == "cert_qr" and pid:
        row = q("SELECT token FROM certificates WHERE profile_id=?", (pid,), one=True)
        if not row:
            return
        url = (CFG["server"].get("public_url") or S.exit_base or public_base()).rstrip("/") + "/r/" + row["token"]
        await send("exit", {"type": "recap_qr", "profile": pid, "url": url, "svg": qr_svg(url)})
        ev("exit", "qr", profile=pid)
    elif t == "card_return":
        uid = m.get("uid")
        if pid:
            q("UPDATE profiles SET finished_at=? WHERE id=? AND finished_at IS NULL", (time.time(), pid))
        if uid:
            release_card(re.sub(r"[^0-9A-F]", "", str(uid).upper()), "returned")
        ev("exit", "card_return", uid=uid, profile=pid)
    await admin_push()


async def on_board(m):
    if m.get("type") == "board_ready":
        await send("board", {"type": "config", "exhibits": ex_names()})
        await send("board", {"type": "lang", "lang": S.lang})
        rockets = []
        for p in q("SELECT * FROM profiles WHERE day=? ORDER BY created_at", (today(),)):
            _, v, c, _ = stats(p["id"])
            rockets.append({"profile": p["id"], "name": p["name"], "shape": p["shape"], "color": p["color"],
                            "orbit": orbit_of(c), "deco": scaled(c)})
        await send("board", {"type": "sync", "rockets": rockets})


# ═════════ 스테이션 판정 ═════════
def judge(st, c1, c2):
    a = st["ans"]
    if c1 == a:
        return "F"
    if c2 == a:
        return "S"
    return "X"


async def record_answer(b):
    st = ST.get(b.get("station"))
    if not st:
        raise HTTPException(404, "unknown station")
    uid = re.sub(r"[^0-9A-F]", "", str(b.get("uid", "")).upper())[:20]
    res = str(b.get("result", ""))[:1]
    ts = float(b.get("ts") or 0)
    if res == "T":
        ev(st["id"], "timeout", uid=uid)
        return {"ok": True}
    p = profile_for_uid_at(uid, ts)
    if not p:
        ev(st["id"], "answer_unknown_card", uid=uid, offline=bool(b.get("offline")))
        return {"ok": False, "reason": "unreg"}
    c1, c2 = int(b.get("c1", -1)), int(b.get("c2", -1))
    result = judge(st, c1, c2)
    if res and res != result:
        ev(st["id"], "result_mismatch", reported=res, server=result)
    correct = 1 if result in ("F", "S") else 0
    at = ts if ts and abs(time.time() - ts) < 86400 else time.time()
    try:
        q("""INSERT INTO answers(profile_id,uid,station,qid,c1,c2,result,correct,ms1,ms2,at,offline)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
          (p["id"], uid, st["id"], st["qid"], c1, c2, result, correct, int(b.get("ms1", 0)), int(b.get("ms2", 0)), at, int(bool(b.get("offline")))))
    except sqlite3.IntegrityError:
        ev(st["id"], "answer_dup", profile=p["id"])
        return {"ok": False, "reason": "dup"}
    by, v, c, streak = stats(p["id"])
    ev(st["id"], "answer", profile=p["id"], result=result, visits=v, correct=c)
    if time.time() - at < 120:                   # 오래된(오프라인) 답은 빅스크린 연출 생략
        await send("board", {
            "type": "answer", "profile": p["id"], "name": p["name"], "station": st["id"],
            "exhibit": st["exhibit"].get(S.lang, st["exhibit"]["ko"]), "theme": st.get("theme", ""),
            "correct": bool(correct), "result": result, "visits": v, "correctCount": scaled(c),
            "orbitTo": min(4, scaled(c)), "arrive": bool(correct) and c >= N, "streak": streak,
            "visitsDetail": [{"correct": bool(by.get(s["id"]) and by[s["id"]]["correct"])} for s in STATIONS]})
    await admin_push()
    return {"ok": True, "result": result, "correct": bool(correct), "visits": v, "correctCount": c}


# ═════════ 시리얼(입구·퇴장 Uno) ═════════
KNOWN_VID = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4, 0x1B4F}


class GateReader(threading.Thread):
    """입구·퇴장 Uno 하나를 담당. 자동 검색 모드에서는 열어 보고 6초 안에 HELLO,GATE 가
    오지 않으면(ESP32 등 다른 장치) 포트를 바로 놓아주고, 뽑았다 다시 꽂기 전까지 다시 열지 않아요."""
    def __init__(self, port, verify):
        super().__init__(daemon=True)
        self.port, self.alive, self.verify = port, True, verify
        self.ignored = False

    def run(self):
        info = S.gates.setdefault(self.port, {"gate": None, "fw": "", "ok": False, "last": 0, "rfid": ""})
        while self.alive:
            try:
                with serial.Serial(self.port, CFG["gate"].get("baud", 115200), timeout=1) as sp:
                    time.sleep(2.0)                   # Uno 리셋 대기
                    sp.write(b"HELLO\n")
                    if self.verify:                   # 정말 게이트 리더인지 확인
                        t0 = time.time()
                        while time.time() - t0 < 6 and info["gate"] is None:
                            line = sp.readline().decode("ascii", "ignore").strip()
                            if line:
                                info["last"] = time.time()
                                self.handle(line, info)
                        if info["gate"] is None:
                            self.ignored = True; self.alive = False
                            S.gates.pop(self.port, None)
                            ev("gate", "port_ignored", port=self.port, why="no HELLO,GATE (ESP32 or other device)")
                            self.push_status()
                            return
                    info["ok"] = True
                    ev("gate", "connected", port=self.port)
                    last_ping = time.time()
                    while self.alive:
                        line = sp.readline().decode("ascii", "ignore").strip()
                        if line:
                            info["last"] = time.time()
                            self.handle(line, info)
                        if time.time() - last_ping > 10:
                            sp.write(b"PING\n"); last_ping = time.time()
                        if info["last"] and time.time() - info["last"] > 35:
                            raise IOError("no response")
            except Exception as e:
                if self.ignored:
                    return
                if info["ok"]:
                    ev("gate", "disconnected", port=self.port, err=str(e)[:80])
                info["ok"] = False
                self.push_status()
                time.sleep(3)

    def handle(self, line, info):
        parts = line.split(",")
        if parts[0] == "HELLO" and len(parts) >= 3:
            info["gate"] = int(parts[2]) if parts[2].isdigit() else 0
            info["fw"] = parts[3] if len(parts) > 3 else ""
            ev("gate", "hello", port=self.port, gate=info["gate"], fw=info["fw"])
            self.push_status()
        elif parts[0] == "TAG" and len(parts) >= 2:
            gate = info["gate"] if info["gate"] is not None else 0
            if CFG["gate"].get("mode") == "shared":
                gate = 0
            asyncio.run_coroutine_threadsafe(gate_tag(parts[1], gate), S.loop)
        elif parts[0] == "LOG":
            if len(parts) >= 4 and parts[1] == "RC522":
                info["rfid"] = "%s@%s" % (parts[2], parts[3])
            elif parts[1:2] == ["RC522_FAIL"]:
                info["rfid"] = "FAIL"
            ev("gate", "log", port=self.port, msg=line)
            self.push_status()

    def push_status(self):
        if S.loop:
            asyncio.run_coroutine_threadsafe(admin_push(), S.loop)


def serial_manager():
    if serial is None:
        log.warning("pyserial 이 없어 리더를 열지 않아요 (pip install pyserial)")
        return
    readers = {}
    fixed = CFG["gate"].get("ports") or []
    while True:
        try:
            ports = fixed or [p.device for p in serial.tools.list_ports.comports() if p.vid in KNOWN_VID]
            for p in list(readers):                 # 뽑힌 포트는 잊어서, 다시 꽂으면 새로 확인
                if p not in ports:
                    readers[p].alive = False; del readers[p]; S.gates.pop(p, None)
            for p in ports:
                if p not in readers:
                    readers[p] = GateReader(p, verify=not fixed); readers[p].start()
                    log.info("리더 포트 확인: %s", p)
        except Exception as e:
            log.warning("포트 검색 실패: %s", e)
        time.sleep(5)


# ═════════ 도우미 ═════════
def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close(); return ip
    except Exception:
        return "127.0.0.1"


def public_base():
    u = CFG["server"].get("public_url")
    return u.rstrip("/") if u else "http://%s:%d" % (lan_ip(), CFG["server"].get("port", 8000))


def qr_svg(url):
    if not qrcode:
        return '<p style="padding:20px;word-break:break-all">%s</p>' % url
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    s = img.to_string(encoding="unicode")
    s = re.sub(r"<\?xml[^>]*\?>", "", s)
    s = re.sub(r'width="[^"]*" height="[^"]*"', 'width="200" height="200"', s, count=1)
    return s


def status_dict():
    t = today()
    return {
        "lang": S.lang, "mode": CFG["gate"].get("mode"), "stations_n": N,
        "entrance": {"waiting": S.entrance["waiting"], "name": S.entrance["name"]},
        "exit_ready": S.exit_ready,
        "gates": [{"port": k, **v} for k, v in S.gates.items()],
        "stations": [{"id": s["id"], **S.stations.get(s["id"], {})} for s in STATIONS],
        "screens": {k: len(v) for k, v in hub.items()},
        "today": {
            "profiles": q("SELECT COUNT(*) n FROM profiles WHERE day=?", (t,), one=True)["n"],
            "active_cards": q("SELECT COUNT(*) n FROM cards WHERE profile_id IS NOT NULL", one=True)["n"],
            "answers": q("SELECT COUNT(*) n FROM answers a JOIN profiles p ON p.id=a.profile_id WHERE p.day=?", (t,), one=True)["n"],
            "certificates": q("SELECT COUNT(*) n FROM certificates c JOIN profiles p ON p.id=c.profile_id WHERE p.day=?", (t,), one=True)["n"],
        },
        "events": [dict(r) for r in q("SELECT at, source, type, payload FROM events ORDER BY id DESC LIMIT 15")],
    }


# ═════════ 앱 ═════════
@asynccontextmanager
async def lifespan(app):
    S.loop = asyncio.get_running_loop()
    if os.environ.get("SSL_NO_SERIAL") != "1":
        threading.Thread(target=serial_manager, daemon=True).start()
    log.info("서버 주소: %s  (스테이션 %d개, 리더 모드 %s)", public_base(), N, CFG["gate"].get("mode"))
    yield

app = FastAPI(title="SangSang Launchpad", lifespan=lifespan)


@app.websocket("/ws/{screen}")
async def ws_endpoint(ws: WebSocket, screen: str):
    if screen not in hub:
        await ws.close(); return
    await ws.accept()
    hub[screen].add(ws)
    if screen == "exit":
        # 보호자 QR 주소는 퇴장 화면이 연 주소를 따라가요.
        # 터널(https://….trycloudflare.com)로 열었으면 QR도 그 주소 → 보호자 휴대폰이 핫스팟에 없어도 열림
        h = ws.headers
        host = h.get("x-forwarded-host") or h.get("host") or ""
        proto = (h.get("x-forwarded-proto") or "http").split(",")[0].strip()
        if host and not host.startswith(("localhost", "127.")):
            S.exit_base = "%s://%s" % (proto, host)
        else:
            S.exit_base = ""
    await ws.send_text(json.dumps({"type": "lang", "lang": S.lang}))
    if screen == "admin":
        await admin_push()
    try:
        while True:
            m = json.loads(await ws.receive_text())
            if not isinstance(m, dict):
                continue
            if screen == "register":
                await on_register(m)
            elif screen == "exit":
                await on_exit(m)
            elif screen == "board":
                await on_board(m)
    except (WebSocketDisconnect, RuntimeError, json.JSONDecodeError):
        pass
    finally:
        hub[screen].discard(ws)
        if screen == "register" and not hub["register"]:
            S.entrance["waiting"] = False
        await admin_push()


# ── 스테이션 API (ESP32) ──
class TagIn(BaseModel):
    station: str
    uid: str


@app.get("/api/station/hello")
async def station_hello(station: str, request: Request, queue: int = 0, rfid: str = ""):
    st = ST.get(station)
    if not st:
        raise HTTPException(404, "unknown station")
    S.stations[station] = {"last": time.time(), "ip": request.client.host if request.client else "", "queue": queue, "rfid": rfid[:24]}
    return {"lang": S.lang, "qid": st["qid"], "now": int(time.time())}


@app.post("/api/station/tag")
async def station_tag(b: TagIn, request: Request):
    st = ST.get(b.station)
    if not st:
        raise HTTPException(404, "unknown station")
    S.stations.setdefault(b.station, {})["last"] = time.time()
    uid = re.sub(r"[^0-9A-F]", "", b.uid.upper())[:20]
    p = active_profile(uid)
    if not p:
        status = "unreg"
    elif q("SELECT 1 FROM answers WHERE profile_id=? AND station=?", (p["id"], st["id"]), one=True):
        status = "already"
    else:
        status = "quiz"
    ev(st["id"], "tag", uid=uid, status=status, profile=p["id"] if p else None)
    await admin_push()
    return {"status": status, "qid": st["qid"], "lang": S.lang, "now": int(time.time())}


@app.post("/api/station/answer")
async def station_answer(request: Request):
    b = await request.json()
    return await record_answer(b)


# ── 관리·테스트 ──
@app.get("/api/admin/status")
async def admin_status():
    return status_dict()


@app.post("/api/admin/lang")
async def admin_lang(request: Request):
    b = await request.json()
    if b.get("lang") in ("ko", "en"):
        S.lang = b["lang"]
        await broadcast({"type": "lang", "lang": S.lang})
        ev("admin", "lang", lang=S.lang)
    return {"lang": S.lang}


@app.get("/api/admin/quiz/{station}")
async def admin_quiz(station: str):
    st = ST.get(station)
    if not st:
        raise HTTPException(404)
    return {"qid": st["qid"], "ans": st["ans"]}


@app.post("/api/dev/tag")
async def dev_tag(request: Request):
    """하드웨어 없이 테스트: {"uid": "04A1B2C3", "gate": 0|1|2}"""
    b = await request.json()
    return await gate_tag(b.get("uid", ""), int(b.get("gate", 0)), source="dev")


@app.get("/api/admin/export.csv")
async def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["day", "profile", "name", "station", "exhibit", "qid", "choice1", "choice2", "result", "correct", "ms1", "ms2", "time", "offline"])
    for r in q("""SELECT p.day, a.*, p.name FROM answers a JOIN profiles p ON p.id=a.profile_id ORDER BY a.at"""):
        st = ST.get(r["station"], {"exhibit": {"ko": ""}})
        w.writerow([r["day"], r["profile_id"], r["name"], r["station"], st["exhibit"]["ko"], r["qid"],
                    r["c1"] + 1 if r["c1"] >= 0 else "", r["c2"] + 1 if r["c2"] >= 0 else "", r["result"], r["correct"],
                    r["ms1"], r["ms2"], dt.datetime.fromtimestamp(r["at"]).isoformat(timespec="seconds"), r["offline"]])
    return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=launchpad_answers.csv"})


# ── 화면 ──
def read_static(name):
    return open(os.path.join(BASE, "static", name), encoding="utf-8").read()


@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)


@app.get("/", response_class=HTMLResponse)
async def index():
    return read_static("index.html")


@app.get("/admin", response_class=HTMLResponse)
async def admin_page():
    return read_static("admin.html")


@app.get("/screen/{name}", response_class=HTMLResponse)
async def screen(name: str):
    if name not in ("register", "exit", "board"):
        raise HTTPException(404)
    return read_static("host.html").replace("__SCREEN__", name)


@app.get("/pages/{name}.html", response_class=HTMLResponse)
async def page(name: str):
    if name not in ("register", "exit", "board"):
        raise HTTPException(404)
    html = open(os.path.join(PAGES, name + ".html"), encoding="utf-8").read().replace("__N__", str(N))
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


_RK = None


def rk_script():
    global _RK
    if _RK is None:
        s = open(os.path.join(PAGES, "exit.html"), encoding="utf-8").read()
        i = s.index("var RK = (function")
        j = s.index("})();", i) + 5
        _RK = s[i:j]
    return _RK


T = {
    "ko": {"title": "상상별 탐험 증서", "museum": "서울상상나라", "rank5": "상상별 마스터 탐험가", "rank3": "반짝반짝 탐험가",
           "rank0": "용감한 탐험가", "rankP": "씩씩한 꼬마 탐험가",
           "full": "위 탐험가는 서울상상나라 상설전 %d곳을 모두 탐험하고 상상별에 깃발을 꽂았기에 이 증서를 드립니다.",
           "part": "위 탐험가는 오늘 서울상상나라 상설전 %d곳을 용감하게 탐험했기에 이 증서를 드립니다. 다음엔 상상별까지 함께 가요!",
           "recap": "오늘의 탐험 리캡", "q": "퀴즈", "mine": "고른 답", "ans": "정답", "first": "한 번에 맞혔어요", "second": "두 번째에 맞혔어요",
           "fail": "이번엔 아쉬웠어요", "notyet": "아직 탐험하지 않았어요", "why": "알아 두기", "talk": "집에 가는 길에 이렇게 물어봐 주세요",
           "talkq": "오늘 퀴즈 중에 가장 기억에 남는 건 뭐였어?", "none": "증서를 찾을 수 없어요"},
    "en": {"title": "Sangsang Star Explorer Certificate", "museum": "Seoul Children's Museum", "rank5": "Star Master Explorer",
           "rank3": "Sparkling Explorer", "rank0": "Brave Explorer", "rankP": "Little Explorer",
           "full": "This certifies that the explorer above visited all %d exhibits at Seoul Children's Museum and planted a flag on the Sangsang Star.",
           "part": "This certifies that the explorer above bravely explored %d exhibits at Seoul Children's Museum today. Next time, let's reach the star together!",
           "recap": "Today's exploration recap", "q": "Quiz", "mine": "Chose", "ans": "Answer", "first": "Right on the first try",
           "second": "Right on the second try", "fail": "Not this time", "notyet": "Not explored yet", "why": "Did you know?",
           "talk": "On the way home, try asking", "talkq": "Which quiz do you remember most from today?", "none": "Certificate not found"},
}


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


@app.get("/print/{pid}", response_class=HTMLResponse)
async def print_cert(pid: str, lang: str = ""):
    p = q("SELECT * FROM profiles WHERE id=?", (pid,), one=True)
    c = q("SELECT * FROM certificates WHERE profile_id=?", (pid,), one=True)
    if not p:
        raise HTTPException(404)
    L = lang if lang in T else S.lang
    t = T[L]
    _, v, cc, _ = stats(pid)
    kind = c["kind"] if c else ("full" if v >= N else "part")
    rk = c["rank"] if c else rank_key(cc, kind)
    body = (t["full"] % N) if kind == "full" else (t["part"] % v)
    date = dt.date.fromisoformat(p["day"]).strftime("%Y. %m. %d.")
    return f"""<!DOCTYPE html><html lang="{L}"><head><meta charset="utf-8"><title>{esc(t['title'])}</title>
<style>@page{{size:A4 landscape;margin:0}}*{{box-sizing:border-box}}body{{margin:0;font-family:'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif;color:#2a2418}}
.c{{width:297mm;height:210mm;padding:14mm;background:#fbf6ea}}.in{{height:100%;border:3mm double #c79a3b;border-radius:6mm;padding:12mm 16mm;display:grid;grid-template-columns:1fr 60mm;gap:10mm;align-items:center}}
h1{{font-size:30pt;margin:0 0 4mm}}.rank{{display:inline-block;background:#d98e2b;color:#fff;border-radius:99px;padding:2mm 7mm;font-size:16pt;font-weight:700}}
.nm{{font-size:40pt;font-weight:800;margin:8mm 0 4mm}}p{{font-size:15pt;line-height:1.6;margin:0 0 8mm}}.ft{{font-size:12pt;color:#6d6450}}svg{{width:100%;height:auto}}</style></head>
<body onload="setTimeout(function(){{window.print()}},400)"><div class="c"><div class="in"><div>
<h1>{esc(t['title'])}</h1><span class="rank">{esc(t[rk])}</span><div class="nm">{esc(p['name'])}</div><p>{esc(body)}</p>
<div class="ft">{date} · {esc(t['museum'])}</div></div><div id="rk"></div></div></div>
<script>{rk_script()}
document.getElementById('rk').innerHTML = RK.svg({json.dumps(p['shape'])}, {json.dumps(p['color'])}, {{ deco: {scaled(cc)} }});</script></body></html>"""


@app.get("/r/{token}", response_class=HTMLResponse)
async def recap(token: str, lang: str = ""):
    c = q("SELECT * FROM certificates WHERE token=?", (token,), one=True)
    L = lang if lang in T else S.lang
    t = T[L]
    if not c:
        return HTMLResponse("<meta charset=utf-8><p style='font:18px sans-serif;padding:40px'>%s</p>" % t["none"], status_code=404)
    p = q("SELECT * FROM profiles WHERE id=?", (c["profile_id"],), one=True)
    by, v, cc, _ = stats(p["id"])
    items = []
    for s in STATIONS:
        a = by.get(s["id"])
        if not a:
            items.append(f"<li class='no'><b>{esc(s['exhibit'][L])}</b><span>{t['notyet']}</span></li>"); continue
        r = q("SELECT c1,c2,result FROM answers WHERE profile_id=? AND station=?", (p["id"], s["id"]), one=True)
        tag = {"F": t["first"], "S": t["second"], "X": t["fail"]}[r["result"]]
        opts = s["opts"][L]
        mine = " → ".join(opts[i] for i in (r["c1"], r["c2"]) if 0 <= i < len(opts))
        items.append(f"""<li class='{"ok" if a["correct"] else "x"}'><b>{esc(s['exhibit'][L])}</b><span class='tag'>{tag}</span>
<div class='qq'>{t['q']}: {esc(s['q'][L])}</div><div>{t['mine']}: {esc(mine)}</div><div>{t['ans']}: <b>{esc(opts[s['ans']])}</b></div>
<div class='why'>{t['why']}: {esc(s['explain'][L])}</div></li>""")
    other = "en" if L == "ko" else "ko"
    return f"""<!DOCTYPE html><html lang="{L}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(p['name'])} · {esc(t['recap'])}</title>
<style>body{{margin:0;background:#0b1440;color:#f3eee2;font:16px/1.55 system-ui,'Apple SD Gothic Neo','Malgun Gothic',sans-serif}}
main{{max-width:560px;margin:0 auto;padding:24px 18px 48px}}.hd{{display:grid;grid-template-columns:110px 1fr;gap:16px;align-items:center}}
h1{{font-size:28px;margin:0}}.rank{{display:inline-block;margin-top:6px;background:#e3c07a;color:#1a1406;border-radius:99px;padding:3px 12px;font-weight:700;font-size:14px}}
ul{{list-style:none;padding:0;margin:24px 0}}li{{background:#ffffff10;border:1px solid #ffffff22;border-radius:14px;padding:14px;margin:0 0 12px}}
li.ok{{border-color:#7fd1a5}}li.x{{border-color:#ff8f80}}li b{{font-size:17px}}.tag{{float:right;font-size:13px;color:#a3abc9}}
.qq{{margin:6px 0;color:#cfd6f5}}.why{{margin-top:8px;color:#ffe3a6}}li.no span{{display:block;color:#a3abc9}}.talk{{background:#e3c07a22;border-radius:14px;padding:14px}}
a{{color:#8fb7ff}}</style></head><body><main>
<div class="hd"><div id="rk"></div><div><div style="color:#a3abc9;font-size:14px">{esc(t['recap'])} · {p['day']}</div><h1>{esc(p['name'])}</h1>
<span class="rank">{esc(t[c['rank']])}</span></div></div><ul>{''.join(items)}</ul>
<div class="talk"><b>{t['talk']}</b><br>“{t['talkq']}”</div>
<p style="text-align:right;font-size:14px"><a href="?lang={other}">{'English' if other == 'en' else '한국어'}</a></p></main>
<script>{rk_script()}
document.getElementById('rk').innerHTML = RK.svg({json.dumps(p['shape'])}, {json.dumps(p['color'])}, {{ deco: {scaled(cc)}, flame: false }});</script></body></html>"""


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=CFG["server"].get("host", "0.0.0.0"), port=CFG["server"].get("port", 8000))
