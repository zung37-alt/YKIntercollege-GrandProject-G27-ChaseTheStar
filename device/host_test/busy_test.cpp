#include "Arduino.h"
uint64_t g_us = 0; int g_led = 0;
HardwareSerial Serial, Serial2; EspClass ESP;
#include "station_cts_final_fixed.ino"
static void step(int ms){ for(int i=0;i<ms/10;i++){ g_us+=10000; loop(); } }
static int count(const std::string& s,const char* k){ int n=0; size_t p=0; while((p=s.find(k,p))!=std::string::npos){n++;p++;} return n; }
int main(){
  setup(); Serial.push("z\n"); step(200); Serial2.push("READY\n"); step(200); Serial.out.clear();
  int fails=0;
  // 1) card -> quiz -> wrong twice (X) -> tap 3 s later (old bug) -> must be ignored, no new cycle
  tapWith("89EED1E6", false, nullptr); step(5000); Serial2.push("ANS,1,0,2,X,2000,1500\n"); step(100);
  step(3000); tapWith("F67DDEDE", false, nullptr);
  bool ign = Serial.out.find("TFT 결과 화면 중")!=std::string::npos; bool noQuiz = (mode==M_IDLE);
  printf("tap during result screen ignored: %s, station stays idle: %s\n", ign?"yes":"NO", noQuiz?"yes":"NO"); fails += !(ign&&noQuiz);
  // 2) Uno says IDLE -> next tap starts a quiz
  Serial2.push("IDLE\n"); step(100); tapWith("F67DDEDE", false, nullptr);
  printf("tap after IDLE starts quiz: %s\n", mode==M_QUIZ?"yes":"NO"); fails += (mode!=M_QUIZ);
  Serial2.push("ANS,1,1,-1,F,1500,0\n"); step(100);
  // 3) no IDLE message: guard expires by itself after 4.7 s (correct answer)
  step(4800); tapWith("44BFE401", false, nullptr);
  printf("guard expires without IDLE: %s\n", mode==M_QUIZ?"yes":"NO"); fails += (mode!=M_QUIZ);
  Serial2.push("TIMEOUT,1\n"); step(100);
  // 4) serial / replay taps are never blocked
  Serial2.push("ANS,1,0,2,X,2000,1500\n"); step(100); Serial.push("t\n"); step(100);
  printf("serial tap not blocked: %s\n", mode==M_QUIZ?"yes":"NO"); fails += (mode!=M_QUIZ);
  printf("LOOP rows: %d\n", count(Serial.out,"\nLOOP,"));
  printf(fails? "FAILED %d\n":"ALL PASS\n", fails); return fails;
}
