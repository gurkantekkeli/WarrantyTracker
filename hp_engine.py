import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from weekly_assets import weekly_target_sql

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / "browsers")

from playwright.sync_api import sync_playwright
from hp_save_result import parse_hp_result, save_result

DB_PATH = ROOT / "data" / "warranty.db"
URL = "https://support.hp.com/tr-tr/check-warranty"


def get_pending_device():

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:

        return connection.execute(weekly_target_sql("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.model,
                a.serial_number
            FROM assets a
            INNER JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.manufacturer = 'HP'
              AND a.category IN ('Masaüstü', 'Monitör', 'Notebook')
              AND a.is_active = 1
              AND w.warranty_status = 'NOT_CHECKED'
              AND TRIM(a.serial_number) <> ''
              AND (
                  w.next_check IS NULL
                  OR w.next_check <= ?
              )
            ORDER BY a.asset_id
            LIMIT 1
        """), (
            datetime.now().isoformat(timespec="seconds"),
        )).fetchone()

    finally:
        connection.close()


def save_status(asset, status, message):

    now = datetime.now()

    retry_days = 30 if status == "UNDETERMINED" else 1

    next_check = now + timedelta(days=retry_days)

    connection = sqlite3.connect(DB_PATH, timeout=30)

    try:

        cursor = connection.execute("""
            UPDATE warranties
            SET warranty_status = CASE
                    WHEN last_successful_check IS NULL
                    THEN ?
                    ELSE warranty_status
                END,
                provider = 'HP',
                source_url = ?,
                last_checked = ?,
                next_check = ?,
                error_message = ?
            WHERE asset_id = ?
              AND serial_number = ?
              AND EXISTS (
                  SELECT 1 FROM assets a
                  WHERE a.asset_id = warranties.asset_id
                    AND a.is_active = 1
                    AND a.manufacturer = 'HP'
                    AND a.serial_number = ?
              )
        """, (
            status,
            URL,
            now.isoformat(timespec="seconds"),
            next_check.isoformat(timespec="seconds"),
            message,
            asset["asset_id"],
            asset["serial_number"],
            asset["serial_number"]
        ))

        if cursor.rowcount != 1:
            raise RuntimeError("Cihaz kaydi degismis.")

        connection.execute("""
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
            "HP",
            asset["serial_number"],
            status,
            message
        ))

        connection.commit()

    except Exception:

        connection.rollback()
        raise

    finally:

        connection.close()

    print("=" * 60)
    print("ASSET TAG :", asset["asset_tag"])
    print("DURUM     :", status)
    print("ACIKLAMA  :", message)
    print("=" * 60)


def save_debug(page, asset):

    try:

        filename = f"hp_debug_{asset['asset_id']}"

        text = page.locator("body").inner_text(
            timeout=5000
        )

        (LOG_DIR / f"{filename}.txt").write_text(
            text,
            encoding="utf-8"
        )

        page.screenshot(
            path=str(LOG_DIR / f"{filename}.png"),
            full_page=True,
            timeout=10000
        )

    except Exception:

        pass


def query_device(asset):

    with sync_playwright() as p:

        browser = p.chromium.launch(headless=True)

        page = browser.new_page(
            locale="tr-TR",
            viewport={
                "width": 1440,
                "height": 1000
            }
        )

        try:

            print("[1/5] HP sitesi aciliyor...", flush=True)

            response = page.goto(
                URL,
                wait_until="domcontentloaded",
                timeout=60000
            )

            if response and response.status >= 400:
                raise RuntimeError(
                    f"HTTP ERISIM HATASI: {response.status}"
                )

            print("[2/5] Seri numarasi giriliyor...", flush=True)

            serial_input = page.locator("#inputtextpfinder")

            serial_input.wait_for(
                state="visible",
                timeout=30000
            )

            serial_input.fill(asset["serial_number"])

            print("[3/5] Sorgulama gonderiliyor...", flush=True)

            page.get_by_role(
                "button",
                name="Gönder",
                exact=True
            ).click(timeout=15000)

            print("[4/5] Garanti sonucu kontrol ediliyor...", flush=True)

            deadline = time.monotonic() + 60

            while time.monotonic() < deadline:

                text = page.locator("body").inner_text(
                    timeout=5000
                )

                lower = text.casefold()

                if (
                    "access denied" in lower
                    or "captcha" in lower
                    or "verify you are human" in lower
                    or "too many requests" in lower
                ):

                    raise RuntimeError(
                        "Erisim engeli veya guvenlik kontrolu."
                    )

                product_not_found = (
                    "e\u015fle\u015ftiremedik",
                    "unable to match your product",
                    "could not match your product",
                    "couldn't match your product"
                )

                if any(
                    marker in lower
                    for marker in product_not_found
                ):

                    save_debug(page, asset)

                    save_status(
                        asset,
                        "UNDETERMINED",
                        "HP urunu eslestiremedi. "
                        "Seri numarasi, urun numarasi "
                        "ve satin alma ulkesi kontrol edilmeli."
                    )

                    print(
                        "HP URUN ESLESTIRILEMEDI",
                        flush=True
                    )

                    return

                if (
                    "sadece seri numarasıyla tanımlanamaz" in lower
                    or "bir ürün numarası girin" in lower
                ):

                    save_status(
                        asset,
                        "UNDETERMINED",
                        "HP urun numarasi istiyor. "
                        "Seri numarasi kontrol edilmeli."
                    )

                    return

                if (
                    "geçersiz seri numarası" in lower
                    or "seri numarası bulunamadı" in lower
                ):

                    save_status(
                        asset,
                        "UNDETERMINED",
                        "Seri numarasi HP tarafindan taninamadi."
                    )

                    return

                if (
                    "Bitiş tarihi" in text
                    and "Kapsam türü" in text
                ):

                    print(
                        "[5/5] Garanti bilgileri okunuyor...",
                        flush=True
                    )

                    result = parse_hp_result(text)

                    if result["serial"].strip().upper() != \
                            asset["serial_number"].strip().upper():

                        save_status(
                            asset,
                            "UNDETERMINED",
                            "Seri numarasi eslesmedi."
                        )

                        return

                    if os.environ.get("WARRANTY_WEEKLY_MODE") == "1":

                        with sqlite3.connect(DB_PATH) as check:

                            matches = check.execute("""
                                SELECT asset_id
                                FROM assets
                                WHERE is_active = 1
                                  AND UPPER(TRIM(serial_number)) = ?
                            """, (
                                asset["serial_number"].strip().upper(),
                            )).fetchall()

                        if len(matches) != 1 or matches[0][0] != asset["asset_id"]:

                            raise RuntimeError(
                                "HP seri numarasi benzersiz degil."
                            )

                    save_result(result)

                    return

                page.wait_for_timeout(1000)

            raise TimeoutError(
                "Garanti sonucu 60 saniye icinde alinamadi."
            )

        except Exception:

            save_debug(page, asset)
            raise

        finally:

            browser.close()


if __name__ == "__main__":

    asset = get_pending_device()

    if asset is None:

        print("Bekleyen uygun HP cihazi bulunamadi.")
        raise SystemExit(0)

    print("=" * 60)
    print("WARRANTY TRACKER - HP MOTORU")
    print("=" * 60)

    print("ASSET TAG:", asset["asset_tag"])
    print("MODEL:", asset["model"])

    try:

        query_device(asset)

        print("CIHAZ ISLEMI TAMAMLANDI")

    except Exception as error:

        save_status(
            asset,
            "QUERY_ERROR",
            str(error)
        )

        print("SORGU BASARISIZ:", error)
        print("Mevcut garanti bilgileri korundu.")

        raise SystemExit(1)

