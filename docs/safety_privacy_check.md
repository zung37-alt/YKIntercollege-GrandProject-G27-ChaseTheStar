# Safety and privacy check (v2)

| Item | Decision | Status |
| --- | --- | --- |
| Personal data | No names, faces, voices. Hashed card ID per visit and a nickname only; no age, no group flag (model v3) | done (design) |
| Children under 14 (PIPA Art. 22-2) | No personal information processed; guardian notice at the desk; play possible without a card | notice text to print |
| Free-text names | Replace with nickname word pairs at the ticket desk | recommended |
| Retention | Card unlinked at exit; hashed logs deleted after 30 days | to agree with museum |
| Museum data | NDA; only `sim/institutional_params.py` and the private report | done |
| Power | 5 V USB adapters, no mains inside stations | to confirm |
| Mechanical | Cables tied inside; metal edges covered; stations stable when pushed | to confirm before showcase |
| Fail-safe | No prediction / Wi-Fi loss / reboot -> normal quiz, OBSERVE mode | simulated: 5 cycles OK; hardware: 5 fault trials pending |
| Hazards | None simulated (no heat, motion, water near electronics at the stations) | n/a |
