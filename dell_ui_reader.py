
from pywinauto import Desktop
from dell_parser import parse_dell


class DellAccessBlocked(RuntimeError):
    pass


def get_dell_window(handle):

    if not handle:
        raise RuntimeError("Dell pencere kimligi bulunamadi.")

    window = Desktop(backend="uia").window(
        handle=int(handle)
    )

    if not window.exists(timeout=2):
        raise RuntimeError("Dell penceresi kapatilmis.")

    if window.class_name() != "Chrome_WidgetWin_1":
        raise RuntimeError("Gecersiz Chrome penceresi.")

    return window


def check_blocked_content(window, controls=None):

    markers = (
        "access denied",
        "403 forbidden",
        "too many requests",
        "429 too many requests",
        "verify you are human",
        "verify that you are human",
        "request blocked"
    )

    title = window.window_text().casefold()

    if any(marker in title for marker in markers):
        raise DellAccessBlocked(title)

    if controls is None:
        controls = window.descendants()

    for control in controls:

        try:

            kind = control.element_info.control_type
            name = (
                control.element_info.name or ""
            ).strip().casefold()

        except Exception:
            continue

        if kind not in ("Text", "Document", "HeaderItem"):
            continue

        if any(marker in name for marker in markers):
            raise DellAccessBlocked(name[:500])


def read_dell_panel(expected_serial, window_handle):

    print(
        "UI READER: PENCERE KONTROLU",
        flush=True
    )

    window = get_dell_window(window_handle)

    print(
        "UI READER: KONTROLLER OKUNUYOR",
        flush=True
    )

    controls = window.descendants()

    print(
        "UI READER: KONTROL SAYISI:",
        len(controls),
        flush=True
    )

    check_blocked_content(window, controls)

    lines = []

    for control in controls:

        try:

            name = control.element_info.name or ""
            kind = control.element_info.control_type

            if name.strip() and kind in (
                "Text",
                "Hyperlink",
                "Button",
                "DataItem",
                "HeaderItem",
                "Header",
                "Group",
                "Custom"
            ):

                lines.append(name.strip())

        except Exception:
            continue

    text = "\n".join(lines)


    expected_serial = expected_serial.strip().upper()

    from urllib.parse import urlparse, parse_qs
    import unicodedata

    def normalize(value):

        value = str(value).casefold().replace("\u0131", "i")

        value = unicodedata.normalize("NFKD", value)

        value = "".join(
            char for char in value
            if not unicodedata.combining(char)
        )

        return " ".join(value.split())

    page_text = normalize(text)

    invalid_markers = (
        "bu servis etiketi veya urun kimligi ile eslesme yok",
        "no match for this service tag or product id",
        "we couldn't find a match for this service tag",
        "we could not find a match for this service tag"
    )

    if any(
        message in page_text
        for message in invalid_markers
    ):

        verified_url = False

        for control in controls:

            try:

                name = normalize(
                    control.element_info.name or ""
                )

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

                if not address:
                    continue

                address = str(address).strip()

                if "://" not in address:
                    address = "https://" + address

                parsed = urlparse(address)

                if (
                    parsed.scheme != "https"
                    or parsed.hostname not in (
                        "dell.com",
                        "www.dell.com"
                    )
                ):
                    continue

                parameters = {
                    key.casefold(): values
                    for key, values in parse_qs(
                        parsed.query
                    ).items()
                }

                selections = parameters.get(
                    "selection", []
                )

                invalid = parameters.get(
                    "isinvalidselection", []
                )

                if (
                    len(selections) == 1
                    and selections[0].strip().upper() == expected_serial
                    and len(invalid) == 1
                    and invalid[0].casefold() == "true"
                ):

                    verified_url = True
                    break

            except Exception:

                continue

        if verified_url:

            print(
                "DELL INVALID SERVICE TAG:",
                expected_serial,
                flush=True
            )

            print(
                "DELL SERVIS ETIKETI BULUNAMADI.",
                flush=True
            )

            return {
                "provider": "Dell Official Website",
                "serial_number": expected_serial,
                "warranty_start": None,
                "warranty_end": None,
                "warranty_type": None,
                "warranty_status": "REVIEW_REQUIRED",
                "remaining_days": None,
                "error_message": (
                    "Dell servis etiketini tanimadi. "
                    "Snipe-IT seri numarasi kontrol edilmeli."
                )
            }

    if expected_serial not in [
        line.upper() for line in lines
    ]:

        raise RuntimeError(
            "Beklenen seri numarasi bulunamadi."
        )

    panel_title = "Destek Hizmetleri Ayr\u0131nt\u0131lar\u0131"

    if panel_title not in text:

        raise RuntimeError(
            "Garanti paneli henuz acilmamis."
        )


    panel_text = text.split(panel_title, 1)[1]

    import unicodedata
    import time

    normalized_panel = unicodedata.normalize(
        "NFKD",
        panel_text.casefold().replace("\u0131", "i")
    )

    normalized_panel = "".join(
        char for char in normalized_panel
        if not unicodedata.combining(char)
    )

    normalized_panel = " ".join(
        normalized_panel.split()
    )

    no_information = (
        "destek hizmetleri ve garanti" in normalized_panel
        and "bilgi yok" in normalized_panel
        and "birincil destek hizmetleri durumu" not in normalized_panel
    )

    no_information = no_information or (
        "support services and warranty" in normalized_panel
        and "no information" in normalized_panel
        and "primary support services status" not in normalized_panel
    )

    if no_information:

        key = (window_handle, expected_serial)

        previous = getattr(
            read_dell_panel,
            "_no_information_state",
            None
        )

        now = time.monotonic()

        if previous is None or previous[0] != key:

            read_dell_panel._no_information_state = (
                key,
                now
            )

            raise RuntimeError(
                "Garanti bilgisi yok. Sonuc teyit ediliyor."
            )

        if now - previous[1] < 10:

            raise RuntimeError(
                "Garanti bilgisi yok. Sonuc teyit ediliyor."
            )

        read_dell_panel._no_information_state = None

        print(
            "DELL WARRANTY NO INFORMATION:",
            expected_serial,
            flush=True
        )

        print(
            "DELL GARANTI BILGISI BULUNAMADI. "
            "SONRAKI CIHAZA GECILECEK.",
            flush=True
        )

        return {
            "provider": "Dell Official Website",
            "serial_number": expected_serial,
            "warranty_start": None,
            "warranty_end": None,
            "warranty_type": None,
            "warranty_status": "REVIEW_REQUIRED",
            "remaining_days": None,
            "error_message": (
                "Dell cihaz seri numarasini tanidi "
                "ancak garanti bilgisi bulunamadi."
            )
        }

    read_dell_panel._no_information_state = None

    if (
        "y\u00fckleniyor" in panel_text.casefold()
        and "Birincil Destek Hizmetleri Durumu"
        not in panel_text
    ):

        raise RuntimeError(
            "PANEL_HENUZ_YUKLENMEDI"
        )

    try:

        print(
            "UI READER: PANEL BULUNDU",
            flush=True
        )

        print(
            "UI READER: PARSER BASLADI",
            flush=True
        )

        result = parse_dell(
            text,
            expected_serial
        )

        print(
            "UI READER: PARSER TAMAMLANDI",
            flush=True
        )

    except ValueError as error:

        raise RuntimeError(str(error)) from error

    if (
        result["serial_number"].strip().upper()
        != expected_serial
    ):

        raise RuntimeError(
            "Seri numarasi eslesmiyor."
        )

    return result
