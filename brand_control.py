import sqlite3
import re

from pathlib import Path
from datetime import datetime, timedelta, timezone

ROOT = Path(r"C:\WarrantyTracker")

DB = ROOT / "data" / "brand_control.db"

BRANDS = ("hp", "lenovo", "dell", "zebra")


def now_utc():

    return datetime.now(timezone.utc)


def normalize_brand(brand):

    brand = str(brand).strip().casefold()

    if brand not in BRANDS:

        raise ValueError("Gecersiz marka.")

    return brand


def connect():

    DB.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    conn = sqlite3.connect(
        str(DB),
        timeout=30
    )

    conn.row_factory = sqlite3.Row

    conn.execute("""
        CREATE TABLE IF NOT EXISTS brand_status (
            brand TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            reason TEXT,
            paused_at TEXT,
            resume_at TEXT
        )
    """)

    conn.commit()

    return conn


def pause_brand(brand, reason, minutes=None):

    brand = normalize_brand(brand)

    current = now_utc()

    resume = None

    if minutes is not None:

        if minutes <= 0:

            raise ValueError(
                "Bekleme suresi gecersiz."
            )

        resume = (
            current + timedelta(minutes=minutes)
        ).isoformat()

    conn = connect()

    try:

        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT status, resume_at
            FROM brand_status
            WHERE brand = ?
        """, (brand,)).fetchone()

        if existing and existing["status"] == "PAUSED":

            previous = existing["resume_at"]

            # Kalici erisim engelini gecici
            # beklemeye donusturme.

            if previous is None:

                conn.rollback()
                return

            # Mevcut bekleme suresini kisaltma.

            if resume is not None:

                if datetime.fromisoformat(previous) > datetime.fromisoformat(resume):

                    resume = previous

        conn.execute("""
            INSERT INTO brand_status (
                brand,
                status,
                reason,
                paused_at,
                resume_at
            )
            VALUES (?, 'PAUSED', ?, ?, ?)

            ON CONFLICT(brand) DO UPDATE SET
                status = 'PAUSED',
                reason = excluded.reason,
                paused_at = excluded.paused_at,
                resume_at = excluded.resume_at
        """, (
            brand,
            str(reason),
            current.isoformat(),
            resume
        ))

        conn.commit()

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


def get_brand_status(brand):

    brand = normalize_brand(brand)

    conn = connect()

    try:

        row = conn.execute("""
            SELECT *
            FROM brand_status
            WHERE brand = ?
        """, (brand,)).fetchone()

        if row is None:

            return {
                "brand": brand,
                "status": "ACTIVE",
                "reason": None,
                "resume_at": None
            }

        result = dict(row)

        if (
            result["status"] == "PAUSED"
            and result["resume_at"]
        ):

            resume = datetime.fromisoformat(
                result["resume_at"]
            )

            if now_utc() >= resume:

                result["status"] = "ACTIVE"

        return result

    finally:

        conn.close()


def get_paused_brands():

    paused = {}

    for brand in BRANDS:

        information = get_brand_status(brand)

        if information["status"] == "PAUSED":

            paused[brand] = information

    return paused


def classify_error(message):

    text = str(message).casefold()

    access_markers = (
        "access denied",
        "403 forbidden",
        "captcha",
        "verify you are human",
        "erisim engeli",
        "eri\u015fim engeli",
        "guvenlik kontrolu",
        "g\u00fcvenlik kontrol\u00fc"
    )

    if (
        any(marker in text for marker in access_markers)
        or re.search(r"\b(?:401|403)\b", text)
    ):

        return {
            "type": "ACCESS_BLOCK",
            "minutes": None
        }

    if (
        "too many requests" in text
        or "sorgulama limiti" in text
        or re.search(r"\b429\b", text)
    ):

        # Retry-After bilgisi dogrulanana
        # kadar otomatik tekrar yapilmaz.

        return {
            "type": "RATE_LIMIT",
            "minutes": None
        }

    if (
        "service unavailable" in text
        or re.search(r"\b503\b", text)
    ):

        return {
            "type": "SERVICE_UNAVAILABLE",
            "minutes": 1440
        }

    if any(marker in text for marker in (
        "timeout",
        "timed out",
        "zaman asimi",
        "zaman a\u015f\u0131m\u0131"
    )):

        return {
            "type": "TIMEOUT",
            "minutes": 60
        }

    return {
        "type": "DEVICE_ERROR",
        "minutes": 0
    }


def handle_error(brand, message):

    result = classify_error(message)

    if result["type"] != "DEVICE_ERROR":

        pause_brand(
            brand,
            message,
            result["minutes"]
        )

    return result




def record_access_approval(brand, reference, reason):

    import getpass
    import socket

    brand = normalize_brand(brand)
    reference = str(reference).strip()
    reason = str(reason).strip()

    if len(reference) < 3:
        raise ValueError("Onay referansi girilmelidir.")

    if len(reason) < 10:
        raise ValueError("Onay aciklamasi girilmelidir.")

    conn = connect()

    try:

        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS brand_access_approvals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                approval_reference TEXT NOT NULL,
                reason TEXT NOT NULL,
                recorded_by TEXT NOT NULL,
                computer_name TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_VERIFICATION'
            )
        """)

        cursor = conn.execute("""
            INSERT INTO brand_access_approvals (
                brand,
                approval_reference,
                reason,
                recorded_by,
                computer_name,
                recorded_at,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'PENDING_VERIFICATION')
        """, (
            brand,
            reference,
            reason,
            getpass.getuser(),
            socket.gethostname(),
            now_utc().isoformat()
        ))

        approval_id = cursor.lastrowid

        conn.commit()

        return approval_id

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


def get_access_approvals(brand):

    brand = normalize_brand(brand)

    conn = connect()

    try:

        exists = conn.execute("""
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
              AND name = 'brand_access_approvals'
        """).fetchone()

        if not exists:
            return []

        rows = conn.execute("""
            SELECT *
            FROM brand_access_approvals
            WHERE brand = ?
            ORDER BY id DESC
        """, (brand,)).fetchall()

        return [dict(row) for row in rows]

    finally:

        conn.close()





def resume_brand_manually(brand):

    from query_lock import QueryLock

    brand = normalize_brand(brand)

    lock = QueryLock()

    if not lock.acquire():
        raise RuntimeError(
            "Baska bir sorgulama islemi devam ediyor."
        )

    try:

        conn = connect()

        try:

            conn.execute("BEGIN IMMEDIATE")

            row = conn.execute("""
                SELECT *
                FROM brand_status
                WHERE brand = ?
            """, (brand,)).fetchone()

            if row is None:
                conn.commit()
                return True

            if row["status"] == "ACTIVE":
                conn.commit()
                return True

            if row["resume_at"]:

                resume = datetime.fromisoformat(
                    row["resume_at"]
                )

                if now_utc() < resume:

                    raise RuntimeError(
                        "Gecici bekleme suresi devam ediyor."
                    )

            conn.execute("""
                CREATE TABLE IF NOT EXISTS brand_resume_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brand TEXT NOT NULL,
                    previous_reason TEXT,
                    resumed_at TEXT NOT NULL
                )
            """)

            conn.execute("""
                INSERT INTO brand_resume_history (
                    brand,
                    previous_reason,
                    resumed_at
                )
                VALUES (?, ?, ?)
            """, (
                brand,
                row["reason"],
                now_utc().isoformat()
            ))

            conn.execute("""
                UPDATE brand_status
                SET status = 'ACTIVE',
                    reason = NULL,
                    paused_at = NULL,
                    resume_at = NULL
                WHERE brand = ?
            """, (brand,))

            conn.commit()

            return True

        except Exception:

            conn.rollback()
            raise

        finally:

            conn.close()

    finally:

        lock.release()


if __name__ == "__main__":

    for brand in BRANDS:

        info = get_brand_status(brand)

        print(
            brand.upper(),
            "|",
            info["status"],
            "|",
            info.get("reason") or "-",
            "|",
            info.get("resume_at") or "-"
        )

