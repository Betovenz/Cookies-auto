# Shopee Cookie Copier 1.3.8

Chrome Extension (Manifest V3) สำหรับคัดลอก Cookies ของหน้า Shopee ที่เปิดอยู่
และส่งข้อมูลเข้า Bluelink Profile Manager ที่ทำงานอยู่ในเครื่องผ่าน `127.0.0.1`
ข้อมูลที่ส่งเข้าโปรแกรมเป็น **Cookie header เท่านั้น** ไม่มี JSON หรือ Netscape
และไม่มีการส่งข้อมูลไปยังเครื่องภายนอก

## ติดตั้ง

1. เปิด `chrome://extensions`
2. เปิด **Developer mode** ที่มุมขวาบน
3. กด **Load unpacked**
4. เลือกโฟลเดอร์ `shopee-cookie-copier`
5. เปิดหน้า `https://creator.shopee.co.th/` แล้วกดไอคอน Extension
6. เลือกรูปแบบและกด **คัดลอก Cookies**

ต้องติดตั้ง Extension ใน Chrome profile แต่ละตัวที่ต้องการใช้งาน จากนั้นเปิด
Bluelink Profile Manager และกด **เปิด Chrome** จาก card ที่ต้องการ โปรแกรมจะใส่ token
ชั่วคราวเพื่อจับคู่ข้อมูลกับ card ให้ถูกโปรไฟล์ เมื่อหน้า Creator เปิด Extension จะ:

1. เรียก `/supply/api/lm/sellercenter/userInfo` เพื่ออ่าน `userName`
2. ส่ง Cookies แบบ Cookie header และชื่อช่องเข้าโปรแกรม
3. แสดงเวลาที่ส่งล่าสุดใน popup
4. เปิดใช้ปุ่ม **Copy Shopee Cookies** และแสดงเวลารับล่าสุดใน card
5. ปิดหน้าต่าง Chrome ที่ส่งข้อมูลทันทีหลัง backend ตอบรับข้อมูลแล้ว หากปิดหน้าต่าง
   ไม่สำเร็จจะ fallback เป็นการปิด tab ที่ส่งข้อมูล
6. หากยังไม่ได้เข้าสู่ระบบ Shopee จะส่งสถานะ **กรุณาเข้าสู่ระบบ** ไปยัง card แล้ว
   **เปิดหน้าต่างค้างไว้** ให้ล็อกอิน (โปรแกรมทำรายการโปรไฟล์ถัดไปต่อทันที) เมื่อ
   เข้าสู่ระบบสำเร็จ Extension จะรับ Cookie แล้วปิดหน้าต่างนั้นเองตามเงื่อนไขปกติ

Bluelink Profile Manager จะเปิดขั้นตอน Shopee ในหน้าต่างใหม่แยกจากหน้าต่างงานอื่น
เพื่อให้การปิดอัตโนมัติไม่กระทบแท็บในหน้าต่างเดิม

ทุกครั้งที่หน้า Creator เปิด Extension จะดึง Cookie ปัจจุบันส่งทับข้อมูลรอบก่อน
แม้ profile นั้นเคยบันทึกข้อมูลแล้ว

รองรับ 3 รูปแบบ:

- `Cookie header` สำหรับค่า `name=value; name2=value2`
- `JSON` สำหรับนำไปประมวลผลต่อ
- `Netscape cookies.txt` สำหรับเครื่องมือที่รองรับไฟล์รูปแบบนี้

ตัวเลือกเหล่านี้มีผลเฉพาะข้อมูลที่คัดลอกลง clipboard จาก popup ส่วนข้อมูลที่ส่งเข้า
Bluelink Profile Manager จะเป็น Cookie header เสมอ

> Cookies อาจเป็นข้อมูลยืนยันตัวตนของบัญชี ห้ามเผยแพร่ ส่งให้ผู้อื่น
> หรือวางในเว็บไซต์/โปรแกรมที่ไม่เชื่อถือ
