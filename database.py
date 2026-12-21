import mysql.connector
from getpass import getpass

from wt_config import get_mysql_config

DB_CONFIG = get_mysql_config("reader")
DB_CONFIG["connection_timeout"] = 10

def get_connection(password):
    return mysql.connector.connect(
        **DB_CONFIG,
        password=password
    )

def get_assets(password):

    connection = get_connection(password)
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("START TRANSACTION READ ONLY")

        query = """
            SELECT
                a.id AS asset_id,
                a.asset_tag,
                a.name AS asset_name,
                a.serial AS serial_number,
                a.warranty_invalidated_at,
                mo.name AS model,
                m.name AS manufacturer,
                c.name AS category
            FROM assets a
            LEFT JOIN models mo
                ON a.model_id = mo.id
            LEFT JOIN manufacturers m
                ON mo.manufacturer_id = m.id
            LEFT JOIN categories c
                ON mo.category_id = c.id
            WHERE a.deleted_at IS NULL
              AND (
                  TRIM(c.name) IN (
                      'Masaüstü',
                      'Monitör',
                      'Notebook'
                  )
                  OR (
                      LOWER(TRIM(m.name)) = 'zebra'
                      AND TRIM(c.name) IN (
                          'Barkod Yazıcı',
                          'El Terminali',
                          'Barkod Okuyucu'
                      )
                  )
              )
            ORDER BY m.name, a.id
        """

        cursor.execute(query)
        return cursor.fetchall()

    finally:
        connection.rollback()
        cursor.close()
        connection.close()


if __name__ == "__main__":

    password = getpass("MySQL warranty_reader parolasi: ")

    try:
        assets = get_assets(password)

        with_serial = [
            a for a in assets
            if str(a["serial_number"] or "").strip()
        ]

        without_serial = [
            a for a in assets
            if not str(a["serial_number"] or "").strip()
        ]

        print("\n" + "=" * 55)
        print("WARRANTY TRACKER - MYSQL TEST")
        print("=" * 55)

        print("MYSQL BAGLANTISI : BASARILI")
        print("BAGLANTI MODU    : READ ONLY")
        print(f"TOPLAM DEMIRBAS  : {len(assets)}")
        print(f"SERI NO OLAN     : {len(with_serial)}")
        print(f"SERI NO EKSIK    : {len(without_serial)}")

        print("=" * 55)
        print("\nMARKA VE KATEGORI DAGILIMI")
        print("=" * 55)

        groups = {}

        for asset in assets:
            brand = asset["manufacturer"] or "Markasiz"
            category = asset["category"] or "Kategorisiz"
            key = (brand, category)
            groups[key] = groups.get(key, 0) + 1

        for (brand, category), count in sorted(groups.items()):
            print(f"{brand:15} | {category:30} | {count:5}")

        print("\nTEST BASARIYLA TAMAMLANDI")

    except Exception as error:
        print(f"HATA: {error}")
        raise SystemExit(1)
