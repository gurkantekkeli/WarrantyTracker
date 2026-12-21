import re
import json

from datetime import date


def parse_warranty(text):

    text = text.replace("\\n", "\n")

    if "Garanti Geçmişi" in text:
        text = text.split("Garanti Geçmişi", 1)[1]

    text = text.split("İrtibatta kalın", 1)[0]

    records = []

    blocks = re.split(
        r"(?=KİMLİK:)",
        text
    )

    for block in blocks:

        code = re.search(
            r"KİMLİK:\s*([^\n]+)", block
        )

        start = re.search(
            r"Başlama Tarihi:\s*(\d{4}-\d{2}-\d{2})",
            block
        )

        end = re.search(
            r"Bitiş Tarihi:\s*(\d{4}-\d{2}-\d{2})",
            block
        )

        status = re.search(
            r"Durum:\s*([^\n]+)", block
        )

        if not code or not start or not end:
            continue

        try:

            start_date = date.fromisoformat(start.group(1))
            end_date = date.fromisoformat(end.group(1))

        except ValueError:
            continue

        if end_date <= start_date:
            continue

        remaining = (end_date - date.today()).days

        source_status = (
            status.group(1).strip()
            if status else ""
        )

        if remaining < 0 and source_status == "Süresi Doldu":

            warranty_status = "EXPIRED"

        elif (
            start_date <= date.today() <= end_date
            and source_status in ["Aktif", "Garanti Kapsamında"]
        ):

            warranty_status = "ACTIVE"

        else:

            warranty_status = "REVIEW_REQUIRED"

        records.append({
            "provider": "Lenovo",
            "warranty_code": code.group(1).strip(),
            "warranty_start": start_date.isoformat(),
            "warranty_end": end_date.isoformat(),
            "warranty_status": warranty_status,
            "remaining_days": max(0, remaining),
            "source_status": source_status
        })

    if not records:

        return {
            "provider": "Lenovo",
            "warranty_status": "UNDETERMINED"
        }

    result = max(
        records,
        key=lambda item: item["warranty_end"]
    )

    return result


if __name__ == "__main__":

    print("=" * 60)
    print("LENOVO WARRANTY PARSER TEST")
    print("=" * 60)

    sample = """
Garanti Geçmişi
2Y Courier/Carry in, 9X5
KİMLİK: TPG
Başlama Tarihi: 2024-03-08
Gün Kaldı: 0
Durum: Süresi Doldu
Bitiş Tarihi: 2026-05-06
İçerik Türleri: Depo
"""

    result = parse_warranty(sample)

    print(json.dumps(
        result,
        indent=4,
        ensure_ascii=False
    ))

    print("\nVERITABANLARINDA DEGISIKLIK YAPILMADI.")

