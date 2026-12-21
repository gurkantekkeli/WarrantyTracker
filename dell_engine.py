import re
import sqlite3
import webbrowser
import os
from weekly_assets import weekly_target_sql
import tkinter as tk
import ttkbootstrap as ttk

from pathlib import Path
from datetime import datetime, timedelta
from tkinter import messagebox
from urllib.parse import quote
from dell_parser import parse_dell
from dell_ui_reader import (
    read_dell_panel,
    DellAccessBlocked,
    get_dell_window,
    check_blocked_content
)
from dell_auto_click import click_manage_services
import time
import threading
import queue
from dell_json_parser import parse_dell_json
import json

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "warranty.db"


def connect_db():

    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


class DellWarranty:

    def __init__(self):

        self.app = ttk.Window(themename="flatly")
        self.app.withdraw()
        self.app.title("Warranty Tracker - Dell")
        self.app.geometry("900x650")

        self.asset = None

        self.weekly_mode = (
            os.environ.get("WARRANTY_WEEKLY_MODE") == "1"
        )

        self.batch_mode = (
            os.environ.get("WARRANTY_DELL_BATCH_MODE") == "1"
        )

        self.batch_targets = set()

        if self.batch_mode:

            import json

            targets = json.loads(
                os.environ.get(
                    "WARRANTY_DELL_BATCH_TARGETS",
                    "[]"
                )
            )

            if not isinstance(targets, list):

                raise ValueError(
                    "Gecersiz Dell hedef listesi."
                )

            for target in targets:

                if type(target) is not int or target <= 0:

                    raise ValueError(
                        "Gecersiz cihaz ID."
                    )

                self.batch_targets.add(target)

            if not self.batch_targets:

                raise RuntimeError(
                    "Dell hedef cihaz listesi bos."
                )

        self.stop_file = None

        stop_path = os.environ.get(
            "WARRANTY_DELL_STOP_FILE"
        )

        if stop_path:
            self.stop_file = Path(stop_path)

        self.batch_processed = 0
        self.batch_successful = 0
        self.batch_failed = 0
        self.batch_asset_ids = set()

        self.weekly_exit_code = 0
        self.weekly_finished = False
        self.source_url = None
        self.ui_busy = False
        self.ui_queue = queue.Queue()
        self.clicked_assets = set()

        ttk.Label(
            self.app,
            text="DELL GARANTI SORGULAMA",
            font=("Segoe UI", 22, "bold")
        ).pack(pady=15)

        self.info = ttk.Label(
            self.app,
            text="",
            font=("Segoe UI", 12),
            justify="left"
        )

        self.info.pack(anchor="w", padx=25, pady=10)

        buttons = ttk.Frame(self.app)
        buttons.pack(fill="x", padx=20, pady=10)

        ttk.Button(
            buttons,
            text="Siradaki Cihaz",
            command=self.next_asset
        ).pack(side="left", padx=5)

        ttk.Button(
            buttons,
            text="Dell Sitesini Ac",
            command=self.open_site,
            bootstyle="primary"
        ).pack(side="left", padx=5)

        ttk.Button(
            buttons,
            text="Seri No Kopyala",
            command=self.copy_serial,
            bootstyle="secondary"
        ).pack(side="left", padx=5)

        ttk.Button(
            buttons,
            text="Panodan Al",
            command=self.paste_result,
            bootstyle="info"
        ).pack(side="left", padx=5)

        self.text = tk.Text(
            self.app,
            font=("Segoe UI", 11),
            wrap="word"
        )

        self.text.pack(
            fill="both",
            expand=True,
            padx=25,
            pady=10
        )

        ttk.Button(
            self.app,
            text="Garanti Bilgilerini Kaydet",
            command=self.save_result,
            bootstyle="success"
        ).pack(pady=15)

        self.next_asset()

        if self.weekly_mode and not self.asset:

            self.app.after(
                100,
                lambda: self.finish_weekly(0)
            )

        else:

            self.app.after(1000, self.open_site)

        self.device_timeout_id = None

        if self.weekly_mode or self.batch_mode:

            self.reset_device_timeout()


    def next_asset(self):

        conn = connect_db()

        try:

            sql = """
                SELECT
                    a.asset_id,
                    a.asset_tag,
                    a.model,
                    a.serial_number
                FROM assets a
                JOIN warranties w
                    ON a.asset_id = w.asset_id
                WHERE LOWER(TRIM(a.manufacturer)) = 'dell'
                  AND a.is_active = 1
                  AND w.warranty_status = 'NOT_CHECKED'
                  AND LENGTH(TRIM(a.serial_number)) = 7
            """

            parameters = []

            if self.batch_mode:

                remaining = sorted(
                    self.batch_targets - self.batch_asset_ids
                )

                if remaining:

                    placeholders = ",".join(
                        "?" for _ in remaining
                    )

                    sql += (
                        " AND a.asset_id IN ("
                        + placeholders
                        + ")"
                    )

                    parameters.extend(remaining)

                else:

                    sql += " AND 1 = 0"

            sql += " ORDER BY a.asset_id LIMIT 1"

            if not self.batch_mode:
                sql = weekly_target_sql(sql)

            self.asset = conn.execute(
                sql,
                parameters
            ).fetchone()

        finally:

            conn.close()

        if self.batch_mode and self.asset:

            if self.asset["asset_id"] not in self.batch_targets:

                self.asset = None

                raise RuntimeError(
                    "Cihaz toplu sorgulama listesinde yok."
                )

        self.text.delete("1.0", "end")

        if not self.asset:

            self.info.configure(
                text="Bekleyen uygun Dell cihazi bulunamadi."
            )

            return

        serial = self.asset["serial_number"].strip()

        self.source_url = (
            "https://www.dell.com/support/home/tr-tr/"
            "product-support/servicetag/"
            + quote(serial, safe="")
            + "/overview"
        )

        self.info.configure(
            text=(
                f"Demirbas No: {self.asset['asset_tag']}\n"
                f"Model: {self.asset['model']}\n"
                f"Seri No: {serial}"
            )
        )


    def copy_serial(self):

        if not self.asset:
            return

        self.app.clipboard_clear()

        self.app.clipboard_append(
            self.asset["serial_number"].strip()
        )

        self.app.update_idletasks()


    def open_site(self):

        if self.is_stop_requested():

            self.finish_weekly(2)
            return


        from brand_control import get_brand_status

        if self.weekly_finished or not self.asset:
            return

        info = get_brand_status("dell")

        if info["status"] != "ACTIVE":

            print(
                "DELL MARKA BEKLEMEDE:",
                info.get("reason"),
                flush=True
            )

            self.finish_weekly(1)

            return

        self.open_dell_single_tab()



    def open_dell_single_tab(self):

        from pywinauto import Desktop
        from pywinauto.keyboard import send_keys
        import subprocess
        import ctypes

        if not self.asset or self.weekly_finished:
            return

        desktop = Desktop(backend="uia")

        handle = getattr(
            self,
            "_dell_window_handle",
            None
        )

        if handle:

            try:

                window = get_dell_window(handle)

                check_blocked_content(window)

                window.set_focus()

                time.sleep(0.5)

                if (
                    ctypes.windll.user32.GetForegroundWindow()
                    != handle
                ):

                    raise RuntimeError(
                        "Dell penceresi odaklanamadi."
                    )

                send_keys("^l")

                send_keys(
                    self.source_url,
                    with_spaces=True,
                    pause=0.01
                )

                send_keys("{ENTER}")

                print(
                    "AYNI DELL SEKMESI KULLANILDI:",
                    self.asset["serial_number"],
                    flush=True
                )

                return

            except DellAccessBlocked as error:

                self.stop_for_access_block(error)
                return

            except Exception as error:

                print(
                    "DELL SEKME HATASI:",
                    error,
                    flush=True
                )

                self.finish_weekly(1)
                return

        if getattr(
            self,
            "_dell_browser_started",
            False
        ):

            print(
                "IKINCI CHROME PENCERESI ACILMAYACAK",
                flush=True
            )

            self.finish_weekly(1)
            return

        chrome_paths = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.join(
                os.environ.get("LOCALAPPDATA", ""),
                "Google",
                "Chrome",
                "Application",
                "chrome.exe"
            )
        ]

        chrome = next(
            (
                path for path in chrome_paths
                if os.path.isfile(path)
            ),
            None
        )

        if not chrome:

            print("CHROME BULUNAMADI", flush=True)
            self.finish_weekly(1)
            return

        existing = {
            window.handle
            for window in desktop.windows()
        }

        self._dell_browser_started = True

        try:

            subprocess.Popen([
                chrome,
                "--new-window",
                self.source_url
            ])

        except Exception as error:

            print(
                "CHROME BASLATMA HATASI:",
                error,
                flush=True
            )

            self.finish_weekly(1)
            return

        for attempt in range(30):

            time.sleep(1)

            matches = []

            for window in desktop.windows():

                try:

                    if window.handle in existing:
                        continue

                    if (
                        window.class_name()
                        != "Chrome_WidgetWin_1"
                    ):
                        continue

                    title = window.window_text().casefold()

                    if (
                        "dell" in title
                        or "access denied" in title
                        or "403 forbidden" in title
                        or "too many requests" in title
                    ):

                        matches.append(window)

                except Exception:
                    continue

            if len(matches) > 1:

                print(
                    "DELL PENCERESI BELIRSIZ. ISLEM DURDURULDU.",
                    flush=True
                )

                self.finish_weekly(1)
                return

            if len(matches) != 1:
                continue

            window = matches[0]

            self._dell_window_handle = window.handle

            self._dell_window_pid = window.process_id()

            try:

                check_blocked_content(window)

            except DellAccessBlocked as error:

                self.stop_for_access_block(error)
                return

            print(
                "DELL OZEL PENCERE ACILDI",
                flush=True
            )

            return

        print(
            "DELL PENCERESI DOGRULANAMADI",
            flush=True
        )

        self.finish_weekly(1)


    def paste_result(self):

        try:

            content = self.app.clipboard_get()

            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)

        except tk.TclError:

            messagebox.showerror(
                "Hata",
                "Panoda okunabilir metin bulunamadi."
            )


    def save_result(self, automatic=False, verified_result=None):

        if not self.asset:
            return

        text = self.text.get("1.0", "end").strip()

        if not text and verified_result is None:

            messagebox.showwarning(
                "Eksik Bilgi",
                "Dell garanti sayfasinin metnini ekleyin."
            )

            return

        try:

            serial = self.asset["serial_number"].strip()

            if verified_result is not None:

                result = verified_result

                if result["serial_number"].strip().upper() != serial.upper():
                    raise ValueError("Seri numarasi eslesmiyor.")

            elif text.lstrip().startswith("{"):

                data = json.loads(text)

                if not messagebox.askyesno(
                    "Seri Numarasi Dogrulama",
                    f"JSON verisi {serial} cihazina mi ait?"
                ):
                    return

                result = parse_dell_json(data, serial)

            else:

                result = parse_dell(text, serial)

            if result["warranty_status"] not in (
                "ACTIVE",
                "EXPIRED"
            ):

                raise ValueError(
                    "Garanti durumu kesin olarak dogrulanamadi."
                )

            confirm = automatic or messagebox.askyesno(
                "Garanti Sonucu",
                f"Seri No: {result['serial_number']}\n"
                f"Bitis: {result['warranty_end']}\n"
                f"Durum: {result['warranty_status']}\n\n"
                "Sonuc kaydedilsin mi?"
            )

            if not confirm and not automatic:
                return

            now = datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            next_check = (
                datetime.now() + timedelta(days=30)
            ).strftime("%Y-%m-%d %H:%M:%S")

            conn = connect_db()

            try:

                conn.execute("BEGIN IMMEDIATE")

                updated = conn.execute("""
                    UPDATE warranties
                    SET
                        serial_number = ?,
                        warranty_start = ?,
                        warranty_end = ?,
                        warranty_status = ?,
                        warranty_type = ?,
                        provider = ?,
                        source_url = ?,
                        last_checked = ?,
                        last_successful_check = ?,
                        next_check = ?,
                        error_message = NULL
                    WHERE asset_id = ?
                      AND warranty_status = 'NOT_CHECKED'
                      AND EXISTS (
                          SELECT 1 FROM assets a
                          WHERE a.asset_id = warranties.asset_id
                            AND a.is_active = 1
                            AND LOWER(TRIM(a.manufacturer)) = 'dell'
                            AND TRIM(a.serial_number) = ?
                      )
                """, (
                    result["serial_number"],
                    result["warranty_start"],
                    result["warranty_end"],
                    result["warranty_status"],
                    result["warranty_type"],
                    (
                        "Dell Official Website - UI Reader"
                        if verified_result is not None
                        else "Dell Official Website - Manual"
                    ),
                    self.source_url,
                    now,
                    now,
                    next_check,
                    self.asset["asset_id"],
                    self.asset["serial_number"].strip()
                ))

                if updated.rowcount != 1:

                    raise ValueError(
                        "Cihaz kaydi degismis veya "
                        "daha once sorgulanmis."
                    )

                conn.execute("""
                    INSERT INTO query_history (
                        asset_id,
                        manufacturer,
                        serial_number,
                        query_status,
                        message
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    self.asset["asset_id"],
                    "Dell",
                    result["serial_number"],
                    result["warranty_status"],
                    (
                        "Dell garanti panelinden otomatik okundu."
                        if verified_result is not None
                        else "Dell web garanti sonucu manuel dogrulandi."
                    )
                ))

                conn.commit()

            except Exception:

                conn.rollback()
                raise

            finally:

                conn.close()

            if not automatic:
                messagebox.showinfo(
                    "Basarili",
                    "Garanti bilgileri SQLite veritabanina kaydedildi."
                )

            if self.batch_mode:

                self.batch_processed += 1
                self.batch_successful += 1

                self.batch_asset_ids.add(
                    self.asset["asset_id"]
                )

                print(
                    "DELL TOPLU KAYIT BASARILI | "
                    f"Islenen: {self.batch_processed} | "
                    f"Basarili: {self.batch_successful}",
                    flush=True
                )

                self.schedule_next_batch_asset()

                return

            if self.weekly_mode:

                print("HAFTALIK DELL KAYDI BASARILI")

                self.finish_weekly(0)

                return

            self.next_asset()
            self.app.after(1000, self.open_site)

        except Exception as error:

            if self.weekly_mode:

                print("DELL KAYIT HATASI:", error)

                self.finish_weekly(1)

                return

            messagebox.showerror(
                "Kayit Hatasi",
                str(error)
            )



    def watch_clipboard(self):

        try:

            text = self.app.clipboard_get()

            if (
                self.asset
                and text != getattr(self, "_last_clipboard", None)
                and "Servis Etiketi" in text
            ):

                self._last_clipboard = text

                serial = self.asset["serial_number"].strip()

                try:
                    result = parse_dell(text, serial)
                except (ValueError, TypeError):
                    result = None

                if result and result["warranty_status"] in (
                    "ACTIVE", "EXPIRED"
                ):

                    self.text.delete("1.0", "end")
                    self.text.insert("1.0", text)

                    print("OTOMATIK DELL KAYDI:", serial)
                    print("BASLANGIC:", result["warranty_start"])
                    print("BITIS:", result["warranty_end"])
                    print("DURUM:", result["warranty_status"])

                    self.save_result(automatic=True)

        except tk.TclError:
            pass

        finally:
            self.app.after(2000, self.watch_clipboard)



    def stop_for_access_block(self, error):

        from brand_control import pause_brand

        reason = "DELL ACCESS BLOCK: " + str(error)

        print(reason, flush=True)

        try:

            pause_brand(
                "dell",
                reason,
                minutes=None
            )

        finally:

            self.finish_weekly(1)


    def check_access_block(self):

        handle = getattr(
            self,
            "_dell_window_handle",
            None
        )

        if not handle:
            return False

        try:

            window = get_dell_window(handle)

            check_blocked_content(window)

        except DellAccessBlocked as error:

            self.stop_for_access_block(error)

            return True

        except Exception as error:

            print(
                "DELL PENCERE KONTROL HATASI:",
                error,
                flush=True
            )

            self.finish_weekly(1)

            return True

        return False



    def watch_dell_panel(self):

        if self.weekly_finished:
            return

        try:

            if (
                self.asset
                and not self.ui_busy
                and getattr(
                    self,
                    "_dell_window_handle",
                    None
                )
            ):

                asset_id = self.asset["asset_id"]

                serial = self.asset[
                    "serial_number"
                ].strip()

                self.ui_busy = True

                threading.Thread(
                    target=self.read_panel_worker,
                    args=(asset_id, serial),
                    daemon=True
                ).start()

        finally:

            self.app.after(
                5000,
                self.watch_dell_panel
            )



    def read_panel_worker(self, asset_id, serial):

        import ctypes

        result = None
        com_initialized = False

        try:

            # Windows COM initialization for UI Automation.
            hr = ctypes.windll.ole32.CoInitializeEx(
                None,
                0
            )

            if hr in (0, 1):
                com_initialized = True

            elif hr != -2147417850:
                raise RuntimeError(
                    f"COM INIT ERROR: {hr}"
                )

            handle = getattr(
                self,
                "_dell_window_handle",
                None
            )

            if not handle or self.weekly_finished:
                return

            print(
                "DELL OKUMA BASLADI:",
                serial,
                flush=True
            )

            try:

                result = read_dell_panel(
                    serial,
                    handle
                )

            except DellAccessBlocked:

                raise

            except RuntimeError as error:

                print(
                    "DELL PANEL BEKLENIYOR:",
                    serial,
                    str(error),
                    flush=True
                )

                if asset_id not in self.clicked_assets:

                    click_status = click_manage_services(
                        serial,
                        handle
                    )

                    print(
                        "DELL PANEL:",
                        click_status,
                        flush=True
                    )

                    if click_status in (
                        "CLICKED",
                        "PANEL_OPEN"
                    ):

                        self.clicked_assets.add(
                            asset_id
                        )

                        print(
                            "PANEL ACILDI. SONRAKI OKUMA BEKLENIYOR.",
                            flush=True
                        )

                return

            print(
                "DELL OKUMA TAMAMLANDI:",
                serial,
                flush=True
            )

        except DellAccessBlocked as error:

            result = {
                "access_block": str(error)
            }

        except Exception as error:

            print(
                "DELL PANEL OKUMA HATASI:",
                serial,
                repr(error),
                flush=True
            )

        finally:

            self.ui_queue.put(
                (asset_id, serial, result)
            )

            if com_initialized:

                ctypes.windll.ole32.CoUninitialize()


    def process_ui_queue(self):

        try:

            while True:

                asset_id, serial, result = (
                    self.ui_queue.get_nowait()
                )

                self.ui_busy = False

                if result is None:
                    continue

                if "access_block" in result:

                    self.stop_for_access_block(
                        result["access_block"]
                    )

                    return

                if self.weekly_finished:
                    return

                if not self.asset:
                    continue

                if self.asset["asset_id"] != asset_id:
                    continue

                if self.asset["serial_number"].strip() != serial:
                    continue

                print(
                    "DELL PARSER SONUCU:",
                    repr(result),
                    flush=True
                )

                if result["warranty_status"] not in ("ACTIVE", "EXPIRED"):

                    if result.get("serial_number", "").strip().upper() != serial.strip().upper():

                        print("DELL SERI NUMARASI ESLESMEDI", flush=True)
                        self.finish_weekly(1)
                        return

                    if result["warranty_status"] != "REVIEW_REQUIRED":

                        print("DELL BEKLENMEYEN SONUC:", result["warranty_status"], flush=True)
                        self.finish_weekly(1)
                        return

                    reason = result.get("error_message") or (
                        "Dell garanti paneli okundu ancak garanti durumu "
                        "kesin dogrulanamadi. "
                        f"Baslangic: {result.get('warranty_start')} | "
                        f"Bitis: {result.get('warranty_end')} | "
                        f"Garanti: {result.get('warranty_type')}"
                    )

                    conn = connect_db()

                    try:

                        conn.execute("BEGIN IMMEDIATE")

                        updated = conn.execute("""
                            UPDATE warranties
                            SET warranty_status = 'REVIEW_REQUIRED',
                                last_checked = ?,
                                next_check = NULL,
                                error_message = ?
                            WHERE asset_id = ?
                              AND warranty_status = 'NOT_CHECKED'
                              AND last_successful_check IS NULL
                              AND EXISTS (
                                  SELECT 1 FROM assets a
                                  WHERE a.asset_id = warranties.asset_id
                                    AND a.is_active = 1
                                    AND LOWER(TRIM(a.manufacturer)) = 'dell'
                                    AND UPPER(TRIM(a.serial_number)) = ?
                              )
                        """, (
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            reason,
                            asset_id,
                            serial.strip().upper()
                        ))

                        if updated.rowcount != 1:
                            raise RuntimeError("Dell cihaz kaydi degismis veya dogrulanamadi.")

                        conn.execute("""
                            INSERT INTO query_history (
                                asset_id,
                                manufacturer,
                                serial_number,
                                query_status,
                                message
                            )
                            VALUES (?, ?, ?, ?, ?)
                        """, (
                            asset_id,
                            "Dell",
                            serial,
                            "REVIEW_REQUIRED",
                            reason
                        ))

                        conn.commit()

                    except Exception as error:

                        conn.rollback()

                        print("DELL INCELEME KAYIT HATASI:", error, flush=True)

                        self.finish_weekly(1)
                        return

                    finally:

                        conn.close()

                    print("=" * 55)
                    print("DELL INCELEME GEREKLI:", serial)
                    print(reason)
                    print("BASARILI GARANTI KAYDI OLARAK ISARETLENMEDI.")
                    print("=" * 55, flush=True)

                    if self.batch_mode:

                        self.batch_processed += 1
                        self.batch_failed += 1

                        self.batch_asset_ids.add(asset_id)

                        self.schedule_next_batch_asset()

                        return

                    self.finish_weekly(0)
                    return

                print("=" * 50)
                print("DELL GARANTI PANELI OKUNDU")
                print("SERI NO:", serial)
                print("BASLANGIC:", result["warranty_start"])
                print("BITIS:", result["warranty_end"])
                print("DURUM:", result["warranty_status"])
                print("=" * 50)

                self.save_result(
                    automatic=True,
                    verified_result=result
                )

        except queue.Empty:

            pass

        finally:

            self.app.after(
                500,
                self.process_ui_queue
            )



    def close_weekly_browser(self):

        handle = getattr(
            self,
            "_dell_window_handle",
            None
        )

        expected_pid = getattr(
            self,
            "_dell_window_pid",
            None
        )

        if not handle:
            return

        try:

            window = get_dell_window(handle)

            if (
                expected_pid is not None
                and window.process_id() == expected_pid
            ):

                window.close()

                print(
                    "DELL PENCERESI KAPATILDI",
                    flush=True
                )

        except Exception as error:

            print(
                "PENCERE KAPATMA BILGISI:",
                error,
                flush=True
            )

        finally:

            self._dell_window_handle = None
            self._dell_window_pid = None


    def finish_weekly(self, code):

        if self.weekly_finished:
            return

        self.weekly_finished = True

        self.cancel_device_timeout()

        self.weekly_exit_code = code

        self.asset = None

        self.close_weekly_browser()

        self.app.quit()



    def cancel_device_timeout(self):

        timer = getattr(
            self,
            "device_timeout_id",
            None
        )

        if timer is not None:

            try:
                self.app.after_cancel(timer)
            except Exception:
                pass

        self.device_timeout_id = None


    def reset_device_timeout(self):

        self.cancel_device_timeout()

        self.device_timeout_id = self.app.after(
            180000,
            self.weekly_timeout
        )


    def schedule_next_batch_asset(self):

        self.cancel_device_timeout()

        self.asset = None

        if self.weekly_finished:
            return

        print(
            "SONRAKI CIHAZA GECILIYOR",
            flush=True
        )

        self.app.after(
            0,
            self.next_batch_asset
        )


    def next_batch_asset(self):

        if self.is_stop_requested():

            self.finish_weekly(2)
            return


        from brand_control import get_brand_status

        if self.weekly_finished:
            return

        info = get_brand_status("dell")

        if info["status"] != "ACTIVE":

            print(
                "DELL MARKA BEKLEMEDE. TOPLU ISLEM DURDU.",
                flush=True
            )

            self.finish_weekly(1)

            return

        self.next_asset()

        if not self.asset:

            print("=" * 60)

            print("DELL TOPLU SORGULAMA TAMAMLANDI")

            print(
                "ISLENEN:",
                self.batch_processed
            )

            print(
                "BASARILI:",
                self.batch_successful
            )

            print(
                "BASARISIZ:",
                self.batch_failed
            )

            print("=" * 60, flush=True)

            self.finish_weekly(
                0 if self.batch_failed == 0 else 1
            )

            return

        asset_id = self.asset["asset_id"]

        if asset_id in self.batch_asset_ids:

            print(
                "AYNI CIHAZ TEKRAR SECILDI. ISLEM DURDURULDU.",
                flush=True
            )

            self.finish_weekly(1)

            return

        self.ui_busy = False

        self.reset_device_timeout()

        self.open_site()



    def is_stop_requested(self):

        return (
            self.stop_file is not None
            and self.stop_file.exists()
        )


    def watch_stop_request(self):

        if self.weekly_finished:
            return

        if self.is_stop_requested():

            print(
                "DELL DURDURMA TALEBI ALINDI",
                flush=True
            )

            self.finish_weekly(2)

            return

        self.app.after(
            500,
            self.watch_stop_request
        )


    def weekly_timeout(self):

        if not self.weekly_finished:

            print("DELL SORGULAMA ZAMAN ASIMI")

            self.finish_weekly(1)


    def run(self):

        self.app.after(
            500,
            self.watch_stop_request
        )

        self.app.after(2000, self.watch_dell_panel)
        self.app.after(500, self.process_ui_queue)
        try:
            self.app.mainloop()
        finally:
            self.close_weekly_browser()

        if self.weekly_mode or self.batch_mode:

            self.app.destroy()

            return self.weekly_exit_code

        return 0


if __name__ == "__main__":

    raise SystemExit(DellWarranty().run())

