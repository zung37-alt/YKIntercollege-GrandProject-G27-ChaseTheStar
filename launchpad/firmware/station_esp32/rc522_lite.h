#pragma once
/*
  rc522_lite.h — MFRC522 라이브러리 없이 RC522(정품·OEM 복제 칩 모두)를 다루는 작은 드라이버
  firmware/gate 와 firmware/station_esp32 에 같은 파일이 들어 있어요 (한쪽을 고치면 다른 쪽도 복사).

  OEM 칩 대응
   - RST 핀으로 강제 재시작 + 충분히 기다림 (복제 칩은 깨어나는 데 오래 걸림)
   - SPI 속도 자동 선택: 4MHz·1MHz → 400kHz → 100kHz 순서로, 버전 읽기 + 레지스터 쓰기/읽기 검사를
     통과한 가장 빠른 속도 사용. (MFRC522 라이브러리는 4MHz 고정이라 일부 복제 칩·긴 점퍼선에서 실패)
   - 안테나 감도 최대(48dB)
   - 카드 읽기 중간에 실패하면 안테나를 껐다 켜서 카드 상태 초기화
   - alive() 로 주기적으로 확인하고, 응답이 없으면 begin() 으로 복구

  사용
    SPI.begin(...);                 // 보드에 맞게 먼저
    RC522Lite rfid(SS, RST);
    rfid.begin();                   // true = 리더 응답 있음
    uint8_t uid[10], sak;
    uint8_t n = rfid.readUid(uid, sak);   // 0 = 새 카드 없음, 4/7/10 = UID 길이
*/
#include <Arduino.h>
#include <SPI.h>

class RC522Lite {
 public:
  uint8_t version = 0;      // 0x91/0x92 정품, 0x88/0x12/0xB2 등 호환·복제 칩
  uint32_t hz = 0;          // 선택된 SPI 속도 (0 = 통신 실패)
  uint8_t attempts = 0;     // begin() 시도 횟수
  uint8_t gain = 3;         // 안테나 감도 0=33dB 1=38dB 2=43dB 3=48dB (rfid_test_oem 의 g 명령과 같은 단계)
  uint8_t lastErr = 0;      // 마지막 읽기 결과 0=성공 1=카드 없음 2=통신 오류 3=카드 여러 장

  RC522Lite(uint8_t ss, uint8_t rst) : _ss(ss), _rst(rst) {}

  // 3번까지 재시도. 성공하면 true
  bool begin() {
    pinMode(_ss, OUTPUT); digitalWrite(_ss, HIGH);
    for (attempts = 1; attempts <= 3; attempts++) {
      if (probe()) { init(); return true; }
      delay(100);
    }
    hz = 0;
    return false;
  }

  // 리더가 응답하는지 (버전 레지스터)
  bool alive() {
    if (!hz) return false;
    uint8_t v = rd(VersionReg);
    return !(v == 0x00 || v == 0xFF);
  }

  bool isClone() const { return !(version == 0x91 || version == 0x92); }

  void setGain(uint8_t g) { gain = g > 3 ? 3 : g; if (hz) wr(RFCfgReg, 0x40 + 0x10 * gain); }

  // 새 카드의 UID 읽기 (REQA: 카드를 뗐다 다시 대야 다시 읽힘). 반환 UID 길이, 0이면 없음
  uint8_t readUid(uint8_t* uid, uint8_t& sak) {
    if (!hz) return 0;
    if (millis() - _lastPoll < 30) return 0;          // rfid_test_oem 과 같은 간격(30ms)으로만 카드 확인
    uint8_t why;
    uint8_t n = readUidInner(uid, sak, why);
    _lastPoll = millis();
    lastErr = why;
    if (!n && (why == ERR_COMM || why == ERR_COLL)) {    // 중간에 실패 → 카드 상태 초기화
      clr(TxControlReg, 0x03); delay(5); set(TxControlReg, 0x03);
    }
    return n;
  }

 private:
  enum : uint8_t {
    CommandReg = 0x01, ComIrqReg = 0x04, ErrorReg = 0x06, FIFODataReg = 0x09, FIFOLevelReg = 0x0A,
    BitFramingReg = 0x0D, CollReg = 0x0E, ModeReg = 0x11, TxModeReg = 0x12, RxModeReg = 0x13,
    TxControlReg = 0x14, TxASKReg = 0x15, ModWidthReg = 0x24, RFCfgReg = 0x26, TModeReg = 0x2A,
    TPrescalerReg = 0x2B, TReloadRegH = 0x2C, TReloadRegL = 0x2D, VersionReg = 0x37
  };
  enum : uint8_t { CMD_IDLE = 0x00, CMD_TRANSCEIVE = 0x0C, CMD_SOFTRESET = 0x0F };
  enum : uint8_t { OK = 0, ERR_TIMEOUT = 1, ERR_COMM = 2, ERR_COLL = 3 };

  uint8_t _ss, _rst;
  unsigned long _lastPoll = 0;

  void wr(uint8_t reg, uint8_t v) {
    SPI.beginTransaction(SPISettings(hz ? hz : 100000UL, MSBFIRST, SPI_MODE0));
    digitalWrite(_ss, LOW);
    SPI.transfer((reg << 1) & 0x7E);
    SPI.transfer(v);
    digitalWrite(_ss, HIGH);
    SPI.endTransaction();
  }
  uint8_t rd(uint8_t reg) {
    SPI.beginTransaction(SPISettings(hz ? hz : 100000UL, MSBFIRST, SPI_MODE0));
    digitalWrite(_ss, LOW);
    SPI.transfer(0x80 | ((reg << 1) & 0x7E));
    uint8_t v = SPI.transfer(0);
    digitalWrite(_ss, HIGH);
    SPI.endTransaction();
    return v;
  }
  void set(uint8_t reg, uint8_t m) { wr(reg, rd(reg) | m); }
  void clr(uint8_t reg, uint8_t m) { wr(reg, rd(reg) & ~m); }

  void hardReset() {
    pinMode(_rst, OUTPUT);
    digitalWrite(_rst, LOW);  delay(10);
    digitalWrite(_rst, HIGH); delay(60);
  }

  bool spiOk(uint32_t speed) {
    hz = speed;
    hardReset();
    uint8_t v = rd(VersionReg);
    if (v == 0x00 || v == 0xFF) return false;
    for (uint8_t i = 0; i < 3; i++) if (rd(VersionReg) != v) return false;
    const uint8_t pat[4] = { 0x5A, 0xA5, 0x00, 0xFF };
    for (uint8_t i = 0; i < 4; i++) { wr(TReloadRegL, pat[i]); if (rd(TReloadRegL) != pat[i]) return false; }
    version = v;
    return true;
  }

  bool probe() {
    // rfid_test_oem 과 같은 순서. 단, 4MHz는 통과해도 1MHz를 써요 (여유를 둬서 더 안정적)
    const uint32_t speeds[4] = { 4000000UL, 1000000UL, 400000UL, 100000UL };
    for (uint8_t i = 0; i < 4; i++) if (spiOk(speeds[i])) { if (hz == 4000000UL) hz = 1000000UL; return true; }
    hz = 0;
    return false;
  }

  void init() {
    hardReset();
    wr(CommandReg, CMD_SOFTRESET); delay(60);
    wr(TxModeReg, 0x00); wr(RxModeReg, 0x00); wr(ModWidthReg, 0x26);
    wr(TModeReg, 0x80); wr(TPrescalerReg, 0xA9);    // 칩 타이머 약 25ms
    wr(TReloadRegH, 0x03); wr(TReloadRegL, 0xE8);
    wr(TxASKReg, 0x40);                              // 100% ASK
    wr(ModeReg, 0x3D);                               // CRC 0x6363
    wr(RFCfgReg, 0x40 + 0x10 * gain);                // 안테나 감도 (기본 최대 48dB)
    set(TxControlReg, 0x03);                         // 안테나 켜기
  }

  uint8_t transceive(const uint8_t* send, uint8_t sendLen, uint8_t* back, uint8_t& backLen, uint8_t txBits = 0) {
    wr(CommandReg, CMD_IDLE);
    wr(ComIrqReg, 0x7F);
    wr(FIFOLevelReg, 0x80);
    for (uint8_t i = 0; i < sendLen; i++) wr(FIFODataReg, send[i]);
    wr(BitFramingReg, txBits);
    wr(CommandReg, CMD_TRANSCEIVE);
    set(BitFramingReg, 0x80);
    unsigned long t0 = millis();
    while (true) {
      uint8_t n = rd(ComIrqReg);
      if (n & 0x30) break;
      if (n & 0x01) return ERR_TIMEOUT;
      if (millis() - t0 > 40) return ERR_TIMEOUT;
    }
    uint8_t err = rd(ErrorReg);
    if (err & 0x13) return ERR_COMM;
    if (err & 0x08) return ERR_COLL;
    uint8_t n = rd(FIFOLevelReg);
    if (n > backLen) return ERR_COMM;
    backLen = n;
    for (uint8_t i = 0; i < n; i++) back[i] = rd(FIFODataReg);
    return OK;
  }

  static void crcA(const uint8_t* d, uint8_t n, uint8_t* out) {
    uint16_t crc = 0x6363;
    for (uint8_t i = 0; i < n; i++) {
      uint8_t b = d[i] ^ (uint8_t)(crc & 0xFF);
      b ^= (uint8_t)(b << 4);
      crc = (crc >> 8) ^ ((uint16_t)b << 8) ^ ((uint16_t)b << 3) ^ ((uint16_t)b >> 4);
    }
    out[0] = crc & 0xFF; out[1] = crc >> 8;
  }

  uint8_t readUidInner(uint8_t* uid, uint8_t& sak, uint8_t& why) {
    clr(CollReg, 0x80);
    uint8_t cmd = 0x26, atqa[2], len = 2;              // REQA, 7비트 프레임
    why = transceive(&cmd, 1, atqa, len, 0x07);
    if (why || len != 2) return 0;
    uint8_t uidLen = 0;
    const uint8_t SEL[3] = { 0x93, 0x95, 0x97 };
    for (uint8_t lv = 0; lv < 3; lv++) {
      uint8_t ac[2] = { SEL[lv], 0x20 }, r[5]; len = 5;
      why = transceive(ac, 2, r, len);
      if (why || len != 5) { if (!why) why = ERR_COMM; return 0; }
      if ((r[0] ^ r[1] ^ r[2] ^ r[3]) != r[4]) { why = ERR_COMM; return 0; }
      uint8_t sel[9] = { SEL[lv], 0x70, r[0], r[1], r[2], r[3], r[4], 0, 0 };
      crcA(sel, 7, sel + 7);
      uint8_t s[3]; len = 3;
      why = transceive(sel, 9, s, len);
      if (why || len != 3) { if (!why) why = ERR_COMM; return 0; }
      sak = s[0];
      if (r[0] == 0x88) { for (uint8_t i = 1; i < 4; i++) uid[uidLen++] = r[i]; }
      else { for (uint8_t i = 0; i < 4; i++) uid[uidLen++] = r[i]; }
      if (!(sak & 0x04)) break;
    }
    uint8_t halt[4] = { 0x50, 0x00, 0, 0 }; crcA(halt, 2, halt + 2);
    uint8_t dummy[4], dl = 4; transceive(halt, 4, dummy, dl);    // 카드 재우기 (응답 없음이 정상)
    why = OK;
    return uidLen;
  }
};
