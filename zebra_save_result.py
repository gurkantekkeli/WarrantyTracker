import sqlite3
import sys

from pathlib import Path
from datetime import datetime, date, timedelta

from zebra_engine import read_zebra
from query_lock import QueryLock


ROOT = Path(r"C:\WarrantyTracker")
DB = ROOT / "data" / "warranty.db"


def save_warranty(result):

    serial = result["serial_number"].strip().upper()

    status = result["warranty_status"]

    if status not in ("ACTIVE", "EXPIRED"):

        raise RuntimeError(
            "Kesin dogrulanmamis garanti kaydedilemez."
        )

    start = date.fromisoformat(result["warranty_start"])
    end = date.fromisoformat(result["warranty_end"])

    if end < start:

        raise RuntimeError(
            "Gecersiz garanti tarih araligi."
        )

    now = datetime.now()

    checked_at = now.strftime("%Y-%m-%d %H:%M:%S")

    next_check = (
        now + timedelta(days=30)
    ).strftime("%Y-%m-%d %H:%M:%S")

    conn = sqlite3.connect(DB, timeout=30)

    conn.row_factory = sqlite3.Row

    try:

        conn.execute("BEGIN IMMEDIATE")

        rows = conn.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.model,
                a.category,
                a.serial_number,
                w.warranty_status,
                w.last_successful_check
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
              AND LOWER(TRIM(a.manufacturer)) = 'zebra'
              AND UPPER(TRIM(a.serial_number)) = ?
        """, (serial,)).fetchall()

        if len(rows) != 1:

            raise RuntimeError(
                "Tek ve eslesen Zebra cihaz kaydi bulunamadi."
            )

        asset = dict(rows[0])

        allowed_categories = (
            "Barkod Yaz\u0131c\u0131",
            "El Terminali",
            "Barkod Okuyucu"
        )

        if asset["category"] not in allowed_categories:

            raise RuntimeError(
                "Cihaz izin verilen Zebra kategorisinde degil."
            )

        print("DEMIRBAS :", asset["asset_tag"])
        print("MODEL    :", asset["model"])
        print("KATEGORI :", asset["category"])
        print("SERI NO  :", serial)

        if (
            asset["last_successful_check"]
            or asset["warranty_status"] != "NOT_CHECKED"
        ):

            raise RuntimeError(
                "Mevcut garanti kaydi korundu. "
                "Cihaz durumu: " + asset["warranty_status"]
            )

        updated = conn.execute("""
            UPDATE warranties
            SET serial_number = ?,
                warranty_start = ?,
                warranty_end = ?,
                warranty_status = ?,
                warranty_type = ?,
                provider = ?,
                source_url = ?,
                last_checked = ?,
                last_successful_check = ?,
                next_check = ?,
                error_message = NULL
            WHERE asset_id = ?
              AND warranty_status = 'NOT_CHECKED'
              AND last_successful_check IS NULL
        """, (
            asset["serial_number"],
            result["warranty_start"],
            result["warranty_end"],
            status,
            result["warranty_type"],
            result["provider"],
            result["source_url"],
            checked_at,
            checked_at,
            next_check,
            asset["asset_id"]
        ))

        if updated.rowcount != 1:

            raise RuntimeError(
                "Zebra garanti kaydi guncellenemedi."
            )

        conn.execute("""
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
            "Zebra",
            serial,
            status,
            "Zebra resmi garanti sayfasindan dogrulandi."
        ))

        conn.execute("""
            UPDATE assets
            SET warranty_requery_pending = 0
            WHERE asset_id = ?
        """, (asset["asset_id"],))

        conn.commit()

        print("=" * 65)
        print("ZEBRA GARANTI KAYDI BASARILI")
        print("=" * 65)
        print("BASLANGIC:", result["warranty_start"])
        print("BITIS    :", result["warranty_end"])
        print("DURUM    :", status)
        print("KAYNAK   :", result["provider"])
        print("SQLITE GUNCELLENDI")
        print("MYSQL UZERINDE DEGISIKLIK YAPILMADI")
        print("=" * 65)

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


if __name__ == "__main__":

    try:

        if len(sys.argv) != 2:
            raise RuntimeError("Seri numarasi belirtilmeli.")

        with QueryLock():

            result = read_zebra(sys.argv[1])

            save_warranty(result)

    except Exception as error:

        print("HATA:", error, flush=True)

        sys.exit(1)