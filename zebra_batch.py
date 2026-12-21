import os
import re
import sys
import time
import sqlite3
import argparse

from pathlib import Path
from datetime import date
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

from zebra_engine import normalize, parse_date
from zebra_save_result import save_warranty
from query_lock import QueryLock
from brand_control import get_brand_status, pause_brand


ROOT = Path(r"C:\WarrantyTracker")
DB = ROOT / "data" / "warranty.db"

URL = "https://support.zebra.com/tr/warrantycheck"

os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
    ROOT / "browsers"
)

CATEGORIES = (
    "Barkod Yaz\u0131c\u0131",
    "El Terminali",
    "Barkod Okuyucu"
)

QUERY_INTERVAL = 2
def get_devices(limit):

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    try:

        rows = conn.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.model,
                a.serial_number
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
              AND LOWER(TRIM(a.manufacturer)) = 'zebra'
              AND a.category IN (?, ?, ?)
              AND w.warranty_status = 'NOT_CHECKED'
              AND w.last_successful_check IS NULL
              AND TRIM(COALESCE(a.serial_number, '')) <> ''
              AND (
                  w.next_check IS NULL
                  OR datetime(w.next_check) <= datetime('now')
              )
            ORDER BY a.asset_id
        """, CATEGORIES).fetchall()

        devices = [dict(row) for row in rows]

        return devices[:limit] if limit > 0 else devices

    finally:

        conn.close()


def check_security(page, blocked):

    if blocked:

        raise PermissionError(
            f"Zebra HTTP erisim hatasi: {blocked[-1]}"
        )

    text = normalize(
        page.locator("body").inner_text(timeout=10000)
    )

    markers = (
        "access denied",
        "403 forbidden",
        "too many requests",
        "verify you are human",
        "verify that you are human",
        "security verification",
        "request blocked"
    )

    if any(marker in text for marker in markers):

        raise PermissionError(
            "Zebra erisim engeli veya guvenlik kontrolu."
        )

    if page.locator(
        "iframe[src*='captcha']:visible"
    ).count():

        raise PermissionError(
            "Zebra CAPTCHA dogrulamasi istiyor."
        )

    if (
        "garanti ayrintilari alinirken hata olustu"
        in text
    ):

        raise RuntimeError(
            "Zebra garanti servisi hata verdi."
        )

    return text


def prepare_page(page, blocked):

    response = page.goto(
        URL,
        wait_until="domcontentloaded",
        timeout=60000
    )

    if response is None:

        raise RuntimeError("Zebra sayfasi acilamadi.")

    print("HTTP STATUS:", response.status, flush=True)

    if response.status in (401, 403, 429):

        raise PermissionError(
            f"Zebra HTTP erisim hatasi: {response.status}"
        )

    if response.status >= 400:

        raise RuntimeError(
            f"Zebra HTTP servis hatasi: {response.status}"
        )

    cookie = page.locator(
        "#onetrust-reject-all-handler"
    )

    try:

        cookie.wait_for(
            state="visible",
            timeout=8000
        )

        cookie.click(timeout=10000)

        page.locator(
            ".onetrust-pc-dark-filter"
        ).first.wait_for(
            state="hidden",
            timeout=10000
        )

        print("CEREZ BILDIRIMI REDDEDILDI")

    except Exception:

        if page.locator(
            ".onetrust-pc-dark-filter:visible"
        ).count():

            raise RuntimeError(
                "Cerez bildirimi kapatilamadi."
            )

    check_security(page, blocked)


def read_result(page, serial, blocked):

    deadline = time.monotonic() + 45

    while time.monotonic() < deadline:

        page.wait_for_timeout(1000)

        check_security(page, blocked)

        heading = page.get_by_text(
            re.compile(
                r"garanti bilgileri:\s*"
                + re.escape(serial)
                + r"\s*$",
                re.IGNORECASE
            )
        )

        if not heading.count():
            continue

        tables = page.locator("table:visible")

        records = set()

        for table in tables.all():

            headers = normalize(
                table.locator("thead").inner_text()
            ) if table.locator("thead").count() else ""

            headers = re.sub(
                r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]",
                "",
                headers
            )

            headers = " ".join(headers.split())

            print("ZEBRA TABLO BASLIGI:", repr(headers), flush=True)

            if not (
                "garanti baslangic tarihi" in headers
                and "garanti bitis tarihi" in headers
            ):
                continue

            rows = table.locator("tbody tr")

            for row in rows.all():

                cells = [
                    value.strip()
                    for value in row.locator(
                        "td"
                    ).all_text_contents()
                ]

                print("ZEBRA TABLO VERISI:", repr(cells), flush=True)

                if len(cells) != 3:
                    continue

                product, start_text, end_text = cells

                if not product or not start_text or not end_text:
                    continue

                start = parse_date(start_text)
                end = parse_date(end_text)

                if end < start:

                    raise ValueError(
                        "Gecersiz garanti tarih araligi."
                    )

                records.add((product, start, end))

        if not records:
            continue

        if len(records) != 1:

            raise ValueError(
                "Birden fazla garanti kaydi mevcut. "
                "Manuel inceleme gerekli."
            )

        product, start, end = next(iter(records))

        today = date.today()

        if end < today:

            status = "EXPIRED"

        elif start == end or start <= today <= end:

            status = "ACTIVE"

        else:

            raise ValueError(
                "Garanti tarihleri inceleme gerektiriyor."
            )

        parsed = urlparse(page.url)

        if (
            parsed.scheme != "https"
            or parsed.hostname != "support.zebra.com"
            or parsed.path.rstrip("/") != "/tr/warrantycheck"
        ):

            raise RuntimeError(
                "Zebra kaynak adresi dogrulanamadi."
            )

        check_security(page, blocked)

        return {
            "manufacturer": "Zebra",
            "serial_number": serial,
            "product_code": product,
            "warranty_start": start.isoformat(),
            "warranty_end": end.isoformat(),
            "warranty_status": status,
            "warranty_type": "Manufacturer Warranty",
            "remaining_days": max(0, (end - today).days),
            "provider": "Zebra Official Website",
            "source_url": page.url
        }

    raise TimeoutError(
        "Zebra garanti sonucu zaman asimi."
    )


def query_device(page, device, blocked):

    serial = device["serial_number"].strip().upper()

    print("=" * 65)
    print("DEMIRBAS:", device["asset_tag"])
    print("MODEL   :", device["model"])
    print("SERI NO :", serial)
    print("=" * 65, flush=True)

    prepare_page(page, blocked)

    print("ZEBRA SAYFASININ HAZIRLANMASI BEKLENIYOR...", flush=True)

    page.wait_for_timeout(3000)

    check_security(page, blocked)

    field = page.locator(
        "input:visible:not([type='hidden']):not([type='checkbox'])"
    )

    field.first.wait_for(timeout=30000)

    if field.count() != 1:

        raise RuntimeError(
            "Seri numarasi alani kesin belirlenemedi."
        )

    field.first.fill(serial)

    print("SERI NUMARASI GIRILDI:", serial, flush=True)
    print("SORGULAMA ONCESI 2 SANIYE BEKLENIYOR...", flush=True)


    if field.first.input_value().strip().upper() != serial:
        raise RuntimeError("Girilen seri numarasi dogrulanamadi.")

    check_security(page, blocked)

    page.get_by_role(
        "button",
        name=re.compile(
            r"^(Aramak|Ara|Search)$",
            re.IGNORECASE
        )
    ).click(timeout=15000)

    print("ZEBRA SORGULAMA BASLATILDI", flush=True)

    return read_result(
        page,
        serial,
        blocked
    )


def run_batch(limit):

    info = get_brand_status("Zebra")

    if info["status"] != "ACTIVE":

        raise RuntimeError(
            "Zebra markasi durdurulmus."
        )

    devices = get_devices(limit)

    print("ZEBRA SORGULANACAK CIHAZ:", len(devices))

    if not devices:
        return 0

    successful = 0
    failed = 0
    blocked = []

    with sync_playwright() as p:

        context = p.chromium.launch_persistent_context(
            user_data_dir=r"C:\WarrantyTracker\chrome_profile",
            executable_path=r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            headless=False,
            viewport={
                "width": 1600,
                "height": 1000
            }
        )

        try:

            page = context.pages[0] if context.pages else context.new_page()

            def check_response(response):
                parsed = urlparse(response.url)
                host = parsed.hostname

                if response.status >= 400:
                    print(
                        "HTTP HATA:",
                        response.status,
                        host,
                        flush=True
                    )

                is_zebra_apex = (
                    host == "support.zebra.com"
                    and parsed.path.rstrip("/")
                    == "/tr/webruntime/api/apex/execute"
                )

                if response.status == 400 and is_zebra_apex:
                    try:
                        body = response.text()
                    except Exception:
                        body = ""

                    lowered_body = body.lower()

                    if (
                        "security verification failed" in lowered_body
                        or "security score too low" in lowered_body
                    ):
                        reason = (
                            "HTTP 400: Zebra security verification failed "
                            "(security score too low)"
                        )
                        if reason not in blocked:
                            blocked.append(reason)
                        print("ZEBRA GUVENLIK DOGRULAMASI REDDETTI.", flush=True)

                if (
                    response.status in (401, 403, 429)
                    and host
                    and (
                        host == "zebra.com"
                        or host.endswith(".zebra.com")
                    )
                    and response.status not in blocked
                ):
                    blocked.append(response.status)
            def debug_response(response):

                from urllib.parse import urlparse

                parsed = urlparse(response.url)

                if (
                    parsed.hostname == "support.zebra.com"
                    and response.status >= 400
                ):

                    print("=" * 65)
                    print("ZEBRA HTTP HATA DETAYI")
                    print("STATUS:", response.status)
                    print("METHOD:", response.request.method)
                    print("PATH:", parsed.path)

                    try:

                        import json

                        data = response.json()

                        if isinstance(data, dict):
                            print(
                                "JSON ALANLARI:",
                                list(data.keys()),
                                flush=True
                            )

                            for key in ("errors", "error", "message"):
                                if key in data:
                                    print(
                                        "HATA ALANI:",
                                        key,
                                        "VERI TIPI:",
                                        type(data[key]).__name__,
                                        flush=True
                                    )


                        if isinstance(data, dict):

                            safe = {
                                key: value
                                for key, value in data.items()
                                if key.lower() in (
                                    "message",
                                    "error",
                                    "errorcode",
                                    "status",
                                    "statuscode"
                                )
                                and isinstance(value, (str, int))
                            }

                            print("HATA ACIKLAMASI:", json.dumps(
                                safe,
                                ensure_ascii=False
                            )[:2000])

                        elif isinstance(data, list):

                            for item in data:

                                if isinstance(item, dict):

                                    print(
                                        "HATA KODU:",
                                        item.get("errorCode", "")
                                    )

                                    print(
                                        "HATA ACIKLAMASI:",
                                        str(item.get("message", ""))[:1000]
                                    )

                    except Exception as error:

                        print("HATA DETAYI OKUNAMADI:", error)


                    print(
                        "CONTENT TYPE:",
                        response.headers.get("content-type")
                    )

                    print(
                        "RETRY AFTER:",
                        response.headers.get("retry-after")
                    )

                    print("=" * 65, flush=True)

            page.on("response", check_response)
            page.on("response", debug_response)

            for index, device in enumerate(devices):

                if get_brand_status("Zebra")["status"] != "ACTIVE":

                    print("ZEBRA MARKASI DURDURULMUS.")
                    break

                if blocked:

                    pause_brand(
                        "Zebra",
                        f"HTTP erisim hatasi: {blocked[-1]}",
                        None
                    )

                    break

                try:

                    result = query_device(
                        page,
                        device,
                        blocked
                    )

                    print("URUN     :", result["product_code"])
                    print("BASLANGIC:", result["warranty_start"])
                    print("BITIS    :", result["warranty_end"])
                    print("DURUM    :", result["warranty_status"])

                    save_warranty(result)

                    successful += 1

                except PermissionError as error:

                    failed += 1

                    pause_brand(
                        "Zebra",
                        str(error),
                        None
                    )

                    print(
                        "ZEBRA ERISIM ENGELI. MARKA DURDURULDU.",
                        flush=True
                    )

                    print("HATA:", error)

                    break

                except Exception as error:

                    failed += 1

                    print(
                        "ZEBRA SORGULAMA HATASI:",
                        str(error),
                        flush=True
                    )

                    print(
                        "BELIRSIZ SONUC. TOPLU ISLEM DURDURULDU."
                    )

                    break

                print("=" * 65)
                print("ISLENEN :", index + 1)
                print("BASARILI:", successful)
                print("HATA    :", failed)
                print("KALAN   :", len(devices) - index - 1)
                print("=" * 65, flush=True)

                if index + 1 < len(devices):

                    print(
                        f"SONRAKI CIHAZ ICIN {QUERY_INTERVAL} "
                        "SANIYE BEKLENIYOR.",
                        flush=True
                    )

                    page.wait_for_timeout(
                        QUERY_INTERVAL * 1000
                    )

        finally:

            if failed or blocked or sys.exc_info()[0] is not None:

                print("=" * 65)
                print("HATA NEDENIYLE CHROME ACIK BIRAKILDI")
                print("EKRANI KONTROL EDEBILIRSINIZ.")
                print("BITIRMEK ICIN CTRL+C YAPIN.")
                print("=" * 65, flush=True)

                try:

                    while context.pages:

                        pages = [
                            current_page
                            for current_page in context.pages
                            if not current_page.is_closed()
                        ]

                        if not pages:
                            break

                        pages[0].wait_for_timeout(1000)

                except KeyboardInterrupt:

                    print("INCELEME TAMAMLANDI.")

                except Exception as wait_error:

                    print("CHROME BEKLEME HATASI:", wait_error)

            try:

                context.close()

            except Exception as close_error:

                print("CHROME KAPATMA HATASI:", close_error)
    print("=" * 65)
    print("ZEBRA TOPLU SORGULAMA RAPORU")
    print("=" * 65)
    print("BASARILI:", successful)
    print("HATA    :", failed)
    print("SQLITE KAYITLARI KORUNDU")
    print("=" * 65)

    return 1 if failed or blocked else 0


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit",
        type=int,
        default=3
    )

    args = parser.parse_args()

    try:

        if args.limit < 1:

            raise ValueError(
                "Test cihaz sayisi en az 1 olmali."
            )

        with QueryLock():

            sys.exit(run_batch(args.limit))

    except Exception as error:

        print("HATA:", error, flush=True)

        sys.exit(1)