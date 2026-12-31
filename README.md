# AskSarn

AskSarn ทดลองแก้ปัญหาการถามเอกสารภาษาไทยแล้วตรวจคำตอบกลับถึงหน้าต้นฉบับได้ ผู้ใช้เห็นข้อความอ้างอิงและเลขหน้าเมื่อระบบมีหลักฐาน และเห็นสถานะงดตอบเมื่อระบบหาข้อความรองรับไม่เจอ

**[ลองเดโมบน Render](https://asksarn-demo.onrender.com/)** เดโม Phase 1 ใช้ PDF สังเคราะห์สามฉบับเป็นเอกสารหลัก ได้แก่ ตำราอาหารญี่ปุ่น คู่มือเครื่องชงกาแฟ และรายงานการเงินประจำปี พร้อมเอกสารเดินทางและอบรมเดิม ค่าเริ่มต้นแสดงข้อความที่เกี่ยวข้องจากเอกสารที่เลือก และคงกฎเดิมสำหรับการเดินทาง ไม่มีช่องอัปโหลด และไม่เรียก LLM เว้นแต่ผู้ดูแลเปิดโหมด AI สำหรับเอกสารตัวอย่างเพิ่มเติมเป็นรายระบบ

| ลองถาม | ผลที่คาด |
|---|---|
| กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน | “ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง” พร้อม [PDF หน้า 2](https://asksarn-demo.onrender.com/demo/travel-policy-chat.pdf#page=2) |
| พาสัตว์เลี้ยงไปด้วยได้ไหม | “ไม่พบข้อความในเอกสารที่ใช้ตอบคำถามนี้” โดยไม่มีการอ้างอิง |

## สถาปัตยกรรมเดโม

เบราว์เซอร์ส่งคำถามไปที่ `POST /ask` ใน [FastAPI](app.py) ตอนเริ่มระบบ [ingest.py](ingest.py) อ่านชั้นข้อความของ PDF และเก็บเลขหน้าจริง [retrieve.py](retrieve.py) จัดอันดับหน้าด้วย character trigrams และ cosine similarity [answer.py](answer.py) ตรวจรูปแบบคำถามและข้อความหลักฐานก่อนคืน quote กับเลขหน้า คะแนนค้นหาบอกความคล้ายของข้อความ ส่วนการตอบต้องมีหลักฐานที่กฎรองรับ ลิงก์เดิมของเดโมยังเปิด PDF เดินทางได้

## ค้นตามเอกสารในเครื่อง (PR2 ยังไม่ได้ deploy)

เลือกโหมดตอบเพื่อใช้ `POST /ask` กับเอกสารเดินทางฉบับเดิมเท่านั้น เว็บแสดงผลค้นของฉบับนี้แยกไว้แม้งดตอบหรือ API ตอบล้มเหลว หากต้องการเทียบฉบับให้เลือกโหมดค้น ซึ่งไม่มีการสรุปหรือตัดสินว่านโยบายใดใช้กับคุณ

ส่ง `POST /search` เช่น `{"question":"การเบิกค่าเดินทาง","scope":"training"}` ต้องระบุ ID เดียวจาก `GET /documents` (`japanese-cookbook`, `coffee-machine-manual`, `annual-financial-report`, `travel`, `training`) หรือเลือก `all` เอง ขอบเขตหายหรือไม่ชัดได้ HTTP 422 ไม่มีการเดาจากคำถาม ตรวจขอบเขตที่เลือกเสมอ

[catalog.py](catalog.py) อ่าน PDF สังเคราะห์จาก `new_documents/` และ `fixtures/` ตาม registry ใน `app.py` เมื่อเริ่มแอป ฉบับอบรมมาจากเอกสารตัวอย่าง training.pdf ของโครงการ ตรวจสิทธิ์เผยแพร่ก่อนเปิดสาธารณะ เก็บ bytes และ SHA-256 คู่กับหน้าเพื่อให้ลิงก์เปิดรุ่นเดียวกับที่ค้น แม้ชื่อซ้ำกัน เปลี่ยนไฟล์แล้วต้องเริ่มแอปใหม่ รุ่นเก่าไม่มีคลังย้อนหลัง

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

ตรวจตัวเลขจากรายงานและผลที่บันทึกไว้โดยไม่รันโมเดลซ้ำ แถวที่สองวัดเฉพาะตัวตรวจหลักฐานบนชุด diagnostic เดิม ไม่มีการสร้างคำตอบใหม่ จึงใช้แทน end-to-end QA หรือ fresh holdout ไม่ได้ Qwen ยังพลาดเกณฑ์ความครบถ้วนและปฏิเสธข้อความที่ตอบได้เกินเกณฑ์ จึงเก็บ V0 เป็นตัวควบคุมการทดลองและคงค่าเริ่มต้นของเดโมสาธารณะเป็นระบบกฎ

## โหมด AI สำหรับเอกสารตัวอย่าง (เลือกเปิด)

ค่าเริ่มต้นปิด (`ASKSARN_PUBLIC_GEMINI=0`) เดโมจึงค้นข้อความที่เกี่ยวข้องในเอกสารที่เลือก คงกฎเดิมสำหรับการเดินทาง และไม่มีการส่งข้อมูลออก หากผู้ดูแลตั้งใจเปิด ระบบจะใช้ Gemini เฉพาะ PDF ตัวอย่างที่ฝังในแอป (ทั้งห้า ID จาก `GET /documents`) ผ่าน `POST /ask` ที่ระบุ `scope` เท่านั้น ไม่มีอัปโหลด ไม่รับ path จากผู้ใช้ และไม่ใช้กับ `/private` ผู้ใช้เห็นข้อความแจ้งก่อนถามว่าคำถามและข้อความ PDF ที่เกี่ยวข้องจะถูกส่งไปยัง Google

สำหรับ localhost ใช้คำสั่งเดียวเพื่อเปิด Gemini โดยอ่าน key จาก `.env`
หรือ environment ที่ตั้งไว้แล้ว

```powershell
.\scripts\run_local_gemini.ps1
```

เปิด http://127.0.0.1:8000 และหยุดด้วย Ctrl+C คำสั่งนี้เปิด cloud flags
เฉพาะช่วงที่เซิร์ฟเวอร์ทำงาน หากยังไม่มี key ให้ใส่ `GEMINI_API_KEY`
ในไฟล์ `.env` ที่โฟลเดอร์หลักของโครงการ

เปิดใน process ของเซิร์ฟเวอร์ (ไม่ใช่ `.env` เพราะเว็บเซิร์ฟเวอร์ไม่อ่านไฟล์นี้):

```powershell
$env:ASKSARN_PUBLIC_GEMINI = "1"
$env:ASKSARN_ALLOW_CLOUD = "1"
$env:GEMINI_API_KEY = Read-Host "Gemini API key" -MaskInput
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
$env:ASKSARN_PUBLIC_GEMINI_TIMEOUT = "12"
$env:ASKSARN_PUBLIC_GEMINI_RPM = "6"
$env:ASKSARN_PUBLIC_GEMINI_CONCURRENCY = "2"
$env:ASKSARN_PUBLIC_GEMINI_MAX_CALLS = "200"
```

ตรวจว่าเปิดจริงด้วย `GET /config` (ต้องได้ `{"public_gemini":true}`) และหน้าเว็บต้องแสดงป้าย AI กับข้อความแจ้ง จากนั้นถามคำถามในเอกสารที่เลือก ระบบค้นจากเอกสารนั้นก่อน ถ้าไม่พบหน้าที่ยืนยันได้จะงดตอบโดยไม่เรียกโมเดล ถ้าเรียกแล้วคำตอบหรือ citation ไม่ผ่านการตรวจ จะคืน HTTP 503 แยกจากสถานะ `no_evidence` และไม่ส่งรายละเอียด provider กลับไป

เพดานในหน่วยความจำมีผลต่อหนึ่ง process และรีเซ็ตเมื่อรีสตาร์ต: RPM ต่อ client, จำนวนคำขอพร้อมกัน, และจำนวนครั้งรวม `ASKSARN_PUBLIC_GEMINI_MAX_CALLS` หากต้องคุมค่าใช้จ่ายแบบบังคับใช้ ให้ตั้ง quota/งบประมาณฝั่ง Google Cloud ด้วย เพราะตัวนับในแอปไม่แชร์ข้าม worker และไม่ได้แทนที่เพดานของผู้ให้บริการ ไม่บันทึกคำถาม ข้อความ PDF หรือ key ลง log และปิด access log ตาม runbook

ย้อนกลับ: ตั้ง `ASKSARN_PUBLIC_GEMINI=0` หรือลบตัวแปร แล้วรีสตาร์ต ตรวจ `/config` ว่าเป็น `false`; หากต้องการปิดคลาวด์ทั้งระบบให้ตั้ง `ASKSARN_ALLOW_CLOUD=0` ด้วย ไม่มีข้อมูลถาวรให้ย้าย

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

[ผลประเมิน Phase 5 และข้อจำกัด](evaluation/phase5_results/README.md) ใช้ชุดพัฒนาสังเคราะห์เท่านั้น ค่าเริ่มต้นของเดโมสาธารณะยังใช้กฎเดิม และโหมด AI สำหรับ PDF ตัวอย่างต้องเปิดเป็นรายระบบตามหัวข้อด้านบน

## PR4 · PDF ส่วนตัวเฉพาะเครื่อง

[คู่มือทดลอง Gemini และ dry run](GEMINI.md) · ปิดคลาวด์ไว้โดยปริยาย หากเปิดและยินยอม ระบบจะส่งคำถามและข้อความจากเอกสารที่เลือกไปยัง Google ใช้เฉพาะข้อมูลสังเคราะห์

ปิดไว้โดยปริยาย ทั้งหน้าเว็บและ API ใต้ `/private` จะตอบ 404 เมื่อปิด หรือเมื่อพบตัวแปร `RENDER` ห้ามเปิดผ่าน proxy, tunnel, LAN หรือเครื่องที่แชร์กับคนอื่น ระบบนี้ไม่มีบัญชีผู้ใช้ ใช้เฉพาะไฟล์ที่เชื่อถือได้บนเครื่องส่วนตัว

เปิด PowerShell ใน root ของ checkout นี้ ใช้ Python 3.12 แบบ 64 บิต

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
$env:ASKSARN_PRIVATE = "1"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8010 --workers 1 --no-proxy-headers --no-access-log
```

เปิด [พื้นที่ส่วนตัว](http://127.0.0.1:8010/private) หรือเข้าจากหน้าแรกในพอร์ตเดียวกัน ใช้หนึ่ง process และไม่เปิด reload เพราะ restart จะล้างเอกสารทั้งหมด เมื่อเลิกใช้กด Ctrl+C แล้วปิด flag ใน shell เดิม

```powershell
Remove-Item Env:ASKSARN_PRIVATE -ErrorAction SilentlyContinue
```

### ลองด้วยข้อมูลสังเคราะห์

1. เพิ่ม `fixtures/travel-policy-chat.pdf` ตรวจชื่อ ขนาด จำนวนหน้า และตัวอย่าง 600 ตัวอักษรแรกของหน้าแรกที่อ่านได้
2. ถาม “กลับจากเดินทางแล้วต้องยื่นเบิกภายในกี่วัน” ตรวจคำตอบ 30 วันและกดหน้า 2 ถ้า viewer ไม่เลื่อนให้เลือกเลขหน้าเอง
3. เพิ่ม `fixtures/training.pdf` เลือกฉบับอบรม ค้น “การเบิกค่าเดินทาง” ตรวจผลค้น 15 วัน ระบบตอบตามกฎเดิมอาจงดตอบ ข้อความที่คล้ายกันไม่ได้ยืนยันคำตอบ
4. เปิดหน้าต่าง InPrivate แยก session ตรวจว่ารายการว่างและเปิด URL ส่วนตัวเดิมไม่ได้ ลบไฟล์จากหน้าต่างแรกแล้วลองเปิด URL ใหม่อีกครั้ง
5. ปิดและเปิด server ใหม่ ตรวจว่ารายการว่าง โหมดสาธารณะยังใช้เฉพาะเอกสารเดโม

### ขอบเขตและอายุข้อมูล

- สูงสุด 3 PDF ต่อ session ไฟล์ละ 5 MiB, 50 หน้า, 500,000 ตัวอักษร อ่านทีละไฟล์ใน process ลูก จำกัด 15 วินาทีสำหรับการแยกข้อความ และหน่วยความจำ 512 MiB (Windows Job Object process commit หรือ Linux address space) หากตั้งเพดานไม่ได้จะอ่านไม่สำเร็จ ระบบอื่นยังไม่รองรับ ไม่ใช่ sandbox สำหรับ PDF อันตราย
- ใช้ PDF ที่เลือกคัดลอกข้อความได้ ไม่รับไฟล์เข้ารหัสหรือสแกนล้วน ไม่มี OCR โหมด strict อาจปฏิเสธ PDF ที่ viewer เปิดได้ หน้าว่างหรืออ่านเสียจะมีคำเตือนเมื่อยังมีหน้าอื่นใช้ได้ ฟอนต์ ตาราง และลำดับภาษาไทยอาจเพี้ยน ตรวจ PDF จริงเสมอ
- ส่ง bytes ไปยังเซิร์ฟเวอร์ loopback เท่านั้น ไม่เขียนไฟล์อัปโหลดลงดิสก์ โหมด rules และ extractive ไม่เรียก AI ภายนอก เก็บต้นฉบับ ข้อความ และรายการหน้าที่ใช้ค้นใน RAM คำนวณ trigram เมื่อค้น ไม่มี cache ผลค้นฝั่งเซิร์ฟเวอร์
- Cookie แบบ HttpOnly และ SameSite Strict ระบุ session แท็บใน browser profile เดียวกันแชร์เอกสารได้ cookie ไม่แยกตามพอร์ต ห้ามใช้ร่วมกับบริการท้องถิ่นที่ไม่เชื่อถือ ใช้ ID สุ่มและตรวจเจ้าของก่อนอ่าน ค้น เปิด PDF หรือลบ
- การเรียกข้อมูลส่วนตัวต่ออายุ session เมื่อไม่มีการเรียก 30 นาที ระบบปฏิเสธทันทีที่เข้าถึงอีกครั้ง และกวาดหน่วยความจำทุก 5 นาที ลบเองได้ทันที เริ่ม process ใหม่จะได้ store ว่าง การปิดแท็บอย่างเดียวไม่สั่งลบ
- การลบตัดการเข้าถึงครั้งถัดไป ไม่รับประกันการล้าง RAM หรือ swap แบบถาวร ข้อมูลที่ส่งออกไปแล้ว คำขอที่กำลังทำงาน แท็บอื่นที่ยังแสดงผล สำเนาใน viewer และไฟล์ดาวน์โหลดอาจยังอยู่ ปิดแท็บและลบสำเนาเอง
- คำตอบจำกัดกฎเดินทางเดิม ค้นเฉพาะไฟล์ที่เลือก ตรวจข้อความที่อ้างและเงื่อนไขเอง โดยเฉพาะเอกสารที่มีหลายข้อกำหนด ก่อนรองรับหลายผู้ใช้ต้องเพิ่มการยืนยันตัวตน เพดานรวมทั้งระบบ การแยก parser และการตรวจการลบที่เข้มขึ้น

ทดสอบด้วย `python -m pytest -q tests/test_private.py` ส่วน `scripts/check_release.py` ใช้กับโหมดสาธารณะเท่านั้นและตรวจว่า /private ปิดอยู่

## Offline development evaluation

See [PR4 baseline, reproduction commands and review protocol](evaluation/README.md). This synthetic development run is separate from historical holdouts and the public demo.

## Experimental private answer selection

The default remains the original travel rules. See [PR4.7 local setup, comparison and review protocol](evaluation/selection_results/README.md) for the optional extractive strategy.


### Phase 1 multi-domain local verification

The three primary PDFs are the original synthetic documents under `new_documents/`.
Their SHA-256 hashes match the frozen evaluation manifest; the 15-question answer
key and offline baseline under `evaluation/multidomain_mini_v1/` are preserved.
The catalog provides document names, descriptions, suggestions and revision URLs.
In offline mode, scoped `/ask` for a primary document returns the same related
evidence as `/search`. The existing unscoped travel answer and legacy training
behavior are preserved. Public Gemini remains opt-in. The unchanged offline score threshold can return no match for short questions on these longer PDFs; the suggested search phrases provide concrete starting points.

Run from the repository root with Python 3.12:

```powershell
$env:ASKSARN_ALLOW_CLOUD = "0"
$env:ASKSARN_PUBLIC_GEMINI = "0"
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_demo
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_public_gemini
```

The Gemini smoke check uses a mock by default. Browser checks use the existing
`scripts/check_public_browser.cjs` with a local server and Playwright.


For Phase 2.1 public RAG evidence coverage, citation normalization, opt-in context expansion and offline evaluation commands, see [RAG reliability handoff](evaluation/RAG_RELIABILITY.md).


### English questions on text PDFs

The default grounded Gemini prompt asks for English answers to English
questions and Thai answers to Thai questions. Quotes remain in the original
language. A `no_evidence` response keeps the answer and evidence empty.
The chat displays an abstention in the question language. For the English
UI wording, AskSarn looks for Latin letters without Thai consonants. Mixed
scripts and cross-language retrieval are best effort. Scans are outside this
scope. Existing retrieval thresholds and experimental settings are unchanged.

Run `python -B -m pytest tests/test_english_qa.py` and
`python -B -m scripts.check_browser_upload` for offline checks. The two-page
native PDF has similar access requests with different times and owners.
The Gemini candidate ranking finds the relevant page first for both supported
questions. The separate thresholded `/search` misses the lab cutoff paraphrase.
Retrieval also returns candidates for an unsupported fee question. The mocked
provider exercises the abstention path. These checks do not measure live
model accuracy.

### Document discovery

Generic requests include “ถามอะไรได้บ้าง”, “เอกสารนี้เกี่ยวกับอะไร”,
“What can I ask about this document?” and “Suggest questions”. Uploads
with Latin letters and no Thai consonants in the sampled pages default
to an English suggestions button. Normal
content-specific questions retain their usual search or answer path.

The checked-in `discovery_cache.json` supplies revision-bound questions where
available. Startup checks the original quotations and page numbers. On a miss,
or when an overview is requested from a questions-only cache, enabled Gemini
analyzes at most three evenly spaced readable pages (4,000 characters per page).
It requests an overview, topics and example questions in the language of the help request. Every citation must
match its submitted page using the same grounding check as Gemini answers.
Failed or unverified responses are not cached. The overview describes sampled
content; it may omit topics from other pages.

One verified generated result is retained per indexed revision. It is reused
only for the matching help language. A successful language switch replaces
the previous generated result. The shipped Thai cache stays separate. Upload caches belong to the owning document/session and expire with
it. Public settings and limits apply, and uploads require explicit cloud
consent. Opening the document list does not call Gemini. When cloud generation
is unavailable, existing verified questions remain usable.

The optional local cache refresh is
`python -X utf8 -m scripts.generate_discovery --max-requests 3`.
The targeted live smoke test is `python -X utf8 -m scripts.smoke_discovery`
(maximum eight attempts per invocation, using bundled and synthetic PDFs only).

For a local public Gemini session, set `ASKSARN_PUBLIC_CONTEXT_PAGES=7` when
using the expanded context. Public cloud flags remain off by default.


### Restricted public PDF upload beta

The upload beta is disabled by default. The existing loopback-only private
routes remain separate. Beta sessions are memory-only, limited to one PDF,
5 MiB, 50 pages and 15 minutes of inactivity. Delete the document to replace
it. A restart clears all sessions. An invite code is required by default.
AskSarn asks for consent once per document and session before the first
Gemini question or discovery request. Questions, selected document text and
page numbers can then be sent to Google Gemini. Deletion, replacement,
session expiry and a new session reset consent. Deleting a document cannot
retract data already sent to Google.

For a local synthetic test, set `ASKSARN_UPLOAD_BETA=1` and supply
`ASKSARN_UPLOAD_CODE` from a secret store. Enable
`ASKSARN_ALLOW_CLOUD=1` and `ASKSARN_PUBLIC_GEMINI=1` with a configured
`GEMINI_API_KEY` for answers. Set `ASKSARN_PUBLIC_CONTEXT_PAGES=7`.
Run one Uvicorn worker and open `/upload-beta`. Disable upload and Gemini
independently by setting their respective flags to 0.

Hosted beta additionally requires `ASKSARN_UPLOAD_ORIGIN` equal to the
exact HTTPS origin. Hosted cookies use Secure, HttpOnly and SameSite=Strict.
Hosted mode (`RENDER` or `ASKSARN_UPLOAD_HOSTED=1`) opens the main chat
from `/upload-beta`. The browser extracts Thai text in an opaque PDF.js
frame and sends only JSON containing `name` and an ordered `pages` array
of strings. Empty strings preserve physical page numbers. The server limits
the stream to 5 MiB before decoding and accepts up to 500,000 characters.
Citations verify quotes against that text snapshot and open only the cited
page. Use **Open local PDF** to browse or jump to any physical page, including
blank pages. Only the original tab can display the matching local file.
Reloading keeps the session snapshot and consent but releases the local
viewer. To view the PDF again, delete the snapshot and select the file again.
Upload never invokes a provider.
Local beta outside hosted mode retains its raw PDF endpoint and downloads.
See [browser checks](pdf-local/README.md) for offline verification.

Set `ASKSARN_UPLOAD_REQUIRE_INVITE=0` to open anonymous sessions on the hosted
HTTPS beta. The invite form is skipped. Only `0`, `1` and an unset value are
accepted. `0` outside hosted mode and all other values disable beta access.
Both modes share the existing caps on login attempts, sessions, upload size,
snapshot memory, concurrency and the Gemini process budget. Anonymous mode
also limits each server-observed client address to three active sessions and
ten provider-eligible questions per rolling 15 minutes. All anonymous
sessions share one Gemini RPM bucket. The app uses the ASGI client address
and does not trust raw forwarded headers. Clients behind the same address
share its limits, including when the edge proxy is the only visible address.

### Release candidate

Use the existing `asksarn-demo` service. Configure secrets in the Render
dashboard. Recommended sample mode uses `ASKSARN_ALLOW_CLOUD=1`,
`ASKSARN_PUBLIC_GEMINI=1`, `ASKSARN_PUBLIC_CONTEXT_PAGES=7`,
`ASKSARN_PUBLIC_GEMINI_RPM=6`, `ASKSARN_PUBLIC_GEMINI_CONCURRENCY=2` and
`ASKSARN_PUBLIC_GEMINI_MAX_CALLS=200`. Set `GEMINI_API_KEY` as a secret.
Keep `ASKSARN_UPLOAD_BETA=0` until hosted isolation and HTTPS origin have
been verified. For an authorized Render beta use these settings on the
existing service and keep one instance and one Uvicorn worker.

| Render variable | Value |
| --- | --- |
| `ASKSARN_UPLOAD_BETA` | `1` |
| `ASKSARN_UPLOAD_REQUIRE_INVITE` | `1` or unset for invite-only, `0` for anonymous |
| `ASKSARN_UPLOAD_ORIGIN` | `https://asksarn-demo.onrender.com` or the exact HTTPS origin users visit, with no trailing slash |
| `ASKSARN_UPLOAD_CODE` | Secret invite code in invite-only mode. Optional in anonymous mode |
| `ASKSARN_PRIVATE` | `0` |
| `WEB_CONCURRENCY` | `1` |
| `ASKSARN_ALLOW_CLOUD`, `ASKSARN_PUBLIC_GEMINI` | `1` to enable Gemini answers and discovery |
| `GEMINI_API_KEY` | Secret key for the existing Gemini setup |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` is the default. Retain the existing approved model |
| `ASKSARN_PUBLIC_CONTEXT_PAGES` | `7` for the existing release profile |
| `ASKSARN_PUBLIC_GEMINI_RPM`, `ASKSARN_PUBLIC_GEMINI_CONCURRENCY`, `ASKSARN_PUBLIC_GEMINI_MAX_CALLS` | `6`, `2`, `200` for the existing release profile |

Render sets `RENDER` automatically, which enables hosted PDF handling.
`ASKSARN_UPLOAD_HOSTED=1` is for an equivalent non-Render HTTPS setup.
Provider limits and sessions are per process and reset on restart.

To roll back anonymous access, set `ASKSARN_UPLOAD_REQUIRE_INVITE=1`, restore
a valid `ASKSARN_UPLOAD_CODE` and apply the environment change. To close the
beta entirely, set `ASKSARN_UPLOAD_BETA=0` and apply the change. In an approved
code rollback, select the prior known-good Render revision after closing the
beta or restoring invite mode. A restart clears in-memory sessions and
consent. Verify `/config` and the invite flow, or `/upload-beta` returning
404 when disabled.

Review the feature branch and passing Actions checks before opening the
release PR to main. Verify the current main/develop relationship and release
approval before merging. After an authorized merge, verify the existing
service health revision and smoke checks using
`python scripts/check_release.py https://asksarn-demo.onrender.com`.
The beta requires a separate authorized hosted upload check.

The known live JC-04 answer omitted the pudding's four-hour chilling
requirement. This remains a release review limitation. The upload beta
was tested locally with synthetic PDFs. Hosted browser isolation and
production resource limits require verification on the existing service.
