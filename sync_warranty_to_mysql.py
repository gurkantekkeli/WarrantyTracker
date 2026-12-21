from wt_config import get_mysql_config
import os
import sys
import sqlite3
import mysql.connector

from pathlib import Path
from datetime import datetime, date

ROOT = Path(__file__).resolve().parent

DB = ROOT / "data" / "warranty.db"
LOG = ROOT / "logs" / "mysql_warranty_sync.log"

APPLY = "--apply" in sys.argv


def log(message):

    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"

    print(line, flush=True)

    LOG.parent.mkdir(parents=True, exist_ok=True)

    with LOG.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


def normalize(value):

    return str(value or "").strip().casefold()


def parse_date(value):

    if not value:
        return None

    return date.fromisoformat(str(value).strip())


def parse_datetime(value):

    if not value:
        return None

    return datetime.fromisoformat(str(value).strip())


def read_warranties():

    conn = sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=30
    )

    conn.row_factory = sqlite3.Row

    try:

        rows = conn.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.serial_number,
                a.manufacturer,
                a.model,
                a.category,
                w.serial_number AS warranty_serial,
                w.warranty_start,
                w.warranty_end,
                w.warranty_status,
                w.last_successful_check
            FROM assets a
            INNER JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
              AND w.warranty_status IN (
                  'ACTIVE',
                  'EXPIRED',
                  'EXPIRING'
              )
              AND w.warranty_end IS NOT NULL
              AND w.last_successful_check IS NOT NULL
            ORDER BY a.asset_id
        """).fetchall()

        return [dict(row) for row in rows]

    finally:

        conn.close()


def connect_mysql():

    password = os.environ.get(
        "WARRANTY_MYSQL_WRITER_PASSWORD"
    )

    if not password:

        raise RuntimeError(
            "MySQL writer parolasi bulunamadi."
        )

    return mysql.connector.connect(
        **get_mysql_config("writer"),
        password=password,
        connection_timeout=15,
        autocommit=False
    )


def main():

    log("=" * 65)

    log("WARRANTY TRACKER - MYSQL GARANTI AKTARIMI")

    log("MOD: " + (
        "GERCEK AKTARIM" if APPLY
        else "TEST - YAZMA YOK"
    ))

    warranties = read_warranties()

    log(f"DOGRULANMIS SQLITE KAYDI: {len(warranties)}")

    conn = connect_mysql()

    cursor = conn.cursor(dictionary=True)

    updated = 0
    unchanged = 0
    skipped = 0

    try:

        cursor.execute("SELECT CURRENT_USER() AS account")

        account = cursor.fetchone()["account"]

        log(f"MYSQL BAGLANTISI BASARILI: {account}")

        for item in warranties:

            asset_id = int(item["asset_id"])

            try:

                start = parse_date(item["warranty_start"])

                end = parse_date(item["warranty_end"])

                checked = parse_datetime(
                    item["last_successful_check"]
                )

                if not end or not checked:

                    raise ValueError(
                        "Garanti tarihi veya sorgulama tarihi eksik."
                    )

                if start and start > end:

                    raise ValueError(
                        "Garanti tarihleri gecersiz."
                    )

                serial = normalize(
                    item["serial_number"]
                )

                if (
                    not serial
                    or serial != normalize(
                        item["warranty_serial"]
                    )
                ):

                    raise ValueError(
                        "SQLite seri numarasi eslesmiyor."
                    )

            except (ValueError, TypeError) as error:

                skipped += 1

                log(
                    f"ATLANDI: {asset_id} | {error}"
                )

                continue

            cursor.execute("""
                SELECT
                    a.id,
                    a.asset_tag,
                    a.serial,
                    a.model_id,
                    a.warranty_start_date,
                    a.warranty_end_date,
                    a.warranty_last_checked,
                    a.warranty_invalidated_at,
                    m.name AS model,
                    mf.name AS manufacturer,
                    c.name AS category
                FROM assets a
                INNER JOIN models m
                    ON m.id = a.model_id
                INNER JOIN manufacturers mf
                    ON mf.id = m.manufacturer_id
                LEFT JOIN categories c
                    ON c.id = m.category_id
                WHERE a.id = %s
                  AND a.deleted_at IS NULL
                  AND COALESCE(a.archived, 0) = 0
                FOR UPDATE
            """, (asset_id,))

            current = cursor.fetchone()

            if not current:

                skipped += 1

                log(
                    f"ATLANDI: {asset_id} | "
                    "Aktif MySQL cihazi bulunamadi."
                )

                continue

            if (
                normalize(current["serial"]) != serial
                or normalize(current["manufacturer"])
                    != normalize(item["manufacturer"])
                or normalize(current["model"])
                    != normalize(item["model"])
                or normalize(current["category"])
                    != normalize(item["category"])
            ):

                skipped += 1

                log(
                    f"ATLANDI: {asset_id} | "
                    "Cihaz bilgileri eslesmiyor."
                )

                continue

            invalidated = current[
                "warranty_invalidated_at"
            ]

            if invalidated and checked <= invalidated:

                skipped += 1

                log(
                    f"ATLANDI: {asset_id} | "
                    "Eski garanti kaydi gecersiz. "
                    "Yeni sorgulama gerekli."
                )

                continue

            current_checked = current[
                "warranty_last_checked"
            ]

            if (
                current_checked
                and current_checked > checked
            ):

                skipped += 1

                log(
                    f"ATLANDI: {asset_id} | "
                    "MySQL kaydi daha guncel."
                )

                continue

            if (
                current["warranty_start_date"] == start
                and current["warranty_end_date"] == end
                and current_checked == checked
            ):

                unchanged += 1

                continue

            if APPLY:

                cursor.execute("""
                    UPDATE assets
                    SET
                        warranty_start_date = %s,
                        warranty_end_date = %s,
                        warranty_last_checked = %s
                    WHERE id = %s
                      AND model_id = %s
                      AND serial = %s
                      AND deleted_at IS NULL
                      AND COALESCE(archived, 0) = 0
                """, (
                    start,
                    end,
                    checked,
                    asset_id,
                    current["model_id"],
                    current["serial"]
                ))

                if cursor.rowcount != 1:

                    raise RuntimeError(
                        f"MySQL kaydi degisti: {asset_id}"
                    )

            updated += 1

            log(
                f"{'AKTARILDI' if APPLY else 'AKTARILACAK'}: "
                f"{item['asset_tag']} | "
                f"{item['manufacturer']} | "
                f"{item['serial_number']} | "
                f"{end}"
            )

        if APPLY:

            conn.commit()

            log("MYSQL KAYITLARI ONAYLANDI.")

        else:

            conn.rollback()

            log("TEST TAMAMLANDI. MYSQL DEGISMEDI.")

    except Exception:

        conn.rollback()

        raise

    finally:

        cursor.close()
        conn.close()

    log("=" * 65)

    log("GARANTI AKTARIM RAPORU")

    log(f"TOPLAM SQLITE KAYDI: {len(warranties)}")

    log(
        f"{'GUNCELLENEN' if APPLY else 'GUNCELLENECEK'}: "
        f"{updated}"
    )

    log(f"ZATEN GUNCEL: {unchanged}")

    log(f"ATLANAN: {skipped}")

    log("=" * 65)


if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        log(f"KRITIK HATA: {error}")

        sys.exit(1)

