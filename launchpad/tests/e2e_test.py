"""
서버 전체 흐름 테스트 (하드웨어 없이)
  python tests/e2e_test.py
가짜 화면(웹소켓)·가짜 리더(/api/dev/tag)·가짜 ESP32(HTTP)로 입장 → 퀴즈 → 퇴장 → 반납을 돌려요.
"""
import asyncio, json, os, subprocess, sys, tempfile, time
import httpx, websockets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8765
BASE = "http://127.0.0.1:%d" % PORT
WS = "ws://127.0.0.1:%d/ws/" % PORT
OK = 0


def check(cond, msg):
    global OK
    if not cond:
        raise AssertionError(msg)
    OK += 1
    print("  ✓", msg)


class Screen:
    def __init__(self, name):
        self.name, self.inbox = name, asyncio.Queue()

    async def open(self):
        self.ws = await websockets.connect(WS + self.name)
        asyncio.create_task(self._rx())
        return self

    async def _rx(self):
        async for m in self.ws:
            await self.inbox.put(json.loads(m))

    async def send(self, m):
        await self.ws.send(json.dumps(m))

    async def expect(self, type_, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            try:
                m = await asyncio.wait_for(self.inbox.get(), end - time.time())
            except asyncio.TimeoutError:
                break
            if m.get("type") == type_:
                return m
        raise AssertionError("%s: '%s' 메시지가 오지 않았어요" % (self.name, type_))

    async def nothing(self, type_, wait=0.6):
        await asyncio.sleep(wait)
        while not self.inbox.empty():
            m = self.inbox.get_nowait()
            if m.get("type") == type_:
                raise AssertionError("%s: '%s' 가 오면 안 돼요" % (self.name, type_))


async def main():
    c = httpx.AsyncClient(base_url=BASE, timeout=5)
    tag = lambda uid, gate=0: c.post("/api/dev/tag", json={"uid": uid, "gate": gate})
    st_tag = lambda st, uid: c.post("/api/station/tag", json={"station": st, "uid": uid})

    async def answer(st, uid, c1, c2, r, ts=0):
        return (await c.post("/api/station/answer", json={"station": st, "uid": uid, "qid": 1, "c1": c1, "c2": c2,
                                                         "result": r, "ms1": 3000, "ms2": 2000, "ts": ts})).json()

    reg, ex, board = [await Screen(n).open() for n in ("register", "exit", "board")]
    for s in (reg, ex, board):
        await s.expect("lang")

    print("\n[빅스크린 접속]")
    await board.send({"type": "board_ready"})
    cfg = await board.expect("config")
    check(len(cfg["exhibits"]) == 2, "전시 이름 2개 전달")
    await board.expect("sync")
    html = (await c.get("/pages/board.html")).text
    check("__N__" not in html and "상설전 2곳" in html, "빅스크린 문구가 스테이션 수(2곳)로 바뀜")

    print("\n[입구: 로켓 만들기 → 빈 카드 연결]")
    r = (await tag("AAAA0001")).json()
    check(r["route"] == "none", "아무도 등록 중이 아닐 때 빈 카드는 무시")
    await reg.send({"type": "kiosk_wait", "on": True, "name": "용감한 혜성", "rocket": {"shape": "classic", "color": "sky"}})
    await asyncio.sleep(0.1)
    r = (await tag("AAAA0001")).json()
    check(r["route"] == "entrance", "등록 대기 중이면 입구로 보냄")
    m = await reg.expect("card_tap")
    check(m["used"] is False and m["uid"] == "AAAA0001", "등록 화면에 빈 카드 전달")
    await reg.send({"type": "kiosk_wait", "on": False})
    await reg.send({"type": "join", "profile": "P-T1", "card": "AAAA0001", "name": "용감한 혜성", "rocket": {"shape": "classic", "color": "sky"}})
    j = await board.expect("join")
    check(j["profile"] == "P-T1", "빅스크린에 새 로켓 등장")

    print("\n[스테이션 퀴즈]")
    check((await st_tag("ST1", "FFFF9999")).json()["status"] == "unreg", "등록 안 된 카드 → unreg")
    check((await st_tag("ST1", "AAAA0001")).json()["status"] == "quiz", "ST1 첫 태그 → quiz")
    a = await answer("ST1", "AAAA0001", 0, -1, "F")
    check(a["ok"] and a["result"] == "F", "첫 시도 정답 기록")
    b = await board.expect("answer")
    check(b["correct"] and b["orbitTo"] == 2 and not b["arrive"], "정답 → 우주선 전진 (2개 중 1개 = 단계 2)")
    check((await st_tag("ST1", "AAAA0001")).json()["status"] == "already", "같은 스테이션 재태그 → already (재도전 불가)")
    check((await answer("ST1", "AAAA0001", 1, -1, "X"))["reason"] == "dup", "중복 답은 거절")
    check((await st_tag("ST2", "AAAA0001")).json()["status"] == "quiz", "ST2 → quiz")
    a = await answer("ST2", "AAAA0001", 0, 2, "X")
    check(a["result"] == "X" and not a["correct"], "두 번 다 오답 → X")
    b = await board.expect("answer")
    check(not b["correct"] and b["orbitTo"] == 2 and not b["arrive"], "오답 → 우주선 그대로")
    a = await answer("ST2", "AAAA0001", 0, 2, "F")
    check(a.get("reason") == "dup", "결과를 바꿔 보내도 중복으로 거절")

    print("\n[퇴장: 스탬프 → 증서 → QR → 반납]")
    r = (await tag("AAAA0001")).json()
    check(r["route"] == "exit", "사용 중 카드 + 입구 대기 없음 → 퇴장")
    m = await ex.expect("card_tap")
    p = m["profile"]
    check(p and all(v["visited"] for v in p["visits"]), "두 곳 모두 방문으로 인정 (실패 포함)")
    check(p["correct"] == 1 and p["score"] == 2, "정답 1개 → 증서엔 1, 등급 점수는 2 (용감한 탐험가)")
    r = (await tag("AAAA0001")).json()
    await ex.nothing("card_tap")
    check(True, "증서 진행 중엔 다른 태그를 퇴장 화면에 보내지 않음")
    await ex.send({"type": "cert_issued", "uid": "AAAA0001", "profile": "P-T1", "kind": "full", "rank": "x"})
    await ex.send({"type": "cert_qr", "profile": "P-T1"})
    qr = await ex.expect("recap_qr")
    check("<svg" in qr["svg"] and "/r/" in qr["url"], "진짜 QR(SVG)과 리캡 주소 생성")
    token = qr["url"].rsplit("/", 1)[1]
    rc = await c.get("/r/" + token)
    check(rc.status_code == 200 and "용감한 혜성" in rc.text and "두 번째" not in rc.text and "아쉬웠어요" in rc.text, "리캡 페이지: 이름·결과 표시")
    check("용감한 탐험가" in rc.text, "등급 = 용감한 탐험가 (서버 계산)")
    pr = await c.get("/print/P-T1")
    check(pr.status_code == 200 and "window.print" in pr.text and "2곳을 모두" in pr.text, "인쇄용 증서 페이지")
    await ex.send({"type": "card_return", "uid": "AAAA0001", "profile": "P-T1"})
    await ex.send({"type": "exit_ready", "on": True})
    await asyncio.sleep(0.2)
    check((await st_tag("ST1", "AAAA0001")).json()["status"] == "unreg", "반납한 카드는 다시 빈 카드")

    print("\n[두 번째 아이: 두 번째에 맞힘 + 한 번에 맞힘 → 도착]")
    await reg.send({"type": "kiosk_wait", "on": True, "name": "씩씩한 펭귄", "rocket": {"shape": "chubby", "color": "mint"}})
    await asyncio.sleep(0.1)
    await tag("AAAA0001")
    await reg.expect("card_tap")
    await reg.send({"type": "join", "profile": "P-T2", "card": "AAAA0001", "name": "씩씩한 펭귄", "rocket": {"shape": "chubby", "color": "mint"}})
    await board.expect("join")
    await st_tag("ST1", "AAAA0001")
    a = await answer("ST1", "AAAA0001", 2, 0, "S")
    check(a["result"] == "S" and a["correct"], "두 번째 정답 = 정답 (보상 같음)")
    b = await board.expect("answer")
    check(b["orbitTo"] == 2, "두 번째 정답도 똑같이 전진")
    await st_tag("ST2", "AAAA0001")
    await answer("ST2", "AAAA0001", 1, -1, "F")
    b = await board.expect("answer")
    check(b["arrive"] is True, "모두 정답 → 상상별 도착 연출")

    print("\n[리더 1대 겸용: 등록 중에 사용 중 카드가 오면]")
    await reg.send({"type": "kiosk_wait", "on": True, "name": "날쌘 우주곰", "rocket": {"shape": "sleek", "color": "pink"}})
    await asyncio.sleep(0.1)
    await tag("AAAA0001")
    m = await reg.expect("card_tap")
    check(m["used"] is True and m["usedBy"] == "씩씩한 펭귄", "등록 화면에 '이미 사용 중' 경고")
    await reg.send({"type": "kiosk_wait", "on": False})
    await asyncio.sleep(0.1)
    await tag("AAAA0001")
    m = await ex.expect("card_tap")
    check(m["profile"]["correct"] == 2 and m["profile"]["score"] == 5, "모두 정답 → 등급 점수 5 (마스터 탐험가)")
    await ex.send({"type": "cert_issued", "uid": "AAAA0001", "profile": "P-T2", "kind": "full"})
    await asyncio.sleep(0.2)
    st = (await c.get("/api/admin/status")).json()
    check(st["today"]["certificates"] == 2, "증서 2장 기록")

    print("\n[오프라인으로 늦게 도착한 답]")
    await reg.send({"type": "kiosk_wait", "on": True, "name": "꿈꾸는 달토끼", "rocket": {}})
    await asyncio.sleep(0.1)
    await tag("BBBB0002")
    await reg.expect("card_tap")
    await reg.send({"type": "join", "profile": "P-T3", "card": "BBBB0002", "name": "꿈꾸는 달토끼", "rocket": {}})
    await board.expect("join")
    t_play = time.time()
    await asyncio.sleep(0.3)
    await ex.send({"type": "exit_ready", "on": True})
    await ex.send({"type": "card_return", "uid": "BBBB0002", "profile": "P-T3"})
    await asyncio.sleep(0.2)
    a = await answer("ST1", "BBBB0002", 0, -1, "F", ts=t_play)
    check(a["ok"], "반납 뒤 도착한 답도 그때 카드 주인에게 기록")

    print("\n[데이터 내보내기]")
    csv = (await c.get("/api/admin/export.csv")).text
    check(csv.count("\n") == 6 and "P-T1" in csv and ",S," in csv, "CSV: 답 5건 + 헤더")

    await c.aclose()
    print("\n모든 검사 통과: %d개" % OK)


if __name__ == "__main__":
    db = os.path.join(tempfile.mkdtemp(), "test.db")
    env = dict(os.environ, SSL_NO_SERIAL="1", SSL_DB=db)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=ROOT, env=env)
    try:
        for _ in range(50):
            try:
                httpx.get(BASE + "/api/admin/status", timeout=0.5); break
            except Exception:
                time.sleep(0.2)
        asyncio.run(main())
    finally:
        srv.terminate()
