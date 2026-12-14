#pragma once
#include "Arduino.h"
// stub reader: always healthy, never sees a card (taps come from the replay command)
class RC522Lite {
 public:
  uint8_t version = 0x92; uint32_t hz = 1000000; uint8_t gain = 3;
  RC522Lite(int, int) {}
  bool begin() { return true; }
  bool alive() { return true; }
  bool isClone() const { return false; }
  uint8_t readUid(uint8_t*, uint8_t&) { return 0; }
};
struct SPIClassStub { void begin(int, int, int, int) {} };
static SPIClassStub SPI;
