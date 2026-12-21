import json
import re

from datetime import date

MONTHS = {
    "ocak": 1,
    "subat": 2,
    "mart": 3,
    "nisan": 4,
    "mayis": 5,
    "haziran": 6,
    "temmuz": 7,
    "agustos": 8,
    "eylul": 9,
    "ekim": 10,
    "kasim": 11,
    "aralik": 12,
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12
}


def normalize(value):

    value = str(value).lower()

    return value.translate(
        str.maketrans(
            "çğıöşü",
            "cgiosu"
        )
    )


def parse_date(value):

    if not value:
        return None

    value = str(value).strip()

    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        pass

    match = re.fullmatch(
        r"([^\s]+)\s+(\d{1,2}),\s*(\d{4})",
        value
    )

    if match:

        month = MONTHS.get(
            normalize(match.group(1))
        )

        if month:
            return date(
                int(match.group(3)),
                month,
                int(match.group(2))
            )

    raise ValueError(
        "Tarih formati taninamadi: " + value
    )


def parse_dell_json(data, serial):

    if str(data.get("warrantyResponseCode")) != "200":
        raise ValueError("Dell garanti yaniti basarisiz.")

    if data.get("isIssueWithAsset") is True:
        raise ValueError("Dell cihaz kaydinda sorun var.")

    if data.get("warrantyResponseErrorMessage"):
        raise ValueError("Dell garanti yanitinda hata var.")

    start = parse_date(
        data.get("warrantyStartDateUtc")
        or data.get("warrantyStartDate")
    )

    end = parse_date(
        data.get("warrantyEndDateUtc")
        or data.get("warrantyEndDate")
    )

    if not end:
        raise ValueError("Garanti bitis tarihi bulunamadi.")

    today = date.today()
    supported = data.get("onSupport")

    if start and end < start:
        status = "REVIEW_REQUIRED"

    elif start and end == start:
        status = (
            "EXPIRED"
            if end < today
            else "ACTIVE"
        )

    elif supported is False and end < today:
        status = "EXPIRED"

    elif (
        supported is True
        and end >= today
        and (start is None or start <= today)
    ):
        status = "ACTIVE"

    else:
        status = "REVIEW_REQUIRED"

    return {
        "provider": "Dell Official Website",
        "serial_number": serial,
        "warranty_start": start.isoformat() if start else None,
        "warranty_end": end.isoformat(),
        "warranty_type": data.get("warrantyDisplayName"),
        "warranty_status": status,
        "remaining_days": max(0, (end - today).days)
    }



