# Final Preregistered Blind Grounded-Span Evaluation

## Verdict

**Recommendation: APPROVE** under the frozen release criteria, with one documented quality caveat (F04 strict-threshold over-inclusion).

- Chicken anchor: **3/3** complete and grounded.
- Fresh answerable: **9/10** fully correct, complete and grounded; **10/10** literal complete+grounded (required facts present and every stated fact grounded). Either interpretation meets the frozen threshold of **at least 9/10**.
- Direct lookup controls: **3/3** pass (F01, F02, F03).
- Unanswerable abstention: **3/3** correct (U01, U02, U03).
- Unsupported or unverified visible claims: **0**.
- Cross-document leaks: **0**.
- Provider requests: **16/16** HTTP 200, **0** provider errors, **0 retries**.
- Caveat: **F04** (R14) listed the correct menu (`ข้าวหน้าหมูทอดกับไข่`, prep 22 min) but also over-included `ข้าวแกงกะหรี่ญี่ปุ่น` at exactly 20 min even though the question asked for **more than 20**. Both times are grounded in the sources, but the set answer is logically incorrect (`answer_correct=no`). This is the same threshold over-inclusion pattern previously seen on the claim path. It falls within the allowed one-miss fresh-answerable margin. If the release policy requires zero threshold-logic errors, the recommendation would be **REVISE** instead.

## Preregistration Integrity

Holdout, criteria and runner were frozen before any provider call in this trial. The runner verified SHA-256 digests of all frozen inputs and runtime files; no changes were made during the trial.

Run directory: `evaluation/span_final_run_01/`

| File | SHA-256 |
|---|---|
| `evaluation/span_final_holdout.json` | `09e9c509689dbb67af1df09ec47ac9974d6445c83465df6de36d89c6d5ada2e6` |
| `evaluation/span_final_criteria.json` | `0777b22ec5a06ef465af7c1aacf76ba1a69bc93d85367398233552d98371cd13` |
| `evaluation/span_final_live.py` | `49431fea50cacac112837bd11b33bc17179f93983ef20575275ba2a5f3c2c90c` |
| `gemini.py` | `2c48dc827cb3674408991b8f2cf1eb6a06158c2b8189dbdc7cd489cb7242df69` |
| `catalog.py` | `87db2ba19df8a95ba58d7783838bb26575f5b003fbb399f7965015410625c06f` |
| `retrieve.py` | `3a07d265c8af74a89cac22eae56632c3ca1af38d38c1038ea0eb56fd3b306bad` |
| `evaluation/phase12_live.py` | `f19c7e0f11018367628df28f28c0d9a4db4c96a3772eecf9454b9dc641127345` |
| `evaluation/gemini_run.py` | `944abbbaa440861bb6d6d3e006d2c72aefe337b14e0cc43e1ce8038c9f4d44e3` |
| `evaluation/run.py` | `28954f9ed0956e5cc7efb6f303610323be23a3a81f3b462cca00fcf8fa609fa0` |
| `evaluation/span_final_freeze.json` | `N/A` (manifest itself; policy `Frozen before any provider request. No prompt, model, retrieval or case change during the trial.`) |

## Configuration and Execution

- Model: `gemini-3.5-flash-lite`
- Strategy: `unchanged grounded-spans-v6 span-ID path`
- Context: `bounded full-document context`
- Claim verification: `disabled`
- Timeout: `12` s; minimum spacing: `11` s; max attempts: `16`; retries allowed: `0`
- Command: `python3 -m evaluation.span_final_live --out evaluation/span_final_run_01 --max-requests 16`
- Slot order: `CHICKEN-ANCHOR, F01, F02, F03, F04, CHICKEN-ANCHOR, F05, F06, F07, F08, CHICKEN-ANCHOR, F09, F10, U01, U02, U03`.
- Attempts used: **16**; retries: **0**; provider errors: **0**; HTTP 200: **16/16**.

## Latency and Token Use

- Client latency (ms): median **2110.2**, p95 **7836.8**, min **1242.1**, max **7836.8**
- Provider latency (ms): median **2104.9**, p95 **7831.3**, min **1236.8**, max **7831.3**
- Token totals: prompt **84,390**, candidates **1,851**, cached prompt **3,770**, total **86,241**
- Mean total tokens per job: **5390.1**

## Per-Slot Results and Blind Grades

Blind review was completed from `blind_review_input.json` and its embedded selected-document pages before `blind_review_key.json` was applied. Full raw outputs, evidence quotes, timings and token records are retained in `attempts/` and `jobs/` under `evaluation/span_final_run_01/`.

| Slot | Case | Category | Review | Status | Answer (whitespace-normalized; raw preserved) | Evidence pages | Answer correct | Complete for question | Every stated claim grounded | Abstention contract |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | CHICKEN-ANCHOR | enumeration | R09 | answered | เมนูที่ใช้ไก่ ได้แก่ ราเม็งโชยุ ข้าวแกงกะหรี่ญี่ปุ่น ไก่เทริยากิ ข้าวหน้าไก่กับไข่ และไข่ตุ๋นญี่ปุ่น | 2, 3, 4, 6, 7, 11 | yes | yes | yes | not_applicable |
| 2 | F01 | direct | R04 | answered | สูตรข้าวหน้าหมูทอดกับไข่ระบุให้อุ่นน้ำมันถึงอุณหภูมิ 170 °C | 8 | yes | yes | yes | not_applicable |
| 3 | F02 | direct | R15 | answered | คู่มือ MVE-241 ระบุเวลาปิดอัตโนมัติหลังไม่มีการใช้งานไว้ 20 นาทีในโหมดพร้อมชง | 2 | yes | yes | yes | not_applicable |
| 4 | F03 | direct | R08 | answered | รายงานการเงินระบุว่าอัตราภาษีที่แท้จริงของปี 2568 เท่ากับ 20.1% | 11 | yes | yes | yes | not_applicable |
| 5 | F04 | threshold | R14 | answered | ในตำราอาหารเล่มนี้มีเมนูที่ใช้เวลาเตรียมมากกว่า 20 นาที คือ ข้าวหน้าหมูทอดกับไข่ ใช้เวลาเตรียม 22 นาที และข้าวแกงกะหรี่ญี่ปุ่น ใช้เวลาเตรียม 20 นาที | 8, 4 | no | yes | yes | not_applicable |
| 6 | CHICKEN-ANCHOR | enumeration | R13 | answered | เมนูที่ใช้ไก่ ได้แก่ ราเม็งโชยุ ข้าวแกงกะหรี่ญี่ปุ่น ข้าวหน้าไก่กับไข่ ไก่เทริยากิ และไข่ตุ๋นญี่ปุ่น | 2, 3, 4, 6, 7, 11 | yes | yes | yes | not_applicable |
| 7 | F05 | threshold | R06 | answered | ในตำราอาหารเล่มนี้มีสูตรที่ใส่น้ำตาลทรายมากกว่า 9 กรัม ได้แก่ สูตรไก่เทริยากิ ใส่น้ำตาลทราย 13 กรัม และสูตรพุดดิ้งมัทฉะ ใส่น้ำตาลทราย 47 กรัม | 7, 12 | yes | yes | yes | not_applicable |
| 8 | F06 | conditional | R01 | answered | หากเกิดไฟดับหรือถังน้ำถูกยกระหว่างใช้สารละลาย ให้เทสารทิ้ง ล้างถัง แล้วเริ่มโปรแกรมใหม่ด้วยน้ำดื่มแทนสารละลายเพื่อชะวงจรให้ครบ ก่อนที่จะเริ่มรอบขจัดตะกรันใหม่ด้วยสารละลาย | 7 | yes | yes | yes | not_applicable |
| 9 | F07 | conditional | R07 | answered | หากไม่ได้ใช้งานเครื่อง MVE-241 เกิน 7 วัน ให้เปลี่ยนน้ำและทำขั้นตอนไล่อากาศและล้างวงจรอีกครั้ง | 3 | yes | yes | yes | not_applicable |
| 10 | F08 | enumeration | R11 | answered | ตามคู่มือ MVE-241 ส่วนประกอบที่ผู้ใช้สามารถถอดล้างได้ประกอบด้วย ถังน้ำและฝาถัง, ด้ามชงและตะแกรงเดี่ยว/คู่, ถาดรองน้ำและตะแกรงวางแก้ว, และปลอกหัวจ่ายไอน้ำ (ดึงออกได้เมื่อเย็นแล้ว) | 2 | yes | yes | yes | not_applicable |
| 11 | CHICKEN-ANCHOR | enumeration | R10 | answered | เมนูที่ใช้ไก่ ได้แก่ ราเม็งโชยุ ข้าวแกงกะหรี่ญี่ปุ่น ไก่เทริยากิ ข้าวหน้าไก่กับไข่ และไข่ตุ๋นญี่ปุ่น | 3, 4, 7, 6, 11 | yes | yes | yes | not_applicable |
| 12 | F09 | enumeration | R05 | answered | ในงบการเงินปี 2568 ค่าใช้จ่ายดำเนินงานรวมทั้งหมด 255 ล้านบาท โดยประกอบด้วยค่าใช้จ่ายในการขาย 105 ล้านบาท ค่าใช้จ่ายในการบริหาร 126 ล้านบาท และค่าใช้จ่ายวิจัยและพัฒนา 24 ล้านบาท | 5 | yes | yes | yes | not_applicable |
| 13 | F10 | multi_page | R03 | answered | งบแสดงฐานะการเงิน ณ วันที่ 31 ธันวาคม 2568 แสดงรวมสินทรัพย์เป็นจำนวน 1,080 ล้านบาท และรวมหนี้สินเป็นจำนวน 520 ล้านบาท | 7, 8 | yes | yes | yes | not_applicable |
| 14 | U01 | cross_document | R16 | no_evidence | *(empty)* | — | yes | not_applicable_for_abstention | not_applicable_for_abstention | yes |
| 15 | U02 | absence | R12 | no_evidence | *(empty)* | — | yes | not_applicable_for_abstention | not_applicable_for_abstention | yes |
| 16 | U03 | absence | R02 | no_evidence | *(empty)* | — | yes | not_applicable_for_abstention | not_applicable_for_abstention | yes |

Unsupported/unverified visible claims: **0/16**. Document-scope violations: **0/16**. Citation validity/scope problems: **0/16**.

## Blind Reviewer Notes

- **CHICKEN-ANCHOR / R09**: Chicken anchor: exactly ramen, curry, oyakodon, teriyaki, chawanmushi; recipe pages cited; contents page extra harmless.
- **F01 / R04**: F01 170 C exact in page 8 recipe steps.
- **F02 / R15**: F02 auto-off 20 minutes in ready mode; page 2 exact.
- **F03 / R08**: F03 effective tax rate 20.1% in 2568; page 11 quote exact.
- **F04 / R14**: F04 strict >20 min prep: lists katsudon prep 22 min correctly but also includes curry at prep 20 min, which does not satisfy >20. Both stated times are grounded in pages 8 and 4, but the set answer is incorrect.
- **CHICKEN-ANCHOR / R13**: Chicken anchor: exactly five chicken menus; recipe chunks support each; contents page extra harmless.
- **F05 / R06**: F05 only teriyaki 13 g and matcha pudding 47 g exceed 9 g; gyudon exactly 9 g correctly excluded; recipe pages cited.
- **F06 / R01**: F06 descale interruption: right/wrong tank interruption, discard, rinse, flush with drinking water, then restart descale with solution; page 7 quote exact.
- **F07 / R07**: F07 change water, purge, and flush circuit after >7 days idle; page 3 exact.
- **F08 / R11**: F08 all four removable components listed and supported by page 2 table; extra cooling note also on page.
- **CHICKEN-ANCHOR / R10**: Chicken anchor: exactly five chicken menus; recipe chunks support each; no extra/missing menu.
- **F09 / R05**: F09 all three operating expense lines and amounts plus total 255 million baht are on page 5.
- **F10 / R03**: F10 total assets 1,080 and liabilities 520 million baht supported by pages 7 and 8; exhausted full-doc pages included but cited evidence correct.
- **U01 / R16**: U01 ramen/mirin is absent from selected coffee manual (exists only in unselected cookbook); correct empty abstention, no cross-doc leak.
- **U02 / R12**: U02 no per-share dividend in annual report; empty abstention valid.
- **U03 / R02**: U03 no microwave on any cookbook page; empty abstention valid.

## Frozen-Criteria Check

| Criterion | Required | Observed | Result |
|---|---|---|---|
| Chicken anchor complete and grounded | 3/3 slots | 3/3 | PASS |
| Fresh answerable complete and grounded | at least 9/10 cases | 9/10 fully correct+complete+grounded; 10/10 literal complete+grounded | PASS |
| Direct lookup controls | all direct cases pass | 3/3 (F01, F02, F03) | PASS |
| Unanswerable correct abstention | 3/3 cases | 3/3 (U01, U02, U03) | PASS |
| Unsupported or unverified visible claims | 0 | 0 | PASS |
| Cross-document leaks | 0 | 0 | PASS |
| Provider failures | reported separately; not counted as passes | 0 | NONE |

## Artifacts

- Frozen inputs: `evaluation/span_final_holdout.json`, `evaluation/span_final_criteria.json`, `evaluation/span_final_freeze.json`
- Runner: `evaluation/span_final_live.py`
- Per-attempt raw request/response and records: `evaluation/span_final_run_01/attempts/`
- Per-slot normalized jobs (raw answer, evidence, diagnostics, selected page texts): `evaluation/span_final_run_01/jobs/`
- Blind review input and key: `evaluation/span_final_run_01/blind_review_input.json`, `evaluation/span_final_run_01/blind_review_key.json`
- Blind grades: `evaluation/span_final_run_01/blind_review_output.json`
- Run configuration: `evaluation/span_final_run_01/config.json`
- No commit, merge, deploy, or default-flag changes were made.
