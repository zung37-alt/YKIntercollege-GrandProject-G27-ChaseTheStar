# SangSang Launchpad — 펌웨어 · 서버

서울상상나라 RFID 우주 탐험 게임의 최종본 코드예요. 회로는 「상상나라 회로도 v1」을 따라요.

```
config/config.json            ← 스테이션·퀴즈 설정 (서버와 Uno 데이터가 함께 사용)
firmware/gate/                ← 입구·퇴장 리더 (Uno + RC522, PC에 USB)
firmware/station_esp32/       ← 스테이션 허브 (ESP32 + RC522, Wi-Fi)
firmware/station_uno/         ← 스테이션 화면 (Uno + 2.4" TFT 터치 실드)
firmware/rfid_test_oem/       ← RC522 단독 진단 (정품·OEM 칩, SPI 속도별 검사)
server/                       ← 서버 (Python FastAPI) + 화면 3개 + 관리 화면
tools/gen_station_data.py     ← 퀴즈 문장 → Uno용 한글 폰트/데이터 생성
tools/patch_pages.py          ← 시뮬레이터 화면을 서버용으로 수정
sim/                          ← 시뮬레이터 원본 화면 (patch_pages.py 입력)
tests/e2e_test.py             ← 하드웨어 없이 전체 흐름 테스트
```

## 게임 규칙 (코드에 반영된 것)

| 상황 | 처리 |
|---|---|
| 퀴즈 첫 시도 정답 (F) | 우주선 전진 |
| 첫 오답 → 바로 두 번째 기회 → 정답 (S) | 우주선 전진 (F와 보상 같음). 첫 오답 뒤에는 정답을 보여주지 않고, 고른 오답은 비활성화 |
| 두 번 다 오답 / 두 번째 시도 시간 초과 (X) | 방문은 인정하지만 전진 없음. 이때 정답과 설명을 보여줌 |
| 같은 스테이션 다시 태그 | "이미 탐험했어요" (재도전 불가) |
| 증서 | 모든 스테이션 방문 = 완주 증서, 아니면 참여 증서. 등급은 시뮬레이터와 같은 기준(모두 정답 / 60% 이상 / 그 외) |

DB에는 F와 S를 구분해서 남겨요. 첫 시도의 오답도 함께 남아서, ACDT 분석에서 어떤 오답이 많이 나오는지 볼 수 있어요.

## 1. 서버 (노트북)

```bash
pip install -r server/requirements.txt
python server/app.py
```

- 실행하면 `서버 주소: http://192.168.x.x:8000`이 표시돼요. 이 주소를 ESP32의 `SERVER_URL`에 넣으세요. 노트북 IP가 바뀌지 않게 핫스팟·공유기에서 고정해 두는 것을 권장해요.
- Windows 방화벽에서 Python의 8000 포트를 허용해야 해요.
- 화면 주소 (같은 Wi-Fi의 태블릿·모니터 브라우저에서 열기)
  - 입구 태블릿 `http://<서버>:8000/screen/register`
  - 빅스크린 `http://<서버>:8000/screen/board`
  - 퇴장 태블릿 `http://<서버>:8000/screen/exit`
  - 관리 `http://<서버>:8000/admin`: 연결 상태, 한/영 전환, **하드웨어 없이 테스트 태그**, CSV 내보내기
- 리더 모드는 `config.json` → `gate.mode`에서 정해요.
  - `shared`(기본): 리더 1대로 입구·퇴장 겸용. 입구 화면이 카드를 기다리고 있으면 입구, 아니면 사용 중인 카드는 퇴장으로 보내요.
  - `split`: 입구 리더(GATE_ID 1)와 퇴장 리더(GATE_ID 2)를 따로 둬요.
- 리더 포트는 자동으로 찾아요 (Arduino·CH340·CP210x·FTDI). 다른 USB 시리얼 장치가 꽂혀 있으면 `gate.ports`에 `["COM5"]`처럼 직접 적어 주세요. ESP32를 이 노트북에서 업로드할 때는 서버를 잠시 꺼 두세요.
- 보호자 QR은 `http://<서버>/r/...`로 연결돼요. 보호자 폰이 같은 Wi-Fi에 있어야 열려요. 외부에서 열리게 하려면 `server.public_url`을 설정하세요.

## RC522 (정품·OEM 복제 칩 공통)

입구·퇴장 리더와 스테이션 ESP32는 MFRC522 라이브러리 대신 같은 폴더의 `rc522_lite.h`로 RC522를 직접 다뤄요. 두 폴더에 같은 파일이 들어 있으니, 한쪽을 고치면 다른 쪽에도 복사하세요.

- 켤 때 RST 핀으로 강제 재시작하고, 복제 칩이 깨어날 때까지 기다려요.
- SPI 속도를 1MHz → 400kHz → 100kHz 순서로 검사해서 통신이 되는 가장 빠른 속도를 골라요. MFRC522 라이브러리는 4MHz로 고정돼 있어서, 일부 복제 칩이나 긴 점퍼선에서 실패해요.
- 안테나 감도를 최대로 써요.
- 5초마다 리더가 응답하는지 확인하고, 멈추면 다시 초기화해요.
- 관리 화면에 각 리더의 칩 버전과 SPI 속도가 표시돼요 (예: `RC522 0x12@1000kHz`, 실패 시 `FAIL`).

카드가 안 읽히면 먼저 `firmware/rfid_test_oem`을 올려서 시리얼 모니터로 확인하세요.

## 2. 입구·퇴장 리더 — `firmware/gate`

- 라이브러리: 필요 없음 (`rc522_lite.h` 포함)
- `GATE_ID`: 겸용이면 0, 분리하면 입구 1 / 퇴장 2
- 확인: 시리얼 모니터(115200)에서 카드를 대면 `TAG,04A1B2C3`가 나와야 해요.

## 3. 스테이션 화면 — `firmware/station_uno`

- 라이브러리: **MCUFRIEND_kbv**, **Adafruit GFX Library**, **Adafruit TouchScreen**
- **터치 보정 (꼭 하세요):** MCUFRIEND_kbv 예제 `TouchScreen_Calibr_native`를 한 번 업로드해서 나온 `XP/XM/YP/YM`과 `TS_LEFT/RT/TOP/BOT` 값을 `station_uno.ino` 위쪽에 넣으세요. 버튼을 눌렀는데 엉뚱한 곳이 눌리면 `#define TOUCH_DEBUG`를 켜고 좌표를 확인하세요.
- 퀴즈 문장을 바꾸면:
  ```bash
  pip install pillow
  python tools/gen_station_data.py --preview out/     # quiz_data.h 생성 + 화면 미리보기 PNG
  ```
  Windows에서는 `--font C:/Windows/Fonts/malgunbd.ttf`처럼 한글 폰트를 지정하세요.
- **용량 주의:** Uno 플래시는 32KB이고, TFT 라이브러리만으로 절반 넘게 써요. 업로드할 때 "Sketch too big"이 나오면 스테이션별로 자기 퀴즈만 넣어서 업로드하세요.
  ```bash
  python tools/gen_station_data.py --only ST1   # 스테이션 1용 → 업로드
  python tools/gen_station_data.py --only ST2   # 스테이션 2용 → 업로드
  ```

## 4. 스테이션 허브 — `firmware/station_esp32`

- 보드 매니저: **esp32 by Espressif** → 보드 "ESP32 Dev Module"
- 라이브러리: **ArduinoJson** (v7). RC522는 `rc522_lite.h`로 다뤄요.
- `config.h`에서 바꿀 것: `STATION_ID`/`STATION_QID` (스테이션 2는 "ST2"/2), `WIFI_SSID`/`WIFI_PASS` (2.4GHz), `SERVER_URL`
- 서버가 응답하지 않으면 오프라인으로 퀴즈를 진행해요. 결과는 플래시에 저장했다가 연결되면 다시 보내고, 관리 화면에서 "미전송 n건"으로 볼 수 있어요.

## 5. 스테이션 추가·퀴즈 변경

1. `config/config.json`의 `stations`에 항목 추가 (`id`, `qid`, 전시 이름, 문제, 보기 3개, `ans`(0부터), 설명)
2. `python tools/gen_station_data.py` → Uno 재업로드
3. 새 ESP32의 `config.h` 설정 → 업로드
4. 서버 재시작 (빅스크린·증서의 "N곳" 문구와 완주 기준이 자동으로 바뀌어요)

## 6. 통신 규약

| 경로 | 메시지 |
|---|---|
| 리더 Uno → 서버 (USB 115200) | `HELLO,GATE,<id>,<fw>` · `LOG,RC522,<버전>,<kHz>,<감도>` · `TAG,<UID>` · `PONG,<id>` (명령: `STATUS`, `GAIN,0~3`, `DEBUG`) |
| ESP32 → Uno (9600) | `PING` · `CONF,<qid>,<ko/en>` · `LANG,<ko/en>` · `NET,<0/1>` · `READ` · `START,<qid>,<ko/en>` · `UNREG` · `ALREADY` · `SAVED` |
| Uno → ESP32 | `PONG` · `READY` · `IDLE` · `TIMEOUT,<qid>` · `ANS,<qid>,<c1>,<c2>,<F/S/X>,<ms1>,<ms2>` |
| ESP32 → 서버 (HTTP) | `GET /api/station/hello` · `POST /api/station/tag` → `quiz/already/unreg` · `POST /api/station/answer` |
| 화면 ↔ 서버 (웹소켓 `/ws/<screen>`) | 시뮬레이터와 같은 메시지 (`kiosk_wait`, `join`, `card_tap`, `cert_issued`, `cert_qr`→`recap_qr`, `card_return`, `answer`, `sync` …) |

## 7. 테스트

```bash
python tests/e2e_test.py      # 서버 전체 흐름 33개 검사 (하드웨어 불필요)
```

검증 범위: 서버 E2E 테스트 통과, 실제 브라우저에서 세 화면 동작 확인(콘솔 오류 없음). 펌웨어 3종은 C++ 문법 검사만 했고, 실제 보드에 업로드해서 테스트하지는 않았어요. 처음 조립하면 아래 순서로 확인하세요.

1. 리더 Uno 하나만 연결 → 관리 화면에서 리더 연결 표시와 태그 이벤트 확인
2. 스테이션 Uno만 전원 → 대기 화면 + 터치 보정
3. ESP32 연결 → 시리얼 모니터(115200)에서 `←UNO READY`, `card XXXX` 확인 → 관리 화면에 스테이션 표시
4. 전체 흐름: 입구 등록 → 스테이션 2곳 → 퇴장 증서
