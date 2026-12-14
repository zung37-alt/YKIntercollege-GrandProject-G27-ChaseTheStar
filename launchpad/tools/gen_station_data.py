#!/usr/bin/env python3
"""
Uno(TFT) 스테이션용 퀴즈 데이터 + 한글 비트맵 폰트 생성기.

config/config.json 의 퀴즈 문장과 아래 UI_STRINGS 에 실제로 쓰인 글자만 골라
16px 비트맵으로 만들어 firmware/station_uno/quiz_data.h 로 저장해요.
퀴즈 문장을 바꾸면 이 스크립트를 다시 실행하고 Uno에 다시 업로드하세요.

사용법:
  pip install pillow
  python tools/gen_station_data.py                      # 기본 폰트 자동 탐색
  python tools/gen_station_data.py --only ST1           # 한 스테이션 퀴즈만 (용량 절약)
  python tools/gen_station_data.py --font C:/Windows/Fonts/malgunbd.ttf
  python tools/gen_station_data.py --preview out/       # 화면 미리보기 PNG도 생성
"""
import argparse, json, os, sys, glob
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_H = 16          # 글자 높이(px)
WIDE_W = 16          # 한글 한 글자 폭(px, 간격 포함)

# Uno 화면에 나오는 고정 문구 (ko, en). 순서 = 펌웨어의 S_ 상수 순서.
UI_STRINGS = [
    ("S_IDLE_T",    "카드를 대 주세요",            "Tap your card"),
    ("S_IDLE_H",    "아래 리더기에 카드를 톡!",      "Tap it on the reader below!"),
    ("S_READING",   "카드 읽는 중...",               "Reading card..."),
    ("S_UNREG_T",   "등록 안 된 카드예요",           "Card not registered"),
    ("S_UNREG_H",   "매표소에서 로켓을 먼저 만들어요!", "Make your rocket at the desk first!"),
    ("S_ALREADY_T", "여기는 이미 탐험했어요!",       "Already explored here!"),
    ("S_ALREADY_H", "다른 전시로 출발!",             "Off to the next exhibit!"),
    ("S_RETRY_T",   "한 번 더 해 볼까?",             "Try once more!"),
    ("S_RETRY_H",   "다른 답을 골라 봐요",           "Pick a different answer"),
    ("S_OK_T",      "정답!",                         "Correct!"),
    ("S_OK_H",      "로켓이 앞으로 나아가요!",        "Your rocket moves ahead!"),
    ("S_LOOK",      "큰 화면을 봐요!",               "Look at the big screen!"),
    ("S_NO_T",      "아쉬워요!",                     "Nice try!"),
    ("S_ANSWER_IS", "정답은",                        "Answer:"),
    ("S_TIMEOUT",   "시간이 다 됐어요",               "Time is up"),
    ("S_OFFLINE",   "연결 확인 중",                   "Checking network"),
]


def find_font(path):
    if path:
        return path, 0
    cands = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/Library/Fonts/NanumGothicBold.ttf",
    ] + glob.glob("/usr/share/fonts/**/Nanum*Bold*.ttf", recursive=True)
    for c in cands:
        if os.path.exists(c):
            return c, None
    sys.exit("한글 폰트를 찾지 못했어요. --font 로 경로를 지정하세요.")


def load_font(path, index, size):
    if index is None and path.lower().endswith(".ttc"):
        # .ttc 안에서 한국어(KR) 서체를 찾아요
        for i in range(10):
            try:
                f = ImageFont.truetype(path, size, index=i)
            except OSError:
                break
            if "KR" in " ".join(f.getname()) or "Korean" in " ".join(f.getname()):
                return f
        return ImageFont.truetype(path, size, index=0)
    return ImageFont.truetype(path, size, index=index or 0)


def render_glyph(font, ch, w, h, baseline):
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    d.text((0, baseline), ch, font=font, fill=255, anchor="ls")
    return img


def pack(img):
    w, h = img.size
    bw = (w + 7) // 8
    out = bytearray()
    px = img.load()
    for y in range(h):
        for bx in range(bw):
            b = 0
            for bit in range(8):
                x = bx * 8 + bit
                if x < w and px[x, y] >= 110:
                    b |= 0x80 >> bit
            out.append(b)
    return bytes(out)


def c_bytes_str(s):
    # UTF-8 바이트를 \x 이스케이프로 (컴파일러 인코딩과 무관하게 안전)
    return '"' + "".join("\\x%02x" % b for b in s.encode("utf-8")) + '"'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(ROOT, "config", "config.json"))
    ap.add_argument("--font")
    ap.add_argument("--out", default=os.path.join(ROOT, "firmware", "station_uno", "quiz_data.h"))
    ap.add_argument("--preview")
    ap.add_argument("--only", help="이 스테이션 ID의 퀴즈만 넣기 (예: ST1). Uno 용량이 부족할 때 사용")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    st = cfg["stations"]
    if a.only:
        st = [s for s in st if s["id"] == a.only]
        if not st:
            sys.exit("스테이션 %s 를 찾지 못했어요" % a.only)
    texts = []
    for s in st:
        for L in ("ko", "en"):
            texts += [s["id"], s["exhibit"][L], s["q"][L], s["explain"][L]] + list(s["opts"][L])
    for _, ko, en in UI_STRINGS:
        texts += [ko, en]
    wide = sorted({c for t in texts for c in t if ord(c) > 0x7E})
    bad = [c for c in wide if ord(c) > 0xFFFF]
    if bad:
        sys.exit("지원하지 않는 문자: %r" % bad)

    path, idx = find_font(a.font)
    font = load_font(path, idx, 15)
    afont = load_font(path, idx, 15)
    baseline = 13

    wide_bits = b"".join(pack(render_glyph(font, c, WIDE_W, FONT_H, baseline)) for c in wide)
    # 실제로 쓰인 ASCII 글자만 비트맵을 넣어 플래시를 아껴요 (안 쓰인 글자는 폭 0)
    used_ascii = {c for t in texts for c in t if 0x20 <= ord(c) < 0x7F} | set("0123456789 .,?!-:")
    asc_w, asc_off, asc_bits = [], [], bytearray()
    for code in range(0x20, 0x7F):
        ch = chr(code)
        if ch not in used_ascii:
            asc_w.append(0); asc_off.append(0); continue
        adv = int(round(afont.getlength(ch))) + 1
        adv = max(4, min(16, adv))
        g = render_glyph(afont, ch, adv, FONT_H, baseline)
        asc_w.append(adv)
        asc_off.append(len(asc_bits))
        asc_bits += pack(g)

    L = []
    L.append("// 자동 생성 파일 — 직접 고치지 말고 tools/gen_station_data.py 를 다시 실행하세요.")
    L.append("// font: %s, glyphs: %d wide + 95 ascii" % (os.path.basename(path), len(wide)))
    L.append("#pragma once\n#include <Arduino.h>\n")
    L.append("#define FONT_H %d\n#define WIDE_W %d\n#define WIDE_N %d\n#define QUIZ_N %d\n#define OPT_N 3\n" % (FONT_H, WIDE_W, len(wide), len(st)))
    L.append("const uint16_t WIDE_CODE[WIDE_N] PROGMEM = {" + ",".join("0x%04X" % ord(c) for c in wide) + "};")
    L.append("const uint8_t WIDE_BITS[] PROGMEM = {" + ",".join("0x%02X" % b for b in wide_bits) + "};")
    L.append("const uint8_t ASC_W[95] PROGMEM = {" + ",".join(map(str, asc_w)) + "};")
    L.append("const uint16_t ASC_OFF[95] PROGMEM = {" + ",".join(map(str, asc_off)) + "};")
    L.append("const uint8_t ASC_BITS[] PROGMEM = {" + ",".join("0x%02X" % b for b in asc_bits) + "};\n")

    # UI strings
    for i, (name, ko, en) in enumerate(UI_STRINGS):
        L.append("const char %s_KO[] PROGMEM = %s;" % (name, c_bytes_str(ko)))
        L.append("const char %s_EN[] PROGMEM = %s;" % (name, c_bytes_str(en)))
    L.append("enum { " + ", ".join(n for n, _, _ in UI_STRINGS) + ", S_COUNT };")
    L.append("const char* const UI_TXT[S_COUNT][2] PROGMEM = {" +
             ",".join("{%s_KO,%s_EN}" % (n, n) for n, _, _ in UI_STRINGS) + "};\n")

    # quizzes
    for i, s in enumerate(st):
        for Lg in ("ko", "en"):
            u = Lg.upper()
            L.append("const char Q%d_EX_%s[] PROGMEM = %s;" % (i, u, c_bytes_str(s["exhibit"][Lg])))
            L.append("const char Q%d_Q_%s[] PROGMEM = %s;" % (i, u, c_bytes_str(s["q"][Lg])))
            L.append("const char Q%d_XP_%s[] PROGMEM = %s;" % (i, u, c_bytes_str(s["explain"][Lg])))
            opts = s["opts"][Lg]
            if len(opts) != 3:
                sys.exit("%s: 보기는 3개여야 해요" % s["id"])
            for j, o in enumerate(opts):
                L.append("const char Q%d_O%d_%s[] PROGMEM = %s;" % (i, j, u, c_bytes_str(o)))
        L.append("const char Q%d_CODE[] PROGMEM = %s;" % (i, c_bytes_str(s["id"])))
    L.append("""
struct Quiz {
  uint8_t qid;
  uint8_t ans;              // 0-based
  const char* code;
  const char* exhibit[2];   // [0]=ko [1]=en
  const char* q[2];
  const char* opt[2][OPT_N];
  const char* explain[2];
};""")
    rows = []
    for i, s in enumerate(st):
        rows.append("{%d,%d,Q%d_CODE,{Q%d_EX_KO,Q%d_EX_EN},{Q%d_Q_KO,Q%d_Q_EN},{{Q%d_O0_KO,Q%d_O1_KO,Q%d_O2_KO},{Q%d_O0_EN,Q%d_O1_EN,Q%d_O2_EN}},{Q%d_XP_KO,Q%d_XP_EN}}"
                    % ((s["qid"], s["ans"]) + (i,) * 13))
    L.append("const Quiz QUIZZES[QUIZ_N] PROGMEM = {\n  " + ",\n  ".join(rows) + "\n};")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    open(a.out, "w", encoding="utf-8").write("\n".join(L) + "\n")
    flash = len(wide_bits) + len(asc_bits) + 95 * 3 + len(wide) * 2 + sum(len(t.encode()) + 1 for t in texts)
    print("저장: %s  (한글 %d자, 폰트+문구 약 %.1f KB)" % (a.out, len(wide), flash / 1024))

    if a.preview:
        preview(a.preview, st, wide, wide_bits, asc_w, asc_off, asc_bits)


# ───────── 미리보기: 펌웨어와 같은 줄바꿈 규칙으로 화면을 그려 확인 ─────────
def preview(outdir, st, wide, wide_bits, asc_w, asc_off, asc_bits):
    os.makedirs(outdir, exist_ok=True)
    wmap = {c: i for i, c in enumerate(wide)}

    def adv(c):
        o = ord(c)
        return asc_w[o - 0x20] if 0x20 <= o < 0x7F else WIDE_W

    def glyph(img, x, y, c, col, sc):
        o = ord(c)
        if 0x20 <= o < 0x7F:
            w = asc_w[o - 0x20]; off = asc_off[o - 0x20]; data = asc_bits
        else:
            w = WIDE_W; off = wmap[c] * 32; data = wide_bits
        bw = (w + 7) // 8
        for r in range(FONT_H):
            for cx in range(w):
                if data[off + r * bw + cx // 8] & (0x80 >> (cx % 8)):
                    img.rectangle([x + cx * sc, y + r * sc, x + cx * sc + sc - 1, y + r * sc + sc - 1], fill=col)

    def lines(text, maxw, sc):
        out, cur, cw = [], "", 0
        for word in text.split(" "):
            ww = sum(adv(c) for c in word) * sc
            sp = adv(" ") * sc if cur else 0
            if cur and cw + sp + ww > maxw:
                out.append(cur); cur, cw = word, ww
            else:
                cur = cur + (" " if cur else "") + word; cw += sp + ww
        out.append(cur)
        return out

    def text(d, s, x, y, w, col, sc=1, center=True):
        for ln in lines(s, w, sc):
            lw = sum(adv(c) for c in ln) * sc
            xx = x + (w - lw) // 2 if center else x
            for c in ln:
                glyph(d, xx, y, c, col, sc); xx += adv(c) * sc
            y += (FONT_H + 4) * sc
        return y

    for s in st:
        for Lg in ("ko", "en"):
            im = Image.new("RGB", (320, 240), (11, 20, 64)); d = ImageDraw.Draw(im)
            d.rectangle([0, 0, 319, 23], fill=(26, 42, 122))
            text(d, s["id"] + " " + s["exhibit"][Lg], 6, 4, 300, (207, 224, 255), 1, False)
            text(d, s["q"][Lg], 8, 30, 304, (255, 255, 255))
            for j, o in enumerate(s["opts"][Lg]):
                y = 100 + j * 46
                d.rounded_rectangle([8, y, 311, y + 42], 8, fill=(42, 63, 158), outline=(79, 104, 214), width=2)
                d.ellipse([16, y + 10, 38, y + 32], fill=(255, 214, 107))
                text(d, str(j + 1), 16, y + 13, 22, (27, 27, 27))
                text(d, o, 46, y + 13, 258, (255, 255, 255), 1, False)
            im.save(os.path.join(outdir, "%s_%s_question.png" % (s["id"], Lg)))
            im = Image.new("RGB", (320, 240), (11, 20, 64)); d = ImageDraw.Draw(im)
            y = text(d, UI_STRINGS[12][1 if Lg == "ko" else 2], 8, 40, 304, (255, 176, 164), 2)
            ans = UI_STRINGS[13][1 if Lg == "ko" else 2] + " %d. %s" % (s["ans"] + 1, s["opts"][Lg][s["ans"]])
            y = text(d, ans, 8, y + 6, 304, (255, 214, 107))
            text(d, s["explain"][Lg], 8, y + 8, 304, (255, 255, 255))
            im.save(os.path.join(outdir, "%s_%s_fail.png" % (s["id"], Lg)))
    for Lg, k in (("ko", 1), ("en", 2)):
        im = Image.new("RGB", (320, 240), (11, 20, 64)); d = ImageDraw.Draw(im)
        text(d, UI_STRINGS[0][k], 0, 70, 320, (255, 255, 255), 2)
        text(d, UI_STRINGS[1][k], 0, 150, 320, (185, 198, 255))
        im.save(os.path.join(outdir, "idle_%s.png" % Lg))
    print("미리보기: %s" % outdir)


if __name__ == "__main__":
    main()
