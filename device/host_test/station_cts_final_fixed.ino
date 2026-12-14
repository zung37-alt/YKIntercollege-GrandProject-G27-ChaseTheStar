/*
  Chase the Star — ESP32 스테이션 (최종 배선도용 · 온디바이스 추론 · Wi-Fi 없이)

  최종 배선 (스테이션 실배선도와 같음)
    RC522 → ESP32 SPI   SDA=D5  SCK=D18  MOSI=D23  MISO=D19  RST=D22  3.3V  GND   (IRQ 비움)
    Uno(TFT 실드)       ESP32 TX2(GPIO17) → Uno A5 · Uno D11 → 1kΩ/2kΩ → ESP32 RX2(GPIO16) · GND 공통
    부저(선택)          ESP32 D25
    물리 출력           ESP32 보드 내장 LED(GPIO2) — 추가 배선 없음. 부저가 있으면 판정 때 경고음도 냄.
  Uno 쪽은 친구 원본 station_uno.ino 그대로 (ESP_RX_PIN A5).

  한 번의 루프 (= 카드 한 번)
    Sense   RC522 카드 태그
    Learn   cts_predict() 로 "첫 시도 정답 확률" e 계산 — ESP32 안에서, micros()로 시간 측정
    Act     Uno TFT에 퀴즈 띄움 → 아이가 터치로 답 (또는 시리얼 1/2/3)
    Decide  CtsMonitor: 오늘 이 스테이션 실제−예상 차이. n≥30, 차이≤−10%p, 신뢰구간 위끝<0, 5답 연속 → FLAG
    Act     FLAG → 내장 LED ON (+ 부저)
    Measure 시리얼에 LOOP 한 줄(CSV) + 60초마다 HB 한 줄 → 스테이션_화면.html 이 CSV로 저장

  정직하게 표시하는 것 (시리얼에도 그대로 찍힘)
    - 서버 없이 돌기 때문에 모델 입력(탐험 시간·몇 번째 스테이션·앞선 정답)은 카드 번호로 만든
      "시연용 시뮬레이션 방문 기록"이에요. 실제 운영에서는 서버가 이 값을 보내요.
    - PRELOAD 1 이면 시뮬레이션 S4(12/1) ST1 첫 시도 답 33개를 먼저 넣어서, 첫 실제 답에서 LED가 켜져요 (영상용).
      시리얼 명령 z 로 빈 상태(0답)에서 시작할 수 있어요 (30회 시험용).

  시리얼 모니터 115200, 줄 끝 "새 줄"
    1/2/3 답 · t 카드 없이 태그 · r 다시(미리 불러오기 포함) · z 다시(빈 상태) · s 상태 · h 도움말
  보드: ESP32 Dev Module · 라이브러리 설치 필요 없음 · 같은 폴더의 .h 5개 필요
*/
#include <SPI.h>
#include "esp_system.h"
#include "rc522_lite.h"
#include "cts_decision.h"
#include "cts_preload.h"

// ───────── 스테이션마다 바꾸는 곳 ─────────
#define STATION_NUM 1          // 1 = ST1, 2 = ST2  (퀴즈 번호도 같이 바뀜)
#define PRELOAD     1          // 1 = 부팅 때 시연용 33답 미리 넣기, 0 = 빈 상태로 시작
#define USE_BUZZER  1          // 부저를 안 달았으면 0
#define RFID_GAIN   0          // 친구 원본과 같은 값 (OEM 모듈은 0이 잘 읽힘)
#define HB_EVERY_MS 60000UL    // 무인 실행 기록 간격 (60초)

// ───────── 핀 (최종 배선도) ─────────
#define PIN_SS   5
#define PIN_SCK  18
#define PIN_MISO 19
#define PIN_MOSI 23
#define PIN_RST  22
#define PIN_UNO_RX 16
#define PIN_UNO_TX 17
#define PIN_BUZZ 25
#define PIN_LED  2

RC522Lite rfid(PIN_SS, PIN_RST);
HardwareSerial& uno = Serial2;
CtsMonitor monitor;

enum { M_IDLE, M_QUIZ } mode = M_IDLE;
unsigned long unoBusyUntil = 0;   // 12/14 수정: TFT가 결과 화면(정답 4.5초·오답 8초)을 보여 주는 동안 카드 무시
char curUid[24] = "", lastUid[24] = "";
uint32_t lastUidAt = 0, tTap = 0, tCheck = 0, tHb = 0, tPing = 0;
uint32_t cycles = 0, errors = 0, rfidReinits = 0, unoMiss = 0;
float curE = 0; uint32_t inferUs = 0, tapToQuizMs = 0;
CtsFeatures curX;
bool unoOk = false, rfidOk = false;
bool curReplay = false;              // true = 60분 무인 가동: 기록된 방문 정보를 노트북이 보냄
char ubuf[64]; uint8_t ulen = 0;
char sbuf[80]; uint8_t slen = 0;

// ───────── 출력 ─────────
void beep(int f, int ms) {
#if USE_BUZZER
  tone(PIN_BUZZ, f, ms);
#endif
}
void ledSet(bool on) { digitalWrite(PIN_LED, on ? HIGH : LOW); }

void err(const char* kind, const char* detail) {
  errors++;
  Serial.printf("ERR,%lu,%s,%s\n", (unsigned long)millis(), kind, detail);
}

void bar(float p) {
  int k = (int)(p * 20 + 0.5f);
  Serial.print('[');
  for (int i = 0; i < 20; i++) Serial.print(i < k ? '#' : '-');
  Serial.print(']');
}

void printMon() {
  float g, lo, hi; monitor.gap(g, lo, hi);
  if (monitor.n == 0) { Serial.printf("[MON]     오늘 ST%d 답 0건 (30답부터 판정)\n", STATION_NUM); return; }
  Serial.printf("[MON]     오늘 ST%d 답 %d건 · 실제 %.0f%% vs 예상 %.0f%% · 차이 %+.0f%%p · 신뢰구간 위끝 %+.0f%%p · 연속 %d/%d\n",
                STATION_NUM, monitor.n, 100.0f * monitor.O / monitor.n, 100.0f * monitor.E / monitor.n,
                100 * g, 100 * hi, monitor.streak < monitor.confirm ? monitor.streak : monitor.confirm, monitor.confirm);
}
void printLed() {
  if (monitor.hint) Serial.printf("[LED]     ● ON  — ST%d 점검 표시 (오늘 이 전시는 예상보다 어려워요)\n", STATION_NUM);
  else              Serial.println("[LED]     ○ OFF — 아직 판단 기준 미달 → 평소대로");
}

void resetDay(bool preload) {
  monitor.reset(); ledSet(false);
  if (preload) {
    for (int i = 0; i < CTS_PRELOAD_N; i++) monitor.update(CTS_PRELOAD_Y[i], CTS_PRELOAD_E[i]);
    Serial.printf("[MON]     시연용 미리 불러오기: 시뮬레이션 S4(12/1) ST1 첫 시도 답 %d개\n", CTS_PRELOAD_N);
  } else {
    Serial.println("[MON]     빈 상태에서 시작 (미리 불러오기 없음)");
  }
  Serial.printf("RESET,%lu,%d,%d\n", (unsigned long)millis(), preload ? 1 : 0, monitor.n);
  printMon(); printLed();
}

void heartbeat() {
  Serial.printf("HB,%lu,%lu,%d,%d,%lu,%lu,%lu,%lu,%d\n", (unsigned long)millis(), (unsigned long)(millis() / 1000),
                rfidOk ? 1 : 0, unoOk ? 1 : 0, (unsigned long)cycles, (unsigned long)errors,
                (unsigned long)rfidReinits, (unsigned long)ESP.getFreeHeap(), monitor.hint ? 1 : 0);
}

// ───────── 모델 입력: 카드 번호 → 시연용 방문 기록 (서버가 없어서) ─────────
CtsFeatures demoFeatures(const char* uid, uint32_t k) {
  uint32_t h = 2166136261u;
  for (const char* p = uid; *p; p++) { h ^= (uint8_t)*p; h *= 16777619u; }
  h ^= k * 2654435761u; h ^= h >> 13; h *= 0x5bd1e995u; h ^= h >> 15;
  CtsFeatures f;
  f.station = STATION_NUM;
  f.orderK = 1 + h % 4;
  f.priorN = f.orderK - 1;
  f.priorCorrect = f.priorN ? (h >> 8) % (f.priorN + 1) : 0;
  f.dwellMin = 3 + (h >> 16) % 28;
  f.late = 0; f.weekend = 0;
  return f;
}

// ───────── 루프 1회 ─────────
void tapWith(const char* uid, bool fromSerial, const CtsFeatures* given) {   // given = 무인 가동 재생 정보 (없으면 nullptr)
  if (mode == M_QUIZ) { Serial.println("(퀴즈 진행 중 — 카드 무시)"); return; }
  if (!fromSerial && (long)(unoBusyUntil - millis()) > 0) {   // TFT가 새 퀴즈를 못 받는 동안
    Serial.println("(TFT 결과 화면 중 — 카드 무시, 대기 화면이 되면 다시 찍기)"); return;
  }
  tTap = millis(); cycles++;
  strncpy(curUid, uid, sizeof(curUid) - 1); curUid[sizeof(curUid) - 1] = 0;
  Serial.println();
  Serial.println("────────────────────────────────────────────────────────────");
  Serial.printf("[TAP]     +%lus  카드 %s%s  (루프 %lu번째)\n", (unsigned long)(millis() / 1000), uid,
                fromSerial ? "  [시리얼 테스트]" : "", (unsigned long)cycles);
  curReplay = (given != nullptr);
  if (!curReplay) { beep(1568, 60); uno.println("READ"); }

  curX = curReplay ? *given : demoFeatures(uid, cycles);
  uint32_t t0 = micros();
  curE = cts_predict(curX);                               // ← ESP32 안에서 추론
  inferUs = micros() - t0;

  Serial.printf("[LEARN]   입력: 탐험 %.0f분 · 오늘 %d번째 스테이션 · 앞선 첫 시도 정답 %d/%d\n",
                curX.dwellMin, curX.orderK, curX.priorCorrect, curX.priorN);
  Serial.println(curReplay ? "          (무인 가동: 노트북이 보낸 기록된 방문 정보)"
                            : "          (서버 없는 시연이라 카드 번호로 만든 시뮬레이션 방문 기록)");
  Serial.printf("[PREDICT] 첫 시도 정답 확률 %.0f%%  ", 100 * curE); bar(curE);
  Serial.printf("  ESP32 계산 %lu us\n", (unsigned long)inferUs);

  if (!curReplay) uno.printf("START,%d,ko\n", STATION_NUM);   // 무인 가동 때는 TFT를 건드리지 않음
  mode = M_QUIZ;
  tapToQuizMs = millis() - tTap;
  Serial.printf("[ACT]     TFT 퀴즈 시작 (태그 → 퀴즈 %lu ms)  → TFT에서 답 (또는 1/2/3)\n", (unsigned long)tapToQuizMs);
}

void onTap(const char* uid, bool fromSerial) { tapWith(uid, fromSerial, nullptr); }

void logLoop(char r, int y, CtsEvent e, uint32_t decUs, int failSafe, bool fromSerial) {
  float g, lo, hi; monitor.gap(g, lo, hi);
  // LOOP,ms,cycle,uid,station,dwell_min,order_k,prior_n,prior_correct,e,infer_us,tap_quiz_ms,result,y,n,gap,ci_hi,streak,led,event,decide_us,tap_decide_ms,fail_safe,input
  Serial.printf("LOOP,%lu,%lu,%s,ST%d,%.0f,%d,%d,%d,%.4f,%lu,%lu,%c,%d,%d,%.4f,%.4f,%d,%d,%s,%lu,%lu,%d,%s\n",
                (unsigned long)millis(), (unsigned long)cycles, curUid, STATION_NUM, curX.dwellMin, curX.orderK,
                curX.priorN, curX.priorCorrect, curE, (unsigned long)inferUs, (unsigned long)tapToQuizMs, r, y,
                monitor.n, g, hi, monitor.streak < monitor.confirm ? monitor.streak : monitor.confirm, monitor.hint ? 1 : 0,
                e == CTS_FLAG_ON ? "FLAG_ON" : (failSafe ? "FAILSAFE" : "-"), (unsigned long)decUs,
                (unsigned long)(millis() - tTap), failSafe, curReplay ? "replay" : (fromSerial ? "serial" : "tft"));
}

void onAnswer(char r, unsigned long ms1, bool fromSerial) {
  if (mode != M_QUIZ) { Serial.println("(퀴즈 중이 아님 — 먼저 카드를 태그하세요)"); return; }
  int y = (r == 'F') ? 1 : 0;
  uint32_t t1 = micros();
  CtsEvent e = monitor.update(y, curE);                   // ← 판정 (ESP32 안에서)
  if (e == CTS_FLAG_ON) ledSet(true);                     // ← 물리 출력
  uint32_t decUs = micros() - t1;
  if (e == CTS_FLAG_ON) { beep(988, 150); delay(170); beep(988, 150); }
  const char* w = r == 'F' ? "첫 시도 정답" : r == 'S' ? "두 번째에 정답" : "두 번 다 오답";
  Serial.printf("[ANSWER]  %s (y=%d)%s", w, y, fromSerial ? "  [시리얼 입력]" : "");
  if (ms1) Serial.printf(" · 첫 답까지 %.1f초", ms1 / 1000.0f);
  Serial.printf(" · 예상 %.0f%%\n", 100 * curE);
  printMon();
  if (e == CTS_FLAG_ON) Serial.printf("[ACT]     기준 충족 → LED ON  (답 → LED %lu us)\n", (unsigned long)decUs);
  printLed();
  Serial.printf("[TIME]    태그 → 판정 끝 %.1f초 (아이가 푸는 시간 포함)\n", (millis() - tTap) / 1000.0f);
  logLoop(r, y, e, decUs, 0, fromSerial);
  if (!fromSerial) uno.println("SAVED");
  mode = M_IDLE;
}

void onTimeout() {                                        // 페일세이프: 답이 없으면 판정에 넣지 않음
  if (mode != M_QUIZ) return;
  Serial.println("[ANSWER]  시간 초과 → 판정에 넣지 않음 (페일세이프: LED 상태 그대로)");
  logLoop('T', -1, CTS_NONE, 0, 1, false);
  mode = M_IDLE;
}

// ───────── 입력 처리 ─────────
void handleUno(char* m) {
  if (!strcmp(m, "READY") || !strcmp(m, "PONG")) {
    if (!unoOk) Serial.println("[UNO]     TFT 화면 연결됨");
    unoOk = true; unoMiss = 0;
    if (!strcmp(m, "READY")) uno.printf("CONF,%d,ko\n", STATION_NUM);
    return;
  }
  if (!strncmp(m, "ANS,", 4)) {                           // ANS,<qid>,<c1>,<c2>,<F|S|X>,<ms1>,<ms2>
    int q, c1, c2; char rr[2] = {0}; unsigned long ms1 = 0, ms2 = 0;
    if (sscanf(m + 4, "%d,%d,%d,%1[FSX],%lu,%lu", &q, &c1, &c2, rr, &ms1, &ms2) >= 4) { onAnswer(rr[0], ms1, false); unoBusyUntil = millis() + (rr[0] == 'X' ? 8200UL : 4700UL); }
    else err("uno_parse", m);
    return;
  }
  if (!strncmp(m, "TIMEOUT", 7)) { onTimeout(); return; }
  if (!strcmp(m, "IDLE")) { unoBusyUntil = 0; return; }   // TFT가 대기 화면으로 돌아옴
}

void readLines(Stream& s, char* buf, uint8_t& len, uint8_t cap, void (*fn)(char*)) {
  while (s.available()) {
    char c = s.read();
    if (c == '\r') continue;
    if (c == '\n') { buf[len] = 0; if (len) fn(buf); len = 0; }
    else if (len < cap - 1) buf[len++] = c;
    else len = 0;
  }
}

void help() {
  Serial.println(" 명령: 1/2/3 답 · t 카드 없이 태그 · r 다시(미리 불러오기) · z 다시(빈 상태) · s 상태 · h 도움말");
  Serial.println("       f,탐험분,순서,앞선답수,앞선정답수,늦은오후,주말,기록번호 = 무인 가동용 재생 태그");
}
void status() {
  Serial.printf("[STATUS]  RC522 %s · TFT(Uno) %s · 루프 %lu · 오류 %lu · RC522 재시작 %lu · 켜진 지 %lu초\n",
                rfidOk ? "정상" : "응답 없음", unoOk ? "연결" : "응답 없음", (unsigned long)cycles,
                (unsigned long)errors, (unsigned long)rfidReinits, (unsigned long)(millis() / 1000));
  printMon(); printLed(); heartbeat();
}
void handleSerial(char* m) {
  if (!strcmp(m, "1")) onAnswer('F', 0, true);
  else if (!strcmp(m, "2")) onAnswer('S', 0, true);
  else if (!strcmp(m, "3")) onAnswer('X', 0, true);
  else if (!strcmp(m, "t") || !strcmp(m, "T")) onTap("SERIAL01", true);
  else if (!strncmp(m, "f,", 2)) {                         // 무인 가동: f,탐험분,순서,앞선답수,앞선정답수,늦은오후,주말,기록번호
    CtsFeatures f; f.station = STATION_NUM; char cid[24] = "REPLAY";
    if (sscanf(m + 2, "%f,%d,%d,%d,%d,%d,%23s", &f.dwellMin, &f.orderK, &f.priorN, &f.priorCorrect, &f.late, &f.weekend, cid) >= 6)
      tapWith(cid, true, &f);
    else err("replay_parse", m);
  }
  else if (!strcmp(m, "r") || !strcmp(m, "R")) { mode = M_IDLE; Serial.println("\n[RESET]   다시 찍기 (미리 불러오기)"); resetDay(true); }
  else if (!strcmp(m, "z") || !strcmp(m, "Z")) { mode = M_IDLE; Serial.println("\n[RESET]   빈 상태로 다시"); resetDay(false); }
  else if (!strcmp(m, "s") || !strcmp(m, "S")) status();
  else if (!strcmp(m, "h") || !strcmp(m, "H")) help();
}

void rfidInit() {
  rfid.gain = RFID_GAIN;
  rfidOk = rfid.begin();
  if (rfidOk) Serial.printf("[RFID]    RC522 정상: 버전 0x%02X%s, SPI %lu kHz\n", rfid.version,
                            rfid.isClone() ? " (호환 칩)" : "", (unsigned long)(rfid.hz / 1000));
  else { Serial.println("[RFID]    RC522 응답 없음 → 배선 확인 (SDA D5, SCK D18, MOSI D23, MISO D19, RST D22, 3.3V)"); err("rfid_init", "no_response"); }
}

void pollCard() {
  uint8_t raw[10], sak;
  uint8_t n = rfid.readUid(raw, sak);
  if (!n) return;
  char uid[21]; uint8_t k = 0;
  const char* hx = "0123456789ABCDEF";
  for (uint8_t i = 0; i < n && k < 20; i++) { uid[k++] = hx[raw[i] >> 4]; uid[k++] = hx[raw[i] & 0x0F]; }
  uid[k] = 0;
  if (!strcmp(uid, lastUid) && millis() - lastUidAt < 3000) return;    // 같은 카드 3초 안 = 한 번
  strcpy(lastUid, uid); lastUidAt = millis();
  onTap(uid, false);
}

// ───────── setup / loop ─────────
void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT); ledSet(false);
#if USE_BUZZER
  pinMode(PIN_BUZZ, OUTPUT);
#endif
  uno.begin(9600, SERIAL_8N1, PIN_UNO_RX, PIN_UNO_TX);
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  delay(300);
  Serial.println();
  Serial.println("============================================================");
  Serial.printf(" Chase the Star · ST%d 스테이션 (ESP32 온디바이스 추론 · 오프라인)\n", STATION_NUM);
  Serial.println(" 모델: 로지스틱 회귀 v3, 입력 10개, 가중치 44바이트 — 이 ESP32 안에서 계산");
  Serial.println(" 데이터: 시뮬레이션 (실제 어린이 데이터 아님)");
  Serial.println("============================================================");
  help();
  Serial.printf("BOOT,%lu,ST%d,reset_reason=%d\n", (unsigned long)millis(), STATION_NUM, (int)esp_reset_reason());
  rfidInit();
  resetDay(PRELOAD);
  uno.println("PING");
  tHb = millis();
}

void loop() {
  readLines(uno, ubuf, ulen, sizeof(ubuf), handleUno);
  readLines(Serial, sbuf, slen, sizeof(sbuf), handleSerial);
  uint32_t now = millis();
  if (now - tCheck >= 5000) {                             // RC522가 멈췄으면 다시 깨움
    tCheck = now;
    if (!rfid.alive()) { rfidReinits++; err("rfid_stalled", "reinit"); rfidInit(); }
  }
  if (now - tPing >= 10000) {                             // TFT(Uno) 살아 있는지
    tPing = now;
    if (unoMiss >= 3 && unoOk) { unoOk = false; err("uno_silent", "no_pong_30s"); }
    unoMiss++; uno.println("PING");
  }
  if (now - tHb >= HB_EVERY_MS) { tHb = now; heartbeat(); }
  if (mode == M_QUIZ && now - tTap > 90000) {             // Uno가 TIMEOUT을 못 보냈을 때
    Serial.println("[ANSWER]  90초 동안 답 없음 → 대기로 (페일세이프)");
    logLoop('T', -1, CTS_NONE, 0, 1, false);
    mode = M_IDLE;
  }
  pollCard();
}
