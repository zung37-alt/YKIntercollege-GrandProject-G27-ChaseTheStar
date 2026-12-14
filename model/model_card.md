# Model card — station first-try predictor (v3, deployed 6 Dec 2026)

- **Task:** P(first touch correct) for one child at one station, from facts known when the card is tapped.
- **Type:** L2-regularised logistic regression (scikit-learn), C = 3.0 chosen on S2; 10 features + intercept.
- **Features (all computed by the server from this card's taps and answers today):** station (4 dummies),
  log(minutes since last tap / 10, clipped 1–40), visit order, logit of the child's smoothed earlier first-try rate today,
  earlier answers count, after 16:30, weekend. **No age band and no group flag:** the ticket desk asks for neither.
- **History:** v1 = station + age band; v2 = v1 + group + the behaviour features above. Both need age band, which our
  kiosk does not collect, so they are kept as offline references only. Dropping age and group costs Brier
  0.0070 on S3 and 0.0125 on S4 (v3 minus v2).
- **Training data:** S1 only (1,133 simulated answers). **Validation:** S2. **Locked test:** S3; fresh re-test S4.
- **Primary metric:** Brier score. S3: 0.2087 (B0 0.2185, B1 0.2121).
  S4: 0.2175 (B0 0.2406, B1 0.2244).
- **Deployment:** weights exported to `model.h` (44 bytes), evaluated on each station ESP32 by `cts_decision.h`;
  C++ output equals Python within 0.00013 on 2,274 logged cycles, same flags.
- **Use:** only inside the station gap rule (expected accuracy of the children who actually visited). Never shown per child.
- **Limits:** trained on simulated behaviour; one question per station; cannot see a child's age, so a day with
  many young children can look like a failing exhibit (S3, 26 Nov); does not know about parents answering.
- **Largest weights:** st_ST2 -0.87, prior_logit +0.51, st_ST5 +0.44, weekend +0.31, log_dwell +0.24, st_ST3 -0.19.
