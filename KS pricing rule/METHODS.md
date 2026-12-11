# METHODS — การคิดราคาแบบ KS (multi-k) และวิธีที่ใช้เปรียบเทียบ

เอกสารนี้อธิบายวิธีที่ทดสอบในโฟลเดอร์ `KS pricing rule/` โดยเรียงตามลำดับเนื้อหาในเปเปอร์ IEEE Access (draft v15):
แบบจำลองระบบ → การจับคู่ → การตรวจ power flow → การคิดราคา → การประเมินแบบ 2 ขั้น → ผลและการตรวจความสอดคล้อง

> หมายเหตุเรื่องเลขสมการ: เลขที่อ้างถึงเปเปอร์ใช้เฉพาะเลขที่ยืนยันแล้ว คือ (3) cost path, (15) รูปปิดของราคา KS, (26) social welfare เลขอื่นในเอกสารนี้ใช้ M1, M2, … เป็นเลขภายในไฟล์นี้เท่านั้น

---

## 1) ภาพรวมขั้นตอน (ตรงกับ pipeline ของโค้ด)

```
① Input ต่อรอบ: ask aᵢ, bid bⱼ, ปริมาณเสนอขาย/ซื้อ (kWh)
② Safety 1 (ส่วนเดิม): offer ไม่เกิน 10.86 kWh ต่อผู้ขาย
③ Cost-path matching (ส่วนเดิม, backend/matching.py)            → คู่ (i, j, qᵢⱼ)
④ PF verify POST_MATCH (ส่วนเดิม, backend/server.py run_case)    → ต้องไม่มี violation
⑤ คิดราคาคู่ละ 1 ราคา (ส่วนที่เพิ่ม, ks_pricing.py)              → kᵢⱼ, pᵢⱼ
⑥ ขั้นที่ 1: คัดกรองกฎด้วย A1–A4
⑦ ขั้นที่ 2: จัดอันดับด้วย Primary, อธิบายด้วย Secondary
⑧ Settlement (ส่วนเดิม)
```

ขั้น ⑤ ไม่เปลี่ยนว่าใครซื้อขายกับใครและเท่าไร ผล PF ของขั้น ④ จึงใช้ได้กับทุกกฎ ทุกกฎถูกเทียบบน allocation ชุดเดียวกันเสมอ

## 2) สัญลักษณ์

| สัญลักษณ์ | ความหมาย | ค่า |
|---|---|---|
| aᵢ | ราคาเสนอขาย (ask) ของผู้ขาย i | บาท/kWh |
| bⱼ | ราคาเสนอซื้อ (bid) ของผู้ซื้อ j | บาท/kWh |
| qᵢⱼ | พลังงานที่จับคู่ได้ | kWh |
| FiT | ราคาที่ผู้ขายขายคืนกริดได้ | 2.20 |
| ToU | ราคาที่ผู้ซื้อต้องซื้อจากกริด (on-peak) | 5.80 |
| W | ToU − FiT = กำไรรวมของ 1 kWh ที่ซื้อขายในชุมชน | 3.60 |
| M | (ToU + FiT)/2 = ราคาที่ทำให้ BD = 0 | 4.00 |

## 3) การจับคู่ (ส่วนเดิม ไม่แก้)

ใช้ cost path ของ repo ตามสมการ (3) ของเปเปอร์ ซึ่งต่อยอดจากงานของ Tubteang และ Wirasanti [1]:

$$CP_{ij}=DF_{ij}\cdot\frac{a_i+b_j}{2}\tag{M1}$$

ผู้ขายเรียงตาม ask จากต่ำไปสูง แล้วต่อคู่ไปตามค่า CP ต่ำสุด ตาม `match_p2p` ใน `backend/matching.py`

## 4) PF verify (ส่วนเดิม ไม่แก้)

`run_case("POST_MATCH", …)` ใส่ทั้งพลังงานที่ขาย P2P, ส่วนที่ขายไม่ออก (ขายคืนกริดที่ FiT) และโหลดของผู้ซื้อ แล้วตรวจ V > 1.05, V < 0.95 และ line loading > 100% ใน `ks_bridge.pf_verify()` เรียกฟังก์ชันนี้แบบเดียวกับ `server.analyze()` และ `market._pf_post()`

## 5) ตระกูลราคา k-double auction

ทุกกฎในการเปรียบเทียบเป็นสมาชิกของ k-double auction [2]:

$$p_{ij}=a_i+k_{ij}\,(b_j-a_i),\qquad 0\le k_{ij}\le 1\tag{M2}$$

**single-k** = ใช้ k ค่าเดียวกับทุกคู่ในรอบ, **multi-k** = แต่ละคู่มี k ของตัวเอง

ตัวชี้วัดความแฟร์ของแต่ละคู่คือ benefit difference ตามแนวคิดของ Angaphiwatchawal et al. [3]:

$$BD_{ij}=(\mathrm{ToU}-p_{ij})-(p_{ij}-\mathrm{FiT})=\mathrm{ToU}+\mathrm{FiT}-2p_{ij}\tag{M3}$$

BD > 0 แปลว่าผู้ซื้อได้กำไรมากกว่าผู้ขาย, BD < 0 แปลว่าผู้ขายได้มากกว่า, BD = 0 คือแบ่งกันเท่ากัน

## 6) กฎทั้ง 6 ที่เปรียบเทียบ

| กฎ | k | สมการ | ฟังก์ชันในโค้ด |
|---|---|---|---|
| Average (fixed-k) | single-k | k = 0.5 → p = (a + b)/2 (= clearPrice เดิม) | `rule_average` |
| k-CDA (single-k) group BD=0 | single-k | Σq·BD = 0 → k = Σq(M − a) / Σq(b − a) แล้วจำกัดใน [0, 1] | `rule_kcda_group_bd0` |
| Best single-k / ACO bound (single-k) | single-k | k ∈ [0, 1] ที่ทำให้ Σq·\|BD\| ต่ำสุด = weighted median ของ k̃ = (M − a)/(b − a) ถ่วงด้วย q(b − a) | `rule_best_single_k` |
| KS (single-k) | single-k | Σq(Sˢ − Sᵇ) = 0 หา k ด้วย bisection | `rule_ks_single` |
| NBS (multi-k) | multi-k | BD ของคู่ = 0 → p = clamp(4.00, [a, b]) | `rule_nbs_multi` |
| **KS (multi-k)** ★ | multi-k | Sˢᵢⱼ = Sᵇᵢⱼ ทุกคู่ หา k ด้วย bisection | `rule_ks_multi` |

ที่มาของสูตร Best single-k: เพราะ |BDᵢⱼ| = 2(b − a)·|k̃ᵢⱼ − k| ผลรวม Σq|BD| จึงเป็นผลรวมระยะถ่วงน้ำหนัก ค่าต่ำสุดอยู่ที่ weighted median ค่านี้คือขอบล่างที่ ACO หรือวิธีค้นหา single-k ใดๆ ทำได้

## 7) KS (multi-k) — กฎที่เสนอ

### 7.1 ความพึงพอใจ

ดัดแปลงจากแนวคิด satisfaction ของ Raiffa–Kalai–Smorodinsky bargaining solution ใน Yang et al. [4] ซึ่งมีพื้นฐานจาก Kalai และ Smorodinsky [5] โดยกำหนดจุดอ้างอิงเอง (แบบ A+D ซึ่งเป็นการออกแบบของงานนี้)

$$S^{s}_{ij}=\frac{p_{ij}-\mathrm{FiT}}{b_j-\mathrm{FiT}}\qquad\text{(ผู้ขาย: } U_{\min}=\mathrm{FiT},\;U_{\max}=b_j)\tag{M4}$$

$$S^{b}_{ij}=\frac{\mathrm{ToU}-p_{ij}}{\mathrm{ToU}-a_i}\qquad\text{(ผู้ซื้อ: } U_{\min}=\mathrm{ToU},\;U_{\max}=a_i)\tag{M5}$$

### 7.2 หา k ด้วย bisection

ตั้งฟังก์ชัน

$$g(k)=S^{s}_{ij}\big(a_i+k(b_j-a_i)\big)-S^{b}_{ij}\big(a_i+k(b_j-a_i)\big)\tag{M6}$$

- g เพิ่มขึ้นตาม k, g(0) = (a − FiT)/(b − FiT) − 1 ≤ 0 และ g(1) = 1 − (ToU − b)/(ToU − a) ≥ 0 เมื่อ FiT ≤ a ≤ b ≤ ToU ดังนั้นมีรากใน [0, 1] เสมอ (Intermediate Value Theorem, Theorem 1.11, หน้า 8 ของ [6])
- ใช้ Algorithm 2.1 (หน้า 49 ของ [6]): จุดกลาง p = lo + (hi − lo)/2 และตรวจเครื่องหมายด้วย sgn ตามคำแนะนำหน้า 54
- ความคลาดเคลื่อน |pₙ − p| ≤ (b − a)/2ⁿ (Theorem 2.1, หน้า 51) บนช่วง [0, 1] ถ้า tol = 10⁻³ ต้องใช้ 10 รอบ (Example 2, หน้า 52) โค้ดใช้ tol = 10⁻¹² เป็นค่าเริ่มต้น (ประมาณ 40 รอบ)
- `ks_k_bisection()` ตรวจผลกับรูปปิดของสมการเดียวกัน (สมการ (15) ของเปเปอร์):

$$p_{ij}=\frac{\mathrm{ToU}\,(b_j-\mathrm{FiT})+\mathrm{FiT}\,(\mathrm{ToU}-a_i)}{(\mathrm{ToU}-a_i)+(b_j-\mathrm{FiT})}\tag{M7}$$

ทดสอบ 100,000 คู่สุ่ม ผลต่างสูงสุดระหว่าง bisection กับรูปปิดคือ 3.2 × 10⁻¹² บาท/kWh

### 7.3 ตัวอย่างคำนวณ (คู่ I→J ของค่า default ใน server.py)

a = 3.1638, b = 5.80, FiT = 2.20, ToU = 5.80

$$p=\frac{5.80\,(5.80-2.20)+2.20\,(5.80-3.1638)}{(5.80-3.1638)+(5.80-2.20)}=\frac{20.880+5.800}{6.2362}=4.2782$$

- k = (4.2782 − 3.1638)/2.6362 = 0.4227 (bisection tol 10⁻³ ได้ค่าเดียวกันใน 10 รอบ)
- Sˢ = (4.2782 − 2.20)/3.60 = 0.5773 และ Sᵇ = (5.80 − 4.2782)/2.6362 = 0.5773 ✓
- BD ของ KS = 8.00 − 2(4.2782) = −0.556 เทียบกับ Average p = 4.4819, BD = −0.964

### 7.4 Proposition 1 (พิสูจน์จาก M3 และ M7)

ให้ D = (ToU − a) + (b − FiT) = W + (b − a) แทน M7 ลงใน M3:

$$BD^{KS}\,D=(\mathrm{ToU}+\mathrm{FiT})D-2\mathrm{ToU}(b-\mathrm{FiT})-2\mathrm{FiT}(\mathrm{ToU}-a)=W\,(\mathrm{ToU}+\mathrm{FiT}-a-b)=W\,BD^{avg}$$

$$BD^{KS}_{ij}=s^{*}_{ij}\,BD^{avg}_{ij},\qquad s^{*}_{ij}=\frac{W}{W+(b_j-a_i)}\tag{M8}$$

- แทน M7 ลงใน M4 จะได้ Sˢ = W/D = s* เช่นกัน s* จึงเป็นความพึงพอใจที่ผู้ขายและผู้ซื้อได้เท่ากัน
- เพราะ 0 ≤ b − a ≤ W จึงได้ 1/2 ≤ s* ≤ 1: KS (multi-k) ลด |BD| ของ Average ลงอย่างน้อยไม่แย่กว่าเดิม และไม่กลับเครื่องหมายในทุกคู่ ทั้งสองฝ่ายได้อย่างน้อยครึ่งหนึ่งของกำไรในอุดมคติ

## 8) การประเมินแบบ 2 ขั้น

### ขั้นที่ 1: คัดกรองด้วย A1–A4 (บน allocation เดิม)

| เงื่อนไข | นิยาม | ที่มา | วิธีทดสอบในโค้ด (`admissibility`) |
|---|---|---|---|
| A1 individual rationality | aᵢ ≤ pᵢⱼ ≤ bⱼ | [7] | ตรวจทุกคู่ (tol 10⁻⁹) |
| A2 interior weighting | 0 < kᵢⱼ < 1 | [2] | ตรวจทุกคู่ที่ b > a |
| A3 response to submitted prices | ∂p/∂aᵢ > 0, ∂p/∂bⱼ > 0 | monotonicity ของ [5] | ลด ask ของตัวเองลง δ = 10⁻⁴ ราคาของคู่ต้องลดลง และเพิ่ม bid ของตัวเองขึ้น δ ราคาต้องเพิ่มขึ้น (ทิศนี้ทำให้ a ≤ b เสมอ จึงทดสอบได้ทุกคู่ รวมคู่ที่ a = b = 4.00) |
| A4 pair independence | pᵢⱼ ขึ้นกับ aᵢ, bⱼ, FiT, ToU เท่านั้น | ออกแบบเพิ่มในงานนี้ (แนวคิดสัญญาทวิภาคี) | ขยับราคาเสนอของผู้เล่นนอกคู่ทั้ง +δ และ −δ ราคาของคู่ต้องไม่เปลี่ยน |

รอบหนึ่งถือว่าผิดเงื่อนไข ถ้ามีอย่างน้อย 1 คู่ผิด ร้อยละในตารางคิดจากรอบที่มีการซื้อขาย

A4 สำคัญกับระบบที่มี Safety 2: เมื่อ Safety 2 ยกเลิกคู่ของผู้ขายรายหนึ่ง ราคาของคู่อื่นภายใต้ KS (multi-k) จะไม่เปลี่ยน (`test_pair_independence_under_safety2_cut`)

### ขั้นที่ 2: ตัวชี้วัดความแฟร์

$$\text{Primary}=\frac{\sum_{ij}q_{ij}\,|BD_{ij}|}{\sum_{ij}q_{ij}}\qquad\text{Secondary}=\frac{\sum_{ij}q_{ij}\,BD_{ij}}{\sum_{ij}q_{ij}}\tag{M9}$$

- Primary (ตัวหลัก) = ระยะเฉลี่ยถ่วงพลังงานของแต่ละคู่จากจุดแฟร์ BD = 0 ค่าบวกและลบไม่หักล้างกัน
- Secondary (ตัวเสริม) = group BD แบบมีเครื่องหมาย บอกว่าตลาดโดยรวมเอียงไปทางผู้ซื้อ (+) หรือผู้ขาย (−)

## 9) ข้อมูลที่ใช้ทดสอบ (เหมือนเปเปอร์)

- 731 วัน (2019-01-01 ถึง 2020-12-31) × 8 รอบส่งมอบ (09:00–16:00) = 5,848 รอบ
- G จาก `backend/data/Solar_FULL_fromPNiphon.csv`, u จาก `backend/data/Load_FULL_standard.csv`, P_peak จาก `ACTUAL_LOAD_DATA` ใน server.py
- offer = min(max(0, 5 × G/1000 − P_peak·u), 10.86) kWh, demand = P_peak·u kWh
- ราคา: `numpy.random.default_rng(20261105).uniform(2.2, 5.8, (5848, 10)).round(4)` คอลัมน์ 0–4 = ask ของ C, D, E, F, I และคอลัมน์ 5–9 = bid ของ A, B, G, H, J
  - **Main**: ask = min(v, 4.00), bid = max(v, 4.00)
  - **CS8**: ใช้ v ตรงๆ ไม่ตัด
- วันตัวแทน (one-day-first): z-score ของโปรไฟล์ G และ u (09:00–16:00) แล้วเลือกวันที่ใกล้ค่าเฉลี่ยที่สุด ได้ 2020-09-21

## 10) ผลและการตรวจความสอดคล้องกับเปเปอร์

ดูหัวข้อ 7 ของ notebook และตารางสรุปด้านล่าง

ผลรันจากโค้ดในโฟลเดอร์นี้บน repo HEAD b243a8a (รัน 2026-12-11) เทียบกับค่าในเปเปอร์ draft v15 และค่าที่เก็บไว้ใน comment ของเปเปอร์ **ตรงทั้ง 32 รายการ**

| รายการ | เปเปอร์ | ผลที่รันได้ | ตรง |
|---|---|---|---|
| Main: รอบที่มีการซื้อขาย / จำนวนคู่ | 5,826 / 34,724 | 5,826 / 34,724 | ✓ |
| CS8: จำนวนคู่ | 26,526 | 26,526 | ✓ |
| PF verify: รอบที่มี violation (Main และ CS8) | 0 | 0 (Vmax สูงสุด 1.02526) | ✓ |
| Main Primary: Average (fixed-k) | 0.833 | 0.8329 | ✓ |
| Main Primary: **KS (multi-k)** | 0.589 | **0.5893** | ✓ |
| Main Primary: KS (single-k) | 0.686 | 0.6861 | ✓ |
| Main Primary: k-CDA (single-k) group BD=0 | 0.476 | 0.4756 | ✓ |
| Main Primary: Best single-k / ACO (single-k) | 0.397 | 0.3970 | ✓ |
| Main Primary: NBS (multi-k) | 0.000 | 0.0000 | ✓ |
| Primary ลดลงจาก Average: Main / CS8 | 29.2% / 19.9% | 29.25% / 19.93% | ✓ |
| KS (multi-k) ต่ำกว่า Average (% ของรอบที่ซื้อขาย) | 99.86% | 99.86% (ที่เหลือเท่ากัน ไม่มีรอบที่สูงกว่า) | ✓ |
| ลดลงรายปี 2019 / 2020 | 29.2% / 29.3% | 29.23% / 29.26% | ✓ |
| ลดลงรายเดือน Main / CS8 | 28.5–29.9% / 19.2–20.7% | 28.54–29.89% / 19.19–20.73% | ✓ |
| s* เฉลี่ย Main / CS8 | 0.739 / 0.740 | 0.7386 / 0.7404 (ถ่วงพลังงาน) | ✓ |
| Proposition 1: คู่ที่ \|BD\| โตขึ้น / กลับเครื่องหมาย | 0 / 0 | 0 / 0 จาก 61,250 คู่ | ✓ |
| A1–A4: Average และ KS (multi-k) | ผ่านทุกข้อ | ผ่านทุกข้อ ทั้ง Main และ CS8 | ✓ |
| KS (single-k) ผิด A3 / A4 | 0.6% / 99.9% | 0.57% / 99.86% | ✓ |
| NBS (multi-k) ผิด A2 / A3 | 98.3% / 100% | 98.30% / 100% | ✓ |
| k-CDA ผิด A2 / A3 / A4 (เทียบระดับสัญลักษณ์) | 6.2% ◔ / 71.9% ◕ / 97.1% ◕ | 6.18% ◔ / 72.66% ◕ / 98.70% ◕ | ✓ สัญลักษณ์ตรง |

### ข้อสังเกตที่ควรแก้หรือระบุในเปเปอร์

1. **s* เฉลี่ย 0.739 / 0.740 เป็นค่าถ่วงด้วยพลังงาน** ค่าเฉลี่ยธรรมดาคือ 0.752 / 0.743 ประโยคใน Section VI ที่เขียนว่า "0.739 on average" ควรเขียนเป็น "0.739 on average, weighted by traded energy"
2. **k-CDA ผิด A3 / A4 ต่างจาก comment 0.8 และ 1.6 จุด** เพราะ comment มาจากการรันรอบ v13 ที่ใช้วิธีขยับราคาต่างจากนี้ ตัวเนื้อหาเปเปอร์ v15 ใช้สัญลักษณ์ ◕ ซึ่งยังถูกต้อง ถ้า reviewer ขอตัวเลข ควรใช้ค่าจากนิยามในข้อ 8 ของเอกสารนี้ และเขียนนิยามการทดสอบไว้ในเปเปอร์ด้วย
3. **matching.py ปัด `qty` ใน `logs` เหลือ 4 ตำแหน่ง** ถ้าอ่านพลังงานจาก `logs` จะได้ 34,723 คู่ (หายไป 1 คู่ที่ q = 0.0000417 kWh) โค้ดในโฟลเดอร์นี้จึงอ่าน q จาก `trades` ซึ่งไม่ปัด ผลจึงตรงกับเปเปอร์ (ไม่ได้แก้ matching.py)
4. ค่า Primary ของ ACO ในเปเปอร์คือขอบล่างของ single-k ทุกแบบ (weighted median) ตามที่เปเปอร์เขียนว่า "bounds what any single-k rule can achieve" ค่าที่ได้ 0.3970 ตรงกับ 0.397

## 11) References

[1] N. Tubteang and P. Wirasanti, "Peer-to-peer electrical energy trading considering matching distance and available capacity of distribution line," *Energies*, vol. 16, no. 6, Art. no. 2520, 2023, doi: 10.3390/en16062520.

[2] K. Chatterjee and W. Samuelson, "Bargaining under incomplete information," *Operations Research*, vol. 31, no. 5, pp. 835–851, 1983.

[3] Angaphiwatchawal et al., multi-k double auction / benefit difference, ECTI-CON (ชื่อเรื่อง ปี และหน้า ยังไม่ได้ยืนยันในรอบนี้ ต้องตรวจกับรายการอ้างอิงในเปเปอร์ก่อนใช้)

[4] J. Yang, W. Xu, and K. Ma, "A three-stage multi-energy trading strategy based on P2P trading mode," *IEEE Transactions on Sustainable Energy*, 2023. (volume, หน้า และ DOI ยังไม่ได้ยืนยันในรอบนี้)

[5] E. Kalai and M. Smorodinsky, "Other solutions to Nash's bargaining problem," *Econometrica*, vol. 43, no. 3, pp. 513–518, 1975.

[6] R. L. Burden and J. D. Faires, *Numerical Analysis*, 9th ed. Boston, MA, USA: Brooks/Cole, 2011, Sec. 2.1, pp. 48–54.

[7] R. B. Myerson and M. A. Satterthwaite, "Efficient mechanisms for bilateral trading," *Journal of Economic Theory*, vol. 29, no. 2, pp. 265–281, 1983.
