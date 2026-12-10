# AskSarn

AskSarn ทดลองแก้ปัญหาการถามเอกสารภาษาไทยแล้วตรวจคำตอบกลับถึงหน้าต้นฉบับได้ ผู้ใช้เห็นข้อความอ้างอิงและเลขหน้าเมื่อระบบมีหลักฐาน และเห็นสถานะงดตอบเมื่อระบบหาข้อความรองรับไม่เจอ

**[ลองเดโมบน Render](https://asksarn-demo.onrender.com/)** เดโมสาธารณะใช้ PDF ตัวอย่างหนึ่งไฟล์และกฎสำหรับคำถามเรื่องอนุมัติก่อนเดินทางและกำหนดเบิก ไม่มีช่องอัปโหลดหรือการเรียก LLM

| ลองถาม | ผลที่คาด |
|---|---|
| กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน | “ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง” พร้อม [PDF หน้า 2](https://asksarn-demo.onrender.com/demo/travel-policy-chat.pdf#page=2) |
| พาสัตว์เลี้ยงไปด้วยได้ไหม | “ไม่พบข้อความในเอกสารที่ใช้ตอบคำถามนี้” โดยไม่มีการอ้างอิง |

## สถาปัตยกรรมเดโม

เบราว์เซอร์ส่งคำถามไปที่ `POST /ask` ใน [FastAPI](app.py) ตอนเริ่มระบบ [ingest.py](ingest.py) อ่านชั้นข้อความของ PDF และเก็บเลขหน้าจริง [retrieve.py](retrieve.py) จัดอันดับหน้าด้วย character trigrams และ cosine similarity [answer.py](answer.py) ตรวจรูปแบบคำถามและข้อความหลักฐานก่อนคืน quote กับเลขหน้า คะแนนค้นหาบอกความคล้ายของข้อความ ส่วนการตอบต้องมีหลักฐานที่กฎรองรับ ลิงก์เดิมของเดโมยังเปิด PDF เดินทางได้

## ค้นตามเอกสารในเครื่อง (PR2 ยังไม่ได้ deploy)

เลือกโหมดตอบเพื่อใช้ `POST /ask` กับเอกสารเดินทางฉบับเดิมเท่านั้น เว็บแสดงผลค้นของฉบับนี้แยกไว้แม้งดตอบหรือ API ตอบล้มเหลว หากต้องการเทียบฉบับให้เลือกโหมดค้น ซึ่งไม่มีการสรุปหรือตัดสินว่านโยบายใดใช้กับคุณ

ส่ง `POST /search` เช่น `{"question":"การเบิกค่าเดินทาง","scope":"training"}` ต้องระบุ ID เดียว (`travel` หรือ `training`) หรือเลือก `all` เอง ขอบเขตหายหรือไม่ชัดได้ HTTP 422 ไม่มีการเดาจากคำถาม ตรวจขอบเขตที่เลือกเสมอ

[catalog.py](catalog.py) อ่าน PDF สังเคราะห์จาก fixtures เมื่อเริ่มแอป ฉบับอบรมมาจากเอกสารตัวอย่าง training.pdf ของโครงการ ตรวจสิทธิ์เผยแพร่ก่อนเปิดสาธารณะ เก็บ bytes และ SHA-256 คู่กับหน้าเพื่อให้ลิงก์เปิดรุ่นเดียวกับที่ค้น แม้ชื่อซ้ำกัน เปลี่ยนไฟล์แล้วต้องเริ่มแอปใหม่ รุ่นเก่าไม่มีคลังย้อนหลัง

ค้นเฉพาะฉบับที่เลือกด้วยคะแนนเดิมซึ่งคำนวณทีละหน้าได้อิสระ รวมอันดับสูงสุด 3 หน้า (`related`) หรือคืน `no_match` หน้าตัวอย่างสั้นจึงแสดงข้อความทั้งหน้าตามที่อ่านได้เพื่อรักษาเงื่อนไขรอบคำที่พบ ข้ามและแจ้งหน้าว่างหรือหน้าที่พบอักขระผิดปกติ ถ้าไม่มีหน้าอ่านได้เลยจะเริ่มแอปไม่ได้ วิธีนี้ตรวจข้อความตกหล่นหรือเพี้ยนทุกแบบไม่ได้

### ตรวจในเบราว์เซอร์หลังเปิดแอปตามคำสั่งด้านล่าง

- ค้น “การเบิกค่าเดินทาง” ทุกฉบับ ตรวจสองผลหน้า 2 แล้วเลือกทีละฉบับ เดินทางมี 30 วัน อบรมมี 15 วัน ผลเดิมต้องหายเมื่อเปลี่ยนขอบเขต
- กดเลขหน้าแล้วเทียบข้อความ หาก viewer ไม่ข้ามไปหน้า 2 ให้กด “เปิดไฟล์เต็ม” และเลือกหน้า 2 เอง
- ค้น “ดาราศาสตร์” ต้องไม่มีผล เปลี่ยนเป็นโหมดตอบ ลองตัวอย่างทั้งสองด้านบน แยกคำตอบออกจากผลค้น
- ให้ผู้ใช้ใหม่หากำหนดเบิกค่าอบรมและเปิดหลักฐานโดยไม่บอกปุ่ม บันทึกจุดที่ลังเลและหน้าที่เปิดได้จริง ขั้นนี้ยังรอผู้ทดลอง

หากต้องย้อนกลับ ให้ใช้รุ่นก่อน PR2 ที่ `443070e` ใน checkout แยกแล้วรัน smoke อีกครั้ง ไม่มีข้อมูลถาวรให้ย้าย

## ผลทดลอง LLM แบบออฟไลน์

| การทดลอง | ผลจากบันทึกที่เก็บไว้ |
|---|---|
| Gemma 3 4B บน document holdout รอบแรก | ใช้ PDF สังเคราะห์ใหม่ 2 ฉบับและ 12 คำถาม ค้นเจอหน้าหลักฐานอันดับแรก 7/7 ตอบถูกครบพร้อมอ้างอิง 6/7 ตอบเกินหลักฐาน 2/5 และตอบไม่ครบ 1/7 ข้อความที่อ้างทั้ง 9 ข้อตรงกับ PDF ค่า median end-to-end ประมาณ 902 ms |
| Gemma และ Qwen ตรวจหลักฐานที่ตรึงไว้ 18 เคส | Gemma V0/V1 รับหลักฐานไม่พอ 3/4 ทั้งคู่ และรับหลักฐานไม่ครบ 4/4 ทั้งคู่ Qwen รับหลักฐานไม่พอ 0/4 แต่ยังรับหลักฐานไม่ครบ 3/4 และปฏิเสธหลักฐานที่รองรับคำตอบ 2/10 ไม่มี model error ในทั้งสามรอบ |

ตรวจตัวเลขจากรายงานและผลที่บันทึกไว้โดยไม่รันโมเดลซ้ำ แถวที่สองวัดเฉพาะตัวตรวจหลักฐานบนชุด diagnostic เดิม ไม่มีการสร้างคำตอบใหม่ จึงใช้แทน end-to-end QA หรือ fresh holdout ไม่ได้ Qwen ยังพลาดเกณฑ์ความครบถ้วนและปฏิเสธข้อความที่ตอบได้เกินเกณฑ์ จึงเก็บ V0 เป็นตัวควบคุมการทดลองและคงเดโมสาธารณะเป็นระบบกฎ

## รันบนเครื่องด้วย Python 3.12

รันจากราก repo ใน PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q
.\.venv\Scripts\python.exe -B -m scripts.check_demo
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

เปิด [http://127.0.0.1:8000](http://127.0.0.1:8000) เมื่อรัน Uvicorn แล้ว หากโปรแกรมดู PDF ไม่เลื่อนไปตามลิงก์ ให้เปิดหน้าตามเลขที่แสดง

### อ่านผล smoke check

หลังติดตั้ง dependency แล้ว เทสต์และ smoke check รันออฟไลน์ผ่าน FastAPI TestClient โดยไม่ต้องเปิดเซิร์ฟเวอร์หรือโมเดล คำสั่ง smoke ตรวจ PDF ที่ลิงก์ส่งกลับ เปรียบเทียบไฟล์กับต้นฉบับและตรวจข้อความบนหน้า 2 จากนั้นส่งคำถามสามแบบซ้ำแบบเรียงกัน ค่าเริ่มต้นรวม 30 POST

- `counts` แยกคำตอบ การงดตอบ คำถามที่ถูกปฏิเสธตามที่คาด และข้อผิดพลาด ส่วนการตรวจ PDF แสดงใน `checks.source_pdf`
- `startup_ms` วัดเวลาที่ TestClient เริ่มแอปและโหลดเอกสาร ส่วน `warm_post` รายงานจำนวน POST หลังโหลด พร้อม p50 และ p95 แบบ nearest-rank ไม่รวม GET PDF เวลาเหล่านี้วัดในโปรเซสเดียว จึงไม่รวม network หรือเวลาที่ Render เริ่มบริการ
- `failures.stage` ใช้ `ingestion` หากเริ่มไม่ได้ และ `request` หากตรวจคำขอหลังเริ่มแอปแล้วไม่ผ่าน รายงานใช้ชื่อ check, HTTP status หรือชนิด exception โดยไม่พิมพ์คำถามและเนื้อหา PDF คำสั่งคืน exit code 1 เมื่อพบ failure และใช้ `null` เมื่อยังวัดเวลาไม่ได้

**ลองตามรอยหนึ่งเคส** เปิด [tests/test_demo_smoke.py](tests/test_demo_smoke.py) แล้วรันเทสต์ไฟล์หายด้านล่าง ดูว่าแอปยังไม่รับ POST เมื่อไฟล์โหลดไม่ได้ จากนั้นเทสต์คัดลอก PDF ไปยัง path ชั่วคราวเดิมและยืนยันว่ารันใหม่ผ่านโดยไม่แตะ fixture ต้นฉบับ

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests/test_demo_smoke.py::test_missing_document_startup_and_recovery
```

[GitHub Actions](.github/workflows/tests.yml) รัน pytest และ smoke บน Python 3.12 โดยตรวจความถูกต้องของผล ไม่กำหนดเพดาน latency ใน CI เดโมอ่านได้เฉพาะ PDF ที่มีชั้นข้อความ และคำถามนอกสำนวนที่กฎรองรับอาจได้รับสถานะงดตอบแม้เอกสารมีข้อมูล

## Render release runbook

Use the existing asksarn-demo GitHub-linked Python web service. Compare dashboard settings manually with [the reference template](render.template.yaml). Never sync it or create a duplicate. Docker is a local and CI packaging check only. No deploy hook or Actions deployment job.

1. Before changing settings or merging, record the live SHA, previous settings and rollback availability. Confirm PDF publication rights, Git integration, runtime, account permissions and existing auto-deploy. Settings changes can deploy immediately. Keep automatic releases off during migration. If CI gating is unavailable, leave it off and require manual approval after green main checks.
2. Target main, root blank, Python 3.12 via .python-version (check for overriding PYTHON_VERSION), build `python -m pip install -r requirements.txt`, start `python -m uvicorn app:app --host 0.0.0.0 --port "$PORT" --no-access-log`. Render supplies PORT and RENDER_GIT_COMMIT. No app secrets. Use /health only once the candidate supports it. For the first migration coordinate the switch after green main CI. An older revision may require / instead.
3. Review feature into develop then release develop into main. Require Offline checks before merge where supported. Select After CI Checks Pass for subsequent main releases. Verify actual main SHA and successful checks in GitHub and compare Render Events. Never bypass checks with a deploy hook.
4. After authorized release run `python scripts/check_release.py https://asksarn-demo.onrender.com` without optimization. Compare printed revision to main. Open both PDFs on page 2. Check startup logs for document count and elapsed time. Readiness wait includes polling. Use scripts.check_demo separately for warm local latency.
5. If startup, attribution or smoke fails, pause automatic deploys. Restore compatible health path and settings, select the last known good successful deploy in Events and roll back. Verify its SHA and supported routes (legacy home, ask and PDF for older builds). Revert the bad change via reviewed Git changes before restoring CI gating. Check auto-deploy again after rollback.

Local rehearsal: extract a known revision with `git archive` into an empty directory, install its requirements in a temporary environment, start on loopback and run that revision's smoke checks. No persistent data migration. Python patch, base image and transitive dependencies can change between builds.
