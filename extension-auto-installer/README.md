# Chrome Extension Auto Installer

ติดตั้ง Chrome Extension แบบ unpacked (โฟลเดอร์ที่มี `manifest.json`) ลงหลาย Chrome
Profile อัตโนมัติ: เลือกโฟลเดอร์ ติ๊กโปรไฟล์ แล้วกด **ติดตั้ง**

## เริ่มใช้งาน

ดับเบิลคลิก `start.bat` (ครั้งแรกจะติดตั้ง `pywinauto` ให้เอง) หรือรันเอง:

```powershell
python -m pip install -r requirements.txt
python installer_app.py
```

1. **เลือกโฟลเดอร์…** ได้ 2 แบบ
   - โฟลเดอร์ของ Extension เอง (มี `manifest.json`) → ติดตั้ง 1 ตัว
   - โฟลเดอร์แม่ที่มี Extension หลายตัวเป็นโฟลเดอร์ย่อย → เลือกติ๊กได้ทีละตัว
2. ติ๊ก Profile ที่ต้องการ (รายชื่ออ่านจาก `Local State` เช่น `Default`, `Profile 1`,
   `Profile 2` …) คอลัมน์ **สถานะ** แสดงว่าโปรไฟล์นั้นติดตั้งแล้วหรือยัง
3. กด **▶ ติดตั้ง** แล้ว**อย่าแตะเมาส์หรือคีย์บอร์ดกับ Chrome** จนกว่าจะเสร็จ

โปรแกรมจำโฟลเดอร์และโปรไฟล์ที่เลือกล่าสุดไว้ใน `settings.json`

## ทำงานอย่างไร

Chrome ไม่มีช่องทางภายนอกที่ติดตั้ง unpacked extension ลงโปรไฟล์ที่มีอยู่ได้โดยตรง
(`--load-extension` ใช้ไม่ได้ใน Chrome 137 ขึ้นไป และ remote debugging ถูกปิดสำหรับ
User Data ปกติ) โปรแกรมจึงทำแบบเดียวกับที่คนทำ ผ่าน Windows UI Automation:

1. เปิดหน้าต่างใหม่ของโปรไฟล์ แล้วไปที่ `chrome://extensions`
2. เปิด **Developer mode** ถ้ายังปิดอยู่
3. กด **Load unpacked** แล้วกรอก path ในหน้าต่างเลือกโฟลเดอร์ จากนั้นกด Select Folder
4. ยืนยันว่ามีการ์ด Extension ใหม่ขึ้นมา (หรือมีรายการใน Preferences ของโปรไฟล์)
5. ถ้าสำเร็จ ปิดหน้าต่างนั้น แล้วทำโปรไฟล์ถัดไป

ปุ่มต่างๆ หาจาก HTML id (`devMode`, `loadUnpacked`) จึงใช้ได้ทั้ง Chrome ภาษาไทยและอังกฤษ
และไม่ขึ้นกับขนาดหน้าต่าง ถ้า Chrome แจ้ง **Failed to load extension** (เช่น manifest ผิด)
โปรแกรมจะแสดงข้อความ error นั้นในช่องสถานะ และเปิดหน้าต่างค้างไว้ให้ตรวจสอบ

## หมายเหตุ

- Chrome จำ path ของโฟลเดอร์ Extension ไว้ ถ้าย้ายหรือลบโฟลเดอร์ Extension จะหายไปจาก
  Chrome ให้เก็บโฟลเดอร์ไว้ที่เดิม
- Extension ID ของ unpacked extension คำนวณจาก path จึงเป็น ID เดียวกันทุกโปรไฟล์
  ตราบใดที่ใช้ path เดิม
- Chrome อาจแสดงแถบเตือนเรื่อง Developer mode extensions ตอนเปิด ซึ่งเป็นพฤติกรรมปกติของ Chrome
- ใช้กับ Chrome User Data อื่นได้ (เช่นโปรไฟล์ทดสอบ):
  `python installer_app.py --user-data-dir "D:\ChromeTest"`

## ไฟล์

| ไฟล์ | หน้าที่ |
| --- | --- |
| `installer_app.py` | หน้าจอ (tkinter) และคิวติดตั้งทีละโปรไฟล์ |
| `ext_automation.py` | ควบคุม `chrome://extensions` และหน้าต่างเลือกโฟลเดอร์ ด้วย pywinauto |
| `ext_core.py` | อ่านรายชื่อโปรไฟล์, สแกน manifest, คำนวณ Extension ID, ตรวจว่าติดตั้งแล้ว |
| `start.bat` | ติดตั้ง dependency (ถ้ายังไม่มี) แล้วเปิดโปรแกรม |
