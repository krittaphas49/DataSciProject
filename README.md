# Bangkok CCTV Traffic

โฟลเดอร์นี้รวมสคริปต์เก็บข้อมูล Traffy Fondue วิเคราะห์ภาพ CCTV และแสดงผลการจราจรในกรุงเทพฯ

| โฟลเดอร์ | หน้าที่ |
| --- | --- |
| `data/` | ชุดข้อมูลของโปรเจกต์ รวมถึง `raw.csv` ที่เก็บผลจับคู่กล้อง 100 ตัวกับสัญญาณไฟ |
| `data_collection/` | ดึงเรื่องร้องเรียนจาก Traffy Fondue และเขียน CSV สองไฟล์ชื่อขึ้นต้นด้วย `traffy_` ลงใน `data/` |
| `preprocessing/` | เลือกพื้นที่ถนน (ROI) วาดหน้ากากสิ่งกีดขวาง และจับคู่กล้องกับสัญญาณไฟในรัศมี 500 เมตร |
| `pipeline/` | คำนวณสัดส่วนพื้นที่ถนนที่รถครอบครองด้วย YOLO รวมผลกับ ResNet18 และสรุปเป็นรายชั่วโมง |
| `review/` | เตรียมคิวตรวจภาพ และนับผล yes/no จาก CSV จับคู่กล้องด้วย `count_yes_no.py` |
| `experiments/` | สคริปต์ทดลอง CLIP และ YOLO พร้อมชุดข้อมูลทดสอบ `test_hourly_congestion.csv` |
| `output/` | ผลจับคู่กล้องกับสัญญาณไฟ และตำแหน่งที่สคริปต์ทดลอง CLIP ใช้เขียนผล |
| `outputs/` | สมุดงานตรวจกล้องและสำเนาโปรเจกต์สำหรับเผยแพร่ |
| `traffic-dashboard/` | แอป Dash และหน้า `dashboard.html` ที่ลิงก์ไปยังแอปบนเครื่อง |
| `other_projects/dry_bean/` | รายงานของโปรเจกต์ Dry Bean |

## การรันจากโฟลเดอร์โปรเจกต์

เปิด Dashboard ด้วย `.venv/bin/python traffic-dashboard/app.py` แล้วเข้า [Dashboard บนเครื่อง](http://127.0.0.1:8050/)

ดูจำนวนกล้องใกล้สัญญาณไฟจากผลที่มีอยู่ด้วย `python review/count_yes_no.py` หากต้องการสร้างผลใหม่ ให้รัน `python preprocessing/traffic_api.py` สำหรับสัญญาณไฟทั่วไป (ใช้ `openpyxl`) หรือ `python preprocessing/check_completed_adaptive.py` สำหรับแยก Adaptive (ใช้แผนที่ออนไลน์)

ดูตัวเลือกการคำนวณพื้นที่ถนนและการตรวจผลด้วยคำสั่ง

```bash
python pipeline/road_coverage.py --help
python review/review_traffic.py --help
```

งานวิเคราะห์ภาพต้องมีภาพใน `cctv_images/<camera_id>/` โดยเก็บ ROI และ obstacle mask ใน `config/` และเก็บไฟล์น้ำหนัก YOLO ที่รากโปรเจกต์ ผลวิเคราะห์ของ pipeline อยู่ใน `results/` ส่วน Dashboard อ่าน CSV ที่เตรียมไว้ใน `data/` การรัน pipeline จึงไม่อัปเดตข้อมูลบน Dashboard โดยอัตโนมัติ

ก่อนรันงานที่ใช้ ResNet18 ต้องมี `src/classification/traffic_classifier.py` พร้อม checkpoint ของโมเดล และการวิเคราะห์แบบรวมต้องมี `config/traffic_integration.json` ส่วนการทดลอง CLIP ใช้ `config/prompts.py` เพิ่มเติม ไฟล์ประกอบเหล่านี้ต้องนำมาจากชุดฝึกและวิเคราะห์ภาพเดิม
