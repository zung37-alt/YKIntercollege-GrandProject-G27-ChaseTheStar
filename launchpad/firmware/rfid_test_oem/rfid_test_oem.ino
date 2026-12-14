/*
  RC522 OEM(복제 칩) 진단 + 카드 읽기 테스트 — 라이브러리 없이 직접 제어
  스테이션 ESP32와 입구·퇴장 Uno 겸용 (회로도 v1.1 핀)

    ESP32 : SDA=5  SCK=18 MOSI=23 MISO=19 RST=22
    Uno   : SDA=10 SCK=13 MOSI=11 MISO=12 RST=9
    RC522 전원은 반드시 3.3V

  하는 일
    1) RST 핀으로 리더를 강제로 재시작
    2) SPI 속도를 4MHz → 1MHz → 400kHz → 100kHz 로 낮춰 가며
       버전 읽기 + 레지스터 쓰기/읽기 검사 → 안정적으로 되는 가장 빠른 속도 선택
    3) 그 속도로 카드 읽기 (4바이트·7바이트 UID 모두)

  시리얼 모니터 115200, 줄 끝 "새 줄"
    p = 다시 진단   g = 안테나 감도 바꾸기   w = 깨우기 방식 바꾸기(REQA/WUPA)   h = 도움말

  라이브러리 필요 없음 (SPI만 사용)
*/
#include <SPI.h>

#if defined(ESP32)
  #define BOARD_NAME "ESP32 (스테이션)"
  #define PIN_SS   5
  #define PIN_RST  22
  #define PIN_SCK  18
  #define PIN_MISO 19
  #define PIN_MOSI 23
#else
  #define BOARD_NAME "Arduino Uno (입구·퇴장)"
  #define PIN_SS   10
  #define PIN_RST  9
#endif

// ───────── RC522 레지스터 ─────────
enum : uint8_t {
  CommandReg = 0x01, ComIEnReg = 0x02, ComIrqReg = 0x04, DivIrqReg = 0x05, ErrorReg = 0x06,
  FIFODataReg = 0x09, FIFOLevelReg = 0x0A, ControlReg = 0x0C, BitFramingReg = 0x0D, CollReg = 0x0E,
  ModeReg = 0x11, TxModeReg = 0x12, RxModeReg = 0x13, TxControlReg = 0x14, TxASKReg = 0x15,
  ModWidthReg = 0x24, RFCfgReg = 0x26, TModeReg = 0x2A, TPrescalerReg = 0x2B,
  TReloadRegH = 0x2C, TReloadRegL = 0x2D, VersionReg = 0x37
};
enum : uint8_t { CMD_IDLE = 0x00, CMD_TRANSCEIVE = 0x0C, CMD_SOFTRESET = 0x0F };

const uint32_t SPEEDS[] = { 4000000UL, 1000000UL, 400000UL, 100000UL };
const uint8_t GAINS[] = { 0x40, 0x50, 0x60, 0x70 };            // 33, 38, 43, 48 dB
const char* const GAIN_NAME[] = { "33dB(기본)", "38dB", "43dB", "48dB(최대)" };

uint32_t spiHz = 0;          // 선택된 속도 (0 = 못 찾음)
uint8_t gainIdx = 3;
bool useWupa = false;        // false: REQA(카드를 떼었다 대야 다시 읽음), true: WUPA(대고 있으면 계속 읽음)
unsigned long readCount = 0;

// ═════════ 저수준 SPI ═════════
void wr(uint8_t reg, uint8_t v) {
  SPI.beginTransaction(SPISettings(spiHz ? spiHz : 100000UL, MSBFIRST, SPI_MODE0));
  digitalWrite(PIN_SS, LOW);
  SPI.transfer((reg << 1) & 0x7E);
  SPI.transfer(v);
  digitalWrite(PIN_SS, HIGH);
  SPI.endTransaction();
}
uint8_t rd(uint8_t reg) {
  SPI.beginTransaction(SPISettings(spiHz ? spiHz : 100000UL, MSBFIRST, SPI_MODE0));
  digitalWrite(PIN_SS, LOW);
  SPI.transfer(0x80 | ((reg << 1) & 0x7E));
  uint8_t v = SPI.transfer(0);
  digitalWrite(PIN_SS, HIGH);
  SPI.endTransaction();
  return v;
}
void setBits(uint8_t reg, uint8_t m) { wr(reg, rd(reg) | m); }
void clrBits(uint8_t reg, uint8_t m) { wr(reg, rd(reg) & ~m); }

// ═════════ 초기화 ═════════
void hardReset() {
  pinMode(PIN_RST, OUTPUT);
  digitalWrite(PIN_RST, LOW);  delay(10);
  digitalWrite(PIN_RST, HIGH); delay(60);     // 복제 칩은 깨어나는 데 더 오래 걸리기도 해요
}

void chipInit() {
  hardReset();
  wr(CommandReg, CMD_SOFTRESET); delay(60);
  wr(TxModeReg, 0x00); wr(RxModeReg, 0x00); wr(ModWidthReg, 0x26);
  wr(TModeReg, 0x80); wr(TPrescalerReg, 0xA9);   // 타이머 약 25ms
  wr(TReloadRegH, 0x03); wr(TReloadRegL, 0xE8);
  wr(TxASKReg, 0x40);                             // 100% ASK
  wr(ModeReg, 0x3D);                              // CRC 초기값 0x6363
  wr(RFCfgReg, GAINS[gainIdx]);
  setBits(TxControlReg, 0x03);                    // 안테나 켜기
}

// 이 속도에서 SPI가 믿을 만한지: 버전 3번 일치 + 레지스터 쓰기/읽기 4패턴
bool spiOk(uint32_t hz, uint8_t& ver) {
  spiHz = hz;
  hardReset();
  ver = rd(VersionReg);
  if (ver == 0x00 || ver == 0xFF) return false;
  for (int i = 0; i < 3; i++) if (rd(VersionReg) != ver) return false;
  const uint8_t pat[] = { 0x5A, 0xA5, 0x00, 0xFF };
  for (uint8_t p : pat) { wr(TReloadRegL, p); if (rd(TReloadRegL) != p) return false; }
  return true;
}

const char* verName(uint8_t v) {
  switch (v) {
    case 0x91: return "정품 MFRC522 v1.0";
    case 0x92: return "정품 MFRC522 v2.0";
    case 0x88: return "FM17522 (호환 칩)";
    case 0x12: return "OEM 복제 칩";
    case 0xB2: return "FM17550 (호환 칩)";
    default:   return "알 수 없는 칩";
  }
}

void probe() {
  Serial.println(F("\n[진단] SPI 속도별 검사 (카드는 치워 두세요)"));
  uint32_t found = 0; uint8_t foundVer = 0;
  for (uint32_t hz : SPEEDS) {
    uint8_t v;
    bool ok = spiOk(hz, v);
    Serial.print(F("  ")); Serial.print(hz / 1000); Serial.print(F(" kHz  버전 0x"));
    if (v < 0x10) Serial.print('0');
    Serial.print(v, HEX);
    Serial.println(ok ? F("  → 통신 정상") : F("  → 실패"));
    if (ok && !found) { found = hz; foundVer = v; }
  }
  spiHz = found;
  if (!found) {
    Serial.println(F("\n어떤 속도에서도 통신이 안 돼요. 소프트웨어 문제가 아니라 배선·모듈 문제예요."));
    Serial.println(F("  1) RC522 핀 8개가 납땜됐는지 (꽂기만 하면 접촉 불량)"));
    Serial.println(F("  2) 3.3V·GND, MOSI↔MISO 바뀜, SDA·RST 핀 번호"));
    Serial.println(F("  3) 점퍼선을 15cm 이하로 짧게"));
    Serial.println(F("  4) 5V에 꽂은 적이 있으면 모듈 교체"));
    return;
  }
  Serial.print(F("\n선택: ")); Serial.print(found / 1000); Serial.print(F(" kHz · "));
  Serial.println(verName(foundVer));
  if (found < 4000000UL) {
    Serial.println(F("※ 4MHz(MFRC522 라이브러리 기본 속도)에서는 안 돼요."));
    Serial.println(F("  → 본 펌웨어도 이 속도를 쓰도록 바꿔야 해요. 결과를 알려주세요."));
  }
  chipInit();
  Serial.print(F("안테나 감도 ")); Serial.print(GAIN_NAME[gainIdx]);
  Serial.print(F(" · 깨우기 ")); Serial.println(useWupa ? F("WUPA") : F("REQA"));
  Serial.println(F("카드를 대 보세요."));
}

// ═════════ ISO14443A 통신 ═════════
// 반환: 0 성공, 1 응답 없음(시간 초과), 2 통신 오류, 3 충돌(카드 여러 장)
uint8_t transceive(const uint8_t* send, uint8_t sendLen, uint8_t* back, uint8_t& backLen, uint8_t txBits = 0) {
  wr(CommandReg, CMD_IDLE);
  wr(ComIrqReg, 0x7F);
  wr(FIFOLevelReg, 0x80);
  for (uint8_t i = 0; i < sendLen; i++) wr(FIFODataReg, send[i]);
  wr(BitFramingReg, txBits);
  wr(CommandReg, CMD_TRANSCEIVE);
  setBits(BitFramingReg, 0x80);                   // 전송 시작
  unsigned long t0 = millis();
  while (true) {
    uint8_t n = rd(ComIrqReg);
    if (n & 0x30) break;                          // 수신 완료
    if (n & 0x01) return 1;                       // 칩 타이머 시간 초과
    if (millis() - t0 > 40) return 1;
  }
  uint8_t err = rd(ErrorReg);
  if (err & 0x13) return 2;
  if (err & 0x08) return 3;
  uint8_t n = rd(FIFOLevelReg);
  if (n > backLen) return 2;
  backLen = n;
  for (uint8_t i = 0; i < n; i++) back[i] = rd(FIFODataReg);
  return 0;
}

void crcA(const uint8_t* d, uint8_t n, uint8_t* out) {
  uint16_t crc = 0x6363;
  for (uint8_t i = 0; i < n; i++) {
    uint8_t b = d[i] ^ (uint8_t)(crc & 0xFF);
    b ^= (uint8_t)(b << 4);
    crc = (crc >> 8) ^ ((uint16_t)b << 8) ^ ((uint16_t)b << 3) ^ ((uint16_t)b >> 4);
  }
  out[0] = crc & 0xFF; out[1] = crc >> 8;
}

// 카드 UID 읽기. 반환 UID 길이(0 = 카드 없음/실패), sak 함께 반환
uint8_t readUid(uint8_t* uid, uint8_t& sak, uint8_t& why) {
  clrBits(CollReg, 0x80);
  uint8_t cmd = useWupa ? 0x52 : 0x26, atqa[2], len = 2;
  why = transceive(&cmd, 1, atqa, len, 0x07);    // 7비트 짧은 프레임
  if (why || len != 2) return 0;

  uint8_t uidLen = 0;
  const uint8_t SEL[] = { 0x93, 0x95, 0x97 };
  for (uint8_t lv = 0; lv < 3; lv++) {
    uint8_t ac[2] = { SEL[lv], 0x20 }, r[5]; len = 5;
    why = transceive(ac, 2, r, len);
    if (why || len != 5) { if (!why) why = 2; return 0; }
    if ((r[0] ^ r[1] ^ r[2] ^ r[3]) != r[4]) { why = 2; return 0; }   // BCC 확인
    uint8_t sel[9] = { SEL[lv], 0x70, r[0], r[1], r[2], r[3], r[4] };
    crcA(sel, 7, sel + 7);
    uint8_t s[3]; len = 3;
    why = transceive(sel, 9, s, len);
    if (why || len != 3) { if (!why) why = 2; return 0; }
    sak = s[0];
    if (r[0] == 0x88) { for (uint8_t i = 1; i < 4; i++) uid[uidLen++] = r[i]; }   // 다음 단계 있음
    else { for (uint8_t i = 0; i < 4; i++) uid[uidLen++] = r[i]; }
    if (!(sak & 0x04)) break;                     // UID 완료
  }
  uint8_t halt[4] = { 0x50, 0x00 }; crcA(halt, 2, halt + 2);
  uint8_t dummy[4], dl = 4; transceive(halt, 4, dummy, dl);   // 카드 재우기 (응답 없음이 정상)
  return uidLen;
}

const char* cardType(uint8_t sak) {
  switch (sak & 0x7F) {
    case 0x08: return "MIFARE Classic 1K";
    case 0x18: return "MIFARE Classic 4K";
    case 0x09: return "MIFARE Mini";
    case 0x00: return "MIFARE Ultralight / NTAG";
    case 0x20: return "ISO 14443-4 (교통카드·IC카드 등)";
    default:   return "기타";
  }
}

// ═════════ 메인 ═════════
void help() {
  Serial.println(F("\n명령: p = 다시 진단, g = 안테나 감도 바꾸기, w = REQA/WUPA 바꾸기, h = 도움말"));
}

void setup() {
  Serial.begin(115200);
  delay(300);
  pinMode(PIN_SS, OUTPUT); digitalWrite(PIN_SS, HIGH);
#if defined(ESP32)
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_SS);
#else
  SPI.begin();
#endif
  Serial.println(F("\n===== RC522 OEM 진단 테스트 ====="));
  Serial.print(F("보드: ")); Serial.println(F(BOARD_NAME));
  probe();
  help();
}

unsigned long lastFail = 0, tHealth = 0;
uint8_t lastUid[10], lastLen = 0; unsigned long lastAt = 0;

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'p') probe();
    else if (c == 'g') { gainIdx = (gainIdx + 1) % 4; if (spiHz) wr(RFCfgReg, GAINS[gainIdx]);
                         Serial.print(F("\n안테나 감도: ")); Serial.println(GAIN_NAME[gainIdx]); }
    else if (c == 'w') { useWupa = !useWupa; Serial.print(F("\n깨우기 방식: ")); Serial.println(useWupa ? F("WUPA (대고 있으면 계속 읽음)") : F("REQA (떼었다 대야 다시 읽음)")); }
    else if (c == 'h') help();
  }
  if (!spiHz) return;

  // 10초마다 리더 상태 확인 (선이 빠지면 알려 줌)
  if (millis() - tHealth > 10000) {
    tHealth = millis();
    uint8_t v = rd(VersionReg);
    if (v == 0x00 || v == 0xFF) { Serial.println(F("\n리더 응답이 끊겼어요. 다시 진단할게요.")); probe(); return; }
  }

  uint8_t uid[10], sak = 0, why = 0;
  uint8_t n = readUid(uid, sak, why);
  if (!n) {
    if (why == 2 || why == 3) {                  // 중간에 실패하면 카드가 멈춘 상태로 남아서 안테나를 껐다 켜요
      clrBits(TxControlReg, 0x03); delay(5); setBits(TxControlReg, 0x03);
    }
    // 카드는 감지됐는데 UID를 못 읽은 경우만 알려 줌 (1초에 한 번)
    if ((why == 2 || why == 3) && millis() - lastFail > 1000) {
      lastFail = millis();
      Serial.println(why == 3 ? F("카드가 여러 장 겹쳐 있어요. 한 장만 대 주세요.")
                              : F("카드는 감지됐는데 읽기 실패 → 조금 더 가까이, 또는 g로 감도 조절"));
    }
    delay(30);
    return;
  }
  bool same = (n == lastLen && !memcmp(uid, lastUid, n) && millis() - lastAt < 1500);
  lastAt = millis();
  if (same && useWupa) return;                   // WUPA 모드에서 같은 카드 반복 출력 방지
  memcpy(lastUid, uid, n); lastLen = n;
  readCount++;
  Serial.print(F("\n#")); Serial.print(readCount); Serial.print(F("  UID "));
  for (uint8_t i = 0; i < n; i++) { if (uid[i] < 0x10) Serial.print('0'); Serial.print(uid[i], HEX); }
  Serial.print(F("  (")); Serial.print(n); Serial.print(F("바이트)  ")); Serial.println(cardType(sak));
  Serial.print(F("   SPI ")); Serial.print(spiHz / 1000); Serial.print(F(" kHz · 감도 ")); Serial.println(GAIN_NAME[gainIdx]);
}
