import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "warranty.db"

with sqlite3.connect(DB_PATH) as connection:

    cursor = connection.execute("""
        UPDATE warranties
        SET warranty_status = 'UNDETERMINED',
            error_message = 'Garanti baslangic ve bitis tarihleri tutarsiz.'
        WHERE warranty_start IS NOT NULL
          AND warranty_end IS NOT NULL
          AND warranty_end < warranty_start
    """)

    print("Tarih hatasi duzeltilen:", cursor.rowcount)

    cursor = connection.execute("""
        UPDATE warranties
        SET warranty_status = 'REVIEW_REQUIRED',
            error_message = 'Garanti baslangic ve bitis tarihi ayni gun.'
        WHERE warranty_start IS NOT NULL
          AND warranty_end IS NOT NULL
          AND warranty_end = warranty_start
    """)

    print("Kontrole alinan:", cursor.rowcount)

print("MySQL uzerinde degisiklik yapilmadi.")
