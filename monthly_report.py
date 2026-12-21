import sqlite3
import sys

from pathlib import Path
from datetime import datetime, date
from collections import Counter, defaultdict

from openpyxl import Workbook
from openpyxl.styles import (
    Font, PatternFill, Alignment, Border, Side
)
from openpyxl.chart import DoughnutChart, BarChart, Reference
from openpyxl.utils import get_column_letter


ROOT = Path(r"C:\WarrantyTracker")
DB = ROOT / "data" / "warranty.db"
REPORTS = ROOT / "reports"

REPORTS.mkdir(parents=True, exist_ok=True)

TODAY = date.today()

NAVY = "153454"
BLUE = "2563EB"
GREEN = "15803D"
RED = "DC2626"
ORANGE = "EA580C"
YELLOW = "CA8A04"
GRAY = "64748B"
LIGHT = "F1F5F9"
WHITE = "FFFFFF"


STATUS = {
    "ACTIVE": "Garantisi Aktif",
    "EXPIRING": "Bitmek Üzere",
    "EXPIRED": "Garantisi Bitmiş",
    "NOT_CHECKED": "Sorgulama Bekliyor",
    "UNDETERMINED": "Belirlenemedi",
    "REVIEW_REQUIRED": "Kontrol Edilmeli",
    "QUERY_ERROR": "Sorgulama Hatası",
    "EXCLUDED": "Kapsam Dışı",
    "NO_SERIAL": "Seri No Eksik",
    "NO_MANUFACTURER": "Üretici Eksik"
}


def parse_date(value):

    if not value:
        return None

    try:
        return date.fromisoformat(str(value)[:10])

    except ValueError:
        return None


def read_data():

    connection = sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=30
    )

    connection.row_factory = sqlite3.Row

    try:

        connection.execute("BEGIN")

        rows = connection.execute("""
            SELECT
                a.asset_id,
                a.asset_tag,
                a.asset_name,
                a.manufacturer,
                a.model,
                a.category,
                a.serial_number,
                w.warranty_start,
                w.warranty_end,
                w.warranty_status,
                w.last_successful_check,
                w.error_message
            FROM assets a
            JOIN warranties w
                ON a.asset_id = w.asset_id
            WHERE a.is_active = 1
            ORDER BY a.manufacturer, a.asset_tag
        """).fetchall()

        sync = connection.execute("""
            SELECT setting_value
            FROM settings
            WHERE setting_key = 'last_sync'
        """).fetchone()

        return (
            [dict(row) for row in rows],
            sync[0] if sync else "-"
        )

    finally:

        connection.close()


def prepare(row):

    row["start"] = parse_date(
        row["warranty_start"]
    )

    row["end"] = parse_date(
        row["warranty_end"]
    )

    row["status"] = row["warranty_status"]
    row["days"] = None

    row["verified"] = bool(
        row["status"] in (
            "ACTIVE",
            "EXPIRED",
            "EXPIRING"
        )
        and row["end"]
        and row["last_successful_check"]
    )

    if row["verified"]:

        row["days"] = (
            row["end"] - TODAY
        ).days

        if row["days"] < 0:

            row["status"] = "EXPIRED"

        elif row["days"] <= 30:

            row["status"] = "EXPIRING"

        else:

            row["status"] = "ACTIVE"

    elif row["status"] in (
        "ACTIVE", "EXPIRING", "EXPIRED"
    ):

        row["status"] = "REVIEW_REQUIRED"

    return row


def style_header(sheet, row):

    for cell in sheet[row]:

        cell.fill = PatternFill(
            "solid",
            fgColor=NAVY
        )

        cell.font = Font(
            name="Calibri",
            bold=True,
            color=WHITE,
            size=11
        )

        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True
        )

    sheet.row_dimensions[row].height = 32


def title(sheet, text, end_column):

    sheet.merge_cells(
        start_row=1,
        start_column=1,
        end_row=1,
        end_column=end_column
    )

    cell = sheet.cell(1, 1, text)

    cell.font = Font(
        name="Calibri",
        size=20,
        bold=True,
        color=WHITE
    )

    cell.fill = PatternFill(
        "solid",
        fgColor=NAVY
    )

    cell.alignment = Alignment(
        vertical="center"
    )

    sheet.row_dimensions[1].height = 42
    sheet.sheet_view.showGridLines = False


HEADERS = [
    "Demirbaş No",
    "Demirbaş Adı",
    "Üretici",
    "Model",
    "Kategori",
    "Seri Numarası",
    "Garanti Başlangıç",
    "Garanti Bitiş",
    "Kalan Gün",
    "Garanti Durumu",
    "Son Başarılı Sorgu",
    "Açıklama"
]


def risk_color(row):

    days = row["days"]

    if days is None:
        return GRAY

    if days <= 0:
        return RED

    if days <= 30:
        return ORANGE

    if days <= 60:
        return YELLOW

    if days <= 90:
        return BLUE

    return GREEN


def create_detail(workbook, name, rows):

    sheet = workbook.create_sheet(name)

    title(
        sheet,
        "WarrantyTracker | " + name.upper(),
        len(HEADERS)
    )

    sheet.cell(
        2, 1,
        f"Rapor Tarihi: {TODAY:%d.%m.%Y} | "
        f"Toplam Cihaz: {len(rows)}"
    )

    sheet.append(HEADERS)

    style_header(sheet, 3)

    for row in rows:

        checked = row["last_successful_check"]

        if checked:
            checked = str(checked).replace("T", " ")

        sheet.append([
            row["asset_tag"],
            row["asset_name"],
            row["manufacturer"],
            row["model"],
            row["category"],
            row["serial_number"],
            row["start"] if row["verified"] else None,
            row["end"] if row["verified"] else None,
            max(0, row["days"])
                if row["days"] is not None else None,
            STATUS.get(
                row["status"],
                row["status"]
            ),
            checked,
            row["error_message"] or ""
        ])

        index = sheet.max_row

        for cell in sheet[index]:

            if isinstance(cell.value, str):

                cell.data_type = "s"

            cell.font = Font(
                name="Calibri",
                size=11,
                color=NAVY
            )

            cell.alignment = Alignment(
                vertical="center"
            )

            cell.fill = PatternFill(
                "solid",
                fgColor=WHITE if index % 2 else LIGHT
            )

        for column in (7, 8):

            sheet.cell(
                index,
                column
            ).number_format = "dd.mm.yyyy"

        for column in (9, 10):

            sheet.cell(
                index,
                column
            ).font = Font(
                bold=True,
                color=risk_color(row)
            )

    widths = [
        16, 30, 18, 35, 22, 22,
        20, 20, 15, 24, 25, 45
    ]

    for index, width in enumerate(widths, 1):

        sheet.column_dimensions[
            get_column_letter(index)
        ].width = width

    sheet.freeze_panes = "C4"

    sheet.auto_filter.ref = (
        f"A3:L{sheet.max_row}"
    )

    sheet.sheet_properties.pageSetUpPr.fitToPage = True

    sheet.page_setup.orientation = "landscape"

    return sheet


def main():

    rows, last_sync = read_data()

    if not rows:

        raise RuntimeError(
            "Envanter bos. Rapor olusturulmadi."
        )

    rows = [prepare(row) for row in rows]

    verified = [
        r for r in rows if r["verified"]
    ]

    active = [
        r for r in verified if r["days"] >= 0
    ]

    expired = [
        r for r in verified if r["days"] < 0
    ]

    risk30 = [
        r for r in active if r["days"] <= 30
    ]

    risk60 = [
        r for r in active if 31 <= r["days"] <= 60
    ]

    risk90 = [
        r for r in active if 61 <= r["days"] <= 90
    ]

    pending = [
        r for r in rows
        if r["status"] == "NOT_CHECKED"
    ]

    missing = [
        r for r in rows
        if r["status"] in (
            "NO_SERIAL",
            "NO_MANUFACTURER",
            "REVIEW_REQUIRED",
            "UNDETERMINED",
            "QUERY_ERROR"
        )
    ]

    counts = Counter(
        r["status"] for r in rows
    )

    workbook = Workbook()

    dashboard = workbook.active

    dashboard.title = "Dashboard"

    title(
        dashboard,
        "WarrantyTracker | AYLIK GARANTİ RAPORU",
        8
    )

    dashboard.merge_cells("A2:H2")

    dashboard["A2"] = (
        f"Rapor Tarihi: {TODAY:%d.%m.%Y} | "
        f"Son Envanter Senkronizasyonu: {last_sync}"
    )

    dashboard["A2"].font = Font(
        color=GRAY,
        italic=True
    )

    for column in range(1, 9):

        dashboard.column_dimensions[
            get_column_letter(column)
        ].width = 23


    kpis = [
        ("TOPLAM ENVANTER", len(rows), NAVY),
        ("DOĞRULANMIŞ GARANTİ", len(verified), BLUE),
        ("GARANTİSİ AKTİF", len(active), GREEN),
        ("GARANTİSİ BİTMİŞ", len(expired), RED),
        ("SORGU BEKLEYEN", len(pending), BLUE),
        ("KAPSAM DIŞI", counts["EXCLUDED"], GRAY),
        ("0-30 GÜN", len(risk30), ORANGE),
        ("31-60 GÜN", len(risk60), YELLOW),
        ("61-90 GÜN", len(risk90), BLUE),
        ("VERİ EKSİĞİ / HATA", len(missing), RED),
        (
            "DOĞRULAMA ORANI",
            len(verified) / len(rows),
            GREEN
        )
    ]

    for i, (label, value, color) in enumerate(kpis):

        r = 4 + (i // 4) * 4
        c = 1 + (i % 4) * 2

        dashboard.merge_cells(
            start_row=r,
            start_column=c,
            end_row=r,
            end_column=c + 1
        )

        dashboard.merge_cells(
            start_row=r + 1,
            start_column=c,
            end_row=r + 2,
            end_column=c + 1
        )

        label_cell = dashboard.cell(r, c, label)

        label_cell.font = Font(
            bold=True,
            color=WHITE,
            size=11
        )

        label_cell.fill = PatternFill(
            "solid",
            fgColor=color
        )

        label_cell.alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        value_cell = dashboard.cell(
            r + 1,
            c,
            value
        )

        value_cell.font = Font(
            size=30,
            bold=True,
            color=color
        )

        value_cell.fill = PatternFill(
            "solid",
            fgColor=LIGHT
        )

        value_cell.alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

        value_cell.number_format = (
            "0.0%"
            if label == "DOĞRULAMA ORANI"
            else "#,##0"
        )


    dashboard["A17"] = "Garanti Durumu"
    dashboard["B17"] = "Cihaz Sayısı"

    status_rows = [
        (STATUS.get(key, key), value)
        for key, value in counts.most_common()
    ]

    for index, item in enumerate(status_rows, 18):

        dashboard.cell(index, 1, item[0])
        dashboard.cell(index, 2, item[1])

    style_header(dashboard, 17)

    chart = DoughnutChart()

    chart.title = "Envanter Garanti Dağılımı"

    chart.add_data(
        Reference(
            dashboard,
            min_col=2,
            min_row=17,
            max_row=17 + len(status_rows)
        ),
        titles_from_data=True
    )

    chart.set_categories(
        Reference(
            dashboard,
            min_col=1,
            min_row=18,
            max_row=17 + len(status_rows)
        )
    )

    chart.holeSize = 65
    chart.width = 23
    chart.height = 13

    dashboard.add_chart(chart, "D18")


    create_detail(
        workbook,
        "Tüm Cihazlar",
        rows
    )

    create_detail(
        workbook,
        "Aktif Garantiler",
        active
    )

    create_detail(
        workbook,
        "Garantisi Bitenler",
        expired
    )

    create_detail(
        workbook,
        "30 Gün",
        risk30
    )

    create_detail(
        workbook,
        "60 Gün",
        risk60
    )

    create_detail(
        workbook,
        "90 Gün",
        risk90
    )

    create_detail(
        workbook,
        "Sorgulama Bekleyenler",
        pending
    )

    create_detail(
        workbook,
        "Veri Eksikleri",
        missing
    )


    brands = workbook.create_sheet("Marka Analizi")

    title(
        brands,
        "WarrantyTracker | MARKA ANALİZİ",
        7
    )

    brands.append([])

    brands.append([
        "Marka",
        "Toplam Cihaz",
        "Doğrulanmış",
        "Aktif",
        "Garantisi Bitmiş",
        "Sorgu Bekleyen",
        "Doğrulama Oranı"
    ])

    style_header(brands, 3)

    groups = defaultdict(list)

    for row in rows:

        brand = (
            row["manufacturer"] or "Üretici Eksik"
        )

        groups[brand].append(row)

    for brand, items in sorted(
        groups.items(),
        key=lambda x: len(x[1]),
        reverse=True
    ):

        checked_count = sum(
            r["verified"] for r in items
        )

        brands.append([
            brand,
            len(items),
            checked_count,
            sum(
                r["verified"] and r["days"] >= 0
                for r in items
            ),
            sum(
                r["verified"] and r["days"] < 0
                for r in items
            ),
            sum(
                r["status"] == "NOT_CHECKED"
                for r in items
            ),
            checked_count / len(items)
        ])

        brands.cell(
            brands.max_row,
            1
        ).data_type = "s"

        brands.cell(
            brands.max_row,
            7
        ).number_format = "0.0%"

    for column in range(1, 8):

        brands.column_dimensions[
            get_column_letter(column)
        ].width = 23

    brands.freeze_panes = "B4"

    brands.auto_filter.ref = (
        f"A3:G{brands.max_row}"
    )

    brand_chart = BarChart()

    brand_chart.title = "Marka Bazlı Envanter"

    brand_chart.add_data(
        Reference(
            brands,
            min_col=2,
            min_row=3,
            max_row=min(brands.max_row, 13)
        ),
        titles_from_data=True
    )

    brand_chart.set_categories(
        Reference(
            brands,
            min_col=1,
            min_row=4,
            max_row=min(brands.max_row, 13)
        )
    )

    brand_chart.width = 25
    brand_chart.height = 15

    brands.add_chart(
        brand_chart,
        "I3"
    )


    filename = REPORTS / (
        f"WarrantyTracker_Garanti_Raporu_{TODAY:%Y-%m}.xlsx"
    )

    temporary = REPORTS / (
        f"WarrantyTracker_Garanti_Raporu_{TODAY:%Y-%m}.tmp.xlsx"
    )

    workbook.save(temporary)

    temporary.replace(filename)

    print("=" * 60)
    print("AYLIK GARANTI RAPORU OLUSTURULDU")
    print("TOPLAM CIHAZ:", len(rows))
    print("DOGRULANMIS:", len(verified))
    print("AKTIF:", len(active))
    print("GARANTISI BITMIS:", len(expired))
    print("0-30 GUN:", len(risk30))
    print("31-60 GUN:", len(risk60))
    print("61-90 GUN:", len(risk90))
    print("EXCEL DOSYASI:", filename)
    print("=" * 60)


if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print("RAPOR HATASI:", error)

        sys.exit(1)

