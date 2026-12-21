import sqlite3
import json
import os
import sys
import subprocess
import time
import re

from pathlib import Path
from datetime import datetime

from brand_control import (
    classify_error,
    handle_error,
    pause_brand,
    get_brand_status,
    get_paused_brands
)


def weekly_brand_control_enabled():

    return True


ROOT = Path(__file__).resolve().parent

DB = ROOT / "data" / "warranty.db"

STATE = ROOT / "data" / "weekly_state.json"

LOG = ROOT / "logs" / "weekly_warranty.log"

PYTHON = ROOT / "venv" / "Scripts" / "python.exe"

ENGINES = {
    "hp": "hp_engine.py",
    "lenovo": "lenovo_engine.py",
    "dell": "dell_engine.py"
}


def log(message):

    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"

    print(line, flush=True)

    LOG.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with LOG.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


def connect():

    conn = sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=30
    )

    conn.row_factory = sqlite3.Row

    return conn


def read_assets():

    conn = connect()

    try:

        rows = conn.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.manufacturer,
                a.model,
                a.category,
                a.serial_number,
                a.warranty_requery_pending,
                w.warranty_status,
                w.next_check
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
            ORDER BY a.asset_id
        """).fetchall()

        return {
            str(row["asset_id"]): dict(row)
            for row in rows
        }

    finally:

        conn.close()


def signature_v2(asset):

    return [
        str(asset.get("manufacturer") or "").strip().casefold(),
        str(asset.get("serial_number") or "").strip().upper(),
        str(asset.get("model") or "").strip().casefold(),
        str(asset.get("category") or "").strip().casefold()
    ]


def signature(asset):

    return signature_v2(asset)


def eligible(asset):

    brand, serial = signature(asset)[:2]

    category = str(
        asset.get("category") or ""
    ).strip().casefold()

    if not serial:
        return False

    if asset["warranty_status"] != "NOT_CHECKED":
        return False

    if category not in (
        "masa\u00fcst\u00fc",
        "monit\u00f6r",
        "notebook"
    ):
        return False

    next_check = asset.get("next_check")

    if next_check:

        try:

            due = datetime.fromisoformat(next_check)

            current = (
                datetime.now(due.tzinfo)
                if due.tzinfo
                else datetime.now()
            )

            if due > current:
                return False

        except (ValueError, TypeError):
            return False

    if brand == "hp":
        return category in ('masaüstü', 'monitör', 'notebook')

    if brand == "lenovo":
        return True

    if brand == "dell":
        return bool(
            re.fullmatch(r"[A-Z0-9]{7}", serial)
        )

    return False


def save_state(state):

    temporary = STATE.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            state,
            indent=4,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    os.replace(temporary, STATE)


def load_state():

    if not STATE.exists():

        raise RuntimeError(
            "Haftalik referans dosyasi bulunamadi."
        )

    return json.loads(
        STATE.read_text(encoding="utf-8")
    )


def initialize():

    if STATE.exists():

        log("Mevcut haftalik referans korundu.")
        return

    assets = read_assets()

    if not assets:

        raise RuntimeError(
            "Envanter bos. Referans olusturulmadi."
        )

    state = {
        "created_at": datetime.now().isoformat(),
        "last_scan": None,
        "assets": {
            asset_id: signature(asset)
            for asset_id, asset in assets.items()
        },
        "pending": {}
    }

    save_state(state)

    log("=" * 60)

    log("HAFTALIK REFERANS OLUSTURULDU")

    log(f"MEVCUT CIHAZ SAYISI: {len(assets)}")

    log("ESKI CIHAZLAR TEKRAR SORGULANMAYACAK")

    log("=" * 60)


def scan():

    state = load_state()

    previous = state["assets"]

    pending = state["pending"]

    current = read_assets()

    if not current:

        raise RuntimeError(
            "Envanter bos. Islem durduruldu."
        )

    new_count = 0
    changed_count = 0

    for asset_id, asset in current.items():

        current_signature = signature(asset)

        is_new = asset_id not in previous

        is_changed = (
            not is_new
            and previous[asset_id] != current_signature
        )

        if is_new:
            new_count += 1

        if is_changed:
            changed_count += 1

        requires_requery = bool(
            asset.get("warranty_requery_pending", 0)
        )

        requires_pending_query = (
            asset.get("warranty_status") == "NOT_CHECKED"
        )

        if (
            is_new
            or is_changed
            or requires_requery
            or requires_pending_query
        ):

            if eligible(asset):

                pending[asset_id] = asset

                log(
                    f"YENI SORGU: "
                    f"{asset['manufacturer']} | "
                    f"{asset['asset_tag']} | "
                    f"{asset['serial_number']}"
                )

    for asset_id in list(pending):

        asset = current.get(asset_id)

        if not asset or not eligible(asset):

            pending.pop(asset_id, None)

        else:

            pending[asset_id] = asset

    state["assets"] = {
        asset_id: signature(asset)
        for asset_id, asset in current.items()
    }

    state["pending"] = pending

    state["last_scan"] = datetime.now().isoformat()

    save_state(state)

    log("=" * 60)

    log("HAFTALIK ENVANTER KONTROLU")

    log(f"TOPLAM CIHAZ: {len(current)}")

    log(f"YENI CIHAZ: {new_count}")

    log(f"DEGISEN CIHAZ: {changed_count}")

    log(f"SORGU KUYRUGU: {len(pending)}")

    if not pending:

        log("SORGULANACAK UYGUN CIHAZ YOK")

    log("=" * 60)

    return pending


def last_sync():

    conn = connect()

    try:

        row = conn.execute("""
            SELECT setting_value
            FROM settings
            WHERE setting_key = 'last_sync'
        """).fetchone()

        return row[0] if row else None

    finally:

        conn.close()


def synchronize():

    previous = last_sync()

    log("SNIPE-IT SENKRONIZASYONU BASLATILDI")

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "auto_sync.ps1")
        ],
        cwd=str(ROOT),
        timeout=600
    )

    if result.returncode != 0:

        raise RuntimeError(
            "Snipe-IT senkronizasyonu basarisiz."
        )

    current = last_sync()

    if not current or current == previous:

        raise RuntimeError(
            "Son senkronizasyon tarihi guncellenmedi."
        )

    log("SNIPE-IT SENKRONIZASYONU TAMAMLANDI")


class BrandPausedError(RuntimeError):
    pass


class DeviceQueryError(RuntimeError):
    pass


ACCESS_BLOCK_MARKERS = (
    "access denied",
    "too many requests",
    "http 401",
    "http 403",
    "http 429",
    "403 forbidden",
    "http erisim hatasi: 401",
    "http erisim hatasi: 403",
    "http erisim hatasi: 429",
    "captcha",
    "verify you are human",
    "erisim engeli",
    "sorgulama limiti",
    "guvenlik kontrolu",
    "eri\u015fim engeli",
    "g\u00fcvenlik kontrol\u00fc"
)


def run_engine(asset_id, asset):

    import tempfile

    brand, serial = signature(asset)[:2]

    engine = ROOT / ENGINES[brand]

    if not engine.exists():

        raise BrandPausedError(
            f"Motor bulunamadi: {engine}"
        )

    if "weekly_target_sql" not in engine.read_text(
        encoding="utf-8-sig"
    ):

        raise BrandPausedError(
            f"{brand} haftalik filtre entegrasyonu eksik."
        )

    env = os.environ.copy()

    env["WARRANTY_WEEKLY_MODE"] = "1"

    env["WARRANTY_TARGET_ASSET_ID"] = str(asset_id)

    env["PYTHONIOENCODING"] = "utf-8"

    env["PYTHONUNBUFFERED"] = "1"

    env["PLAYWRIGHT_BROWSERS_PATH"] = str(
        ROOT / "browsers"
    )

    log(
        f"SORGULANIYOR: {brand.upper()} | "
        f"{asset['asset_tag']} | {serial}"
    )

    result = None
    timed_out = False

    with tempfile.TemporaryFile(mode="w+b") as output:

        try:

            result = subprocess.run(
                [
                    str(PYTHON),
                    "-u",
                    str(engine)
                ],
                cwd=str(ROOT),
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=240
            )

        except subprocess.TimeoutExpired:

            timed_out = True

        output.seek(0)

        output_text = output.read().decode(
            "utf-8",
            errors="replace"
        )

    if output_text:

        print(output_text, flush=True)

        with LOG.open("a", encoding="utf-8") as file:

            file.write(output_text + "\n")

    error_info = classify_error(output_text)

    if error_info["type"] != "DEVICE_ERROR":

        handle_error(
            brand,
            output_text[:4000]
        )

        raise BrandPausedError(
            f"{brand.upper()}: "
            + error_info["type"]
        )

    if timed_out:

        handle_error(
            brand,
            "Motor zaman asimi."
        )

        raise BrandPausedError(
            f"{brand.upper()}: MOTOR ZAMAN ASIMI."
        )

    if result is None:

        raise BrandPausedError(
            f"{brand.upper()}: MOTOR SONUCU ALINAMADI."
        )

    if result.returncode != 0:

        raise DeviceQueryError(
            f"{brand.upper()} | {serial} | "
            f"Motor sonuc kodu: {result.returncode}"
        )

    current = read_assets().get(str(asset_id))

    if not current:

        log("Cihaz artik aktif degil.")

        return False

    if signature(current) != signature(asset):

        log("Cihaz bilgileri degismis.")

        return False

    status = current["warranty_status"]

    log(
        f"SONUC: {serial} | {status}"
    )

    return status in (
        "ACTIVE",
        "EXPIRED",
        "EXPIRING"
    )


def weekly_target_sql(sql, alias="a"):

    if os.environ.get("WARRANTY_WEEKLY_MODE") != "1":

        return sql

    target = os.environ.get(
        "WARRANTY_TARGET_ASSET_ID", ""
    )

    if not target.isdigit() or int(target) <= 0:

        raise RuntimeError(
            "Haftalik hedef cihaz kimligi gecersiz."
        )

    if not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*",
        alias
    ):

        raise RuntimeError(
            "SQL tablo takma adi gecersiz."
        )

    matches = list(
        re.finditer(
            r"\bORDER\s+BY\b",
            sql,
            re.IGNORECASE
        )
    )

    if len(matches) != 1:

        raise RuntimeError(
            "Hedef cihaz filtresi uygulanamadi."
        )

    position = matches[0].start()

    return (
        sql[:position]
        + f" AND {alias}.asset_id = {int(target)} "
        + sql[position:]
    )


def sync_verified_warranties():

    log("MYSQL GARANTI AKTARIMI BASLATILDI")

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "sync_warranty_to_mysql.ps1"),
            "-Apply"
        ],
        cwd=str(ROOT),
        timeout=600
    )

    if result.returncode != 0:

        raise RuntimeError(
            "MySQL garanti aktarimi basarisiz."
        )

    log("MYSQL GARANTI AKTARIMI TAMAMLANDI")


def run_weekly():

    from query_lock import QueryLock

    lock = QueryLock()

    if not lock.acquire():

        log(
            "BASKA BIR GARANTI SORGULAMASI "
            "DEVAM EDIYOR."
        )

        log(
            "HAFTALIK GOREV BASLATILMADI."
        )

        return

    try:

        run_weekly_locked()

        sync_verified_warranties()

        return 0

    finally:

        lock.release()

        log(
            "ORTAK SORGULAMA KILIDI "
            "SERBEST BIRAKILDI."
        )


def run_weekly_locked():

    log("=" * 60)
    log("HAFTALIK GARANTI GOREVI BASLADI")

    synchronize()

    from retry_devices import prepare_retry_devices

    retry_results = prepare_retry_devices(
        ["hp", "lenovo", "dell"]
    )

    for brand, result in retry_results.items():

        log(
            f"{brand.upper()} | "
            f"YENIDEN SORGULANACAK: {result['prepared']} | "
            f"ATLANAN: {result['skipped']}"
        )

    pending = scan()

    if not pending:

        log("Uygun cihaz yok. Uretici sorgusu yapilmadi.")
        return

    success = 0
    errors = 0
    skipped = 0

    session_paused = set()

    for asset_id, asset in list(pending.items()):

        current = read_assets().get(asset_id)

        if not current or not eligible(current):

            continue

        brand = signature(current)[0]

        information = get_brand_status(brand)

        if (
            brand in session_paused
            or information["status"] == "PAUSED"
        ):

            skipped += 1

            log(
                f"MARKA BEKLEMEDE: {brand.upper()} | "
                f"{current['asset_tag']}"
            )

            log(
                "NEDEN: "
                + str(information.get("reason") or "-")
            )

            log(
                "YENIDEN BASLAMA: "
                + str(
                    information.get("resume_at")
                    or "Yonetici kontrolu gerekli"
                )
            )

            continue

        try:

            verified = run_engine(
                asset_id,
                current
            )

            if verified:

                state = load_state()

                state["pending"].pop(
                    asset_id,
                    None
                )

                save_state(state)

                success += 1

                log("GARANTI SONUCU DOGRULANDI.")

            else:

                errors += 1

                log(
                    "Garanti sonucu dogrulanamadi. "
                    "Cihaz kuyrukta birakildi."
                )

        except BrandPausedError as error:

            errors += 1

            session_paused.add(brand)

            information = get_brand_status(brand)

            if information["status"] != "PAUSED":

                pause_brand(
                    brand,
                    str(error),
                    minutes=None
                )

            log(
                f"MARKA DURDURULDU: "
                f"{brand.upper()} | {error}"
            )

            log(
                "DIGER MARKALARIN "
                "SORGULAMASI DEVAM EDECEK."
            )

        except DeviceQueryError as error:

            errors += 1

            log(f"CIHAZ HATASI: {error}")

            log(
                "Sonraki uygun cihaza geciliyor."
            )

        except Exception as error:

            errors += 1

            session_paused.add(brand)

            pause_brand(
                brand,
                f"Beklenmeyen motor hatasi: {error}",
                minutes=None
            )

            log(
                f"MARKA DURDURULDU: "
                f"{brand.upper()} | {error}"
            )

        time.sleep(15)

    log("=" * 60)
    log("HAFTALIK GARANTI GOREVI SONLANDI")

    log(f"BASARILI: {success}")
    log(f"HATALI: {errors}")
    log(f"ATLANAN: {skipped}")

    log(
        f"KALAN KUYRUK: "
        f"{len(load_state()['pending'])}"
    )

    paused = get_paused_brands()

    if paused:

        log(
            "BEKLEMEDEKI MARKALAR: "
            + ", ".join(sorted(paused)).upper()
        )

    log("=" * 60)


if __name__ == "__main__":

    try:

        if "--init" in sys.argv:

            initialize()

        elif "--scan" in sys.argv:

            scan()

        elif "--weekly" in sys.argv:

            run_weekly()

        else:

            print(
                "Kullanim: --init / --scan / --weekly"
            )

    except Exception as error:

        log(f"KRITIK HATA: {error}")

        sys.exit(1)

