// Host replay test: feeds recorded S4 ST1 days into the real firmware (station_cts_final.ino)
// exactly as the laptop page will (z, then f,... and 1/3 every 20 s) and checks e and flags.
#include "Arduino.h"
uint64_t g_us = 0; int g_led = 0;
HardwareSerial Serial, Serial2; EspClass ESP;
#include "station_cts_final.ino"
#include <fstream>
#include <sstream>
#include <map>
int main(int argc, char** argv) {
  std::ifstream f(argv[1]); std::string line; std::vector<std::vector<std::string>> rows;
  while (std::getline(f, line)) { std::vector<std::string> v; std::stringstream ss(line); std::string c; while (std::getline(ss, c, '\t')) v.push_back(c); rows.push_back(v); }
  setup(); Serial.out.clear();
  auto step = [](uint32_t ms) { for (uint32_t t = 0; t < ms; t += 50) { loop(); delay(50); } };
  std::string day = ""; double maxd = 0; int n = 0, flagsDev = 0, flagsMatch = 0, flagsExp = 0, loops = 0;
  for (auto& r : rows) {   // date cid dwell order prior_n prior_c late weekend y e_py event
    if (r[0] != day) { day = r[0]; Serial.push("z\n"); step(500); }
    char cmd[96]; snprintf(cmd, sizeof cmd, "f,%s,%s,%s,%s,%s,%s,%s\n", r[2].c_str(), r[3].c_str(), r[4].c_str(), r[5].c_str(), r[6].c_str(), r[7].c_str(), r[1].c_str());
    Serial.out.clear(); Serial.push(cmd); step(2000);
    Serial.push(r[8] == "1" ? "1\n" : "3\n"); step(18000);
    // parse the LOOP line
    std::string o = Serial.out; size_t p = o.find("LOOP,"); if (p == std::string::npos) { printf("NO LOOP for %s\n", r[1].c_str()); continue; }
    std::string L = o.substr(p, o.find('\n', p) - p); std::vector<std::string> c; std::stringstream ss(L); std::string t; while (std::getline(ss, t, ',')) c.push_back(t);
    double e = atof(c[9].c_str()), epy = atof(r[9].c_str()); maxd = std::max(maxd, fabs(e - epy)); n++; loops++;
    bool dev = c[19] == "FLAG_ON", exp = r[10] == "FLAG_ON"; flagsDev += dev; flagsExp += exp; flagsMatch += (dev && exp);
    if (dev || exp) printf("%s %s  device=%s expected=%s  n=%s gap=%s ci_hi=%s led=%d input=%s\n", r[0].c_str(), r[1].c_str(), c[19].c_str(), r[10].c_str(), c[14].c_str(), c[15].c_str(), c[16].c_str(), g_led, c[23].c_str());
  }
  printf("cycles=%d  max|e_esp32-e_python|=%.5f  flags device=%d expected=%d matched=%d  sim_minutes=%.1f\n", n, maxd, flagsDev, flagsExp, flagsMatch, g_us / 60e6);
  size_t hb = 0, pos = 0; std::string all = Serial.out; (void)hb; (void)pos;
  return 0;
}
