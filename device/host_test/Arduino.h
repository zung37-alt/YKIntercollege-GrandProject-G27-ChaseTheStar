#pragma once
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <cmath>
#include <cstdarg>
#include <string>
#include <deque>
#include <vector>
#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define INPUT 0
#define SERIAL_8N1 0
extern uint64_t g_us;
inline uint32_t millis() { return (uint32_t)(g_us / 1000); }
inline uint32_t micros() { return (uint32_t)g_us; }
inline void delay(uint32_t ms) { g_us += (uint64_t)ms * 1000; }
inline void delayMicroseconds(uint32_t us) { g_us += us; }
extern int g_led;
inline void pinMode(int, int) {}
inline void digitalWrite(int pin, int v) { if (pin == 2) g_led = v; }
inline void tone(int, int, int) {}
struct Stream {
  std::deque<char> in; std::string out; bool echo = false;
  int available() { return (int)in.size(); }
  int read() { if (in.empty()) return -1; char c = in.front(); in.pop_front(); return (uint8_t)c; }
  void push(const std::string& s) { for (char c : s) in.push_back(c); }
  void put(const char* s) { if (echo) fputs(s, stdout); else out += s; }
  int printf(const char* f, ...) { char b[512]; va_list a; va_start(a, f); int n = vsnprintf(b, sizeof b, f, a); va_end(a); put(b); return n; }
  void println() { put("\n"); }
  void println(const char* s) { put(s); put("\n"); }
  void print(const char* s) { put(s); }
  void print(char ch) { char b[2] = {ch, 0}; put(b); }
};
struct HardwareSerial : Stream { void begin(unsigned long) {} void begin(unsigned long, int, int, int) {} };
extern HardwareSerial Serial, Serial2;
struct EspClass { uint32_t getFreeHeap() { return 280000; } };
extern EspClass ESP;
