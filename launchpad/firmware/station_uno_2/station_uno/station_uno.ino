/*
  SangSang Launchpad — 스테이션 화면 (Arduino Uno + 2.4" TFT 터치 실드)

  역할: 퀴즈 화면과 터치만 담당해요. 카드·네트워크는 ESP32가 맡아요.
  연결: ESP32 GPIO17(TX) ──────────────── Uno A5 (RX)
        Uno D11(TX) ──[1kΩ]──┬──────── ESP32 GPIO16 (RX)
                              └─[2kΩ]─ GND        (5V → 약 3.3V로 낮춤)
        ESP32 GND ───────────────────── Uno GND  (공통 GND 필수, 9600bps)

  퀴즈 규칙
   - 첫 시도 정답            → result F (우주선 전진)
   - 첫 오답 후 두 번째 정답  → result S (우주선 전진, 보상 같음)
   - 두 번 모두 오답/시간초과 → result X (전진 없음, 정답과 설명 표시)
   - 첫 오답 뒤에는 정답을 보여주지 않고, 고른 오답은 비활성화해요.

  필요한 라이브러리 (라이브러리 매니저): MCUFRIEND_kbv, Adafruit GFX Library, Adafruit TouchScreen
  퀴즈 문장/폰트: quiz_data.h (tools/gen_station_data.py 로 생성)

  ESP32 → Uno : PING | CONF,<qid>,<ko|en> | LANG,<ko|en> | NET,<0|1> | READ
                START,<qid>,<ko|en> | UNREG | ALREADY | SAVED
  Uno → ESP32 : PONG | READY | IDLE | TIMEOUT,<qid>
                ANS,<qid>,<c1>,<c2>,<F|S|X>,<ms1>,<ms2>   (c는 0부터, 없으면 -1)
*/
#include <SoftwareSerial.h>
#include <Adafruit_GFX.h>
#include <MCUFRIEND_kbv.h>
#include <TouchScreen.h>
#include "quiz_data.h"

// ───────── 핀 ─────────
#define ESP_RX_PIN A5   // ← ESP32 TX(GPIO17)
#define ESP_TX_PIN 11   // → 1kΩ → ESP32 RX(GPIO16), GPIO16–GND 사이 2kΩ
SoftwareSerial esp(ESP_RX_PIN, ESP_TX_PIN);

// ───────── 터치 (실드마다 다를 수 있어요) ─────────
// MCUFRIEND 예제 TouchScreen_Calibr_native 를 한 번 실행해서 나온 값으로 바꾸세요.
const int XP = 6, XM = A2, YP = A1, YM = 7;
const int TS_LEFT = 189, TS_RT = 915, TS_TOP = 938, TS_BOT = 190;  // 세로(portrait) 기준 보정값
#define MINPRESSURE 100
#define MAXPRESSURE 1000
// #define TOUCH_DEBUG     // 주석을 풀면 터치 좌표를 USB 시리얼(115200)로 출력
TouchScreen ts(XP, YP, XM, YM, 300);
MCUFRIEND_kbv tft;

// ───────── 시간 설정(ms) ─────────
const unsigned long ANSWER_LIMIT = 30000;   // 시도당 제한 시간
const unsigned long RETRY_SHOW   = 1600;
const unsigned long OK_SHOW      = 4500;
const unsigned long FAIL_SHOW    = 8000;    // 설명을 읽을 시간
const unsigned long MSG_SHOW     = 3500;
const unsigned long READ_LIMIT   = 6000;    // READ 후 START가 안 오면 대기 화면으로
const unsigned long TOUCH_GUARD  = 350;     // 화면 전환 직후 터치 무시

// ───────── 색 (RGB565) ─────────
#define C565(r, g, b) ((((r) & 0xF8) << 8) | (((g) & 0xFC) << 3) | ((b) >> 3))
const uint16_t BG     = C565(11, 20, 64);
const uint16_t BAR    = C565(26, 42, 122);
const uint16_t BARTX  = C565(207, 224, 255);
const uint16_t WHITE  = 0xFFFF;
const uint16_t SUB    = C565(185, 198, 255);
const uint16_t GOLD   = C565(255, 214, 107);
const uint16_t BTN    = C565(42, 63, 158);
const uint16_t BTNLN  = C565(79, 104, 214);
const uint16_t OKC    = C565(47, 191, 113);
const uint16_t OKTX   = C565(125, 255, 179);
const uint16_t BADC   = C565(217, 73, 59);
const uint16_t BADTX  = C565(255, 176, 164);
const uint16_t DIM    = C565(40, 46, 78);
const uint16_t DIMTX  = C565(110, 118, 150);
const uint16_t INK    = C565(27, 27, 27);

// ───────── 상태 ─────────
enum State : uint8_t { S_BOOT, S_IDLE_ST, S_READ_ST, S_MSG_ST, S_Q1, S_RETRY_ST, S_Q2, S_RESULT_ST };
State state = S_BOOT;
unsigned long stateAt = 0, stateUntil = 0;
uint8_t lang = 0;              // 0 = ko, 1 = en
int8_t defQuiz = 0, curQuiz = 0;
int8_t c1 = -1, c2 = -1;
unsigned long ms1 = 0, ms2 = 0;
bool netOk = false;
int lastBarW = 0;
Quiz qz;                       // 현재 퀴즈 (PROGMEM에서 복사)

// ───────── 문자열 버퍼 ─────────
char txt[140];
const char* P(const char* pgm) { strncpy_P(txt, pgm, sizeof(txt) - 1); txt[sizeof(txt) - 1] = 0; return txt; }
const char* UI(uint8_t id) { return P((const char*)pgm_read_word(&UI_TXT[id][lang])); }

// ═════════ 글자 그리기 (UTF-8, 한글 16px 비트맵 + ASCII 가변폭) ═════════
uint16_t decodeUtf8(const char* s, uint8_t& len) {
  uint8_t c = (uint8_t)s[0];
  if (c < 0x80) { len = 1; return c; }
  if ((c & 0xE0) == 0xC0) { len = 2; return ((c & 0x1F) << 6) | (s[1] & 0x3F); }
  if ((c & 0xF0) == 0xE0) { len = 3; return ((uint16_t)(c & 0x0F) << 12) | ((s[1] & 0x3F) << 6) | (s[2] & 0x3F); }
  len = 1; return '?';
}
int wideIndex(uint16_t cp) {
  int lo = 0, hi = WIDE_N - 1;
  while (lo <= hi) {
    int mid = (lo + hi) >> 1;
    uint16_t v = pgm_read_word(&WIDE_CODE[mid]);
    if (v == cp) return mid;
    if (v < cp) lo = mid + 1; else hi = mid - 1;
  }
  return -1;
}
uint8_t glyphAdv(uint16_t cp) {
  if (cp >= 0x20 && cp < 0x7F) return pgm_read_byte(&ASC_W[cp - 0x20]);
  return WIDE_W;
}
void drawGlyph(int x, int y, uint16_t cp, uint16_t col, uint8_t sc) {
  const uint8_t* bits; uint8_t w;
  if (cp >= 0x20 && cp < 0x7F) {
    w = pgm_read_byte(&ASC_W[cp - 0x20]);
    bits = ASC_BITS + pgm_read_word(&ASC_OFF[cp - 0x20]);
  } else {
    int k = wideIndex(cp);
    if (k < 0) { tft.drawRect(x + 2, y + 2, 12 * sc, 12 * sc, col); return; }  // 폰트에 없는 글자
    w = WIDE_W; bits = WIDE_BITS + (uint16_t)k * 32;
  }
  if (sc == 1) { tft.drawBitmap(x, y, bits, w, FONT_H, col); return; }
  uint8_t bw = (w + 7) / 8;
  for (uint8_t r = 0; r < FONT_H; r++)
    for (uint8_t cx = 0; cx < w; cx++)
      if (pgm_read_byte(bits + r * bw + cx / 8) & (0x80 >> (cx & 7)))
        tft.fillRect(x + cx * sc, y + r * sc, sc, sc, col);
}
// 단어 단위 줄바꿈. 반환값: 다음 줄의 y
int drawText(const char* s, int x, int y, int w, uint16_t col, uint8_t sc = 1, bool center = true) {
  int i = 0, n = strlen(s);
  const int lh = (FONT_H + 4) * sc;
  while (i < n) {
    int j = i, lineW = 0, brk = -1, brkW = 0;
    while (j < n) {
      if (s[j] == ' ') { brk = j; brkW = lineW; }
      uint8_t len; uint16_t cp = decodeUtf8(s + j, len);
      int a = glyphAdv(cp) * sc;
      if (lineW + a > w && j > i) {
        if (brk > i) { j = brk; lineW = brkW; }
        break;
      }
      lineW += a; j += len;
    }
    int xx = center ? x + (w - lineW) / 2 : x;
    for (int k = i; k < j;) {
      uint8_t len; uint16_t cp = decodeUtf8(s + k, len);
      if (cp != ' ') drawGlyph(xx, y, cp, col, sc);
      xx += glyphAdv(cp) * sc; k += len;
    }
    i = j; while (i < n && s[i] == ' ') i++;
    y += lh;
  }
  return y;
}

// ═════════ 그림 요소 ═════════
void loadQuiz(int8_t idx) { curQuiz = idx; memcpy_P(&qz, &QUIZZES[idx], sizeof(Quiz)); }
int8_t findQuiz(int qid) {
  for (int8_t i = 0; i < QUIZ_N; i++) if (pgm_read_byte(&QUIZZES[i].qid) == qid) return i;
  return -1;
}
void drawNetDot() {
  tft.fillCircle(308, 12, 5, netOk ? OKC : BADC);
}
void drawTopBar() {
  tft.fillRect(0, 0, 320, 24, BAR);
  char code[8]; strncpy_P(code, qz.code, 7); code[7] = 0;
  drawText(code, 6, 4, 60, GOLD, 1, false);
  drawText(P(qz.exhibit[lang]), 50, 4, 240, BARTX, 1, false);
  drawNetDot();
}
void drawRocket(int cx, int cy, uint16_t body, bool flame) {
  // 단순한 로켓: 몸통 + 코 + 날개 + 창 (+ 불꽃)
  if (flame) {
    tft.fillTriangle(cx - 8, cy + 26, cx + 8, cy + 26, cx, cy + 46, C565(246, 160, 76));
    tft.fillTriangle(cx - 4, cy + 26, cx + 4, cy + 26, cx, cy + 38, C565(253, 229, 138));
  }
  tft.fillTriangle(cx - 14, cy + 6, cx - 28, cy + 30, cx - 14, cy + 24, C565(239, 141, 132));
  tft.fillTriangle(cx + 14, cy + 6, cx + 28, cy + 30, cx + 14, cy + 24, C565(239, 141, 132));
  tft.fillRoundRect(cx - 14, cy - 14, 28, 42, 10, body);
  tft.fillTriangle(cx - 14, cy - 8, cx + 14, cy - 8, cx, cy - 34, C565(239, 141, 132));
  tft.fillCircle(cx, cy + 2, 7, C565(166, 205, 242));
  tft.drawCircle(cx, cy + 2, 7, INK);
}
void optRect(uint8_t j, uint16_t fill, uint16_t line, uint16_t tx, uint16_t badge) {
  int y = 100 + j * 46;
  tft.fillRoundRect(8, y, 304, 42, 8, fill);
  tft.drawRoundRect(8, y, 304, 42, 8, line);
  tft.drawRoundRect(9, y + 1, 302, 40, 7, line);
  tft.fillCircle(27, y + 21, 11, badge);
  char num[2] = { (char)('1' + j), 0 };
  drawText(num, 16, y + 13, 22, INK);
  drawText(P(qz.opt[lang][j]), 46, y + 13, 258, tx, 1, false);
}
void drawTimerFull() { tft.fillRect(0, 236, 320, 4, GOLD); lastBarW = 320; }
void updateTimer() {
  unsigned long el = millis() - stateAt;
  int w = el >= ANSWER_LIMIT ? 0 : (int)(320L * (ANSWER_LIMIT - el) / ANSWER_LIMIT);
  if (w < lastBarW) { tft.fillRect(w, 236, lastBarW - w, 4, BG); lastBarW = w; }
}

// ═════════ 화면 ═════════
void go(State s, unsigned long dur = 0) { state = s; stateAt = millis(); stateUntil = dur ? stateAt + dur : 0; }

void showIdle() {
  loadQuiz(defQuiz);
  tft.fillScreen(BG); drawTopBar();
  drawRocket(160, 70, C565(103, 170, 225), false);
  drawText(UI(S_IDLE_T), 0, 120, 320, WHITE, 2);
  tft.fillTriangle(150, 184, 170, 184, 160, 196, GOLD);
  drawText(UI(S_IDLE_H), 0, 206, 320, SUB);
  go(S_IDLE_ST);
  esp.println(F("IDLE"));
}
void showReading() {
  tft.fillRect(0, 24, 320, 216, BG);
  drawText(UI(S_READING), 0, 110, 320, GOLD, 1);
  go(S_READ_ST, READ_LIMIT);
}
void showMsg(uint8_t t1, uint8_t t2, uint16_t col) {
  tft.fillRect(0, 24, 320, 216, BG);
  int y = drawText(UI(t1), 8, 80, 304, col, 2);
  drawText(UI(t2), 8, y + 10, 304, WHITE);
  go(S_MSG_ST, MSG_SHOW);
}
void showQuestion(bool second) {
  tft.fillScreen(BG); drawTopBar();
  drawText(P(qz.q[lang]), 8, 32, 304, WHITE);
  for (uint8_t j = 0; j < OPT_N; j++) {
    if (second && j == c1) optRect(j, DIM, DIM, DIMTX, DIMTX);
    else optRect(j, BTN, BTNLN, WHITE, GOLD);
  }
  drawTimerFull();
  go(second ? S_Q2 : S_Q1);
}
void showRetry() {
  tft.fillRoundRect(30, 70, 260, 100, 14, BAR);
  tft.drawRoundRect(30, 70, 260, 100, 14, GOLD);
  int y = drawText(UI(S_RETRY_T), 30, 88, 260, GOLD, 2);
  drawText(UI(S_RETRY_H), 30, y + 2, 260, WHITE);
  go(S_RETRY_ST, RETRY_SHOW);
}
void showOk() {
  tft.fillScreen(BG); drawTopBar();
  drawRocket(160, 72, C565(246, 201, 76), true);
  int y = drawText(UI(S_OK_T), 0, 128, 320, OKTX, 2);
  y = drawText(UI(S_OK_H), 0, y + 2, 320, WHITE);
  drawText(UI(S_LOOK), 0, y + 4, 320, GOLD);
  go(S_RESULT_ST, OK_SHOW);
}
void showFail() {
  tft.fillScreen(BG); drawTopBar();
  int y = drawText(UI(S_NO_T), 8, 34, 304, BADTX, 2);
  // "정답은 2. 응, 똥도 에너지가 돼요"
  char line[110];
  strncpy_P(line, (const char*)pgm_read_word(&UI_TXT[S_ANSWER_IS][lang]), 20); line[20] = 0;
  size_t L = strlen(line);
  line[L++] = ' '; line[L++] = (char)('1' + qz.ans); line[L++] = '.'; line[L++] = ' '; line[L] = 0;
  strncat_P(line, qz.opt[lang][qz.ans], sizeof(line) - L - 1);
  y = drawText(line, 8, y + 6, 304, GOLD);
  drawText(P(qz.explain[lang]), 8, y + 8, 304, WHITE);
  go(S_RESULT_ST, FAIL_SHOW);
}

// ═════════ 결과 전송 ═════════
void sendAns(char r) {
  esp.print(F("ANS,")); esp.print(qz.qid); esp.print(',');
  esp.print(c1); esp.print(','); esp.print(c2); esp.print(',');
  esp.print(r); esp.print(','); esp.print(ms1); esp.print(','); esp.println(ms2);
}
void finish(char r) {
  sendAns(r);
  if (r == 'X') showFail(); else showOk();
}

// ═════════ 터치 ═════════
bool readTouch(int& x, int& y) {
  TSPoint p = ts.getPoint();
  pinMode(YP, OUTPUT); pinMode(XM, OUTPUT);       // 터치 핀은 화면 핀과 공용 → 반드시 복구
  digitalWrite(YP, HIGH); digitalWrite(XM, HIGH);
  if (p.z < MINPRESSURE || p.z > MAXPRESSURE) return false;
  x = map(p.y, TS_TOP, TS_BOT, 0, 320);           // 가로(rotation 1) 변환
  y = map(p.x, TS_RT, TS_LEFT, 0, 240);
#ifdef TOUCH_DEBUG
  Serial.print(F("raw ")); Serial.print(p.x); Serial.print(','); Serial.print(p.y);
  Serial.print(F(" -> ")); Serial.print(x); Serial.print(','); Serial.println(y);
#endif
  return x >= 0 && x < 320 && y >= 0 && y < 240;
}
int8_t hitOption(int x, int y) {
  if (x < 8 || x > 312) return -1;
  for (uint8_t j = 0; j < OPT_N; j++) { int t = 100 + j * 46; if (y >= t && y <= t + 42) return j; }
  return -1;
}
void onChoice(int8_t j) {
  unsigned long ms = millis() - stateAt;
  optRect(j, GOLD, WHITE, INK, WHITE);               // 누른 버튼 강조
  delay(160);
  bool right = (j == qz.ans);
  optRect(j, right ? OKC : BADC, WHITE, WHITE, WHITE);
  delay(450);
  if (state == S_Q1) {
    c1 = j; ms1 = ms;
    if (right) finish('F'); else showRetry();
  } else {
    c2 = j; ms2 = ms;
    if (!right) {  // 두 번째도 오답이면 정답 버튼을 잠깐 보여줌
      optRect(qz.ans, OKC, WHITE, WHITE, WHITE); delay(700);
    }
    finish(right ? 'S' : 'X');
  }
}

// ═════════ ESP32 메시지 ═════════
char lineBuf[48]; uint8_t lineLen = 0;
uint8_t parseLang(const char* s) { return (s && s[0] == 'e') ? 1 : 0; }

void handleLine(char* m) {
  char* a = strchr(m, ','); if (a) *a++ = 0;
  char* b = a ? strchr(a, ',') : 0; if (b) *b++ = 0;
  bool busy = (state == S_Q1 || state == S_Q2 || state == S_RETRY_ST || state == S_RESULT_ST);

  if (!strcmp(m, "PING")) { esp.println(F("PONG")); }
  else if (!strcmp(m, "CONF") && a) {
    int8_t i = findQuiz(atoi(a)); if (i >= 0) defQuiz = i;
    lang = parseLang(b);
    if (state == S_IDLE_ST || state == S_BOOT) showIdle();
  }
  else if (!strcmp(m, "LANG") && a) { uint8_t l = parseLang(a); if (l != lang) { lang = l; if (state == S_IDLE_ST) showIdle(); } }
  else if (!strcmp(m, "NET") && a) { netOk = (a[0] == '1'); if (state != S_BOOT) drawNetDot(); }
  else if (!strcmp(m, "READ")) { if (state == S_IDLE_ST) showReading(); }
  else if (!strcmp(m, "START") && a) {
    if (busy) return;
    int8_t i = findQuiz(atoi(a)); loadQuiz(i >= 0 ? i : defQuiz);
    if (b) lang = parseLang(b);
    c1 = c2 = -1; ms1 = ms2 = 0;
    showQuestion(false);
  }
  else if (!strcmp(m, "UNREG")) { if (!busy) showMsg(S_UNREG_T, S_UNREG_H, BADTX); }
  else if (!strcmp(m, "ALREADY")) { if (!busy) showMsg(S_ALREADY_T, S_ALREADY_H, GOLD); }
  // SAVED: 저장 완료 알림 (화면 변화 없음)
}
void pollEsp() {
  while (esp.available()) {
    char c = esp.read();
    if (c == '\r') continue;
    if (c == '\n') { lineBuf[lineLen] = 0; if (lineLen) handleLine(lineBuf); lineLen = 0; }
    else if (lineLen < sizeof(lineBuf) - 1) lineBuf[lineLen++] = c;
    else lineLen = 0;   // 너무 긴 줄은 버림
  }
}

// ═════════ setup / loop ═════════
void setup() {
#ifdef TOUCH_DEBUG
  Serial.begin(115200);
#endif
  esp.begin(9600);
  uint16_t id = tft.readID();
  if (id == 0xD3D3) id = 0x9486;   // 쓰기 전용 실드
  tft.begin(id);
  tft.setRotation(1);              // 가로 320x240
  loadQuiz(0);
  showIdle();
  esp.println(F("READY"));
#ifdef TOUCH_DEBUG
  Serial.print(F("TFT ID 0x")); Serial.println(id, HEX);
#endif
}

void loop() {
  pollEsp();
  unsigned long now = millis();

  if (state == S_Q1 || state == S_Q2) {
    updateTimer();
    if (now - stateAt >= ANSWER_LIMIT) {
      if (state == S_Q1) {                 // 한 번도 안 눌렀으면 시도로 치지 않음
        esp.print(F("TIMEOUT,")); esp.println(qz.qid);
        showMsg(S_TIMEOUT, S_IDLE_T, SUB);
      } else {
        c2 = -1; ms2 = ANSWER_LIMIT;
        finish('X');
      }
      return;
    }
    int x, y;
    if (now - stateAt > TOUCH_GUARD && readTouch(x, y)) {
      int8_t j = hitOption(x, y);
      if (j >= 0 && !(state == S_Q2 && j == c1)) onChoice(j);
    }
    return;
  }

  if (stateUntil && now >= stateUntil) {
    if (state == S_RETRY_ST) showQuestion(true);
    else showIdle();
  }
}
