import re
import json
import sqlite3
import requests

from pathlib import Path
from weekly_assets import weekly_target_sql
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlparse, unquote

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "warranty.db"

PROVIDER = "Lenovo Official Website"


def connect_db():

    connection = sqlite3.connect(DB, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def get_next_asset():

    connection = connect_db()

    try:

        row = connection.execute(weekly_target_sql("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.model,
                a.manufacturer,
                a.serial_number
            FROM assets a
            INNER JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
              AND LOWER(TRIM(a.manufacturer)) = 'lenovo'
              AND w.warranty_status = 'NOT_CHECKED'
              AND TRIM(COALESCE(a.serial_number, '')) <> ''
              AND (
                  w.next_check IS NULL
                  OR datetime(w.next_check) <= datetime('now')
              )
            ORDER BY a.asset_id
            LIMIT 1
        """)).fetchone()

        return dict(row) if row else None

    finally:

        connection.close()


def extract_json(html):

    pattern = re.compile(
        r"window\.ds_warranties\s*(?:\|\||=)\s*"
    )

    decoder = json.JSONDecoder()

    for match in pattern.finditer(html):

        try:

            data, position = decoder.raw_decode(
                html[match.end():].lstrip()
            )

            if isinstance(data, dict):

                if (
                    "BaseWarranties" in data
                    or "UpmaWarranties" in data
                ):

                    return data

        except json.JSONDecodeError:

            continue

    raise ValueError(
        "Lenovo garanti JSON verisi bulunamadi."
    )


def query_lenovo(serial):

    serial = serial.strip()

    url = (
        "https://pcsupport.lenovo.com/products/"
        + quote(serial, safe="")
        + "/warranty"
    )

    response = requests.get(
        url,
        timeout=45
    )

    print("HTTP STATUS :", response.status_code)
    print("FINAL URL   :", response.url)

    if response.status_code in (401, 403, 429):

        raise PermissionError(
            f"HTTP {response.status_code} - "
            "Erisim veya sorgulama limiti."
        )

    response.raise_for_status()

    final_url = urlparse(response.url)

    if (
        final_url.scheme != "https"
        or final_url.hostname != "pcsupport.lenovo.com"
    ):

        raise ValueError(
            "Beklenmeyen yonlendirme."
        )

    path_parts = [
        unquote(part).casefold()
        for part in final_url.path.split("/")
    ]

    if serial.casefold() not in path_parts:

        raise ValueError(
            "Seri numarasi dogrulanamadi."
        )

    data = extract_json(response.text)

    records = []

    for group in [
        "BaseWarranties",
        "UpmaWarranties"
    ]:

        for item in data.get(group) or []:

            if not isinstance(item, dict):

                continue

            if str(
                item.get("Category") or ""
            ).strip().upper() != "MACHINE":

                continue

            try:

                start = date.fromisoformat(
                    str(item.get("Start") or "")[:10]
                )

                end = date.fromisoformat(
                    str(item.get("End") or "")[:10]
                )

            except ValueError:

                continue

            if end < start:

                continue

            records.append({
                "start": start,
                "end": end,
                "type": item.get("Type"),
                "name": item.get("Name"),
                "code": item.get("WarrentyType"),
                "source_status": item.get("StatusV2"),
                "duration": item.get("Duration")
            })

    if not records:

        return {
            "warranty_start": None,
            "warranty_end": None,
            "warranty_status": "UNDETERMINED",
            "warranty_type": None,
            "source_url": response.url,
            "error_message": (
                "Gecerli cihaz garantisi bulunamadi."
            )
        }

    print("\nBULUNAN GARANTILER")
    print("-" * 60)

    for record in records:

        print(
            record["type"],
            "|",
            record["start"],
            "|",
            record["end"],
            "|",
            record["name"]
        )

    selected = max(
        records,
        key=lambda item: item["end"]
    )

    today = date.today()

    source_status = str(
        selected["source_status"] or ""
    ).strip().casefold()

    if selected["start"] == selected["end"]:

        status = (
            "EXPIRED"
            if selected["end"] < today
            else "ACTIVE"
        )

    elif (
        selected["end"] < today
        and source_status == "expired"
    ):

        status = "EXPIRED"

    elif (
        selected["start"] <= today <= selected["end"]
        and source_status in (
            "active",
            "in warranty",
            "inwarranty"
        )
    ):

        status = "ACTIVE"

    else:

        status = "REVIEW_REQUIRED"

    warranty_type = " | ".join(
        str(value)
        for value in [
            selected["type"],
            selected["name"],
            selected["code"]
        ]
        if value
    )

    return {
        "warranty_start": selected["start"].isoformat(),
        "warranty_end": selected["end"].isoformat(),
        "warranty_status": status,
        "warranty_type": warranty_type,
        "source_url": response.url,
        "error_message": (
            None
            if status in ("ACTIVE", "EXPIRED")
            else "Garanti durumu kontrol edilmeli: "
                 + source_status
        )
    }


def save_result(asset, result):

    now = datetime.now().isoformat(
        sep=" ",
        timespec="seconds"
    )

    connection = connect_db()

    try:

        connection.execute("BEGIN IMMEDIATE")

        current = connection.execute("""
            SELECT
                a.serial_number,
                a.manufacturer,
                a.is_active,
                w.warranty_status
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.asset_id = ?
        """, (asset["asset_id"],)).fetchone()

        if (
            current is None
            or current["is_active"] != 1
            or current["serial_number"] != asset["serial_number"]
            or current["manufacturer"] != asset["manufacturer"]
            or current["warranty_status"] != "NOT_CHECKED"
        ):

            raise ValueError(
                "Envanter kaydi degisti. Sonuc kaydedilmedi."
            )

        setting = connection.execute("""
            SELECT setting_value
            FROM settings
            WHERE setting_key = 'query_interval_days'
        """).fetchone()

        interval = max(
            1,
            int(setting[0]) if setting else 30
        )

        next_check = (
            datetime.now() + timedelta(days=interval)
        ).isoformat(
            sep=" ",
            timespec="seconds"
        )

        successful = result["warranty_status"] in (
            "ACTIVE",
            "EXPIRED"
        )

        connection.execute("""
            UPDATE warranties
            SET
                serial_number = ?,
                warranty_start = ?,
                warranty_end = ?,
                warranty_status = ?,
                warranty_type = ?,
                provider = ?,
                source_url = ?,
                last_checked = ?,
                last_successful_check = ?,
                next_check = ?,
                error_message = ?
            WHERE asset_id = ?
        """, (
            asset["serial_number"],
            result["warranty_start"],
            result["warranty_end"],
            result["warranty_status"],
            result["warranty_type"],
            PROVIDER,
            result["source_url"],
            now,
            now if successful else None,
            next_check,
            result["error_message"],
            asset["asset_id"]
        ))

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
            asset["asset_id"],
            "Lenovo",
            asset["serial_number"],
            result["warranty_status"],
            result["error_message"] or (
                "Lenovo garanti sorgulama basarili."
            )
        ))

        connection.commit()

    except Exception:

        connection.rollback()
        raise

    finally:

        connection.close()


def save_error(asset, error):

    connection = connect_db()

    try:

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
            asset["asset_id"],
            "Lenovo",
            asset["serial_number"],
            "QUERY_ERROR",
            str(error)[:1000]
        ))

        connection.commit()

    finally:

        connection.close()


def main():

    print("=" * 65)
    print("WARRANTY TRACKER - LENOVO ENGINE")
    print("=" * 65)

    asset = get_next_asset()

    if not asset:

        print("Bekleyen Lenovo cihaz bulunamadi.")
        return

    print("ASSET ID  :", asset["asset_id"])
    print("ASSET TAG :", asset["asset_tag"])
    print("MODEL     :", asset["model"])
    print("SERI NO   :", asset["serial_number"])

    try:

        result = query_lenovo(
            asset["serial_number"]
        )

        save_result(asset, result)

        print("\n" + "=" * 65)
        print("LENOVO GARANTI SONUCU")
        print("=" * 65)

        print("BASLANGIC :", result["warranty_start"])
        print("BITIS     :", result["warranty_end"])
        print("DURUM     :", result["warranty_status"])
        print("GARANTI   :", result["warranty_type"])

        print("\nSQLITE KAYDI BASARILI.")
        print("MYSQL UZERINDE DEGISIKLIK YAPILMADI.")

    except Exception as error:

        print("\nHATA:", error)

        save_error(asset, error)

        print("Mevcut garanti bilgileri korundu.")

        raise SystemExit(1)


if __name__ == "__main__":

    main()

