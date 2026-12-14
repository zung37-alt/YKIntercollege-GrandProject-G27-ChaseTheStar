# Labelling protocol (v2)

## 1. Answer label `y_first` (automatic)
- 1 = the child's FIRST touch on the TFT is the station's correct option; 0 = any other option.
- Timeout (no touch within 30 s): logged as `timeout`, **excluded** from labels and from the running score.
- The second try (after a wrong first touch) is stored as `y_second`; it is never a training label.
- Answers made while the station had no prediction (`offline = 1`, fail-safe) are labelled but do not update the score.

## 2. Station-day label `problem` (human, from staff notes)
A station-day is **problem = 1** when the note says the exhibit's learning element was unavailable or
changed for **at least 1 hour** (part stopped or broken, panel or object removed, screen or video off,
exhibit content no longer matching the quiz). Otherwise **problem = 0**.

| Note says | Label | Why |
| --- | --- | --- |
| "10:00-13:30 ST3 물 펌프 정지 - 물줄기가 안 흐름" | 1 | learning element unavailable for 3.5 h |
| "ST4 분리수거 패널 청소로 철거, 14:00-18:00" | 1 | element removed for 4 h |
| "오전 단체 몰림, 아이들이 질문이 어렵다고 함. 전시물 정상" | 0 | children found it hard, exhibit worked |
| "화면이 어둡다는 보호자 문의. 확인 결과 정상" | 0 | complaint checked, nothing wrong |
| "텐트 지퍼 고장 신고, 체험에는 지장 없음" | 0 | fault does not affect the learning element |
| "대기 줄 길었음" | 0 | queue only |
| Edge case: fault under 1 hour, or time not written | 0, and write "unclear" in comment | rule needs ≥ 1 hour |

## 3. Who labels, and the agreement check
- **Labeller A:** draft labels produced by applying section 2 to every note (`data/labels/make_label_sheet.py`, AI-assisted).
- **Labellers B and C:** two team members, Lim Jeongwon (`label_B`) and Lim Jeongtaek (`label_C`), each labelled on a
  separate sheet, without seeing `label_A` or each other's labels, the **18 station-days whose staff note reports anything**
  (18 of 95 = 19%, above the 10% required). The other 77 notes read "특이사항 없음" (nothing to report).
  Lim Jeongtaek sent his labels by message; they were entered as given.
- Run `python data/labels/agreement.py` → percentage agreement and Cohen's kappa for each pair, and every disagreement.
- **Result (14 Dec 2026):** B vs C 17/18 (94.4%), kappa 0.88; B vs A 18/18; C vs A 17/18 (kappa 0.88).
  The one disagreement, 2026-11-21 ST4 "텐트 지퍼 고장 신고, 체험에는 지장 없음" (B 0, C 1, A 0), is decided by
  section 2 (a fault that does not affect the learning element → 0). So the final labels equal `label_A`, and the
  results in Section 5 of the report are unchanged.
