import sqlite3
import re
import sys

from pathlib import Path
from datetime import datetime
from brand_control import get_brand_status

ROOT = (
    Path(r"C:\WarrantyTracker")
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

DB = ROOT / "data" / "warranty.db"

BRANDS = ("hp", "lenovo", "dell")

CATEGORIES = (
    "masaüstü",
    "monitör",
    "notebook"
)


def eligible_serial(brand, serial):

    serial = (serial or "").strip()

    if not serial:
        return False

    if brand == "dell":

        return bool(
            re.fullmatch(
                r"[A-Za-z0-9]{7}",
                serial
            )
        )

    return True




def mark_serial_review(conn, brand):

    import unicodedata

    if brand != "lenovo":
        return 0

    def normalize(message):

        text = str(message or "").casefold()
        text = text.replace("\u0131", "i")

        return "".join(
            char
            for char in unicodedata.normalize("NFKD", text)
            if not unicodedata.combining(char)
        )

    rows = conn.execute("""
        SELECT
            a.asset_id,
            a.serial_number,
            w.warranty_status,
            (
                SELECT h.message
                FROM query_history h
                WHERE h.asset_id = a.asset_id
                  AND LOWER(TRIM(h.manufacturer)) = ?
                  AND UPPER(TRIM(h.serial_number)) =
                      UPPER(TRIM(a.serial_number))
                ORDER BY h.id DESC
                LIMIT 1
            ) AS last_message
        FROM assets a
        JOIN warranties w
            ON a.asset_id = w.asset_id
        WHERE a.is_active = 1
          AND LOWER(TRIM(a.manufacturer)) = ?
          AND w.last_successful_check IS NULL
          AND w.warranty_status IN (
              'NOT_CHECKED',
              'QUERY_ERROR',
              'UNDETERMINED'
          )
    """, (brand, brand)).fetchall()

    updated = 0

    for row in rows:

        message = normalize(
            row["last_message"]
        )

        if "seri numarasi dogrulanamadi" not in message:
            continue

        cursor = conn.execute("""
            UPDATE warranties
            SET
                warranty_status = 'REVIEW_REQUIRED',
                next_check = NULL,
                error_message = ?
            WHERE asset_id = ?
              AND last_successful_check IS NULL
              AND warranty_status IN (
                  'NOT_CHECKED',
                  'QUERY_ERROR',
                  'UNDETERMINED'
              )
        """, (
            "Seri numarasi dogrulanamadi. "
            "Snipe-IT seri numarasi kontrol edilmeli.",
            row["asset_id"]
        ))

        updated += cursor.rowcount

    return updated


def prepare_retry_devices(brands):

    brands = list(dict.fromkeys(
        str(brand).strip().casefold()
        for brand in brands
    ))

    results = {}

    for brand in brands:

        if brand not in BRANDS:

            raise ValueError(
                f"Gecersiz marka: {brand}"
            )

        results[brand] = {
            "prepared": 0,
            "skipped": 0
        }

    conn = sqlite3.connect(
        str(DB),
        timeout=30
    )

    conn.row_factory = sqlite3.Row

    try:

        conn.execute("BEGIN IMMEDIATE")

        for brand in brands:

            review_count = mark_serial_review(
                conn,
                brand
            )

            if review_count:

                print(
                    f"{brand.upper()} | "
                    f"SERI NO KONTROLU GEREKEN: {review_count}",
                    flush=True
                )

            info = get_brand_status(brand)

            if info["status"] != "ACTIVE":

                print(
                    f"{brand.upper()}: "
                    "MARKA BEKLEMEDE. ATLANDI.",
                    flush=True
                )

                continue

            rows = conn.execute("""
                SELECT
                    a.asset_id,
                    a.category,
                    a.serial_number,
                    w.warranty_status,
                    w.next_check
                FROM assets a
                JOIN warranties w
                    ON a.asset_id = w.asset_id
                WHERE a.is_active = 1
                  AND LOWER(TRIM(a.manufacturer)) = ?
                  AND w.last_successful_check IS NULL
                  AND w.warranty_status IN (
                      'QUERY_ERROR',
                      'UNDETERMINED'
                  )
            """, (brand,)).fetchall()

            for row in rows:

                category = (
                    row["category"] or ""
                ).strip().casefold()

                if category not in CATEGORIES:

                    results[brand]["skipped"] += 1
                    continue

                if not eligible_serial(
                    brand,
                    row["serial_number"]
                ):

                    results[brand]["skipped"] += 1
                    continue

                if row["next_check"]:

                    try:

                        next_check = datetime.fromisoformat(
                            row["next_check"]
                        )

                        if next_check.tzinfo:

                            current = datetime.now(
                                next_check.tzinfo
                            )

                        else:

                            current = datetime.now()

                        if next_check > current:

                            results[brand]["skipped"] += 1
                            continue

                    except ValueError:

                        results[brand]["skipped"] += 1
                        continue

                elif row["warranty_status"] == "UNDETERMINED":

                    results[brand]["skipped"] += 1
                    continue

                updated = conn.execute("""
                    UPDATE warranties
                    SET
                        warranty_status = 'NOT_CHECKED',
                        next_check = NULL
                    WHERE asset_id = ?
                      AND warranty_status IN (
                          'QUERY_ERROR',
                          'UNDETERMINED'
                      )
                      AND last_successful_check IS NULL
                """, (
                    row["asset_id"],
                ))

                results[brand]["prepared"] += (
                    updated.rowcount
                )

        conn.commit()

        for brand, result in results.items():

            print(
                f"{brand.upper()} | "
                f"YENIDEN SORGULANACAK: "
                f"{result['prepared']} | "
                f"ATLANAN: {result['skipped']}",
                flush=True
            )

        return results

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()

