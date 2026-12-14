/*
  SangSang Launchpad — 스테이션 허브 (ESP32 DevKit V1)

  역할: RC522로 카드를 읽고, 서버와 Wi-Fi로 통신하고, Uno(TFT 화면)에 지시를 보내요.
  - 카드는 Uno 화면이 대기(IDLE) 상태일 때만 받아요.
  - 서버가 2.5초 안에 응답하지 않으면 오프라인 모드로 퀴즈를 진행하고,
    결과는 플래시(LittleFS)에 저장했다가 연결되면 다시 보내요.

  배선 (회로도 v1)
    RC522  SDA=5 SCK=18 MOSI=23 MISO=19 RST=22 3.3V GND
    Uno    GPIO17(TX2) → Uno A5 (직접)
           GPIO16(RX2) ← 1kΩ ← Uno D11,  GPIO16–GND 사이 2kΩ (5V를 3.3V로 낮춤)
           GND ↔ Uno GND (공통 GND 필수)
    부저   GPIO25 (선택)

  필요한 라이브러리: ArduinoJson (v7)
  RC522는 rc522_lite.h (같은 폴더)로 직접 제어 — 정품·OEM 복제 칩 모두 지원, MFRC522 라이브러리 불필요
  보드: esp32 by Espressif (2.x 또는 3.x), 보드 선택 "ESP32 Dev Module"

  서버 API
    GET  /api/station/hello?station=ST1&queue=N&rfid=0x12@1000kHz   → {lang, qid, now}
    POST /api/station/tag     {station, uid}       → {status: quiz|already|unreg, qid, lang, now}
    POST /api/station/answer  {station, uid, qid, c1, c2, result, ms1, ms2, ts, offline}
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <SPI.h>
#include "rc522_lite.h"
#include <LittleFS.h>
#include <ArduinoJson.h>
#include "config.h"

#define PIN_SS   5
#define PIN_SCK  18
#define PIN_MISO 19
#define PIN_MOSI 23
#define PIN_RST  22
#define PIN_UNO_RX 16
#define PIN_UNO_TX 17
#define PIN_BUZZ 25

RC522Lite rfid(PIN_SS, PIN_RST);
HardwareSerial& uno = Serial2;

// ───────── 시간 설정(ms) ─────────
const uint32_t HTTP_TIMEOUT   = 2500;
const uint32_t SAME_CARD_MS   = 5000;
const uint32_t PING_EVERY     = 5000;
const uint32_t HELLO_EVERY    = 15000;
const uint32_t FLUSH_EVERY    = 20000;
const uint32_t RFID_CHECK     = 5000;
const uint32_t QUIZ_MAX_MS    = 90000;   // Uno가 IDLE을 안 보내도 이 시간이 지나면 대기로
const uint32_t SHOW_MAX_MS    = 15000;

enum HubState : uint8_t { H_UNO_WAIT, H_IDLE, H_QUIZ, H_SHOW };
HubState hub = H_UNO_WAIT;
uint32_t hubAt = 0;

String lang = "ko";
int qid = STATION_QID;
String curUid = "";
bool curOffline = false;
String lastUid = ""; uint32_t lastUidAt = 0;
bool unoAlive = false; uint8_t pingMiss = 0;
bool netShown = false, netState = false;
long epochOffset = 0;                    // 서버 시각 - millis()/1000
uint32_t tPing = 0, tHello = 0, tFlush = 0, tRfid = 0;

const char* QFILE = "/queue.txt";

// ═════════ 유틸 ═════════
void setHub(HubState s) { hub = s; hubAt = millis(); }
void beep(int f, int ms) {
#if USE_BUZZER
  tone(PIN_BUZZ, f, ms);
#endif
}
void toUno(const String& s) { uno.print(s); uno.print('\n'); Serial.print("→UNO "); Serial.println(s); }
long nowEpoch() { return epochOffset ? epochOffset + (long)(millis() / 1000) : 0; }
void syncTime(JsonDocument& d) { if (d["now"].is<long>()) epochOffset = d["now"].as<long>() - (long)(millis() / 1000); }

void showNet(bool ok) {
  if (!netShown || ok != netState) { netShown = true; netState = ok; toUno(String("NET,") + (ok ? "1" : "0")); }
}

String uidHex(const uint8_t* u, uint8_t n) {
  const char* hx = "0123456789ABCDEF";
  String s;
  for (uint8_t i = 0; i < n; i++) { s += hx[u[i] >> 4]; s += hx[u[i] & 0x0F]; }
  return s;
}
String rfidInfo() {
  if (!rfid.hz) return "FAIL";
  char b[24]; snprintf(b, sizeof(b), "0x%02X@%lukHz", rfid.version, (unsigned long)(rfid.hz / 1000));
  return String(b);
}

// ═════════ HTTP ═════════
int httpPost(const String& path, const String& body, JsonDocument* out) {
  if (WiFi.status() != WL_CONNECTED) return -1;
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT);
  http.setConnectTimeout(HTTP_TIMEOUT);
  if (!http.begin(String(SERVER_URL) + path)) return -1;
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  if (code > 0 && out) deserializeJson(*out, http.getString());
  http.end();
  return code;
}
int httpGet(const String& path, JsonDocument* out) {
  if (WiFi.status() != WL_CONNECTED) return -1;
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT);
  http.setConnectTimeout(HTTP_TIMEOUT);
  if (!http.begin(String(SERVER_URL) + path)) return -1;
  int code = http.GET();
  if (code > 0 && out) deserializeJson(*out, http.getString());
  http.end();
  return code;
}

// ═════════ 오프라인 큐 (LittleFS) ═════════
int queueCount() {
  File f = LittleFS.open(QFILE, "r"); if (!f) return 0;
  int n = 0; while (f.available()) if (f.read() == '\n') n++;
  f.close(); return n;
}
void enqueue(const String& body) {
  File f = LittleFS.open(QFILE, "a");
  if (f) { f.print(body); f.print('\n'); f.close(); }
  Serial.println("queued: " + body);
}
void flushQueue() {
  if (WiFi.status() != WL_CONNECTED || !LittleFS.exists(QFILE)) return;
  File f = LittleFS.open(QFILE, "r"); if (!f) return;
  String keep; int sent = 0;
  while (f.available()) {
    String line = f.readStringUntil('\n'); line.trim();
    if (!line.length()) continue;
    int code = httpPost("/api/station/answer", line, nullptr);
    if (code >= 200 && code < 500) sent++;      // 4xx = 서버가 거절(중복 등) → 다시 보내지 않음
    else keep += line + "\n";
  }
  f.close();
  if (keep.length()) { File w = LittleFS.open(QFILE, "w"); w.print(keep); w.close(); }
  else LittleFS.remove(QFILE);
  if (sent) Serial.printf("queue flushed: %d\n", sent);
}

// ═════════ 서버 대화 ═════════
void hello() {
  JsonDocument d;
  int code = httpGet(String("/api/station/hello?station=") + STATION_ID + "&queue=" + queueCount() + "&rfid=" + rfidInfo(), &d);
  bool ok = (code == 200);
  showNet(ok);
  if (!ok) return;
  syncTime(d);
  String l = d["lang"] | "ko";
  int q = d["qid"] | STATION_QID;
  if (l != lang || q != qid) {
    lang = l; qid = q;
    if (unoAlive) toUno(String("CONF,") + qid + "," + lang);
  }
}

void onCard(const String& uid) {
  Serial.println("card " + uid);
  beep(1568, 70);
  toUno("READ");
  JsonDocument d;
  String body = String("{\"station\":\"") + STATION_ID + "\",\"uid\":\"" + uid + "\"}";
  int code = httpPost("/api/station/tag", body, &d);
  showNet(code > 0);
  curUid = uid; curOffline = false;
  if (code == 200) {
    syncTime(d);
    String st = d["status"] | "";
    if (d["lang"].is<const char*>()) lang = d["lang"].as<String>();
    if (st == "quiz") {
      int q = d["qid"] | qid;
      toUno(String("START,") + q + "," + lang);
      setHub(H_QUIZ);
      return;
    }
    if (st == "already") { toUno("ALREADY"); beep(880, 120); setHub(H_SHOW); return; }
    if (st == "unreg")   { toUno("UNREG");   beep(330, 200); setHub(H_SHOW); return; }
  }
  // 서버 응답 없음 → 오프라인으로 진행 (등록/중복 확인은 나중에 서버가 함)
  curOffline = true;
  toUno(String("START,") + qid + "," + lang);
  setHub(H_QUIZ);
}

void onAnswer(char* p) {
  // p = "<qid>,<c1>,<c2>,<R>,<ms1>,<ms2>"
  int q = 0, c1 = -1, c2 = -1; char r = 'X'; unsigned long ms1 = 0, ms2 = 0;
  char rr[2] = {0};
  if (sscanf(p, "%d,%d,%d,%1[FSX],%lu,%lu", &q, &c1, &c2, rr, &ms1, &ms2) < 4) return;
  r = rr[0];
  if (r == 'X') beep(330, 160); else { beep(1046, 80); delay(90); beep(1568, 120); }
  JsonDocument d;
  d["station"] = STATION_ID; d["uid"] = curUid; d["qid"] = q;
  d["c1"] = c1; d["c2"] = c2; d["result"] = String(r);
  d["ms1"] = ms1; d["ms2"] = ms2; d["ts"] = nowEpoch(); d["offline"] = curOffline;
  String body; serializeJson(d, body);
  int code = curOffline ? -1 : httpPost("/api/station/answer", body, nullptr);
  if (code < 200 || code >= 500) enqueue(body);
  showNet(code > 0);
  toUno("SAVED");
  setHub(H_SHOW);
}

void onTimeout(char* p) {
  JsonDocument d;
  d["station"] = STATION_ID; d["uid"] = curUid; d["qid"] = atoi(p); d["result"] = "T"; d["ts"] = nowEpoch();
  String body; serializeJson(d, body);
  if (!curOffline) httpPost("/api/station/answer", body, nullptr);   // 기록용, 실패해도 무시
  setHub(H_SHOW);
}

// ═════════ Uno 수신 ═════════
char ubuf[64]; uint8_t ulen = 0;
void handleUno(char* m) {
  Serial.print("←UNO "); Serial.println(m);
  unoAlive = true; pingMiss = 0;
  if (!strcmp(m, "PONG")) return;
  if (!strcmp(m, "READY")) {
    toUno(String("CONF,") + qid + "," + lang);
    netShown = false; showNet(WiFi.status() == WL_CONNECTED);
    setHub(H_IDLE); return;
  }
  if (!strcmp(m, "IDLE")) { if (hub != H_QUIZ) setHub(H_IDLE); return; }
  if (!strncmp(m, "ANS,", 4)) { if (hub == H_QUIZ) onAnswer(m + 4); return; }
  if (!strncmp(m, "TIMEOUT,", 8)) { if (hub == H_QUIZ) onTimeout(m + 8); return; }
}
void pollUno() {
  while (uno.available()) {
    char c = uno.read();
    if (c == '\r') continue;
    if (c == '\n') { ubuf[ulen] = 0; if (ulen) handleUno(ubuf); ulen = 0; }
    else if (ulen < sizeof(ubuf) - 1) ubuf[ulen++] = c;
    else ulen = 0;
  }
}

// ═════════ RFID ═════════
void rfidInit() {
  // 강제 재시작 + SPI 속도 자동 선택(1MHz→400k→100k) + 감도 최대, 최대 3번 시도
  rfid.gain = RFID_GAIN;
  if (rfid.begin())
    Serial.printf("RC522 OK: 버전 0x%02X%s, SPI %lu kHz (시도 %d)\n", rfid.version,
                  rfid.isClone() ? " (호환/복제 칩)" : "", (unsigned long)(rfid.hz / 1000), (int)rfid.attempts);
  else
    Serial.println("RC522 응답 없음: 핀 납땜, 3.3V/GND, MOSI↔MISO, 점퍼선 길이 확인");
}
void checkRfid() {
  if (!rfid.alive()) { Serial.println("RC522 멈춤 감지 → 재초기화"); rfidInit(); }
}
void pollCard() {
  uint8_t raw[10], sak;
  uint8_t n = rfid.readUid(raw, sak);
  if (!n) return;
  String uid = uidHex(raw, n);
  uint32_t now = millis();
  if (uid == lastUid && now - lastUidAt < SAME_CARD_MS) return;
  lastUid = uid; lastUidAt = now;
  if (hub != H_IDLE || !unoAlive) { Serial.println("busy, card ignored"); return; }
  onCard(uid);
}

// ═════════ setup / loop ═════════
void setup() {
  Serial.begin(115200);
  uno.begin(9600, SERIAL_8N1, PIN_UNO_RX, PIN_UNO_TX);
#if USE_BUZZER
  pinMode(PIN_BUZZ, OUTPUT);
#endif
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
  rfidInit();
  if (!LittleFS.begin(true)) Serial.println("LittleFS 실패");
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("Station %s 시작, 큐 %d건\n", STATION_ID, queueCount());
  toUno(String("CONF,") + qid + "," + lang);   // Uno가 먼저 켜져 있었을 때 대비
  toUno("PING");
  tHello = millis() - HELLO_EVERY + 3000;      // 3초 뒤 첫 hello
}

void loop() {
  uint32_t now = millis();
  pollUno();

  if (now - tPing >= PING_EVERY) {
    tPing = now;
    if (pingMiss < 250) pingMiss++;
    if (pingMiss > 3 && unoAlive) { unoAlive = false; Serial.println("Uno 응답 없음"); setHub(H_UNO_WAIT); }
    toUno("PING");
  }
  if (now - tHello >= HELLO_EVERY && hub == H_IDLE) { tHello = now; hello(); }
  if (now - tFlush >= FLUSH_EVERY && hub == H_IDLE) { tFlush = now; flushQueue(); }
  if (now - tRfid >= RFID_CHECK) { tRfid = now; checkRfid(); }

  if (hub == H_UNO_WAIT && unoAlive) setHub(H_IDLE);
  if (hub == H_QUIZ && now - hubAt > QUIZ_MAX_MS) setHub(H_IDLE);
  if (hub == H_SHOW && now - hubAt > SHOW_MAX_MS) setHub(H_IDLE);
  if (WiFi.status() != WL_CONNECTED && netState) showNet(false);

  pollCard();
}
