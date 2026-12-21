import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "warranty.db"


def get_connection():
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():

    connection = get_connection()

    try:

        connection.execute("PRAGMA journal_mode=WAL")

        connection.executescript("""

        CREATE TABLE IF NOT EXISTS assets (
            asset_id INTEGER PRIMARY KEY,
            asset_tag TEXT,
            asset_name TEXT,
            manufacturer TEXT,
            model TEXT,
            category TEXT,
            serial_number TEXT,
            is_active INTEGER DEFAULT 1,
            imported_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS warranties (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL UNIQUE,
            serial_number TEXT,
            warranty_start TEXT,
            warranty_end TEXT,
            warranty_status TEXT DEFAULT 'NOT_CHECKED',
            warranty_type TEXT,
            provider TEXT,
            source_url TEXT,
            last_checked TEXT,
            last_successful_check TEXT,
            next_check TEXT,
            error_message TEXT,
            FOREIGN KEY(asset_id)
                REFERENCES assets(asset_id)
        );

        CREATE TABLE IF NOT EXISTS query_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            manufacturer TEXT,
            serial_number TEXT,
            query_status TEXT,
            message TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT
        );

        CREATE TABLE IF NOT EXISTS email_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_period TEXT,
            recipient TEXT,
            subject TEXT,
            status TEXT,
            attachment TEXT,
            error_message TEXT,
            sent_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_assets_brand
        ON assets(manufacturer);

        CREATE INDEX IF NOT EXISTS idx_assets_serial
        ON assets(serial_number);

        CREATE INDEX IF NOT EXISTS idx_assets_category
        ON assets(category);

        CREATE INDEX IF NOT EXISTS idx_warranty_end
        ON warranties(warranty_end);

        CREATE INDEX IF NOT EXISTS idx_warranty_status
        ON warranties(warranty_status);

        """)

        default_settings = {

            "application_name": "Warranty Tracker",
            "company_name": "WarrantyTracker",

            "automatic_query_enabled": "1",
            "query_interval_days": "30",
            "query_hour": "03:00",

            "email_enabled": "0",
            "email_day": "1",
            "email_hour": "08:00",
            "email_recipients": "",
            "email_excel_attachment": "1",

            "warning_days_1": "30",
            "warning_days_2": "60",
            "warning_days_3": "90"

        }

        connection.executemany(
            """
            INSERT OR IGNORE INTO settings
            (setting_key, setting_value)
            VALUES (?, ?)
            """,
            default_settings.items()
        )

        connection.commit()

        print("=" * 55)
        print("WARRANTY TRACKER - SQLITE DATABASE")
        print("=" * 55)
        print(f"DATABASE : {DB_PATH}")
        print("STATUS   : SUCCESS")
        print("=" * 55)

        tables = connection.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """).fetchall()

        for table in tables:
            print(f"[OK] {table['name']}")

        print("=" * 55)

    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()

