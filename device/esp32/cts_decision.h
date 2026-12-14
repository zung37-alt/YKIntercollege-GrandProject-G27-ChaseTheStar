// cts_decision.h  -  Chase the Star station brain (runs on each station's ESP32)
// ---------------------------------------------------------------------------
// What this file does, in plain words:
//   1. cts_predict()  : turns facts about this card's visit today (how long they explored, earlier answers, ...)
//                       into a number between 0 and 1 = "chance this child answers right first time".
//   2. CtsMonitor     : keeps a running score for THIS station today:
//                       n = answers so far, O = right answers, E = right answers we expected.
//                       If children answer clearly worse than expected, it switches HINT mode on.
// No internet library is needed here; it is plain C++ so it also compiles on a laptop for testing.
#pragma once
#include <math.h>
#include "cts_model.h"          // weights exported by model/train.py (do not edit by hand)

// ---- 1. the facts the server sends back when a card is tapped ----
// No age and no group flag: our ticket desk asks for neither (model v3, 6 Dec 2026).
struct CtsFeatures {
  int   station;        // 1..5  (ST1..ST5)
  float dwellMin;       // minutes since this card was last tapped (time spent exploring)
  int   orderK;         // 1 = first station today, 2 = second, ...
  int   priorN;         // how many quizzes this child already answered today
  int   priorCorrect;   // how many of those were right on the first try
  int   late;           // 1 = after 16:30
  int   weekend;        // 1 = Saturday, Sunday or holiday
};

// ---- 2. prediction: logistic regression = weighted sum -> squashed to 0..1 ----
inline float cts_predict(const CtsFeatures& f) {
  float d = f.dwellMin < 1.0f ? 1.0f : (f.dwellMin > 40.0f ? 40.0f : f.dwellMin);   // keep dwell in 1..40 min
  float r = (f.priorCorrect + 1.5f) / (f.priorN + 2.0f);                           // smoothed earlier success rate
  float x[CTS_N_FEATURES] = {                       // SAME ORDER as "feature order" in cts_model.h
    f.station == 2 ? 1.f : 0.f, f.station == 3 ? 1.f : 0.f,
    f.station == 4 ? 1.f : 0.f, f.station == 5 ? 1.f : 0.f,
    logf(d / 10.0f), (float)f.orderK,
    logf(r / (1.0f - r)), (float)f.priorN, (float)f.late, (float)f.weekend };
  float z = CTS_INTERCEPT;
  for (int i = 0; i < CTS_N_FEATURES; i++) z += CTS_COEF[i] * x[i];               // weighted sum
  return 1.0f / (1.0f + expf(-z));                                                 // sigmoid -> probability
}

// ---- 3. decision: is this exhibit failing today? ----
enum CtsEvent { CTS_NONE = 0, CTS_FLAG_ON = 1 };

struct CtsMonitor {
  // settings (from model/decision_rule*.json)
  float gapThreshold = -0.10f;  // children must be at least 10 percentage points below expected
  int   nMin         = 30;      // ...over at least 30 answers today
  float z            = 2.33f;   // confidence: the whole interval must sit below 0
  int   confirm      = 5;       // debounce: condition must hold on 5 answers in a row
  // running state
  int   n = 0, streak = 0;  float O = 0, E = 0, V = 0;  bool hint = false;

  void reset() { n = 0; streak = 0; O = 0; E = 0; V = 0; hint = false; }   // call at opening, and after a reboot

  void gap(float& g, float& lo, float& hi) const {
    if (n == 0) { g = lo = hi = 0; return; }
    g = (O - E) / n;                                         // actual minus expected accuracy
    float half = z * sqrtf(V > 1e-9f ? V : 1e-9f) / n;       // uncertainty of that gap
    lo = g - half;  hi = g + half;
  }

  // y = 1 if the first touch was right, e = cts_predict() for this child. Returns CTS_FLAG_ON once.
  CtsEvent update(int y, float e) {
    n++; O += y; E += e; V += e * (1.0f - e);
    float g, lo, hi; gap(g, lo, hi);
    bool met = (n >= nMin) && (g <= gapThreshold) && (hi < 0.0f);
    streak = met ? streak + 1 : 0;
    if (!hint && streak >= confirm) { hint = true; return CTS_FLAG_ON; }
    return CTS_NONE;
  }
};
