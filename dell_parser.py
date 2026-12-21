import re
import json

from datetime import date
from dell_json_parser import parse_date


def parse_dell(text, expected_serial):

    text = text.replace("\\n", "\n")
    expected_serial = expected_serial.strip().upper()

    start_date = None
    warranty_type = None

    if "Destek Hizmetleri Ayrıntıları" in text:

        panel = text.split(
            "Destek Hizmetleri Ayrıntıları", 1
        )[1]

        serial = re.search(
            r"Servis Etiketi\s*:?\s+([A-Z0-9]{7})\b",
            panel,
            re.IGNORECASE
        )

        if "Birincil Destek Hizmetleri Durumu" not in panel:
            raise ValueError("Garanti ayrintilari bulunamadi.")

        section = panel.split(
            "Birincil Destek Hizmetleri Durumu", 1
        )[1]

        section = section.split(
            "Dahil Olan Destek Hizmetleri", 1
        )[0]

        start = re.search(
            r"Başlangıç tarihi\s*:?\s*([^\n]+)",
            section,
            re.IGNORECASE
        )

        end = re.search(
            r"Bitiş tarihi\s*:?\s*([^\n]+)",
            section,
            re.IGNORECASE
        )

        plan = re.search(
            r"Plan:\s*([^\n]+)",
            section
        )

        if start:
            start_date = parse_date(
                start.group(1).strip()
            )

        if not end:
            raise ValueError("Bitis tarihi bulunamadi.")

        end_date = parse_date(
            end.group(1).strip()
        )

        if plan:
            warranty_type = plan.group(1).strip()

        expired = "tarihinde sona erdi" in section

    else:

        serial = re.search(
            r"Servis Etiketi:\s*([A-Z0-9]{7})\b",
            text,
            re.IGNORECASE
        )

        end = re.search(
            r"tarihinde sona erdi\s+([^\n]+)",
            text
        )

        if not end:
            raise ValueError("Bitis tarihi bulunamadi.")

        end_date = parse_date(
            end.group(1).strip()
        )

        plan = re.search(
            r"Destek Hizmetleri ve Garanti:\s*([^\n]+)",
            text
        )

        if plan:
            warranty_type = plan.group(1).strip()

        expired = (
            "Destek Hizmetlerinizin süresi doldu" in text
        )

    if not serial:
        raise ValueError("Servis etiketi bulunamadi.")

    actual_serial = serial.group(1).upper()

    if actual_serial != expected_serial:
        raise ValueError(
            "Seri numarasi eslesmiyor."
        )


    today = date.today()

    if not end_date:
        raise ValueError("Gecerli garanti bitis tarihi bulunamadi.")

    detail_panel = (
        "Destek Hizmetleri Ayr\u0131nt\u0131lar\u0131" in text
        and "Birincil Destek Hizmetleri Durumu" in text
    )

    explicit_expired = expired
    explicit_active = False
    explicit_conflict = False

    if detail_panel:

        explicit_expired = expired or bool(
            re.search(
                r"Durum\s*:?\s*(?:Expired|S\u00fcresi doldu|Sona erdi)",
                section,
                re.IGNORECASE
            )
        )

        explicit_active = bool(
            re.search(
                r"Durum\s*:?\s*(?:Aktif|Etkin|Active)\b",
                section,
                re.IGNORECASE
            )
        )

        explicit_conflict = bool(
            re.search(
                r"Durum\s*:?\s*(?:Cancelled|Canceled|Suspended|Invalid|"
                r"\u0130ptal edildi|Ask\u0131ya al\u0131nd\u0131|"
                r"Ge\u00e7ersiz)",
                section,
                re.IGNORECASE
            )
        )

    if start_date and end_date < start_date:

        status = "REVIEW_REQUIRED"

    elif explicit_conflict:

        status = "REVIEW_REQUIRED"

    elif explicit_active and explicit_expired:

        status = "REVIEW_REQUIRED"

    elif explicit_expired and end_date >= today:

        status = "REVIEW_REQUIRED"

    elif explicit_active and end_date < today:

        status = "REVIEW_REQUIRED"

    elif start_date and end_date == start_date:

        status = (
            "EXPIRED"
            if end_date < today
            else "ACTIVE"
        )

    elif end_date < today and (
        explicit_expired
        or (
            detail_panel
            and start_date
            and warranty_type
        )
    ):

        status = "EXPIRED"

    elif (
        detail_panel
        and start_date
        and warranty_type
        and start_date <= today <= end_date
        and not explicit_expired
    ):

        status = "ACTIVE"

    else:

        status = "REVIEW_REQUIRED"

    print(
        "DELL GARANTI DOGRULAMA:",
        f"BASLANGIC={start_date}",
        f"BITIS={end_date}",
        f"PLAN={warranty_type}",
        f"AKTIF_IBARESI={explicit_active}",
        f"BITMIS_IBARESI={explicit_expired}",
        f"CELISKI={explicit_conflict}",
        f"SONUC={status}",
        flush=True
    )

    return {
        "provider": "Dell Official Website",
        "serial_number": actual_serial,
        "warranty_start": (
            start_date.isoformat()
            if start_date else None
        ),
        "warranty_end": end_date.isoformat(),
        "warranty_type": warranty_type,
        "warranty_status": status,
        "remaining_days": max(
            0,
            (end_date - today).days
        )
    }



