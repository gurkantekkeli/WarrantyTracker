import re
import unicodedata

from datetime import date
from urllib.parse import urlparse
from pywinauto import Desktop


PROVIDER = "Zebra Official Website"

SOURCE_URL = "https://support.zebra.com/tr/warrantycheck"


def normalize(value):

    value = str(value or "").casefold().replace("\u0131", "i")

    value = unicodedata.normalize("NFKD", value)

    return " ".join(
        "".join(
            char for char in value
            if not unicodedata.combining(char)
        ).split()
    )


MONTHS = {
    "oca": 1,
    "sub": 2,
    "mar": 3,
    "nis": 4,
    "may": 5,
    "haz": 6,
    "tem": 7,
    "agu": 8,
    "eyl": 9,
    "eki": 10,
    "kas": 11,
    "ara": 12
}


def parse_date(value):

    parts = normalize(value).split()

    if len(parts) != 3:
        raise ValueError("Gecersiz tarih formati.")

    day, month, year = parts

    if month not in MONTHS:
        raise ValueError("Ay bilgisi taninamadi.")

    return date(
        int(year),
        MONTHS[month],
        int(day)
    )


def get_address(controls):

    for control in controls:

        try:

            name = normalize(control.element_info.name)

            if name not in (
                "address and search bar",
                "adres ve arama cubugu"
            ):
                continue

            try:

                address = control.iface_value.CurrentValue

            except Exception:

                address = control.legacy_properties().get(
                    "Value", ""
                )

            if address:

                address = str(address).strip()

                if "://" not in address:
                    address = "https://" + address

                return address

        except Exception:
            continue

    return ""


def get_zebra_window():

    matches = []

    for window in Desktop(backend="uia").windows():

        if window.class_name() != "Chrome_WidgetWin_1":
            continue

        controls = window.descendants()

        address = get_address(controls)

        if not address:
            continue

        parsed = urlparse(address)

        if (
            parsed.scheme == "https"
            and parsed.hostname == "support.zebra.com"
            and parsed.path.rstrip("/").endswith("/warrantycheck")
        ):

            matches.append(
                (window, controls, address)
            )

    if len(matches) != 1:

        raise RuntimeError(
            "Tek bir Zebra garanti penceresi acik olmali."
        )

    return matches[0]


def read_zebra(expected_serial=None):

    window, controls, address = get_zebra_window()

    lines = []
    data_items = []

    for control in controls:

        try:

            name = (
                control.element_info.name or ""
            ).strip()

            kind = control.element_info.control_type

            if not name:
                continue

            lines.append(name)

            if kind == "DataItem":
                data_items.append(name)

        except Exception:
            continue

    text = normalize(" ".join(lines))

    block_markers = (
        "access denied",
        "403 forbidden",
        "too many requests",
        "verify you are human",
        "verify that you are human",
        "request blocked"
    )

    if any(marker in text for marker in block_markers):

        raise PermissionError(
            "Zebra erisim engeli veya guvenlik kontrolu."
        )

    if "garanti ayrintilari alinirken hata olustu" in text:

        raise RuntimeError(
            "Zebra garanti servisi hata verdi."
        )

    serials = set()

    for line in lines:

        match = re.search(
            r"garanti bilgileri:\s*(\S+)\s*$",
            normalize(line)
        )

        if match:
            serials.add(match.group(1).upper())

    if len(serials) != 1:

        raise RuntimeError(
            "Garanti sonucu seri numarasi dogrulanamadi."
        )

    serial = next(iter(serials))

    if expected_serial and (
        serial != expected_serial.strip().upper()
    ):

        raise RuntimeError(
            "Beklenen seri numarasi ile sonuc eslesmiyor."
        )

    date_pattern = r"\d{1,2}\s+[^\W\d_]{3}\s+\d{4}"

    row_pattern = (
        r"^(\S+)\s+("
        + date_pattern
        + r")\s+("
        + date_pattern
        + r")$"
    )

    records = set()

    for item in data_items:

        match = re.fullmatch(
            row_pattern,
            item,
            re.IGNORECASE
        )

        if not match:
            continue

        product = match.group(1)
        start = parse_date(match.group(2))
        end = parse_date(match.group(3))

        if end < start:

            raise RuntimeError(
                "Gecersiz garanti tarih araligi."
            )

        records.add((product, start, end))

    if len(records) != 1:

        raise RuntimeError(
            "Tek ve kesin garanti kaydi bulunamadi."
        )

    product, start, end = next(iter(records))

    today = date.today()

    if end < today:

        status = "EXPIRED"

    elif start == end or start <= today <= end:

        status = "ACTIVE"

    else:

        status = "REVIEW_REQUIRED"

    if get_address(window.descendants()) != address:

        raise RuntimeError(
            "Okuma sirasinda Chrome sayfasi degisti."
        )

    return {
        "manufacturer": "Zebra",
        "serial_number": serial,
        "product_code": product,
        "warranty_start": start.isoformat(),
        "warranty_end": end.isoformat(),
        "warranty_status": status,
        "warranty_type": "Manufacturer Warranty",
        "remaining_days": max(0, (end - today).days),
        "provider": PROVIDER,
        "source_url": address
    }


if __name__ == "__main__":

    import json
    import sys

    try:

        expected = sys.argv[1] if len(sys.argv) > 1 else None

        result = read_zebra(expected)

        print("=" * 65)
        print("ZEBRA GARANTI MOTORU")
        print("=" * 65)

        print(
            json.dumps(
                result,
                indent=4,
                ensure_ascii=False
            )
        )

        print("=" * 65)
        print("ZEBRA OKUMA BASARILI")
        print("MYSQL VE SQLITE DEGISMEDI.")

    except Exception as error:

        print("HATA:", error)

        sys.exit(1)