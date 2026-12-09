import csv
import sys
from pathlib import Path


OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"
RESULTS = (
    ("cctv_500m.csv", "near_traffic_signal_500m"),
    ("cctv_100_completed_adaptive_500m.csv", "near_adaptive_signal_500m"),
)


def count_yes_no(path, column):
    counts = {"yes": 0, "no": 0}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if column not in (reader.fieldnames or []):
            raise ValueError(f"{path.name} ไม่มีคอลัมน์ {column}")
        for row in reader:
            value = (row[column] or "").strip().lower()
            if value not in counts:
                raise ValueError(f"{path.name} บรรทัด {reader.line_num} พบค่า {value!r} ในคอลัมน์ {column}")
            counts[value] += 1
    return counts


def main():
    for filename, column in RESULTS:
        counts = count_yes_no(OUTPUT_DIR / filename, column)
        print(f"{column}  yes = {counts['yes']}  no = {counts['no']}  รวม = {sum(counts.values())}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, csv.Error) as error:
        sys.exit(f"อ่านผลลัพธ์ไม่ได้: {error}")
