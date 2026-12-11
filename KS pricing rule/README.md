# KS pricing rule — proposed fairness pricing (KS (multi-k))

โฟลเดอร์นี้คือ **ส่วนการคิดราคา (pricing layer)** ที่เสนอในงานวิจัย แยกออกจากระบบเดิมทั้งหมด
ทำงานแบบเดียวกับ `clearPrice = (offer + bid)/2` ของ Average (fixed-k) คือรับคู่ที่ matching เดิมจับไว้แล้ว และให้ราคาต่อคู่
ไม่มีไฟล์ใดนอกโฟลเดอร์นี้ถูกแก้

```
ข้อมูลรอบตลาด → backend/matching.py (cost-path matching, เดิม)
             → backend/server.py run_case POST_MATCH (PF verify, เดิม)
             → KS pricing rule/ks_pricing.py (คิดราคา 6 กฎ, ส่วนที่เพิ่ม)
             → A1–A4 → Primary / Secondary → settlement
```

## 📁 ไฟล์ในโฟลเดอร์

| ไฟล์ | หน้าที่ |
|---|---|
| `ks_pricing.py` | สมการทั้งหมด: KS (multi-k) หา k ด้วย bisection, อีก 5 กฎที่ใช้เทียบ, Primary/Secondary, A1–A4 (ใช้แค่ standard library) |
| `ks_bridge.py` | ตัวเชื่อมแบบอ่านอย่างเดียวกับ backend เดิม: เรียก `analyze()`, `match_p2p`, `run_case`, อ่าน `MARKET_SLOTS` |
| `ks_api.py` | Flask Blueprint: `POST /api/ks/compare`, `GET /api/ks/market/slot/<id>`, `GET /ks` |
| `run_with_ks.py` | ตัวเปิดเว็บแอปเดิม + เสียบ KS เพิ่ม (ไม่แก้ server.py) |
| `data_rounds.py` | สร้าง 5,848 รอบตามเปเปอร์ (2019–2020, 09:00–16:00, PV 5 kWp, seed 20261105, Main/CS8) |
| `evaluate.py` | pipeline เปรียบเทียบ: matching → PF verify → ราคา 6 กฎ → A1–A4 → ตัวชี้วัด และ cache ผลใน `results/` |
| `notebooks/KS_fairness_comparison.ipynb` | notebook ทดสอบ (one-day-first → 2 ปี → Proposition 1 → รายปี/รายเดือน → CS8 → ตารางตรวจกับเปเปอร์) |
| `METHODS.md` | อธิบายวิธีการ สมการ ที่มา และผลตรวจความสอดคล้องกับเปเปอร์ |
| `tests/test_ks_pricing.py` | pytest 14 ข้อ รวมการตรวจว่าแอปเดิมไม่เปลี่ยนและไม่มีไฟล์นอกโฟลเดอร์ถูกแก้ |
| `web/ks.html` | หน้าเว็บเทียบราคา Average กับ KS ทีละคู่และรายคน |
| `results/` | ผลรัน 2 ปีที่ cache ไว้ (`pairs_*.csv.gz`, `rounds_*.csv.gz`) |

## ▶️ วิธีใช้ (รันจาก root ของ repo)

```bash
pip install -r backend/requirements.txt          # ชุดเดิมของ repo
pip install pytest jupyter matplotlib            # เฉพาะถ้าจะรัน test / notebook

# 1) เปิดเว็บแอปเดิม + KS  →  http://localhost:5001  และหน้า KS ที่ http://localhost:5001/ks
python "KS pricing rule/run_with_ks.py"

# 2) ทดสอบ
python -m pytest "KS pricing rule/tests" -q

# 3) เปิด notebook
jupyter notebook "KS pricing rule/notebooks/KS_fairness_comparison.ipynb"
```

- `python backend/server.py` ยังเปิดแอปเดิมได้ตามปกติ (ไม่มีส่วน KS)
- ถ้า deploy ด้วย gunicorn: `gunicorn --chdir "KS pricing rule" run_with_ks:app`
- ชื่อโฟลเดอร์มีช่องว่าง จึงต้องใส่เครื่องหมายคำพูดในคำสั่ง shell ทุกครั้ง และ import แบบ package (`import KS pricing rule`) ไม่ได้ ไฟล์ในโฟลเดอร์นี้จึงเพิ่ม path ให้เองผ่าน `ks_bridge.setup_paths()`

## 🔌 API

```text
POST /api/ks/compare
     body = payload เดียวกับ /api/analyze (เว้นว่าง = ค่า default ของ server) + "tou" (ไม่บังคับ)
     คืน pf_verify, pairs, และต่อกฎ: k, price, bd, primary, secondary, participants (พลังงาน + ราคาเฉลี่ย + กำไรเทียบกริด)

GET  /api/ks/market/slot/<slot_id>
     หลัง /api/market/clear แล้ว คืนราคาเงา (shadow) ของทุกกฎสำหรับ frozen trades ของ slot นั้น
     ToU = market.tou_rate(hour) เหมือน settle_slot  (settle_slot เดิมยังคิดเงินที่ clearPrice)
```

## 🔒 สิ่งที่โฟลเดอร์นี้ไม่ทำ

- ไม่แก้ `backend/`, `js/`, `index.html` หรือไฟล์อื่นนอกโฟลเดอร์ (test ข้อสุดท้ายตรวจด้วย `git status`)
- ไม่เปลี่ยนการจับคู่หรือปริมาณ จึงไม่กระทบผล power flow และ Safety 1/2
- ไม่เปลี่ยนการคิดเงินจริงของ Hourly Market (ให้แค่ราคาเงาไว้เทียบ)
