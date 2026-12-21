import re
import sys

from datetime import date
from urllib.parse import urlparse, unquote

from pywinauto import Desktop

import lenovo_engine
from lenovo_engine import connect_db, save_result


def get_window():

    windows = [
        window
        for window in Desktop(backend="uia").windows()
        if window.class_name() == "Chrome_WidgetWin_1"
        and (
            "warranty" in window.window_text().casefold()
            or "garanti" in window.window_text().casefold()
        )
    ]

    if len(windows) != 1:

        raise RuntimeError(
            "Yalnizca bir Lenovo garanti penceresi acik olmali."
        )

    return windows[0]


def read_url(window):

    for control in window.descendants():

        try:

            name = (
                control.element_info.name or ""
            ).strip().casefold()

            if name not in (
                "address and search bar",
                "adres ve arama cubugu",
                "adres ve arama \u00e7ubu\u011fu"
            ):
                continue

            try:

                value = control.iface_value.CurrentValue

            except Exception:

                value = control.legacy_properties().get(
                    "Value"
                )

            if value:

                value = str(value).strip()

                return (
                    value
                    if "://" in value
                    else "https://" + value
                )

        except Exception:
            continue

    raise RuntimeError(
        "Chrome adres cubugu okunamadi."
    )


def get_serial(url):

    parsed = urlparse(url)

    if (
        parsed.scheme != "https"
        or parsed.hostname != "pcsupport.lenovo.com"
    ):

        raise RuntimeError(
            "Resmi Lenovo garanti sayfasi bulunamadi."
        )

    parts = [
        unquote(part).strip()
        for part in parsed.path.split("/")
        if part
    ]

    if len(parts) < 2 or parts[-1].casefold() != "warranty":

        raise RuntimeError(
            "Lenovo garanti sayfasi acik degil."
        )

    serial = parts[-2].upper()

    if not re.fullmatch(r"[A-Z0-9]{5,20}", serial):

        raise RuntimeError(
            "Seri numarasi dogrulanamadi."
        )

    return serial


def read_page(window):

    lines = []

    markers = (
        "access denied",
        "403 forbidden",
        "too many requests",
        "verify you are human",
        "verify that you are human",
        "captcha",
        "request blocked"
    )

    for control in window.descendants():

        try:

            name = (
                control.element_info.name or ""
            ).strip()

            kind = control.element_info.control_type

        except Exception:
            continue

        if not name:
            continue

        if kind in ("Text", "Document", "HeaderItem"):

            if any(
                marker in name.casefold()
                for marker in markers
            ):

                raise PermissionError(
                    "Lenovo erisim engeli: " + name[:300]
                )

        if kind in (
            "Text",
            "Group",
            "Custom",
            "DataItem",
            "Header",
            "HeaderItem",
            "Button",
            "Hyperlink"
        ):

            lines.append(name)

    return lines


def read_field_values(lines, labels):

    values = []

    for index, line in enumerate(lines):

        normalized = line.strip().rstrip(":").strip().casefold()

        if normalized not in labels:
            continue

        for value in lines[index + 1:index + 4]:

            value = value.strip()

            if not value or value == ":":
                continue

            values.append(value.lstrip(":").strip())
            break

    return values


def parse_warranty(lines, url):

    starts = read_field_values(
        lines,
        ("start date", "ba\u015flang\u0131\u00e7 tarihi")
    )

    ends = read_field_values(
        lines,
        ("end date", "biti\u015f tarihi")
    )

    statuses = read_field_values(
        lines,
        ("status", "durum")
    )

    types = read_field_values(
        lines,
        ("type", "t\u00fcr")
    )

    if not (
        len(starts) == 1
        and len(ends) == 1
        and len(statuses) == 1
        and len(types) == 1
    ):

        raise RuntimeError(
            "Tek ve kesin garanti paketi okunamadi. "
            "Garanti detaylarini kontrol edin."
        )

    # Kapali garanti paketleri varsa otomatik kayit yapma.
    if any(
        line.strip().casefold() in (
            "show",
            "g\u00f6ster"
        )
        for line in lines
    ):

        raise RuntimeError(
            "Kapali garanti paketleri mevcut. "
            "Tum garanti detaylarini kontrol edin."
        )

    start = date.fromisoformat(starts[0])
    end = date.fromisoformat(ends[0])

    source_status = statuses[0].casefold()
    today = date.today()

    if end < start:

        raise RuntimeError(
            "Gecersiz garanti tarih araligi."
        )

    if end < today and source_status in (
        "expired",
        "suresi doldu",
        "s\u00fcresi doldu"
    ):

        status = "EXPIRED"

    elif (
        start <= today <= end
        and source_status in (
            "active",
            "in warranty",
            "inwarranty",
            "aktif"
        )
    ):

        status = "ACTIVE"

    else:

        raise RuntimeError(
            "Garanti durumu kesin olarak dogrulanamadi."
        )

    return {
        "warranty_start": start.isoformat(),
        "warranty_end": end.isoformat(),
        "warranty_status": status,
        "warranty_type": types[0],
        "source_url": url,
        "error_message": None
    }


def get_asset(serial):

    conn = connect_db()

    try:

        rows = conn.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.model,
                a.manufacturer,
                a.serial_number,
                w.warranty_status
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
              AND LOWER(TRIM(a.manufacturer)) = 'lenovo'
              AND UPPER(TRIM(a.serial_number)) = ?
        """, (serial,)).fetchall()

    finally:

        conn.close()

    if len(rows) != 1:

        raise RuntimeError(
            "Tek ve eslesen Lenovo cihaz kaydi bulunamadi."
        )

    asset = dict(rows[0])

    if asset["warranty_status"] != "NOT_CHECKED":

        raise RuntimeError(
            "Cihaz bekleyen sorgulama durumunda degil: "
            + asset["warranty_status"]
        )

    return asset


def main():

    print("=" * 65)
    print("WARRANTY TRACKER - LENOVO CHROME READER")
    print("=" * 65)

    window = get_window()

    url = read_url(window)
    serial = get_serial(url)

    asset = get_asset(serial)

    print("DEMIRBAS :", asset["asset_tag"])
    print("MODEL    :", asset["model"])
    print("SERI NO  :", serial)

    lines = read_page(window)

    result = parse_warranty(lines, url)

    if read_url(window) != url:

        raise RuntimeError(
            "Okuma sirasinda Lenovo sayfasi degisti."
        )

    lenovo_engine.PROVIDER = (
        "Lenovo Official Website - Manual UI Reader"
    )

    save_result(asset, result)

    print("=" * 65)
    print("LENOVO GARANTI SONUCU")
    print("=" * 65)
    print("BASLANGIC:", result["warranty_start"])
    print("BITIS    :", result["warranty_end"])
    print("DURUM    :", result["warranty_status"])
    print("GARANTI  :", result["warranty_type"])
    print("SQLITE KAYDI BASARILI.")
    print("=" * 65)


if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print("HATA:", error, flush=True)

        sys.exit(1)