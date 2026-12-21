
from dell_ui_reader import (
    get_dell_window,
    check_blocked_content
)


def click_manage_services(
    expected_serial,
    window_handle
):

    expected_serial = expected_serial.strip().upper()

    window = get_dell_window(window_handle)

    controls = window.descendants()

    check_blocked_content(window, controls)

    names = [
        (control.element_info.name or "").strip()
        for control in controls
    ]

    if expected_serial not in [
        name.upper() for name in names
    ]:

        return "NOT_READY"

    if "Destek Hizmetleri Ayr\u0131nt\u0131lar\u0131" in names:

        return "PANEL_OPEN"

    matches = []

    for control in controls:

        try:

            name = control.element_info.name or ""
            kind = control.element_info.control_type

            if (
                name == "Hizmetleri Y\u00f6net"
                and kind == "Hyperlink"
                and control.is_enabled()
                and control.is_visible()
            ):

                matches.append(control)

        except Exception:
            continue

    if len(matches) != 1:
        return "NOT_READY"

    check_blocked_content(window)

    matches[0].invoke()

    print(
        "HIZMETLERI YONET TIKLANDI:",
        expected_serial,
        flush=True
    )

    return "CLICKED"
