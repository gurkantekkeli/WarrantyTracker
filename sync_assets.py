from datetime import datetime
from getpass import getpass
from database import get_assets
from local_database import get_connection


EXCLUDED_CATEGORIES = {
    "klavye",
    "mouse",
    "klavye mouse set",
    "laptop çantası",
    "oem sırt çanta",
    "ses hattı",
    "mobil hat",
    "araba",
    "kredi kartı"
}


def clean(value):
    return str(value or "").strip()


def get_initial_status(asset):

    if clean(asset["category"]).casefold() in EXCLUDED_CATEGORIES:
        return "EXCLUDED"

    if not clean(asset["serial_number"]):
        return "NO_SERIAL"

    if not clean(asset["manufacturer"]):
        return "NO_MANUFACTURER"

    return "NOT_CHECKED"


def synchronize(password):

    print("=" * 60)
    print("WARRANTY TRACKER - ENVANTER SENKRONIZASYONU")
    print("=" * 60)

    print("MySQL verileri okunuyor...")

    assets = get_assets(password)

    if not assets:
        raise RuntimeError(
            "MySQL bos sonuc dondu. Senkronizasyon iptal edildi."
        )

    connection = get_connection()

    stats = {
        "new": 0,
        "updated": 0,
        "unchanged": 0,
        "deactivated": 0,
        "reactivated": 0,
        "reset": 0
    }

    now = datetime.now().isoformat(timespec="seconds")

    try:

        connection.execute("BEGIN IMMEDIATE")

        existing = {
            row["asset_id"]: dict(row)
            for row in connection.execute("SELECT * FROM assets")
        }

        source_ids = set()

        for asset in assets:

            asset_id = asset["asset_id"]
            source_ids.add(asset_id)

            values = {
                "asset_tag": clean(asset["asset_tag"]),
                "asset_name": clean(asset["asset_name"]),
                "manufacturer": clean(asset["manufacturer"]),
                "model": clean(asset["model"]),
                "category": clean(asset["category"]),
                "serial_number": clean(asset["serial_number"])
            }

            initial_status = get_initial_status(asset)

            old = existing.get(asset_id)

            if old is None:

                connection.execute("""
                    INSERT INTO assets (
                        asset_id,
                        asset_tag,
                        asset_name,
                        manufacturer,
                        model,
                        category,
                        serial_number,
                        is_active,
                        imported_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """, (
                    asset_id,
                    values["asset_tag"],
                    values["asset_name"],
                    values["manufacturer"],
                    values["model"],
                    values["category"],
                    values["serial_number"],
                    now
                ))

                stats["new"] += 1

            else:

                changed_fields = [
                    key for key, value in values.items()
                    if clean(old[key]) != value
                ]

                if changed_fields or not old["is_active"]:

                    connection.execute("""
                        UPDATE assets
                        SET asset_tag = ?,
                            asset_name = ?,
                            manufacturer = ?,
                            model = ?,
                            category = ?,
                            serial_number = ?,
                            is_active = 1,
                            imported_at = ?
                        WHERE asset_id = ?
                    """, (
                        values["asset_tag"],
                        values["asset_name"],
                        values["manufacturer"],
                        values["model"],
                        values["category"],
                        values["serial_number"],
                        now,
                        asset_id
                    ))

                    if not old["is_active"]:
                        stats["reactivated"] += 1

                    stats["updated"] += 1

                else:
                    stats["unchanged"] += 1

                reset_fields = {
                    "serial_number",
                    "manufacturer",
                    "model",
                    "category"
                }

                invalidated = asset.get(
                    "warranty_invalidated_at"
                )

                invalidated_text = (
                    invalidated.isoformat(
                        sep=" ",
                        timespec="seconds"
                    )
                    if invalidated else None
                )

                previous_invalidation = old.get(
                    "warranty_invalidation_seen"
                )

                new_invalidation = bool(
                    invalidated_text
                    and invalidated_text != previous_invalidation
                )

                warranty = connection.execute("""
                    SELECT last_successful_check
                    FROM warranties
                    WHERE asset_id = ?
                """, (asset_id,)).fetchone()

                successful_check = None

                if warranty and warranty["last_successful_check"]:

                    successful_check = datetime.fromisoformat(
                        warranty["last_successful_check"]
                    )

                stale_warranty = bool(
                    new_invalidation
                    and (
                        successful_check is None
                        or successful_check <= invalidated
                    )
                )

                identity_changed = bool(
                    reset_fields.intersection(changed_fields)
                )

                if new_invalidation:

                    connection.execute("""
                        UPDATE assets
                        SET warranty_invalidation_seen = ?
                        WHERE asset_id = ?
                    """, (
                        invalidated_text,
                        asset_id
                    ))

                if stale_warranty or identity_changed:

                    connection.execute("""
                        UPDATE assets
                        SET warranty_requery_pending = 1
                        WHERE asset_id = ?
                    """, (asset_id,))

                if identity_changed or stale_warranty:

                    connection.execute("""
                        UPDATE warranties
                        SET serial_number = ?,
                            warranty_start = NULL,
                            warranty_end = NULL,
                            warranty_status = ?,
                            warranty_type = NULL,
                            provider = NULL,
                            source_url = NULL,
                            last_checked = NULL,
                            last_successful_check = NULL,
                            next_check = NULL,
                            error_message = NULL
                        WHERE asset_id = ?
                    """, (
                        values["serial_number"],
                        initial_status,
                        asset_id
                    ))

                    stats["reset"] += 1

            connection.execute("""
                INSERT OR IGNORE INTO warranties (
                    asset_id,
                    serial_number,
                    warranty_status
                )
                VALUES (?, ?, ?)
            """, (
                asset_id,
                values["serial_number"],
                initial_status
            ))

        connection.execute("""
            UPDATE assets
            SET warranty_requery_pending = 0
            WHERE warranty_requery_pending = 1
              AND EXISTS (
                  SELECT 1
                  FROM warranties w
                  WHERE w.asset_id = assets.asset_id
                    AND w.warranty_status IN (
                        'ACTIVE',
                        'EXPIRED',
                        'EXPIRING'
                    )
                    AND w.last_successful_check IS NOT NULL
              )
        """)

        for asset_id, old in existing.items():

            if asset_id not in source_ids and old["is_active"]:

                connection.execute("""
                    UPDATE assets
                    SET is_active = 0
                    WHERE asset_id = ?
                """, (asset_id,))

                stats["deactivated"] += 1

        connection.execute("""
            INSERT INTO settings (
                setting_key,
                setting_value
            )
            VALUES ('last_sync', ?)
            ON CONFLICT(setting_key)
            DO UPDATE SET setting_value = excluded.setting_value
        """, (now,))

        connection.commit()

        print("")
        print("SENKRONIZASYON BASARILI")
        print("=" * 60)
        print(f"MYSQL TOPLAM CIHAZ     : {len(assets)}")
        print(f"YENI EKLENEN          : {stats['new']}")
        print(f"GUNCELLENEN           : {stats['updated']}")
        print(f"DEGISIKLIK OLMAYAN    : {stats['unchanged']}")
        print(f"PASIFE ALINAN         : {stats['deactivated']}")
        print(f"YENIDEN AKTIF EDILEN  : {stats['reactivated']}")
        print(f"GARANTI SIFIRLANAN    : {stats['reset']}")
        print("=" * 60)

        print("\nGARANTI SORGULAMA DURUMLARI")

        rows = connection.execute("""
            SELECT
                w.warranty_status,
                COUNT(*) AS total
            FROM warranties w
            INNER JOIN assets a
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
            GROUP BY w.warranty_status
            ORDER BY total DESC
        """).fetchall()

        for row in rows:
            print(
                f"{row['warranty_status']:20} : {row['total']}"
            )

        print("=" * 60)
        print("MySQL uzerinde degisiklik yapilmadi.")
        print("Veriler yalnizca SQLite dosyasina yazildi.")

    except Exception:

        connection.rollback()
        raise

    finally:

        connection.close()


if __name__ == "__main__":

    password = getpass("MySQL warranty_reader parolasi: ")

    try:
        synchronize(password)

    except Exception as error:
        print(f"HATA: {error}")
        raise SystemExit(1)

