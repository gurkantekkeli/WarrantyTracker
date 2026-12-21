import re
import sqlite3
from datetime import datetime, timedelta, date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "warranty.db"
RESULT_PATH = ROOT / "logs" / "hp_result.txt"


def parse_date(value):

    formats = [
        "%B %d, %Y",
        "%b %d, %Y",
        "%d.%m.%Y",
        "%Y-%m-%d",
        "%d/%m/%Y"
    ]

    for fmt in formats:
        try:
            return datetime.strptime(
                value.strip(), fmt
            ).date()
        except ValueError:
            continue

    raise ValueError(f"Tarih okunamadi: {value}")


def parse_hp_result(text):

    serial_match = re.search(
        r"^Seri:\s*(.+)$",
        text,
        re.MULTILINE
    )

    if not serial_match:
        raise ValueError("Seri numarasi bulunamadi.")

    serial = serial_match.group(1).strip()

    blocks = re.split(r"(?m)^Kapsam türü\s*$", text)

    contracts = []

    for block in blocks[1:]:

        coverage = block.strip().splitlines()[0]

        service = re.search(
            r"Servis türü\s*\n([^\n]+)",
            block
        )

        status = re.search(
            r"Durum\s*\n([^\n]+)",
            block
        )

        start = re.search(
            r"Başlangıç tarihi\s*\n([^\n]+)",
            block
        )

        end = re.search(
            r"Bitiş tarihi\s*\n([^\n]+)",
            block
        )

        if not all([service, status, start, end]):
            continue

        contracts.append({
            "coverage": coverage,
            "service": service.group(1).strip(),
            "status": status.group(1).strip(),
            "start": parse_date(start.group(1)),
            "end": parse_date(end.group(1))
        })

    if not contracts:
        raise ValueError("Garanti detaylari bulunamadi.")

    hardware = [
        item for item in contracts
        if (
            "hwm" in item["service"].lower()
            or "hw maintenance" in item["service"].lower()
            or "hardware" in item["service"].lower()
        )
        and "initial setup" not in item["service"].lower()
    ]

    if not hardware:
        raise ValueError(
            "Dogrulanabilir donanim garantisi bulunamadi."
        )

    latest = max(
        hardware,
        key=lambda item: item["end"]
    )

    return {
        "serial": serial,
        "start": min(
            item["start"] for item in hardware
        ),
        "end": latest["end"],
        "coverage": latest["coverage"],
        "source_status": latest["status"],
        "contracts": contracts
    }


def save_result(result):

    today = date.today()

    remaining = (result["end"] - today).days

    if result["end"] < result["start"]:
        status = "UNDETERMINED"
    elif result["end"] == result["start"]:
        status = (
            "EXPIRED"
            if result["end"] < today
            else "ACTIVE"
        )
    elif result["end"] < today:
        status = "EXPIRED"
    elif (
        result["start"] <= today
        and result["source_status"].casefold()
        in {"aktif", "active", "etkin"}
    ):
        status = "ACTIVE"
    else:
        status = "REVIEW_REQUIRED"

    now = datetime.now().isoformat(
        timespec="seconds"
    )

    next_check = (
        datetime.now() + timedelta(days=30)
    ).isoformat(timespec="seconds")

    connection = sqlite3.connect(DB_PATH)

    try:

        matches = connection.execute("""
            SELECT asset_id, asset_tag
            FROM assets
            WHERE manufacturer = 'HP'
              AND serial_number = ?
              AND is_active = 1
        """, (result["serial"],)).fetchall()

        if len(matches) != 1:
            raise ValueError(
                "Seri numarasi benzersiz bir cihazla eslesmedi."
            )

        asset_id, asset_tag = matches[0]

        cursor = connection.execute("""
            UPDATE warranties
            SET warranty_start = ?,
                warranty_end = ?,
                warranty_status = ?,
                warranty_type = ?,
                provider = 'HP',
                source_url = ?,
                last_checked = ?,
                last_successful_check = ?,
                next_check = ?,
                error_message = NULL
            WHERE asset_id = ?
        """, (
            result["start"].isoformat(),
            result["end"].isoformat(),
            status,
            result["coverage"],
            "https://support.hp.com/tr-tr/check-warranty",
            now,
            now,
            next_check,
            asset_id
        ))

        if cursor.rowcount != 1:
            raise RuntimeError(
                "Garanti kaydi guncellenemedi."
            )

        connection.execute("""
            INSERT INTO query_history (
                asset_id,
                manufacturer,
                serial_number,
                query_status,
                message
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            asset_id,
            "HP",
            result["serial"],
            "SUCCESS",
            f"Garanti bitis: {result['end']}"
        ))

        connection.commit()

        print("=" * 60)
        print("HP GARANTI KAYDI BASARILI")
        print("=" * 60)
        print("ASSET TAG       :", asset_tag)
        print("SERI NUMARASI   :", result["serial"])
        print("GARANTI BASLANGIC:", result["start"])
        print("GARANTI BITIS   :", result["end"])
        print("GARANTI TURU    :", result["coverage"])
        print("GARANTI DURUMU  :", status)
        print("KALAN GUN       :", max(0, remaining))
        print("SONRAKI KONTROL :", next_check)
        print("=" * 60)
        print("Veriler yalnizca SQLite'a kaydedildi.")

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


if __name__ == "__main__":

    try:
        text = RESULT_PATH.read_text(encoding="utf-8")
        result = parse_hp_result(text)
        save_result(result)

    except Exception as error:
        print("HATA:", error)
        raise SystemExit(1)


