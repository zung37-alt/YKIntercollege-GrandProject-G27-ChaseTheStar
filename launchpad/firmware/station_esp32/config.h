#pragma once
// ───────── 스테이션마다 다르게 설정 ─────────
// 스테이션 2는 STATION_ID "ST2", STATION_QID 2 로 바꿔서 업로드하세요.
#define STATION_ID   "ST1"
#define STATION_QID  1          // config.json 의 이 스테이션 qid (오프라인일 때 사용)

// ───────── 네트워크 ─────────
#define WIFI_SSID    "your-2.4GHz-wifi"     // 2.4GHz 만 지원
#define WIFI_PASS    "change-me"
#define SERVER_URL   "http://192.168.0.15:8000"   // 서버 PC의 IP와 포트

// ───────── 선택 ─────────
#define USE_BUZZER   0         // 부저를 달지 않았으면 0
#define RFID_GAIN    0          // 안테나 감도 0=33dB 1=38dB 2=43dB 3=48dB (OEM 모듈은 0이 잘 읽힘)
