CREATE TABLE assets (
            asset_id INTEGER PRIMARY KEY,
            asset_tag TEXT,
            asset_name TEXT,
            manufacturer TEXT,
            model TEXT,
            category TEXT,
            serial_number TEXT,
            is_active INTEGER DEFAULT 1,
            imported_at TEXT DEFAULT CURRENT_TIMESTAMP
        , warranty_invalidation_seen TEXT, warranty_requery_pending
            INTEGER NOT NULL DEFAULT 0);

CREATE TABLE email_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_period TEXT,
            recipient TEXT,
            subject TEXT,
            status TEXT,
            attachment TEXT,
            error_message TEXT,
            sent_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

CREATE TABLE query_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            manufacturer TEXT,
            serial_number TEXT,
            query_status TEXT,
            message TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

CREATE TABLE settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT
        );

CREATE TABLE warranties (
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

CREATE INDEX idx_assets_brand
        ON assets(manufacturer);

CREATE INDEX idx_assets_category
        ON assets(category);

CREATE INDEX idx_assets_serial
        ON assets(serial_number);

CREATE INDEX idx_warranty_end
        ON warranties(warranty_end);

CREATE INDEX idx_warranty_status
        ON warranties(warranty_status);
