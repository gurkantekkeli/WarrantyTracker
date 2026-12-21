import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "warranty.db"

connection = sqlite3.connect(DB_PATH)

try:

    rows = connection.execute("""
        SELECT
            a.manufacturer,
            COUNT(*) AS total,
            SUM(CASE WHEN w.warranty_status = 'NOT_CHECKED' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status = 'ACTIVE' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status = 'EXPIRED' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status = 'UNDETERMINED' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status = 'REVIEW_REQUIRED' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status = 'QUERY_ERROR' THEN 1 ELSE 0 END),
            SUM(CASE WHEN w.warranty_status NOT IN (
                'NOT_CHECKED', 'ACTIVE', 'EXPIRED',
                'UNDETERMINED', 'REVIEW_REQUIRED', 'QUERY_ERROR'
            ) THEN 1 ELSE 0 END)
        FROM assets a
        INNER JOIN warranties w
            ON a.asset_id = w.asset_id
        WHERE a.is_active = 1
        AND w.warranty_status NOT IN (
            'EXCLUDED',
            'NO_SERIAL',
            'NO_MANUFACTURER'
        )
        GROUP BY a.manufacturer
        ORDER BY total DESC
    """).fetchall()

    print("=" * 110)
    print("WARRANTY TRACKER - GARANTI SORGULAMA KUYRUGU")
    print("=" * 110)

    headers = [
        "TOPLAM",
        "BEKLEYEN",
        "AKTIF",
        "BITMIS",
        "BELIRSIZ",
        "KONTROL",
        "HATA",
        "DIGER"
    ]

    print(f"{'MARKA':18}" + "".join(f"{h:>11}" for h in headers))
    print("-" * 110)

    for row in rows:
        print(f"{row[0]:18}" + "".join(f"{v:11}" for v in row[1:]))

    print("-" * 110)

    totals = [sum(row[i] for row in rows) for i in range(1, 9)]

    print(f"{'GENEL TOPLAM':18}" + "".join(f"{v:11}" for v in totals))

    print("=" * 110)
    print("MySQL uzerinde degisiklik yapilmadi.")

finally:
    connection.close()

