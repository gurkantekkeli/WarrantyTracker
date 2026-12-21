import os
import sys
import sqlite3
import subprocess
import threading
import queue
import json
import tkinter as tk
import ttkbootstrap as ttk

from pathlib import Path
from datetime import datetime, date
from tkinter import messagebox, filedialog
from collections import Counter
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

ROOT = (
    Path(r"C:\WarrantyTracker")
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
DB_PATH = ROOT / "data" / "warranty.db"
PYTHON = ROOT / "venv" / "Scripts" / "python.exe"

STATUS = {
    "ACTIVE": "Garantisi Aktif",
    "EXPIRING": "Bitmek Uzere",
    "EXPIRED": "Garantisi Bitmis",
    "NOT_CHECKED": "Sorgulanmadi",
    "UNDETERMINED": "Belirlenemedi",
    "REVIEW_REQUIRED": "Kontrol Edilmeli",
    "QUERY_ERROR": "Sorgulama Hatasi",
    "EXCLUDED": "Kapsam Disi",
    "NO_SERIAL": "Seri No Eksik",
    "NO_MANUFACTURER": "Marka Eksik"
}

COLORS = {
    "ACTIVE": "#15803d",
    "EXPIRING": "#ea580c",
    "EXPIRED": "#dc2626",
    "NOT_CHECKED": "#2563eb",
    "UNDETERMINED": "#9333ea",
    "REVIEW_REQUIRED": "#d97706",
    "QUERY_ERROR": "#dc2626",
    "EXCLUDED": "#64748b",
    "NO_SERIAL": "#d97706",
    "NO_MANUFACTURER": "#d97706"
}

COLUMNS = [
    "Demirbas No",
    "Marka",
    "Model",
    "Kategori",
    "Seri Numarasi",
    "Garanti Baslangic",
    "Garanti Bitis",
    "Garanti Durumu",
    "Kalan Gun",
    "Son Sorgulama",
    "Aciklama"
]


def connect_db():

    connection = sqlite3.connect(
        DB_PATH.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=10
    )

    connection.row_factory = sqlite3.Row

    return connection


def display_date(value):

    if not value:
        return "-"

    try:
        return datetime.fromisoformat(
            value
        ).strftime("%d.%m.%Y")

    except ValueError:
        return str(value)


def effective_status(row):

    status = row["warranty_status"]

    if status == "ACTIVE" and row["warranty_end"]:

        try:

            end = date.fromisoformat(row["warranty_end"])
            remaining = (end - date.today()).days

            if remaining < 0:
                return "EXPIRED"

            if remaining <= 30:
                return "EXPIRING"

        except ValueError:
            return "REVIEW_REQUIRED"

    return status


class WarrantyTracker:

    def __init__(self):

        self.app = ttk.Window(themename="flatly")

        self.app.title(
            "Warranty Tracker | WarrantyTracker"
        )

        self.app.geometry("1500x850")
        self.app.minsize(1050, 650)

        self.app.configure(background="#f1f5f9")

        try:
            self.app.state("zoomed")
        except tk.TclError:
            pass

        self.rows = []
        self.filtered_rows = []
        self.cards = {}
        self.buttons = []

        self.events = queue.Queue()
        self.running = False
        self.current_process = None
        self.current_engine = None
        self.stop_requested = threading.Event()
        self.history_start = 0
        self.initial_pending = 0
        self.selected_brands = []
        self.query_mode = False

        self.build_ui()
        self.refresh_data()

        self.app.after(200, self.poll_events)
        self.app.after(30000, self.auto_refresh)

        self.app.protocol(
            "WM_DELETE_WINDOW",
            self.close_app
        )


    def build_ui(self):

        header = tk.Frame(
            self.app,
            bg="#153454",
            height=85
        )

        header.pack(fill="x")
        header.pack_propagate(False)

        tk.Label(
            header,
            text="WARRANTY TRACKER",
            font=("Segoe UI", 23, "bold"),
            bg="#153454",
            fg="white"
        ).pack(anchor="w", padx=22, pady=(10, 0))

        tk.Label(
            header,
            text="WarrantyTracker | Bilgi Teknolojileri | Garanti Yonetim Sistemi",
            font=("Segoe UI", 11),
            bg="#153454",
            fg="#cbd5e1"
        ).pack(anchor="w", padx=24)

        main = tk.Frame(
            self.app,
            bg="#f1f5f9"
        )

        main.pack(
            fill="both",
            expand=True,
            padx=18,
            pady=12
        )

        stats = tk.Frame(main, bg="#f1f5f9")
        stats.pack(fill="x")

        definitions = [
            ("TOTAL", "Toplam Envanter", "#153454"),
            ("SCOPE", "Garanti Kapsami", "#153454"),
            ("NOT_CHECKED", "Sorgulama Bekleyen", "#2563eb"),
            ("ACTIVE", "Garantisi Aktif", "#15803d"),
            ("EXPIRING", "Bitmek Uzere", "#ea580c"),
            ("EXPIRED", "Garantisi Bitmis", "#dc2626"),
            ("UNDETERMINED", "Belirlenemedi", "#9333ea"),
            ("REVIEW_REQUIRED", "Kontrol Edilmeli", "#d97706"),
            ("QUERY_ERROR", "Sorgulama Hatasi", "#dc2626"),
            ("EXCLUDED", "Kapsam Disi", "#64748b"),
            ("NO_SERIAL", "Seri No Eksik", "#d97706"),
            ("NO_MANUFACTURER", "Marka Eksik", "#d97706")
        ]

        for column in range(6):
            stats.columnconfigure(column, weight=1)

        for index, (key, label, color) in enumerate(definitions):

            card = tk.Frame(
                stats,
                bg="white",
                highlightbackground="#dbe3ed",
                highlightthickness=1
            )

            card.grid(
                row=index // 6,
                column=index % 6,
                padx=5,
                pady=5,
                sticky="nsew"
            )

            tk.Label(
                card,
                text=label,
                bg="white",
                fg="#64748b",
                font=("Segoe UI", 10)
            ).pack(anchor="w", padx=12, pady=(10, 0))

            value = tk.Label(
                card,
                text="0",
                bg="white",
                fg=color,
                font=("Segoe UI", 24, "bold")
            )

            value.pack(anchor="w", padx=12, pady=(0, 10))

            self.cards[key] = value

        toolbar = ttk.Frame(main)
        toolbar.pack(fill="x", pady=12)

        actions = [
            ("Senkronize Et", self.run_sync, "primary"),
            ("HP Sorgula", self.run_hp, "primary"),
            ("Lenovo Sorgula", self.run_lenovo, "primary"),
            ("Dell Sorgula", self.run_dell, "primary"),
            ("Zebra Sorgula", self.run_zebra, "primary"),
            ("Tumunu Sorgula", self.run_all, "success"),
            ("Excel Raporu", self.export_excel, "success"),
            ("Ekrani Yenile", self.refresh_data, "secondary")
        ]

        for text, callback, style in actions:

            button = ttk.Button(
                toolbar,
                text=text,
                command=callback,
                bootstyle=style
            )

            button.pack(side="left", padx=5)
            self.buttons.append(button)

        self.stop_button = ttk.Button(
            toolbar,
            text="Sorgulamayi Durdur",
            command=self.stop_process,
            bootstyle="danger",
            state="disabled"
        )

        self.stop_button.pack(side="left", padx=5)

        ttk.Label(
            toolbar,
            text="MYSQL: GARANTI ENTEGRASYONU AKTIF",
            bootstyle="success",
            font=("Segoe UI", 11, "bold")
        ).pack(side="right", padx=10)

        progress_frame = ttk.Frame(main)

        progress_frame.pack(
            fill="x",
            padx=5,
            pady=(0, 10)
        )

        self.progress_title = ttk.Label(
            progress_frame,
            text="Sorgulama bekleniyor",
            font=("Segoe UI", 11, "bold")
        )

        self.progress_title.pack(anchor="w")

        self.progress_bar = ttk.Progressbar(
            progress_frame,
            mode="determinate",
            maximum=100,
            bootstyle="success-striped"
        )

        self.progress_bar.pack(
            fill="x",
            pady=5
        )

        self.progress_info = ttk.Label(
            progress_frame,
            text="Basarili: 0 | Hata: 0 | Kalan: 0"
        )

        self.progress_info.pack(anchor="w")

        self.tabs = ttk.Notebook(main)

        self.tabs.pack(
            fill="both",
            expand=True
        )

        self.devices_tab = ttk.Frame(self.tabs)
        self.history_tab = ttk.Frame(self.tabs)
        self.logs_tab = ttk.Frame(self.tabs)
        self.settings_tab = ttk.Frame(self.tabs)

        self.tabs.add(self.devices_tab, text="Cihazlar")
        self.tabs.add(self.history_tab, text="Sorgulama Gecmisi")
        self.tabs.add(self.logs_tab, text="Islem Kayitlari")
        self.tabs.add(self.settings_tab, text="Sistem Bilgileri")

        self.build_brand_status_tab()
        self.build_reports_tab()

        filters = ttk.Frame(self.devices_tab)
        filters.pack(fill="x", padx=10, pady=10)

        self.search = tk.StringVar()
        self.brand = tk.StringVar(value="Tum Markalar")
        self.category = tk.StringVar(value="Tum Kategoriler")
        self.status = tk.StringVar(value="Tum Durumlar")

        ttk.Label(filters, text="Ara:").pack(side="left")

        entry = ttk.Entry(
            filters,
            textvariable=self.search,
            width=30
        )

        entry.pack(side="left", padx=8)

        self.brand_box = ttk.Combobox(
            filters,
            textvariable=self.brand,
            state="readonly",
            width=18
        )

        self.brand_box.pack(side="left", padx=5)

        self.category_box = ttk.Combobox(
            filters,
            textvariable=self.category,
            state="readonly",
            width=20
        )

        self.category_box.pack(side="left", padx=5)

        self.status_box = ttk.Combobox(
            filters,
            textvariable=self.status,
            values=["Tum Durumlar"] + list(STATUS.values()),
            state="readonly",
            width=22
        )

        self.status_box.pack(side="left", padx=5)

        for variable in (
            self.search,
            self.brand,
            self.category,
            self.status
        ):

            variable.trace_add(
                "write",
                self.apply_filters
            )

        self.table = self.create_table(
            self.devices_tab,
            COLUMNS,
            [100, 100, 200, 130, 140, 115,
             115, 145, 80, 120, 300]
        )

        for key, color in COLORS.items():

            self.table.tag_configure(
                key,
                foreground=color
            )

        self.result_label = ttk.Label(
            self.devices_tab,
            text=""
        )

        self.result_label.pack(anchor="w", padx=10, pady=5)

        self.history = self.create_table(
            self.history_tab,
            [
                "Tarih",
                "Marka",
                "Seri Numarasi",
                "Sonuc",
                "Aciklama"
            ],
            [160, 100, 150, 130, 650]
        )

        self.logs = tk.Text(
            self.logs_tab,
            bg="#0f172a",
            fg="#86efac",
            insertbackground="white",
            font=("Consolas", 11),
            state="disabled"
        )

        self.logs.pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10
        )

        self.settings_info = ttk.Label(
            self.settings_tab,
            text="",
            font=("Segoe UI", 12),
            justify="left"
        )

        self.settings_info.pack(
            anchor="nw",
            padx=25,
            pady=25
        )

        self.footer = ttk.Label(
            main,
            text="Sistem baslatiliyor..."
        )

        self.footer.pack(
            fill="x",
            pady=(8, 0)
        )





    def build_reports_tab(self):

        self.reports_tab = ttk.Frame(self.tabs)

        self.tabs.add(
            self.reports_tab,
            text="E-Posta ve Raporlar"
        )

        scroll_area = ttk.Frame(self.reports_tab)

        scroll_area.pack(
            fill="both",
            expand=True
        )

        background = (
            ttk.Style().lookup("TFrame", "background")
            or "#ffffff"
        )

        self.report_canvas = tk.Canvas(
            scroll_area,
            background=background,
            highlightthickness=0,
            borderwidth=0
        )

        self.report_scrollbar = ttk.Scrollbar(
            scroll_area,
            orient="vertical",
            command=self.report_canvas.yview
        )

        self.report_scrollbar.pack(
            side="right",
            fill="y"
        )

        self.report_canvas.pack(
            side="left",
            fill="both",
            expand=True
        )

        self.report_canvas.configure(
            yscrollcommand=self.report_scrollbar.set
        )

        container = ttk.Frame(
            self.report_canvas,
            padding=20
        )

        self.report_canvas_window = (
            self.report_canvas.create_window(
                (0, 0),
                window=container,
                anchor="nw"
            )
        )

        def update_scroll_region(event=None):

            bounds = self.report_canvas.bbox("all")

            if bounds:

                self.report_canvas.configure(
                    scrollregion=bounds
                )

        def resize_report_canvas(event):

            self.report_canvas.itemconfigure(
                self.report_canvas_window,
                width=max(1, event.width)
            )

            update_scroll_region()

        container.bind(
            "<Configure>",
            update_scroll_region
        )

        self.report_canvas.bind(
            "<Configure>",
            resize_report_canvas
        )

        def scroll_report_page(event):

            if self.tabs.select() != str(self.reports_tab):
                return

            widget = self.app.winfo_containing(
                event.x_root,
                event.y_root
            )

            inside = False

            while widget is not None:

                if widget.winfo_class() in (
                    "Treeview",
                    "Text"
                ):
                    return

                if widget == self.report_canvas:
                    inside = True
                    break

                widget = getattr(
                    widget,
                    "master",
                    None
                )

            if not inside:
                return

            first, last = self.report_canvas.yview()

            if first <= 0 and last >= 1:
                return

            steps = int(-event.delta / 120)

            if steps == 0 and event.delta:
                steps = -1 if event.delta > 0 else 1

            self.report_canvas.yview_scroll(
                steps * 3,
                "units"
            )

            return "break"

        self.app.bind(
            "<MouseWheel>",
            scroll_report_page,
            add="+"
        )


        ttk.Label(
            container,
            text="E-Posta ve Rapor Yönetimi",
            font=("Segoe UI", 19, "bold")
        ).pack(anchor="w")

        self.report_recipient = tk.StringVar(
            value="Alıcı adresleri okunuyor..."
        )

        ttk.Label(
            container,
            textvariable=self.report_recipient,
            font=("Segoe UI", 11)
        ).pack(anchor="w", pady=(5, 15))

        cards = ttk.Frame(container)

        cards.pack(fill="x")

        cards.columnconfigure(0, weight=1)
        cards.columnconfigure(1, weight=1)

        self.report_vars = {}

        configs = [
            (
                "weekly",
                "Haftalık Garanti Raporu",
                "Her Pazartesi - 08:00"
            ),
            (
                "monthly",
                "Aylık Excel Raporu",
                "Her Ayın 1'i"
            )
        ]

        for column, (key, title, schedule) in enumerate(configs):

            card = ttk.Labelframe(
                cards,
                text=title,
                padding=15
            )

            card.grid(
                row=0,
                column=column,
                sticky="nsew",
                padx=5
            )

            ttk.Label(
                card,
                text=schedule,
                font=("Segoe UI", 11, "bold")
            ).pack(anchor="w", pady=(0, 10))

            self.report_vars[key] = {}

            for field, label in [
                ("state", "Görev durumu"),
                ("last_run", "Son çalışma"),
                ("last_send", "Son gönderim"),
                ("next_run", "Sonraki çalışma"),
                ("result", "Son görev sonucu")
            ]:

                variable = tk.StringVar(value="-")

                self.report_vars[key][field] = variable

                line = ttk.Frame(card)

                line.pack(fill="x", pady=3)

                ttk.Label(
                    line,
                    text=label + ":"
                ).pack(side="left")

                ttk.Label(
                    line,
                    textvariable=variable,
                    font=("Segoe UI", 10, "bold")
                ).pack(side="right")

            ttk.Button(
                card,
                text="Şimdi Rapor Gönder",
                bootstyle="primary",
                command=lambda k=key: self.start_report_task(k)
            ).pack(fill="x", pady=(15, 0))

            if key == "monthly":

                ttk.Button(
                    card,
                    text="Son Excel Raporunu Aç",
                    bootstyle="success-outline",
                    command=self.open_latest_report
                ).pack(fill="x", pady=(5, 0))

        toolbar = ttk.Frame(container)

        toolbar.pack(fill="x", pady=15)

        ttk.Label(
            toolbar,
            text="Gönderim Geçmişi",
            font=("Segoe UI", 13, "bold")
        ).pack(side="left")

        ttk.Button(
            toolbar,
            text="Durumu Yenile",
            bootstyle="info",
            command=self.refresh_report_status
        ).pack(side="right")

        table_frame = ttk.Frame(container)

        table_frame.pack(fill="both", expand=True)

        columns = (
            "date", "type", "period", "status"
        )

        self.report_tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            height=8
        )

        for key, title, width in [
            ("date", "Gönderim Tarihi", 210),
            ("type", "Rapor Türü", 220),
            ("period", "Dönem", 180),
            ("status", "Durum", 180)
        ]:

            self.report_tree.heading(key, text=title)

            self.report_tree.column(
                key,
                width=width,
                anchor="center"
            )

        scrollbar = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self.report_tree.yview
        )

        self.report_tree.configure(
            yscrollcommand=scrollbar.set
        )

        self.report_tree.pack(
            side="left",
            fill="both",
            expand=True
        )

        scrollbar.pack(side="right", fill="y")

        self.report_tree.tag_configure(
            "sent",
            foreground="#198754"
        )

        self.report_tree.tag_configure(
            "failed",
            foreground="#dc3545"
        )

        ttk.Label(
            container,
            text="Son İşlem Kayıtları",
            font=("Segoe UI", 11, "bold")
        ).pack(anchor="w", pady=(10, 3))

        self.report_log = tk.Text(
            container,
            height=6,
            wrap="word",
            font=("Consolas", 10),
            state="disabled"
        )

        self.report_log.pack(fill="x")

        self.report_message = tk.StringVar(
            value="Rapor sekmesi hazır."
        )

        ttk.Label(
            container,
            textvariable=self.report_message
        ).pack(anchor="w", pady=5)

        self.report_busy = False
        self.report_queue = queue.Queue()

        self.tabs.bind(
            "<<NotebookTabChanged>>",
            self.on_report_tab_selected,
            add="+"
        )


    def on_report_tab_selected(self, event=None):

        if self.tabs.select() == str(self.reports_tab):
            self.refresh_report_status()


    def report_powershell(self, script):

        import subprocess

        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding = "
                "[System.Text.Encoding]::UTF8; " + script
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=getattr(
                subprocess,
                "CREATE_NO_WINDOW",
                0
            )
        )

        if result.returncode != 0:

            raise RuntimeError(
                result.stderr.strip()
                or "PowerShell işlemi başarısız."
            )

        return result.stdout.strip()


    def read_report_data(self):

        import re

        snipe = Path(
            r"C:\xampp\htdocs\snipe-it"
        )

        history_dir = (
            snipe / "storage" / "app" /
            "warranty-tracker"
        )

        script = """
        $ErrorActionPreference = 'Stop'
        $names = @(
            'WarrantyTracker-DailyNotifications',
            'WarrantyTracker-MonthlyReport'
        )

        $rows = foreach ($name in $names) {
            try {
                $task = Get-ScheduledTask -TaskName $name
                $info = Get-ScheduledTaskInfo -TaskName $name

                [PSCustomObject]@{
                    name = $name
                    state = [string]$task.State
                    last_run = if ($info.LastRunTime.Year -gt 2000) {
                        $info.LastRunTime.ToString('dd.MM.yyyy HH:mm:ss')
                    } else { '-' }
                    next_run = if ($info.NextRunTime.Year -gt 2000) {
                        $info.NextRunTime.ToString('dd.MM.yyyy HH:mm:ss')
                    } else { '-' }
                    result = $info.LastTaskResult
                }
            }
            catch {
                [PSCustomObject]@{
                    name = $name
                    state = 'ERROR'
                    last_run = '-'
                    next_run = '-'
                    result = '-'
                }
            }
        }

        ConvertTo-Json -InputObject @($rows) -Compress
        """

        tasks = json.loads(
            self.report_powershell(script)
        )

        records = []
        recipients = []
        logs = []

        configs = [
            (
                "weekly",
                "Haftalık",
                "weekly_notification_*.json",
                "WarrantyTrackerNotify.php",
                "warranty_notifications.log"
            ),
            (
                "monthly",
                "Aylık Excel",
                "monthly_*.json",
                "WarrantyMonthlyReport.php",
                "monthly_report.log"
            )
        ]

        for key, label, pattern, php, logfile in configs:

            php_file = (
                snipe / "app" / "Console" /
                "Commands" / php
            )

            env_file = snipe / ".env"

            recipient = None

            if env_file.is_file():

                env_content = env_file.read_text(
                    encoding="utf-8-sig",
                    errors="replace"
                )

                match = re.search(
                    r"(?m)^\s*WARRANTY_REPORT_RECIPIENT\s*=\s*(.*)$",
                    env_content
                )

                if match:

                    recipient = match.group(1).strip()

                    recipient = recipient.strip("'\"")

            recipients.append(
                label + ": " + (
                    recipient or "Not configured"
                )
            )

            history_paths = (
                list(history_dir.glob(pattern))
                + list(history_dir.glob(
                    "manual_" + key + "_*.json"
                ))
            )

            for path in history_paths:

                try:

                    data = json.loads(
                        path.read_text(
                            encoding="utf-8-sig"
                        )
                    )

                    if not isinstance(data, dict):
                        continue

                    records.append({
                        "key": key,
                        "type": (
                            label + " (Manuel)"
                            if path.name.startswith("manual_")
                            else label + " (Otomatik)"
                        ),
                        "date": str(
                            data.get("sent_at")
                            or data.get("created_at")
                            or data.get("report_date")
                            or "-"
                        ),
                        "period": str(
                            data.get("week")
                            or data.get("period")
                            or path.stem
                        ),
                        "status": str(
                            data.get("status")
                            or "UNKNOWN"
                        ).upper()
                    })

                except Exception as error:

                    logs.append(
                        path.name + ": " + str(error)
                    )

            log_file = ROOT / "logs" / logfile

            if log_file.exists():

                raw = log_file.read_bytes()

                if raw.startswith(
                    (b"\xff\xfe", b"\xfe\xff")
                ):
                    content = raw.decode(
                        "utf-16",
                        errors="replace"
                    )
                else:
                    content = raw.decode(
                        "utf-8-sig",
                        errors="replace"
                    )

                logs.append("=== " + label + " ===")

                logs.extend(
                    content.splitlines()[-12:]
                )

        records.sort(
            key=lambda row: row["date"],
            reverse=True
        )

        return {
            "tasks": tasks,
            "records": records,
            "recipients": recipients,
            "logs": "\n".join(logs)
        }


    def refresh_report_status(self):

        import threading

        if self.report_busy:
            return

        self.report_busy = True

        self.report_message.set(
            "Görevler ve gönderim kayıtları okunuyor..."
        )

        def worker():

            try:

                self.report_queue.put(
                    ("data", self.read_report_data())
                )

            except Exception as error:

                self.report_queue.put(
                    ("error", str(error))
                )

        threading.Thread(
            target=worker,
            daemon=True
        ).start()

        self.app.after(
            200,
            self.poll_report_result
        )


    def poll_report_result(self):

        try:

            kind, result = (
                self.report_queue.get_nowait()
            )

        except queue.Empty:

            self.app.after(
                200,
                self.poll_report_result
            )

            return

        self.report_busy = False

        if kind == "error":

            self.report_message.set(
                "Hata: " + result
            )

            return

        if kind == "sent":

            self.report_message.set(
                result + " SMTP sunucusuna iletildi."
            )

            messagebox.showinfo(
                "G\u00f6nderim Ba\u015far\u0131l\u0131",
                result + " SMTP sunucusuna iletildi.\n\n"
                "G\u00f6nderim ge\u00e7mi\u015fi g\u00fcncelleniyor."
            )

            self.refresh_report_status()

            return

        self.render_report_data(result)


    def render_report_data(self, data):

        task_keys = {
            "WarrantyTracker-DailyNotifications": "weekly",
            "WarrantyTracker-MonthlyReport": "monthly"
        }

        state_names = {
            "Ready": "HAZIR",
            "Running": "ÇALIŞIYOR",
            "Disabled": "DEVRE DIŞI",
            "ERROR": "OKUNAMADI"
        }

        for task in data["tasks"]:

            key = task_keys.get(task["name"])

            if not key:
                continue

            variables = self.report_vars[key]

            variables["state"].set(
                state_names.get(
                    task["state"],
                    task["state"]
                )
            )

            variables["last_run"].set(
                task["last_run"]
            )

            variables["next_run"].set(
                task["next_run"]
            )

            code = task["result"]

            variables["result"].set(
                "Başarılı (0)"
                if str(code) == "0"
                else str(code)
            )

            sent = [
                row for row in data["records"]
                if row["key"] == key
                and row["status"] == "SENT"
            ]

            variables["last_send"].set(
                sent[0]["date"]
                if sent else "Kayıt bulunamadı"
            )

        self.report_recipient.set(
            " | ".join(data["recipients"])
            or "Alıcı adresi okunamadı."
        )

        for item in self.report_tree.get_children():

            self.report_tree.delete(item)

        for row in data["records"]:

            status = row["status"]

            self.report_tree.insert(
                "",
                "end",
                values=(
                    row["date"],
                    row["type"],
                    row["period"],
                    "SMTP'ye iletildi"
                    if status == "SENT"
                    else status
                ),
                tags=(
                    "sent" if status == "SENT"
                    else "failed"
                    if status in ("FAILED", "ERROR")
                    else "",
                )
            )

        self.report_log.configure(state="normal")

        self.report_log.delete("1.0", "end")

        self.report_log.insert(
            "end",
            data["logs"]
        )

        self.report_log.configure(state="disabled")

        self.report_message.set(
            "Son güncelleme: "
            + datetime.now().strftime(
                "%d.%m.%Y %H:%M:%S"
            )
        )



    def start_report_task(self, key):

        import threading
        import subprocess

        if self.report_busy:

            messagebox.showwarning(
                "Raporlar",
                "Ba\u015fka bir rapor i\u015flemi devam ediyor."
            )

            return

        if getattr(self, "running", False):

            messagebox.showwarning(
                "Raporlar",
                "Garanti sorgulamas\u0131n\u0131n "
                "bitmesini bekleyin."
            )

            return

        scripts = {
            "weekly": "warranty_notifications.ps1",
            "monthly": "monthly_report_task.ps1"
        }

        title = (
            "Haftal\u0131k garanti raporu"
            if key == "weekly"
            else "Ayl\u0131k Excel raporu"
        )

        if not messagebox.askyesno(
            "Manuel Rapor G\u00f6nderimi",
            title + " \u015fimdi g\u00f6nderilsin mi?\n\n"
            "Bu i\u015flem yeni bir e-posta g\u00f6nderecektir.\n"
            "Otomatik g\u00f6nderim takvimi de\u011fi\u015fmeyecektir."
        ):
            return

        self.report_busy = True

        self.report_message.set(
            title + " haz\u0131rlan\u0131yor..."
        )

        def worker():

            try:

                script = ROOT / scripts[key]

                result = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(script),
                        "-Manual"
                    ],
                    cwd=str(ROOT),
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(
                        subprocess,
                        "CREATE_NO_WINDOW",
                        0
                    )
                )

                output = result.stdout + "\n" + result.stderr

                if result.returncode != 0:

                    raise RuntimeError(
                        output.strip()[-1500:]
                        or "Rapor gonderilemedi. Loglari kontrol edin."
                    )

                if "SMTP SUNUCUSUNA ILETILDI" not in output:

                    raise RuntimeError(
                        "SMTP sonucu dogrulanamadi. "
                        "Gonderim gecmisini ve loglari kontrol edin."
                    )

                self.report_queue.put(
                    ("sent", title)
                )

            except Exception as error:

                self.report_queue.put(
                    ("error", str(error))
                )

        threading.Thread(
            target=worker,
            daemon=True
        ).start()

        self.app.after(
            200,
            self.poll_report_result
        )


    def open_latest_report(self):

        import os

        reports = ROOT / "reports"

        files = sorted(
            reports.glob(
                "WarrantyTracker_Garanti_Raporu_*.xlsx"
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True
        )

        if not files:

            messagebox.showwarning(
                "Excel Raporu",
                "Aylık Excel raporu bulunamadı."
            )

            return

        try:

            os.startfile(str(files[0]))

        except Exception as error:

            messagebox.showerror(
                "Excel Raporu",
                str(error)
            )


    def build_brand_status_tab(self):

        self.brand_status_tab = ttk.Frame(self.tabs)

        self.tabs.add(
            self.brand_status_tab,
            text="Marka Durumlar\u0131"
        )

        container = ttk.Frame(
            self.brand_status_tab,
            padding=20
        )

        container.pack(
            fill="both",
            expand=True
        )

        header = ttk.Frame(container)

        header.pack(
            fill="x",
            pady=(0, 15)
        )

        ttk.Label(
            header,
            text="MARKA SORGULAMA Y\u00d6NET\u0130M\u0130",
            font=("Segoe UI", 20, "bold")
        ).pack(side="left")

        ttk.Button(
            header,
            text="Durumlar\u0131 Yenile",
            command=self.refresh_brand_status,
            bootstyle="primary"
        ).pack(side="right")

        ttk.Label(
            container,
            text=(
                "Manuel ve haftal\u0131k sorgulamalar "
                "ortak marka kontrol sistemini kullan\u0131r."
            ),
            font=("Segoe UI", 11)
        ).pack(
            anchor="w",
            pady=(0, 15)
        )

        cards = ttk.Frame(container)

        cards.pack(
            fill="x",
            pady=(0, 15)
        )

        for column in range(4):

            cards.columnconfigure(
                column,
                weight=1,
                uniform="brand_cards"
            )

        self.brand_status_widgets = {}
        self.brand_action_buttons = {}
        self.brand_detail_buttons = {}

        for index, brand in enumerate(
            ("HP", "Lenovo", "Dell", "Zebra")
        ):

            frame = tk.Frame(
                cards,
                bg="white",
                highlightbackground="#dbe3ed",
                highlightthickness=1,
                padx=18,
                pady=18
            )

            frame.grid(
                row=0,
                column=index,
                sticky="nsew",
                padx=6,
                pady=5
            )

            frame.columnconfigure(0, weight=1)

            tk.Label(
                frame,
                text=brand,
                font=("Segoe UI", 20, "bold"),
                bg="white",
                fg="#153454"
            ).grid(
                row=0,
                column=0,
                sticky="w"
            )

            ttk.Separator(
                frame,
                orient="horizontal"
            ).grid(
                row=1,
                column=0,
                sticky="ew",
                pady=12
            )

            status = ttk.Label(
                frame,
                text="Kontrol ediliyor...",
                font=("Segoe UI", 16, "bold"),
                background="white"
            )

            status.grid(
                row=2,
                column=0,
                sticky="w",
                pady=(0, 15)
            )

            tk.Label(
                frame,
                text="Durum A\u00e7\u0131klamas\u0131",
                font=("Segoe UI", 10, "bold"),
                bg="white",
                fg="#64748b"
            ).grid(
                row=3,
                column=0,
                sticky="w"
            )

            reason = tk.Label(
                frame,
                text="",
                font=("Segoe UI", 11),
                bg="white",
                fg="#334155",
                wraplength=260,
                justify="left",
                anchor="nw",
                height=3
            )

            reason.grid(
                row=4,
                column=0,
                sticky="ew",
                pady=(5, 10)
            )

            tk.Label(
                frame,
                text="Bekleme Durumu",
                font=("Segoe UI", 10, "bold"),
                bg="white",
                fg="#64748b"
            ).grid(
                row=5,
                column=0,
                sticky="w"
            )

            resume = tk.Label(
                frame,
                text="",
                font=("Segoe UI", 10),
                bg="white",
                fg="#334155",
                wraplength=260,
                justify="left",
                anchor="nw",
                height=3
            )

            resume.grid(
                row=6,
                column=0,
                sticky="ew",
                pady=(5, 10)
            )

            detail_button = ttk.Button(
                frame,
                text="Hata Detay\u0131",
                command=lambda b=brand:
                    self.show_brand_error_detail(b),
                bootstyle="secondary-outline"
            )

            detail_button.grid(
                row=7,
                column=0,
                sticky="ew",
                pady=(5, 8)
            )

            action_button = ttk.Button(
                frame,
                text="Kontrol Et / Etkinle\u015ftir",
                command=lambda b=brand:
                    self.review_brand_status(b),
                bootstyle="primary"
            )

            action_button.grid(
                row=8,
                column=0,
                sticky="ew",
                pady=(0, 5)
            )

            self.brand_status_widgets[brand] = (
                status,
                reason,
                resume
            )

            self.brand_action_buttons[brand] = (
                action_button
            )

            self.brand_detail_buttons[brand] = (
                detail_button
            )

            def adjust_width(event, r=reason, s=resume):

                width = max(120, event.width - 42)

                r.configure(wraplength=width)
                s.configure(wraplength=width)

            frame.bind(
                "<Configure>",
                adjust_width
            )

        self.refresh_brand_status()


    def summarize_brand_error(self, reason):

        text = str(reason or "")
        value = text.casefold()

        if (
            "429" in value
            and (
                "http" in value
                or "too many requests" in value
            )
        ) or "too many requests" in value:

            return "HTTP 429 - Sorgulama limiti."

        if "403" in value and (
            "http" in value
            or "forbidden" in value
        ):

            return "HTTP 403 - Eri\u015fim engeli."

        if "access denied" in value:

            return "Eri\u015fim engellendi (Access Denied)."

        if "captcha" in value or "verify you are human" in value:

            return "G\u00fcvenlik do\u011frulamas\u0131 gerekli."

        if "503" in value and "http" in value:

            return "HTTP 503 - Sunucu kullan\u0131lam\u0131yor."

        if (
            "element is not enabled" in value
            or "button disabled" in value
        ):

            return "G\u00f6nder butonu aktif olmad\u0131."

        if "timeout" in value or "zaman asimi" in value:

            return "Sorgulama zaman a\u015f\u0131m\u0131."

        if "odaklanamadi" in value:

            return "Taray\u0131c\u0131 penceresi odaklanamad\u0131."

        if "seri numarasi dogrulanamadi" in value:

            return "Seri numaras\u0131 do\u011frulanamad\u0131."

        for line in reversed(text.splitlines()):

            line = line.strip()

            if line.upper().startswith((
                "HATA:",
                "ACIKLAMA",
                "SORGU BASARISIZ:"
            )):

                return line[:100]

        return (
            "Sorgulama beklemede. "
            "Hata detay\u0131n\u0131 inceleyin."
        )


    def get_brand_error_detail(self, brand):

        import sqlite3

        db = ROOT / "data" / "brand_control.db"

        if not db.exists():
            return ""

        connection = sqlite3.connect(
            db.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=5
        )

        try:

            row = connection.execute(
                """
                SELECT reason
                FROM brand_status
                WHERE LOWER(brand) = ?
                """,
                (brand.casefold(),)
            ).fetchone()

            return str(row[0] or "") if row else ""

        finally:

            connection.close()


    def show_brand_error_detail(self, brand):

        try:

            detail = self.get_brand_error_detail(brand)

        except Exception as error:

            messagebox.showerror(
                "Hata Detayi",
                str(error)
            )

            return

        window = tk.Toplevel(self.app)

        window.title(
            brand + " - Hata Detay\u0131"
        )

        window.geometry("850x520")
        window.minsize(550, 350)
        window.transient(self.app)

        container = ttk.Frame(
            window,
            padding=15
        )

        container.pack(
            fill="both",
            expand=True
        )

        ttk.Label(
            container,
            text=brand + " | Sorgulama Hata Kayd\u0131",
            font=("Segoe UI", 16, "bold")
        ).pack(
            anchor="w",
            pady=(0, 12)
        )

        body = ttk.Frame(container)

        body.pack(
            fill="both",
            expand=True
        )

        scrollbar = ttk.Scrollbar(
            body,
            orient="vertical"
        )

        scrollbar.pack(
            side="right",
            fill="y"
        )

        text = tk.Text(
            body,
            wrap="word",
            font=("Consolas", 10),
            yscrollcommand=scrollbar.set
        )

        text.pack(
            side="left",
            fill="both",
            expand=True
        )

        scrollbar.configure(
            command=text.yview
        )

        text.insert(
            "1.0",
            detail or "Kay\u0131tl\u0131 hata bulunmuyor."
        )

        text.configure(state="disabled")

        buttons = ttk.Frame(container)

        buttons.pack(
            fill="x",
            pady=(12, 0)
        )

        def copy_detail():

            window.clipboard_clear()
            window.clipboard_append(detail)

        ttk.Button(
            buttons,
            text="Kopyala",
            command=copy_detail,
            bootstyle="secondary-outline"
        ).pack(side="left")

        ttk.Button(
            buttons,
            text="Kapat",
            command=window.destroy,
            bootstyle="primary"
        ).pack(side="right")



    def review_brand_status(self, brand):

        from brand_control import (
            get_brand_status,
            resume_brand_manually
        )

        try:

            if self.running:

                messagebox.showinfo(
                    "Islem Devam Ediyor",
                    "Mevcut sorgulamanin bitmesini bekleyin."
                )

                return

            info = get_brand_status(brand)

            if info["status"] == "ACTIVE":

                messagebox.showinfo(
                    "Marka Durumu",
                    f"{brand}: AKTIF"
                )

                return

            if info.get("resume_at"):

                resume = datetime.fromisoformat(
                    info["resume_at"]
                ).astimezone()

                if datetime.now().astimezone() < resume:

                    messagebox.showinfo(
                        "Gecici Bekleme",
                        f"{brand} gecici beklemede.\n\n"
                        "Otomatik etkinlesme: "
                        + resume.strftime(
                            "%d.%m.%Y %H:%M:%S"
                        )
                    )

                    return

            if not messagebox.askyesno(
                "Markayi Etkinlestir",
                f"{brand} icin erisim sorunu giderildi mi?\n\n"
                "Marka yeniden etkinlestirilsin mi?"
            ):
                return

            resume_brand_manually(brand)

            self.append_log(
                f"{brand}: MANUEL OLARAK ETKINLESTIRILDI."
            )

            messagebox.showinfo(
                "Marka Durumu",
                f"{brand}: AKTIF"
            )

        except Exception as error:

            messagebox.showerror(
                "Marka Kontrol Hatasi",
                str(error)
            )

        finally:

            self.refresh_brand_status()






    def refresh_brand_status(self):

        from brand_control import get_brand_status

        for brand, widgets in (
            self.brand_status_widgets.items()
        ):

            status, reason, resume = widgets

            action = self.brand_action_buttons[brand]
            detail = self.brand_detail_buttons[brand]

            try:

                info = get_brand_status(brand)

                raw_reason = self.get_brand_error_detail(
                    brand
                )

                detail.configure(
                    state="normal" if raw_reason
                    else "disabled"
                )

                if info["status"] == "ACTIVE":

                    status.configure(
                        text="AKT\u0130F",
                        bootstyle="success"
                    )

                    reason.configure(
                        text="Sorgulamaya haz\u0131r."
                    )

                    resume.configure(
                        text="Bekleme k\u0131s\u0131tlamas\u0131 yok."
                    )

                    action.configure(
                        state="disabled"
                    )

                else:

                    status.configure(
                        text="BEKLEMEDE",
                        bootstyle="warning"
                    )

                    reason.configure(
                        text=self.summarize_brand_error(
                            raw_reason or info.get("reason")
                        )
                    )

                    resume_at = info.get("resume_at")

                    if resume_at:

                        local_time = datetime.fromisoformat(
                            resume_at
                        ).astimezone()

                        resume.configure(
                            text=(
                                "Otomatik etkinle\u015fme:\n"
                                + local_time.strftime(
                                    "%d.%m.%Y %H:%M:%S"
                                )
                            )
                        )

                    else:

                        resume.configure(
                            text=(
                                "Eri\u015fim sorunu giderildikten "
                                "sonra y\u00f6netici kontrol\u00fc gerekli."
                            )
                        )

                    action.configure(
                        state="normal"
                    )

            except Exception as error:

                status.configure(
                    text="KONTROL HATASI",
                    bootstyle="danger"
                )

                reason.configure(
                    text=str(error)[:100]
                )

                resume.configure(
                    text="Marka durumu do\u011frulanamad\u0131."
                )

                action.configure(
                    state="disabled"
                )


    def auto_refresh_brand_status(self):

        self.refresh_brand_status()

        self.app.after(
            30000,
            self.auto_refresh_brand_status
        )


    def create_table(self, parent, columns, widths):

        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, padx=10, pady=5)

        ids = [f"col{i}" for i in range(len(columns))]

        tree = ttk.Treeview(
            frame,
            columns=ids,
            show="headings",
            selectmode="browse"
        )

        vertical = ttk.Scrollbar(
            frame,
            orient="vertical",
            command=tree.yview
        )

        horizontal = ttk.Scrollbar(
            frame,
            orient="horizontal",
            command=tree.xview
        )

        tree.configure(
            yscrollcommand=vertical.set,
            xscrollcommand=horizontal.set
        )

        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")

        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        for key, title, width in zip(ids, columns, widths):

            tree.heading(key, text=title)

            tree.column(
                key,
                width=width,
                minwidth=60,
                stretch=False
            )

        return tree


    def refresh_data(self):

        try:

            connection = connect_db()

            try:

                self.rows = [
                    dict(row)
                    for row in connection.execute("""
                        SELECT
                            a.asset_id,
                            a.asset_tag,
                            a.manufacturer,
                            a.model,
                            a.category,
                            a.serial_number,
                            w.warranty_start,
                            w.warranty_end,
                            w.warranty_status,
                            w.last_checked,
                            w.error_message
                        FROM assets a
                        INNER JOIN warranties w
                            ON a.asset_id = w.asset_id
                        WHERE a.is_active = 1
                        ORDER BY a.asset_id
                    """)
                ]

                history = connection.execute("""
                    SELECT
                        created_at,
                        manufacturer,
                        serial_number,
                        query_status,
                        message
                    FROM query_history
                    WHERE EXISTS (
                        SELECT 1
                        FROM assets a
                        WHERE a.asset_id =
                            query_history.asset_id
                          AND a.is_active = 1
                          AND a.category IN ('Masaüstü', 'Monitör', 'Notebook')
                    )
                    ORDER BY id DESC
                    LIMIT 1000
                """).fetchall()

                sync = connection.execute("""
                    SELECT setting_value
                    FROM settings
                    WHERE setting_key = 'last_sync'
                """).fetchone()

            finally:
                connection.close()

            counts = Counter(
                effective_status(row)
                for row in self.rows
            )

            counts["TOTAL"] = len(self.rows)

            counts["SCOPE"] = (
                len(self.rows)
                - counts["EXCLUDED"]
                - counts["NO_SERIAL"]
                - counts["NO_MANUFACTURER"]
            )

            for key, widget in self.cards.items():

                widget.configure(
                    text=f"{counts[key]:,}".replace(",", ".")
                )

            brands = ["Tum Markalar"] + sorted({
                row["manufacturer"]
                for row in self.rows
                if row["manufacturer"]
            })

            categories = ["Tum Kategoriler"] + sorted({
                row["category"]
                for row in self.rows
                if row["category"]
            })

            self.brand_box.configure(values=brands)
            self.category_box.configure(values=categories)

            if self.brand.get() not in brands:
                self.brand.set(brands[0])

            if self.category.get() not in categories:
                self.category.set(categories[0])

            self.apply_filters()

            self.history.delete(
                *self.history.get_children()
            )

            for row in history:

                self.history.insert(
                    "",
                    "end",
                    values=[
                        str(value or "-")
                        for value in row
                    ]
                )

            last_sync = sync[0] if sync else "-"

            self.settings_info.configure(
                text=(
                    "MYSQL BAGLANTISI\n\n"
                    "Sunucu: 127.0.0.1:3306\n"
                    "Veritabani: snipeit\n"
                    "Kullanici: warranty_reader\n"
                    "Yetki: Envanter salt okunur / SELECT\n"
                    "Aktarim kullanicisi: warranty_writer\n"
                    "Yetki: Sadece garanti kolonlari\n\n"
                    "YEREL VERITABANI\n\n"
                    f"{DB_PATH}\n\n"
                    "Otomatik senkronizasyon: Pazar 04:00\n"
                    "Yeni cihaz sorgulamasi: Haftalik\n"
                    "MySQL garanti aktarimi: Otomatik\n"
                    f"Son senkronizasyon: {last_sync}\n\n"
                    "HP: Masaustu, Monitor ve Notebook\n"
                    "Dell: Windows UI Automation motoru\n"
                    "Lenovo: Dogrudan garanti sorgulama hazir\n\n"
                    "Aylik e-posta: Her ayin 1'i 08:00"
                )
            )

            self.footer.configure(
                text=(
                    f"Son senkronizasyon: {last_sync}"
                    f"    |    Ekran yenileme: "
                    f"{datetime.now():%H:%M:%S}"
                )
            )

        except Exception as error:

            self.footer.configure(
                text=f"Veri okuma hatasi: {error}"
            )


    def row_values(self, row):

        status = effective_status(row)
        remaining = "-"

        if row["warranty_end"] and status in {
            "ACTIVE", "EXPIRING", "EXPIRED"
        }:

            try:

                end = date.fromisoformat(
                    row["warranty_end"]
                )

                remaining = max(
                    0,
                    (end - date.today()).days
                )

            except ValueError:
                pass

        return [
            row["asset_tag"] or "-",
            row["manufacturer"] or "-",
            row["model"] or "-",
            row["category"] or "-",
            row["serial_number"] or "-",
            display_date(row["warranty_start"]),
            display_date(row["warranty_end"]),
            STATUS.get(status, status),
            remaining,
            display_date(row["last_checked"]),
            row["error_message"] or "-"
        ]


    def apply_filters(self, *args):

        search = self.search.get().strip().casefold()
        brand = self.brand.get()
        category = self.category.get()
        status = self.status.get()

        filtered = []

        for row in self.rows:

            if brand != "Tum Markalar":
                if row["manufacturer"] != brand:
                    continue

            if category != "Tum Kategoriler":
                if row["category"] != category:
                    continue

            current_status = effective_status(row)

            if status != "Tum Durumlar":
                if STATUS.get(current_status) != status:
                    continue

            searchable = " ".join(
                str(row.get(key) or "")
                for key in [
                    "asset_tag",
                    "serial_number",
                    "model",
                    "manufacturer"
                ]
            ).casefold()

            if search and search not in searchable:
                continue

            filtered.append(row)

        self.filtered_rows = filtered

        self.table.delete(
            *self.table.get_children()
        )

        for row in filtered:

            self.table.insert(
                "",
                "end",
                values=self.row_values(row),
                tags=(effective_status(row),)
            )

        self.result_label.configure(
            text=(
                f"Gosterilen cihaz: {len(filtered)}"
                f" / {len(self.rows)}"
            )
        )


    def append_log(self, text):

        self.logs.configure(state="normal")

        self.logs.insert("end", text + "\n")
        self.logs.see("end")

        self.logs.configure(state="disabled")



    def sync_mysql_warranties(self):

        self.events.put(
            ("log", "=" * 60)
        )

        self.events.put(
            ("log", "SNIPE-IT MYSQL GARANTI AKTARIMI BASLADI")
        )

        script = ROOT / "sync_warranty_to_mysql.ps1"

        if not script.exists():

            self.events.put(
                ("log", "MYSQL aktarim dosyasi bulunamadi.")
            )

            return 1

        env = os.environ.copy()

        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"

        try:

            process = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-Apply"
                ],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            for line in process.stdout:

                self.events.put(
                    ("log", line.rstrip())
                )

            code = process.wait()

            if code == 0:

                self.events.put(
                    ("log", "SNIPE-IT GARANTI BILGILERI GUNCELLENDI")
                )

            else:

                self.events.put(
                    ("log", "SNIPE-IT GARANTI AKTARIMI BASARISIZ")
                )

            return code

        except Exception as error:

            self.events.put(
                ("log", "MYSQL AKTARIM HATASI: " + str(error))
            )

            return 1


    def guarded_query_worker(self, worker):

        from query_lock import QueryLock

        lock = QueryLock()

        try:

            acquired = lock.acquire()

        except Exception as error:

            self.events.put((
                "log",
                "ORTAK KILIT HATASI: " + str(error)
            ))

            self.events.put(("done", 1))
            return

        if not acquired:

            self.events.put((
                "log",
                "BASKA BIR GARANTI SORGULAMASI DEVAM EDIYOR."
            ))

            self.events.put((
                "log",
                "MEVCUT ISLEM BASLATILMADI."
            ))

            self.events.put(("done", 1))
            return

        try:

            self.events.put((
                "log",
                "ORTAK SORGULAMA KILIDI ALINDI."
            ))

            worker()

        finally:

            try:

                lock.release()

                self.events.put((
                    "log",
                    "ORTAK SORGULAMA KILIDI KALDIRILDI."
                ))

            except Exception as error:

                self.events.put((
                    "log",
                    "KILIT KALDIRMA HATASI: " + str(error)
                ))


    def start_process(self, command, title, brand=None, sync_mysql=True, zebra=False):

        if self.running:

            messagebox.showinfo(
                "Islem",
                "Bir islem zaten devam ediyor."
            )

            return

        self.running = True

        for button in self.buttons:
            button.configure(state="disabled")

        if zebra:
            from uuid import uuid4

            self.zebra_stop_file = ROOT / f".zebra-stop-{uuid4().hex}"
            command = [*command, "-StopFile", str(self.zebra_stop_file)]
            self.zebra_stop_pending = False
            self.progress_title.configure(text="Zebra kuyrugu hazirlaniyor...")
            self.progress_bar.configure(maximum=1, value=0)
            self.progress_info.configure(text="Basarili: 0 | Hata: 0 | Kalan: 0")
            self.stop_button.configure(state="normal")

        self.tabs.select(self.logs_tab)

        self.append_log("=" * 60)

        self.append_log(
            f"{datetime.now():%d.%m.%Y %H:%M:%S} - {title}"
        )

        def worker():

            try:

                env = os.environ.copy()

                env["PYTHONIOENCODING"] = "utf-8"
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(
                    ROOT / "browsers"
                )

                if brand:

                    from brand_control import get_brand_status
                    from retry_devices import prepare_retry_devices

                    if get_brand_status(brand)["status"] != "ACTIVE":

                        self.events.put((
                            "log",
                            f"{brand}: MARKA BEKLEMEDE."
                        ))

                        self.events.put(("done", 1))
                        return

                    result = prepare_retry_devices([brand])

                    prepared = result.get(
                        brand.casefold(), {}
                    ).get("prepared", 0)

                    self.events.put((
                        "log",
                        f"{brand}: YENIDEN SORGULANACAK "
                        f"HATALI CIHAZ: {prepared}"
                    ))

                process = subprocess.Popen(
                    command,
                    cwd=str(ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )

                from brand_control import classify_error

                single_query_access_block = False

                total = successful = failed = 0
                current_pending = False
                for line in process.stdout:
                    if zebra:
                        output = line.strip()
                        if output.startswith("ZEBRA_QUEUE_TOTAL "):
                            total = int(output.split()[-1])
                        elif output.startswith("Demirbas "):
                            current_pending = True
                        elif output == "ZEBRA GARANTI KAYDI BASARILI":
                            successful += 1
                            current_pending = False
                        elif output.startswith("ATLANDI |"):
                            failed += 1
                            current_pending = False
                        else:
                            output = None

                        if output is not None:
                            self.events.put(("zebra_progress", (total, successful, failed)))


                    self.events.put(
                        ("log", line.rstrip())
                    )

                    if brand and classify_error(line)["type"] != "DEVICE_ERROR":

                        single_query_access_block = True

                        if process.poll() is None:
                            process.terminate()

                        break

                code = process.wait()
                if zebra and code != 0 and current_pending:
                    failed += 1
                    self.events.put(("zebra_progress", (total, successful, failed)))


                if brand and single_query_access_block:

                    self.persist_brand_pause(
                        brand,
                        line.strip()[:4000]
                    )

                    self.events.put((
                        "log",
                        f"{brand}: ERISIM ENGELI. "
                        "MARKA KALICI OLARAK DURDURULDU."
                    ))

                    code = 1

                if sync_mysql:
                    mysql_code = self.sync_mysql_warranties()
                    if code == 0 and mysql_code != 0:
                        code = mysql_code

                self.events.put(
                    ("done", code)
                )

            except Exception as error:

                self.events.put(
                    ("log", str(error))
                )

                self.events.put(
                    ("done", 1)
                )

        threading.Thread(
            target=self.guarded_query_worker,
            args=(worker,),
            daemon=True
        ).start()


    def poll_events(self):

        try:

            while True:

                event, value = self.events.get_nowait()

                if event == "log":

                    self.append_log(value)

                elif event == "engine":

                    self.progress_title.configure(
                        text=f"{value} garanti sorgulaniyor..."
                    )

                elif event == "zebra_progress":
                    total, successful, failed = value
                    processed = successful + failed
                    self.progress_bar.configure(maximum=max(total, 1), value=processed)
                    self.progress_info.configure(
                        text=f"Basarili: {successful} | Hata: {failed} | Kalan: {max(0, total - processed)}"
                    )
                    if not self.zebra_stop_pending:
                        self.progress_title.configure(text="Zebra garanti sorgulaniyor...")

                elif event == "done":

                    self.running = False

                    stop_file = getattr(self, "zebra_stop_file", None)
                    if stop_file is not None:
                        try:
                            stop_file.unlink(missing_ok=True)
                        except OSError as error:
                            self.append_log(f"Zebra durdurma dosyasi temizlenemedi: {error}")
                        self.zebra_stop_file = None
                        self.stop_button.configure(state="disabled")
                        if value == 2:
                            title = "Zebra sorgulamasi durduruldu"
                        elif value == 0:
                            title = "Zebra sorgulamasi tamamlandi"
                        else:
                            title = "Zebra sorgulamasi hata ile sonlandi"
                        self.progress_title.configure(text=title)

                    if self.query_mode:

                        self.update_query_progress()

                        if self.stop_requested.is_set():

                            final_status = "Sorgulama durduruldu"

                        elif value == 0:

                            final_status = "Sorgulama oturumu tamamlandi - kayitlari kontrol edin"

                        else:

                            final_status = "Sorgulama hata ile sonlandi"

                        self.progress_title.configure(
                            text=final_status
                        )

                        self.query_mode = False

                        self.stop_button.configure(
                            state="disabled"
                        )

                    self.append_log(
                        f"Islem tamamlandi. Sonuc kodu: {value}"
                    )

                    for button in self.buttons:
                        button.configure(state="normal")

                    self.refresh_data()

        except queue.Empty:
            pass

        self.app.after(200, self.poll_events)


    def run_sync(self):

        self.start_process(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ROOT / "auto_sync.ps1")
            ],
            "Envanter Senkronizasyonu"
        )



    def get_paused_brands(self):

        from brand_control import get_paused_brands

        return get_paused_brands()


    def persist_brand_pause(self, brand, reason):

        from brand_control import (
            handle_error,
            pause_brand
        )

        result = handle_error(brand, reason)

        if result["type"] == "DEVICE_ERROR":

            pause_brand(
                brand,
                reason,
                minutes=None
            )

        return result


    def check_brand_access(self, brand):

        try:

            paused = self.get_paused_brands()

        except Exception as error:

            messagebox.showerror(
                "Marka Kontrol Hatasi",
                str(error)
            )

            return False

        information = paused.get(brand.casefold())

        if information is None:

            return True

        reason = information.get(
            "reason",
            "Marka sorgulamasi beklemeye alindi."
        )

        messagebox.showwarning(
            "Marka Sorgulamasi Beklemede",
            f"{brand} sorgulamasi durdurulmustur.\n\n"
            f"Neden: {reason}"
        )

        return False




    def run_lenovo(self):

        import re
        from urllib.parse import quote

        if self.running:

            messagebox.showinfo(
                "Lenovo",
                "Bir sorgulama zaten devam ediyor."
            )
            return

        connection = connect_db()

        try:

            rows = connection.execute("""
                SELECT
                    a.asset_id,
                    a.asset_tag,
                    a.model,
                    a.serial_number
                FROM assets a
                JOIN warranties w
                    ON a.asset_id = w.asset_id
                WHERE a.is_active = 1
                  AND LOWER(TRIM(a.manufacturer)) = 'lenovo'
                  AND w.warranty_status = 'NOT_CHECKED'
                  AND TRIM(COALESCE(a.serial_number, '')) <> ''
                  AND (
                      w.next_check IS NULL
                      OR datetime(w.next_check) <= datetime('now')
                  )
                ORDER BY a.asset_id
            """).fetchall()

        finally:

            connection.close()

        devices = [
            dict(row)
            for row in rows
            if re.fullmatch(
                r"[A-Za-z0-9]{5,20}",
                row["serial_number"].strip()
            )
        ]

        if not devices:

            messagebox.showinfo(
                "Lenovo Garanti",
                "Sorgulanabilecek uygun Lenovo cihazi bulunamadi."
            )

            return

        asset = devices[0]

        serial = asset["serial_number"].strip()

        url = (
            "https://pcsupport.lenovo.com/products/"
            + quote(serial, safe="")
            + "/warranty"
        )

        self.app.clipboard_clear()
        self.app.clipboard_append(url)

        self.append_log(
            f"LENOVO BEKLEYEN CIHAZ: {len(devices)}"
        )

        self.append_log(
            f"DEMIRBAS: {asset['asset_tag']} | "
            f"SERI NO: {serial}"
        )

        if not messagebox.askyesno(
            "Lenovo Garanti Sorgulama",
            f"Bekleyen cihaz: {len(devices)}\n\n"
            f"Demirbas: {asset['asset_tag']}\n"
            f"Model: {asset['model']}\n"
            f"Seri No: {serial}\n\n"
            "Garanti adresi panoya kopyalandi.\n"
            "Chrome'da adresi acin ve garanti detaylarini kontrol edin.\n\n"
            "Sayfa hazirsa Evet butonuna basin."
        ):

            return

        self.start_process(
            [
                str(PYTHON),
                "-u",
                str(ROOT / "lenovo_ui_reader.py")
            ],
            "Lenovo Chrome Garanti Okuma",
            brand=None
        )


    def run_hp(self):

        if not self.check_brand_access("HP"):
            return

        if not messagebox.askyesno(
            "HP Garanti Sorgulama",
            "Siradaki uygun HP cihazi sorgulanacak.\n\n"
            "Devam edilsin mi?"
        ):
            return

        self.start_process(
            [
                str(PYTHON),
                "-u",
                str(ROOT / "hp_engine.py")
            ],
            "HP Garanti Sorgulama",
            brand="HP"
        )





    def run_zebra(self):
        if self.running:
            messagebox.showinfo("Zebra", "Bir sorgulama zaten devam ediyor.")
            return

        if not self.check_brand_access("Zebra"):
            return

        script = ROOT / "zebra_auto_batch.ps1"
        if not script.is_file():
            messagebox.showerror("Zebra", f"Sorgulama betigi bulunamadi:\n{script}")
            return

        self.start_process(
            [
                "powershell.exe",
                "-NoProfile",
                "-File",
                str(script),
                "-Limit",
                "0",
                "-AppHoldsQueryLock",
            ],
            "Zebra Garanti Sorgulama",
            brand=None,
            sync_mysql=True,
            zebra=True,
        )


    def run_dell(self):

        if not self.check_brand_access("Dell"):
            return

        if not messagebox.askyesno(
            "Dell Garanti Sorgulama",
            "Bekleyen Dell cihazlari sorgulanacak.\\n\\n"
            "Chrome ve Windows oturumu acik kalmalidir.\\n"
            "Devam edilsin mi?"
        ):
            return

        self.start_query_batch(["Dell"])


    def run_all(self):

        if not messagebox.askyesno(
            "Tum Markalari Sorgula",
            "HP, Lenovo ve Dell motorlari sirayla "
            "calistirilacak.\\n\\n"
            "HP ve Lenovo: Bekleyen uygun cihazlar\\n"
            "Dell: Bekleyen uygun cihazlar\\n\\n"
            "Devam edilsin mi?"
        ):
            return

        self.start_query_batch(
            ["HP", "Lenovo", "Dell"]
        )



    def get_batch_devices(self, brand):

        connection = connect_db()

        try:

            sql = """
                SELECT
                    a.asset_id,
                    a.asset_tag,
                    a.serial_number
                FROM assets a
                JOIN warranties w
                    ON a.asset_id = w.asset_id
                WHERE a.is_active = 1
                  AND LOWER(TRIM(a.manufacturer)) = ?
                  AND w.warranty_status = 'NOT_CHECKED'
                  AND TRIM(COALESCE(a.serial_number, '')) <> ''
            """

            if brand == "HP":

                sql += """
                    AND a.manufacturer = 'HP'
                    AND a.category IN ('Masaüstü', 'Monitör', 'Notebook')
                    AND (
                        w.next_check IS NULL
                        OR w.next_check <= ?
                    )
                """

                parameters = (
                    brand.lower(),
                    datetime.now().isoformat(
                        timespec="seconds"
                    )
                )

            elif brand == "Lenovo":

                sql += """
                    AND (
                        w.next_check IS NULL
                        OR datetime(w.next_check)
                            <= datetime('now')
                    )
                """

                parameters = (brand.lower(),)

            elif brand == "Dell":

                sql += """
                    AND LENGTH(TRIM(a.serial_number)) = 7
                """

                parameters = (brand.lower(),)

            else:

                return []

            sql += " ORDER BY a.asset_id"

            rows = [
                dict(row)
                for row in connection.execute(
                    sql, parameters
                )
            ]

            if brand == "Dell":

                rows = [
                    row for row in rows
                    if row["serial_number"].strip().isascii()
                    and row["serial_number"].strip().isalnum()
                ]

            return rows

        finally:

            connection.close()


    def record_batch_error(self, device, brand, message):

        connection = sqlite3.connect(
            str(DB_PATH),
            timeout=30
        )

        try:

            connection.execute("BEGIN IMMEDIATE")

            updated = connection.execute("""
                UPDATE warranties
                SET
                    warranty_status = 'QUERY_ERROR',
                    last_checked = ?,
                    error_message = ?
                WHERE asset_id = ?
                  AND warranty_status = 'NOT_CHECKED'
                  AND last_successful_check IS NULL
                  AND EXISTS (
                      SELECT 1 FROM assets a
                      WHERE a.asset_id = warranties.asset_id
                        AND a.is_active = 1
                        AND a.serial_number = ?
                        AND LOWER(TRIM(a.manufacturer)) = ?
                  )
            """, (
                datetime.now().isoformat(
                    sep=" ",
                    timespec="seconds"
                ),
                message[:1000],
                device["asset_id"],
                device["serial_number"],
                brand.lower()
            ))

            if updated.rowcount == 1:

                existing = connection.execute("""
                    SELECT 1
                    FROM query_history
                    WHERE asset_id = ?
                      AND id > ?
                      AND query_status = 'QUERY_ERROR'
                    LIMIT 1
                """, (
                    device["asset_id"],
                    self.history_start
                )).fetchone()

                if not existing:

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
                        device["asset_id"],
                        brand,
                        device["serial_number"],
                        "QUERY_ERROR",
                        message[:1000]
                    ))

            connection.commit()

        except Exception:

            connection.rollback()
            raise

        finally:

            connection.close()


    def get_device_status(self, asset_id):

        connection = connect_db()

        try:

            row = connection.execute("""
                SELECT w.warranty_status
                FROM warranties w
                JOIN assets a
                    ON a.asset_id = w.asset_id
                WHERE a.asset_id = ?
                  AND a.is_active = 1
            """, (asset_id,)).fetchone()

            return row[0] if row else None

        finally:

            connection.close()



    def run_dell_batch_session(self, devices, env):

        import json
        import uuid
        import time

        from brand_control import get_brand_status

        if not devices:
            return 0

        if self.stop_requested.is_set():
            return 2

        info = get_brand_status("dell")

        if info["status"] != "ACTIVE":

            self.events.put((
                "log",
                "DELL MARKA BEKLEMEDE. ISLEM ATLANDI."
            ))

            return 1

        targets = list(dict.fromkeys(
            int(device["asset_id"])
            for device in devices
        ))

        runtime = ROOT / "data" / "runtime"

        runtime.mkdir(
            parents=True,
            exist_ok=True
        )

        stop_file = runtime / (
            "dell_stop_" +
            uuid.uuid4().hex +
            ".flag"
        )

        self.dell_stop_file = stop_file

        device_env = env.copy()

        device_env.pop(
            "WARRANTY_TARGET_ASSET_ID",
            None
        )

        device_env["WARRANTY_WEEKLY_MODE"] = "1"

        device_env["WARRANTY_DELL_BATCH_MODE"] = "1"

        device_env["WARRANTY_DELL_BATCH_TARGETS"] = (
            json.dumps(targets)
        )

        device_env["WARRANTY_DELL_STOP_FILE"] = (
            str(stop_file)
        )

        process = None

        reader = None

        output_queue = queue.Queue()

        def read_output(proc):

            try:

                for line in proc.stdout:

                    output_queue.put(
                        line.rstrip()
                    )

            finally:

                output_queue.put(None)

        try:

            if self.stop_requested.is_set():
                return 2

            process = subprocess.Popen(
                [
                    str(PYTHON),
                    "-u",
                    str(ROOT / "dell_engine.py")
                ],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=device_env,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                )
            )

            self.current_process = process

            reader = threading.Thread(
                target=read_output,
                args=(process,),
                daemon=True
            )

            reader.start()

            stop_deadline = None

            deadline = (
                time.monotonic()
                + len(targets) * 200
                + 120
            )

            while True:

                if self.stop_requested.is_set():

                    if stop_deadline is None:

                        stop_file.touch(
                            exist_ok=True
                        )

                        stop_deadline = (
                            time.monotonic() + 60
                        )

                    elif time.monotonic() >= stop_deadline:

                        self.events.put((
                            "log",
                            "DELL KONTROLLU KAPANIS "
                            "ZAMAN ASIMI"
                        ))

                        break

                if time.monotonic() >= deadline:

                    stop_file.touch(
                        exist_ok=True
                    )

                    if stop_deadline is None:

                        stop_deadline = (
                            time.monotonic() + 60
                        )

                    elif time.monotonic() >= stop_deadline:

                        break

                try:

                    line = output_queue.get(
                        timeout=0.5
                    )

                except queue.Empty:

                    if (
                        process.poll() is not None
                        and not reader.is_alive()
                    ):

                        break

                    continue

                if line is None:
                    break

                self.events.put((
                    "log",
                    line
                ))

            try:

                code = process.wait(
                    timeout=10
                )

            except subprocess.TimeoutExpired:

                process.terminate()

                code = process.wait(
                    timeout=10
                )

            return code

        except Exception as error:

            self.events.put((
                "log",
                "DELL TOPLU MOTOR HATASI: "
                + str(error)
            ))

            return 1

        finally:

            if (
                process is not None
                and process.poll() is None
            ):

                stop_file.touch(
                    exist_ok=True
                )

                try:

                    process.wait(timeout=60)

                except subprocess.TimeoutExpired:

                    process.kill()
                    process.wait()

            if reader is not None:

                reader.join(timeout=2)

            while True:

                try:

                    line = output_queue.get_nowait()

                except queue.Empty:

                    break

                if line is not None:

                    self.events.put((
                        "log",
                        line
                    ))

            self.current_process = None
            self.dell_stop_file = None

            try:

                stop_file.unlink(
                    missing_ok=True
                )

            except OSError:

                pass


    def start_query_batch(self, brands):

        if self.running:
            return

        engines = {
            "HP": "hp_engine.py",
            "Lenovo": "lenovo_engine.py",
            "Dell": "dell_engine.py"
        }

        for brand in brands:

            engine_path = ROOT / engines[brand]

            if not engine_path.exists():

                messagebox.showerror(
                    "Motor Bulunamadi",
                    str(engine_path)
                )

                return

        try:

            paused = self.get_paused_brands()

        except Exception as error:

            messagebox.showerror(
                "Marka Kontrol Hatasi",
                str(error)
            )

            return

        allowed = [
            brand for brand in brands
            if brand.casefold() not in paused
        ]

        for brand in brands:

            if brand not in allowed:

                self.append_log(
                    f"{brand}: MARKA BEKLEMEDE. ATLANDI."
                )

        if not allowed:

            messagebox.showwarning(
                "Sorgulama Beklemede",
                "Sorgulanabilecek aktif marka bulunamadi."
            )

            return

        brands = allowed

        self.selected_brands = brands
        self.stop_requested.clear()
        self.query_mode = True

        try:

            connection = connect_db()

            try:

                self.history_start = connection.execute(
                    "SELECT COALESCE(MAX(id), 0) "
                    "FROM query_history"
                ).fetchone()[0]

            finally:

                connection.close()

        except Exception as error:

            self.query_mode = False

            messagebox.showerror(
                "Veritabani Hatasi",
                str(error)
            )

            return

        self.initial_pending = self.get_pending_count()

        self.progress_bar.configure(
            value=0
        )

        self.progress_title.configure(
            text="Garanti sorgulamasi baslatildi"
        )

        self.running = True

        for button in self.buttons:

            button.configure(state="disabled")

        self.stop_button.configure(
            state="normal"
        )

        self.tabs.select(self.logs_tab)

        self.append_log("=" * 60)

        self.append_log(
            "SORGULAMA BASLADI: "
            + ", ".join(brands)
        )


        def worker():

            import time

            exit_code = 0
            error_count = 0
            blocked_brands = []

            try:

                env = os.environ.copy()

                env["PYTHONIOENCODING"] = "utf-8"
                env["PYTHONUNBUFFERED"] = "1"

                env["PLAYWRIGHT_BROWSERS_PATH"] = str(
                    ROOT / "browsers"
                )

                # Mevcut cihaz ID hedefleme mekanizmasi.
                env["WARRANTY_WEEKLY_MODE"] = "1"

                block_markers = (
                    "http 401",
                    "http 403",
                    "http 429",
                    "http erisim hatasi: 401",
                    "http erisim hatasi: 403",
                    "http erisim hatasi: 429",
                    "access denied",
                    "too many requests",
                    "captcha",
                    "verify you are human",
                    "erisim engeli",
                    "sorgulama limiti",
                    "guvenlik kontrolu"
                )

                for brand in brands:

                    if self.stop_requested.is_set():
                        break

                    from brand_control import get_brand_status

                    brand_info = get_brand_status(brand)

                    if brand_info["status"] != "ACTIVE":

                        blocked_brands.append(brand)

                        self.events.put((
                            "log",
                            f"{brand}: MARKA BEKLEMEDE. "
                            "SORGULAMA ATLANDI."
                        ))

                        continue

                    self.current_engine = brand

                    self.events.put(
                        ("engine", brand)
                    )

                    from retry_devices import prepare_retry_devices

                    retry_result = prepare_retry_devices(
                        [brand]
                    )

                    prepared = retry_result.get(
                        brand.casefold(),
                        {}
                    ).get("prepared", 0)

                    self.events.put((
                        "log",
                        f"{brand}: YENIDEN SORGULANACAK "
                        f"HATALI CIHAZ: {prepared}"
                    ))

                    self.initial_pending += prepared

                    devices = self.get_batch_devices(
                        brand
                    )

                    self.events.put((
                        "log",
                        f"BASLATILIYOR: {brand} | "
                        f"TOPLAM CIHAZ: {len(devices)}"
                    ))

                    if brand == "Dell":

                        dell_code = self.run_dell_batch_session(
                            devices,
                            env
                        )

                        self.events.put((
                            "log",
                            f"DELL TOPLU MOTOR SONUC KODU: {dell_code}"
                        ))

                        brand_info = get_brand_status(
                            "dell"
                        )

                        if brand_info["status"] != "ACTIVE":

                            blocked_brands.append(
                                "Dell"
                            )

                        if dell_code != 0 and not self.stop_requested.is_set():

                            exit_code = 1

                        continue

                    attempted = set()

                    for index, device in enumerate(
                        devices, 1
                    ):

                        if self.stop_requested.is_set():
                            break

                        brand_info = get_brand_status(brand)

                        if brand_info["status"] != "ACTIVE":

                            blocked_brands.append(brand)

                            self.events.put((
                                "log",
                                f"{brand}: MARKA DURDURULDU."
                            ))

                            break

                        asset_id = device["asset_id"]

                        if asset_id in attempted:
                            continue

                        attempted.add(asset_id)

                        if self.get_device_status(
                            asset_id
                        ) != "NOT_CHECKED":

                            continue

                        self.events.put((
                            "log",
                            "=" * 65
                        ))

                        self.events.put((
                            "log",
                            f"{brand} | "
                            f"{index}/{len(devices)} | "
                            f"Demirbas: {device['asset_tag']} | "
                            f"Seri No: {device['serial_number']}"
                        ))

                        device_env = env.copy()

                        device_env[
                            "WARRANTY_TARGET_ASSET_ID"
                        ] = str(asset_id)

                        output = []

                        process = None

                        code = 1

                        reader = None

                        output_queue = queue.Queue()

                        def read_output(proc, result_queue):

                            try:

                                for line in proc.stdout:

                                    result_queue.put(
                                        line.rstrip()
                                    )

                            finally:

                                result_queue.put(None)

                        try:

                            process = subprocess.Popen(
                                [
                                    str(PYTHON),
                                    "-u",
                                    str(ROOT / engines[brand])
                                ],
                                cwd=str(ROOT),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,
                                text=True,
                                encoding="utf-8",
                                errors="replace",
                                env=device_env,
                                creationflags=(
                                    subprocess.CREATE_NO_WINDOW
                                )
                            )

                            self.current_process = process

                            reader = threading.Thread(
                                target=read_output,
                                args=(
                                    process,
                                    output_queue
                                ),
                                daemon=True
                            )

                            reader.start()

                            deadline = (
                                time.monotonic() + 240
                            )

                            while True:

                                if self.stop_requested.is_set():

                                    if process.poll() is None:
                                        process.terminate()

                                    break

                                if time.monotonic() >= deadline:

                                    if process.poll() is None:
                                        process.kill()

                                    output.append(
                                        "Sorgulama zaman asimi."
                                    )

                                    break

                                try:

                                    line = output_queue.get(
                                        timeout=0.5
                                    )

                                except queue.Empty:

                                    if (
                                        process.poll() is not None
                                        and not reader.is_alive()
                                    ):

                                        break

                                    continue

                                if line is None:
                                    break

                                output.append(line)

                                self.events.put((
                                    "log", line
                                ))

                            try:

                                code = process.wait(
                                    timeout=10
                                )

                            except subprocess.TimeoutExpired:

                                process.kill()

                                code = process.wait()

                        except Exception as error:

                            output.append(str(error))

                            self.events.put((
                                "log",
                                "CIHAZ HATASI: " + str(error)
                            ))

                        finally:

                            self.current_process = None

                            if (
                                process is not None
                                and process.poll() is None
                            ):

                                process.kill()

                                process.wait()

                            if reader is not None:

                                reader.join(timeout=2)

                            while True:

                                try:

                                    line = output_queue.get_nowait()

                                except queue.Empty:

                                    break

                                if line is not None:

                                    output.append(line)

                                    self.events.put((
                                        "log", line
                                    ))

                        if self.stop_requested.is_set():

                            break

                        status = self.get_device_status(
                            asset_id
                        )

                        output_text = "\n".join(
                            output
                        ).casefold()

                        from brand_control import classify_error

                        error_type = classify_error(output_text)["type"]

                        if (
                            error_type != "DEVICE_ERROR"
                            or any(
                                marker in output_text
                                for marker in block_markers
                            )
                        ):

                            blocked_brands.append(brand)

                            self.persist_brand_pause(
                                brand,
                                output_text[:4000]
                            )

                            self.events.put((
                                "log",
                                f"{brand}: ERISIM ENGELI "
                                "VEYA SORGU LIMITI. "
                                "MARKA DURDURULDU."
                            ))

                            break

                        if status in (
                            "ACTIVE",
                            "EXPIRED",
                            "EXPIRING"
                        ):

                            self.events.put((
                                "log",
                                "BASARILI. "
                                "SONRAKI CIHAZA GECILIYOR."
                            ))

                        elif status is None:

                            self.events.put((
                                "log",
                                "CIHAZ ARTIK AKTIF DEGIL. "
                                "ATLANDI."
                            ))

                        else:

                            error_count += 1

                            if status == "NOT_CHECKED":

                                message = "\n".join(
                                    output[-10:]
                                )

                                if not message:

                                    message = (
                                        "Garanti sonucu "
                                        "dogrulanamadi."
                                    )

                                self.record_batch_error(
                                    device,
                                    brand,
                                    message
                                )

                            self.events.put((
                                "log",
                                "CIHAZ BASARISIZ VEYA "
                                "BELIRLENEMEDI. "
                                "SONRAKI CIHAZA GECILIYOR."
                            ))

                        self.events.put((
                            "log",
                            f"CIHAZ SONUC KODU: {code}"
                        ))

                        # Uretici sistemlerine ardisik
                        # istek yigilmasini onlemek icin.
                        if self.stop_requested.wait(15):

                            break

                    self.events.put((
                        "log",
                        f"{brand} SORGULAMASI SONLANDI."
                    ))

                self.events.put((
                    "log",
                    f"BASARISIZ / BELIRSIZ CIHAZ: "
                    f"{error_count}"
                ))

                if blocked_brands:

                    self.events.put((
                        "log",
                        "ERISIM NEDENIYLE DURDURULAN "
                        "MARKALAR: "
                        + ", ".join(blocked_brands)
                    ))

                    exit_code = 1

            except Exception as error:

                exit_code = 1

                self.events.put((
                    "log",
                    "SISTEM HATASI: " + str(error)
                ))

            finally:

                self.current_process = None
                self.current_engine = None

                mysql_code = self.sync_mysql_warranties()

                if exit_code == 0 and mysql_code != 0:

                    exit_code = mysql_code

                self.events.put((
                    "done", exit_code
                ))

        threading.Thread(
            target=self.guarded_query_worker,
            args=(worker,),
            daemon=True
        ).start()

        self.update_query_progress()



    def get_pending_count(self):

        return sum(
            len(self.get_batch_devices(brand))
            for brand in self.selected_brands
        )


    def update_query_progress(self):

        if not self.query_mode:
            return

        try:

            connection = connect_db()

            try:

                placeholders = ",".join(
                    "?" for brand in self.selected_brands
                )

                rows = connection.execute(
                    f"""
                        SELECT
                            query_status,
                            COUNT(DISTINCT asset_id)
                        FROM query_history
                        WHERE id > ?
                          AND LOWER(TRIM(manufacturer))
                              IN ({placeholders})
                        GROUP BY query_status
                    """,
                    [
                        self.history_start
                    ] + [
                        brand.lower()
                        for brand in self.selected_brands
                    ]
                ).fetchall()

                completed = connection.execute(
                    f"""
                        SELECT COUNT(DISTINCT asset_id)
                        FROM query_history
                        WHERE id > ?
                          AND LOWER(TRIM(manufacturer))
                              IN ({placeholders})
                    """,
                    [
                        self.history_start
                    ] + [
                        brand.lower()
                        for brand in self.selected_brands
                    ]
                ).fetchone()[0]

            finally:

                connection.close()

            counts = dict(rows)

            successful = sum(
                counts.get(status, 0)
                for status in (
                    "ACTIVE",
                    "EXPIRED",
                    "EXPIRING"
                )
            )

            errors = counts.get(
                "QUERY_ERROR", 0
            )

            review = sum(
                counts.get(status, 0)
                for status in (
                    "UNDETERMINED",
                    "REVIEW_REQUIRED"
                )
            )

            remaining = max(
                0,
                self.initial_pending - completed
            )

            percent = min(
                100,
                completed * 100 / max(
                    self.initial_pending, 1
                )
            )

            self.progress_bar.configure(
                value=percent
            )

            self.progress_info.configure(
                text=(
                    f"Islenen: {completed} | "
                    f"Basarili: {successful} | "
                    f"Hata: {errors} | "
                    f"Kontrol: {review} | "
                    f"Kalan: {remaining}"
                )
            )

        except Exception as error:

            self.progress_info.configure(
                text=f"Ilerleme okuma hatasi: {error}"
            )

        if self.running:

            self.app.after(
                3000,
                self.update_query_progress
            )


    def stop_process(self):

        stop_file = getattr(self, "zebra_stop_file", None)
        if stop_file is not None:
            try:
                stop_file.touch(exist_ok=True)
            except OSError as error:
                self.append_log(f"Zebra durdurma istegi yazilamadi: {error}")
                return
            self.zebra_stop_pending = True
            self.stop_button.configure(state="disabled")
            self.progress_title.configure(text="Durma istendi. Mevcut cihaz bekleniyor...")
            return

        if not self.running or not self.query_mode:
            return

        self.stop_requested.set()

        self.stop_button.configure(
            state="disabled"
        )

        self.progress_title.configure(
            text="Sorgulama durduruluyor..."
        )

        self.append_log(
            "Durdurma talebi alindi."
        )

        stop_file = getattr(
            self,
            "dell_stop_file",
            None
        )

        if self.current_engine == "Dell" and stop_file:

            try:

                stop_file.touch(exist_ok=True)

                self.append_log(
                    "Dell kontrollu kapanis talebi gonderildi."
                )

            except Exception as error:

                self.append_log(str(error))

        else:

            self.append_log(
                "Mevcut sorgu tamamlaninca "
                "yeni sorgu baslatilmayacak."
            )



    def export_excel(self):

        filename = filedialog.asksaveasfilename(
            title="Excel Raporunu Kaydet",
            initialdir=str(ROOT / "reports"),
            initialfile=f"Garanti_Raporu_{datetime.now():%Y%m%d}.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel Dosyasi", "*.xlsx")]
        )

        if not filename:
            return

        try:

            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Garanti Raporu"

            sheet.append(COLUMNS)

            for row in self.filtered_rows:

                sheet.append(self.row_values(row))

                for cell in sheet[sheet.max_row]:

                    if isinstance(cell.value, str):
                        cell.data_type = "s"

                status_cell = sheet.cell(
                    sheet.max_row,
                    8
                )

                status_cell.font = Font(
                    bold=True,
                    color=COLORS.get(
                        effective_status(row),
                        "#334155"
                    ).replace("#", "")
                )

            for cell in sheet[1]:

                cell.fill = PatternFill(
                    "solid",
                    fgColor="153454"
                )

                cell.font = Font(
                    bold=True,
                    color="FFFFFF"
                )

                cell.alignment = Alignment(
                    horizontal="center",
                    vertical="center"
                )

            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            sheet.row_dimensions[1].height = 28

            for column in sheet.columns:

                width = max(
                    len(str(cell.value or ""))
                    for cell in column
                )

                sheet.column_dimensions[
                    column[0].column_letter
                ].width = min(
                    max(width + 3, 15),
                    70
                )

            workbook.save(filename)

            messagebox.showinfo(
                "Rapor Hazir",
                f"Excel raporu olusturuldu:\n{filename}"
            )

        except Exception as error:

            messagebox.showerror(
                "Rapor Hatasi",
                str(error)
            )


    def auto_refresh(self):

        self.refresh_data()

        self.app.after(
            30000,
            self.auto_refresh
        )


    def close_app(self):

        if self.running:

            messagebox.showinfo(
                "Islem Devam Ediyor",
                "Uygulamayi kapatmadan once "
                "mevcut islemi tamamlayin."
            )

            return

        self.app.destroy()


    def run(self):

        self.app.mainloop()


if __name__ == "__main__":

    WarrantyTracker().run()


