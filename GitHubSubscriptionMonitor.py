# -*- coding: utf-8 -*-
"""GitHub Subscription Monitor — bilingual Windows desktop application."""
from __future__ import annotations

import atexit
import csv
import datetime as dt
import hashlib
import html
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import tkinter as tk
from tkinter import filedialog, ttk, messagebox, simpledialog, font as tkfont

from PIL import Image, ImageDraw, ImageFont, ImageTk

import internet_connectivity
import windows_scheduler

from monitor_core import (
    APP_USER_AGENT, DEFAULT_MAX_BYTES, DEFAULT_TIMEOUT, LinkError, LinkInfo,
    _github_file_updated_at, extract_github_urls, format_relative_age, format_timestamp, inspect_link, is_newer, resolve_github_url,
    serialize_raw_link_list,
    test_github_connectivity, jalali_to_gregorian, gregorian_to_jalali,
)

APP_NAME = "GitHub Subscription Monitor"
APP_VERSION = "1.0"
APP_AUTHOR = "Mojtaba Faal"
APP_REPOSITORY = "MojtabaFaal/GitHubSubscriptionMonitor"
APP_REPOSITORY_URL = f"https://github.com/{APP_REPOSITORY}"
APP_RELEASES_URL = APP_REPOSITORY_URL + "/releases"
MAX_WORKERS = 20
POLL_MS = 100
GRIDLINE_COLOR = "#d4d8dd"
UPDATE_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000  # While the application process is running only.
STATE_SCHEMA = 3

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "settings.json"
SUBSCRIPTIONS_PATH = APP_DIR / "subscriptions.txt"
STATE_PATH = APP_DIR / "subscriptions_state.json"
ERROR_LOG_PATH = APP_DIR / "error_log.txt"

INTERNET_CONFIG = internet_connectivity.load_config()
INTERNET_ENDPOINTS = tuple(INTERNET_CONFIG["endpoints"])
INTERNET_DEFAULTS = dict(INTERNET_CONFIG.get("defaults", {}))
INTERNET_STATUS_ENDPOINT_IDS = (1, 4, 5, 7, 14, 42)
INTERNET_CATEGORY_TEXT = {
    "connectivity_check": {"fa": "آزمون اتصال", "en": "Connectivity check"},
    "connectivity_check_legacy": {"fa": "آزمون اتصال قدیمی", "en": "Legacy connectivity"},
    "dns_api": {"fa": "رابط DNS", "en": "DNS API"},
    "status_page": {"fa": "صفحه وضعیت", "en": "Status page"},
    "diagnostic_endpoint": {"fa": "نقطه تشخیصی", "en": "Diagnostic endpoint"},
    "website": {"fa": "وب‌سایت", "en": "Website"},
    "website_resource": {"fa": "منبع وب", "en": "Website resource"},
    "api": {"fa": "رابط برنامه‌نویسی", "en": "API"},
    "package_registry_api": {"fa": "مخزن بسته‌ها", "en": "Package registry"},
}


DEFAULT_SETTINGS = {
    "language": None,
    "theme": "system",
    "main_window_percent": 75,
    "show_gridlines": True,
    "schedule_enabled": False,
    "schedule_mode": "interval",
    "check_interval_minutes": 60,
    "schedule_start_date": "",
    "schedule_time": "09:00",
    "schedule_weekday": 5,
    "schedule_weeks_interval": 1,
    "schedule_month_day": 1,
    "schedule_months_interval": 1,
    "auto_update": False,
    "update_interval_minutes": 360,
    "request_timeout_seconds": 20,
    "max_file_size_mb": 25,
    "concurrency": 20,
    "internet_concurrency": 20,
    "internet_window_percent": 80,
    "last_open_file": "",
    "sort_key": "updated_at",
    "sort_reverse": True,
    "use_alternate_cdns": True,
    "settings_version": 3,
}

TEXT = {
    "window_title": {"fa": "پایشگر اشتراک‌های گیت‌هاب", "en": APP_NAME},
    "description": {
        "fa": "بررسی خودکار زمان آخرین تغییر و تعداد خطوط فایل‌های اشتراک میزبانی‌شده در GitHub",
        "en": "Automatically check the latest update time and line count of GitHub-hosted subscription files",
    },
    "menu_file": {"fa": "فایل", "en": "File"},
    "menu_options": {"fa": "آپشن", "en": "Options"},
    "menu_export": {"fa": "خروجی", "en": "Export"},
    "menu_help": {"fa": "راهنما", "en": "Help"},
    "manual_links": {"fa": "ورود دستی لینک‌ها", "en": "Enter links manually"},
    "import_clipboard": {"fa": "ورود از کلیپ‌بورد", "en": "Import from clipboard"},
    "open_file": {"fa": "باز کردن فایل", "en": "Open file"},
    "document_label": {"fa": "فایل:", "en": "File:"},
    "untitled_document": {"fa": "بدون فایل", "en": "No file open"},
    "save_document_as": {"fa": "ذخیرهٔ فهرست لینک‌ها در فایل", "en": "Choose where to save the link list"},
    "clipboard_empty": {"fa": "در کلیپ‌بورد لینک GitHub یا Gist پیدا نشد.", "en": "No GitHub or Gist links were found in the clipboard."},
    "clipboard_imported": {"fa": "از کلیپ‌بورد {added} لینک اضافه شد؛ {skipped} مورد تکراری یا نامعتبر بود.", "en": "Imported {added} clipboard link(s); {skipped} duplicate or invalid item(s) were skipped."},
    "open_file_invalid": {"fa": "این فایل حاوی لینک معتبر GitHub/Gist نیست؛ فایل فعال تغییر نکرد.", "en": "This file contains no valid GitHub/Gist links; the active document was not changed."},
    "document_opened": {"fa": "فایل باز شد: {name}", "en": "Opened file: {name}"},
    "document_saved": {"fa": "تغییرات در فایل ذخیره شد.", "en": "Changes saved to the open file."},
    "exit": {"fa": "خروج", "en": "Exit"},
    "test_internet": {"fa": "تست وجود اینترنت", "en": "Test internet connection"},
    "schedule": {"fa": "برنامه زمانبندی", "en": "Schedule"},
    "gridlines": {"fa": "نمایش خطوط جدول", "en": "Show table grid lines"},
    "settings": {"fa": "تنظیمات", "en": "Settings"},
    "update": {"fa": "آپدیت", "en": "Update"},
    "about_me": {"fa": "درباره من", "en": "About me"},
    "export_png": {"fa": "خروجی کل جدول نتایج به PNG", "en": "Export entire results table to PNG"},
    "export_jpg": {"fa": "خروجی کل جدول نتایج به JPG", "en": "Export entire results table to JPG"},
    "export_txt": {"fa": "خروجی کل جدول نتایج به TXT", "en": "Export entire results table to TXT"},
    "export_csv": {"fa": "خروجی کل جدول نتایج به CSV", "en": "Export entire results table to CSV"},
    "export_json": {"fa": "خروجی کل جدول نتایج به JSON", "en": "Export entire results table to JSON"},
    "export_jsonl": {"fa": "خروجی کل جدول نتایج به JSONL", "en": "Export entire results table to JSONL"},
    "export_xml": {"fa": "خروجی کل جدول نتایج به XML", "en": "Export entire results table to XML"},
    "export_yaml": {"fa": "خروجی کل جدول نتایج به YAML", "en": "Export entire results table to YAML"},
    "export_toml": {"fa": "خروجی کل جدول نتایج به TOML", "en": "Export entire results table to TOML"},
    "export_html": {"fa": "خروجی کل جدول نتایج به HTML", "en": "Export entire results table to HTML"},
    "export_pdf": {"fa": "خروجی کل جدول نتایج به PDF", "en": "Export entire results table to PDF"},
    "export_docx": {"fa": "خروجی کل جدول نتایج به DOCX", "en": "Export entire results table to DOCX"},
    "export_xlsx": {"fa": "خروجی کل جدول نتایج به XLSX", "en": "Export entire results table to XLSX"},
    "col_no": {"fa": "ردیف", "en": "#"},
    "col_selected": {"fa": "انتخاب", "en": "Select"},
    "col_raw": {"fa": "لینک RAW", "en": "RAW link"},
    "col_updated": {"fa": "تاریخ آخرین آپدیت", "en": "Last updated"},
    "col_lines": {"fa": "تعداد خطوط", "en": "Line count"},
    "col_file_size": {"fa": "حجم فایل", "en": "File size"},
    "col_format": {"fa": "فرمت", "en": "Format"},
    "col_age": {"fa": "مدت زمان از آپدیت", "en": "Time since update"},
    "col_owner": {"fa": "مالک", "en": "Owner"},
    "col_repository": {"fa": "نام ریپوزیتوری", "en": "Repository"},
    "col_filename": {"fa": "نام فایل", "en": "File name"},
    "col_description": {"fa": "توضیحات", "en": "Description"},
    "format_base64": {"fa": "Base64", "en": "Base64"},
    "format_normal": {"fa": "نرمال", "en": "Normal"},
    "filter_label": {"fa": "فیلتر", "en": "Filters"},
    "filter_owner": {"fa": "مالک", "en": "Owner"},
    "filter_repository": {"fa": "نام ریپوزیتوری", "en": "Repository"},
    "filter_filename": {"fa": "نام فایل", "en": "File name"},
    "filter_hint": {"fa": "فقط مالک، نام ریپوزیتوری و نام فایل فیلتر می‌شوند.", "en": "Only owner, repository and file name are filtered."},
    "filter_clear": {"fa": "پاک کردن", "en": "Clear"},
    "filter_no_match": {"fa": "موردی با این فیلتر پیدا نشد.", "en": "No rows match this filter."},
    "add_link": {"fa": "افزودن لینک", "en": "Add link"},
    "check_now": {"fa": "بررسی همه", "en": "Check all"},
    "delete_selected": {"fa": "حذف انتخاب‌شده‌ها", "en": "Delete selected"},
    "checking": {"fa": "در حال بررسی فایل‌ها…", "en": "Checking files…"},
    "force_stop": {"fa": "اتمام اجباری", "en": "Force stop"},
    "force_stopping": {"fa": "در حال توقف بررسی…", "en": "Stopping checks…"},
    "check_stopped": {"fa": "بررسی به‌صورت اجباری متوقف شد.", "en": "The check was force-stopped."},
    "check_not_running": {"fa": "در حال حاضر بررسی فعالی وجود ندارد.", "en": "No check is currently running."},
    "ready": {"fa": "آماده", "en": "Ready"},
    "online": {"fa": "اینترنت: متصل  |  تست وجود اینترنت", "en": "Internet: Connected  |  Test internet"},
    "offline": {"fa": "اینترنت: قطع  |  تست وجود اینترنت", "en": "Internet: Disconnected  |  Test internet"},
    "never_checked": {"fa": "هنوز بررسی انجام نشده است", "en": "No checks have been performed yet"},
    "empty": {"fa": "هنوز لینکی اضافه نشده است. از منوی فایل یا دکمهٔ افزودن لینک استفاده کنید.", "en": "No links have been added yet. Use File or Add link to get started."},
    "context_copy_page": {"fa": "کپی این لینک فایل RAW نشده", "en": "Copy this non-RAW file link"},
    "context_copy_raw": {"fa": "کپی این لینک فایل RAW شده", "en": "Copy this RAW file link"},
    "context_copy_selected_raw": {"fa": "کپی لینک‌های RAW شده انتخاب‌شده", "en": "Copy selected RAW links"},
    "context_copy_all_raw": {"fa": "کپی همه لینک‌های RAW شده", "en": "Copy all RAW links"},
    "context_test_row": {"fa": "تست این سطر", "en": "Check this row"},
    "context_test_selected": {"fa": "تست سطرهای انتخاب‌شده", "en": "Check selected rows"},
    "context_test_all": {"fa": "تست همه سطرهای جدول", "en": "Check all table rows"},
    "context_delete_row": {"fa": "حذف این سطر", "en": "Delete this row"},
    "context_delete_selected": {"fa": "حذف سطرهای انتخاب‌شده", "en": "Delete selected rows"},
    "context_delete_all": {"fa": "حذف همه سطرها", "en": "Delete all rows"},
    "add_hint": {"fa": "هر لینک را در یک سطر وارد کنید. لینک صفحهٔ فایل یا لینک RAW پذیرفته می‌شود.", "en": "Enter one link per line. GitHub file-page and RAW links are supported."},
    "cancel": {"fa": "انصراف", "en": "Cancel"},
    "text_files": {"fa": "فایل‌های متنی", "en": "Text files"},
    "all_files": {"fa": "همه فایل‌ها", "en": "All files"},
    "added_summary": {"fa": "تعداد {added} لینک اضافه شد؛ {skipped} مورد تکراری یا نامعتبر بود.", "en": "Added {added} link(s); {skipped} duplicate or invalid item(s) were skipped."},
    "no_selection": {"fa": "ابتدا یک یا چند سطر جدول را با ماوس، Ctrl یا Shift انتخاب کنید.", "en": "Select one or more table rows with the mouse, Ctrl or Shift."},
    "confirm_delete": {"fa": "آیا از حذف {count} سطر اطمینان دارید؟", "en": "Delete {count} row(s)?"},
    "confirm_delete_all": {"fa": "همه لینک‌ها از فهرست حذف شوند؟", "en": "Remove every link from the list?"},
    "no_rows": {"fa": "جدول خالی است.", "en": "The table is empty."},
    "internet_checking": {"fa": "در حال آزمایش اتصال به GitHub…", "en": "Testing connectivity to GitHub…"},
    "internet_ok": {"fa": "اتصال HTTPS به GitHub برقرار است.", "en": "HTTPS access to GitHub is available."},
    "internet_failed": {"fa": "اتصال به GitHub برقرار نشد: {detail}", "en": "Could not reach GitHub: {detail}"},
    "internet_window_title": {"fa": "تست وجود اینترنت", "en": "Internet connectivity test"},
    "internet_intro": {"fa": "دسترسی HTTPS به سرویس‌های اصلی و زیرساخت‌های اینترنت را بررسی می‌کند. پاسخ HTTP حتی در صورت خطای دسترسی، اتصال به میزبان را نشان می‌دهد.", "en": "Tests HTTPS reachability to major services and Internet infrastructure. An HTTP response indicates that the host was reached, even when the response is an access error."},
    "internet_provider": {"fa": "سرویس", "en": "Service"},
    "internet_endpoint": {"fa": "نشانی آزمایش", "en": "Test endpoint"},
    "internet_result": {"fa": "نتیجه", "en": "Result"},
    "internet_http": {"fa": "HTTP", "en": "HTTP"},
    "internet_elapsed": {"fa": "زمان (ms)", "en": "Time (ms)"},
    "internet_detail": {"fa": "توضیحات", "en": "Details"},
    "internet_pending": {"fa": "در انتظار", "en": "Pending"},
    "internet_reachable": {"fa": "قابل دسترس", "en": "Reachable"},
    "internet_unreachable": {"fa": "عدم دسترسی", "en": "Unreachable"},
    "internet_run_test": {"fa": "شروع / آزمایش مجدد", "en": "Start / Retest"},
    "internet_stop": {"fa": "توقف آزمایش", "en": "Stop test"},
    "internet_summary": {"fa": "آزمایش شده: {done}/{total} | آزمون موفق: {ok} | ناموفق: {failed} | نادیده‌گرفته‌شده IPv6: {ignored}", "en": "Tested: {done}/{total} | Passed: {ok} | Failed: {failed} | IPv6 ignored: {ignored}"},
    "internet_finished": {"fa": "آزمایش اینترنت پایان یافت.", "en": "Internet test completed."},
    "schedule_title": {"fa": "برنامه زمانبندی بررسی", "en": "Check schedule"},
    "schedule_enable": {"fa": "بررسی خودکار را فعال کن", "en": "Enable automatic checks"},
    "schedule_mode": {"fa": "نوع زمان‌بندی:", "en": "Schedule type:"},
    "schedule_interval_mode": {"fa": "هر چند دقیقه", "en": "Every N minutes"},
    "schedule_once": {"fa": "یک بار", "en": "Once"},
    "schedule_daily": {"fa": "روزانه", "en": "Daily"},
    "schedule_weekly": {"fa": "هفتگی", "en": "Weekly"},
    "schedule_monthly": {"fa": "ماهانه", "en": "Monthly"},
    "interval": {"fa": "فاصلهٔ بررسی (دقیقه):", "en": "Check interval (minutes):"},
    "schedule_start_date": {"fa": "تاریخ شروع:", "en": "Start date:"},
    "schedule_date_hint": {"fa": "تاریخ را به قالب سال/ماه/روز وارد کنید؛ در حالت فارسی شمسی است.", "en": "Enter year/month/day; Persian mode uses the Jalali calendar."},
    "schedule_time": {"fa": "ساعت اجرا (HH:MM):", "en": "Run time (HH:MM):"},
    "schedule_weekday": {"fa": "روز هفته:", "en": "Weekday:"},
    "schedule_every_weeks": {"fa": "تکرار هر چند هفته:", "en": "Repeat every (weeks):"},
    "schedule_month_day": {"fa": "روز ماه:", "en": "Day of month:"},
    "schedule_every_months": {"fa": "تکرار هر چند ماه:", "en": "Repeat every (months):"},
    "schedule_once_past": {"fa": "زمان شروع یک‌باره باید در آینده باشد.", "en": "The one-time start date and time must be in the future."},
    "schedule_note": {"fa": "زمان‌بندی در Task Scheduler ویندوز ثبت می‌شود و پس از خروج برنامه نیز در حساب کاربری واردشده اجرا می‌شود.", "en": "Windows Task Scheduler starts checks even after the app exits, while your Windows account is logged in."},
    "schedule_details": {"fa": "جزئیات زمان‌بندی", "en": "Schedule details"},
    "schedule_invalid": {"fa": "تنظیمات زمان‌بندی معتبر نیست؛ زمان‌بندی غیرفعال شد.", "en": "The schedule settings are invalid; scheduling has been disabled."},
    "schedule_once_expired": {"fa": "زمان اجرای یک‌باره گذشته است؛ زمان‌بندی یک‌باره غیرفعال شد.", "en": "The one-time schedule has expired and was disabled."},
    "bad_date": {"fa": "تاریخ معتبر نیست. قالب صحیح سال/ماه/روز است.", "en": "The date is invalid. Use year/month/day."},
    "settings_title": {"fa": "تنظیمات برنامه", "en": "Application settings"},
    "settings_invalid_numeric": {"fa": "لطفاً مقادیر عددی معتبر را از فهرست‌ها انتخاب کنید.", "en": "Please select valid numeric values from the lists."},
    "language": {"fa": "زبان برنامه:", "en": "Application language:"},
    "lang_fa": {"fa": "فارسی", "en": "Persian"},
    "lang_en": {"fa": "انگلیسی", "en": "English"},
    "theme": {"fa": "قالب ظاهری:", "en": "Appearance:"},
    "theme_system": {"fa": "مطابق ویندوز", "en": "System"},
    "theme_light": {"fa": "روشن", "en": "Light"},
    "theme_dark": {"fa": "تیره", "en": "Dark"},
    "window_size": {"fa": "اندازه پنجره اصلی (%):", "en": "Main window size (%):"},
    "timeout": {"fa": "مهلت درخواست شبکه (ثانیه):", "en": "Network timeout (seconds):"},
    "max_size": {"fa": "حداکثر حجم هر فایل (مگابایت):", "en": "Maximum file size (MB):"},
    "concurrency": {"fa": "تعداد بررسی هم‌زمان فایل‌ها (۱ تا ۲۰):", "en": "Concurrent file checks (1–20):"},
    "internet_concurrency": {"fa": "تعداد بررسی هم‌زمان اینترنت (۱ تا ۲۰):", "en": "Concurrent Internet checks (1–20):"},
    "internet_window_size": {"fa": "اندازه پنجره تست اینترنت (%):", "en": "Internet test window size (%):"},
    "alternate_cdns": {"fa": "در صورت محدودیت GitHub، از CDNهای جایگزین برای دریافت RAW استفاده کن", "en": "Use alternate CDNs for RAW downloads when GitHub is rate-limited"},
    "alternate_cdns_note": {"fa": "ترتیب جایگزین‌ها: ابتدا jsDelivr اصلی، سپس GitHack و Statically؛ در آخر میزبان‌های آزمایشی Fastly/Gcore/testingcf متعلق به شبکه jsDelivr امتحان می‌شوند. میزبان‌های آخر آزمایشی‌اند و سرویس مستقل محسوب نمی‌شوند. این گزینه فقط محتوای RAW را پوشش می‌دهد؛ تاریخ Commit همچنان از GitHub API می‌آید و Cache ممکن است تغییر شاخه را با کمی تأخیر نشان دهد.", "en": "Fallback order: primary jsDelivr, then GitHack and Statically; Fastly/Gcore/testingcf jsDelivr test hosts are tried last. Those hosts are experimental and are not independent providers. This applies only to RAW content; commit timestamps still require the GitHub API, and CDN caches may briefly lag behind branch updates."},
    "save_apply": {"fa": "ذخیره و اعمال", "en": "Save and apply"},
    "shortcuts": {"fa": "کلیدهای میانبر", "en": "Keyboard shortcuts"},
    "shortcuts_title": {"fa": "کلیدهای میانبر برنامه", "en": "Application keyboard shortcuts"},
    "shortcuts_selection": {"fa": "انتخاب در جدول", "en": "Table selection"},
    "shortcuts_clipboard": {"fa": "فایل و کلیپ‌بورد", "en": "Files and clipboard"},
    "shortcuts_actions": {"fa": "عملیات جدول", "en": "Table actions"},
    "shortcut_select_all": {"fa": "انتخاب تمام سطرهای قابل‌نمایش جدول", "en": "Select all visible table rows"},
    "shortcut_add_link": {"fa": "ورود دستی لینک‌ها", "en": "Enter links manually"},
    "shortcut_open_file": {"fa": "باز کردن فایل فهرست لینک‌ها", "en": "Open a subscription list file"},
    "shortcut_import_clipboard": {"fa": "افزودن لینک‌ها از کلیپ‌بورد", "en": "Import links from the clipboard"},
    "shortcut_submit_dialog": {"fa": "تأیید و ثبت فرم افزودن لینک", "en": "Submit the Add Link dialog"},
    "shortcut_copy_selected": {"fa": "کپی لینک RAW سطرهای انتخاب‌شده", "en": "Copy RAW links from selected rows"},
    "shortcut_copy_all": {"fa": "کپی تمام لینک‌های RAW جدول", "en": "Copy all RAW links in the table"},
    "shortcut_copy_page": {"fa": "کپی لینک صفحه GitHub سطر دارای Focus", "en": "Copy the GitHub file page URL of the focused row"},
    "shortcut_copy_raw": {"fa": "کپی لینک RAW سطر دارای Focus", "en": "Copy the RAW URL of the focused row"},
    "shortcut_delete_selected": {"fa": "حذف سطرهای انتخاب‌شده", "en": "Delete selected rows"},
    "shortcut_delete_all": {"fa": "حذف تمام لینک‌های جدول", "en": "Delete all table links"},
    "shortcut_check_selected": {"fa": "بررسی سطرهای انتخاب‌شده؛ اگر انتخابی نیست همه سطرها", "en": "Check selected rows, or all rows when nothing is selected"},
    "shortcut_check_all": {"fa": "بررسی تمام سطرهای جدول", "en": "Check all table rows"},
    "shortcut_check_row": {"fa": "بررسی سطر دارای Focus", "en": "Check the focused row"},
    "shortcut_toggle_row": {"fa": "تغییر وضعیت انتخاب سطر دارای Focus", "en": "Toggle selection of the focused row"},
    "shortcut_range": {"fa": "گسترش انتخاب با حفظ سطر لنگر", "en": "Extend selection while preserving the anchor row"},
    "shortcut_context": {"fa": "نمایش منوی راست‌کلیک", "en": "Open the context menu"},
    "shortcut_hide": {"fa": "انتقال برنامه به System Tray (در صورت فعال بودن) یا رفتار بستن برنامه", "en": "Hide to the System Tray (when enabled), or run the app's close behavior"},
    "settings_reset": {"fa": "بازنشانی تنظیمات", "en": "Reset settings"},
    "settings_reset_confirm": {"fa": "تنظیمات به حالت اولیه برگردد؟", "en": "Restore default settings?"},
    "schedule_saved": {"fa": "برنامه زمانبندی ذخیره شد.", "en": "The schedule has been saved."},
    "check_complete": {"fa": "بررسی تمام شد: {total} لینک، {updated} به‌روزرسانی جدید، {failed} خطا.", "en": "Check complete: {total} links, {updated} new update(s), {failed} error(s)."},
    "check_summary": {"fa": "بررسی: {done}/{total}   |   آپدیت جدید: {updated}   |   خطا: {failed}", "en": "Checked: {done}/{total}   |   New updates: {updated}   |   Errors: {failed}"},
    "update_unknown": {"fa": "نسخهٔ جدیدی پیدا نشد یا مخزن هنوز Release عمومی ندارد.", "en": "No newer version was found, or the repository has no public release yet."},
    "update_title": {"fa": "بررسی به‌روزرسانی برنامه", "en": "Application updates"},
    "update_check_now": {"fa": "بررسی اکنون", "en": "Check now"},
    "update_open_releases": {"fa": "صفحه نسخه‌ها در GitHub", "en": "Open GitHub Releases"},
    "update_auto_check": {"fa": "بررسی خودکار نسخه هنگام بازبودن برنامه فعال باشد", "en": "Automatically check for updates while the application is running"},
    "update_checking": {"fa": "در حال بررسی نسخه‌های منتشرشده…", "en": "Checking published releases…"},
    "update_check_interval": {"fa": "فاصله بررسی خودکار (دقیقه):", "en": "Automatic check interval (minutes):"},
    "update_interval_note": {"fa": "بررسی خودکار فقط تا زمانی انجام می‌شود که برنامه باز باشد یا در System Tray قرار داشته باشد.", "en": "Automatic checks run only while the app is open or in the System Tray."},
    "update_current_version": {"fa": "نسخه فعلی برنامه ({version}) به‌روز است.", "en": "The current application version ({version}) is up to date."},
    "update_not_available_repo": {"fa": "مخزن یا Release عمومی هنوز در دسترس نیست. پس از انتشار مخزن و Release، این بخش فعال می‌شود.", "en": "The public repository or Release is not available yet. This feature will work after a public Release is published."},
    "update_available": {"fa": "نسخهٔ جدید {version} منتشر شده است. صفحهٔ Releases باز شود؟", "en": "Version {version} is available. Open the Releases page?"},
    "update_offer_current": {"fa": "نسخه فعلی: {version}", "en": "Current version: {version}"},
    "update_offer_new": {"fa": "نسخه جدید: {version}", "en": "New version: {version}"},
    "update_release_notes": {"fa": "تغییرات منتشرشده در این نسخه", "en": "What's new in this release"},
    "update_release_page": {"fa": "مشاهده صفحه رسمی Releases در GitHub", "en": "View the official GitHub Releases page"},
    "update_install": {"fa": "دانلود و نصب", "en": "Download and Install"},
    "update_download_page": {"fa": "باز کردن صفحه دریافت نسخه", "en": "Open download page"},
    "update_later": {"fa": "بعداً یادآوری کن", "en": "Remind me later"},
    "update_no_asset": {"fa": "فایل اجرایی نسخه جدید در Releases پیدا نشد.", "en": "No versioned executable was found in this Release."},
    "update_no_checksum": {"fa": "برای فایل اجرایی، SHA-256 معتبر وجود ندارد؛ نصب خودکار برای امنیت انجام نمی‌شود. صفحه Releases را باز کنید.", "en": "No valid SHA-256 checksum is available for this executable. Automatic installation is disabled for safety; open the Releases page."},
    "update_confirm": {"fa": "نسخه {version} دریافت و نصب شود؟", "en": "Download and install version {version}?"},
    "update_source_mode": {"fa": "برنامه از سورس Python اجرا شده است؛ برای دریافت نسخه اجرایی، صفحه Releases باز می‌شود.", "en": "The application is running from Python source; the Releases page will open so you can download the executable."},
    "update_downloading": {"fa": "در حال دریافت فایل نسخه {version} از GitHub…", "en": "Downloading version {version} from GitHub…"},
    "update_verifying": {"fa": "در حال بررسی صحت فایل با SHA-256…", "en": "Verifying the file with SHA-256…"},
    "update_installing": {"fa": "دانلود و بررسی با موفقیت انجام شد. برنامه برای جایگزینی و اجرای نسخه جدید بسته می‌شود. در صورت نیاز درخواست UAC ویندوز را تأیید کنید.", "en": "Download and verification succeeded. The app will close so the new version can replace and relaunch it. Approve Windows UAC if required."},
    "update_checksum_failed": {"fa": "صحت فایل دانلودشده تأیید نشد؛ نصب متوقف و فایل دریافت‌شده حذف شد.", "en": "The downloaded file failed SHA-256 verification. Installation was stopped and the downloaded file was deleted."},
    "update_uac_cancelled": {"fa": "درخواست دسترسی مدیر لغو شد؛ نسخه فعلی برنامه تغییری نکرد.", "en": "The administrator permission request was cancelled. The current application was not changed."},
    "update_notification_title": {"fa": "GitHub Subscription Monitor — نسخه جدید", "en": "GitHub Subscription Monitor — New version"},
    "update_notification_body": {"fa": "نسخه {version} منتشر شده است. برای مشاهده تغییرات و نصب کلیک کنید.", "en": "Version {version} is available. Click to view the changes and install."},
    "update_current": {"fa": "نسخهٔ فعلی برنامه به‌روز است.", "en": "The application is up to date."},
    "update_not_configured": {"fa": "برای بررسی آپدیت، ابتدا مخزن عمومی برنامه با نام GitHubSubscriptionMonitor ساخته و Release منتشر شود.", "en": "Create the public GitHubSubscriptionMonitor repository and publish a Release to enable update checks."},
    "about_title": {"fa": "درباره من", "en": "About me"},
    "about_description": {"fa": "مدیریت و پایش فایل‌های اشتراک V2Ray میزبانی‌شده در GitHub؛ بررسی تاریخ آخرین Commit، شمارش خطوط و تشخیص فرمت محتوای فایل RAW.", "en": "Manage and monitor GitHub-hosted V2Ray subscription files; inspect the latest file commit, count lines and detect RAW content format."},
    "about_author": {"fa": "سازنده: Mojtaba Faal", "en": "Developer: Mojtaba Faal"},
    "about_chatgpt": {"fa": "همکاری هوش مصنوعی: ChatGPT در طراحی، برنامه‌نویسی، عیب‌یابی و بهبود رابط کاربری و قابلیت‌های برنامه کمک کرده است.", "en": "AI contribution: ChatGPT assisted with design, implementation, debugging, and improvements to the user interface and features."},
    "about_profile": {"fa": "صفحه سازنده در GitHub", "en": "Developer profile on GitHub"},
    "about_repository": {"fa": "مخزن رسمی پروژه", "en": "Official project repository"},
    "about_text": {"fa": "پایشگر اشتراک‌های گیت‌هاب\n\nنسخه {version}\nسازنده: Mojtaba Faal\n\nاین برنامه زمان آخرین Commit مربوط به هر فایل و تعداد خطوط محتوای RAW آن را از GitHub دریافت می‌کند.\n\nبرای کاهش محدودیت‌ها، درخواست‌های GitHub API به‌صورت صف‌بندی‌شده ارسال می‌شوند و در صورت محدودیت دریافت RAW، CDNهای جایگزین (در صورت فعال بودن در تنظیمات) امتحان می‌شوند. CDN جایگزین، محدودیت API مربوط به تاریخ Commit را حذف نمی‌کند.", "en": "GitHub Subscription Monitor\n\nVersion {version}\nDeveloper: Mojtaba Faal\n\nThe app reads the latest file commit timestamp and counts lines in each RAW file.\n\nGitHub API requests are serialized to reduce secondary rate limiting. If RAW content is rate-limited, alternate CDNs can be tried when enabled in Settings. CDNs do not bypass the API limit used for commit timestamps."},
    "ok": {"fa": "تأیید", "en": "OK"},
    "error": {"fa": "خطا", "en": "Error"},
    "warning": {"fa": "هشدار", "en": "Warning"},
    "info": {"fa": "اطلاعات", "en": "Information"},
    "export_empty": {"fa": "جدول نتیجه‌ای برای خروجی ندارد.", "en": "There are no rows to export."},
    "export_success": {"fa": "خروجی با موفقیت ذخیره شد:\n{path}", "en": "Export saved successfully:\n{path}"},
    "export_failed": {"fa": "ساخت فایل خروجی ناموفق بود:\n{detail}", "en": "Could not create the export file:\n{detail}"},
    "txt_delimiter": {"fa": "جداکنندهٔ ستون‌ها در فایل TXT را وارد کنید (مثلاً Tab یا |):", "en": "Enter the TXT column delimiter (for example Tab or |):"},
    "image_scale": {"fa": "ضریب اندازه تصویر (۱ تا ۳):", "en": "Image scale factor (1 to 3):"},
    "bad_delimiter": {"fa": "جداکننده باید دقیقاً یک نویسه باشد.", "en": "The delimiter must be exactly one character."},
    "bad_interval": {"fa": "فاصله بررسی باید بین ۱ تا ۱۰۰۸۰ دقیقه باشد.", "en": "The interval must be between 1 and 10080 minutes."},
    "file_missing_error": {"fa": "فایل یا مخزن پیدا نشد (HTTP 404). ممکن است حذف شده، خصوصی شده یا آدرس/شاخه/نام فایل اشتباه باشد.", "en": "File or repository not found (HTTP 404). It may have been deleted, made private, or the URL, branch or file name may be incorrect."},
    "api_rate_error": {"fa": "محدودیت درخواست GitHub فعال شده است (HTTP 403/429). کمی بعد دوباره بررسی کنید.", "en": "GitHub API rate limiting is active (HTTP 403/429). Retry later."},
    "status_ok": {"fa": "بدون خطا", "en": "OK"},
    "raw_source_received": {"fa": "دریافت از: {source}", "en": "Fetched from: {source}"},
    "status_last_modified": {"fa": "تاریخ از هدر RAW دریافت شده؛ تاریخ Commit در دسترس نبود.", "en": "Date is from the RAW Last-Modified header; the exact commit timestamp was unavailable."},
    "status_pending": {"fa": "هنوز بررسی نشده", "en": "Not checked yet"},
    "status_no_date": {"fa": "فایل دریافت شد، اما تاریخ Commit پیدا نشد.", "en": "File downloaded, but no commit timestamp was found."},
    "status_metadata_missing": {"fa": "محتوای فایل در دسترس است، اما تاریخچهٔ Commit این مسیر از API گیت‌هاب دریافت نشد.", "en": "The file content is accessible, but GitHub did not return commit history for this path."},
    "raw_access_denied": {"fa": "دسترسی به محتوای RAW رد شد (HTTP 403). ممکن است مخزن خصوصی یا دسترسی محدود شده باشد.", "en": "Access to the RAW content was denied (HTTP 403). The repository may be private or access-restricted."},
    "bad_update_interval": {"fa": "فاصله بررسی آپدیت باید بین ۱ تا ۱۰۰۸۰ دقیقه باشد.", "en": "The update interval must be between 1 and 10080 minutes."},
    "bad_time": {"fa": "ساعت اجرا را با قالب HH:MM و به‌صورت ۲۴ ساعته وارد کنید.", "en": "Enter the run time in 24-hour HH:MM format."},
    "tray_open": {"fa": "باز کردن برنامه", "en": "Open"},
    "tray_exit": {"fa": "خروج", "en": "Exit"},
    "tray_tip": {"fa": "برنامه در System Tray فعال است", "en": "Application is running in the system tray"},
    "hidden_to_tray": {"fa": "برنامه در System Tray قرار گرفت. برای باز کردن، روی آیکون آن کلیک کنید.", "en": "The app was minimized to the system tray. Click its icon to restore it."},
    "file_read_error": {"fa": "خواندن فایل ممکن نبود: {detail}", "en": "Could not read the file: {detail}"},
    "invalid_links": {"fa": "برخی لینک‌ها اضافه نشدند:\n{details}", "en": "Some links could not be added:\n{details}"},
}


def tr(language: str, key: str, **values) -> str:
    template = TEXT.get(key, {}).get(language) or TEXT.get(key, {}).get("en") or key
    try:
        return template.format(**values)
    except Exception:
        return template


def display_paragraph(text: str, language: str) -> str:
    """Explicit paragraph embedding for Tk/Windows, without isolate glyphs.

    Keep the logical string in records and exports. RLE/PDF are legacy Unicode
    bidi controls supported by Windows text layout; Latin runs remain LTR.
    """
    if not text or language != "fa":
        return text
    clean = text.translate(dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")))
    return "\u202b\u200f" + clean + "\u200f\u202c"


def format_file_size(value: int | None, language: str = "en") -> str:
    """Format exact downloaded content size using compact binary units."""
    if value is None:
        return "—"
    try:
        size = max(0, int(value))
    except (TypeError, ValueError):
        return "—"
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(size)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    if unit == "B":
        result = f"{int(amount)} {unit}"
    else:
        result = f"{amount:.2f} {unit}" if amount < 10 else f"{amount:.1f} {unit}"
    return result.translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")) if language == "fa" else result


def log_error(where: str, detail: str) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if ERROR_LOG_PATH.exists() and ERROR_LOG_PATH.stat().st_size > 2 * 1024 * 1024:
            rotated = ERROR_LOG_PATH.with_suffix(".1.txt")
            try:
                rotated.unlink(missing_ok=True)
                ERROR_LOG_PATH.replace(rotated)
            except OSError:
                pass
        with ERROR_LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{dt.datetime.now().astimezone().isoformat(timespec='seconds')}] {where}\n{detail}\n\n")
    except Exception:
        pass


def detect_language() -> str:
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            locale_names = []
            for name in ("GetUserDefaultLocaleName", "GetSystemDefaultLocaleName"):
                api = getattr(kernel32, name, None)
                if api:
                    buf = ctypes.create_unicode_buffer(85)
                    api.argtypes = [ctypes.POINTER(ctypes.c_wchar), ctypes.c_int]
                    api.restype = ctypes.c_int
                    if api(buf, len(buf)) > 0 and buf.value:
                        locale_names.append(buf.value.lower().replace("_", "-"))
            if any(value.startswith("fa") or "-ir" in value for value in locale_names):
                return "fa"
            # On Windows, every non-Persian locale defaults to English.
            return "en"
        except Exception:
            return "en"
    lang = (os.environ.get("LANG") or "").lower()
    return "fa" if lang.startswith("fa") else "en"


def detect_system_theme() -> str:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(value) else "dark"
        except Exception:
            pass
    return "light"


def load_json_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                settings.update(loaded)
        except Exception as exc:
            log_error("settings_recovery", f"{exc}\n{traceback.format_exc()}")
            try:
                SETTINGS_PATH.replace(SETTINGS_PATH.with_suffix(".corrupt.json"))
            except OSError:
                pass
    if settings.get("language") not in ("fa", "en"):
        settings["language"] = detect_language()
    if settings.get("theme") not in ("system", "light", "dark"):
        settings["theme"] = "system"
    return settings


def atomic_write_text(path: Path, text: str) -> None:
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except (OSError, UnicodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def make_app_icon(size: int = 64) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    margin = max(2, size // 18)
    draw.rounded_rectangle((margin, margin, size - margin, size - margin), radius=size // 5, fill="#1769aa")
    # File outline with a small update arrow.
    x0, y0 = size * .25, size * .16
    x1, y1 = size * .67, size * .77
    draw.rounded_rectangle((x0, y0, x1, y1), radius=size // 16, fill="#ffffff", outline="#d9ebfa", width=max(1, size // 32))
    for i, y in enumerate((.39, .51, .63)):
        draw.line((size * .34, size * y, size * .56, size * y), fill="#47728f", width=max(2, size // 22))
    draw.ellipse((size * .55, size * .53, size * .88, size * .86), fill="#2ca66f", outline="#ffffff", width=max(1, size // 24))
    draw.arc((size * .62, size * .60, size * .82, size * .80), start=200, end=45, fill="#ffffff", width=max(2, size // 20))
    draw.polygon([(size * .80, size * .58), (size * .85, size * .62), (size * .78, size * .65)], fill="#ffffff")
    return image


class DirectionalProgressbar(tk.Canvas):
    """Progress indicator that follows the application's RTL/LTR direction."""

    def __init__(self, master, maximum: float = 100.0, language: str = "en", **kwargs):
        kwargs.setdefault("height", 18)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("takefocus", 0)
        super().__init__(master, **kwargs)
        self.maximum = max(1.0, float(maximum))
        self.value = 0.0
        self.rtl = language == "fa"
        self.palette = {"bg": "#f3f5f7", "trough": "#e9edf2", "fill": "#176b35", "border": "#d4d8dd"}
        self.bind("<Configure>", self._redraw, add="+")

    def configure(self, cnf=None, **kwargs):
        maximum = kwargs.pop("maximum", None)
        value = kwargs.pop("value", None)
        result = super().configure(cnf, **kwargs)
        if maximum is not None:
            try:
                self.maximum = max(1.0, float(maximum))
            except (TypeError, ValueError):
                self.maximum = 100.0
        if value is not None:
            try:
                self.value = max(0.0, min(self.maximum, float(value)))
            except (TypeError, ValueError):
                self.value = 0.0
        else:
            self.value = min(self.value, self.maximum)
        self._redraw()
        return result

    config = configure

    def __setitem__(self, key, value):
        self.configure(**{key: value})

    def __getitem__(self, key):
        if key == "value":
            return self.value
        if key == "maximum":
            return self.maximum
        return super().__getitem__(key)

    def set_direction(self, language: str) -> None:
        self.rtl = language == "fa"
        self._redraw()

    def set_palette(self, colors: dict[str, str]) -> None:
        self.palette = {
            "bg": colors.get("bg", "#f3f5f7"),
            "trough": colors.get("heading", "#e9edf2"),
            "fill": colors.get("progress", colors.get("green", "#176b35")),
            "border": colors.get("border", "#d4d8dd"),
        }
        try:
            super().configure(background=self.palette["bg"])
        except tk.TclError:
            pass
        self._redraw()

    def _redraw(self, _event=None) -> None:
        try:
            if not self.winfo_exists():
                return
            self.delete("all")
            width = max(1, self.winfo_width())
            height = max(1, self.winfo_height())
            self.create_rectangle(0.5, 0.5, max(1.5, width - .5), max(1.5, height - .5),
                                  fill=self.palette["trough"], outline=self.palette["border"], width=1)
            left, right = 2, max(2, width - 2)
            top, bottom = 2, max(2, height - 2)
            available = max(0, right - left)
            filled = min(available, max(0, int(round(available * self.value / self.maximum))))
            if filled:
                x0 = right - filled if self.rtl else left
                x1 = right if self.rtl else left + filled
                self.create_rectangle(x0, top, max(x0, x1 - 1), max(top, bottom - 1),
                                      fill=self.palette["fill"], outline="")
        except tk.TclError:
            pass


def post_event(app, event):
    while not app.closing:
        try:
            app.event_queue.put(event, timeout=0.2)
            return
        except queue.Full:
            continue


class GitHubSubscriptionMonitor(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.settings = load_json_settings()
        self.language = self.settings["language"]
        self.theme_mode = self.settings.get("theme", "system")
        self.applied_theme = detect_system_theme() if self.theme_mode == "system" else self.theme_mode
        self.colors: dict[str, str] = {}
        self.records: list[dict[str, Any]] = []
        self.record_by_id: dict[str, dict[str, Any]] = {}
        self.sort_key = self.settings.get("sort_key", "updated_at")
        if self.sort_key not in {"updated_at", "line_count", "file_size_bytes", "original_input", "raw_url", "selected", "format", "owner", "repository", "filename", "description"}:
            self.sort_key = "updated_at"
        self.sort_reverse = bool(self.settings.get("sort_reverse", True))
        self.document_path: Path | None = None
        self.gridlines_var = tk.BooleanVar(value=bool(self.settings.get("show_gridlines", True)))
        self.event_queue: queue.Queue = queue.Queue(maxsize=256)
        self.check_running = False
        self.check_total = 0
        self.check_done = 0
        self.check_updated = 0
        self.check_failed = 0
        self.check_started_at: float | None = None
        self.context_iid: str | None = None
        self.active_iid: str | None = None
        self.table_selection_ids: set[str] = set()
        self.table_selection_anchor_id: str | None = None
        self._table_rendered_once = False
        self._link_hover_widget = None
        self._link_hover_cell: tuple[str, str] | None = None
        self._link_hover_font = None
        self._table_fit_after_id: str | None = None
        self._base_table_column_widths: dict[str, int] = {}
        self.filter_after_id: str | None = None
        self.filter_var = tk.StringVar(value="")  # retained for settings compatibility
        self.filter_vars = {
            "owner": tk.StringVar(value=""),
            "repository": tk.StringVar(value=""),
            "filename": tk.StringVar(value=""),
        }
        self.check_stop_event = threading.Event()
        self.metadata_running = False
        self.results_dirty = False
        self.pending_rows = set()
        self.last_batch = 0.0
        self.check_stop_requested = False
        self.internet_window: tk.Toplevel | None = None
        self.internet_tree: ttk.Treeview | None = None
        self.internet_table_frame: ttk.Frame | None = None
        self.internet_y_scroll: ttk.Scrollbar | None = None
        self.internet_x_scroll: ttk.Scrollbar | None = None
        self.internet_gridline_widgets: list[tk.Frame] = []
        self.internet_gridline_redraw_after_id: str | None = None
        self.table_gridline_widgets: list[tk.Frame] = []
        self.gridline_redraw_after_id: str | None = None
        self.internet_rows: dict[str, str] = {}
        self.internet_test_running = False
        self.internet_test_stop_event = threading.Event()
        self.internet_test_after_id: str | None = None
        self.internet_test_counts = {"done": 0, "ok": 0, "failed": 0, "total": 0}
        self.internet_sort_column: str | None = None
        self.internet_sort_descending = False
        self.update_dialog: tk.Toplevel | None = None
        self.update_status_label: ttk.Label | None = None
        self.update_offer_dialog: tk.Toplevel | None = None
        self.update_offer_status_label: ttk.Label | None = None
        self.update_offer_install_button: ttk.Button | None = None
        self.pending_update_release: dict[str, Any] | None = None
        self.pending_update_asset: dict[str, Any] | None = None
        self.pending_update_checksum_asset: dict[str, Any] | None = None
        self.update_download_in_progress = False
        self.update_download_cancel_event: threading.Event | None = None
        self.update_download_path: str | None = None
        self.update_download_thread: threading.Thread | None = None
        self.update_offer_widgets: dict[str, Any] = {}
        self.last_notified_update_version = str(self.settings.get("last_notified_version", ""))
        self.auto_update_var = tk.BooleanVar(value=bool(self.settings.get("auto_update", False)))
        self.schedule_after_id: str | None = None
        self.update_after_id: str | None = None
        self.internet_after_id: str | None = None
        self.queue_after_id: str | None = None
        self.relative_age_after_id: str | None = None
        self.internet_probe_pending = False
        self.update_pending = False
        self._internet_ok: bool | None = None
        self._internet_detail = ""
        self.tray_icon = None
        self.tray_thread = None
        self.closing = False
        self.window_hidden = False
        self._icon_photo = None
        self.style = ttk.Style(self)
        self._setup_style()
        self._set_app_icon()
        self._set_initial_geometry()
        self._load_records()
        # A previously saved checkbox state is restored as the actual native
        # Treeview selection; from this point onward both are one state.
        self.table_selection_ids = {record["id"] for record in self.records if record.get("selected")}
        self._build_ui()
        self._build_menus()
        self.apply_theme(save=False)
        self._refresh_language()
        self._render_table()
        self._start_tray()
        self.protocol("WM_DELETE_WINDOW", self._hide_to_tray_or_exit)
        self.bind("<Escape>", lambda _e: (self._hide_to_tray_or_exit(), "break")[1])
        self.bind("<Alt-F4>", lambda _e: (self._hide_to_tray_or_exit(), "break")[1])
        self.bind("<Unmap>", self._on_unmap, add="+")
        self.bind("<Configure>", self._remember_window_size, add="+")
        self.after(350, self._startup_tasks)
        self.scheduled_poll_id = None
        self.bind("<FocusIn>", self._refresh_ages_on_focus, add="+")

    # ------------------------------------------------------------------
    # Startup, settings and persistence
    # ------------------------------------------------------------------
    def _setup_style(self) -> None:
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass
        self.style.configure("TButton", padding=(9, 5), font=("Segoe UI", 9))
        self.style.configure("TLabel", font=("Segoe UI", 9))
        self.style.configure("Treeview", rowheight=30, borderwidth=1, relief="flat", font=("Segoe UI", 9))
        self.style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), padding=(7, 5), relief="flat", borderwidth=1)
        self.style.map("Treeview", background=[("selected", "#a9ccf5")], foreground=[("selected", "#102a43")])
        self.style.configure("Header.TLabel", font=("Segoe UI", 16, "bold"))
        self.style.configure("Subheader.TLabel", font=("Segoe UI", 9))

    def _set_app_icon(self) -> None:
        try:
            icon = make_app_icon(64)
            self._icon_photo = ImageTk.PhotoImage(icon)
            self.iconphoto(True, self._icon_photo)
            if os.name == "nt":
                # PyInstaller .spec also embeds the ICO as the executable icon.
                pass
        except Exception as exc:
            log_error("icon", str(exc))

    def _set_dialog_icon(self, window: tk.Toplevel) -> None:
        """Apply the same application icon to every child window."""
        try:
            if self._icon_photo is not None:
                window.iconphoto(True, self._icon_photo)
            if os.name == "nt":
                icon_path = APP_DIR / "app.ico"
                if icon_path.is_file():
                    window.iconbitmap(str(icon_path))
        except (tk.TclError, OSError):
            pass

    def _work_area(self) -> tuple[int, int, int, int]:
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                class RECT(ctypes.Structure):
                    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
                user32.MonitorFromWindow.restype = wintypes.HANDLE
                mon = user32.MonitorFromWindow(wintypes.HWND(self.winfo_id()), 2)
                if mon:
                    info = MONITORINFO(); info.cbSize = ctypes.sizeof(MONITORINFO)
                    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
                    user32.GetMonitorInfoW.restype = wintypes.BOOL
                    if user32.GetMonitorInfoW(mon, ctypes.byref(info)):
                        r = info.rcWork
                        return int(r.left), int(r.top), int(r.right), int(r.bottom)
            except Exception as exc:
                log_error("work_area", str(exc))
        return 0, 0, self.winfo_screenwidth(), max(400, self.winfo_screenheight() - 48)

    def _set_initial_geometry(self) -> None:
        """Apply the configured main-window percentage around the work-area center."""
        self.update_idletasks()
        left, top, right, bottom = self._work_area()
        work_width, work_height = max(1, right-left), max(1, bottom-top)
        percent = min(100, max(50, int(self.settings.get("main_window_percent", 75))))
        if percent >= 100 and self._maximize_window(self):
            return
        width = max(1, round(work_width * percent / 100))
        height = max(1, round(work_height * percent / 100))
        min_width = max(1, round(work_width * 0.50))
        min_height = max(1, round(work_height * 0.50))
        try:
            self.minsize(min_width, min_height)
        except tk.TclError:
            pass
        x = left + (work_width - width) // 2
        y = top + (work_height - height) // 2
        self.geometry(f"{width}x{height}{x:+d}{y:+d}")

    @staticmethod
    def _maximize_window(window) -> bool:
        """Maximize on Windows; use the complete monitor work area as a portable fallback."""
        try:
            window.state("zoomed")
            window.update_idletasks()
            if str(window.state()).casefold() == "zoomed":
                return True
        except tk.TclError:
            pass
        try:
            owner = window if isinstance(window, tk.Tk) else window.master
            if hasattr(owner, "_work_area"):
                left, top, right, bottom = owner._work_area()
            else:
                left, top, right, bottom = 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()
            window.state("normal")
            window.geometry(f"{max(1,right-left)}x{max(1,bottom-top)}{left:+d}{top:+d}")
            return True
        except (tk.TclError, AttributeError):
            return False

    def _remember_window_size(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self.state() == "normal" and self.winfo_width() > 350 and not self.closing:
            self._last_geometry = (self.winfo_width(), self.winfo_height())

    def _save_settings(self) -> None:
        try:
            atomic_write_json(SETTINGS_PATH, self.settings)
        except Exception as exc:
            log_error("settings_write", traceback.format_exc())

    def _read_saved_state(self) -> dict[str, dict]:
        saved_state: dict[str, dict] = {}
        if STATE_PATH.exists():
            try:
                payload = json.loads(STATE_PATH.read_text(encoding="utf-8-sig"))
                if isinstance(payload, dict) and isinstance(payload.get("records"), list):
                    for row in payload["records"]:
                        if not isinstance(row, dict):
                            continue
                        key = str(row.get("raw_url") or row.get("original_input") or "")
                        if key:
                            saved_state[key] = row
            except Exception:
                log_error("state_read", traceback.format_exc())
        return saved_state

    def _load_records(self) -> None:
        """Restore the last opened text document and its cached inspection data."""
        saved_state = self._read_saved_state()
        last_opened = str(self.settings.get("last_open_file") or "").strip()
        candidate = Path(last_opened).expanduser() if last_opened else None
        if candidate and candidate.is_file():
            self.document_path = candidate.resolve()
        elif SUBSCRIPTIONS_PATH.exists():
            # Migration from the first package, which used a fixed app-local list.
            self.document_path = SUBSCRIPTIONS_PATH.resolve()
            self.settings["last_open_file"] = str(self.document_path)
        else:
            self.document_path = None
            self.settings["last_open_file"] = ""

        if self.document_path is None:
            self._save_settings()
            return
        try:
            source_lines = self.document_path.read_text(encoding="utf-8-sig").splitlines()
        except UnicodeDecodeError:
            try:
                source_lines = self.document_path.read_text(encoding="cp1252").splitlines()
            except Exception:
                log_error("subscriptions_read", traceback.format_exc())
                source_lines = []
        except Exception:
            log_error("subscriptions_read", traceback.format_exc())
            source_lines = []

        nonempty_lines = [line.strip() for line in source_lines if line.strip() and not line.lstrip().startswith("#")]
        seen: set[str] = set()
        for raw in nonempty_lines:
            try:
                info = resolve_github_url(raw, timeout=float(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT)))
            except Exception as exc:
                log_error("document_invalid_link", f"{raw}\n{exc}")
                continue
            saved = saved_state.get(info.raw_url) or saved_state.get(raw)
            if info.raw_url not in seen:
                self.records.append(self._record_from_input(info.raw_url, saved=saved, info=info, resolve_now=False))
                seen.add(info.raw_url)
        if nonempty_lines and not self.records:
            # Never silently replace an arbitrary non-empty TXT file with an empty list.
            log_error("document_invalid", f"No valid GitHub links in previously opened file: {self.document_path}")
            self.document_path = None
            self.settings["last_open_file"] = ""
            self._save_settings()
            return
        self._sort_records()
        # The active TXT file always mirrors the canonical RAW-only table order.
        self._save_data()

    def _record_from_input(self, value: str, *, saved: dict | None = None,
                           info: LinkInfo | None = None, resolve_now: bool = True) -> dict[str, Any]:
        saved = saved or {}
        original = value.strip()
        if info is None and resolve_now:
            try:
                info = resolve_github_url(original, timeout=float(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT)))
            except Exception as exc:
                record_id = hashlib.sha256(original.encode("utf-8")).hexdigest()[:16]
                return {
                    "id": record_id, "original_input": original, "page_url": original, "raw_url": "",
                    "link_info": None, "selected": bool(saved.get("selected", False)),
                    "updated_at": saved.get("updated_at"), "line_count": saved.get("line_count"),
                    "file_size_bytes": saved.get("file_size_bytes"),
                    "format": saved.get("format"),
                    "last_modified": saved.get("last_modified"),
                    "metadata_source": saved.get("metadata_source"),
                    "cdn_url": saved.get("cdn_url"), "cdn_etag": saved.get("cdn_etag"),
                    "cdn_last_modified": saved.get("cdn_last_modified"),
                    "raw_source_name": saved.get("raw_source_name"),
                    "owner": saved.get("owner", ""), "repository": saved.get("repository", ""),
                    "filename": saved.get("filename", ""), "description": str(exc),
                    "last_checked": saved.get("last_checked"), "updated_this_check": False,
                    "content_error": str(exc), "metadata_error": None, "last_error": str(exc),
                }
        if info is None:
            info_data = saved.get("link_info") or {}
            try:
                info = LinkInfo(**info_data)
            except Exception:
                info = None
        record_id = hashlib.sha256((info.raw_url if info else original).encode("utf-8")).hexdigest()[:16]
        return {
            "id": record_id,
            "original_input": original,
            "page_url": info.page_url if info else saved.get("page_url", original),
            "raw_url": info.raw_url if info else saved.get("raw_url", ""),
            "link_info": info.__dict__ if info else saved.get("link_info"),
            "owner": (info.owner if info else saved.get("owner", "")) or "",
            "repository": (info.repo if info else saved.get("repository", "")) or (f"Gist {info.gist_id}" if info and info.kind == "gist" else ""),
            "filename": ((info.path.rsplit("/", 1)[-1] if info and info.path else info.gist_filename if info else "") or saved.get("filename", "")),
            "description": saved.get("description", ""),
            "selected": bool(saved.get("selected", False)),
            "updated_at": saved.get("updated_at"),
            "line_count": saved.get("line_count"),
            "file_size_bytes": saved.get("file_size_bytes"),
            "format": saved.get("format"),
            "last_modified": saved.get("last_modified"),
            "metadata_source": saved.get("metadata_source"),
            "last_checked": saved.get("last_checked"),
            "updated_this_check": bool(saved.get("updated_this_check", False)),
            "content_error": saved.get("content_error"),
            "metadata_error": saved.get("metadata_error"),
            "last_error": saved.get("last_error"),
            "etag": saved.get("etag"),
            "cdn_url": saved.get("cdn_url"),
            "cdn_etag": saved.get("cdn_etag"),
            "cdn_last_modified": saved.get("cdn_last_modified"),
            "raw_source_name": saved.get("raw_source_name"),
        }

    def _save_data(self) -> None:
        """Persist the active document as one canonical RAW URL per line."""
        try:
            unique: list[dict] = []
            seen: set[str] = set()
            for record in self.records:
                key = record.get("raw_url") or record.get("original_input")
                if key and key not in seen:
                    unique.append(record)
                    seen.add(key)
            self.records = unique
            self._sort_records()
            self.record_by_id = {record["id"]: record for record in self.records}
            self.settings["sort_key"] = self.sort_key
            self.settings["sort_reverse"] = self.sort_reverse

            if self.document_path is not None:
                raw_links = [record.get("raw_url", "") for record in self.records]
                atomic_write_text(self.document_path, serialize_raw_link_list(raw_links))
                self.settings["last_open_file"] = str(self.document_path)
            atomic_write_json(STATE_PATH, {
                "schema": STATE_SCHEMA,
                "document_path": str(self.document_path) if self.document_path else "",
                "records": self.records,
            })
            if self.document_path is not None:
                self._save_settings()
        except Exception as exc:
            log_error("data_write", traceback.format_exc())
            self._set_status(f"Could not save subscription data: {exc}")

    def _startup_tasks(self) -> None:
        self._show_update_install_error_notice()
        # Loading an existing list must never start network checks automatically.
        # The user can start a check manually or via the explicitly enabled schedule.
        self._schedule_next_check()
        if self.settings.get("auto_update", False):
            self._schedule_update_check(1800)
        self._process_queue()

    # ------------------------------------------------------------------
    # Main user interface
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.configure(padx=0, pady=0)
        self.menu_bar_frame = ttk.Frame(self, padding=(8, 2, 8, 2))
        self.menu_bar_frame.pack(side="top", fill="x")
        self.header = ttk.Frame(self, padding=(12, 9, 12, 7))
        self.header.pack(fill="x")
        self.header_title = ttk.Label(self.header, text=APP_NAME, style="Header.TLabel")
        self.header_title.pack(side="right" if self.language == "fa" else "left")
        self.version_label = ttk.Label(self.header, text=f"v{APP_VERSION}", foreground="#687482", font=("Segoe UI", 9, "bold"))
        self.version_label.pack(side="right" if self.language == "fa" else "left", padx=(8, 0) if self.language == "fa" else (0, 8))
        self.description_label = ttk.Label(self.header, text="", style="Subheader.TLabel", anchor="e" if self.language == "fa" else "w", justify="right" if self.language == "fa" else "left")
        self.description_label.pack(side="right" if self.language == "fa" else "left", fill="x", expand=True, padx=14)

        self.action_frame = ttk.Frame(self, padding=(12, 0, 12, 8))
        self.action_frame.pack(fill="x")
        self.add_button = ttk.Button(self.action_frame, text="", command=self.open_add_dialog)
        self.check_button = ttk.Button(self.action_frame, text="", command=lambda: self.check_all(automatic=False))
        self.delete_button = ttk.Button(self.action_frame, text="", command=self.delete_checked)
        self.stop_button = ttk.Button(self.action_frame, text="", command=self.stop_check, state="disabled")
        action_side = "right" if self.language == "fa" else "left"
        for button in (self.add_button, self.check_button, self.delete_button):
            button.pack(side=action_side, padx=3)

        self.progress_frame = ttk.Frame(self, padding=(12, 0, 12, 7))
        self.progress_frame.pack(fill="x")
        self.progress = DirectionalProgressbar(self.progress_frame, maximum=100, language=self.language)
        self.progress.pack(fill="x")
        self.summary_label = ttk.Label(self.progress_frame, text="", anchor="e" if self.language == "fa" else "w")
        self.summary_label.pack(fill="x", pady=(4, 0))

        self.table_frame = ttk.Frame(self, padding=(12, 0, 12, 12))
        self.table_frame.pack(fill="both", expand=True)
        self.filter_frame = ttk.Frame(self.table_frame, padding=(0, 0, 0, 9))
        self.filter_frame.pack(fill="x")
        self.filter_frame.columnconfigure(0, weight=1, uniform="subscription_filter")
        self.filter_frame.columnconfigure(1, weight=1, uniform="subscription_filter")
        self.filter_frame.columnconfigure(2, weight=1, uniform="subscription_filter")
        self.filter_groups: dict[str, ttk.Frame] = {}
        self.filter_labels: dict[str, ttk.Label] = {}
        self.filter_entries: dict[str, ttk.Entry] = {}
        for key in ("owner", "repository", "filename"):
            group = ttk.Frame(self.filter_frame)
            self.filter_groups[key] = group
            label = ttk.Label(group, text=tr(self.language, "filter_" + key), anchor="e" if self.language == "fa" else "w")
            label.pack(fill="x", pady=(0, 2))
            entry = ttk.Entry(group, textvariable=self.filter_vars[key], justify="right" if self.language == "fa" else "left")
            entry.pack(fill="x")
            entry.bind("<Escape>", lambda _e, name=key: (self.filter_vars[name].set(""), "break")[1])
            self.filter_vars[key].trace_add("write", self._schedule_filter_refresh)
            self.filter_labels[key] = label
            self.filter_entries[key] = entry
        self.filter_tools = ttk.Frame(self.filter_frame, padding=(6, 0, 0, 0))
        self.filter_title_label = ttk.Label(self.filter_tools, text=tr(self.language, "filter_label"),
                                            font=("Segoe UI", 9, "bold"),
                                            anchor="e" if self.language == "fa" else "w")
        self.filter_title_label.pack(fill="x", pady=(0, 2))
        self.filter_hint_label = ttk.Label(self.filter_tools, text=tr(self.language, "filter_hint"),
                                           wraplength=190, foreground="#687482",
                                           justify="right" if self.language == "fa" else "left",
                                           anchor="e" if self.language == "fa" else "w")
        self.filter_hint_label.pack(fill="x", pady=(0, 5))
        self.filter_clear_button = ttk.Button(self.filter_tools, text=tr(self.language, "filter_clear"), command=self._clear_filters)
        self.filter_clear_button.pack(anchor="e" if self.language == "fa" else "w")
        # Keep the action and label apart from the three actual filter inputs.
        self.filter_tools.grid(row=0, column=3, rowspan=2, sticky="nsew", padx=(14, 0))
        self.tree_frame = ttk.Frame(self.table_frame, relief="solid", borderwidth=1)
        self.tree_frame.pack(fill="both", expand=True)
        self.columns = ("no", "selected", "owner", "repository", "filename", "raw", "format", "updated_at", "age", "line_count", "file_size_bytes", "description")
        self.column_titles = {}
        self.tree = ttk.Treeview(self.tree_frame, columns=self.columns, show="headings", selectmode="extended")
        self.vscroll = ttk.Scrollbar(self.tree_frame, orient="vertical", command=self.tree.yview)
        self.hscroll = ttk.Scrollbar(self.tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=self._table_tree_y_scroll, xscrollcommand=self._table_tree_x_scroll)
        self.vscroll.grid(row=0, column=2 if self.language == "fa" else 0, sticky="ns")
        self.tree.grid(row=0, column=1, sticky="nsew")
        self.hscroll.grid(row=1, column=1, sticky="ew")
        self.tree_frame.rowconfigure(0, weight=1)
        self.tree_frame.columnconfigure(1, weight=1)
        self.tree.bind("<Button-1>", self._tree_click)
        self.tree.bind("<ButtonRelease-1>", self._remember_table_selection, add="+")
        self.tree.bind("<KeyRelease>", self._remember_table_selection, add="+")
        self.tree.bind("<KeyPress>", self._tree_key_selection, add="+")
        self.tree.bind("<<TreeviewSelect>>", self._remember_table_selection, add="+")
        self.tree.bind("<Button-3>", self._show_context_menu)
        self.tree.bind("<Shift-F10>", self._show_context_menu_keyboard)
        self.tree.bind("<space>", self._toggle_focused_checkbox)
        self.tree.bind("<Control-a>", self._shortcut_select_all)
        self.tree.bind("<Control-A>", self._shortcut_select_all)
        self.tree.bind("<Control-c>", self._shortcut_copy_selected)
        self.tree.bind("<Control-C>", self._shortcut_copy_selected)
        self.tree.bind("<Control-Shift-c>", self._shortcut_copy_all)
        self.tree.bind("<Control-Shift-C>", self._shortcut_copy_all)
        self.tree.bind("<Delete>", self._shortcut_delete_selected)
        self.tree.bind("<Control-Shift-Delete>", self._shortcut_delete_all)
        self.tree.bind("<Control-v>", self._shortcut_import_clipboard)
        self.tree.bind("<Control-V>", self._shortcut_import_clipboard)
        self.tree.bind("<Control-o>", self._shortcut_open_file)
        self.tree.bind("<Control-O>", self._shortcut_open_file)
        self.tree.bind("<Control-n>", self._shortcut_add_link)
        self.tree.bind("<Control-N>", self._shortcut_add_link)
        self.tree.bind("<Control-r>", self._shortcut_check_all)
        self.tree.bind("<Control-R>", self._shortcut_check_all)
        self.tree.bind("<F5>", self._shortcut_check_selected_or_all)
        self.tree.bind("<Control-Shift-r>", self._shortcut_check_row)
        self.tree.bind("<Control-Shift-R>", self._shortcut_check_row)
        self.tree.bind("<Control-Shift-p>", self._shortcut_copy_context_page)
        self.tree.bind("<Control-Shift-P>", self._shortcut_copy_context_page)
        self.tree.bind("<Control-Shift-l>", self._shortcut_copy_context_raw)
        self.tree.bind("<Control-Shift-L>", self._shortcut_copy_context_raw)
        self.tree.bind("<Motion>", self._update_link_hover, add="+")
        self.tree.bind("<Leave>", self._schedule_link_hover_leave, add="+")
        self.tree.bind("<Configure>", self._schedule_table_gridlines, add="+")
        self.tree.bind("<Configure>", self._schedule_table_column_fit, add="+")
        self.tree.bind("<Expose>", self._schedule_table_gridlines, add="+")
        self.context_menu = tk.Menu(self, tearoff=0, font=("Segoe UI", 9))

        self.empty_label = ttk.Label(self.tree_frame, text="", anchor="center", justify="center")
        self.empty_label.place(relx=.5, rely=.5, anchor="center")

        self.status_frame = ttk.Frame(self, padding=(10, 4, 10, 4), relief="sunken", borderwidth=1)
        self.status_frame.pack(side="bottom", fill="x")
        self.internet_label = ttk.Label(self.status_frame, text="تست وجود اینترنت" if self.language == "fa" else "Internet test", anchor="w", cursor="hand2")
        self.internet_label.pack(side="left")
        self.internet_label.bind("<Button-1>", lambda _e: self.open_internet_test_window())
        self.document_label = ttk.Label(self.status_frame, text="", anchor="e" if self.language == "fa" else "w")
        self.document_label.pack(side="right", padx=(10, 0))
        self.status_label = ttk.Label(self.status_frame, text="", anchor="e" if self.language == "fa" else "w")
        self.status_label.pack(side="right" if self.language == "fa" else "left", fill="x", expand=True, padx=10)
        self._configure_columns()
        self._refresh_document_label()
        self._refresh_layout_direction()

    def _refresh_language(self) -> None:
        self.title(tr(self.language, "window_title"))
        self.header_title.configure(text=tr(self.language, "window_title"))
        self.description_label.configure(text=display_paragraph(tr(self.language, "description"), self.language), anchor="e" if self.language == "fa" else "w", justify="right" if self.language == "fa" else "left")
        self.add_button.configure(text=tr(self.language, "add_link"))
        self.check_button.configure(text=tr(self.language, "check_now"))
        self.delete_button.configure(text=tr(self.language, "delete_selected"))
        self.stop_button.configure(text=tr(self.language, "force_stop"))
        self.filter_clear_button.configure(text=tr(self.language, "filter_clear"))
        self.filter_title_label.configure(text=tr(self.language, "filter_label"), anchor="e" if self.language == "fa" else "w")
        self.filter_hint_label.configure(text=tr(self.language, "filter_hint"),
                                         justify="right" if self.language == "fa" else "left",
                                         anchor="e" if self.language == "fa" else "w")
        self.filter_clear_button.pack_configure(anchor="e" if self.language == "fa" else "w")
        for key in ("owner", "repository", "filename"):
            self.filter_labels[key].configure(text=tr(self.language, "filter_" + key), anchor="e" if self.language == "fa" else "w")
            self.filter_entries[key].configure(justify="right" if self.language == "fa" else "left")
        self._configure_columns()
        self.progress.set_direction(self.language)
        self._build_context_menu()
        self._refresh_empty_state()
        self._set_status_direction()
        self._refresh_document_label()
        if getattr(self, "update_interval_label", None) is not None:
            try:
                self.update_interval_label.configure(
                    text=tr(self.language, "update_check_interval"),
                    justify="right" if self.language == "fa" else "left",
                    anchor="e" if self.language == "fa" else "w",
                )
                self.update_interval_note_label.configure(
                    text=tr(self.language, "update_interval_note"),
                    justify="right" if self.language == "fa" else "left",
                    anchor="e" if self.language == "fa" else "w",
                )
            except tk.TclError:
                self.update_interval_label = None
        if self._internet_ok is not None:
            self._update_internet_status(self._internet_ok, self._internet_detail)
        else:
            self.internet_label.configure(text="تست وجود اینترنت" if self.language == "fa" else "Internet test")
        self._update_tray_language()
        self._refresh_layout_direction()
        self._render_table()
        self._schedule_table_gridlines()
        self._schedule_network_gridlines()

    def _configure_columns(self) -> None:
        title_keys = ("no", "selected", "owner", "repository", "filename", "raw", "format",
                      "updated", "age", "lines", "file_size", "description")
        titles = {key: tr(self.language, f"col_{key}") for key in title_keys}
        # The RAW column is deliberately named plainly: the small chain icon in
        # each row communicates that it is an actionable link.
        titles["raw"] = "RAW"
        self.column_titles = titles
        if not hasattr(self, "tree"):
            return
        display = tuple(reversed(self.columns)) if self.language == "fa" else self.columns
        self.tree.configure(displaycolumns=display)
        widths = {
            "no": 52, "selected": 62, "owner": 118, "repository": 158,
            "filename": 150, "raw": 58, "format": 80, "updated_at": 178,
            "age": 148, "line_count": 85, "file_size_bytes": 105,
            "description": 245,
        }
        self._base_table_column_widths = dict(widths)
        title_key = {
            "updated_at": "updated", "line_count": "lines",
            "file_size_bytes": "file_size",
        }
        centered = {"no", "selected", "raw", "format", "updated_at", "age", "line_count", "file_size_bytes"}
        # Owner, repository and file names are identifiers, not localized prose:
        # they stay LTR and left-aligned even in the Persian interface.
        for key in self.columns:
            if key in centered:
                anchor = "center"
            elif key in {"owner", "repository", "filename"}:
                anchor = "w"
            else:
                anchor = "e" if self.language == "fa" else "w"
            title = titles[title_key.get(key, key)]
            self.tree.heading(
                key, text=title, anchor="center" if key in centered else anchor,
                command=(lambda col=key: self._sort_by(col)) if key not in ("no", "selected") else "",
            )
            self.tree.column(key, width=widths[key], minwidth=widths[key],
                             stretch=False, anchor=anchor)
        if hasattr(self, "vscroll"):
            self.vscroll.grid_configure(column=2 if self.language == "fa" else 0)
        self._schedule_table_column_fit()

    def _schedule_table_column_fit(self, *_args) -> None:
        """Queue a width recalculation after language changes and viewport resizes."""
        if self.closing or not hasattr(self, "tree") or self._table_fit_after_id is not None:
            return
        try:
            self._table_fit_after_id = self.after_idle(self._fit_table_columns)
        except tk.TclError:
            self._table_fit_after_id = None

    def _fit_table_columns(self) -> None:
        """Use spare viewport width in the description column, avoiding trailing gaps."""
        self._table_fit_after_id = None
        if not hasattr(self, "tree"):
            return
        try:
            viewport_width = int(self.tree.winfo_width())
            if viewport_width <= 2:
                return
            base = self._base_table_column_widths or {}
            total = sum(base.get(key, 0) for key in self.columns)
            spare = max(0, viewport_width - total - 4)
            for key in self.columns:
                width = base.get(key, int(self.tree.column(key, "width")))
                if key == "description":
                    width += spare
                self.tree.column(key, width=width, minwidth=base.get(key, width), stretch=False)
        except (tk.TclError, ValueError, TypeError):
            return

    def _refresh_layout_direction(self) -> None:
        """Apply one coherent RTL/LTR direction to the main window and status area."""
        rtl = self.language == "fa"
        anchor = "e" if rtl else "w"
        justify = "right" if rtl else "left"
        side = "right" if rtl else "left"
        opposite = "left" if rtl else "right"
        for widget in (self.header_title, self.version_label, self.description_label):
            try:
                widget.pack_configure(side=side)
            except tk.TclError:
                pass
        self.header_title.configure(anchor=anchor, justify=justify)
        self.version_label.configure(anchor=anchor, justify=justify)
        self.description_label.configure(anchor=anchor, justify=justify)
        for widget in (self.add_button, self.check_button, self.delete_button, self.stop_button):
            try:
                widget.pack_configure(side=side)
            except tk.TclError:
                pass
        self.summary_label.configure(anchor=anchor, justify=justify)
        for key, column in (("owner", 2 if rtl else 0), ("repository", 1), ("filename", 0 if rtl else 2)):
            self.filter_groups[key].grid_configure(row=0, column=column, sticky="ew", padx=4)
        self.filter_tools.grid_configure(column=3, sticky="nsew", padx=(14, 0))
        self.document_label.configure(anchor=anchor)
        self.status_label.configure(anchor=anchor, justify=justify)
        # The internet indicator is the primary status action; place it on the
        # leading edge and the open document on the trailing edge.
        self.internet_label.configure(anchor=anchor, justify=justify)
        self.internet_label.pack_configure(side=side)
        self.document_label.pack_configure(side=opposite)
        self.status_label.pack_configure(side=side, anchor=anchor)
        self.tree.configure(displaycolumns=tuple(reversed(self.columns)) if rtl else self.columns)
        self._schedule_table_column_fit()
        self.progress.set_direction(self.language)

    def _build_menus(self) -> None:
        for child in self.menu_bar_frame.winfo_children():
            child.destroy()
        definitions = [
            ("file", "menu_file", [
                ("command", "manual_links", self.open_add_dialog),
                ("command", "import_clipboard", self.import_clipboard),
                ("separator", None, None),
                ("command", "open_file", self.open_file),
                ("separator", None, None),
                ("command", "exit", self.exit_application),
            ]),
            ("options", "menu_options", [
                ("command", "test_internet", self.open_internet_test_window),
                ("command", "schedule", self.open_schedule_dialog),
                ("check", "gridlines", self._toggle_gridlines),
                ("command", "settings", self.open_settings_dialog),
            ]),
            ("export", "menu_export", [
                ("command", "export_png", lambda: self.export_results("png")),
                ("command", "export_jpg", lambda: self.export_results("jpg")),
                ("separator", None, None),
                ("command", "export_txt", lambda: self.export_results("txt")),
                ("command", "export_csv", lambda: self.export_results("csv")),
                ("command", "export_json", lambda: self.export_results("json")),
                ("command", "export_jsonl", lambda: self.export_results("jsonl")),
                ("command", "export_xml", lambda: self.export_results("xml")),
                ("command", "export_yaml", lambda: self.export_results("yaml")),
                ("command", "export_toml", lambda: self.export_results("toml")),
                ("separator", None, None),
                ("command", "export_html", lambda: self.export_results("html")),
                ("command", "export_pdf", lambda: self.export_results("pdf")),
                ("command", "export_docx", lambda: self.export_results("docx")),
                ("command", "export_xlsx", lambda: self.export_results("xlsx")),
            ]),
            ("help", "menu_help", [
                ("command", "shortcuts", self.open_shortcuts_dialog),
                ("separator", None, None),
                ("command", "update", self.open_update_dialog),
                ("command", "about_me", self.open_about),
            ]),
        ]
        side = "right" if self.language == "fa" else "left"
        for _name, label_key, commands in definitions:
            button = tk.Menubutton(self.menu_bar_frame, text=tr(self.language, label_key), relief="flat", borderwidth=0,
                                   padx=11, pady=4, font=("Segoe UI", 9), cursor="hand2",
                                   anchor="e" if self.language == "fa" else "w",
                                   justify="right" if self.language == "fa" else "left")
            menu = tk.Menu(button, tearoff=0, font=("Segoe UI", 9))
            button.configure(menu=menu)
            for kind, key, command in commands:
                if kind == "separator":
                    menu.add_separator()
                elif kind == "check":
                    menu.add_checkbutton(label=display_paragraph(tr(self.language, key), self.language), variable=self.gridlines_var, command=command)
                else:
                    menu.add_command(label=display_paragraph(tr(self.language, key), self.language), command=command)
            if self.language == "fa" and sys.platform == "win32":
                def open_native(event, b=button, entries=commands):
                    if self._windows_rtl_popup(b.winfo_rootx() + b.winfo_width(),
                                               b.winfo_rooty() + b.winfo_height(),
                                               menu_entries=entries):
                        return "break"
                button.bind("<Button-1>", open_native)
                button.bind("<Return>", open_native)
                button.bind("<space>", open_native)
            button.pack(side=side)
        self._style_menu_bar()

    def _style_menu_bar(self) -> None:
        try:
            c = self.colors or {}
            for child in self.menu_bar_frame.winfo_children():
                child.configure(bg=c.get("surface", "#ffffff"), fg=c.get("fg", "#20252b"),
                                activebackground=c.get("select", "#a9ccf5"), activeforeground=c.get("select_fg", "#102a43"))
                try:
                    menu = child.cget("menu")
                    self.nametowidget(menu).configure(bg=c.get("surface", "#ffffff"), fg=c.get("fg", "#20252b"),
                                                       activebackground=c.get("select", "#a9ccf5"), activeforeground=c.get("select_fg", "#102a43"))
                except Exception:
                    pass
        except tk.TclError:
            pass

    @staticmethod
    def _format_shortcut_label(shortcut: str, description: str, rtl: bool, separator: str = "   ") -> str:
        """Format an LTR key chord followed by its label without Unicode isolates.

        A single, widely supported RLM sets the paragraph direction in Persian.
        The Latin shortcut then forms its normal implicit LTR run. Avoid LRI/PDI:
        some Windows/Tk font and text-rendering combinations expose those newer
        isolate controls as visible missing-glyph labels.
        """
        direction_mark = "\u200f" if rtl else ""
        return f"{direction_mark}{shortcut}{separator}{description}"

    def _context_menu_label(self, key: str, shortcut: str = "") -> str:
        command_text = tr(self.language, key)
        rtl = self.language == "fa"
        if not shortcut:
            return f"\u200f{command_text}" if rtl else command_text
        return self._format_shortcut_label(shortcut, command_text, rtl)

    def _build_context_menu(self) -> None:
        self.context_menu.delete(0, "end")
        self._popup_entries = []
        for key, shortcut, command in (
            ("context_copy_page", "Ctrl+Shift+P", self.copy_context_page),
            ("context_copy_raw", "Ctrl+Shift+L", self.copy_context_raw),
            ("context_copy_selected_raw", "Ctrl+C", self.copy_selected_raw),
            ("context_copy_all_raw", "Ctrl+Shift+C", self.copy_all_raw),
        ):
            self._popup_entries.append((key, shortcut, command))
            self.context_menu.add_command(label=self._context_menu_label(key, shortcut), command=command)
        self._popup_entries.append(None)
        self.context_menu.add_separator()
        for key, shortcut, command in (
            ("context_test_row", "Ctrl+Shift+R", self.check_context_row),
            ("context_test_selected", "F5", self.check_selected_rows),
            ("context_test_all", "Ctrl+R", self.check_all_rows),
        ):
            self._popup_entries.append((key, shortcut, command))
            self.context_menu.add_command(label=self._context_menu_label(key, shortcut), command=command)
        self._popup_entries.append(None)
        self.context_menu.add_separator()
        for key, shortcut, command in (
            ("context_delete_row", "Delete", self.delete_context_row),
            ("context_delete_selected", "Delete", self.delete_checked),
            ("context_delete_all", "Ctrl+Shift+Delete", self.delete_all),
        ):
            self._popup_entries.append((key, shortcut, command))
            self.context_menu.add_command(label=self._context_menu_label(key, shortcut), command=command)

    def apply_theme(self, *, save: bool = False) -> None:
        mode = detect_system_theme() if self.theme_mode == "system" else self.theme_mode
        self.applied_theme = mode
        if mode == "dark":
            self.colors = {
                "bg": "#1b222b", "surface": "#252e39", "field": "#202832", "fg": "#e7edf3",
                "muted": "#aab5c2", "border": "#3b4653", "heading": "#303b48", "stripe": "#293440",
                "plain": "#222b35", "select": "#315f8a", "select_fg": "#ffffff", "green": "#7bd69b",
                "red": "#ff9292", "amber": "#f2c879", "link": "#88c4ff", "link_hover": "#ffd37a", "progress": "#55a8ed",
            }
        else:
            self.colors = {
                "bg": "#f3f5f7", "surface": "#ffffff", "field": "#ffffff", "fg": "#20252b",
                "muted": "#626d78", "border": "#d4d8dd", "heading": "#e9edf2", "stripe": "#f1f3f5",
                "plain": "#ffffff", "select": "#a9ccf5", "select_fg": "#102a43", "green": "#176b35",
                "red": "#a32626", "amber": "#97651b", "link": "#075eae", "link_hover": "#b44700", "progress": "#2386d1",
            }
        c = self.colors
        try:
            self.configure(background=c["bg"])
            self.style.configure("TFrame", background=c["bg"])
            self.style.configure("TLabel", background=c["bg"], foreground=c["fg"])
            self.style.configure("Header.TLabel", background=c["bg"], foreground=c["fg"], font=("Segoe UI", 16, "bold"))
            self.style.configure("Subheader.TLabel", background=c["bg"], foreground=c["muted"], font=("Segoe UI", 9))
            self.style.configure("TButton", background=c["surface"], foreground=c["fg"], padding=(9, 5), borderwidth=1)
            self.style.map("TButton", background=[("active", c["heading"]), ("disabled", c["bg"])], foreground=[("disabled", c["muted"])])
            self.style.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"], insertcolor=c["fg"])
            self.style.configure("TCombobox", fieldbackground=c["field"], foreground=c["fg"])
            grid_width = 1 if self.gridlines_var.get() else 0
            grid_color = GRIDLINE_COLOR  # Fixed light-gray cell borders in both themes.
            self.style.configure("Treeview", background=c["plain"], fieldbackground=c["plain"], foreground=c["fg"],
                                 rowheight=31, borderwidth=grid_width, relief="solid" if grid_width else "flat",
                                 bordercolor=grid_color, lightcolor=grid_color, darkcolor=grid_color)
            self.style.configure("Treeview.Heading", background=c["heading"], foreground=c["fg"], borderwidth=grid_width,
                                 relief="solid" if grid_width else "flat", bordercolor=grid_color,
                                 lightcolor=grid_color, darkcolor=grid_color, padding=(7, 5))
            if hasattr(self, "tree_frame"):
                self.tree_frame.configure(relief="solid" if grid_width else "flat", borderwidth=grid_width)
            if getattr(self, "internet_table_frame", None) is not None:
                try:
                    self.internet_table_frame.configure(relief="solid" if grid_width else "flat", borderwidth=grid_width)
                except tk.TclError:
                    pass
            self.style.map("Treeview", background=[("selected", c["select"])], foreground=[("selected", c["select_fg"])])
            self.tree.tag_configure("stripe", background=c["stripe"])
            self.tree.tag_configure("plain", background=c["plain"])
            self.tree.tag_configure("new", foreground=c["green"], background=c["plain"])
            self.tree.tag_configure("error", foreground=c["red"])
            self.tree.tag_configure("warning", foreground=c["amber"])
            self.tree.tag_configure("link", foreground=c["link"])
            self.tree.tag_configure("new_link", foreground=c["green"])
            self.tree.tag_configure("error", foreground=c["red"], background=c["plain"])
            self.tree.tag_configure("warning", foreground=c["amber"], background=c["plain"])
            self.progress.set_palette(c)
            if self.internet_progress is not None:
                self.internet_progress.set_palette(c)
            if self.internet_tree is not None:
                try:
                    self.internet_tree.tag_configure("passed", foreground=c["green"])
                    self.internet_tree.tag_configure("failed", foreground=c["red"])
                    self.internet_tree.tag_configure("pending", foreground=c["muted"])
                except tk.TclError:
                    pass
            self._style_menu_bar()
            if hasattr(self, "status_frame"):
                self.status_frame.configure(style="TFrame")
        except (tk.TclError, AttributeError) as exc:
            log_error("theme_apply", str(exc))
        self._schedule_table_gridlines()
        self._schedule_network_gridlines()
        if save:
            self._save_settings()

    def _set_status_direction(self) -> None:
        if not hasattr(self, "status_label"):
            return
        anchor = "e" if self.language == "fa" else "w"
        self.status_label.configure(anchor=anchor)
        if hasattr(self, "document_label"):
            self.document_label.configure(anchor=anchor)

    def _refresh_document_label(self) -> None:
        if not hasattr(self, "document_label"):
            return
        name = self.document_path.name if self.document_path else tr(self.language, "untitled_document")
        self.document_label.configure(text=f"{tr(self.language, 'document_label')} {name}")
        try:
            self.document_label.configure(tooltip=str(self.document_path) if self.document_path else "")
        except tk.TclError:
            pass

    def _set_status(self, value: str) -> None:
        if hasattr(self, "status_label"):
            self.status_label.configure(text=value)

    def _refresh_empty_state(self) -> None:
        if not hasattr(self, "empty_label"):
            return
        has_visible = bool(self._filtered_records()) if hasattr(self, "filter_vars") else bool(self.records)
        has_query = any(variable.get().strip() for variable in self.filter_vars.values()) if hasattr(self, "filter_vars") else False
        self.empty_label.configure(text=tr(self.language, "filter_no_match") if self.records and has_query else tr(self.language, "empty"))
        if has_visible:
            self.empty_label.place_forget()
        else:
            self.empty_label.place(relx=.5, rely=.5, anchor="center")

    # ------------------------------------------------------------------
    # Link import and row management
    # ------------------------------------------------------------------
    def open_add_dialog(self) -> None:
        if self.check_running:
            self._message("info", tr(self.language, "checking"))
            return
        window = tk.Toplevel(self)
        window.title(tr(self.language, "manual_links"))
        window.transient(self)
        window.resizable(True, True)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=14); frame.pack(fill="both", expand=True)
        anchor = "e" if self.language == "fa" else "w"
        justify = "right" if self.language == "fa" else "left"
        ttk.Label(frame, text=tr(self.language, "add_hint"), wraplength=600, anchor=anchor, justify=justify).pack(fill="x", pady=(0, 8))
        editor = ttk.Frame(frame)
        editor.pack(fill="both", expand=True)
        editor.rowconfigure(0, weight=1)
        editor.columnconfigure(0, weight=1)
        text = tk.Text(editor, height=12, width=78, wrap="none", font=("Consolas", 10),
                       undo=True, padx=8, pady=6, background=self.colors["field"],
                       foreground=self.colors["fg"], insertbackground=self.colors["fg"])
        text._gsm_direction_exception = "ltr"
        vertical = ttk.Scrollbar(editor, orient="vertical", command=text.yview)
        horizontal = ttk.Scrollbar(editor, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        text.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        menu = tk.Menu(text, tearoff=False)
        for fa, en, action, shortcut in (
            ("برش", "Cut", "<<Cut>>", "Ctrl+X"),
            ("کپی", "Copy", "<<Copy>>", "Ctrl+C"),
            ("چسباندن", "Paste", "<<Paste>>", "Ctrl+V"),
            ("انتخاب همه", "Select all", "<<SelectAll>>", "Ctrl+A"),
        ):
            menu.add_command(label=fa if self.language == "fa" else en, accelerator=shortcut,
                             command=lambda event=action: text.event_generate(event))
        def popup(event):
            text.focus_set()
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
            return "break"
        text.bind("<Button-3>", popup)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        def submit():
            values = [line.strip() for line in text.get("1.0", "end-1c").splitlines() if line.strip()]
            if not values:
                text.focus_set()
                return
            if self.check_running:
                self.bell()
                return
            window.destroy()
            self.add_links(values)
        ttk.Button(buttons, text=tr(self.language, "ok"), command=submit).pack(side="right" if self.language == "fa" else "left", padx=4)
        ttk.Button(buttons, text=tr(self.language, "cancel"), command=window.destroy).pack(side="right" if self.language == "fa" else "left", padx=4)
        self._center_dialog(window)
        window.after_idle(text.focus_set)
        window.bind("<Control-Return>", lambda _e: (submit(), "break")[1])
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])

    def _choose_new_document_path(self) -> Path | None:
        """Prompt for a destination the first time a new document is modified."""
        path = filedialog.asksaveasfilename(
            parent=self, title=tr(self.language, "save_document_as"),
            defaultextension=".txt", initialfile="subscriptions.txt",
            filetypes=[(tr(self.language, "text_files"), "*.txt"), (tr(self.language, "all_files"), "*.*")],
        )
        if not path:
            return None
        return Path(path).expanduser().resolve()

    def _read_text_file(self, path: str | Path) -> str:
        target = Path(path)
        try:
            return target.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            # GitHub URLs are ASCII; Windows-created UTF-8/ANSI text files are
            # both accepted for compatibility with existing user lists.
            return target.read_text(encoding="cp1252")

    def add_links(self, values: list[str], *, status_key: str = "added_summary") -> None:
        if self.check_running:
            self._message("info", tr(self.language, "checking"))
            return
        existing = {r.get("raw_url") or r["original_input"] for r in self.records}
        pending: list[dict[str, Any]] = []
        skipped, errors = 0, []
        timeout = float(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT))
        for value in values:
            value = value.strip().strip("<>")
            if not value or value.startswith("#"):
                continue
            try:
                info = resolve_github_url(value, timeout=timeout)
                key = info.raw_url
                if key in existing:
                    skipped += 1
                    continue
                record = self._record_from_input(info.raw_url, info=info, resolve_now=False)
                pending.append(record)
                existing.add(key)
            except Exception as exc:
                skipped += 1
                errors.append(f"{value}\n  {exc}")

        if pending and self.document_path is None:
            chosen = self._choose_new_document_path()
            if chosen is None:
                self._set_status(tr(self.language, "ready"))
                return
            self.document_path = chosen
            self._refresh_document_label()
        if pending:
            self.records.extend(pending)
            self._sort_records()
            self._save_data()
            self._render_table()
        self._set_status(tr(self.language, status_key, added=len(pending), skipped=skipped)
                         if status_key == "clipboard_imported"
                         else tr(self.language, "added_summary", added=len(pending), skipped=skipped))
        if errors:
            details = "\n\n".join(errors[:8])
            if len(errors) > 8:
                details += f"\n\n… {len(errors) - 8} more"
            self._message("warning", tr(self.language, "invalid_links", details=details))
        if pending:
            self.check_all(automatic=False, silent=True)

    def import_clipboard(self) -> None:
        try:
            content = self.clipboard_get()
        except tk.TclError:
            content = ""
        values = extract_github_urls(content)
        if not values:
            self._message("info", tr(self.language, "clipboard_empty"))
            return
        self.add_links(values, status_key="clipboard_imported")

    def open_file(self) -> None:
        """Open a text document; all subsequent table edits are written to it."""
        if self.check_running:
            self._message("info", tr(self.language, "checking"))
            return
        initialdir = str(self.document_path.parent) if self.document_path else str(Path.home())
        path = filedialog.askopenfilename(
            parent=self, title=tr(self.language, "open_file"), initialdir=initialdir,
            filetypes=[(tr(self.language, "text_files"), "*.txt"), (tr(self.language, "all_files"), "*.*")],
        )
        if not path:
            return
        target = Path(path).expanduser().resolve()
        try:
            raw = self._read_text_file(target)
        except Exception as exc:
            self._message("error", tr(self.language, "file_read_error", detail=str(exc)))
            return

        raw_lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        extracted = extract_github_urls(raw)
        # Files are intended to contain one GitHub/Gist URL per line. The
        # extractor also tolerates URLs surrounded by whitespace/punctuation.
        candidates = extracted or raw_lines
        pending: list[dict[str, Any]] = []
        errors: list[str] = []
        seen: set[str] = set()
        saved_state = self._read_saved_state()
        timeout = float(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT))
        for value in candidates:
            try:
                info = resolve_github_url(value, timeout=timeout)
                if info.raw_url in seen:
                    continue
                seen.add(info.raw_url)
                saved = saved_state.get(info.raw_url) or saved_state.get(value)
                pending.append(self._record_from_input(info.raw_url, saved=saved, info=info, resolve_now=False))
            except Exception as exc:
                errors.append(f"{value}\n  {exc}")

        if raw.strip() and not pending:
            self._message("warning", tr(self.language, "open_file_invalid"))
            if errors:
                log_error("open_document_invalid", "\n\n".join(errors))
            return

        if self.metadata_running:
            self.stop_check()
        self.document_path = target
        self.records = pending
        self.record_by_id = {r["id"]: r for r in self.records}
        self._sort_records()
        self.settings["last_open_file"] = str(target)
        self._refresh_document_label()
        self._save_data()
        self._render_table()
        self._set_status(tr(self.language, "document_opened", name=target.name))
        if errors:
            details = "\n\n".join(errors[:8])
            self._message("warning", tr(self.language, "invalid_links", details=details))
        if self.records:
            self.check_all(automatic=False, silent=True)

    def _checked_records(self) -> list[dict]:
        """Return records whose rows are currently highlighted in the table."""
        return self._tree_selected_records()

    def _record_for_iid(self, iid: str | None) -> dict | None:
        return self.record_by_id.get(iid or "")

    def _extend_tree_selection_from_anchor(self, iid: str, *, additive: bool = False) -> bool:
        """Apply a Shift selection using the app's stable anchor, not Tk's hidden anchor."""
        children = list(self.tree.get_children(""))
        if iid not in children:
            return False
        anchor = self.table_selection_anchor_id
        if anchor not in children:
            self.table_selection_anchor_id = iid
            self.tree.selection_set(iid)
            selected_range = (iid,)
        else:
            first, last = sorted((children.index(anchor), children.index(iid)))
            selected_range = tuple(children[first:last + 1])
            if additive:
                self.tree.selection_add(*selected_range)
            else:
                self.tree.selection_set(*selected_range)
        self.tree.focus(iid)
        self.active_iid = iid
        self._sync_checkbox_state_to_table_selection()
        if self.sort_key == "selected":
            self._render_table()
        return True

    def _tree_key_selection(self, event) -> str | None:
        """Keep keyboard Shift-range selection anchored to the same row as the mouse."""
        state = int(getattr(event, "state", 0) or 0)
        if not (state & 0x0001):  # ShiftMask
            return None
        key = str(getattr(event, "keysym", ""))
        children = list(self.tree.get_children(""))
        if not children:
            return "break"
        current = self.tree.focus() or self.active_iid
        if current not in children:
            current = self.table_selection_anchor_id if self.table_selection_anchor_id in children else children[0]
        current_index = children.index(current)
        if key == "Up":
            target_index = max(0, current_index - 1)
        elif key == "Down":
            target_index = min(len(children) - 1, current_index + 1)
        elif key == "Home":
            target_index = 0
        elif key == "End":
            target_index = len(children) - 1
        else:
            return None
        if self.table_selection_anchor_id not in children:
            self.table_selection_anchor_id = current
        target = children[target_index]
        self._extend_tree_selection_from_anchor(target, additive=bool(state & 0x0004))
        try:
            self.tree.see(target)
        except tk.TclError:
            pass
        return "break"

    @staticmethod
    def _link_url_for_cell(record: dict[str, Any], key: str) -> str:
        """Return the correct GitHub destination for one actionable table cell."""
        info = record.get("link_info") or {}
        owner = str(record.get("owner") or info.get("owner") or "").strip()
        repository = str(record.get("repository") or info.get("repo") or "").strip()
        gist_id = str(info.get("gist_id") or "").strip()
        if key == "owner" and owner:
            return f"https://github.com/{quote(owner, safe='')}"
        if key == "repository" and owner:
            if info.get("kind") == "gist" or gist_id:
                if gist_id:
                    return f"https://gist.github.com/{quote(owner, safe='')}/{quote(gist_id, safe='')}"
            if repository:
                return f"https://github.com/{quote(owner, safe='')}/{quote(repository, safe='')}"
        if key == "filename":
            return str(record.get("page_url") or info.get("page_url") or "")
        if key == "raw":
            return str(record.get("raw_url") or info.get("raw_url") or "")
        return ""

    def _tree_display_column_key(self, event_x: int) -> str:
        try:
            marker = self.tree.identify_column(event_x)
            position = int(str(marker).lstrip("#")) - 1
            display = tuple(self.tree["displaycolumns"])
            if not display or display == ("#all",):
                display = self.columns
            return str(display[position]) if 0 <= position < len(display) else ""
        except (tk.TclError, ValueError, TypeError, IndexError):
            return ""

    def _tree_click(self, event) -> str | None:
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell":
            return None
        iid = self.tree.identify_row(event.y)
        key = self._tree_display_column_key(event.x)
        record = self._record_for_iid(iid)
        if not record or not iid:
            return None
        self.active_iid = iid
        state = int(getattr(event, "state", 0) or 0)
        if state & 0x0001:  # Shift: use our own stable range anchor.
            self._extend_tree_selection_from_anchor(iid, additive=bool(state & 0x0004))
            return "break"
        if not (state & 0x0004):
            self.table_selection_anchor_id = iid
        elif self.table_selection_anchor_id is None:
            self.table_selection_anchor_id = iid
        if key == "selected":
            # The checkbox is a visual reflection of Treeview selection.
            return None
        if key in {"owner", "repository", "filename", "raw"}:
            target = self._link_url_for_cell(record, key)
            if target:
                try:
                    webbrowser.open(target)
                except Exception as exc:
                    self._message("error", str(exc))
        return None

    def _link_row_background(self, iid: str) -> str:
        if iid in set(self.tree.selection()):
            return self.colors.get("select", "#a9ccf5")
        try:
            for tag in self.tree.item(iid, "tags"):
                value = self.tree.tag_configure(tag, "background")
                if value:
                    return value
        except tk.TclError:
            pass
        return self.colors.get("plain", "#ffffff")

    def _hide_link_hover(self) -> None:
        widget, self._link_hover_widget = self._link_hover_widget, None
        self._link_hover_cell = None
        try:
            if widget is not None and widget.winfo_exists():
                widget.destroy()
        except tk.TclError:
            pass
        try:
            self.tree.configure(cursor="")
        except tk.TclError:
            pass

    def _schedule_link_hover_leave(self, _event=None) -> None:
        # The hover label is a child of the Treeview. Check pointer coordinates
        # after idle so crossing from Treeview to that child does not flicker.
        try:
            self.after_idle(self._check_link_hover_pointer)
        except tk.TclError:
            pass

    def _check_link_hover_pointer(self) -> None:
        try:
            if not self.tree.winfo_exists():
                self._hide_link_hover()
                return
            px, py = self.tree.winfo_pointerxy()
            left, top = self.tree.winfo_rootx(), self.tree.winfo_rooty()
            if left <= px < left + self.tree.winfo_width() and top <= py < top + self.tree.winfo_height():
                self._update_link_hover_from_root(px, py)
            else:
                self._hide_link_hover()
        except tk.TclError:
            self._hide_link_hover()

    def _forward_link_hover_event(self, event, sequence: str):
        try:
            source = event.widget
            root_x = source.winfo_rootx() + int(event.x)
            root_y = source.winfo_rooty() + int(event.y)
            x = root_x - self.tree.winfo_rootx()
            y = root_y - self.tree.winfo_rooty()
            self.tree.event_generate(sequence, x=x, y=y, state=getattr(event, "state", 0))
        except (tk.TclError, AttributeError, TypeError, ValueError):
            pass
        return "break"

    def _update_link_hover(self, event) -> None:
        try:
            source = event.widget
            root_x = source.winfo_rootx() + int(event.x)
            root_y = source.winfo_rooty() + int(event.y)
            self._update_link_hover_from_root(root_x, root_y)
        except (AttributeError, tk.TclError, TypeError, ValueError):
            self._hide_link_hover()

    def _update_link_hover_from_root(self, root_x: int, root_y: int) -> None:
        x = int(root_x) - self.tree.winfo_rootx()
        y = int(root_y) - self.tree.winfo_rooty()
        if self.tree.identify_region(x, y) != "cell":
            self._hide_link_hover()
            return
        iid = self.tree.identify_row(y)
        key = self._tree_display_column_key(x)
        if key not in {"owner", "repository", "filename", "raw"}:
            self._hide_link_hover()
            return
        record = self._record_for_iid(iid)
        if not record or not self._link_url_for_cell(record, key):
            self._hide_link_hover()
            return
        cell = (iid, key)
        self.tree.configure(cursor="hand2")
        if self._link_hover_cell == cell and self._link_hover_widget is not None:
            return
        self._hide_link_hover()
        self.tree.configure(cursor="hand2")
        bbox = self.tree.bbox(iid, key)
        if not bbox:
            return
        bx, by, bw, bh = bbox
        if bw <= 4 or bh <= 4:
            return
        text_value = self.tree.set(iid, key)
        if not text_value:
            return
        if self._link_hover_font is None:
            try:
                base_font = self.style.lookup("Treeview", "font") or "TkDefaultFont"
                self._link_hover_font = tkfont.nametofont(base_font).copy()
                self._link_hover_font.configure(weight="bold")
            except (tk.TclError, RuntimeError):
                self._link_hover_font = ("Segoe UI", 9, "bold")
        try:
            anchor = self.tree.column(key, "anchor")
        except tk.TclError:
            anchor = "center" if key == "raw" else "w"
        fg = self.colors.get("link_hover", "#b44700")
        overlay = tk.Label(
            self.tree, text=text_value, anchor=anchor, justify="left",
            background=self._link_row_background(iid), foreground=fg,
            font=self._link_hover_font, borderwidth=0, highlightthickness=0,
            padx=3 if key != "raw" else 0, cursor="hand2",
        )
        overlay.place(x=bx + 1, y=by + 1, width=max(1, bw - 2), height=max(1, bh - 2))
        overlay.bind("<Motion>", self._update_link_hover, add="+")
        overlay.bind("<Leave>", self._schedule_link_hover_leave, add="+")
        overlay.bind("<Button-1>", lambda ev: self._forward_link_hover_event(ev, "<Button-1>"))
        overlay.bind("<ButtonRelease-1>", lambda ev: self._forward_link_hover_event(ev, "<ButtonRelease-1>"))
        overlay.bind("<Button-3>", lambda ev: self._forward_link_hover_event(ev, "<Button-3>"))
        self._link_hover_widget = overlay
        self._link_hover_cell = cell

    def _toggle_focused_checkbox(self, _event=None):
        """Space toggles the focused row's native selection, not a separate flag."""
        iid = self.tree.focus()
        if iid and iid != "__gsm_empty_grid_row__" and self._record_for_iid(iid):
            self.table_selection_anchor_id = iid
            if iid in set(self.tree.selection()):
                self.tree.selection_remove(iid)
            else:
                self.tree.selection_add(iid)
            self._sync_checkbox_state_to_table_selection()
            if self.sort_key == "selected":
                self._render_table()
        return "break"

    def _tree_selected_records(self) -> list[dict]:
        if not hasattr(self, "tree"):
            return []
        selected_ids = set(self.tree.selection())
        return [record for record in self.records if record.get("id") in selected_ids]

    def _selected_records_for_actions(self) -> list[dict]:
        # Highlighted rows and checked rows are intentionally the same state.
        return self._tree_selected_records()

    def _windows_rtl_popup(self, x, y, api=None, menu_entries=None):
        """Use Windows menu mirroring and separate shortcut fields for Persian."""
        import ctypes as ct
        from ctypes import wintypes as wt
        if api is None:
            api = ct.WinDLL("user32", use_last_error=True)
            api.CreatePopupMenu.restype = wt.HMENU
            api.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ct.c_size_t, wt.LPCWSTR]
            api.TrackPopupMenuEx.argtypes = [wt.HMENU, wt.UINT, ct.c_int, ct.c_int, wt.HWND, ct.c_void_p]
            api.TrackPopupMenuEx.restype = wt.UINT
            api.DestroyMenu.argtypes = [wt.HMENU]
            api.GetAncestor.argtypes = [wt.HWND, wt.UINT]
            api.GetAncestor.restype = wt.HWND
        owner = api.GetAncestor(self.winfo_id(), 2) or self.winfo_id()
        menu = api.CreatePopupMenu()
        if not menu:
            return False
        actions = {}
        try:
            for number, item in enumerate(self._popup_entries if menu_entries is None else menu_entries, 1):
                if item is None or (menu_entries is not None and item[0] == "separator"):
                    ok = api.AppendMenuW(menu, 0x800, 0, None)
                elif menu_entries is not None:
                    kind, key, callback = item
                    label = display_paragraph(tr("fa", key), "fa").replace("&", "&&")
                    flags = 8 if kind == "check" and self.gridlines_var.get() else 0
                    ok = api.AppendMenuW(menu, flags, number, label)
                    if kind == "check":
                        def toggle(cb=callback):
                            self.gridlines_var.set(not self.gridlines_var.get())
                            cb()
                        actions[number] = toggle
                    else:
                        actions[number] = callback
                else:
                    key, shortcut, callback = item
                    title = tr("fa", key).replace("&", "&&")
                    label = f"\u200f{title}\t\u200e{shortcut}"
                    ok = api.AppendMenuW(menu, 0, number, label)
                    actions[number] = callback
                if not ok:
                    return False
            # TPM_LAYOUTRTL | RIGHTALIGN | RETURNCMD | NONOTIFY | RIGHTBUTTON
            selected = api.TrackPopupMenuEx(menu, 0x8000 | 8 | 256 | 128 | 2, x, y, owner, None)
        finally:
            api.DestroyMenu(menu)
        if selected in actions:
            actions[selected]()
        return True

    def _show_context_menu(self, event=None):
        if event is not None:
            iid = self.tree.identify_row(event.y)
            if iid and iid != "__gsm_empty_grid_row__":
                self.context_iid = iid
                self.active_iid = iid
                # Right-clicking an already-selected row preserves the multi-selection.
                if iid not in set(self.tree.selection()):
                    self.tree.selection_set(iid)
                    self.table_selection_anchor_id = iid
                self.tree.focus(iid)
                self._sync_checkbox_state_to_table_selection()
            else:
                self.context_iid = None
            x_root, y_root = int(event.x_root), int(event.y_root)
        else:
            iid = getattr(self, "context_iid", None) or self.tree.focus() or self.active_iid
            self.context_iid = iid if self._record_for_iid(iid) else None
            x_root, y_root = self.winfo_pointerx(), self.winfo_pointery()
            if self.context_iid:
                key = "description" if self.language == "fa" else "owner"
                try:
                    bbox = self.tree.bbox(self.context_iid, key)
                    if bbox:
                        x_root = self.tree.winfo_rootx() + bbox[0] + (bbox[2] if self.language == "fa" else 0)
                        y_root = self.tree.winfo_rooty() + bbox[1] + bbox[3]
                except tk.TclError:
                    pass
        if self.language == "fa" and sys.platform == "win32":
            if self._windows_rtl_popup(x_root, y_root):
                return "break"
        try:
            self.context_menu.update_idletasks()
            menu_width = self.context_menu.winfo_reqwidth()
            left, top, right, bottom = self._work_area()
            # In Persian, anchor the popup by its right edge; in English, by its left edge.
            x = x_root - menu_width if self.language == "fa" else x_root
            x = max(left, min(x, right - menu_width))
            y = max(top, min(y_root, bottom - max(80, self.context_menu.winfo_reqheight())))
            self.context_menu.tk_popup(x, y)
        finally:
            self.context_menu.grab_release()
        return "break"

    def _show_context_menu_keyboard(self, _event=None):
        self.context_iid = self.tree.focus() or None
        if self.context_iid and self.context_iid not in set(self.tree.selection()):
            self.tree.selection_set(self.context_iid)
            self.table_selection_anchor_id = self.context_iid
        self._sync_checkbox_state_to_table_selection()
        return self._show_context_menu()

    def _shortcut_select_all(self, _event=None):
        rows = [iid for iid in self.tree.get_children("") if iid != "__gsm_empty_grid_row__" and self._record_for_iid(iid)]
        if rows:
            self.tree.selection_set(*rows)
            self.tree.focus(rows[0])
            self.active_iid = rows[0]
            self.table_selection_anchor_id = rows[0]
            self._sync_checkbox_state_to_table_selection()
        return "break"

    def _shortcut_copy_selected(self, _event=None):
        self.copy_selected_raw()
        return "break"

    def _shortcut_copy_all(self, _event=None):
        self.copy_all_raw()
        return "break"

    def _shortcut_delete_selected(self, _event=None):
        self.delete_checked()
        return "break"

    def _shortcut_delete_all(self, _event=None):
        self.delete_all()
        return "break"

    def _shortcut_import_clipboard(self, _event=None):
        self.import_clipboard()
        return "break"

    def _shortcut_open_file(self, _event=None):
        self.open_file()
        return "break"

    def _shortcut_add_link(self, _event=None):
        self.open_add_dialog()
        return "break"

    def _shortcut_check_selected_or_all(self, _event=None):
        selected = self._selected_records_for_actions()
        self.check_all(records=selected if selected else self.records, silent=False)
        return "break"

    def _shortcut_check_all(self, _event=None):
        self.check_all_rows()
        return "break"

    def _shortcut_check_row(self, _event=None):
        iid = self.tree.focus() or self.active_iid
        self.context_iid = iid if self._record_for_iid(iid) else None
        self.check_context_row()
        return "break"

    def _shortcut_copy_context_page(self, _event=None):
        iid = self.tree.focus() or self.active_iid
        self.context_iid = iid if self._record_for_iid(iid) else None
        self.copy_context_page()
        return "break"

    def _shortcut_copy_context_raw(self, _event=None):
        iid = self.tree.focus() or self.active_iid
        self.context_iid = iid if self._record_for_iid(iid) else None
        self.copy_context_raw()
        return "break"

    def open_shortcuts_dialog(self) -> None:
        window = tk.Toplevel(self)
        window.title(tr(self.language, "shortcuts_title"))
        window.transient(self)
        window.resizable(True, True)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=14)
        frame.pack(fill="both", expand=True)
        text = tk.Text(
            frame, width=76, height=22, wrap="word", font=("Segoe UI", 10),
            padx=10, pady=8, relief="solid", borderwidth=1,
            background=self.colors.get("field", "#ffffff"),
            foreground=self.colors.get("fg", "#20252b"),
            insertbackground=self.colors.get("fg", "#20252b"),
        )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        rtl = self.language == "fa"
        text.tag_configure("heading", font=("Segoe UI", 10, "bold"), foreground=self.colors.get("link", "#075eae"), spacing1=8, spacing3=3)
        text.tag_configure("body", justify="right" if rtl else "left", spacing1=2, spacing3=2)
        text.tag_configure("note", justify="right" if rtl else "left", foreground=self.colors.get("muted", "#626d78"), spacing1=2, spacing3=7)

        def section(title_key: str, rows: list[tuple[str, str]]) -> None:
            text.insert("end", tr(self.language, title_key) + "\n", "heading")
            for shortcut, description_key in rows:
                line = self._format_shortcut_label(
                    shortcut, tr(self.language, description_key), rtl, separator="   —   "
                ) + "\n"
                text.insert("end", line, "body")

        section("shortcuts_selection", [
            ("Ctrl+A", "shortcut_select_all"),
            ("Ctrl+Click", "shortcut_range"),
            ("Shift+Click", "shortcut_range"),
            ("Shift+↑ / ↓ / Home / End", "shortcut_range"),
            ("Space", "shortcut_toggle_row"),
            ("Shift+F10", "shortcut_context"),
        ])
        section("shortcuts_clipboard", [
            ("Ctrl+N", "shortcut_add_link"),
            ("Ctrl+O", "shortcut_open_file"),
            ("Ctrl+V", "shortcut_import_clipboard"),
            ("Ctrl+Enter", "shortcut_submit_dialog"),
            ("Ctrl+C", "shortcut_copy_selected"),
            ("Ctrl+Shift+C", "shortcut_copy_all"),
            ("Ctrl+Shift+P", "shortcut_copy_page"),
            ("Ctrl+Shift+L", "shortcut_copy_raw"),
        ])
        section("shortcuts_actions", [
            ("Delete", "shortcut_delete_selected"),
            ("Ctrl+Shift+Delete", "shortcut_delete_all"),
            ("F5", "shortcut_check_selected"),
            ("Ctrl+R", "shortcut_check_all"),
            ("Ctrl+Shift+R", "shortcut_check_row"),
            ("Esc / Alt+F4", "shortcut_hide"),
        ])
        note = ("\n\n" + ("توجه: میانبرهای جدول زمانی عمل می‌کنند که فوکوس روی جدول اصلی باشد.\n" if rtl else "Note: table shortcuts work while the main table has keyboard focus.\n"))
        text.insert("end", note, "note")
        text.configure(state="disabled")
        buttons = ttk.Frame(window, padding=(12, 0, 12, 12))
        buttons.pack(fill="x")
        ttk.Button(buttons, text=tr(self.language, "ok"), command=window.destroy).pack(side="right" if rtl else "left")
        self._center_dialog(window)
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])
        self._set_dialog_direction(window)
        self._activate_dialog(window)

    def _copy_text(self, value: str) -> None:
        try:
            self.clipboard_clear(); self.clipboard_append(value); self.update_idletasks()
            self._set_status("Copied to clipboard" if self.language == "en" else "در کلیپ‌بورد کپی شد")
        except Exception as exc:
            self._message("error", str(exc))

    def copy_context_page(self) -> None:
        record = self._record_for_iid(self.context_iid)
        if record: self._copy_text(record.get("page_url", ""))

    def copy_context_raw(self) -> None:
        record = self._record_for_iid(self.context_iid)
        if record: self._copy_text(record.get("raw_url", ""))

    def copy_selected_raw(self) -> None:
        rows = [r.get("raw_url", "") for r in self._selected_records_for_actions() if r.get("raw_url")]
        if not rows:
            self._message("info", tr(self.language, "no_selection")); return
        self._copy_text("\r\n".join(rows))

    def copy_all_raw(self) -> None:
        rows = [r.get("raw_url", "") for r in self.records if r.get("raw_url")]
        if not rows:
            self._message("info", tr(self.language, "no_rows")); return
        self._copy_text("\r\n".join(rows))

    def check_context_row(self) -> None:
        record = self._record_for_iid(self.context_iid)
        if record:
            self.check_all(records=[record], silent=False)
        else:
            self._message("info", tr(self.language, "no_rows"))

    def check_selected_rows(self) -> None:
        records = self._selected_records_for_actions()
        if not records:
            self._message("info", tr(self.language, "no_selection"))
            return
        self.check_all(records=records, silent=False)

    def check_all_rows(self) -> None:
        self.check_all(records=self.records, silent=False)

    def delete_context_row(self) -> None:
        record = self._record_for_iid(self.context_iid)
        if record:
            self._delete_records([record])

    def delete_checked(self) -> None:
        rows = self._selected_records_for_actions()
        if not rows:
            self._message("info", tr(self.language, "no_selection")); return
        self._delete_records(rows)

    def delete_all(self) -> None:
        if not self.records:
            self._message("info", tr(self.language, "no_rows")); return
        if self._ask_yes_no(tr(self.language, "confirm_delete_all")):
            self.records.clear(); self._save_data(); self._render_table()
            self._set_status(tr(self.language, "ready"))

    def _delete_records(self, rows: list[dict]) -> None:
        if not rows:
            return
        if not self._ask_yes_no(tr(self.language, "confirm_delete", count=len(rows))):
            return
        remove = {r["id"] for r in rows}
        self.records = [r for r in self.records if r["id"] not in remove]
        self._save_data(); self._render_table()

    # ------------------------------------------------------------------
    # Sorting and results table
    # ------------------------------------------------------------------
    def _sort_records(self) -> None:
        key = self.sort_key
        if key == "updated_at":
            from monitor_core import parse_timestamp
            pending = vars(self).get("pending_rows", ())
            def update_sort_key(record):
                if record.get("id") in pending:
                    return (False, 0.0)
                parsed = parse_timestamp(record.get("updated_at"))
                return (parsed is not None, parsed.timestamp() if parsed is not None else 0.0)
            self.records.sort(key=update_sort_key, reverse=self.sort_reverse)
        elif key == "line_count":
            self.records.sort(key=lambda r: (r.get("line_count") is not None, r.get("line_count") or -1), reverse=self.sort_reverse)
        elif key == "file_size_bytes":
            self.records.sort(key=lambda r: (r.get("file_size_bytes") is not None, r.get("file_size_bytes") or -1), reverse=self.sort_reverse)
        elif key == "original_input":
            self.records.sort(key=lambda r: r.get("original_input", "").casefold(), reverse=self.sort_reverse)
        elif key == "selected":
            self.records.sort(key=lambda r: bool(r.get("selected")), reverse=self.sort_reverse)
        elif key == "format":
            self.records.sort(key=lambda r: str(r.get("format") or "").casefold(), reverse=self.sort_reverse)
        elif key in {"owner", "repository", "filename", "description"}:
            self.records.sort(key=lambda r: str(r.get(key) or "").casefold(), reverse=self.sort_reverse)

    def _sort_by(self, column: str) -> None:
        mapping = {"updated_at": "updated_at", "age": "updated_at", "line_count": "line_count",
                   "file_size_bytes": "file_size_bytes", "raw": "raw_url", "selected": "selected", "format": "format",
                   "owner": "owner", "repository": "repository", "filename": "filename", "description": "description"}
        if column == "no":
            return
        key = mapping.get(column, "updated_at")
        if key == self.sort_key:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_key = key
            self.sort_reverse = key != "updated_at"
        self._sort_records()
        self.settings["sort_key"] = self.sort_key
        self.settings["sort_reverse"] = self.sort_reverse
        self._save_data()
        self._render_table()

    @staticmethod
    def _normalize_filter_text(value: Any) -> str:
        return str(value or "").casefold().translate(str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"})).strip()

    def _filtered_records(self) -> list[dict[str, Any]]:
        queries = {key: self._normalize_filter_text(variable.get())
                   for key, variable in getattr(self, "filter_vars", {}).items()}
        active = {key: value for key, value in queries.items() if value}
        if not active:
            return list(self.records)
        return [record for record in self.records if all(
            query in self._normalize_filter_text(record.get(key, ""))
            for key, query in active.items()
        )]

    def _clear_filters(self) -> None:
        for variable in self.filter_vars.values():
            variable.set("")

    def _schedule_filter_refresh(self, *_args) -> None:
        if self.filter_after_id is not None:
            try:
                self.after_cancel(self.filter_after_id)
            except tk.TclError:
                pass
        self.filter_after_id = self.after(180, self._apply_filter_refresh)

    def _apply_filter_refresh(self) -> None:
        self.filter_after_id = None
        self._render_table()

    def _refresh_ages_on_focus(self, event=None):
        if event is not None and event.widget is not self:
            return
        if not self.closing and not self.window_hidden and not self.check_running:
            self._refresh_relative_ages()

    def _refresh_relative_ages(self) -> None:
        self.relative_age_after_id = None
        if self.closing or self.window_hidden:
            return
        for record in self.records:
            rid = record["id"]
            if rid not in self.pending_rows and self.tree.exists(rid):
                age = format_relative_age(record.get("updated_at"), self.language)
                mark = "\u200f" if self.language == "fa" else "\u200e"
                value = f"{mark}{age}{mark}"
                if self.tree.set(rid, "age") != value:
                    self.tree.set(rid, "age", value)

    def _record_description(self, record: dict[str, Any]) -> str:
        content_error = str(record.get("content_error") or "").strip()
        metadata_error = str(record.get("metadata_error") or "").strip()

        # A successful RAW fetch is the primary outcome shown in this column.
        # GitHub API metadata failures must not hide which origin/CDN supplied
        # the file or make a successful content download look unsuccessful.
        content_received = (
            not content_error
            and record.get("last_checked")
            and (record.get("line_count") is not None
                 or record.get("file_size_bytes") is not None
                 or record.get("format") is not None)
        )
        if content_received:
            source = str(record.get("raw_source_name") or "GitHub RAW").strip()
            return tr(self.language, "raw_source_received", source=source)

        # No successful content fetch: retain the specific RAW error.
        if content_error:
            folded = content_error.casefold()
            primary = folded.split(";", 1)[0]
            if any(term in primary for term in ("timed out", "timeouterror", "مهلت انتظار")):
                reading = "read operation" in primary
                if self.language == "fa":
                    return ("مهلت خواندن پاسخ GitHub RAW تمام شد" if reading
                            else "مهلت دریافت از GitHub RAW تمام شد")
                return "GitHub RAW read timed out" if reading else "GitHub RAW request timed out"
            if "all alternate cdn sources failed" in folded:
                reason = content_error.split(";", 1)[0]
                code = re.search(r"HTTP [0-9]{3}", reason)
                detail = f" ({code.group()})" if code else ""
                return ("دریافت RAW از گیت‌هاب و مسیرهای جایگزین ناموفق بود" if self.language == "fa"
                        else "RAW download failed on GitHub and all mirrors") + detail
            if "404" in folded:
                return tr(self.language, "file_missing_error")
            if "403" in folded:
                return tr(self.language, "raw_access_denied")
            if "429" in folded or "rate limit" in folded:
                return "محدودیت دریافت RAW (HTTP 429)" if self.language == "fa" else "RAW rate limit (HTTP 429)"
            return content_error[:500]

        if metadata_error:
            folded = metadata_error.casefold()
            if "403" in folded or "429" in folded or "rate limit" in folded:
                return tr(self.language, "api_rate_error")
            if "404" in folded:
                return tr(self.language, "status_metadata_missing")
            return ("تاریخچهٔ فایل: " if self.language == "fa" else "File history: ") + metadata_error[:420]

        if record.get("last_checked"):
            return tr(self.language, "status_no_date") if not record.get("updated_at") else tr(self.language, "status_ok")
        return tr(self.language, "status_pending")

    def _sync_checkbox_state_to_table_selection(self) -> bool:
        """Make every record checkbox exactly match native row highlighting."""
        if not hasattr(self, "tree"):
            return False
        try:
            selected = set(self.tree.selection())
            selected.discard("__gsm_empty_grid_row__")
            selected.intersection_update(self.record_by_id)
        except tk.TclError:
            return False

        self.table_selection_ids = selected
        try:
            focused = self.tree.focus()
        except tk.TclError:
            focused = None
        if focused and focused in self.record_by_id:
            self.active_iid = focused
        elif selected:
            self.active_iid = next(iter(selected))
        try:
            visible_iids = set(self.tree.get_children(""))
        except tk.TclError:
            visible_iids = set()
        if self.table_selection_anchor_id not in visible_iids:
            self.table_selection_anchor_id = self.active_iid if self.active_iid in visible_iids else None

        changed = False
        for record in self.records:
            should_be_checked = record.get("id") in selected
            if bool(record.get("selected")) != should_be_checked:
                record["selected"] = should_be_checked
                changed = True
            iid = record.get("id")
            try:
                if iid and self.tree.exists(iid):
                    self.tree.set(iid, "selected", "☑" if should_be_checked else "☐")
            except tk.TclError:
                pass

        if changed:
            self._save_data()
        return changed

    def _remember_table_selection(self, _event=None) -> None:
        """Capture mouse/keyboard selection after Tk's native bindings complete."""
        if not hasattr(self, "tree"):
            return

        def capture():
            try:
                if not self.tree.winfo_exists():
                    return
                changed = self._sync_checkbox_state_to_table_selection()
                if changed and self.sort_key == "selected":
                    self._render_table()
            except tk.TclError:
                pass

        try:
            self.after_idle(capture)
        except tk.TclError:
            pass
        return None

    def _render_table(self) -> None:
        if not hasattr(self, "tree"):
            return
        # After the first paint, the native Treeview selection is the single
        # source of truth. On first paint, restore any persisted selected rows.
        if self._table_rendered_once:
            try:
                current_selection = set(self.tree.selection())
                current_selection.discard("__gsm_empty_grid_row__")
                self.table_selection_ids = current_selection
            except tk.TclError:
                pass

        self._sort_records()
        self.record_by_id = {r["id"]: r for r in self.records}
        visible_records = self._filtered_records()
        visible_ids = {record["id"] for record in visible_records}
        selected_to_restore = self.table_selection_ids.intersection(visible_ids)
        self.table_selection_ids = set(selected_to_restore)
        children = self.tree.get_children("")
        obsolete = set(children) - visible_ids
        if obsolete:
            self.tree.delete(*obsolete)
        existing = set(children) - obsolete
        for number, record in enumerate(visible_records, start=1):
            checked = "☑" if record["id"] in selected_to_restore else "☐"
            waiting = record["id"] in self.pending_rows
            description = "" if waiting else self._record_description(record)
            if not waiting:
                record["description"] = description
            if waiting:
                tags = ("stripe" if number % 2 == 0 else "plain",)
            elif record.get("content_error"):
                tags = ("error",)
            elif record.get("updated_this_check"):
                tags = ("new",)
            else:
                tags = ("stripe" if number % 2 == 0 else "plain",)
            format_key = "format_base64" if record.get("format") == "base64" else "format_normal" if record.get("format") == "normal" else None
            format_value = tr(self.language, format_key) if format_key else "—"
            bidi_mark = "\u200f" if self.language == "fa" else "\u200e"
            # Tk Treeview has no per-cell horizontal padding. Keep three visible
            # leading spaces after the LTR mark so glyphs never touch or hide
            # beneath the custom one-pixel cell-border overlay.
            owner_value = ("\u200e   " + str(record.get("owner")) + "   \u200e") if record.get("owner") else "—"
            repository_value = ("\u200e   " + str(record.get("repository")) + "   \u200e") if record.get("repository") else "—"
            filename_value = ("\u200e   " + str(record.get("filename")) + "   \u200e") if record.get("filename") else "—"
            updated_value = format_timestamp(record.get("updated_at"), self.language)
            age_value = format_relative_age(record.get("updated_at"), self.language)
            size_value = format_file_size(record.get("file_size_bytes"), self.language)
            values = (
                number,
                checked,
                owner_value,
                repository_value,
                filename_value,
                "🔗" if record.get("raw_url") else "",
                format_value,
                f"{bidi_mark}{updated_value}{bidi_mark}" if updated_value else "—",
                f"{bidi_mark}{age_value}{bidi_mark}" if age_value else "—",
                record.get("line_count") if record.get("line_count") is not None else "—",
                f"\u200f{size_value}\u200f" if size_value else "—",
                display_paragraph(f"  {description}  ", self.language) if description else "",
            )
            if waiting:
                values = values[:7] + ("",) * 5
            elif self.metadata_running and not record.get("updated_at") and not record.get("content_error"):
                values = values[:7] + ("", "") + values[9:]
            rid = record["id"]
            if rid in existing:
                if tuple(map(str, self.tree.item(rid, "values"))) != tuple(map(str, values)) or tuple(self.tree.item(rid, "tags")) != tags:
                    self.tree.item(rid, values=values, tags=tags)
                if self.tree.index(rid) != number - 1:
                    self.tree.move(rid, "", number - 1)
            else:
                self.tree.insert("", "end", iid=rid, values=values, tags=tags)

        if not visible_records:
            # Keep an empty row in the viewport so empty-table cell borders remain visible.
            self.tree.insert("", "end", iid="__gsm_empty_grid_row__", values=("",) * len(self.columns), tags=("plain",))

        if self.active_iid not in visible_ids:
            self.active_iid = next(iter(selected_to_restore), visible_records[0]["id"] if visible_records else None)
        self.table_selection_ids = set(selected_to_restore)
        if self.table_selection_anchor_id not in visible_ids:
            self.table_selection_anchor_id = self.active_iid if self.active_iid in visible_ids else None

        # A filtered-out row is no longer highlighted, so its checkbox is also
        # cleared. This keeps the persisted state identical to visible selection.
        selection_state_changed = False
        for record in self.records:
            should_be_checked = record.get("id") in selected_to_restore
            if bool(record.get("selected")) != should_be_checked:
                record["selected"] = should_be_checked
                selection_state_changed = True

        try:
            if selected_to_restore:
                self.tree.selection_set(*tuple(selected_to_restore))
                focus_iid = self.active_iid if self.active_iid in selected_to_restore else next(iter(selected_to_restore))
                self.tree.focus(focus_iid)
                self.tree.see(focus_iid)
            else:
                self.tree.selection_set(())
                # Keep a keyboard focus target without visually selecting it.
                self.tree.focus(self.active_iid if self.active_iid in visible_ids else "")
        except tk.TclError:
            pass
        self._table_rendered_once = True
        if selection_state_changed:
            self._save_data()

        self._refresh_empty_state()
        self._schedule_table_gridlines()
        if self.check_running:
            self.summary_label.configure(text=tr(self.language, "check_summary", done=self.check_done, total=self.check_total,
                                                 updated=self.check_updated, failed=self.check_failed))
        else:
            latest = [r for r in self.records if r.get("last_checked")]
            if latest:
                stamp = max((r.get("last_checked") or "") for r in latest)
                self.summary_label.configure(text=("آخرین بررسی: " if self.language == "fa" else "Last check: ") + format_timestamp(stamp, self.language))
            else:
                self.summary_label.configure(text=tr(self.language, "never_checked"))

    # ------------------------------------------------------------------
    # Background check engine and scheduler
    # ------------------------------------------------------------------
    def check_all(self, *, automatic: bool = False, silent: bool = False,
                  records: list[dict[str, Any]] | None = None) -> None:
        if self.check_running or self.metadata_running:
            if not silent:
                self._set_status(tr(self.language, "checking"))
            return
        target_records = list(self.records if records is None else records)
        if not target_records:
            if not silent:
                self._message("info", tr(self.language, "no_rows"))
            return
        # Age is the inverse of the timestamp. Never sort localized age strings.
        full_manual = not automatic and (records is self.records or (records is None and not silent))
        self.pending_rows = {row["id"] for row in target_records} if full_manual else set()
        if full_manual:
            self.sort_key, self.sort_reverse = "updated_at", True
            self.settings.update(sort_key=self.sort_key, sort_reverse=True)
        self.check_running = True
        self.check_stop_requested = False
        # Invalidate any late dates from the previous run.
        self.check_stop_event.set()
        self.check_stop_event = threading.Event()
        self.metadata_running = True
        self.last_batch = 0.0
        self.check_total = len(target_records)
        self.check_done = self.check_updated = self.check_failed = 0
        self.check_started_at = time.monotonic()
        self.progress.configure(maximum=max(1, self.check_total), value=0)
        self.check_button.configure(state="disabled")
        self.stop_button.configure(state="normal", text=tr(self.language, "force_stop"))
        self.stop_button.pack(side="right" if self.language == "fa" else "left", padx=3)
        self._set_status(tr(self.language, "checking"))
        self._render_table()
        snapshots = []
        for record in target_records:
            info_data = record.get("link_info")
            try:
                info = LinkInfo(**info_data) if info_data else None
            except Exception:
                info = None
            cache = {
                "etag": record.get("etag"),
                "line_count": record.get("line_count"),
                "file_size_bytes": record.get("file_size_bytes"),
                "format": record.get("format"),
                "updated_at": record.get("updated_at"),
                "last_modified": record.get("last_modified"),
                "metadata_source": record.get("metadata_source"),
                "cdn_url": record.get("cdn_url"),
                "cdn_etag": record.get("cdn_etag"),
                "cdn_last_modified": record.get("cdn_last_modified"),
            }
            snapshots.append((record["id"], info, cache))

        timeout = min(120, max(3, int(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT))))
        max_bytes = min(100, max(1, int(self.settings.get("max_file_size_mb", 25)))) * 1024 * 1024
        stop_event = self.check_stop_event

        date_jobs = queue.Queue()  # lightweight IDs only; never downloaded bodies
        jobs = {rid: (info, cache) for rid, info, cache in snapshots}
        use_cdns = bool(self.settings.get("use_alternate_cdns", True))

        def read_dates():
            # Only this worker waits on the REST rate limiter. No RAW slot is held.
            try:
                while not stop_event.is_set():
                    rid = date_jobs.get()
                    if rid is None or stop_event.is_set():
                        break
                    info, cache = jobs[rid]
                    try:
                        stamp, error = _github_file_updated_at(info, timeout=min(timeout, 6))
                    except Exception as exc:
                        stamp, error = None, str(exc)
                    if not stop_event.is_set():
                        post_event(self, ("date", rid, (stop_event, stamp, error, cache["updated_at"])))
            finally:
                post_event(self, ("dates_done", None, stop_event))

        def run_checks():
            valid = [(rid, info, cache) for rid, info, cache in snapshots if info is not None]
            for rid, info, _cache in snapshots:
                if stop_event.is_set():
                    break
                if info is None:
                    post_event(self, ("result", rid, {"line_count": None, "format": None, "updated_at": None,
                        "content_error": "Invalid GitHub file link", "metadata_error": None, "etag": None}))
            if stop_event.is_set():
                post_event(self, ("finished", None, {"stopped": True}))
                return
            try:
                configured_workers = max(1, min(MAX_WORKERS, int(self.settings.get("concurrency", 20))))
            except (TypeError, ValueError):
                configured_workers = 20
            # Reserve headroom for decoding, Base64 and temporary copies.
            configured_workers = min(configured_workers, max(1, (256 * 1024 * 1024) // (8 * max_bytes)))
            pool = ThreadPoolExecutor(max_workers=min(configured_workers, max(1, len(valid))), thread_name_prefix="SubscriptionFile")
            source = iter(valid)
            future_map = {}
            def refill():
                while len(future_map) < configured_workers and not stop_event.is_set():
                    try:
                        rid, info, cache = next(source)
                    except StopIteration:
                        break
                    future = pool.submit(
                    inspect_link, info, timeout=timeout, max_bytes=max_bytes,
                    previous_etag=cache.get("etag"), previous_last_modified=cache.get("last_modified"),
                    cached_line_count=cache.get("line_count"), cached_format=cache.get("format"),
                    cached_file_size_bytes=cache.get("file_size_bytes"),
                    cached_updated_at=cache.get("updated_at"), cached_metadata_source=cache.get("metadata_source"),
                    previous_cdn_url=cache.get("cdn_url"), previous_cdn_etag=cache.get("cdn_etag"),
                    previous_cdn_last_modified=cache.get("cdn_last_modified"),
                    use_alternate_cdns=use_cdns, defer_metadata=True, cancel_event=stop_event,
                )
                    future_map[future] = rid
            refill()
            pending = set(future_map)
            try:
                while pending:
                    if stop_event.is_set():
                        for future in pending:
                            future.cancel()
                        pool.shutdown(wait=True, cancel_futures=True)
                        post_event(self, ("finished", None, {"stopped": True}))
                        return
                    done, pending = wait(pending, timeout=.20, return_when=FIRST_COMPLETED)
                    for future in done:
                        rid = future_map.pop(future)
                        try:
                            result = future.result()
                        except Exception as exc:
                            result = {"line_count": None, "format": None, "updated_at": None,
                                      "content_error": str(exc), "metadata_error": None, "etag": None}
                        if not stop_event.is_set():
                            post_event(self, ("result", rid, result))
                            if not result.get("content_error") and result.get("metadata_source") != "commit":
                                date_jobs.put(rid)
                    refill()
                    pending = set(future_map)
                pool.shutdown(wait=True)
                post_event(self, ("finished", None, {"stopped": False}))
            except Exception:
                pool.shutdown(wait=False, cancel_futures=True)
                raise

        def coordinate():
            try:
                run_checks()
            except Exception:
                stop_event.set()
                post_event(self, ("finished", None, {"stopped": True}))
                log_error("check_worker", traceback.format_exc())
            finally:
                date_jobs.put(None)

        threading.Thread(target=read_dates, name="CommitDates", daemon=True).start()
        threading.Thread(target=coordinate, name="SubscriptionCheck", daemon=True).start()
        self._process_queue()

    def stop_check(self) -> None:
        """Cancel queued work and stop accepting new inspection results."""
        if not (self.check_running or self.metadata_running) or self.check_stop_requested:
            if not (self.check_running or self.metadata_running):
                self._message("info", tr(self.language, "check_not_running"))
            return
        self.check_stop_requested = True
        self.check_stop_event.set()
        if not self.check_running:
            self.results_dirty = True
            self.stop_button.configure(state="disabled")
            self._set_status(tr(self.language, "force_stopping"))
            self.last_batch = 0.0
            self._process_queue()
            return
        self.stop_button.configure(state="disabled", text=tr(self.language, "force_stopping"))
        self._set_status(tr(self.language, "force_stopping"))
        self._process_queue()

    def _process_queue(self) -> None:
        if self.closing:
            return
        # Keep one Tk queue-poll timer only, even when several operations start
        # (or complete) close together.
        if self.queue_after_id is not None:
            try:
                self.after_cancel(self.queue_after_id)
            except tk.TclError:
                pass
            self.queue_after_id = None
        try:
            deadline = time.monotonic() + 0.012
            while time.monotonic() < deadline:
                kind, record_id, payload = self.event_queue.get_nowait()
                if kind == "result":
                    self.pending_rows.discard(record_id)
                    record = self.record_by_id.get(record_id)
                    if record:
                        old_updated = record.get("updated_at")
                        if payload.get("content_error"):
                            record.update(updated_at=None, metadata_source=None, line_count=None,
                                          file_size_bytes=None, raw_source_name=None, etag=None,
                                          last_modified=None, cdn_url=None, cdn_etag=None,
                                          cdn_last_modified=None)
                        new_updated = payload.get("updated_at")
                        if new_updated:
                            record["updated_this_check"] = is_newer(new_updated, old_updated)
                            if record["updated_this_check"]:
                                self.check_updated += 1
                            record["updated_at"] = new_updated
                        else:
                            record["updated_this_check"] = False
                        if payload.get("line_count") is not None:
                            if not new_updated and not payload.get("unchanged"):
                                record["updated_at"] = None
                                record["metadata_source"] = None
                            record["line_count"] = payload["line_count"]
                            record["content_error"] = None
                        if payload.get("file_size_bytes") is not None:
                            record["file_size_bytes"] = payload["file_size_bytes"]
                        if payload.get("format") is not None:
                            record["format"] = payload["format"]
                        elif payload.get("content_error"):
                            record["content_error"] = payload["content_error"]
                        record["metadata_error"] = payload.get("metadata_error")
                        record["metadata_source"] = payload.get("metadata_source") or record.get("metadata_source")
                        record["last_modified"] = payload.get("last_modified") or record.get("last_modified")
                        errors = [str(value) for value in (record.get("content_error"), record.get("metadata_error")) if value]
                        record["last_error"] = " | ".join(dict.fromkeys(errors)) or None
                        if "etag" in payload:
                            record["etag"] = payload.get("etag")
                        if "last_modified" in payload:
                            record["last_modified"] = payload.get("last_modified")
                        if "cdn_url" in payload:
                            record["cdn_url"] = payload.get("cdn_url")
                            record["cdn_etag"] = payload.get("cdn_etag")
                            record["cdn_last_modified"] = payload.get("cdn_last_modified")
                        # Store the actual content origin on every successful
                        # inspection, including direct GitHub RAW responses.
                        if payload.get("raw_source_name"):
                            record["raw_source_name"] = payload.get("raw_source_name")
                        record["last_checked"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                        record["description"] = self._record_description(record)
                        if record.get("content_error"):
                            self.check_failed += 1
                    self.check_done += 1
                    self.results_dirty = True
                elif kind == "date":
                    token, stamp, error, original = payload
                    if token is not self.check_stop_event or token.is_set():
                        continue
                    record = self.record_by_id.get(record_id)
                    if record is None:
                        continue
                    record["metadata_error"] = error
                    record["last_error"] = record.get("content_error") or error
                    if stamp:
                        changed = is_newer(stamp, original)
                        self.check_updated += int(changed) - int(bool(record.get("updated_this_check")))
                        record.update(updated_at=stamp, metadata_source="commit", updated_this_check=changed)
                    self.results_dirty = True
                elif kind == "dates_done":
                    if payload is not self.check_stop_event:
                        continue
                    self.metadata_running = False
                    self.check_stop_requested = False
                    self.results_dirty = True
                    self.last_batch = 0.0
                    self.stop_button.pack_forget()
                    self._set_status(tr(self.language, "check_stopped") if payload.is_set() else tr(self.language, "check_complete", total=self.check_total,
                                        updated=self.check_updated, failed=self.check_failed))
                elif kind == "internet":
                    ok, detail, show_dialog = payload
                    self.internet_probe_pending = False
                    self._update_internet_status(ok, detail)
                    if show_dialog:
                        text = tr(self.language, "internet_ok") if ok else tr(self.language, "internet_failed", detail=detail)
                        self._message("info" if ok else "warning", text)
                elif kind == "internet_test_result":
                    result = payload or {}
                    endpoint_id = str(record_id or result.get("id", ""))
                    iid = self.internet_rows.get(endpoint_id)
                    if iid and self.internet_tree is not None and self.internet_tree.winfo_exists():
                        passed = bool(result.get("check_passed"))
                        reached = bool(result.get("http_reached"))
                        ignored = bool(result.get("ignored"))
                        self.internet_test_counts["done"] += 1
                        if passed:
                            self.internet_test_counts["ok"] += 1
                            row_state = "passed"
                            result_text = tr(self.language, "internet_passed")
                        elif ignored:
                            self.internet_test_counts["ignored"] += 1
                            row_state = "ignored"
                            result_text = tr(self.language, "internet_ipv6_ignored")
                        elif reached:
                            self.internet_test_counts["failed"] += 1
                            row_state = "reached"
                            result_text = tr(self.language, "internet_http_only")
                        else:
                            self.internet_test_counts["failed"] += 1
                            row_state = "failed"
                            result_text = tr(self.language, "internet_unreachable")
                        endpoint = next((item for item in INTERNET_ENDPOINTS if str(item.get("id")) == endpoint_id), {})
                        name = endpoint.get("name_fa") if self.language == "fa" else endpoint.get("name_en")
                        category_key = str(endpoint.get("category") or result.get("category") or "")
                        category = INTERNET_CATEGORY_TEXT.get(category_key, {}).get(self.language, category_key)
                        values = (
                            int(endpoint_id), result.get("provider", endpoint.get("provider", "")), name or "",
                            result.get("url", endpoint.get("url", "")), category, result_text,
                            result.get("http_status") if result.get("http_status") is not None else "—",
                            result.get("elapsed_ms") if result.get("elapsed_ms") is not None else "—",
                            result.get("message", result.get("error", "")),
                        )
                        self.internet_tree.item(iid, values=values, tags=(row_state,))
                        self.internet_progress.configure(value=self.internet_test_counts["done"])
                        self.internet_summary_label.configure(text=tr(self.language, "internet_summary", **self.internet_test_counts))
                elif kind == "internet_test_finished":
                    self.internet_test_running = False
                    try:
                        self.internet_run_button.configure(state="normal")
                        self.internet_stop_button.configure(state="disabled")
                    except (tk.TclError, AttributeError):
                        pass
                    counts = self.internet_test_counts
                    if counts["done"]:
                        current_results = []
                        if self.internet_tree is not None and self.internet_tree.winfo_exists():
                            for endpoint in INTERNET_ENDPOINTS:
                                iid = self.internet_rows.get(str(endpoint.get("id")))
                                if not iid:
                                    continue
                                values = self.internet_tree.item(iid, "values")
                                # Each rendered row is associated with its completed result below.
                                if values and str(values[5]) != tr(self.language, "internet_pending"):
                                    state = self.internet_tree.item(iid, "tags")
                                    current_results.append({
                                        "id": endpoint.get("id"), "provider": endpoint.get("provider"),
                                        "independence_group": endpoint.get("independence_group"),
                                        "http_reached": str(values[6]) != "—",
                                        "check_passed": bool(state and state[0] == "passed"),
                                    })
                        summary = internet_connectivity.summarize(current_results, required_providers=2)
                        ok = bool(summary.get("http_network_reachable"))
                        detail = (f"{summary['independent_provider_groups_reached']} independent providers reached; "
                                  f"{counts['ok']} checks passed; {counts['failed']} failed; {counts['ignored']} IPv6 ignored")
                        self._update_internet_status(ok, detail)
                    if not (payload or {}).get("stopped") and counts["done"] == counts["total"]:
                        self._set_status(tr(self.language, "internet_finished"))
                elif kind == "update_result":
                    self.update_pending = False
                    if isinstance(payload, dict):
                        latest = payload.get("latest")
                        error = payload.get("error")
                        silent = bool(payload.get("silent"))
                        release = payload.get("release")
                        asset = payload.get("asset")
                        checksum_asset = payload.get("checksum_asset")
                    else:
                        latest, error = payload
                        silent, release, asset, checksum_asset = False, None, None, None
                    if error:
                        if error == "not_found":
                            status_text = tr(self.language, "update_not_configured")
                        else:
                            status_text = tr(self.language, "update_failed", detail=str(error))
                        if getattr(self, "update_status_label", None) is not None:
                            try: self.update_status_label.configure(text=status_text)
                            except tk.TclError: pass
                        if not silent:
                            self._message("info" if error == "not_found" else "warning", status_text)
                    elif latest:
                        self._present_update(latest, release=release, asset=asset,
                                             checksum_asset=checksum_asset, silent=silent)
                    else:
                        status_text = tr(self.language, "update_unknown")
                        if getattr(self, "update_status_label", None) is not None:
                            try: self.update_status_label.configure(text=status_text)
                            except tk.TclError: pass
                        if not silent:
                            self._message("info", status_text)
                elif kind == "update_download_ready":
                    temp_exe, filename, expected_hash = payload
                    self._finish_update_install(temp_exe, filename, expected_hash)
                elif kind == "update_download_failed":
                    self.update_download_in_progress = False
                    self.update_download_cancel_event = None
                    self.update_download_path = None
                    detail = str(payload or "Download failed")
                    log_error("update_download", detail)
                    self._set_update_offer_status(tr(self.language, "update_failed", detail=detail), enable_install=True)
                    self._message("error", tr(self.language, "update_failed", detail=detail))
                elif kind == "finished":
                    stopped = self.check_stop_event.is_set() or bool((payload or {}).get("stopped"))
                    self.pending_rows.clear()
                    self.check_running = False
                    self.check_stop_requested = False
                    self.check_button.configure(state="normal")
                    if stopped:
                        self.stop_button.pack_forget()
                    self.stop_button.configure(state="normal", text=tr(self.language, "force_stop"))
                    self.results_dirty = True
                    self.last_batch = 0.0
                    if stopped:
                        self._set_status(tr(self.language, "check_stopped"))
                    else:
                        message = tr(self.language, "check_complete", total=self.check_total, updated=self.check_updated, failed=self.check_failed)
                        self._set_status((f"بررسی RAW تمام شد. {self.check_done} لینک، {self.check_failed} خطا. در حال دریافت تاریخ‌ها…" if self.language == "fa"
                                          else f"RAW complete. {self.check_done} links, {self.check_failed} failed. Fetching dates…") if self.metadata_running else message)
                    self._schedule_next_check()
        except queue.Empty:
            pass
        except Exception as exc:
            log_error("queue_processing", traceback.format_exc())
        if self.results_dirty:
            self.progress.configure(value=self.check_done)
            # Coalesce bursts and force the final batch on completion or stop.
            if time.monotonic() - self.last_batch >= (1.0 if self.check_running or self.metadata_running else 0.0):
                self.results_dirty = False
                if not self.check_running and not self.metadata_running:
                    self._save_data()
                if not getattr(self, "window_hidden", False):
                    self._render_table()
                self.last_batch = time.monotonic()
        if self.check_running or self.metadata_running or self.results_dirty or self.internet_probe_pending or self.update_pending or self.internet_test_running or self.update_download_in_progress or not self.event_queue.empty():
            if self.queue_after_id is None:
                self.queue_after_id = self.after(POLL_MS, self._process_queue)

    @staticmethod
    def _saturday_week_start(value: dt.date) -> dt.date:
        """Return the Saturday that starts the Persian scheduling week."""
        return value - dt.timedelta(days=(value.weekday() - 5) % 7)

    def _schedule_next_check(self) -> None:
        if self.schedule_after_id is not None:
            try:
                self.after_cancel(self.schedule_after_id)
            except tk.TclError:
                pass
            self.schedule_after_id = None
        if os.name == "nt":
            poll_id = getattr(self, "scheduled_poll_id", None)
            if poll_id:
                self.after_cancel(poll_id)
                self.scheduled_poll_id = None
            if self.settings.get("schedule_enabled") and not self.closing:
                self.scheduled_poll_id = self.after(500, self._poll_scheduled_request)
            return
        if not self.settings.get("schedule_enabled") or self.closing:
            return
        if os.name == "nt":
            return  # Native Task Scheduler owns all Windows triggers.
        mode = str(self.settings.get("schedule_mode", "interval"))
        now = dt.datetime.now().astimezone()
        if mode == "interval":
            try:
                minutes = max(1, min(10080, int(self.settings.get("check_interval_minutes", 60))))
            except (TypeError, ValueError):
                minutes = 60
            delay_ms = minutes * 60 * 1000
        else:
            try:
                hour, minute = map(int, str(self.settings.get("schedule_time", "09:00")).split(":", 1))
                if not (0 <= hour <= 23 and 0 <= minute <= 59):
                    raise ValueError
                anchor = dt.date.fromisoformat(str(self.settings.get("schedule_start_date") or now.date().isoformat()))
                run_time = dt.time(hour, minute)
            except Exception as exc:
                log_error("schedule_invalid", str(exc))
                self.settings["schedule_enabled"] = False
                self._save_settings()
                self._set_status(tr(self.language, "schedule_invalid"))
                return

            def candidate_on(day: dt.date) -> dt.datetime:
                return dt.datetime.combine(day, run_time).astimezone()

            target: dt.datetime | None = None
            first_day = max(anchor, now.date())
            if mode == "once":
                candidate = candidate_on(anchor)
                if candidate <= now:
                    self.settings["schedule_enabled"] = False
                    self._save_settings()
                    self._set_status(tr(self.language, "schedule_once_expired"))
                    return
                target = candidate
            elif mode == "daily":
                candidate = candidate_on(first_day)
                if candidate <= now:
                    candidate = candidate_on(first_day + dt.timedelta(days=1))
                target = candidate
            elif mode == "weekly":
                try:
                    every_weeks = max(1, min(52, int(self.settings.get("schedule_weeks_interval", 1))))
                    weekday = max(0, min(6, int(self.settings.get("schedule_weekday", 5))))
                except (TypeError, ValueError):
                    every_weeks, weekday = 1, 5
                anchor_week = self._saturday_week_start(anchor)
                # Search a bounded horizon; this is inexpensive (at most ten years).
                for offset in range((first_day - now.date()).days, (first_day - now.date()).days + 3660):
                    day = now.date() + dt.timedelta(days=offset)
                    if day < anchor or day.weekday() != weekday:
                        continue
                    week_index = (self._saturday_week_start(day) - anchor_week).days // 7
                    if week_index % every_weeks:
                        continue
                    candidate = candidate_on(day)
                    if candidate > now:
                        target = candidate
                        break
            elif mode == "monthly":
                import calendar
                try:
                    every_months = max(1, min(12, int(self.settings.get("schedule_months_interval", 1))))
                    month_day = max(1, min(31, int(self.settings.get("schedule_month_day", 1))))
                except (TypeError, ValueError):
                    every_months, month_day = 1, 1
                anchor_month_index = anchor.year * 12 + anchor.month - 1
                current_month_index = max(anchor_month_index, first_day.year * 12 + first_day.month - 1)
                elapsed_months = current_month_index - anchor_month_index
                first_interval = ((elapsed_months + every_months - 1) // every_months) * every_months
                for month_offset in range(first_interval, first_interval + 1200, every_months):
                    month_index = anchor_month_index + month_offset
                    year, month0 = divmod(month_index, 12)
                    month = month0 + 1
                    day_number = min(month_day, calendar.monthrange(year, month)[1])
                    day = dt.date(year, month, day_number)
                    if day < anchor:
                        continue
                    candidate = candidate_on(day)
                    if candidate > now:
                        target = candidate
                        break
            else:
                log_error("schedule_invalid", f"Unknown schedule mode: {mode}")
                self.settings["schedule_enabled"] = False
                self._save_settings()
                return

            if target is None:
                self.settings["schedule_enabled"] = False
                self._save_settings()
                self._set_status(tr(self.language, "schedule_invalid"))
                return
            delay_ms = max(1000, int((target - now).total_seconds() * 1000))

        self.schedule_after_id = self.after(delay_ms, self._scheduled_check)

    def _poll_scheduled_request(self) -> None:
        self.scheduled_poll_id = None
        if self.closing:
            return
        marker = APP_DIR / ".scheduled-check"
        if marker.exists() and not self.check_running and not self.metadata_running:
            try:
                marker.unlink()
                if self.settings.get("schedule_enabled"):
                    self._scheduled_check()
            except OSError:
                log_error("scheduled_request", traceback.format_exc())
        if self.settings.get("schedule_enabled") and not self.closing and not self.scheduled_poll_id:
            self.scheduled_poll_id = self.after(500, self._poll_scheduled_request)

    def _scheduled_check(self) -> None:
        self.schedule_after_id = None
        was_once = str(self.settings.get("schedule_mode", "")) == "once"
        if was_once:
            self.settings["schedule_enabled"] = False
            self._save_settings()
        self.check_all(automatic=True, silent=True)
        if not was_once:
            self._schedule_next_check()

    def _schedule_internet_probe(self) -> None:
        if self.internet_after_id is not None:
            try: self.after_cancel(self.internet_after_id)
            except tk.TclError: pass
        if not self.closing:
            self.internet_after_id = self.after(60_000, self._periodic_internet_probe)

    def _periodic_internet_probe(self) -> None:
        self.internet_after_id = None
        self.check_internet(show_dialog=False)
        self._schedule_internet_probe()

    def check_internet(self, *, show_dialog: bool = False) -> None:
        """Probe independent, representative providers using TimeServerTester validation rules."""
        if self.internet_probe_pending:
            return
        self.internet_probe_pending = True
        self.internet_label.configure(text=tr(self.language, "internet_checking"), foreground=self.colors.get("muted", "#687482"))
        targets = [endpoint for endpoint in INTERNET_ENDPOINTS if endpoint.get("id") in INTERNET_STATUS_ENDPOINT_IDS]
        timeout = max(2.0, float(INTERNET_DEFAULTS.get("timeout_seconds", 5)))
        workers = max(1, min(20, int(self.settings.get("internet_concurrency", INTERNET_DEFAULTS.get("max_workers", 20)))))
        def worker():
            results = []
            try:
                with ThreadPoolExecutor(max_workers=min(workers, len(targets)), thread_name_prefix="StatusProbe") as pool:
                    futures = [pool.submit(internet_connectivity.check_endpoint, endpoint, timeout,
                                           int(INTERNET_DEFAULTS.get("max_response_bytes", 65536)), APP_USER_AGENT)
                               for endpoint in targets]
                    for future in futures:
                        try:
                            results.append(future.result())
                        except Exception as exc:
                            results.append({"http_reached": False, "check_passed": False, "message": str(exc)})
                summary = internet_connectivity.summarize(results, required_providers=2)
                ok = bool(summary.get("http_network_reachable"))
                detail = (f"{summary['independent_provider_groups_reached']} independent providers reached; "
                          f"{summary['check_passed_count']} endpoint checks passed")
                if not ok:
                    detail = "; ".join(str(item.get("message") or "unreachable") for item in results)
            except Exception as exc:
                ok, detail = False, str(exc)
            post_event(self, ("internet", None, (ok, detail, show_dialog)))
        threading.Thread(target=worker, name="InternetStatus", daemon=True).start()
        self._process_queue()

    def _update_internet_status(self, ok: bool, detail: str) -> None:
        self._internet_ok = ok
        self._internet_detail = detail
        self.internet_label.configure(text=tr(self.language, "online" if ok else "offline"),
                                      foreground=self.colors.get("green" if ok else "red", "#176b35" if ok else "#a32626"))
        self.internet_label.configure(cursor="hand2")

    def open_internet_test_window(self) -> None:
        """Show the complete 36-endpoint Internet dashboard using the TimeServerTester layout."""
        existing = self.internet_window
        if existing is not None:
            try:
                if existing.winfo_exists():
                    self._activate_dialog(existing, focus_widget=getattr(self, "internet_run_button", None))
                    if not self.internet_test_running:
                        self._start_internet_test()
                    return
            except tk.TclError:
                self.internet_window = None

        window = tk.Toplevel(self)
        self.internet_window = window
        window.title(tr(self.language, "internet_window_title"))
        # This is a full dashboard window, not a modal tool dialog: retain the
        # native Windows titlebar (Minimize / Maximize / Restore / Close).
        window.overrideredirect(False)
        window.resizable(True, True)
        left, top, right, bottom = self._work_area()
        work_width, work_height = max(1, right-left), max(1, bottom-top)
        try:
            percent = max(50, min(100, int(self.settings.get("internet_window_percent", 80))))
        except (TypeError, ValueError):
            percent = 80
        dialog_width = max(1, round(work_width * percent / 100))
        dialog_height = max(1, round(work_height * percent / 100))
        window.minsize(max(1, round(work_width * .50)), max(1, round(work_height * .50)))
        if percent >= 100:
            self._maximize_window(window)
        else:
            x = left + (work_width-dialog_width)//2
            y = top + (work_height-dialog_height)//2
            window.geometry(f"{dialog_width}x{dialog_height}{x:+d}{y:+d}")
        self._set_dialog_icon(window)
        window.protocol("WM_DELETE_WINDOW", self._close_internet_window)
        body = ttk.Frame(window, padding=12)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        intro = ttk.Label(body, text=tr(self.language, "internet_intro"), wraplength=1160,
                          justify="right" if self.language == "fa" else "left",
                          anchor="e" if self.language == "fa" else "w")
        intro.grid(row=0, column=0, sticky="ew", pady=(0, 9))

        table_frame = ttk.Frame(body, relief="solid" if self.gridlines_var.get() else "flat", borderwidth=1 if self.gridlines_var.get() else 0)
        self.internet_table_frame = table_frame
        table_frame.grid(row=1, column=0, sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        columns = ("no", "provider", "name", "url", "category", "result", "http", "elapsed", "detail")
        self.internet_tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        self.internet_tree.configure(displaycolumns=tuple(reversed(columns)) if self.language == "fa" else columns)
        titles = {
            "no": "#", "provider": tr(self.language, "internet_provider"),
            "name": tr(self.language, "internet_name"), "url": tr(self.language, "internet_endpoint"),
            "category": tr(self.language, "internet_category"), "result": tr(self.language, "internet_result"),
            "http": tr(self.language, "internet_http"), "elapsed": tr(self.language, "internet_elapsed"),
            "detail": tr(self.language, "internet_detail"),
        }
        widths = {"no": 52, "provider": 135, "name": 225, "url": 390, "category": 145,
                  "result": 200, "http": 75, "elapsed": 95, "detail": 300}
        centered = {"no", "category", "result", "http", "elapsed"}
        for column in columns:
            anchor = "center" if column in centered else ("e" if self.language == "fa" else "w")
            if column == "url":
                anchor = "w"  # URLs remain technical LTR identifiers in both languages.
            self.internet_tree.heading(column, text=titles[column], anchor=anchor,
                                       command=lambda col=column: self._sort_internet_table(col))
            self.internet_tree.column(column, width=widths[column], minwidth=widths[column],
                                      stretch=column in ("name", "url", "detail"), anchor=anchor)
        self.internet_tree.tag_configure("passed", foreground=self.colors.get("green", "#176b35"))
        self.internet_tree.tag_configure("reached", foreground=self.colors.get("amber", "#a66a00"))
        self.internet_tree.tag_configure("failed", foreground=self.colors.get("red", "#a32626"))
        self.internet_tree.tag_configure("ignored", foreground=self.colors.get("muted", "#687482"))
        self.internet_tree.tag_configure("pending", foreground=self.colors.get("muted", "#687482"))
        yscroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.internet_tree.yview)
        xscroll = ttk.Scrollbar(table_frame, orient="horizontal", command=self.internet_tree.xview)
        self.internet_y_scroll, self.internet_x_scroll = yscroll, xscroll
        self.internet_tree.configure(yscrollcommand=self._internet_tree_y_scroll, xscrollcommand=self._internet_tree_x_scroll)
        self.internet_tree.bind("<Configure>", self._schedule_network_gridlines, add="+")
        self.internet_tree.bind("<Expose>", self._schedule_network_gridlines, add="+")
        self.internet_tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")

        self.internet_rows = {}
        for endpoint in INTERNET_ENDPOINTS:
            endpoint_id = int(endpoint["id"])
            name = endpoint.get("name_fa") if self.language == "fa" else endpoint.get("name_en")
            category_key = str(endpoint.get("category") or "")
            category = INTERNET_CATEGORY_TEXT.get(category_key, {}).get(self.language, category_key)
            values = (endpoint_id, endpoint.get("provider", ""), name or "", endpoint.get("url", ""),
                      category, tr(self.language, "internet_pending"), "—", "—", "")
            iid = self.internet_tree.insert("", "end", values=values, tags=("pending",))
            self.internet_rows[str(endpoint_id)] = iid
        first = next(iter(self.internet_rows.values()), None)
        if first:
            self.internet_tree.selection_set(first)
            self.internet_tree.focus(first)
            self.internet_tree.see(first)

        self.internet_progress = DirectionalProgressbar(body, maximum=len(INTERNET_ENDPOINTS), language=self.language)
        self.internet_progress.grid(row=2, column=0, sticky="ew", pady=(9, 3))
        self.internet_summary_label = ttk.Label(body, text="", anchor="e" if self.language == "fa" else "w")
        self.internet_summary_label.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        buttons = ttk.Frame(body)
        buttons.grid(row=4, column=0, sticky="ew")
        side = "right" if self.language == "fa" else "left"
        self.internet_run_button = ttk.Button(buttons, text=tr(self.language, "internet_run_test"), command=self._start_internet_test)
        self.internet_run_button.pack(side=side, padx=4)
        self.internet_stop_button = ttk.Button(buttons, text=tr(self.language, "internet_stop"), command=self._stop_internet_test, state="disabled")
        self.internet_stop_button.pack(side=side, padx=4)
        ttk.Button(buttons, text=tr(self.language, "ok"), command=self._close_internet_window).pack(side="right" if self.language == "fa" else "left", padx=4)
        window.bind("<Escape>", lambda _e: (self._close_internet_window(), "break")[1])
        self.internet_progress.set_palette(self.colors)
        self._activate_dialog(window, focus_widget=self.internet_run_button)
        self._schedule_network_gridlines()
        self._start_internet_test()

    def _sort_internet_table(self, column: str) -> None:
        tree = self.internet_tree
        if tree is None:
            return
        if self.internet_sort_column == column:
            self.internet_sort_descending = not self.internet_sort_descending
        else:
            self.internet_sort_column = column
            self.internet_sort_descending = False
        rows = [(iid, tree.set(iid, column)) for iid in tree.get_children("")]
        if column in ("no", "http", "elapsed"):
            def key(item):
                try:
                    return (0, float(item[1]))
                except (TypeError, ValueError):
                    return (1, float("inf"))
        else:
            key = lambda item: str(item[1] or "").casefold()
        rows.sort(key=key, reverse=self.internet_sort_descending)
        for index, (iid, _value) in enumerate(rows):
            tree.move(iid, "", index)

    def _close_internet_window(self) -> None:
        self._stop_internet_test()
        window = self.internet_window
        self.internet_window = None
        if self.internet_gridline_redraw_after_id is not None:
            try: self.after_cancel(self.internet_gridline_redraw_after_id)
            except tk.TclError: pass
            self.internet_gridline_redraw_after_id = None
        for line in self.internet_gridline_widgets:
            try: line.destroy()
            except tk.TclError: pass
        self.internet_gridline_widgets.clear()
        self.internet_tree = None
        self.internet_table_frame = None
        self.internet_y_scroll = self.internet_x_scroll = None
        try:
            if window is not None and window.winfo_exists():
                window.grab_release()
                window.destroy()
        except tk.TclError:
            pass

    @staticmethod
    def _probe_endpoint(endpoint: dict[str, Any], timeout: float = 5.0) -> dict[str, Any]:
        return internet_connectivity.check_endpoint(
            endpoint,
            timeout=timeout,
            max_response_bytes=int(INTERNET_DEFAULTS.get("max_response_bytes", 65536)),
            user_agent=APP_USER_AGENT,
        )

    def _start_internet_test(self) -> None:
        if self.internet_test_running or self.internet_tree is None:
            return
        try:
            if not self.internet_tree.winfo_exists():
                return
        except tk.TclError:
            return
        self.internet_test_running = True
        self.internet_test_stop_event.clear()
        total = len(INTERNET_ENDPOINTS)
        self.internet_test_counts = {"done": 0, "ok": 0, "failed": 0, "ignored": 0, "total": total}
        for endpoint in INTERNET_ENDPOINTS:
            endpoint_id = int(endpoint["id"])
            iid = self.internet_rows.get(str(endpoint_id))
            if iid:
                name = endpoint.get("name_fa") if self.language == "fa" else endpoint.get("name_en")
                category_key = str(endpoint.get("category") or "")
                category = INTERNET_CATEGORY_TEXT.get(category_key, {}).get(self.language, category_key)
                values = (endpoint_id, endpoint.get("provider", ""), name or "", endpoint.get("url", ""),
                          category, tr(self.language, "internet_pending"), "—", "—", "")
                self.internet_tree.item(iid, values=values, tags=("pending",))
        self.internet_progress.configure(maximum=total, value=0)
        self.internet_summary_label.configure(text=tr(self.language, "internet_summary", **self.internet_test_counts))
        self.internet_run_button.configure(state="disabled")
        self.internet_stop_button.configure(state="normal")
        timeout = max(2.0, float(INTERNET_DEFAULTS.get("timeout_seconds", 5)))
        try:
            workers = max(1, min(20, int(self.settings.get("internet_concurrency", INTERNET_DEFAULTS.get("max_workers", 20)))))
        except (TypeError, ValueError):
            workers = 20
        stop_event = self.internet_test_stop_event
        endpoints = list(INTERNET_ENDPOINTS)

        def worker():
            pool = ThreadPoolExecutor(max_workers=min(workers, len(endpoints)), thread_name_prefix="InternetProbe")
            futures = {pool.submit(self._probe_endpoint, endpoint, timeout): endpoint for endpoint in endpoints}
            pending = set(futures)
            try:
                while pending:
                    if stop_event.is_set():
                        for future in pending:
                            future.cancel()
                        pool.shutdown(wait=False, cancel_futures=True)
                        post_event(self, ("internet_test_finished", None, {"stopped": True}))
                        return
                    done, pending = wait(pending, timeout=.20, return_when=FIRST_COMPLETED)
                    for future in done:
                        endpoint = futures[future]
                        endpoint_id = str(endpoint.get("id"))
                        try:
                            result = future.result()
                        except Exception as exc:
                            result = {"id": endpoint.get("id"), "provider": endpoint.get("provider"),
                                      "url": endpoint.get("url"), "http_reached": False,
                                      "check_passed": False, "http_status": None, "elapsed_ms": None,
                                      "message": str(exc), "error": str(exc), "ipv6_only": bool(endpoint.get("ipv6_only"))}
                        if result.get("ipv6_only") and not result.get("http_reached"):
                            result["ignored"] = True
                        post_event(self, ("internet_test_result", endpoint_id, result))
                pool.shutdown(wait=True)
                post_event(self, ("internet_test_finished", None, {"stopped": False}))
            except Exception:
                pool.shutdown(wait=False, cancel_futures=True)
                post_event(self, ("internet_test_finished", None, {"stopped": True}))
                log_error("internet_test_worker", traceback.format_exc())
        threading.Thread(target=worker, name="InternetTest", daemon=True).start()
        self._process_queue()

    def _stop_internet_test(self) -> None:
        if self.internet_test_running:
            self.internet_test_stop_event.set()
            try:
                self.internet_stop_button.configure(state="disabled")
            except (tk.TclError, AttributeError):
                pass

    # ------------------------------------------------------------------
    # Settings and scheduling dialogs
    # ------------------------------------------------------------------
    def _format_schedule_date(self, value: dt.date) -> str:
        if self.language == "fa":
            year, month, day = gregorian_to_jalali(value.year, value.month, value.day)
            return f"{year:04d}/{month:02d}/{day:02d}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        return value.isoformat()

    def _parse_schedule_date(self, value: str) -> dt.date:
        ascii_digits = str(value).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        parts = re.split(r"[-/]", ascii_digits)
        if len(parts) != 3 or not all(part.isdigit() for part in parts):
            raise ValueError("Date must use year/month/day")
        year, month, day = (int(part) for part in parts)
        return jalali_to_gregorian(year, month, day) if self.language == "fa" else dt.date(year, month, day)

    def open_schedule_dialog(self) -> None:
        existing = getattr(self, "schedule_dialog", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    self._activate_dialog(existing)
                    return
            except tk.TclError:
                self.schedule_dialog = None

        window = tk.Toplevel(self)
        self.schedule_dialog = window
        window.title(tr(self.language, "schedule_title"))
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        window.protocol("WM_DELETE_WINDOW", lambda: self._close_schedule_dialog())
        rtl = self.language == "fa"
        side = "right" if rtl else "left"
        anchor = "e" if rtl else "w"
        justify = "right" if rtl else "left"
        frame = ttk.Frame(window, padding=(14, 12))
        frame.pack(fill="both", expand=True)

        enabled = tk.BooleanVar(value=bool(self.settings.get("schedule_enabled", False)))
        mode = tk.StringVar(value=str(self.settings.get("schedule_mode", "interval")))
        interval = tk.StringVar(value=str(self.settings.get("check_interval_minutes", 60)))
        try:
            start_date = dt.date.fromisoformat(str(self.settings.get("schedule_start_date") or dt.date.today().isoformat()))
        except (TypeError, ValueError):
            start_date = dt.date.today()
        date_text = tk.StringVar(value=self._format_schedule_date(start_date))
        run_time = tk.StringVar(value=str(self.settings.get("schedule_time", "09:00")))
        weekday = tk.StringVar(value=str(self.settings.get("schedule_weekday", 5)))
        weeks_interval = tk.StringVar(value=str(self.settings.get("schedule_weeks_interval", 1)))
        month_day = tk.StringVar(value=str(self.settings.get("schedule_month_day", 1)))
        months_interval = tk.StringVar(value=str(self.settings.get("schedule_months_interval", 1)))

        self.schedule_enable_control = self._directional_checkbutton(
            frame, tr(self.language, "schedule_enable"), enabled
        )
        self.schedule_enable_control.pack(anchor=anchor, fill="x", pady=(0, 9))

        schedule_box = ttk.LabelFrame(frame, text=tr(self.language, "schedule_mode"), padding=(8, 7))
        schedule_box.pack(fill="x", pady=(0, 8))
        mode_labels = {
            "interval": tr(self.language, "schedule_interval_mode"),
            "once": tr(self.language, "schedule_once"),
            "daily": tr(self.language, "schedule_daily"),
            "weekly": tr(self.language, "schedule_weekly"),
            "monthly": tr(self.language, "schedule_monthly"),
        }
        radio_frame = ttk.Frame(schedule_box)
        radio_frame.pack(fill="x")
        for index, code in enumerate(("interval", "once", "daily", "weekly", "monthly")):
            rb = ttk.Radiobutton(radio_frame, text=mode_labels[code], variable=mode, value=code)
            column = (index % 3) if not rtl else (2 - (index % 3))
            rb.grid(row=index // 3, column=column, sticky=anchor, padx=7, pady=3)
        for column in range(3):
            radio_frame.columnconfigure(column, weight=1)

        details = ttk.LabelFrame(frame, text=tr(self.language, "schedule_details"), padding=(9, 7))
        details.pack(fill="x", pady=(0, 8))
        interval_row = ttk.Frame(details)
        ttk.Label(interval_row, text=tr(self.language, "interval"), anchor=anchor).pack(side=side, padx=6)
        ttk.Spinbox(interval_row, from_=1, to=10080, width=9, textvariable=interval, justify="center").pack(side=side)

        start_row = ttk.Frame(details)
        ttk.Label(start_row, text=tr(self.language, "schedule_start_date"), anchor=anchor).pack(side=side, padx=6)
        date_entry = ttk.Entry(start_row, width=13, textvariable=date_text, justify="center")
        date_entry.pack(side=side, padx=4)
        ttk.Label(start_row, text=tr(self.language, "schedule_time"), anchor=anchor).pack(side=side, padx=6)
        time_entry = ttk.Entry(start_row, width=7, textvariable=run_time, justify="center")
        time_entry.pack(side=side, padx=4)

        week_row = ttk.Frame(details)
        ttk.Label(week_row, text=tr(self.language, "schedule_every_weeks"), anchor=anchor).pack(side=side, padx=6)
        ttk.Spinbox(week_row, from_=1, to=52, width=5, textvariable=weeks_interval, justify="center").pack(side=side, padx=4)
        ttk.Label(week_row, text=tr(self.language, "schedule_weekday"), anchor=anchor).pack(side=side, padx=6)
        en_days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        fa_days = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
        day_labels = fa_days if rtl else en_days
        day_codes = [5, 6, 0, 1, 2, 3, 4] if rtl else [0, 1, 2, 3, 4, 5, 6]
        day_combo = ttk.Combobox(week_row, state="readonly", width=12, values=day_labels)
        try:
            day_index = max(0, min(6, int(weekday.get())))
        except ValueError:
            day_index = 5
        day_combo.current(day_codes.index(day_index))
        day_combo.pack(side=side)

        month_row = ttk.Frame(details)
        ttk.Label(month_row, text=tr(self.language, "schedule_every_months"), anchor=anchor).pack(side=side, padx=6)
        ttk.Spinbox(month_row, from_=1, to=12, width=5, textvariable=months_interval, justify="center").pack(side=side, padx=4)
        ttk.Label(month_row, text=tr(self.language, "schedule_month_day"), anchor=anchor).pack(side=side, padx=6)
        ttk.Spinbox(month_row, from_=1, to=31, width=5, textvariable=month_day, justify="center").pack(side=side)

        def update_mode_widgets(*_args):
            selected_mode = mode.get()
            for row in (interval_row, start_row, week_row, month_row):
                row.pack_forget()
            if selected_mode == "interval":
                interval_row.pack(fill="x", pady=5)
            else:
                start_row.pack(fill="x", pady=5)
                if selected_mode == "weekly":
                    week_row.pack(fill="x", pady=5)
                elif selected_mode == "monthly":
                    month_row.pack(fill="x", pady=5)

        for child in radio_frame.winfo_children():
            child.configure(command=update_mode_widgets)
        update_mode_widgets()
        note = ttk.Label(frame, text=tr(self.language, "schedule_note") + "\n" + tr(self.language, "schedule_date_hint"),
                         wraplength=500, justify=justify, anchor=anchor)
        note.pack(fill="x", pady=(1, 10))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")

        def save():
            selected_mode = mode.get()
            try:
                minutes = int(interval.get())
                if selected_mode == "interval" and not 1 <= minutes <= 10080:
                    raise ValueError("interval")
                weeks = int(weeks_interval.get())
                months = int(months_interval.get())
                month_day_value = int(month_day.get())
                if not 1 <= weeks <= 52 or not 1 <= months <= 12 or not 1 <= month_day_value <= 31:
                    raise ValueError("recurrence")
            except (TypeError, ValueError):
                self._message("warning", tr(self.language, "bad_interval"))
                return

            try:
                hh, mm = map(int, run_time.get().strip().split(":", 1))
                if not (0 <= hh <= 23 and 0 <= mm <= 59):
                    raise ValueError
            except Exception:
                self._message("warning", tr(self.language, "bad_time"))
                return

            try:
                chosen_date = self._parse_schedule_date(date_text.get()) if selected_mode != "interval" else dt.date.today()
            except Exception:
                self._message("warning", tr(self.language, "bad_date"))
                date_entry.focus_set()
                return
            if selected_mode == "once" and enabled.get():
                chosen = dt.datetime.combine(chosen_date, dt.time(hh, mm)).astimezone()
                if chosen <= dt.datetime.now().astimezone():
                    self._message("warning", tr(self.language, "schedule_once_past"))
                    return

            proposed = dict(self.settings)
            proposed.update({
                "schedule_enabled": bool(enabled.get()),
                "schedule_mode": selected_mode,
                "check_interval_minutes": minutes,
                "schedule_start_date": chosen_date.isoformat(),
                "schedule_time": f"{hh:02d}:{mm:02d}",
                "schedule_weekday": day_codes[day_combo.current()] if day_combo.current() >= 0 else 5,
                "schedule_weeks_interval": weeks,
                "schedule_month_day": month_day_value,
                "schedule_months_interval": months,
            })
            if os.name == "nt":
                try:
                    windows_scheduler.configure(proposed, APP_DIR, Path(__file__).resolve())
                except Exception as exc:
                    log_error("task_scheduler", traceback.format_exc())
                    self._message("error", ("خطا در ثبت زمان‌بندی ویندوز: " if self.language == "fa" else "Windows Task Scheduler error: ") + str(exc))
                    return
            self.settings.update(proposed)
            self._save_settings()
            self._schedule_next_check()
            self._close_schedule_dialog()
            self._set_status(tr(self.language, "schedule_saved"))

        ttk.Button(buttons, text=tr(self.language, "save_apply"), command=save).pack(side=side, padx=4)
        ttk.Button(buttons, text=tr(self.language, "cancel"), command=self._close_schedule_dialog).pack(side=side, padx=4)
        self._set_dialog_direction(window)
        window.bind("<Escape>", lambda _e: (self._close_schedule_dialog(), "break")[1])
        self._activate_dialog(window, focus_widget=next((child for child in radio_frame.winfo_children() if child.cget("value") == mode.get()), date_entry))

    def _close_schedule_dialog(self) -> None:
        window = self.schedule_dialog
        self.schedule_dialog = None
        try:
            if window is not None and window.winfo_exists():
                window.grab_release()
                window.destroy()
        except tk.TclError:
            pass

    def open_settings_dialog(self) -> None:
        window = tk.Toplevel(self); window.title(tr(self.language, "settings_title")); window.transient(self); window.resizable(False, False)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        language = tk.StringVar(value=self.language)
        theme = tk.StringVar(value=self.theme_mode)
        percent = tk.StringVar(value=str(self.settings.get("main_window_percent", 75)))
        timeout = tk.StringVar(value=str(self.settings.get("request_timeout_seconds", DEFAULT_TIMEOUT)))
        maxsize = tk.StringVar(value=str(self.settings.get("max_file_size_mb", 25)))
        concurrency = tk.StringVar(value=str(self.settings.get("concurrency", 20)))
        internet_concurrency = tk.StringVar(value=str(self.settings.get("internet_concurrency", 20)))
        internet_percent = tk.StringVar(value=str(self.settings.get("internet_window_percent", 80)))
        alternate_cdns = tk.BooleanVar(value=bool(self.settings.get("use_alternate_cdns", True)))
        fields = [
            ("language", language, [(tr(self.language, "lang_fa"), "fa"), (tr(self.language, "lang_en"), "en")]),
            ("theme", theme, [(tr(self.language, "theme_system"), "system"), (tr(self.language, "theme_light"), "light"), (tr(self.language, "theme_dark"), "dark")]),
            ("window_size", percent, None), ("internet_window_size", internet_percent, None),
            ("timeout", timeout, None), ("max_size", maxsize, None),
            ("concurrency", concurrency, None), ("internet_concurrency", internet_concurrency, None),
        ]
        combo_value_maps = {}
        for key, variable, options in fields:
            row = ttk.Frame(frame); row.pack(fill="x", pady=5)
            ttk.Label(row, text=tr(self.language, key), width=30, anchor="e" if self.language == "fa" else "w").pack(side="right" if self.language == "fa" else "left", padx=5)
            if options:
                combo = ttk.Combobox(row, textvariable=variable, state="readonly", width=19, values=[label for label, _ in options])
                combo.pack(side="right" if self.language == "fa" else "left")
                mapping = {value: label for label, value in options}
                reverse = {label: value for label, value in options}
                variable.set(mapping.get(variable.get(), options[0][0]))
                combo_value_maps[key] = reverse
            else:
                ranges = {
                    "window_size": range(50, 101),
                    "internet_window_size": range(50, 101),
                    "timeout": range(3, 121),
                    "max_size": range(1, 101),
                    "concurrency": range(1, 21),
                    "internet_concurrency": range(1, 21),
                }
                values = tuple(str(number) for number in ranges[key])
                combo = ttk.Combobox(row, textvariable=variable, state="readonly", width=12, values=values,
                                     justify="center")
                combo.pack(side="right" if self.language == "fa" else "left")
                if variable.get() not in values:
                    variable.set(values[0])
        cdn_control = self._directional_checkbutton(
            frame, tr(self.language, "alternate_cdns"), alternate_cdns
        )
        cdn_control.pack(anchor="e" if self.language == "fa" else "w", fill="x", pady=(9, 2))
        cdn_note = ttk.Label(
            frame, text=tr(self.language, "alternate_cdns_note"), wraplength=560,
            justify="right" if self.language == "fa" else "left",
            anchor="e" if self.language == "fa" else "w",
        )
        cdn_note.pack(fill="x", pady=(0, 4))
        buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(12, 0))
        def save():
            try:
                new_percent = max(50, min(100, int(percent.get())))
                new_timeout = max(3, min(120, int(timeout.get())))
                new_maxsize = max(1, min(100, int(maxsize.get())))
                new_concurrency = max(1, min(20, int(concurrency.get())))
                new_internet_concurrency = max(1, min(20, int(internet_concurrency.get())))
                new_internet_percent = max(50, min(100, int(internet_percent.get())))
            except ValueError:
                self._message("warning", tr(self.language, "settings_invalid_numeric")); return
            selected_lang = language.get()
            if selected_lang not in ("fa", "en"):
                selected_lang = combo_value_maps.get("language", {}).get(selected_lang, self.language)
            selected_theme = theme.get()
            if selected_theme not in ("system", "light", "dark"):
                selected_theme = combo_value_maps.get("theme", {}).get(selected_theme, self.theme_mode)
            self.settings.update({"language": selected_lang, "theme": selected_theme,
                                  "main_window_percent": new_percent, "request_timeout_seconds": new_timeout,
                                  "max_file_size_mb": new_maxsize, "concurrency": new_concurrency,
                                  "internet_concurrency": new_internet_concurrency,
                                  "internet_window_percent": new_internet_percent,
                                  "use_alternate_cdns": bool(alternate_cdns.get()),
                                  "settings_version": 3})
            self.language = selected_lang; self.theme_mode = selected_theme
            self._save_settings(); self.apply_theme(save=False); self._refresh_language(); self._build_menus(); self._render_table()
            self._resize_to_percent(new_percent)
            self._resize_internet_window_to_percent(new_internet_percent)
            window.destroy()
        def reset():
            if self._ask_yes_no(tr(self.language, "settings_reset_confirm")):
                if os.name == "nt":
                    try:
                        windows_scheduler.configure({"schedule_enabled": False}, APP_DIR, Path(__file__).resolve())
                    except Exception as exc:
                        self._message("error", str(exc)); return
                current_document = str(self.document_path) if self.document_path else ""
                self.settings = dict(DEFAULT_SETTINGS); self.settings["language"] = detect_language()
                self.settings["last_open_file"] = current_document
                self.settings["sort_key"] = self.sort_key
                self.settings["sort_reverse"] = self.sort_reverse
                self.language = self.settings["language"]; self.theme_mode = self.settings["theme"]
                self.gridlines_var.set(bool(self.settings["show_gridlines"]))
                self._save_settings(); self._schedule_next_check(); self.apply_theme(save=False); self._refresh_language(); self._build_menus(); self._render_table()
                window.destroy(); self._resize_to_percent(75); self._resize_internet_window_to_percent(80)
        ttk.Button(buttons, text=tr(self.language, "save_apply"), command=save).pack(side="right" if self.language == "fa" else "left", padx=4)
        ttk.Button(buttons, text=tr(self.language, "settings_reset"), command=reset).pack(side="right" if self.language == "fa" else "left", padx=4)
        ttk.Button(buttons, text=tr(self.language, "cancel"), command=window.destroy).pack(side="right" if self.language == "fa" else "left", padx=4)
        self._center_dialog(window)
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])
        self._set_dialog_direction(window)
        self._activate_dialog(window)

    def _resize_to_percent(self, percent: int) -> None:
        percent = max(50, min(100, int(percent)))
        if percent >= 100 and self._maximize_window(self):
            return
        left, top, right, bottom = self._work_area()
        work_width, work_height = max(1, right-left), max(1, bottom-top)
        width = max(1, round(work_width * percent / 100))
        height = max(1, round(work_height * percent / 100))
        try:
            self.state("normal")
            self.minsize(max(1, round(work_width * .50)), max(1, round(work_height * .50)))
        except tk.TclError:
            pass
        x = left + (work_width-width)//2
        y = top + (work_height-height)//2
        self.geometry(f"{width}x{height}{x:+d}{y:+d}")

    def _resize_internet_window_to_percent(self, percent: int) -> None:
        window = self.internet_window
        if window is None or not window.winfo_exists():
            return
        percent = max(50, min(100, int(percent)))
        if percent >= 100 and self._maximize_window(window):
            return
        left, top, right, bottom = self._work_area()
        work_width, work_height = max(1, right-left), max(1, bottom-top)
        try:
            window.state("normal")
            window.minsize(max(1, round(work_width * .50)), max(1, round(work_height * .50)))
        except tk.TclError:
            pass
        width = max(1, round(work_width * percent / 100))
        height = max(1, round(work_height * percent / 100))
        x = left + (work_width-width)//2
        y = top + (work_height-height)//2
        window.geometry(f"{width}x{height}{x:+d}{y:+d}")

    def _toggle_gridlines(self) -> None:
        self.settings["show_gridlines"] = bool(self.gridlines_var.get())
        self._save_settings()
        self.apply_theme(save=False)
        self._schedule_table_gridlines()
        self._schedule_network_gridlines()

    # ------------------------------------------------------------------
    # One-pixel table cell borders (ported from the TimeServerTester UI)
    # ------------------------------------------------------------------
    def _schedule_table_gridlines(self, *_args) -> None:
        if self.closing or not hasattr(self, "tree") or self.gridline_redraw_after_id is not None:
            return
        try:
            self.gridline_redraw_after_id = self.after_idle(self._redraw_table_gridlines)
        except tk.TclError:
            self.gridline_redraw_after_id = None

    def _table_tree_y_scroll(self, first, last) -> None:
        self.vscroll.set(first, last)
        self._schedule_table_gridlines()

    def _table_tree_x_scroll(self, first, last) -> None:
        self.hscroll.set(first, last)
        self._schedule_table_gridlines()

    def _forward_gridline_mouse(self, event, sequence: str):
        """Forward clicks on one-pixel separators to the underlying Treeview."""
        try:
            x = event.x_root - self.tree.winfo_rootx()
            y = event.y_root - self.tree.winfo_rooty()
            self.tree.event_generate(sequence, x=x, y=y, state=event.state)
        except tk.TclError:
            pass
        return "break"

    def _table_gridline_wheel(self, event):
        try:
            delta = getattr(event, "delta", 0)
            if delta:
                self.tree.yview_scroll(-1 if delta > 0 else 1, "units")
            elif getattr(event, "num", None) == 4:
                self.tree.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                self.tree.yview_scroll(1, "units")
        except tk.TclError:
            pass
        return "break"

    def _redraw_table_gridlines(self) -> None:
        """Paint light-gray one-pixel row/column separators over the visible table."""
        self.gridline_redraw_after_id = None
        try:
            if (self.closing or not self.settings.get("show_gridlines", True)
                    or not self.tree.winfo_exists() or not self.tree.winfo_ismapped()):
                for line in self.table_gridline_widgets:
                    line.place_forget()
                return
            width, height = max(1, self.tree.winfo_width()), max(1, self.tree.winfo_height())
            border = GRIDLINE_COLOR
            header_height = 26
            for y in range(1, min(height, 64)):
                if self.tree.identify_region(max(1, width // 2), y) == "cell":
                    header_height = y
                    break
            header_height = max(18, min(header_height, height - 1))
            vertical_positions = [0, width - 1]
            previous_column = None
            for x in range(width):
                current_column = self.tree.identify_column(x)
                if current_column and previous_column and current_column != previous_column:
                    vertical_positions.append(x)
                if current_column:
                    previous_column = current_column
            horizontal_positions = [header_height]
            previous_item = ""
            for y in range(header_height, height):
                current_item = self.tree.identify_row(y)
                if current_item and current_item != previous_item:
                    horizontal_positions.append(y)
                elif previous_item and not current_item:
                    horizontal_positions.append(y)
                previous_item = current_item
            specs = [(x, 0, 1, height) for x in sorted(set(vertical_positions))]
            specs.extend((0, y, width, 1) for y in sorted(set(horizontal_positions)) if 0 <= y < height)
            while len(self.table_gridline_widgets) < len(specs):
                line = tk.Frame(self.tree, background=border, bd=0, highlightthickness=0, takefocus=0)
                line.bind("<Button-1>", lambda e: self._forward_gridline_mouse(e, "<Button-1>"))
                line.bind("<Button-3>", lambda e: self._forward_gridline_mouse(e, "<Button-3>"))
                line.bind("<MouseWheel>", self._table_gridline_wheel)
                line.bind("<Button-4>", self._table_gridline_wheel)
                line.bind("<Button-5>", self._table_gridline_wheel)
                self.table_gridline_widgets.append(line)
            for index, line in enumerate(self.table_gridline_widgets):
                if index < len(specs):
                    x, y, line_width, line_height = specs[index]
                    line.configure(background=border)
                    line.place(x=x, y=y, width=line_width, height=line_height)
                    line.tk.call("raise", line._w)
                else:
                    line.place_forget()
        except (tk.TclError, AttributeError) as exc:
            log_error("table_gridline_redraw", str(exc))
            for line in self.table_gridline_widgets:
                try: line.place_forget()
                except tk.TclError: pass

    def _schedule_network_gridlines(self, *_args) -> None:
        if self.closing or self.internet_tree is None or self.internet_gridline_redraw_after_id is not None:
            return
        try:
            self.internet_gridline_redraw_after_id = self.after_idle(self._redraw_network_gridlines)
        except tk.TclError:
            self.internet_gridline_redraw_after_id = None

    def _internet_tree_y_scroll(self, first, last) -> None:
        if self.internet_y_scroll is not None:
            self.internet_y_scroll.set(first, last)
        self._schedule_network_gridlines()

    def _internet_tree_x_scroll(self, first, last) -> None:
        if self.internet_x_scroll is not None:
            self.internet_x_scroll.set(first, last)
        self._schedule_network_gridlines()

    def _forward_network_gridline_mouse(self, event, sequence: str):
        try:
            tree = self.internet_tree
            if tree is not None:
                x = event.x_root - tree.winfo_rootx()
                y = event.y_root - tree.winfo_rooty()
                tree.event_generate(sequence, x=x, y=y, state=event.state)
        except tk.TclError:
            pass
        return "break"

    def _network_gridline_wheel(self, event):
        try:
            tree = self.internet_tree
            if tree is not None:
                delta = getattr(event, "delta", 0)
                if delta:
                    tree.yview_scroll(-1 if delta > 0 else 1, "units")
                elif getattr(event, "num", None) == 4:
                    tree.yview_scroll(-1, "units")
                elif getattr(event, "num", None) == 5:
                    tree.yview_scroll(1, "units")
        except tk.TclError:
            pass
        return "break"

    def _redraw_network_gridlines(self) -> None:
        self.internet_gridline_redraw_after_id = None
        tree = self.internet_tree
        if tree is None:
            return
        try:
            if (not self.settings.get("show_gridlines", True) or not tree.winfo_exists()
                    or not tree.winfo_ismapped()):
                for line in self.internet_gridline_widgets:
                    line.place_forget()
                return
            width, height = max(1, tree.winfo_width()), max(1, tree.winfo_height())
            header_height = 26
            for y in range(1, min(height, 64)):
                if tree.identify_region(max(1, width // 2), y) == "cell":
                    header_height = y
                    break
            header_height = max(18, min(header_height, height - 1))
            vertical_positions = [0, width - 1]
            previous_column = None
            for x in range(width):
                current_column = tree.identify_column(x)
                if current_column and previous_column and current_column != previous_column:
                    vertical_positions.append(x)
                if current_column:
                    previous_column = current_column
            horizontal_positions = [header_height]
            previous_item = ""
            for y in range(header_height, height):
                current_item = tree.identify_row(y)
                if current_item and current_item != previous_item:
                    horizontal_positions.append(y)
                elif previous_item and not current_item:
                    horizontal_positions.append(y)
                previous_item = current_item
            specs = [(x, 0, 1, height) for x in sorted(set(vertical_positions))]
            specs.extend((0, y, width, 1) for y in sorted(set(horizontal_positions)) if 0 <= y < height)
            while len(self.internet_gridline_widgets) < len(specs):
                line = tk.Frame(tree, background=GRIDLINE_COLOR, bd=0, highlightthickness=0, takefocus=0)
                line.bind("<Button-1>", lambda e: self._forward_network_gridline_mouse(e, "<Button-1>"))
                line.bind("<Button-3>", lambda e: self._forward_network_gridline_mouse(e, "<Button-3>"))
                line.bind("<MouseWheel>", self._network_gridline_wheel)
                line.bind("<Button-4>", self._network_gridline_wheel)
                line.bind("<Button-5>", self._network_gridline_wheel)
                self.internet_gridline_widgets.append(line)
            for index, line in enumerate(self.internet_gridline_widgets):
                if index < len(specs):
                    x, y, line_width, line_height = specs[index]
                    line.configure(background=GRIDLINE_COLOR)
                    line.place(x=x, y=y, width=line_width, height=line_height)
                    line.tk.call("raise", line._w)
                else:
                    line.place_forget()
        except (tk.TclError, AttributeError) as exc:
            log_error("network_gridline_redraw", str(exc))
            for line in self.internet_gridline_widgets:
                try: line.place_forget()
                except tk.TclError: pass

    # ------------------------------------------------------------------
    # Contextual dialogs and notifications
    # ------------------------------------------------------------------
    def _directional_checkbutton(self, parent, text: str, variable: tk.Variable):
        """Create a checkbox whose indicator is on the reading-direction edge."""
        if self.language != "fa":
            return ttk.Checkbutton(parent, text=text, variable=variable)

        container = ttk.Frame(parent)
        check = ttk.Checkbutton(container, variable=variable)
        check.pack(side="right", padx=(6, 0))
        label = ttk.Label(container, text=text, anchor="e", justify="right", cursor="hand2")
        label.pack(side="right", fill="x", expand=True)
        label.bind("<Button-1>", lambda _event, var=variable: var.set(not bool(var.get())))
        # Retain child references for GUI smoke tests and future localization.
        container._gsm_checkbox = check
        container._gsm_label = label
        return container

    def _set_dialog_direction(self, window: tk.Toplevel) -> None:
        """Apply the selected reading direction to every textual child widget."""
        anchor = "e" if self.language == "fa" else "w"
        justify = "right" if self.language == "fa" else "left"

        def visit(widget):
            try:
                exception = getattr(widget, "_gsm_direction_exception", None)
                local_anchor = "w" if exception == "ltr" else anchor
                local_justify = "left" if exception == "ltr" else justify
                if isinstance(widget, (ttk.Label, tk.Label, tk.Message)):
                    widget.configure(anchor=local_anchor, justify=local_justify)
                elif isinstance(widget, (ttk.Entry, tk.Entry, ttk.Combobox, ttk.Spinbox, tk.Spinbox)):
                    widget.configure(justify=local_justify)
                elif isinstance(widget, tk.Text):
                    widget.tag_configure("__gsm_direction", justify=local_justify)
                    widget.tag_add("__gsm_direction", "1.0", "end-1c")
                elif isinstance(widget, ttk.LabelFrame):
                    widget.configure(labelanchor="ne" if self.language == "fa" else "nw")
                elif isinstance(widget, tk.Menubutton):
                    widget.configure(anchor=local_anchor, justify=local_justify)
                elif isinstance(widget, tk.Menu):
                    widget.configure(justify=local_justify)
            except (tk.TclError, TypeError):
                pass
            try:
                for child in widget.winfo_children():
                    visit(child)
            except tk.TclError:
                pass
        visit(window)

    def _activate_dialog(self, window: tk.Toplevel, focus_widget=None) -> None:
        """Show and focus a window; modal child dialogs receive a grab, dashboard does not."""
        try:
            if self.window_hidden:
                self.deiconify()
                self.state("normal")
                self.window_hidden = False
            self._set_dialog_icon(window)
            self._set_dialog_direction(window)
            is_internet_dashboard = window is self.internet_window
            if not is_internet_dashboard:
                try:
                    window.transient(self)
                except tk.TclError:
                    pass
            window.deiconify()
            if not is_internet_dashboard:
                self._center_dialog(window)
            window.lift()
            try:
                window.attributes("-topmost", True)
                window.after(240, lambda target=window: target.attributes("-topmost", False) if target.winfo_exists() else None)
            except tk.TclError:
                pass
            if not is_internet_dashboard:
                try:
                    window.grab_set()
                except tk.TclError:
                    pass
            window.focus_force()
            if focus_widget is not None:
                try:
                    focus_widget.focus_set()
                except tk.TclError:
                    pass
        except tk.TclError:
            pass

    def _center_dialog(self, window: tk.Toplevel) -> None:
        """Center a child window in the active monitor work area (taskbar excluded)."""
        self._set_dialog_direction(window)
        window.update_idletasks()
        left, top, right, bottom = self._work_area()
        area_width, area_height = max(1, right-left), max(1, bottom-top)
        req_w, req_h = window.winfo_reqwidth() + 16, window.winfo_reqheight() + 12
        width = min(max(req_w, min(360, area_width)), area_width)
        height = min(max(req_h, min(160, area_height)), area_height)
        x = left + max(0, (area_width-width)//2)
        y = top + max(0, (area_height-height)//2)
        window.geometry(f"{width}x{height}{x:+d}{y:+d}")
        try:
            window.deiconify()
            window.lift()
            window.grab_set()
            window.focus_force()
            window.attributes("-topmost", True)
            window.after(240, lambda target=window: target.attributes("-topmost", False) if target.winfo_exists() else None)
        except tk.TclError:
            pass

    def _message(self, kind: str, text: str, *, on_close=None) -> None:
        window = tk.Toplevel(self)
        window.title(tr(self.language, kind if kind in ("error", "warning", "info") else "info"))
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=18)
        frame.pack(fill="both", expand=True)
        icon = "✖" if kind == "error" else "⚠" if kind == "warning" else "ⓘ"
        color_key = "red" if kind == "error" else "amber" if kind == "warning" else "fg"
        ttk.Label(frame, text=icon, foreground=self.colors.get(color_key, "#345"),
                  font=("Segoe UI Symbol", 24, "bold")).pack(pady=(0, 8))
        ttk.Label(frame, text=text, wraplength=540,
                  justify="right" if self.language == "fa" else "left",
                  anchor="e" if self.language == "fa" else "w").pack(fill="x", pady=(0, 12))
        closed = {"done": False}
        def finish():
            if closed["done"]:
                return
            closed["done"] = True
            try:
                window.grab_release()
                window.destroy()
            except tk.TclError:
                pass
            if callable(on_close):
                try:
                    on_close()
                except Exception as exc:
                    log_error("message_close_callback", str(exc))
        button = ttk.Button(frame, text=tr(self.language, "ok"), command=finish)
        button.pack()
        window.protocol("WM_DELETE_WINDOW", finish)
        window.bind("<Escape>", lambda _e: (finish(), "break")[1])
        window.bind("<Return>", lambda _e: (finish(), "break")[1])
        self._activate_dialog(window, focus_widget=button)

    def _ask_yes_no(self, text: str) -> bool:
        window = tk.Toplevel(self)
        window.title(tr(self.language, "warning"))
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="?", font=("Segoe UI", 24, "bold"),
                  foreground=self.colors.get("amber", "#c58a38")).pack(pady=(0, 6))
        ttk.Label(frame, text=text, wraplength=470,
                  justify="right" if self.language == "fa" else "left",
                  anchor="e" if self.language == "fa" else "w").pack(fill="x", pady=(0, 12))
        answer = {"yes": False}
        buttons = ttk.Frame(frame)
        buttons.pack()
        side = "right" if self.language == "fa" else "left"
        yes_text = "بله" if self.language == "fa" else "Yes"
        no_text = "خیر" if self.language == "fa" else "No"
        yes_button = ttk.Button(buttons, text=yes_text, command=lambda: (answer.__setitem__("yes", True), window.destroy()))
        yes_button.pack(side=side, padx=4)
        ttk.Button(buttons, text=no_text, command=window.destroy).pack(side=side, padx=4)
        self._center_dialog(window)
        window.protocol("WM_DELETE_WINDOW", window.destroy)
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])
        self._activate_dialog(window, focus_widget=yes_button)
        self.wait_window(window)
        return answer["yes"]

    # ------------------------------------------------------------------
    # Export engine
    # ------------------------------------------------------------------
    def _export_snapshot(self) -> tuple[list[str], list[str], list[dict]]:
        """Snapshot the visible twelve-column table without the removed GitHub-link column."""
        keys = ["no", "selected", "owner", "repository", "filename", "raw_url",
                "format", "updated_at", "age", "line_count", "file_size", "description"]
        headers = [
            self.column_titles.get("no", "#"),
            self.column_titles.get("selected", "Select"),
            self.column_titles.get("owner", "Owner"),
            self.column_titles.get("repository", "Repository"),
            self.column_titles.get("filename", "File name"),
            self.column_titles.get("raw", "RAW"),
            self.column_titles.get("format", "Format"),
            self.column_titles.get("updated", "Last updated"),
            self.column_titles.get("age", "Time since update"),
            self.column_titles.get("lines", "Line count"),
            self.column_titles.get("file_size", "File size"),
            self.column_titles.get("description", "Description"),
        ]
        rows = []
        for number, record in enumerate(self._filtered_records(), start=1):
            format_code = record.get("format") or ""
            format_key = "format_base64" if format_code == "base64" else "format_normal" if format_code == "normal" else None
            rows.append({
                "no": number,
                "selected": bool(record.get("selected")),
                "raw_url": record.get("raw_url", ""),
                "owner": record.get("owner", ""),
                "repository": record.get("repository", ""),
                "filename": record.get("filename", ""),
                "format": tr(self.language, format_key) if format_key else "—",
                "format_code": format_code or None,
                "updated_at": format_timestamp(record.get("updated_at"), self.language),
                "updated_at_utc": record.get("updated_at"),
                "age": format_relative_age(record.get("updated_at"), self.language),
                "line_count": record.get("line_count"),
                "file_size": format_file_size(record.get("file_size_bytes"), self.language),
                "file_size_bytes": record.get("file_size_bytes"),
                "description": self._record_description(record),
                "last_checked": record.get("last_checked"),
                "last_error": record.get("last_error"),
            })
            if record.get("id") in vars(self).get("pending_rows", ()):
                rows[-1].update(updated_at="", updated_at_utc=None, age="", line_count=None,
                                file_size="", file_size_bytes=None, description="", last_checked=None, last_error=None)
        return keys, headers, rows

    @staticmethod
    def _export_values(row: dict) -> list[Any]:
        return [row.get("no", ""), "☑" if row.get("selected") else "☐",
                row.get("owner", ""), row.get("repository", ""), row.get("filename", ""),
                row.get("raw_url", ""), row.get("format", "—"), row.get("updated_at", "—"),
                row.get("age", "—"), row.get("line_count"), row.get("file_size", "—"),
                row.get("description", "")]

    def _choose_export_path(self, ext: str) -> str:
        return filedialog.asksaveasfilename(parent=self, defaultextension="." + ext,
            filetypes=[(f"{ext.upper()} files", f"*.{ext}"), (tr(self.language, "all_files"), "*.*")],
            initialfile=f"GitHubSubscriptionMonitor_Results.{ext}")

    def _ask_export_input(self, title: str, prompt: str, *, initial: str = "", integer: bool = False,
                          minimum: int | None = None, maximum: int | None = None):
        """Localized, focused input dialog used instead of the platform-default simpledialog."""
        window = tk.Toplevel(self)
        window.title(title)
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        anchor = "e" if self.language == "fa" else "w"
        justify = "right" if self.language == "fa" else "left"
        ttk.Label(frame, text=prompt, wraplength=430, justify=justify, anchor=anchor).pack(fill="x", pady=(0, 9))
        value = tk.StringVar(value=str(initial))
        entry = ttk.Entry(frame, textvariable=value, width=34, justify=justify)
        entry.pack(fill="x", pady=(0, 5))
        error_label = ttk.Label(frame, text="", foreground=self.colors.get("red", "#a32626"), anchor=anchor, justify=justify)
        error_label.pack(fill="x")
        outcome = {"value": None}
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        side = "right" if self.language == "fa" else "left"

        def accept():
            raw = value.get().strip()
            if integer:
                try:
                    parsed = int(raw)
                    if minimum is not None and parsed < minimum:
                        raise ValueError
                    if maximum is not None and parsed > maximum:
                        raise ValueError
                except ValueError:
                    range_text = f"{minimum}–{maximum}" if minimum is not None and maximum is not None else "integer"
                    error_label.configure(text=(f"عدد باید بین {range_text} باشد." if self.language == "fa" else f"Enter a value between {range_text}."))
                    entry.focus_set()
                    return
                outcome["value"] = parsed
            else:
                outcome["value"] = raw
            try:
                window.grab_release()
            except tk.TclError:
                pass
            window.destroy()

        ttk.Button(buttons, text=tr(self.language, "ok"), command=accept).pack(side=side, padx=4)
        ttk.Button(buttons, text=tr(self.language, "cancel"), command=window.destroy).pack(side=side, padx=4)
        window.bind("<Return>", lambda _e: (accept(), "break")[1])
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])
        window.protocol("WM_DELETE_WINDOW", window.destroy)
        self._activate_dialog(window, focus_widget=entry)
        self.wait_window(window)
        return outcome["value"]

    def export_results(self, fmt: str) -> None:
        if not self.records:
            self._message("info", tr(self.language, "export_empty")); return
        delimiter = "\t"
        if fmt == "txt":
            value = simpledialog.askstring(tr(self.language, "export_txt"), tr(self.language, "txt_delimiter"), initialvalue="\\t" if self.language == "en" else "Tab", parent=self)
            if value is None: return
            if value.lower() in ("tab", "\\t") or value == "\t": delimiter = "\t"
            else: delimiter = value
            if len(delimiter) != 1:
                self._message("warning", tr(self.language, "bad_delimiter")); return
        scale = 2
        if fmt in ("png", "jpg"):
            value = self._ask_export_input(tr(self.language, f"export_{fmt}"), tr(self.language, "image_scale"),
                                           initial="2", integer=True, minimum=1, maximum=3)
            if value is None: return
            scale = value
        path = self._choose_export_path(fmt)
        if not path: return
        try:
            if fmt in ("png", "jpg"): self._write_image(path, fmt, scale)
            elif fmt == "txt": self._write_delimited(path, delimiter)
            elif fmt == "csv": self._write_delimited(path, ",")
            elif fmt == "json": self._write_json(path)
            elif fmt == "jsonl": self._write_jsonl(path)
            elif fmt == "xml": self._write_xml(path)
            elif fmt == "yaml": self._write_yaml(path)
            elif fmt == "toml": self._write_toml(path)
            elif fmt == "html": self._write_html(path)
            elif fmt == "pdf": self._write_pdf(path)
            elif fmt == "docx": self._write_docx(path)
            elif fmt == "xlsx": self._write_xlsx(path)
            self._message("info", tr(self.language, "export_success", path=path))
        except Exception as exc:
            log_error("export_" + fmt, traceback.format_exc())
            self._message("error", tr(self.language, "export_failed", detail=str(exc)))

    def _write_delimited(self, path: str, delimiter: str) -> None:
        keys, headers, rows = self._export_snapshot()
        with open(path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
            writer.writerow(headers)
            for row in rows:
                writer.writerow([("☑" if row.get(k) else "☐") if k == "selected" else row.get(k, "") for k in keys])

    def _write_json(self, path: str) -> None:
        _keys, headers, rows = self._export_snapshot()
        payload = {"application": APP_NAME, "version": APP_VERSION, "language": self.language,
                   "direction": "rtl" if self.language == "fa" else "ltr", "columns": headers, "results": rows}
        atomic_write_json(Path(path), payload)

    def _write_jsonl(self, path: str) -> None:
        _keys, headers, rows = self._export_snapshot()
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(json.dumps({"type": "metadata", "application": APP_NAME, "version": APP_VERSION,
                                     "language": self.language, "direction": "rtl" if self.language == "fa" else "ltr", "columns": headers}, ensure_ascii=False) + "\n")
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _write_xml(self, path: str) -> None:
        _keys, _headers, rows = self._export_snapshot()
        root = ET.Element("subscriptionResults", {"application": APP_NAME, "version": APP_VERSION,
                                                   "language": self.language, "direction": "rtl" if self.language == "fa" else "ltr"})
        for row in rows:
            item = ET.SubElement(root, "subscription")
            for key, value in row.items():
                child = ET.SubElement(item, key)
                child.text = "" if value is None else ("true" if value is True else "false" if value is False else str(value))
        tree = ET.ElementTree(root)
        ET.indent(tree, space="  ")
        tree.write(path, encoding="utf-8", xml_declaration=True)

    def _write_yaml(self, path: str) -> None:
        import yaml
        _keys, headers, rows = self._export_snapshot()
        payload = {"application": APP_NAME, "version": APP_VERSION, "language": self.language,
                   "direction": "rtl" if self.language == "fa" else "ltr", "columns": headers, "results": rows}
        with open(path, "w", encoding="utf-8", newline="") as handle:
            yaml.safe_dump(payload, handle, allow_unicode=True, sort_keys=False, width=120)

    def _write_toml(self, path: str) -> None:
        _keys, headers, rows = self._export_snapshot()
        payload = {"application": APP_NAME, "version": APP_VERSION, "language": self.language,
                   "direction": "rtl" if self.language == "fa" else "ltr", "columns": headers,
                   "results": [{k: v for k, v in row.items() if v is not None} for row in rows]}
        try:
            import tomli_w
            content = tomli_w.dumps(payload)
        except ImportError:
            # Minimal TOML 1.0 serializer for this known flat metadata + array-of-tables schema.
            # This keeps TOML export available even when the optional writer package is absent.
            def value_to_toml(value):
                if isinstance(value, bool):
                    return "true" if value else "false"
                if isinstance(value, (int, float)):
                    return str(value)
                if isinstance(value, str):
                    return json.dumps(value, ensure_ascii=False)
                if isinstance(value, list):
                    return "[" + ", ".join(value_to_toml(item) for item in value) + "]"
                raise TypeError(f"Unsupported TOML value: {type(value).__name__}")
            lines = []
            for key, value in payload.items():
                if key != "results" and value is not None:
                    lines.append(f"{key} = {value_to_toml(value)}")
            for record in payload["results"]:
                lines.append("")
                lines.append("[[results]]")
                for key, value in record.items():
                    if value is not None:
                        lines.append(f"{key} = {value_to_toml(value)}")
            content = "\n".join(lines) + "\n"
        Path(path).write_text(content, encoding="utf-8")

    def _write_html(self, path: str) -> None:
        _keys, headers, rows = self._export_snapshot()
        direction = "rtl" if self.language == "fa" else "ltr"
        align = "right" if self.language == "fa" else "left"
        parts = ["<!doctype html>", f'<html lang="{self.language}" dir="{direction}">',
                 '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
                 f"<title>{html.escape(APP_NAME)} — Results</title>",
                 "<style>body{font-family:Segoe UI,Arial,sans-serif;margin:28px;background:#f5f7f9;color:#20252b}h1{font-size:20px}table{border-collapse:collapse;width:100%;background:#fff}th,td{border:1px solid #d5dbe1;padding:8px;text-align:" + align + ";vertical-align:top}th{background:#e9edf2}td.url{direction:ltr;word-break:break-all}tr:nth-child(even){background:#f5f7f9}</style></head>",
                 f"<body><h1>{html.escape(APP_NAME)}</h1><p>Version {APP_VERSION}</p><table><thead><tr>"]
        parts.extend(f"<th>{html.escape(str(header))}</th>" for header in headers)
        parts.append("</tr></thead><tbody>")
        for row in rows:
            parts.append("<tr>")
            for index, value in enumerate(self._export_values(row)):
                cls = ' class="url"' if index in (2, 3) else ""
                parts.append(f"<td{cls}>{html.escape('' if value is None else str(value))}</td>")
            parts.append("</tr>")
        parts.append("</tbody></table></body></html>")
        Path(path).write_text("\n".join(parts), encoding="utf-8")

    def _visual_text(self, value: Any) -> str:
        text = "" if value is None else str(value)
        if self.language != "fa": return text
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            return get_display(arabic_reshaper.reshape(text))
        except Exception:
            return text

    def _font(self, size: int, bold: bool = False):
        candidates = []
        if os.name == "nt":
            candidates = [r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
                          r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf"]
        candidates += ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "Arial.ttf"]
        for candidate in candidates:
            try: return ImageFont.truetype(candidate, size=size)
            except Exception: pass
        return ImageFont.load_default()

    def _write_image(self, path: str, fmt: str, scale: int) -> None:
        _keys, headers, rows = self._export_snapshot()
        if self.language == "fa":
            headers = list(reversed(headers))
        font = self._font(14 * scale)
        header_font = self._font(15 * scale, bold=True)
        padding = 10 * scale
        col_widths = [48, 62, 118, 158, 150, 58, 80, 178, 148, 85, 105, 245]
        if self.language == "fa":
            col_widths.reverse()
        col_widths = [x * scale for x in col_widths]
        def display_value(value):
            return self._visual_text(value)
        def wrap(text, max_width, use_font):
            words = str(text).split()
            lines = []; line = ""
            for word in words:
                # URLs often contain no spaces; split oversized tokens so they
                # remain inside their table cells in the image export.
                tokens = [word]
                if ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), word, font=use_font)[2] > max_width:
                    tokens = []
                    chunk = ""
                    for char in word:
                        if chunk and ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), chunk + char, font=use_font)[2] > max_width:
                            tokens.append(chunk); chunk = char
                        else:
                            chunk += char
                    if chunk: tokens.append(chunk)
                for token in tokens:
                    test = token if not line else line + " " + token
                    if ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), test, font=use_font)[2] <= max_width:
                        line = test
                    else:
                        if line: lines.append(line)
                        line = token
            if line: lines.append(line)
            return lines or [""]
        header_lines = [wrap(display_value(h), col_widths[i] - 2*padding, header_font) for i, h in enumerate(headers)]
        row_lines = []
        for row in rows:
            vals = self._export_values(row)
            if self.language == "fa": vals.reverse()
            row_lines.append([wrap(display_value(v), col_widths[i] - 2*padding, font) for i, v in enumerate(vals)])
        probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        def text_height(lines, use_font):
            box = probe.textbbox((0, 0), "Ayگ", font=use_font)
            return max(1, box[3] - box[1]) * max(1, len(lines)) + padding
        header_h = max(text_height(lines, header_font) for lines in header_lines) + padding
        row_heights = [max(text_height(lines, font) for lines in record) + padding for record in row_lines]
        width = sum(col_widths) + 2
        height = header_h + sum(row_heights) + 2
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        dark = self.applied_theme == "dark"
        bg_head = "#303b48" if dark else "#e9edf2"
        fg = "#e7edf3" if dark else "#20252b"
        line_color = "#596574" if dark else "#d4d8dd"
        draw.rectangle((0, 0, width, header_h), fill=bg_head)
        x = 1
        for i, lines in enumerate(header_lines):
            y = padding // 2
            for line in lines:
                draw.text((x + padding, y), line, font=header_font, fill=fg)
                y += text_height([line], header_font) - padding
            draw.rectangle((x, 0, x + col_widths[i], header_h), outline=line_color, width=max(1, scale))
            x += col_widths[i]
        y = header_h
        for ridx, record_lines in enumerate(row_lines):
            rh = row_heights[ridx]
            fill = ("#293440" if dark else "#f1f3f5") if ridx % 2 else ("#222b35" if dark else "#ffffff")
            draw.rectangle((0, y, width, y + rh), fill=fill)
            x = 1
            for i, lines in enumerate(record_lines):
                yy = y + padding // 2
                for line in lines:
                    draw.text((x + padding, yy), line, font=font, fill=fg)
                    yy += text_height([line], font) - padding
                draw.rectangle((x, y, x + col_widths[i], y + rh), outline=line_color, width=max(1, scale))
                x += col_widths[i]
            y += rh
        if fmt == "jpg":
            image.save(path, format="JPEG", quality=94, optimize=True)
        else:
            image.save(path, format="PNG", optimize=True)

    def _write_pdf(self, path: str) -> None:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_RIGHT, TA_LEFT, TA_CENTER
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        _keys, headers, rows = self._export_snapshot()
        if self.language == "fa":
            headers = list(reversed(headers))
        font_name = "Helvetica"
        font_bold = "Helvetica-Bold"
        font_candidates = []
        if os.name == "nt":
            font_candidates = [(r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
                               (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf")]
        else:
            font_candidates = [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
        for regular, bold in font_candidates:
            if Path(regular).exists():
                pdfmetrics.registerFont(TTFont("AppFont", regular)); font_name = "AppFont"
                if Path(bold).exists():
                    pdfmetrics.registerFont(TTFont("AppFontBold", bold)); font_bold = "AppFontBold"
                break
        rtl = self.language == "fa"
        align = TA_RIGHT if rtl else TA_LEFT
        style = ParagraphStyle("cell", fontName=font_name, fontSize=7.2, leading=9.0, alignment=align, wordWrap="CJK")
        head_style = ParagraphStyle("head", parent=style, fontName=font_bold, textColor=colors.white, alignment=TA_CENTER)
        title_style = ParagraphStyle("title", fontName=font_bold, fontSize=14, leading=18, alignment=align)
        table_data = [[Paragraph(html.escape(self._visual_text(h)), head_style) for h in headers]]
        for row in rows:
            vals = self._export_values(row)
            if self.language == "fa": vals.reverse()
            cells = []
            for idx, value in enumerate(vals):
                shown = self._visual_text(value)
                cells.append(Paragraph(html.escape("" if shown is None else str(shown)), style))
            table_data.append(cells)
        doc = SimpleDocTemplate(path, pagesize=landscape(A4), rightMargin=22, leftMargin=22, topMargin=24, bottomMargin=24)
        widths = [20, 24, 48, 58, 50, 34, 36, 76, 62, 34, 42, 88]
        if rtl: widths.reverse()
        table = Table(table_data, colWidths=widths, repeatRows=1, hAlign="RIGHT" if rtl else "LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#344456")),
            ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#c6ccd3")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story = [Paragraph(self._visual_text(APP_NAME), title_style), Spacer(1, 8), table]
        doc.build(story)

    def _write_docx(self, path: str) -> None:
        from docx import Document
        from docx.shared import Inches, Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        _keys, headers, rows = self._export_snapshot()
        doc = Document()
        section = doc.sections[0]
        section.orientation = 1
        section.page_width, section.page_height = section.page_height, section.page_width
        section.left_margin = Inches(.45); section.right_margin = Inches(.45)
        title = doc.add_heading(APP_NAME, level=1)
        self._set_paragraph_rtl(title, self.language == "fa")
        p = doc.add_paragraph(f"Version {APP_VERSION}  |  {dt.datetime.now().astimezone().isoformat(timespec='seconds')}")
        self._set_paragraph_rtl(p, self.language == "fa")
        table = doc.add_table(rows=1, cols=len(headers)); table.style = "Table Grid"; table.alignment = WD_TABLE_ALIGNMENT.CENTER
        if self.language == "fa":
            pr = table._tbl.tblPr
            bidi = OxmlElement("w:bidiVisual"); pr.append(bidi)
        display_headers = list(reversed(headers)) if self.language == "fa" else headers
        for i, header in enumerate(display_headers):
            cell = table.rows[0].cells[i]; cell.text = str(header)
            self._set_cell_rtl(cell, self.language == "fa")
            self._shade_cell(cell, "344456")
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.bold = True; run.font.color.rgb = RGBColor(255, 255, 255); run.font.size = Pt(8)
        for row in rows:
            values = self._export_values(row)
            if self.language == "fa":
                values.reverse()
            cells = table.add_row().cells
            for i, value in enumerate(values):
                cells[i].text = "" if value is None else str(value)
                cells[i].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                self._set_cell_rtl(cells[i], self.language == "fa")
                for paragraph in cells[i].paragraphs:
                    for run in paragraph.runs: run.font.size = Pt(7)
        doc.save(path)

    def _set_paragraph_rtl(self, paragraph, rtl: bool) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        if rtl:
            pPr = paragraph._p.get_or_add_pPr(); bidi = pPr.find(qn("w:bidi"))
            if bidi is None: bidi = OxmlElement("w:bidi"); pPr.append(bidi)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        else:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT

    def _set_cell_rtl(self, cell, rtl: bool) -> None:
        for paragraph in cell.paragraphs: self._set_paragraph_rtl(paragraph, rtl)

    def _shade_cell(self, cell, fill: str) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        shd = OxmlElement("w:shd"); shd.set(qn("w:fill"), fill); cell._tc.get_or_add_tcPr().append(shd)

    def _write_xlsx(self, path: str) -> None:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
        from openpyxl.utils import get_column_letter
        _keys, headers, rows = self._export_snapshot()
        wb = Workbook(); ws = wb.active; ws.title = "Subscriptions"
        ws.sheet_view.rightToLeft = self.language == "fa"
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(name="Segoe UI", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="344456")
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for row in rows:
            ws.append(self._export_values(row))
        widths = [7, 9, 24, 28, 30, 14, 14, 23, 21, 12, 15, 46]
        for idx, width in enumerate(widths, start=1): ws.column_dimensions[get_column_letter(idx)].width = width
        thin = Side(style="thin", color="D4D8DD")
        for row in ws.iter_rows():
            for cell in row:
                cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
                if cell.row > 1:
                    cell.alignment = Alignment(horizontal="right" if self.language == "fa" else "left", vertical="top", wrap_text=True)
        ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
        wb.save(path)

    # ------------------------------------------------------------------
    # Help, updates and system tray
    # ------------------------------------------------------------------
    def _update_check_interval_ms(self) -> int:
        try:
            minutes = max(1, min(10080, int(self.settings.get("update_interval_minutes", 360))))
        except (TypeError, ValueError):
            minutes = 360
        return minutes * 60 * 1000

    def _schedule_update_check(self, delay_ms: int | None = None) -> None:
        """Schedule update checks only while the interactive application is running."""
        if self.update_after_id is not None:
            try:
                self.after_cancel(self.update_after_id)
            except tk.TclError:
                pass
            self.update_after_id = None
        if self.closing or not self.settings.get("auto_update", False):
            return
        if delay_ms is None:
            delay_ms = self._update_check_interval_ms()
        try:
            self.update_after_id = self.after(max(1000, int(delay_ms)), self._periodic_update_check)
        except tk.TclError:
            self.update_after_id = None

    def _periodic_update_check(self) -> None:
        self.update_after_id = None
        if self.closing or not self.settings.get("auto_update", False):
            return
        self.check_for_updates(silent=True)
        self._schedule_update_check(self._update_check_interval_ms())

    def _show_update_install_error_notice(self) -> None:
        """Display a rollback notice left by the external Windows installer helper."""
        if self.closing:
            return
        root = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
        error_path = root / "GitHubSubscriptionMonitor" / "Updates" / "install_update_error.txt"
        if not error_path.is_file():
            return
        try:
            detail = error_path.read_text(encoding="utf-8-sig", errors="replace")[:6000].strip()
            error_path.unlink(missing_ok=True)
        except OSError as exc:
            log_error("update_install_error_read", str(exc))
            return
        if detail:
            log_error("update_install_rollback", detail)
            message = ("نصب نسخهٔ جدید موفق نبود و نسخهٔ قبلی بازیابی شد. جزئیات:\n" + detail
                       if self.language == "fa" else
                       "The update could not be installed; the previous version was restored. Details:\n" + detail)
            self.after(500, lambda: self._message("warning", message) if not self.closing else None)

    @staticmethod
    def _version_tuple(value: str) -> tuple[int, ...]:
        parts = [int(part) for part in re.findall(r"\d+", str(value))[:4]]
        return tuple((parts + [0, 0, 0, 0])[:4])

    @staticmethod
    def _safe_release_url(url: str) -> str:
        parsed = urlsplit(str(url or ""))
        if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or not parsed.path.startswith(
            f"/{APP_REPOSITORY}/releases/"
        ):
            raise ValueError("Unexpected GitHub release URL")
        return url

    @staticmethod
    def _safe_asset_url(asset: dict[str, Any]) -> str:
        url = str(asset.get("browser_download_url", ""))
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or not parsed.path.startswith(
            f"/{APP_REPOSITORY}/releases/download/"
        ):
            raise ValueError("Unexpected GitHub release asset URL")
        return url

    @staticmethod
    def _find_release_assets(release: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        version = str(release.get("_normalized_version") or str(release.get("tag_name", "")).lstrip("vV"))
        expected = f"GitHubSubscriptionMonitor_{version}.exe"
        assets = release.get("assets") or []
        executable = next((item for item in assets if str(item.get("name", "")).casefold() == expected.casefold()), None)
        checksum = None
        if executable:
            checksum_name = str(executable.get("name", "")) + ".sha256.txt"
            checksum = next((item for item in assets if str(item.get("name", "")).casefold() == checksum_name.casefold()), None)
        return executable, checksum

    @staticmethod
    def _parse_release_checksum(text: str, expected_filename: str) -> str:
        match = re.search(r"(?im)^\s*([0-9a-f]{64})(?:\s+\*?([^\r\n]+))?\s*$", str(text or ""))
        if not match:
            raise ValueError("The SHA-256 checksum file is invalid")
        reported = (match.group(2) or "").strip()
        if reported and Path(reported).name.casefold() != expected_filename.casefold():
            raise ValueError("The checksum file names a different executable")
        return match.group(1).lower()

    def check_for_updates(self, *, silent: bool = False) -> None:
        if self.update_pending or self.update_download_in_progress or self.closing:
            if not silent:
                self._set_status(tr(self.language, "update_checking"))
            return
        self.update_pending = True
        self._set_status(tr(self.language, "update_checking"))
        if self.update_status_label is not None:
            try:
                self.update_status_label.configure(text=tr(self.language, "update_checking"))
            except tk.TclError:
                self.update_status_label = None

        def worker():
            try:
                url = f"https://api.github.com/repos/{APP_REPOSITORY}/releases/latest"
                request = Request(url, headers={
                    "User-Agent": APP_USER_AGENT,
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                })
                with urlopen(request, timeout=20) as response:
                    release = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
                if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
                    raise ValueError("GitHub did not return a stable published Release")
                tag = str(release.get("tag_name", "")).strip().lstrip("vV")
                if not re.fullmatch(r"\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9.-]+)?", tag):
                    raise ValueError("GitHub Release version tag is invalid")
                release_url = str(release.get("html_url") or APP_RELEASES_URL)
                try:
                    release_url = self._safe_release_url(release_url)
                except ValueError:
                    release_url = APP_RELEASES_URL
                release["_normalized_version"] = tag
                release["_safe_html_url"] = release_url
                asset, checksum_asset = self._find_release_assets(release)
                post_event(self, ("update_result", None, {
                    "latest": tag, "error": None, "silent": silent,
                    "release": release, "asset": asset, "checksum_asset": checksum_asset,
                }))
            except HTTPError as exc:
                post_event(self, ("update_result", None, {
                    "latest": None, "error": "not_found" if exc.code == 404 else f"HTTP {exc.code}", "silent": silent,
                }))
            except Exception as exc:
                post_event(self, ("update_result", None, {"latest": None, "error": str(exc), "silent": silent}))

        threading.Thread(target=worker, name="UpdateCheck", daemon=True).start()
        self._process_queue()

    def _present_update(self, latest: str, *, release: dict[str, Any] | None = None,
                        asset: dict[str, Any] | None = None, checksum_asset: dict[str, Any] | None = None,
                        silent: bool = False) -> None:
        try:
            newer = bool(latest) and self._version_tuple(latest) > self._version_tuple(APP_VERSION)
        except Exception:
            newer = False
        if not newer:
            status_text = tr(self.language, "update_current_version", version=APP_VERSION)
            if self.update_status_label is not None:
                try: self.update_status_label.configure(text=status_text)
                except tk.TclError: self.update_status_label = None
            self._set_status(status_text)
            if not silent:
                self._message("info", status_text)
            return

        release = release if isinstance(release, dict) else {
            "_normalized_version": latest, "_safe_html_url": APP_RELEASES_URL,
            "body": "", "assets": [],
        }
        release["_normalized_version"] = latest
        self.pending_update_release = release
        self.pending_update_asset = asset
        self.pending_update_checksum_asset = checksum_asset
        if silent and self.last_notified_update_version == latest:
            return
        self.last_notified_update_version = latest
        self.settings["last_notified_version"] = latest
        self._save_settings()
        status = tr(self.language, "update_available", version=latest)
        self._set_status(status)
        if self.update_status_label is not None:
            try: self.update_status_label.configure(text=status)
            except tk.TclError: self.update_status_label = None
        self._open_update_offer(release, asset, checksum_asset)

    @staticmethod
    def _plain_release_notes(markdown_text: str) -> str:
        text = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"```.*?```", "[code block omitted]", text, flags=re.S)
        text = re.sub(r"!\[([^]]*)\]\([^)]+\)", r"[image: \1]", text)
        text = re.sub(r"\[([^]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
        text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
        text = re.sub(r"(?m)^\s*[-*+]\s+", "• ", text)
        return text.replace("**", "").replace("__", "").replace("`", "").strip()[:12000]

    def _open_update_offer(self, release: dict[str, Any], asset: dict[str, Any] | None,
                           checksum_asset: dict[str, Any] | None) -> None:
        if self.closing:
            return
        existing = self.update_offer_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    self._activate_dialog(existing, focus_widget=self.update_offer_install_button)
                    return
            except tk.TclError:
                self.update_offer_dialog = None
        version = str(release.get("_normalized_version", release.get("tag_name", "")))
        release_url = str(release.get("_safe_html_url") or APP_RELEASES_URL)
        try:
            release_url = self._safe_release_url(release_url)
        except ValueError:
            release_url = APP_RELEASES_URL

        window = tk.Toplevel(self)
        self.update_offer_dialog = window
        window.title(tr(self.language, "update_title"))
        window.transient(self)
        window.resizable(True, True)
        window.minsize(480, 340)
        self._set_dialog_icon(window)
        window.protocol("WM_DELETE_WINDOW", self._close_update_offer)
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        align = "e" if self.language == "fa" else "w"
        justify = "right" if self.language == "fa" else "left"
        app_label = ttk.Label(frame, text=tr(self.language, "window_title"), font=("Segoe UI", 14, "bold"),
                              anchor=align, justify=justify)
        app_label.pack(fill="x", pady=(0, 8))
        ttk.Label(frame, text=tr(self.language, "update_available", version=version),
                  font=("Segoe UI", 10, "bold"), anchor=align, justify=justify).pack(fill="x", pady=(0, 5))
        ttk.Label(frame, text=tr(self.language, "update_offer_current", version=APP_VERSION),
                  anchor=align, justify=justify).pack(fill="x")
        ttk.Label(frame, text=tr(self.language, "update_offer_new", version=version),
                  anchor=align, justify=justify).pack(fill="x", pady=(0, 8))
        link = ttk.Label(frame, text=tr(self.language, "update_release_page"), foreground=self.colors.get("link", "#1769aa"),
                         cursor="hand2", anchor=align, justify=justify)
        link.pack(fill="x", pady=(0, 8))
        link.bind("<Button-1>", lambda _e, url=release_url: webbrowser.open(url))
        ttk.Label(frame, text=tr(self.language, "update_release_notes"), anchor=align).pack(fill="x", pady=(0, 4))
        notes_frame = ttk.Frame(frame)
        notes_frame.pack(fill="both", expand=True)
        notes_text = tk.Text(notes_frame, height=8, wrap="word", relief="solid", borderwidth=1,
                             padx=8, pady=6, font=("Segoe UI", 9), undo=False)
        notes_scroll = ttk.Scrollbar(notes_frame, orient="vertical", command=notes_text.yview)
        notes_text.configure(yscrollcommand=notes_scroll.set)
        notes_text.pack(side="left", fill="both", expand=True)
        notes_scroll.pack(side="right", fill="y")
        notes = self._plain_release_notes(str(release.get("body") or release.get("name") or ""))
        notes_text.insert("1.0", notes or tr(self.language, "update_unknown"))
        notes_text.configure(state="disabled", background=self.colors.get("field", "#ffffff"),
                             foreground=self.colors.get("fg", "#20252b"))
        notes_text.tag_configure("direction", justify=justify)
        notes_text.tag_add("direction", "1.0", "end")
        self.update_offer_status_label = ttk.Label(frame, text="", wraplength=500, anchor=align, justify=justify)
        self.update_offer_status_label.pack(fill="x", pady=(7, 4))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(6, 0))
        install_label = tr(self.language, "update_install")
        install_enabled = bool(asset and (checksum_asset or str(asset.get("digest", "")).lower().startswith("sha256:")))
        if not getattr(sys, "frozen", False):
            install_label = tr(self.language, "update_download_page")
        elif asset and not install_enabled:
            install_label = tr(self.language, "update_download_page")
        self.update_offer_install_button = ttk.Button(
            buttons, text=install_label,
            command=(self._start_update_download if getattr(sys, "frozen", False) and install_enabled
                     else lambda url=release_url: webbrowser.open(url)),
        )
        self.update_offer_install_button.pack(side="right" if self.language == "fa" else "left", padx=4)
        ttk.Button(buttons, text=tr(self.language, "update_later"), command=self._close_update_offer).pack(
            side="right" if self.language == "fa" else "left", padx=4)
        if not asset:
            self.update_offer_status_label.configure(text=tr(self.language, "update_no_asset"))
        elif not install_enabled:
            self.update_offer_status_label.configure(text=tr(self.language, "update_no_checksum"))
        elif not getattr(sys, "frozen", False):
            self.update_offer_status_label.configure(text=tr(self.language, "update_source_mode"))
        self.update_offer_widgets = {"notes": notes_text, "install": self.update_offer_install_button}
        self._activate_dialog(window, focus_widget=self.update_offer_install_button)

    def _close_update_offer(self) -> None:
        window = self.update_offer_dialog
        self.update_offer_dialog = None
        self.update_offer_status_label = None
        self.update_offer_install_button = None
        self.update_offer_widgets.clear()
        try:
            if window is not None and window.winfo_exists():
                window.grab_release()
                window.destroy()
        except tk.TclError:
            pass

    def _set_update_offer_status(self, text: str, *, enable_install: bool = False) -> None:
        try:
            if self.update_offer_status_label is not None and self.update_offer_status_label.winfo_exists():
                self.update_offer_status_label.configure(text=text)
            if self.update_offer_install_button is not None and self.update_offer_install_button.winfo_exists():
                self.update_offer_install_button.configure(state="normal" if enable_install else "disabled")
        except tk.TclError:
            pass

    def _start_update_download(self) -> None:
        if not getattr(sys, "frozen", False):
            self._message("info", tr(self.language, "update_source_mode"))
            return
        if self.update_download_in_progress or not self.pending_update_asset:
            return
        version = str((self.pending_update_release or {}).get("_normalized_version", ""))
        if not self._ask_yes_no(tr(self.language, "update_confirm", version=version)):
            return
        asset = self.pending_update_asset
        checksum_asset = self.pending_update_checksum_asset
        try:
            url = self._safe_asset_url(asset)
            filename = Path(str(asset.get("name", ""))).name
            if not re.fullmatch(r"GitHubSubscriptionMonitor_\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9._-]+)?\.exe", filename, re.I):
                raise ValueError("Unexpected update executable filename")
            checksum_url = self._safe_asset_url(checksum_asset) if checksum_asset else ""
            digest = str(asset.get("digest", ""))
            digest_hash = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
            if not checksum_url and not re.fullmatch(r"[0-9a-f]{64}", digest_hash):
                raise ValueError(tr(self.language, "update_no_checksum"))
            root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
            update_dir = Path(root) / "GitHubSubscriptionMonitor" / "Updates"
            update_dir.mkdir(parents=True, exist_ok=True)
            temp_path = update_dir / (filename + ".download")
            if temp_path.exists():
                temp_path.unlink()
        except Exception as exc:
            self._message("error", tr(self.language, "update_failed", detail=str(exc)))
            return

        cancel_event = threading.Event()
        self.update_download_cancel_event = cancel_event
        self.update_download_path = str(temp_path)
        self.update_download_in_progress = True
        version = str((self.pending_update_release or {}).get("_normalized_version", ""))
        self._set_update_offer_status(tr(self.language, "update_downloading", version=version), enable_install=False)

        def worker():
            try:
                hasher = hashlib.sha256()
                request = Request(url, headers={"User-Agent": APP_USER_AGENT, "Accept": "application/octet-stream"})
                total = 0
                with urlopen(request, timeout=35) as response, open(temp_path, "wb") as handle:
                    read_chunk = getattr(response, "read1", response.read)
                    while not cancel_event.is_set():
                        chunk = read_chunk(128 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        handle.write(chunk)
                        hasher.update(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                if cancel_event.is_set():
                    raise InterruptedError("Update download cancelled")
                expected_size = int(asset.get("size") or 0)
                if total < 1024 * 1024 or (expected_size and total != expected_size):
                    raise ValueError("Downloaded executable size does not match the GitHub release metadata")

                expected_hash = digest_hash
                if checksum_url:
                    checksum_request = Request(checksum_url, headers={"User-Agent": APP_USER_AGENT})
                    with urlopen(checksum_request, timeout=20) as response:
                        checksum_text = response.read(8192).decode("utf-8-sig", errors="strict")
                    expected_hash = self._parse_release_checksum(checksum_text, filename)
                    if digest_hash and expected_hash != digest_hash:
                        raise ValueError("GitHub asset digest and checksum sidecar do not match")
                if not expected_hash or hasher.hexdigest().lower() != expected_hash.lower():
                    raise ValueError(tr(self.language, "update_checksum_failed"))
                post_event(self, ("update_download_ready", None, (str(temp_path), filename, expected_hash)))
            except Exception as exc:
                try:
                    if temp_path.exists():
                        temp_path.unlink()
                except OSError:
                    pass
                if not self.closing and not cancel_event.is_set():
                    post_event(self, ("update_download_failed", None, str(exc)))

        self.update_download_thread = threading.Thread(target=worker, name="UpdateDownload", daemon=True)
        self.update_download_thread.start()
        self._process_queue()

    @staticmethod
    def _write_update_installer_script(helper_path: str) -> None:
        script = r"""param(
  [Parameter(Mandatory=$true)][string]$OldExe,
  [Parameter(Mandatory=$true)][string]$NewExe,
  [Parameter(Mandatory=$true)][int]$ParentPid,
  [Parameter(Mandatory=$true)][string]$LogPath
)
$ErrorActionPreference = 'Stop'
$backup = "$OldExe.update-backup"
try {
  $deadline = (Get-Date).AddSeconds(90)
  while (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue) {
    if ((Get-Date) -gt $deadline) { throw 'The old application process did not exit in time.' }
    Start-Sleep -Milliseconds 500
  }
  if (!(Test-Path -LiteralPath $NewExe -PathType Leaf)) { throw 'The downloaded update file is missing.' }
  if (Test-Path -LiteralPath $backup) {
    if (Test-Path -LiteralPath $OldExe) { Remove-Item -LiteralPath $backup -Force }
    else { Move-Item -LiteralPath $backup -Destination $OldExe -Force }
  }
  if (Test-Path -LiteralPath $OldExe) { Move-Item -LiteralPath $OldExe -Destination $backup -Force }
  try {
    Copy-Item -LiteralPath $NewExe -Destination $OldExe -Force
    if ((Get-Item -LiteralPath $OldExe).Length -lt 1MB) { throw 'The replacement executable is unexpectedly small.' }
    Start-Process -FilePath $OldExe | Out-Null
    Start-Sleep -Seconds 8
    $processName = [IO.Path]::GetFileNameWithoutExtension($OldExe)
    $runningApp = Get-Process -Name $processName -ErrorAction SilentlyContinue | Where-Object { $_.Path -ieq $OldExe }
    if (-not $runningApp) { throw 'The updated application did not remain running; the previous version will be restored.' }
    if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Force }
    if (Test-Path -LiteralPath $NewExe) { Remove-Item -LiteralPath $NewExe -Force }
    if (Test-Path -LiteralPath $LogPath) { Remove-Item -LiteralPath $LogPath -Force -ErrorAction SilentlyContinue }
    exit 0
  } catch {
    if (Test-Path -LiteralPath $OldExe) { Remove-Item -LiteralPath $OldExe -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $backup) { Move-Item -LiteralPath $backup -Destination $OldExe -Force }
    if (Test-Path -LiteralPath $OldExe) { Start-Process -FilePath $OldExe | Out-Null }
    throw
  }
} catch {
  ($_ | Out-String) | Set-Content -LiteralPath $LogPath -Encoding UTF8
  exit 1
}
"""
        with open(helper_path, "w", encoding="utf-8-sig", newline="\r\n") as handle:
            handle.write(script)

    def _launch_update_helper(self, helper_path: str, temp_exe: str, current_exe: str, log_path: str) -> tuple[bool, str]:
        powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                  "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if not os.path.isfile(powershell):
            powershell = shutil.which("powershell.exe") or "powershell.exe"
        args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", helper_path,
                "-OldExe", current_exe, "-NewExe", temp_exe, "-ParentPid", str(os.getpid()), "-LogPath", log_path]
        current_dir = os.path.dirname(current_exe)
        try:
            fd, probe = tempfile.mkstemp(prefix=".gsm_update_access_", dir=current_dir)
            os.close(fd)
            os.remove(probe)
            writable = True
        except OSError:
            writable = False
        if writable:
            try:
                subprocess.Popen([powershell, *args], cwd=current_dir, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return True, ""
            except Exception as exc:
                return False, str(exc)
        if os.name != "nt":
            return False, "The application directory is not writable"
        try:
            import ctypes
            result = ctypes.windll.shell32.ShellExecuteW(None, "runas", powershell,
                                                         subprocess.list2cmdline(args), os.path.dirname(helper_path), 0)
            if int(result) <= 32:
                if int(result) in (5, 1223):
                    return False, tr(self.language, "update_uac_cancelled")
                return False, f"ShellExecuteW returned {int(result)}"
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def _finish_update_install(self, temp_exe: str, filename: str, expected_hash: str) -> None:
        if self.closing:
            return
        self.update_download_in_progress = False
        self.update_download_cancel_event = None
        self.update_download_path = None
        try:
            staged = Path(temp_exe)
            if not staged.is_file() or staged.stat().st_size < 1024 * 1024:
                raise ValueError("Downloaded executable is missing or unexpectedly small")
            hasher = hashlib.sha256()
            with staged.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    hasher.update(chunk)
            if not expected_hash or hasher.hexdigest().lower() != expected_hash.lower():
                raise ValueError(tr(self.language, "update_checksum_failed"))
            current_exe = os.path.abspath(sys.executable)
            if not getattr(sys, "frozen", False):
                webbrowser.open(APP_RELEASES_URL)
                return
            update_dir = str(staged.parent)
            helper = os.path.join(update_dir, f"install_update_{os.getpid()}.ps1")
            log_path = os.path.join(update_dir, "install_update_error.txt")
            self._write_update_installer_script(helper)
            launched, error = self._launch_update_helper(helper, str(staged), current_exe, log_path)
            if not launched:
                try: staged.unlink(missing_ok=True)
                except OSError: pass
                try: os.remove(helper)
                except OSError: pass
                self._set_update_offer_status(error, enable_install=True)
                self._message("warning", error)
                return
            self._message("info", tr(self.language, "update_installing"), on_close=self.exit_application)
        except Exception as exc:
            log_error("update_install_prepare", traceback.format_exc())
            self._set_update_offer_status(tr(self.language, "update_failed", detail=str(exc)), enable_install=True)
            self._message("error", tr(self.language, "update_failed", detail=str(exc)))

    def open_update_dialog(self) -> None:
        existing = self.update_dialog
        if existing is not None:
            try:
                if existing.winfo_exists():
                    self._activate_dialog(existing, focus_widget=getattr(self, "update_check_button", None))
                    return
            except tk.TclError:
                self.update_dialog = None
        window = tk.Toplevel(self)
        self.update_dialog = window
        window.title(tr(self.language, "update_title"))
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        window.protocol("WM_DELETE_WINDOW", lambda: self._close_update_dialog())
        frame = ttk.Frame(window, padding=18)
        frame.pack(fill="both", expand=True)
        app_label = ttk.Label(frame, text=tr(self.language, "window_title"), font=("Segoe UI", 15, "bold"),
                              anchor="e" if self.language == "fa" else "w",
                              justify="right" if self.language == "fa" else "left")
        app_label.pack(fill="x", pady=(0, 9))
        self.update_status_label = ttk.Label(frame, text=tr(self.language, "update_unknown"), wraplength=480,
                                             justify="right" if self.language == "fa" else "left",
                                             anchor="e" if self.language == "fa" else "w")
        self.update_status_label.pack(fill="x", pady=(0, 12))
        self.auto_update_var.set(bool(self.settings.get("auto_update", False)))

        auto_cb = self._directional_checkbutton(
            frame, tr(self.language, "update_auto_check"), self.auto_update_var
        )
        self.auto_update_check_control = auto_cb
        auto_cb.pack(anchor="e" if self.language == "fa" else "w", fill="x" if self.language == "fa" else None,
                     pady=(0, 7))

        interval_row = ttk.Frame(frame)
        interval_row.pack(fill="x", pady=(0, 3))
        self.update_interval_label = ttk.Label(
            interval_row, text=tr(self.language, "update_check_interval"),
            justify="right" if self.language == "fa" else "left",
            anchor="e" if self.language == "fa" else "w",
        )
        self.update_interval_label.pack(side="right" if self.language == "fa" else "left", padx=(0, 8))
        self.update_interval_var = tk.StringVar(value=str(self.settings.get("update_interval_minutes", 360)))
        self.update_interval_spin = ttk.Combobox(interval_row, textvariable=self.update_interval_var,
                                                 state="readonly", width=10,
                                                 values=tuple(str(n) for n in (15, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 10080)),
                                                 justify="center")
        if self.update_interval_var.get() not in self.update_interval_spin.cget("values"):
            self.update_interval_var.set("360")
        self.update_interval_spin.pack(side="right" if self.language == "fa" else "left")
        self.update_interval_note_label = ttk.Label(
            frame, text=tr(self.language, "update_interval_note"), wraplength=480,
            justify="right" if self.language == "fa" else "left",
            anchor="e" if self.language == "fa" else "w",
        )
        self.update_interval_note_label.pack(fill="x", pady=(3, 10))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(6, 0))
        side = "right" if self.language == "fa" else "left"
        ttk.Button(buttons, text=tr(self.language, "save_apply"), command=self._save_auto_update_setting).pack(side=side, padx=4)
        self.update_check_button = ttk.Button(buttons, text=tr(self.language, "update_check_now"),
                                              command=lambda: self.check_for_updates(silent=False))
        self.update_check_button.pack(side=side, padx=4)
        ttk.Button(buttons, text=tr(self.language, "update_open_releases"),
                   command=lambda: webbrowser.open(APP_RELEASES_URL)).pack(side=side, padx=4)
        ttk.Button(buttons, text=tr(self.language, "ok"), command=self._close_update_dialog).pack(side="right" if self.language == "fa" else "left", padx=4)
        self.update_interval_spin.bind("<Return>", lambda _e: (self._save_auto_update_setting(), "break")[1])
        self.update_interval_spin.bind("<FocusOut>", lambda _e: self._save_auto_update_setting())
        window.bind("<Escape>", lambda _e: (self._close_update_dialog(), "break")[1])
        self._activate_dialog(window, focus_widget=self.update_check_button)
        if self.update_pending:
            self.update_status_label.configure(text=tr(self.language, "update_checking"))

    def _save_auto_update_setting(self) -> None:
        try:
            minutes = int(self.update_interval_var.get()) if hasattr(self, "update_interval_var") else int(self.settings.get("update_interval_minutes", 360))
        except (TypeError, ValueError):
            minutes = 0
        if not 1 <= minutes <= 10080:
            self._message("warning", tr(self.language, "bad_update_interval"))
            if hasattr(self, "update_interval_spin"):
                try: self.update_interval_spin.focus_set()
                except tk.TclError: pass
            return
        self.settings["auto_update"] = bool(self.auto_update_var.get())
        self.settings["update_interval_minutes"] = minutes
        self._save_settings()
        self._schedule_update_check(self._update_check_interval_ms() if self.settings["auto_update"] else None)
        self._set_status(tr(self.language, "schedule_saved"))

    def _close_update_dialog(self) -> None:
        window = self.update_dialog
        self.update_dialog = None
        self.update_status_label = None
        self.update_interval_label = None
        self.update_interval_note_label = None
        self.update_interval_spin = None
        try:
            if window is not None and window.winfo_exists():
                window.grab_release()
                window.destroy()
        except tk.TclError:
            pass

    def open_about(self) -> None:
        existing = getattr(self, "about_dialog", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    self._activate_dialog(existing)
                    return
            except tk.TclError:
                self.about_dialog = None
        window = tk.Toplevel(self)
        self.about_dialog = window
        window.title(tr(self.language, "about_title"))
        window.transient(self)
        window.resizable(False, False)
        self._set_dialog_icon(window)
        window.protocol("WM_DELETE_WINDOW", window.destroy)
        frame = ttk.Frame(window, padding=(22, 18, 22, 16))
        frame.pack(fill="both", expand=True)
        app_label = ttk.Label(frame, text=tr(self.language, "window_title"), font=("Segoe UI", 17, "bold"),
                              anchor="e" if self.language == "fa" else "w",
                              justify="right" if self.language == "fa" else "left")
        app_label.pack(fill="x", pady=(0, 7))
        ttk.Label(frame, text=f"v{APP_VERSION}", foreground=self.colors.get("muted", "#687482"),
                  anchor="e" if self.language == "fa" else "w").pack(fill="x", pady=2)
        ttk.Label(frame, text=display_paragraph(tr(self.language, "about_description"), self.language), wraplength=480,
                  justify="right" if self.language == "fa" else "left",
                  anchor="e" if self.language == "fa" else "w").pack(fill="x", pady=8)
        author_label = ttk.Label(frame, text=tr(self.language, "about_author"),
                                 anchor="e" if self.language == "fa" else "w",
                                 justify="right" if self.language == "fa" else "left")
        author_label.pack(fill="x", pady=3)
        ai_label = ttk.Label(frame, text=tr(self.language, "about_chatgpt"), wraplength=480,
                             justify="right" if self.language == "fa" else "left",
                             anchor="e" if self.language == "fa" else "w")
        ai_label.pack(fill="x", pady=(5, 7))
        profile_link = ttk.Label(frame, text="https://github.com/MojtabaFaal", foreground=self.colors.get("link", "#075eae"),
                                 cursor="hand2", anchor="e" if self.language == "fa" else "w",
                                 justify="right" if self.language == "fa" else "left")
        profile_link.pack(fill="x", pady=3)
        profile_link.bind("<Button-1>", lambda _e: webbrowser.open("https://github.com/MojtabaFaal"))
        repo_link = ttk.Label(frame, text=APP_REPOSITORY_URL, foreground=self.colors.get("link", "#075eae"),
                              cursor="hand2", anchor="e" if self.language == "fa" else "w",
                              justify="right" if self.language == "fa" else "left")
        repo_link.pack(fill="x", pady=(4, 12))
        repo_link.bind("<Button-1>", lambda _e: webbrowser.open(APP_REPOSITORY_URL))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text=tr(self.language, "update"), command=self.open_update_dialog).pack(side="right" if self.language == "fa" else "left", padx=4)
        ttk.Button(buttons, text=tr(self.language, "ok"), command=window.destroy).pack(side="right" if self.language == "fa" else "left", padx=4)
        window.bind("<Escape>", lambda _e: (window.destroy(), "break")[1])
        self._activate_dialog(window)

    def open_help(self) -> None:
        text = (
            "راهنمای سریع\n\n" if self.language == "fa" else "Quick help\n\n"
        )
        if self.language == "fa":
            text += "۱) از منوی فایل، لینک‌ها را دستی یا از کلیپ‌بورد وارد کنید یا یک فایل TXT را باز کنید.\n۲) لینک‌های RAW و blob به‌صورت خودکار تشخیص داده و به نشانی RAW تبدیل می‌شوند.\n۳) پس از باز کردن فایل، آن فایل منبع اصلی فهرست است و هر تغییر جدول فوراً در همان فایل ذخیره می‌شود.\n۴) فایل فعال فقط شامل لینک‌های RAW است؛ مرتب‌سازی جدول، ترتیب خطوط فایل را هم تغییر می‌دهد.\n۵) هایلایت یا انتخاب هر سطر، Checkbox همان سطر را تیک می‌زند؛ برای انتخاب چند سطر از Ctrl+Click یا Shift+Click استفاده کنید. کلید Space نیز انتخاب سطر دارای Focus را تغییر می‌دهد. سپس از منوی راست‌کلیک کپی یا حذف کنید.\n۶) نتایج آخرین بررسی جداگانه در subscriptions_state.json کنار برنامه ذخیره می‌شوند."
        else:
            text += "1) Use File to enter links manually, paste from the clipboard, or open a TXT document.\n2) RAW and blob URLs are detected and normalized to RAW URLs.\n3) An opened document is the authoritative list; every table change is immediately saved to that same file.\n4) The active TXT file contains RAW links only, and sorting the table also changes the file's line order.\n5) Selecting or highlighting a row automatically checks its Checkbox. Use Ctrl+Click or Shift+Click for multiple rows; Space toggles the focused row. Then use the context menu to copy or delete.\n6) Inspection metadata is stored separately in subscriptions_state.json beside the application."
        self._message("info", text)

    def _start_tray(self) -> None:
        try:
            import pystray
            icon_image = make_app_icon(64)
            menu = pystray.Menu(
                pystray.MenuItem(tr(self.language, "tray_open"), lambda *_: self.after(0, self._restore_from_tray), default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(tr(self.language, "tray_exit"), lambda *_: self.after(0, self.exit_application)),
            )
            self.tray_icon = pystray.Icon("GitHubSubscriptionMonitor", icon_image, APP_NAME, menu)
            self.tray_thread = threading.Thread(target=self.tray_icon.run, name="SystemTray", daemon=True)
            self.tray_thread.start()
        except Exception as exc:
            self.tray_icon = None
            log_error("tray_init", str(exc))

    def _update_tray_language(self) -> None:
        if self.tray_icon is None:
            return
        try:
            import pystray
            self.tray_icon.menu = pystray.Menu(
                pystray.MenuItem(tr(self.language, "tray_open"), lambda *_: self.after(0, self._restore_from_tray), default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(tr(self.language, "tray_exit"), lambda *_: self.after(0, self.exit_application)),
            )
        except Exception as exc:
            log_error("tray_language", str(exc))

    def _on_unmap(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        try:
            if self.state() == "iconic" and self.tray_icon is not None and not self.window_hidden:
                self.after_idle(self._hide_to_tray_or_exit)
        except tk.TclError:
            pass

    def _hide_to_tray_or_exit(self) -> None:
        if self.tray_icon is not None:
            self.withdraw(); self.window_hidden = True
            self._set_status(tr(self.language, "hidden_to_tray"))
        else:
            self.exit_application()

    def _restore_from_tray(self) -> None:
        if self.closing:
            return
        # Do not reuse the dimensions from before minimizing. The current
        # percentage setting is authoritative whenever the window is restored.
        self.deiconify()
        try:
            self.state("normal")
        except tk.TclError:
            pass
        self.update_idletasks()
        self._set_initial_geometry()
        self.update_idletasks()
        self.lift()
        self.focus_force()
        self.window_hidden = False
        if hasattr(self, "tree"):
            self._render_table()

    def exit_application(self) -> None:
        if self.closing: return
        self.closing = True
        self.check_stop_event.set()
        self.internet_test_stop_event.set()
        if self.update_download_cancel_event is not None:
            self.update_download_cancel_event.set()
        for after_id in (
            self.schedule_after_id, self.update_after_id, self.internet_after_id, self.queue_after_id,
            self.filter_after_id, self.gridline_redraw_after_id, self.internet_gridline_redraw_after_id,
            self.relative_age_after_id, self._table_fit_after_id, self.scheduled_poll_id,
        ):
            if after_id:
                try: self.after_cancel(after_id)
                except tk.TclError: pass
        self.schedule_after_id = self.update_after_id = self.internet_after_id = self.queue_after_id = None
        self.filter_after_id = self.gridline_redraw_after_id = self.internet_gridline_redraw_after_id = None
        self.relative_age_after_id = None
        try:
            self._save_data(); self._save_settings()
        except Exception:
            pass
        try:
            if self.tray_icon is not None: self.tray_icon.stop()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    try:
        if os.name == "nt":
            import msvcrt
            if "--scheduled-check" in sys.argv:
                scheduled_settings = load_json_settings()
                if not scheduled_settings.get("schedule_enabled") or not windows_scheduler.due_today(scheduled_settings):
                    sys.exit(0)
                (APP_DIR / ".scheduled-check").touch()
            instance_lock = open(APP_DIR / ".instance.lock", "a+b")
            instance_lock.seek(0)
            try:
                msvcrt.locking(instance_lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                instance_lock.close()
                sys.exit(0)
        app = GitHubSubscriptionMonitor()
        app.mainloop()
    except Exception:
        log_error("fatal", traceback.format_exc())
        raise
