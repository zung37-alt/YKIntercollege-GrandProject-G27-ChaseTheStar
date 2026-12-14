// cts_preload.h - 촬영(시연)용으로만 쓰는 "이미 쌓인 하루" (config.h의 CTS_PRELOAD 1일 때만 사용)
// 출처: chase-the-star-v3/logs/loop_log_S4.csv, 시뮬레이션 세션 S4, 2026-12-01, ST1,
//       10:06:36 ~ 11:13:29 의 첫 시도 답 33개 (판정 직전까지). source = SIMULATED.
// 부팅할 때 이 33개를 모니터에 먼저 넣으면 n = 33, 연속 조건 4번 충족 상태가 돼요.
// 그다음 실제 카드 1번의 답으로 기준(5답 연속)을 넘어 LED가 켜져요. 실제 운영에서는 CTS_PRELOAD 0.
#pragma once
static const int     CTS_PRELOAD_N = 33;
static const uint8_t CTS_PRELOAD_Y[CTS_PRELOAD_N] = {0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0, 0, 0, 1, 1, 1, 0, 1, 1, 0, 1, 0, 0, 0, 0};
static const float   CTS_PRELOAD_E[CTS_PRELOAD_N] = {0.6458f, 0.6527f, 0.6421f, 0.6544f, 0.657f, 0.6777f, 0.6641f, 0.6692f, 0.6548f, 0.6449f, 0.6696f, 0.7208f, 0.7055f, 0.6479f, 0.5084f, 0.7089f, 0.5169f, 0.6791f, 0.5482f, 0.7115f, 0.7065f, 0.7261f, 0.7269f, 0.7172f, 0.7072f, 0.7365f, 0.5517f, 0.5546f, 0.7653f, 0.6269f, 0.6632f, 0.6299f, 0.6538f};
