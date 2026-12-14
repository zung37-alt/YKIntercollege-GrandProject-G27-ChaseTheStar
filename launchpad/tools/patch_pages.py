#!/usr/bin/env python3
"""
시뮬레이터 화면(register / exit / board .html)을 실제 서버용으로 고치는 스크립트.

시뮬레이터 아티팩트에서 화면을 다시 내려받았다면:
  python tools/patch_pages.py <시뮬레이터 html 폴더>
결과는 server/static/pages/ 에 저장돼요.

바꾸는 내용
  board : 데모 로켓 제거(live=1), 오답이면 로켓이 전진하지 않음, 서버가 준 궤도(orbitTo)/도착(arrive) 사용,
          접속 시 오늘 로켓 동기화(sync), 전시 이름(config) 수신, "5곳" 문구를 스테이션 수(__N__)로
  exit  : 완주 기준 = 스테이션 수, 등급은 score(0~5)·증서 문구는 실제 정답 수, 진짜 QR(서버가 생성), 진짜 출력(/print), "5곳" 문구 교체
  register : 변경 없음 (그대로 복사)
"""
import os, sys, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "server", "static", "pages")


def rep(s, old, new, count=1, name=""):
    n = s.count(old)
    if n != count:
        sys.exit("패치 실패 [%s]: %r 가 %d번 나와요 (예상 %d번). 화면 코드가 바뀌었는지 확인하세요." % (name, old[:60], n, count))
    return s.replace(old, new)


def patch_board(s):
    R = lambda o, n, c=1: rep(s, o, n, c, "board")
    s = R("  var EXN = [", "  var LIVE = /[?&]live=1/.test(location.search);\n  var EXN = [")
    s = R("  ROSTER.forEach(function (r) { var o = makeRocket(r);",
          "  if (LIVE) ROSTER = [];\n  ROSTER.forEach(function (r) { var o = makeRocket(r);")
    s = R("arrivedBase = 19,", "arrivedBase = LIVE ? 0 : 19,")
    s = R("  [['ok', 6, 3, { exhibit: EXN[3] }]", "  if (!LIVE) [['ok', 6, 3, { exhibit: EXN[3] }]")
    # 오답이면 전진하지 않음 / 서버가 준 궤도 사용
    s = R("var k0 = o.orbit, k1 = Math.min(4, k0 + 1), ok = !!data.correct;",
          "var ok = !!data.correct, k0 = o.orbit, k1 = data.orbitTo !== undefined ? Math.max(k0, Math.min(4, data.orbitTo)) : (ok ? Math.min(4, k0 + 1) : k0);")
    s = R("'<span>' + (k0 === 0 ? tx('orbit0') : tx('orbitN', { a: k0, b: k1 })) + '</span></div>'",
          "(k1 === k0 ? '' : '<span>' + (k0 === 0 ? tx('orbit0', { b: k1 }) : tx('orbitN', { a: k0, b: k1 })) + '</span>') + '</div>'")
    s = R("orbit0: '출발선 → 1칸'", "orbit0: '출발선 → {b}칸'")
    s = R("orbit0: 'Start → step 1'", "orbit0: 'Start → step {b}'")
    s = R("noS: '정답이 아니어도 탐험했으니 한 칸 앞으로!'", "noS: '이번엔 아쉬웠지만, 다음 전시에서 힘내자!'")
    s = R("noS: 'Not quite, but you explored it, so one step closer!'", "noS: 'Not this time. Next exhibit, you can do it!'")
    s = R("if ((d.visits >= 5 || o.orbit >= 4) && o.orbit < 5) startArrive(o, d);\n    else if (o.orbit < 4) startAnswer(o, d);",
          "if ((d.arrive !== undefined ? d.arrive : (d.visits >= 5 || o.orbit >= 4)) && o.orbit < 5) startArrive(o, d);\n    else if (o.orbit < 5) startAnswer(o, d);")
    # 서버 → 보드: config(전시 이름), sync(오늘 로켓)
    s = R("    else if (d.type === 'lang') setLang(d.lang);\n    else if (d.type === 'notice'",
          """    else if (d.type === 'lang') setLang(d.lang);
    else if (d.type === 'config' && Array.isArray(d.exhibits) && d.exhibits.length) { EXN = d.exhibits; }
    else if (d.type === 'sync' && Array.isArray(d.rockets)) {
      d.rockets.forEach(function (r) {
        if (rockets.some(function (x) { return x.profile === r.profile; })) return;
        var o = makeRocket([String(r.name).slice(0, 14), r.shape || 'classic', r.color || 'sky', Math.min(5, r.orbit || 0), Math.min(5, r.deco || 0), 0]);
        o.profile = r.profile; o.home = pickSpot(o, o.orbit, 0); o.placed = true; placeRocket(o, tNow);
        if (o.orbit === 5) addPennant(o, false);
      });
      updArrived(); showFeed();
    }
    else if (d.type === 'remove' && d.profile) {
      rockets.filter(function (x) { return x.profile === d.profile; }).forEach(function (o) { if (ev && ev.o === o) return; o.el.remove(); rockets.splice(rockets.indexOf(o), 1); });
    }
    else if (d.type === 'notice'""")
    # 문구
    s = R("상설전 5곳'", "상설전 __N__곳'")
    s = R("· 5 exhibits at Seoul", "· __N__ exhibits at Seoul")
    s = R("'5곳을 모두 탐험했다면", "'__N__곳을 모두 탐험했다면")
    s = R("'Explored all 5?", "'Explored all __N__?")
    s = R("zone: '{n}곳'", "zone: '단계'")
    s = R("zone: '{n} done'", "zone: 'stage'")
    s = R("d1: '1개', d3: '3개', d5: '5개'", "d1: '조금', d3: '절반 넘게', d5: '모두 정답'")
    s = R("d1: '1', d3: '3', d5: '5'", "d1: 'Some', d3: 'Over half', d5: 'All right'")
    return s


def patch_exit(s):
    R = lambda o, n, c=1: rep(s, o, n, c, "exit")
    s = R("full = n >= 5;", "full = n >= p.visits.length;")
    # 등급·로켓 장식은 0~5 단계 점수(score), 증서의 '퀴즈 정답 c / v' 는 실제 정답 수(correct)
    s = R("return p.correct >= 5 ? t('rank5') : p.correct >= 3 ? t('rank3')",
          "const sc = p.score !== undefined ? p.score : p.correct; return sc >= 5 ? t('rank5') : sc >= 3 ? t('rank3')")
    s = R("Math.min(5, p.correct)", "Math.min(5, p.score !== undefined ? p.score : p.correct)", 2)
    s = R("n: 5 - n }", "n: p.visits.length - n }")
    s = R("openCert(visitedN(d.profile) >= 5 ? 'full' : 'part')", "openCert(visitedN(d.profile) >= d.profile.visits.length ? 'full' : 'part')")
    s = R("fullQ: '<em>{name}</em>, 5곳 모두 탐험 완료!'", "fullQ: '<em>{name}</em>, __N__곳 모두 탐험 완료!'")
    s = R("fullQ: '<em>{name}</em> explored all 5!'", "fullQ: '<em>{name}</em> explored all __N__!'")
    s = R("상설전 5곳을 모두", "상설전 __N__곳을 모두")
    s = R("visited all 5 exhibits", "visited all __N__ exhibits")
    s = R("printed: '증서가 나왔어요! (시뮬레이션)'", "printed: '증서가 나왔어요!'")
    s = R("printed: 'Your certificate is ready! (simulation)'", "printed: 'Your certificate is ready!'")
    s = R("qrNote: '예시 QR이에요. 실제 서비스에서는 아이의 탐험 리캡 페이지로 연결돼요.'",
          "qrNote: '보호자 휴대폰 카메라로 찍으면 오늘의 탐험 리캡이 열려요.'")
    i = s.index("qrNote: 'Sample QR.")
    j = s.index("',", i)
    s = s[:i] + "qrNote: 'Scan with a parent\\'s phone camera to open today\\'s recap.'" + s[j + 1:]
    # 진짜 출력: 버튼을 누르는 순간 인쇄용 창을 열어요(팝업 차단 방지)
    s = R("""  async function doPrint() {
    const c = $('#cert'); if (c.classList.contains('printing')) return;""",
          """  async function doPrint() {
    const c = $('#cert'); if (c.classList.contains('printing')) return;
    try { window.open('/print/' + encodeURIComponent(cur.profile.id), 'ssl_print', 'width=900,height=700'); } catch (e) {}""")
    # 진짜 QR: 서버가 recap_qr 로 SVG를 보내줘요
    i = s.index("  function showQr() {")
    j = s.index("  function returnCard() {")
    s = s[:i] + """  function showQr() {
    $('#qrBox').innerHTML = '<div style="width:200px;height:200px;display:grid;place-items:center;color:#888">…</div>';
    $('#qrModal').hidden = false; $('#sideMsg').textContent = t('qrDone');
    post({ type: 'cert_qr', profile: cur.profile.id });
  }
""" + s[j:]
    s = R("    if (d.type === 'card_tap' && d.reader === 'exit') onTap(d);",
          "    if (d.type === 'card_tap' && d.reader === 'exit') onTap(d);\n    if (d.type === 'recap_qr' && d.svg && cur && cur.profile && d.profile === cur.profile.id) $('#qrBox').innerHTML = d.svg;")
    return s


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "sim")
    os.makedirs(OUT, exist_ok=True)
    b = open(os.path.join(src, "board.html"), encoding="utf-8").read()
    x = open(os.path.join(src, "exit.html"), encoding="utf-8").read()
    open(os.path.join(OUT, "board.html"), "w", encoding="utf-8").write(patch_board(b))
    open(os.path.join(OUT, "exit.html"), "w", encoding="utf-8").write(patch_exit(x))
    shutil.copy(os.path.join(src, "register.html"), os.path.join(OUT, "register.html"))
    print("완료: %s" % OUT)


if __name__ == "__main__":
    main()
