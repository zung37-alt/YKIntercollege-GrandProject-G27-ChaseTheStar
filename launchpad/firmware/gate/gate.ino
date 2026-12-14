/*
  SangSang Launchpad — 입구·퇴장 리더 (Arduino Uno + RC522, PC에 USB 연결)

  카드를 읽어서 PC 서버로 보내기만 해요. 입장/퇴장 판단은 서버가 해요.
    부팅:  HELLO,GATE,<GATE_ID>,<fw>
           LOG,RC522,<버전>,<SPI kHz>,<감도>     (실패 시 LOG,RC522_FAIL)
    태그:  TAG,<UID 16진수 대문자>
  PC → 명령 (시리얼 모니터에서도 입력 가능, 줄 끝 "새 줄")
    PING      → PONG,<GATE_ID>
    STATUS    → 리더 상태 다시 출력
    GAIN,0~3  → 안테나 감도 바꾸기 (0=33dB … 3=48dB, rfid_test_oem 의 g 와 같은 단계)
    DEBUG     → 사람이 읽기 쉬운 진단 출력 켜기/끄기
  같은 카드는 3초 안에 다시 읽혀도 한 번만 보내요.

  배선: RC522 SDA=D10 SCK=D13 MOSI=D11 MISO=D12 RST=D9 3.3V GND   (5V 금지)
  라이브러리 필요 없음 — rc522_lite.h (같은 폴더)가 정품·OEM 복제 칩을 모두 처리해요.
  ※ 시리얼 모니터는 115200 으로 여세요. 서버를 켤 때는 시리얼 모니터를 닫아야 해요(포트를 한 프로그램만 쓸 수 있음).
*/
#include <SPI.h>
#include "rc522_lite.h"

// 0 = 입구·퇴장 겸용(리더 1대), 1 = 입구 전용, 2 = 퇴장 전용
#define GATE_ID 0
// 안테나 감도: rfid_test_oem 에서 카드가 잘 읽힌 단계로 맞추세요 (0=33dB 1=38dB 2=43dB 3=48dB)
#define GATE_GAIN 0
// 1 = 켤 때부터 진단 출력 (DEBUG 명령으로도 켜고 끌 수 있어요)
#define GATE_DEBUG 0
#define FW "gate-1.2"

#define PIN_SS  10
#define PIN_RST 9

RC522Lite rfid(PIN_SS, PIN_RST);

const unsigned long SAME_CARD_MS = 3000;
const unsigned long CHECK_EVERY  = 5000;
const char* const GAIN_DB[4] = { "33dB", "38dB", "43dB", "48dB" };
char lastUid[21] = "";
unsigned long lastAt = 0, tCheck = 0, tDbg = 0, errCount = 0;
bool dbg = GATE_DEBUG;
char cmd[16]; uint8_t cmdLen = 0;

void hello() {
  Serial.print(F("HELLO,GATE,")); Serial.print(GATE_ID); Serial.print(','); Serial.println(F(FW));
}

void reportReader() {
  if (rfid.hz) {
    Serial.print(F("LOG,RC522,0x")); Serial.print(rfid.version, HEX);
    Serial.print(','); Serial.print(rfid.hz / 1000); Serial.print(F("kHz,"));
    Serial.println(GAIN_DB[rfid.gain]);
  } else {
    Serial.println(F("LOG,RC522_FAIL"));
    if (dbg) Serial.println(F("  리더 응답 없음: 핀 납땜, 3.3V/GND, MOSI-MISO 바뀜, 점퍼선 길이 확인"));
  }
}

void startReader() {
  rfid.gain = GATE_GAIN;
  rfid.begin();
  reportReader();
}

void setup() {
  Serial.begin(115200);
  SPI.begin();
  hello();
  startReader();
  if (dbg) Serial.println(F("LOG,DEBUG_ON (카드를 대 보세요)"));
}

void pollPc() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      cmd[cmdLen] = 0;
      if (!strcmp(cmd, "PING")) { Serial.print(F("PONG,")); Serial.println(GATE_ID); }
      else if (!strcmp(cmd, "HELLO")) { hello(); reportReader(); }
      else if (!strcmp(cmd, "STATUS")) reportReader();
      else if (!strncmp(cmd, "GAIN,", 5)) { rfid.setGain(atoi(cmd + 5)); reportReader(); }
      else if (!strcmp(cmd, "DEBUG")) { dbg = !dbg; Serial.println(dbg ? F("LOG,DEBUG_ON") : F("LOG,DEBUG_OFF")); }
      cmdLen = 0;
    } else if (cmdLen < sizeof(cmd) - 1) cmd[cmdLen++] = c;
    else cmdLen = 0;
  }
}

void loop() {
  pollPc();
  unsigned long now = millis();

  if (now - tCheck >= CHECK_EVERY) {   // 복제 칩이 멈추거나 선이 흔들렸으면 다시 깨움
    tCheck = now;
    if (!rfid.alive()) {
      Serial.println(F("LOG,RC522_REINIT"));
      startReader();
    }
  }

  uint8_t raw[10], sak;
  uint8_t n = rfid.readUid(raw, sak);

  if (!n) {
    if (rfid.lastErr >= 2) errCount++;
    if (dbg && now - tDbg > 3000) {     // 3초마다 상태 한 줄
      tDbg = now;
      Serial.print(F("LOG,WAIT,")); Serial.print(rfid.hz ? F("리더 정상") : F("리더 없음"));
      Serial.print(F(",읽기 실패 ")); Serial.print(errCount); Serial.println(F("회 (카드가 감지됐지만 못 읽음 → 가까이 / GAIN 조절)"));
    }
    return;
  }

  char uid[21]; uint8_t k = 0;
  const char* hx = "0123456789ABCDEF";
  for (uint8_t i = 0; i < n && k < 20; i++) { uid[k++] = hx[raw[i] >> 4]; uid[k++] = hx[raw[i] & 0x0F]; }
  uid[k] = 0;

  if (!strcmp(uid, lastUid) && now - lastAt < SAME_CARD_MS) {
    if (dbg) { Serial.print(F("LOG,SAME_CARD_IGNORED,")); Serial.println(uid); }
    return;
  }
  strcpy(lastUid, uid); lastAt = now;
  Serial.print(F("TAG,")); Serial.println(uid);
}
