# Pre-registration — Chase the Star (ACDT P2, B-2.G27)

Written before any session (S1, S2, S3) was generated. Timestamp: see git log / file mtime.

## The decision
After every answered quiz, each station decides whether its exhibit switches to **hint mode**
(a one-line hint on the station TFT before the question) and is **flagged** in the operations report.

## Prediction target
`y_first` = 1 if the child's first touch on the TFT quiz is the correct option, else 0.
Timeouts (no touch within 30 s) are logged but excluded from labels.

## Primary metric (declared)
Brier score of P(y_first = 1) on the locked test session S3. Lower is better.
Delta = Brier(B0) - Brier(model). H0: Delta = 0, H1: Delta > 0, alpha = 0.05 (one-sided).
Uncertainty: cluster bootstrap over children (card_hash), 2,000 resamples, seed 2026.
Reject H0 if the 5th percentile of Delta > 0. Report the 95% CI (2.5th–97.5th percentile).

## Baselines (non-ML, fixed before data)
- B0 probability: the station's mean first-try accuracy in S1.
  B0 decision: flag when the station's running raw accuracy that day < 55% with n >= 30.
- B1 probability: age band x station mean accuracy in S1 (lookup table).
  B1 decision: same gap rule as the model, with B1 probabilities as the expectation.

## Model decision rule (gating)
Running per-station, per-day sums: n, O = sum(y), E = sum(e), V = sum(e(1-e)).
gap = (O - E)/n; 95% CI = gap +/- 1.96*sqrt(V)/n.
Hint mode ON when gap <= -0.10 AND CI upper < 0 AND n >= 30.
Hint mode OFF at closing (daily reset). Fail-safe: no prediction -> normal quiz, no update.
The -0.10 threshold may be re-chosen on S2 (validation) only; it is then frozen for S3.

## Decision target
Flag >= 2/3 of problem station-days in S3 with <= 1 false alarm per 5 operating days.
Problem station-day = adjudicated label from staff notes (see labelling protocol).

## Splits
S1 = train (6 operating days), S2 = validation (3 days), S3 = locked test (5 days).
Split by session (day). No child appears in two sessions (cards are re-issued per visit).
