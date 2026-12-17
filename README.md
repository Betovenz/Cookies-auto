# Bluelink Profile Manager 1.0.0

โปรเจกต์เริ่มต้นสำหรับค้นหาและเลือก Chrome profile ของผู้ใช้ Windows ปัจจุบัน
โดยอ่านเฉพาะ metadata จากไฟล์ `Local State` และไม่ผูก path กับชื่อ Windows user

## การใช้งาน

เมื่อเปิด HTML UI ครั้งแรก โปรแกรมจะแสดงหน้า Login ของ BlueLink โดยส่ง
Username/Password ไปยัง `https://videofindapi.bluelink.asia/api/auth/login`
ผ่าน HTTPS แล้วใช้ Token ที่ได้รับเพื่อเข้าใช้งานแอป ข้อมูล Login และ Token
ถูกเข้ารหัสด้วย Windows DPAPI สำหรับ Windows user ปัจจุบัน และเก็บใน
`%LOCALAPPDATA%\ChromeProfileManager` เพื่อรักษาข้อมูลเดิมจากรุ่นก่อน เมื่อ Token
หมดอายุ โปรแกรมจะแจ้งให้ผู้ใช้เข้าสู่ระบบอีกครั้งและจะไม่ Login อัตโนมัติ
หาก `planEndAt` ของบัญชีหมดอายุ หน้า Login จะแสดงขึ้นและล้างข้อมูล Login ที่บันทึกไว้
ปุ่ม **ออกจากระบบ** จะล้าง Token และข้อมูล Login ที่บันทึกในเครื่อง
แล้วกลับไปหน้า Login โดยไม่ปิดโปรแกรม

เปิดหน้า HTML UI โดยดับเบิลคลิก `Open Bluelink Profile Manager.bat` (หรือ `start_ui.bat`)
ไฟล์จะหา Python, เริ่ม local server บน `127.0.0.1` และเปิดหน้าเว็บให้อัตโนมัติ
หรือใช้คำสั่ง:

```powershell
python .\web_app.py
```

หน้า UI ใช้ mock `Bluelink Profile Manager` เป็นแนวทางและเก็บไฟล์ไว้ในโฟลเดอร์
`web` ได้แก่ `index.html`, `styles.css`, `app.js` และโลโก้ `logo.svg`

ปุ่มหลัก **ดึง Cookies** จะใช้ profile ที่ selection ไว้ หรือใช้ทั้งหมดหากไม่ได้เลือก
แล้วทำงานจาก card บนลงล่างทีละ profile โปรแกรมจะตรวจ Extension, เปิด Creator,
รอรับ Cookie header และรอให้หน้าต่าง Chrome ปิดก่อนจึงเปิด profile ถัดไป
หากยังไม่ได้เข้าสู่ระบบ Shopee card จะแสดง **กรุณาเข้าสู่ระบบ** โปรแกรมจะเปิด
หน้าต่างนั้นค้างไว้ให้ล็อกอิน แล้วทำรายการโปรไฟล์ถัดไปต่อทันทีโดยไม่รอ เมื่อ
เข้าสู่ระบบสำเร็จ Extension จะรับ Cookie แล้วปิดหน้าต่างนั้นเองตามเงื่อนไขปกติ
และ card จะเปลี่ยนเป็นสำเร็จ ส่วนกรณีรับข้อมูลแล้วแต่ Chrome ไม่ปิด โปรแกรมจะ
หยุดคิวเพื่อไม่ให้เปิดหลาย profile ซ้อนกัน

ปุ่ม **เช็ค Extension** ด้านบนจะตรวจโปรไฟล์ที่ selection ไว้ หากไม่เลือก profile
จะตรวจทั้งหมดตามลำดับบนลงล่าง โดยตรวจหาโฟลเดอร์ Extension ID
`dblnnoefinlljajdilfapmhafjmegafd` ใน `Local Extension Settings` ของแต่ละ profile
และแสดงผลใน card ว่าติดตั้งแล้วหรือยัง

ในหน้า UI ปุ่ม **โหลดใหม่** จะอ่านไฟล์ `Local State` อีกครั้ง แล้วอัปเดตรายชื่อ
และปุ่ม **เปิด Chrome** จะทำงานตามลำดับดังนี้:

1. เปิด `https://shopee.co.th/` ในโปรไฟล์ที่เลือก
2. รอให้หน้า Shopee โหลดเสร็จ
3. Extension เปลี่ยนหน้าไป `https://creator.shopee.co.th/insight/live/list`
4. รอให้หน้า Creator โหลดเสร็จ แล้วอ่านบัญชีและ Cookies
5. ส่ง Cookie header กลับเข้าโปรแกรม
6. หลังส่งสำเร็จ Extension จะปิดหน้าต่าง Chrome นี้อัตโนมัติ

ติ๊กช่อง selection ด้านซ้ายของ card ได้หลายโปรไฟล์ แล้วกด
**เปิด chrome://extensions (เลือก N)** โปรแกรมจะเปิดหน้าต่างใหม่ที่ `chrome://extensions`
ของทุกโปรไฟล์ โดยเปิด Chrome ก่อน รอ 2 วินาที แล้วจึงเรียกหน้า Extensions
โปรแกรมจะไม่เปิด File Explorer แต่จะคัดลอก path ของ Extension ไว้ใน clipboard

แต่ละ card มีปุ่ม **เปิดหน้า Extension** สำหรับเปิด `chrome://extensions` เฉพาะ
Chrome profile ของ card นั้นได้ทันที โดยไม่ต้องใช้ selection
ที่เลือก เปิดโฟลเดอร์ Extension และคัดลอก path ให้ หลังจากนั้นต้องเปิด Developer mode
และกด **Load unpacked** ในแต่ละโปรไฟล์ด้วยตนเองตามข้อกำหนดความปลอดภัยของ Chrome

คำสั่งที่โปรแกรมเรียกมีรูปแบบดังนี้ โดยเรียกแยกกันตามลำดับ:

```powershell
chrome.exe --profile-directory="Profile N" "https://shopee.co.th/"
chrome.exe --profile-directory="Profile N" "https://creator.shopee.co.th/insight/live/list"
```

ปุ่ม **Copy Shopee Cookies** จะเปิดใช้งานหลังจาก Extension ส่ง Cookies ของโปรไฟล์นั้น
เข้ามาแล้ว ข้อมูลถูกบันทึกแยกตามโฟลเดอร์ Chrome profile ในไฟล์
`data/shopee_profile_log.json` โดย Cookie header ถูกเข้ารหัสด้วย Windows DPAPI
และถอดรหัสได้เฉพาะ Windows user เดิม Card จะแสดงชื่อช่องจาก API `userInfo`,
เวลาที่รับล่าสุด และสถานะ Cookie จากรอบก่อน

ปุ่ม **เช็ค Cookie** จะนำ Cookie header ที่บันทึกไว้มาตรวจผ่าน API `userInfo`
แล้วแสดงสถานะ **ออนไลน์**, **หมดอายุ** หรือ **เชื่อมต่อตรวจสอบไม่ได้** พร้อมเวลาที่ตรวจล่าสุด

## ดูชื่อ API โดยไม่เปิด DevTools

โฟลเดอร์ `api-watcher-extension` เป็น Chrome Extension ที่แสดงเฉพาะ method และ
endpoint ของ Fetch/XHR ที่เริ่มจาก `creator.shopee.co.th` ไปยังโดเมน `shopee.co.th`
โดยตั้งใจไม่บันทึก query string, headers, request body หรือ cookies

ติดตั้งครั้งแรก:

1. เปิด `chrome://extensions`
2. เปิด **Developer mode**
3. เลือก **Load unpacked**
4. เลือกโฟลเดอร์ `api-watcher-extension` ของโปรเจกต์นี้
5. เปิดหรือรีเฟรชหน้า Shopee Creator แล้วกดไอคอน **Shopee Creator API Watcher**

Popup จะแสดงชื่อบัญชีที่ตรวจพบจากข้อความซึ่งมองเห็นได้ในส่วนหัวของหน้า Creator
โดยไม่อ่าน cookies และไม่เรียก private user-info API เพิ่มเติม หากแก้ไฟล์ Extension
ให้กดปุ่ม **Reload** ของ Extension ใน `chrome://extensions` แล้วรีเฟรชหน้า Creator

## คัดลอก Cookies ของหน้า Shopee

โฟลเดอร์ `shopee-cookie-copier` เป็น Chrome Extension แยกต่างหากสำหรับคัดลอก
Cookies ของแท็บ Shopee และส่งข้อมูลแบบ Cookie header กลับมายัง card ของโปรไฟล์ที่
เปิดจากโปรแกรม รองรับ Cookie header, JSON และ Netscape cookies.txt สำหรับ clipboard
แต่ข้อมูลที่ส่งเข้าโปรแกรมจะเป็น Cookie header เท่านั้น ดูขั้นตอนติดตั้งและคำเตือนได้ใน
`shopee-cookie-copier/README.md`

เมื่อติดตั้งผ่านปุ่ม **ติดตั้ง Extension อัตโนมัติ** โปรแกรมจะใช้โฟลเดอร์ที่เลือก
เป็นต้นทาง แล้วคัดลอกไฟล์ไปเก็บถาวรที่
`%LOCALAPPDATA%\ChromeProfileManager\extensions\shopee-cookie-copier`
ก่อนสั่ง Load unpacked เพื่อไม่ให้ Extension หายเมื่อ Electron Portable ปิดและ
ล้างโฟลเดอร์ชั่วคราว การเลือกโฟลเดอร์ต้นทางใหม่จะอัปเดตสำเนาที่ path เดิม
จึงไม่ทำให้ Extension ID เปลี่ยน

หน้าเดียวกันจะแสดงเวอร์ชันปัจจุบันและเวอร์ชันที่มากับโปรแกรม เมื่อมีเวอร์ชันใหม่
ปุ่ม **อัปเดตเป็น v…** จะคัดลอกไฟล์ใหม่ไปยัง path ถาวร แล้วเปิด
`chrome://extensions` เพื่อกด Reload ให้เฉพาะโปรไฟล์ที่ติดตั้ง Extension อยู่
หากบางโปรไฟล์ Reload ไม่สำเร็จ ระบบจะคงสถานะรอ Reload เพื่อให้ลองซ้ำหรือ Restart Chrome

แสดงจำนวนและรายชื่อ Chrome profiles:

```powershell
python .\main.py
```

เปิดโปรไฟล์ที่เลือก โดยใช้ค่า directory ที่แสดงจากคำสั่งด้านบน:

```powershell
python .\main.py --open "Profile 1"
```

โปรแกรมสร้าง path จาก `%LOCALAPPDATA%` อัตโนมัติ:

```text
%LOCALAPPDATA%\Google\Chrome\User Data\Local State
```

ข้อมูลที่ใช้คือ `profile.info_cache` ใน `Local State` ซึ่งเก็บชื่อโฟลเดอร์อย่าง
`Default`, `Profile 1`, `Profile 2` และชื่อที่ผู้ใช้ตั้งให้แต่ละโปรไฟล์

## สร้างชุด Portable

ดับเบิลคลิก `buildportable.bat` โปรแกรมจะตรวจหา PyInstaller (และติดตั้งให้หากยังไม่มี)
จากนั้นสร้างชุดพร้อมใช้งานไว้ที่ `portable\BluelinkProfileManager` ซึ่งรวมไฟล์ EXE,
Extension, ZIP และไฟล์เปิดโปรแกรมไว้แล้ว
