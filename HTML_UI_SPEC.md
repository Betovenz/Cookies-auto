# Bluelink Profile Manager 1.0.0 — HTML UI Specification

## 1. เป้าหมาย

เปลี่ยน UI ปัจจุบันจาก Tkinter เป็น Local Web Application ที่ใช้ HTML, CSS และ
JavaScript โดย Python ทำหน้าที่เป็น local backend และเปิดให้เข้าถึงเฉพาะ
`http://127.0.0.1:<port>`

ไฟล์ `Open Bluelink Profile Manager.bat` ต้องยังเป็นจุดเริ่มต้นหลัก เมื่อเปิดแล้วให้:

1. เริ่ม Python local server
2. เลือก port ว่างอัตโนมัติ
3. เปิดหน้า HTML ใน browser
4. ปิด server เมื่อผู้ใช้สั่งออกจากโปรแกรมหรือ process จบ

## 2. โครงสร้างหน้าหลัก

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Chrome Profiles                 [เปิด Extensions (0)] [โหลดใหม่]       │
│ จัดการ Chrome profiles, Shopee Cookies และสถานะบัญชี                  │
├──────────────────────────────────────────────────────────────────────────┤
│ Local State                                                            │
│ C:\...\Google\Chrome\User Data\Local State                              │
├──────────────────────────────────────────────────────────────────────────┤
│ [✓]  1  Pee                                      Cookie: ออนไลน์        │
│         Default • benztml@gmail.com              ตรวจล่าสุด 23:08:14   │
│         ช่อง Shopee: johnxxx370                                       │
│         รับข้อมูลล่าสุด: 23:07:55                                    │
│                                    [Copy Cookie] [เช็ค Cookie]          │
│                                    [หน้า Extension] [เปิด Chrome]       │
├──────────────────────────────────────────────────────────────────────────┤
│ [ ]  2  Benz                                     Cookie: ยังไม่มีข้อมูล │
│         Profile 1 • aquab0101b@gmail.com                               │
│         ช่อง Shopee: ยังไม่ได้เชื่อมต่อ                               │
│         รับข้อมูลล่าสุด: —                                             │
│                                    [Copy Cookie] [เช็ค Cookie]          │
│                                    [หน้า Extension] [เปิด Chrome]       │
└──────────────────────────────────────────────────────────────────────────┘
│ Status: พร้อมใช้งาน • พบ 8 โปรไฟล์ • โหลดล่าสุด 23:09:00              │
└──────────────────────────────────────────────────────────────────────────┘
```

## 3. Header

แสดง:

- ชื่อ `Chrome Profiles`
- คำอธิบายสั้น ๆ ว่าใช้จัดการ Chrome profiles และ Shopee Cookies
- ปุ่ม `เปิด chrome://extensions (เลือก N)`
- ปุ่ม `โหลดใหม่`

พฤติกรรม:

- ค่า `N` เปลี่ยนตามจำนวน card ที่ถูกเลือก
- หากกดปุ่มเปิด Extensions โดยยังไม่ได้เลือก ให้แสดงข้อความแบบ inline/toast
  ไม่ใช้ dialog หรือ popup ที่ต้องกด OK
- ปุ่มโหลดใหม่อ่าน Chrome `Local State` และ render card ใหม่โดยไม่ reload ทั้งหน้า

## 4. Local State Panel

แสดง path ของ Chrome `Local State` แบบอ่านอย่างเดียว พร้อมปุ่มคัดลอก path ขนาดเล็ก
หากอ่านไฟล์ไม่ได้ให้ panel เปลี่ยนเป็นสถานะ error และแสดงสาเหตุ

## 5. Profile Card

ข้อมูลด้านซ้าย:

- Checkbox สำหรับ selection
- หมายเลขลำดับ
- ชื่อ Chrome profile
- ชื่อโฟลเดอร์ เช่น `Default`, `Profile 1`
- Google account จาก Chrome `Local State`
- ชื่อช่อง Shopee จาก API `userInfo`
- เวลาที่รับ Cookie ล่าสุด

สถานะด้านขวาหรือ badge:

- `ออนไลน์` — สีเขียว
- `หมดอายุ` — สีแดง
- `ตรวจสอบไม่ได้` — สีส้ม
- `ยังไม่ได้ตรวจ` — สีเทา
- `ยังไม่มีข้อมูล` — สีเทา
- แสดงเวลาที่ตรวจล่าสุดใต้ badge

ปุ่มในแต่ละ card:

| ปุ่ม | พฤติกรรม |
|---|---|
| Copy Shopee Cookies | คัดลอก Cookie header ที่บันทึกไว้ของ profile นี้ |
| เช็ค Cookie | เรียก `userInfo` ด้วย Cookie header ที่บันทึกไว้ |
| เปิดหน้า Extension | เปิด Chrome profile นี้ รอ 2 วินาที แล้วเปิด `chrome://extensions` |
| เปิด Chrome | เปิด Shopee แล้วเปิด Shopee Creator หลัง 6 วินาที |

ปุ่ม Cookie ต้อง disabled เมื่อ profile ยังไม่มีข้อมูล Cookie

## 6. Selection และ Bulk Action

- เลือกได้หลาย profile พร้อมกัน
- selection ต้องไม่หายเมื่อกดโหลดใหม่ หาก profile นั้นยังอยู่ใน `Local State`
- ปุ่ม bulk เปิด Chrome ของแต่ละ profile ตามลำดับ
- หลัง Chrome เปิดให้รอ 2 วินาที แล้วกรอก `chrome://extensions` ผ่าน address bar
- ไม่เปิด File Explorer
- เมื่อทำครบให้คัดลอก path ของโฟลเดอร์ Extension ลง clipboard
- รายงานความคืบหน้าใน status bar เช่น `กำลังเปิด 2/5: Profile 1`
- ไม่แสดง completion dialog

## 7. Cookie และ Shopee Account

Extension ส่งข้อมูลเข้า backend เป็น Cookie header เท่านั้น:

```text
name=value; name2=value2
```

ข้อมูลจาก `userInfo`:

```json
{
  "userName": "johnxxx370",
  "userId": 1544027219
}
```

เมื่อรับข้อมูลใหม่ UI ต้องอัปเดต card ทันทีโดยไม่ reload หน้า:

- เปิดใช้ปุ่ม Copy และเช็ค Cookie
- อัปเดตชื่อช่อง
- อัปเดตเวลารับล่าสุด
- ตั้งสถานะ Cookie เป็นออนไลน์ เพราะ Extension เรียก `userInfo` สำเร็จแล้ว

## 8. การบันทึกข้อมูลรอบก่อน

ใช้ไฟล์:

```text
data/shopee_profile_log.json
```

ข้อกำหนด:

- แยกข้อมูลด้วย Chrome profile directory
- Cookie header เข้ารหัสด้วย Windows DPAPI
- JSON ห้ามมี Cookie แบบ plaintext
- เก็บ `userName`, `userId`, เวลารับล่าสุด, เวลาตรวจล่าสุด และผลการตรวจ
- เก็บประวัติการรับข้อมูลสูงสุด 500 รายการ
- โหลดข้อมูลเก่าก่อน render card ครั้งแรก
- หากถอดรหัสไม่ได้ ให้ข้าม record นั้นและแจ้ง warning แบบ inline

## 9. การเช็ค Cookie

Endpoint:

```text
GET https://creator.shopee.co.th/supply/api/lm/sellercenter/userInfo
```

ผลลัพธ์:

| เงื่อนไข | สถานะ UI |
|---|---|
| `code = 0` และมี `data` | ออนไลน์ |
| HTTP 401/403 หรือ `Not login` | หมดอายุ |
| Network error/timeout | ตรวจสอบไม่ได้ |
| Response ไม่ใช่ JSON | ตรวจสอบไม่ได้ |

การตรวจต้องทำแบบ asynchronous และห้ามทำให้หน้า UI ค้าง

## 10. Status Bar และ Toast

Status bar ติดด้านล่างของหน้า แสดงข้อความล่าสุด เช่น:

- `พร้อมใช้งาน • พบ 8 โปรไฟล์`
- `กำลังเปิด Chrome ใน Profile 2`
- `รับ Cookies ของ Profile 2 แล้ว • ช่อง johnxxx370`
- `Cookie ของ Profile 2 ออนไลน์`
- `คัดลอก Cookies แล้ว`

ใช้ toast สำหรับข้อความสำเร็จหรือข้อผิดพลาดระยะสั้น ห้ามใช้ modal สำหรับงานปกติ
Modal ใช้เฉพาะข้อผิดพลาดที่ทำงานต่อไม่ได้เท่านั้น

## 11. Frontend Structure

```text
web/
├── index.html
├── styles.css
└── app.js
```

แนวทาง:

- ใช้ semantic HTML
- ใช้ CSS variables สำหรับสีและ spacing
- ใช้ JavaScript modules หรือไฟล์เดียวที่แบ่งฟังก์ชันชัดเจน
- ไม่ใช้ inline JavaScript
- ไม่พึ่ง CDN เพื่อให้ทำงานแบบ offline
- รองรับหน้าต่างตั้งแต่ 900px ขึ้นไป และเลื่อนรายการ card ได้
- ใช้ `fetch()` สำหรับเรียก local API
- ใช้ Server-Sent Events หรือ polling สำหรับรับการอัปเดตจาก Extension

## 12. Local Backend API

API ขั้นต่ำที่ frontend ต้องใช้:

| Method | Route | หน้าที่ |
|---|---|---|
| GET | `/api/profiles` | โหลด profiles และสถานะ Cookie |
| POST | `/api/profiles/reload` | อ่าน Local State ใหม่ |
| POST | `/api/profiles/{directory}/open` | เปิด Shopee/Creator |
| POST | `/api/profiles/{directory}/extensions` | เปิดหน้า Extensions |
| POST | `/api/profiles/extensions` | เปิดหน้า Extensions แบบหลาย profile |
| POST | `/api/profiles/{directory}/check-cookie` | ตรวจ Cookie ที่บันทึกไว้ |
| POST | `/api/profiles/{directory}/copy-cookie` | คัดลอก Cookie header |
| POST | `/profile-data` | รับข้อมูลจาก Chrome Extension |
| GET | `/api/events` | ส่ง profile/status updates ให้หน้าเว็บ |
| GET | `/health` | ตรวจ local server |

ชื่อ profile directory ใน URL ต้อง URL-encode และ backend ต้องตรวจว่ามีอยู่จริงใน
Chrome `Local State` ก่อนทำงาน

## 13. Security Requirements

- Bind server เฉพาะ `127.0.0.1`
- ใช้ random port ทุกครั้งที่เปิดโปรแกรม
- ใช้ token แบบสุ่มสำหรับ `/profile-data`
- ตรวจ Content-Length และชนิด payload
- รับ Cookie เฉพาะรูปแบบ Cookie header
- ห้าม log Cookie plaintext ลง console, JSON หรือ status message
- ห้ามส่ง Cookie ไปที่อื่นนอกจาก Shopee `userInfo` เมื่อผู้ใช้กดตรวจ
- ตั้ง CSP สำหรับหน้า HTML เป็น `default-src 'self'`
- API ที่เปลี่ยน state ต้องตรวจ session/CSRF token ของ local UI
- ปิด cache สำหรับ response ที่อาจเกี่ยวข้องกับ Cookie

## 14. สิ่งที่ต้องรักษาจากโปรแกรมเดิม

- การอ่าน Chrome profiles จาก `Local State`
- การเปิด Chrome แยกตาม profile
- การจับคู่ข้อมูลจาก Extension ให้ถูก card
- Cookie header เท่านั้นสำหรับข้อมูลที่ส่งเข้าโปรแกรม
- การเปิด `chrome://extensions` หลังรอ 2 วินาที
- การไม่เปิด File Explorer
- การไม่แสดง completion dialog
- Windows DPAPI encrypted log
- การตรวจ Cookie ผ่าน `userInfo`

## 15. Acceptance Criteria

งาน HTML UI ถือว่าเสร็จเมื่อ:

1. เปิดด้วยไฟล์ `.bat` เดิมได้
2. หน้าเว็บแสดง profile ครบและตรงกับ `Local State`
3. ทุก action ทำงานกับ profile ที่เลือกถูกต้อง
4. Extension ส่งข้อมูลแล้ว card อัปเดตโดยไม่ reload
5. ปิดและเปิดโปรแกรมใหม่แล้วยังเห็นข้อมูลรอบก่อน
6. Cookie plaintext ไม่ปรากฏในไฟล์ JSON
7. ปุ่มเช็ค Cookie แสดงผลออนไลน์/หมดอายุ/ตรวจสอบไม่ได้ถูกต้อง
8. เปิด `chrome://extensions` ได้จริงหลังเปิด Chrome และรอ 2 วินาที
9. ไม่มี File Explorer หรือ completion dialog เปิดขึ้นเอง
10. ผ่านการทดสอบ UI ที่ขนาดหน้าต่างขั้นต่ำและขนาดหน้าจอปกติ
