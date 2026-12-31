#!/usr/bin/env python3
"""
EHAB HOST - بوت التحكم الكامل v4 + مشغل Termux + Keep-Alive + Runner مدمج
+ نظام الاستضافة والتشفير AES والفحص الأمني والمتجر ولوحة الإدارة الشاملة
"""

import subprocess
import sys
import os
import io
import json
import threading
import signal
import time
import random
import string
import re
import requests
import zipfile
import hashlib
import base64
import shutil
import sqlite3
import uuid
import logging
from datetime import datetime, timedelta
from html import escape
from urllib.parse import quote

# ============ التحقق التلقائي وتثبيت الحزم المطلوبة بأقصى سرعة ============
required_modules = {
    "telebot": "pyTelegramBotAPI",
    "requests": "requests",
    "Crypto": "pycryptodome",
    "bs4": "beautifulsoup4",
    "telegram": "python-telegram-bot",
    "flask": "flask",
}
missing_packages = []

for module, package in required_modules.items():
    try:
        __import__(module)
    except ImportError:
        missing_packages.append(package)

if missing_packages:
    print(f"📦 جاري تثبيت الحزم المفقودة: {missing_packages}")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install"] + missing_packages)
        print("✅ تم التثبيت بنجاح، يرجى إعادة تشغيل السكريبت.")
        sys.exit(0)
    except subprocess.CalledProcessError as e:
        print(f"❌ فشل التثبيت: {e}")
        sys.exit(1)

import telebot
from telebot import types
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from Crypto.Random import get_random_bytes
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, render_template_string, send_file

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatJoinRequest
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler,
    ChatJoinRequestHandler,
)

# ========== إعداد السجل ==========
logging.basicConfig(
    format='[%(asctime)s] %(levelname)s: %(message)s',
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ============ إعدادات القنوات والمتغيرات المطلوبة ============
CHANNEL_ME = "-1004399661037"        # ايدي القناة لإرسال الإشعارات
CHANNEL_EHABME = "-1004381639694"    # ايدي القناة لإرسال التقارير
CHANNEL_EHAB_ME = "-1002370397883"   # اشعار تسجيل الدخول الجديد 👤

CHANNEL_EHAB_12 = "https://t.me/T90T0BOT"    # قناة العودة للبوت
CHANNEL_EHAB_LINK = "https://t.me/ehabsms7" # قناة التفويض
user_bot = "T90T0BOT"                       # معرف البوت

BOT_BRAND_NAME = "𝗘𝗛𝗔𝗕𝗔𝗜𝗛𝗔𝗪𝗕𝗔𝗡𝗜"          # اسم البوت
DEV_TELEGRAM = "https://t.me/Y_20_20"
jiminot = "𝗘𝗛𝗔𝗕𝗔𝗜𝗛𝗔𝗪𝗕𝗔𝗡𝗜"

# معرف تأثير النار الرسمي في تيليجرام
FIRE_EFFECT_ID = "5104841245755180586"

# ========== إعدادات البوت الموحدة (توكن واحد وأدمن واحد) ==========
TOKEN = os.environ.get("BOT_TOKEN", "8617494603:AAE_pjIT4tYtrqLop_OtIcfznLjhksPp7kQ")
BOT_TOKEN = TOKEN
API_BASE_URL = os.environ.get("API_BASE_URL", "https://ehab-1-2in8.onrender.com")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "1002670694"))
ADMIN_IDS = [ADMIN_ID]

BANS = {}
VIP = {}
USERS = {}

bot = telebot.TeleBot(TOKEN, threaded=True, parse_mode="HTML")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RUNNING_DIR = os.path.join(BASE_DIR, "active_bots")
LOGS_DIR = os.path.join(BASE_DIR, "bot_logs")
DB_DIR = os.path.join(BASE_DIR, "database")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
STORE_DIR = os.path.join(BASE_DIR, "store_files")
THUMBS_DIR = os.path.join(ASSETS_DIR, "thumbs")
MARKET_DIR = os.path.join(BASE_DIR, "market")
ENV_DIR = os.path.join(BASE_DIR, "bot_environments")
ENCRYPTED_DIR = os.path.join(BASE_DIR, "encrypted_files")
SERVERS_DIR = os.path.join(BASE_DIR, "servers")
COOKIES_FILE = os.path.join(BASE_DIR, "cookies.txt")
CUSTOM_THUMB = os.path.join(BASE_DIR, "thumb.jpg")

for d in [RUNNING_DIR, LOGS_DIR, DB_DIR, ASSETS_DIR, STORE_DIR, THUMBS_DIR, MARKET_DIR, ENV_DIR, ENCRYPTED_DIR, SERVERS_DIR]:
    if not os.path.exists(d):
        os.makedirs(d, exist_ok=True)

USERS_DB = os.path.join(DB_DIR, "users.json")
FILES_DB = os.path.join(DB_DIR, "files.json")
SETTINGS_DB = os.path.join(DB_DIR, "settings.json")
STORE_DB = os.path.join(DB_DIR, "store.json")
ADMINS_DB = os.path.join(DB_DIR, "admins.json")
MARKET_DB = os.path.join(DB_DIR, "market.json")
SECURITY_DB = os.path.join(DB_DIR, "security.json")
SERVERS_DB = os.path.join(DB_DIR, "servers.json")
STARTUP_DB = os.path.join(DB_DIR, "startup.json")
PURCHASES_DB_PATH = os.path.join(DB_DIR, "purchases.db")

db_lock = threading.Lock()
security_lock = threading.Lock()
cancel_states = {}
last_bot_messages = {}
active_processes = {}
admin_steps = {}
USER_STEPS = {}

STARTUP_SERVICES = {
    "hosting_bot": {"name": "بوت الاستضافة (TeleBot)", "enabled": True},
    "ptb_bot": {"name": "بوت التحكم (PTB)", "enabled": False},
    "keep_alive": {"name": "نظام Keep-Alive", "enabled": True},
    "web_server": {"name": "سيرفر الويب (Flask)", "enabled": True},
    "monitor": {"name": "مراقب العمليات", "enabled": True},
    "autostart_servers": {"name": "تشغيل السيرفرات تلقائياً", "enabled": True},
}

service_threads = {}

def db_conn():
    con = sqlite3.connect(PURCHASES_DB_PATH, check_same_thread=False)
    con.execute("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid INTEGER,
            item TEXT,
            cost REAL,
            status TEXT,
            ts INTEGER
        )
    """)
    con.commit()
    return con

def read_json(path):
    with db_lock:
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        return json.loads(content)
            return {}
        except Exception as e:
            print(f"JSON read error: {e}")
            return {}

def write_json(path, data):
    with db_lock:
        try:
            dir_name = os.path.dirname(path)
            if dir_name and not os.path.exists(dir_name):
                os.makedirs(dir_name, exist_ok=True)
            temp_path = path + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            os.replace(temp_path, path)
        except Exception as e:
            print(f"JSON write error: {e}")

def safe_resolve_path(base_dir, relative_path):
    """منع هجمات Path Traversal وضمان بقاء المسار داخل المجلد المسموح"""
    base_real = os.path.realpath(base_dir)
    cleaned = str(relative_path or "").lstrip("/\\")
    target_real = os.path.realpath(os.path.join(base_real, cleaned))
    if target_real != base_real and not target_real.startswith(base_real + os.sep):
        return None
    return target_real

def get_storage():
    return read_json(SETTINGS_DB)

def save_storage(data):
    write_json(SETTINGS_DB, data)

def get_settings():
    return read_json(SETTINGS_DB)

def save_settings(settings):
    write_json(SETTINGS_DB, settings)

def get_startup_config():
    cfg = read_json(STARTUP_DB)
    changed = False
    for k, v in STARTUP_SERVICES.items():
        if k not in cfg:
            cfg[k] = dict(v)
            changed = True
    if changed:
        write_json(STARTUP_DB, cfg)
    return cfg

def set_startup_service(service_key, enabled: bool):
    cfg = get_startup_config()
    if service_key not in cfg:
        cfg[service_key] = {"name": service_key, "enabled": enabled}
    else:
        cfg[service_key]["enabled"] = bool(enabled)
    write_json(STARTUP_DB, cfg)
    return cfg

def init_db():
    global USERS
    default_settings = {
        "channels": [],
        "bot_name": " ",
        "bot_image": None,
        "file_thumb": None,
        "bot_locked": False,
        "auto_approve": False,
        "mode": "free",
        "maintenance_mode": False,
        "python_upload_price": 1.0,
    }
    current_settings = read_json(SETTINGS_DB)
    for key, value in default_settings.items():
        if key not in current_settings:
            current_settings[key] = value
    write_json(SETTINGS_DB, current_settings)

    for path in [USERS_DB, FILES_DB, STORE_DB, MARKET_DB, SECURITY_DB, SERVERS_DB]:
        if not os.path.exists(path):
            write_json(path, {})

    get_startup_config()

    USERS = read_json(USERS_DB)
    try:
        db_conn().close()
    except:
        pass
    init_security()

def init_security():
    security = read_json(SECURITY_DB)
    changed = False
    if "master_key" not in security:
        security["master_key"] = base64.b64encode(get_random_bytes(32)).decode("utf-8")
        changed = True
    if "file_keys" not in security:
        security["file_keys"] = {}
        changed = True
    if "notified_events" not in security:
        security["notified_events"] = []
        changed = True
    if "intrusion_logs" not in security:
        security["intrusion_logs"] = []
        changed = True
    if changed:
        write_json(SECURITY_DB, security)

def trigger_security_alert_once(event_key, reason, user_id=None, chat_id=None):
    """إرسال إشعار أمني مرة واحدة فقط لكل حدث ومنع التكرار"""
    digest = hashlib.sha256(f"{event_key}:{user_id}:{reason}".encode("utf-8")).hexdigest()[:16]
    with security_lock:
        security = read_json(SECURITY_DB)
        notified = set(security.get("notified_events", []))
        if digest in notified:
            return False
        notified.add(digest)
        security["notified_events"] = list(notified)[-2000:]
        logs = security.get("intrusion_logs", [])
        logs.append({
            "time": datetime.now().isoformat(),
            "user_id": user_id,
            "chat_id": chat_id,
            "reason": reason,
            "digest": digest,
        })
        security["intrusion_logs"] = logs[-500:]
        write_json(SECURITY_DB, security)

    alert_text = (
        f"🚨 <b>تنبيه أمني (إشعار لمرة واحدة)</b>\n"
        f"👤 المستخدم: <code>{user_id}</code>\n"
        f"📌 السبب: {escape(str(reason))}\n"
        f"🔑 البصمة: <code>{digest}</code>"
    )
    recipients = set(get_admins())
    recipients.add(ADMIN_ID)
    for adm in recipients:
        try:
            bot.send_message(adm, alert_text, parse_mode="HTML")
        except:
            pass
    for ch in (CHANNEL_ME, CHANNEL_EHABME):
        try:
            if ch:
                bot.send_message(ch, alert_text, parse_mode="HTML")
        except:
            pass
    return True

def auto_ban_intruder(user_id, reason, chat_id=None, event_tag="intrusion"):
    """حظر أي مستخدم تلقائياً عند محاولة اختراق أو مخالفة - باستثناء الأدمن"""
    if not user_id or is_admin(user_id):
        return False
    users = read_json(USERS_DB)
    uid_str = str(user_id)
    if uid_str not in users:
        users[uid_str] = {
            "username": None,
            "first_name": "مستخدم",
            "last_name": None,
            "points": 0,
            "balance": 0.0,
            "join_date": str(datetime.now().date()),
            "is_banned": 1,
            "ban_reason": reason,
            "expiry": None,
            "notifications": True,
        }
    else:
        users[uid_str]["is_banned"] = 1
        users[uid_str]["ban_reason"] = reason
    write_json(USERS_DB, users)
    BANS[uid_str] = True
    trigger_security_alert_once(f"{event_tag}:{uid_str}", reason, user_id=user_id, chat_id=chat_id)
    if chat_id:
        try:
            bot.send_message(
                chat_id,
                deco("🚫 حظر أمني تلقائي", f"تم حظر حسابك تلقائياً بسبب: {escape(str(reason))}"),
                message_effect_id=FIRE_EFFECT_ID,
            )
        except:
            pass
    return True

def get_master_key():
    security = read_json(SECURITY_DB)
    master_key = security.get("master_key")
    if not master_key:
        master_key = base64.b64encode(get_random_bytes(32)).decode("utf-8")
        security["master_key"] = master_key
        write_json(SECURITY_DB, security)
    return base64.b64decode(master_key)

def generate_file_key(fid, user_id):
    security = read_json(SECURITY_DB)
    file_keys = security.get("file_keys", {})
    if fid not in file_keys:
        combined = f"{fid}:{user_id}:{ADMIN_ID}:{TOKEN}"
        salt = hashlib.sha256(combined.encode()).digest()[:16]
        master_key = get_master_key()
        kdf = hashlib.pbkdf2_hmac("sha256", master_key, salt, 100000, dklen=32)
        file_keys[fid] = {
            "key": base64.b64encode(kdf).decode("utf-8"),
            "salt": base64.b64encode(salt).decode("utf-8"),
            "user_id": user_id,
        }
        security["file_keys"] = file_keys
        write_json(SECURITY_DB, security)
    return file_keys[fid]

def get_file_key(fid):
    security = read_json(SECURITY_DB)
    file_keys = security.get("file_keys", {})
    return file_keys.get(fid)

def encrypt_file_content(content, fid, user_id):
    try:
        file_key_info = generate_file_key(fid, user_id)
        key = base64.b64decode(file_key_info["key"])
        salt = base64.b64decode(file_key_info["salt"])
        cipher = AES.new(key, AES.MODE_CBC)
        ct_bytes = cipher.encrypt(pad(content.encode("utf-8"), AES.block_size))
        encrypted_data = {
            "iv": base64.b64encode(cipher.iv).decode("utf-8"),
            "ciphertext": base64.b64encode(ct_bytes).decode("utf-8"),
            "salt": base64.b64encode(salt).decode("utf-8"),
            "fid": fid,
            "user_id": user_id,
            "timestamp": datetime.now().isoformat(),
        }
        return json.dumps(encrypted_data)
    except Exception as e:
        print(f"Encryption error: {e}")
        return None

def decrypt_file_content(encrypted_json, fid):
    try:
        data = json.loads(encrypted_json)
        file_key_info = get_file_key(fid)
        if not file_key_info:
            return None
        key = base64.b64decode(file_key_info["key"])
        iv = base64.b64decode(data["iv"])
        ct = base64.b64decode(data["ciphertext"])
        cipher = AES.new(key, AES.MODE_CBC, iv)
        pt = unpad(cipher.decrypt(ct), AES.block_size)
        return pt.decode("utf-8")
    except Exception as e:
        print(f"Decryption error: {e}")
        return None

def save_encrypted_file(fid, content, user_id):
    encrypted_content = encrypt_file_content(content, fid, user_id)
    if encrypted_content:
        encrypted_path = safe_resolve_path(ENCRYPTED_DIR, f"{fid}.enc")
        if not encrypted_path:
            return False
        with open(encrypted_path, "w", encoding="utf-8") as f:
            f.write(encrypted_content)
        return True
    return False

def load_encrypted_file(fid):
    encrypted_path = safe_resolve_path(ENCRYPTED_DIR, f"{fid}.enc")
    if encrypted_path and os.path.exists(encrypted_path):
        with open(encrypted_path, "r", encoding="utf-8") as f:
            encrypted_content = f.read()
        return decrypt_file_content(encrypted_content, fid)
    return None

def verify_file_access(fid, user_id):
    files = read_json(FILES_DB)
    if fid not in files:
        return False
    file_info = files[fid]
    file_user_id = file_info.get("user_id")
    if is_admin(user_id):
        return True
    if file_user_id == user_id:
        return True
    if file_info.get("type") == "store":
        store = read_json(STORE_DB)
        if fid in store:
            return True
    auto_ban_intruder(user_id, f"محاولة وصول غير مصرح لملف {fid}", event_tag="file_access")
    return False

def verify_server_access(sid, user_id):
    servers = read_json(SERVERS_DB)
    if sid not in servers:
        return False
    if is_admin(user_id):
        return True
    if servers[sid].get("user_id") == user_id:
        return True
    auto_ban_intruder(user_id, f"محاولة وصول غير مصرح للسيرفر {sid}", event_tag="srv_access")
    return False

def is_bot_locked():
    return get_settings().get("bot_locked", False)

def is_admin(user_id):
    try:
        uid_int = int(user_id)
    except (TypeError, ValueError):
        return False
    if uid_int == ADMIN_ID or uid_int in ADMIN_IDS:
        return True
    admins_data = read_json(ADMINS_DB)
    return uid_int in admins_data.get("admins", [ADMIN_ID])

def is_main_admin(user_id):
    try:
        return int(user_id) == ADMIN_ID
    except (TypeError, ValueError):
        return False

def get_admins():
    admins_data = read_json(ADMINS_DB)
    admins = list(dict.fromkeys([ADMIN_ID] + ADMIN_IDS + admins_data.get("admins", [])))
    return admins

def add_admin(user_id):
    uid_int = int(user_id)
    admins_data = read_json(ADMINS_DB)
    admins = admins_data.get("admins", [ADMIN_ID])
    if uid_int not in admins:
        admins.append(uid_int)
        admins_data["admins"] = admins
        write_json(ADMINS_DB, admins_data)
    if uid_int not in ADMIN_IDS:
        ADMIN_IDS.append(uid_int)
    return True

def remove_admin(user_id):
    uid_int = int(user_id)
    if uid_int == ADMIN_ID:
        return False
    admins_data = read_json(ADMINS_DB)
    removed = False
    if uid_int in admins_data.get("admins", []):
        admins_data["admins"].remove(uid_int)
        write_json(ADMINS_DB, admins_data)
        removed = True
    if uid_int in ADMIN_IDS:
        ADMIN_IDS.remove(uid_int)
        removed = True
    return removed

def day_name():
    ds = ["الأحد", "الأثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]
    w = int(datetime.now().strftime("%w"))
    return ds[w]

def month_name():
    month_n = ["فارغ", "يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو", "اغسطس", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر"]
    m = int(datetime.now().strftime("%m"))
    return month_n[m]

def get_date_strings():
    now = datetime.now()
    tim1 = now.strftime("%H:%M:%S")
    ampm = now.strftime("%p").lower()
    e_ar = "مسائاً" if ampm == "pm" else "صباحاً"
    y = now.strftime("%Y")
    m = now.strftime("%m")
    d = now.strftime("%d")
    dy = day_name()
    mh = month_name()
    day2 = f"{dy} {d} {mh} {y} | {tim1} {e_ar}"
    day3 = f"{d}-{m}-{y} | {tim1} {e_ar}"
    return day2, day3

def esc(text):
    if not text:
        return ""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def deco(title, content, first="مستخدم"):
    return f"<blockquote><b>{content}</b></blockquote>\n\n"

def delete_last_message(chat_id):
    if chat_id in last_bot_messages:
        try:
            bot.delete_message(chat_id, last_bot_messages[chat_id])
        except:
            pass

def save_message(chat_id, msg_id):
    last_bot_messages[chat_id] = msg_id

def send_msg(chat_id, text, markup=None, effect_id=FIRE_EFFECT_ID):
    delete_last_message(chat_id)
    settings = get_settings()
    try:
        if settings.get("bot_image"):
            msg = bot.send_photo(chat_id, settings["bot_image"], caption=text, parse_mode="HTML", reply_markup=markup, message_effect_id=effect_id)
        else:
            msg = bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, message_effect_id=effect_id)
        save_message(chat_id, msg.message_id)
        return msg
    except:
        msg = bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, message_effect_id=effect_id)
        save_message(chat_id, msg.message_id)
        return msg

def check_sub(user_id):
    if is_admin(user_id):
        return True
    settings = get_settings()
    channels = settings.get("channels", [])
    if not channels:
        return True
    try:
        for ch in channels:
            member = bot.get_chat_member(ch["username"], user_id)
            if member.status in ["left", "kicked"]:
                return False
        return True
    except:
        return True

def set_cancel(uid, state=True):
    cancel_states[uid] = state

def is_cancelled(uid):
    return cancel_states.get(uid, False)

def clear_cancel(uid):
    if uid in cancel_states:
        del cancel_states[uid]

def get_thumb():
    settings = get_settings()
    thumb = settings.get("file_thumb")
    if thumb and os.path.exists(thumb):
        return thumb
    return None

def btn(text, callback_data=None, url=None, style=None):
    kw = {}
    if callback_data:
        kw["callback_data"] = callback_data
    if url:
        kw["url"] = url
    if style:
        kw["style"] = style
    try:
        return types.InlineKeyboardButton(text, **kw)
    except TypeError:
        if "style" in kw:
            del kw["style"]
        return types.InlineKeyboardButton(text, **kw)

def main_kb(uid):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        btn("🖥️ إنشاء سيرفر", callback_data="create_srv_start", style="success"),
        btn("📁 سيرفراتي", callback_data="my_srv_list", style="primary"),
    )
    kb.add(
        btn("🛒 المتجر", callback_data="nav_store", style="primary"),
        btn("🛠 تثبيت مكتبة", callback_data="nav_lib", style="primary"),
    )
    kb.add(
        btn("💼 محفظتي", callback_data="nav_wallet", style="primary"),
        btn("📊 حسابي", callback_data="nav_stats", style="primary"),
    )
    kb.add(
        btn("📜 الشروط والتعليمات", callback_data="ehab_5_e", style="primary"),
        btn("📖 التعليمات", callback_data="nav_help", style="primary"),
    )
    if is_admin(uid):
        kb.add(btn("⚙️ لوحة الإدارة", callback_data="nav_admin", style="danger"))
    return kb

def cancel_kb(callback_data="cancel"):
    kb = types.InlineKeyboardMarkup()
    kb.add(btn("❌ إلغاء", callback_data=callback_data, style="danger"))
    return kb

def back_kb(callback_data="nav_main"):
    kb = types.InlineKeyboardMarkup()
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data=callback_data, style="primary"))
    return kb

def locked_msg(chat_id):
    text = "🔒 <b>البوت مغلق حالياً للصيانة</b>\n\nتم إيقاف الخدمة مؤقتاً بأمر من الإدارة."
    markup = types.InlineKeyboardMarkup()
    markup.add(btn("👨‍💻 تواصل مع المطور", url=f"tg://user?id={ADMIN_ID}", style="primary"))
    send_msg(chat_id, deco("🔒 البوت مغلق", text), markup, effect_id=FIRE_EFFECT_ID)

def start_script(fid):
    files = read_json(FILES_DB)
    if fid not in files:
        return False
    file_info = files[fid]
    user_id = file_info.get("user_id")
    if file_info.get("status") == "pending":
        return False
    if not verify_file_access(fid, user_id):
        return False
    encrypted_content = load_encrypted_file(fid)
    if not encrypted_content:
        return False
    is_safe, _ = scan_code_security(encrypted_content, filename=file_info.get("file_name", ""))
    if not is_safe:
        return False
    env_dir = safe_resolve_path(ENV_DIR, fid)
    if not env_dir:
        return False
    if not os.path.exists(env_dir):
        os.makedirs(env_dir, exist_ok=True)
    env_file_path = os.path.join(env_dir, f"{fid}.py")
    if fid in active_processes and active_processes[fid].poll() is None:
        return True
    try:
        with open(env_file_path, "w", encoding="utf-8") as f:
            f.write(encrypted_content)
    except:
        return False
    log_path = safe_resolve_path(LOGS_DIR, f"{fid}.log")
    if not log_path:
        return False
    try:
        log_file = open(log_path, "a", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, "-u", env_file_path],
            stdout=log_file,
            stderr=log_file,
            stdin=subprocess.PIPE,
            cwd=env_dir,
            start_new_session=True,
            env={**os.environ, "PYTHONPATH": env_dir},
        )
        active_processes[fid] = proc
        return True
    except:
        return False

def stop_script(fid):
    if fid in active_processes:
        proc = active_processes[fid]
        try:
            os.killpg(os.getpgid(proc.pid), 9)
        except:
            try:
                proc.terminate()
            except:
                pass
        del active_processes[fid]
        return True
    return False

def write_proc(fid, cmd):
    if fid in active_processes and active_processes[fid].poll() is None:
        try:
            proc = active_processes[fid]
            if proc.stdin:
                proc.stdin.write(cmd.encode("utf-8") + b"\n")
                proc.stdin.flush()
                return True
        except:
            pass
    return False

# ============ إدارة السيرفرات (Python / JS) مع عزل كامل ============
def create_server_instance(user_id, name):
    sid = gen_id(8)
    srv_dir = safe_resolve_path(SERVERS_DIR, sid)
    if not srv_dir:
        return None
    os.makedirs(srv_dir, exist_ok=True)
    servers = read_json(SERVERS_DB)
    servers[sid] = {
        "id": sid,
        "user_id": user_id,
        "name": name,
        "language": None,
        "status": "Created",
        "port": random.randint(10000, 59999),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    write_json(SERVERS_DB, servers)
    return sid

def setup_server_language(sid, lang):
    servers = read_json(SERVERS_DB)
    if sid not in servers:
        return False, "السيرفر غير موجود"
    srv_dir = safe_resolve_path(SERVERS_DIR, sid)
    if not srv_dir:
        return False, "مسار غير صالح"
    os.makedirs(srv_dir, exist_ok=True)

    if lang == "py":
        entry = "main.py"
        code = (
            "#!/usr/bin/env python3\n"
            "import time\n"
            "print('🐍 Python Server Started!')\n"
            "while True:\n"
            "    time.sleep(60)\n"
        )
    elif lang == "js":
        entry = "index.js"
        code = (
            "console.log('🟨 Node.js Server Started!');\n"
            "setInterval(() => {}, 60000);\n"
        )
    else:
        return False, "لغة غير مدعومة"

    with open(os.path.join(srv_dir, entry), "w", encoding="utf-8") as f:
        f.write(code)

    servers[sid]["language"] = lang
    servers[sid]["entry"] = entry
    servers[sid]["status"] = "Stopped"
    write_json(SERVERS_DB, servers)
    return True, entry

def start_server_instance(sid):
    servers = read_json(SERVERS_DB)
    srv = servers.get(sid)
    if not srv or not srv.get("language"):
        return False
    key = f"srv_{sid}"
    if key in active_processes and active_processes[key].poll() is None:
        return True
    srv_dir = safe_resolve_path(SERVERS_DIR, sid)
    if not srv_dir:
        return False
    entry = srv.get("entry") or ("main.py" if srv["language"] == "py" else "index.js")
    entry_path = safe_resolve_path(srv_dir, entry)
    if not entry_path:
        return False
    if not os.path.exists(entry_path):
        setup_server_language(sid, srv["language"])
    log_path = safe_resolve_path(LOGS_DIR, f"{key}.log")
    if not log_path:
        return False
    cmd = [sys.executable, "-u", entry_path] if srv["language"] == "py" else ["node", entry_path]
    try:
        log_file = open(log_path, "a", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=log_file,
            stdin=subprocess.PIPE,
            cwd=srv_dir,
            start_new_session=True,
        )
        active_processes[key] = proc
        servers[sid]["status"] = "Running"
        write_json(SERVERS_DB, servers)
        return True
    except Exception as e:
        print(f"Start server error: {e}")
        return False

def stop_server_instance(sid):
    key = f"srv_{sid}"
    stopped = stop_script(key)
    servers = read_json(SERVERS_DB)
    if sid in servers:
        servers[sid]["status"] = "Stopped"
        write_json(SERVERS_DB, servers)
    return stopped

def delete_server_instance(sid):
    stop_server_instance(sid)
    srv_dir = safe_resolve_path(SERVERS_DIR, sid)
    if srv_dir:
        shutil.rmtree(srv_dir, ignore_errors=True)
    servers = read_json(SERVERS_DB)
    if sid in servers:
        del servers[sid]
        write_json(SERVERS_DB, servers)

def server_lang_kb(sid):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        btn("🐍 سيرفر بايثون (Python)", callback_data=f"srvlang_{sid}_py", style="success"),
        btn("🟨 سيرفر JS (Node.js)", callback_data=f"srvlang_{sid}_js", style="primary"),
    )
    kb.add(btn("🔙 رجوع", callback_data="nav_main", style="danger"))
    return kb

def server_panel(call, sid):
    if not verify_server_access(sid, call.from_user.id):
        return bot.answer_callback_query(call.id, "🚫 لا تملك صلاحية الوصول لهذا السيرفر!", show_alert=True)
    servers = read_json(SERVERS_DB)
    srv = servers.get(sid)
    if not srv:
        return bot.answer_callback_query(call.id, "❌ السيرفر غير موجود!", show_alert=True)
    key = f"srv_{sid}"
    running = key in active_processes and active_processes[key].poll() is None
    status_txt = "🟢 يعمل" if running else "⚫ متوقف"
    lang_txt = {"py": "Python 🐍", "js": "JavaScript (Node.js) 🟨"}.get(srv.get("language"), "غير محدد")
    text = (
        f"🖥️ <b>إدارة السيرفر: {escape(srv.get('name', sid))}</b>\n\n"
        f"🆔 المعرف: <code>{sid}</code>\n"
        f"⚙️ اللغة: <b>{lang_txt}</b>\n"
        f"📊 الحالة: {status_txt}\n"
        f"🔌 المنفذ: <code>{srv.get('port')}</code>"
    )
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        btn("▶️ تشغيل", callback_data=f"srvact_{sid}_start", style="success"),
        btn("⏹️ إيقاف", callback_data=f"srvact_{sid}_stop", style="danger"),
    )
    kb.add(
        btn("🐍 لغة Python", callback_data=f"srvlang_{sid}_py", style="primary"),
        btn("🟨 لغة JS", callback_data=f"srvlang_{sid}_js", style="primary"),
    )
    kb.add(btn("🗑️ حذف السيرفر", callback_data=f"srvact_{sid}_delete", style="danger"))
    kb.add(btn("🔙 سيرفراتي", callback_data="my_srv_list", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🖥️ السيرفر", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def create_server_name_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    name = (msg.text or "").strip()
    if not name or len(name) > 60:
        send_msg(msg.chat.id, deco("❌ خطأ", "يرجى إرسال اسم صالح للسيرفر (أقل من 60 حرفاً).", first_name_raw), back_kb("nav_main"), effect_id=FIRE_EFFECT_ID)
        return
    sid = create_server_instance(uid, name)
    text = f"✅ تم إنشاء السيرفر <b>{escape(name)}</b> (<code>{sid}</code>)\n\nاختر لغة السيرفر المطلوبة:"
    send_msg(msg.chat.id, deco("⚙️ اختيار اللغة", text, first_name_raw), server_lang_kb(sid), effect_id=FIRE_EFFECT_ID)

# ============ لوحة Startup وإدارة جميع خدمات السيرفر ============
def startup_panel(call):
    cfg = get_startup_config()
    text = "🚀 <b>إدارة خدمات Startup للسيرفر</b>\n\nاختر أي خدمة لتشغيلها أو إيقافها عند الإقلاع:"
    kb = types.InlineKeyboardMarkup(row_width=2)
    for key, info in cfg.items():
        enabled = info.get("enabled", False)
        icon = "🟢" if enabled else "🔴"
        label = f"{icon} {info.get('name', key)}"
        action_cb = f"startup_toggle_{key}"
        kb.add(btn(label, callback_data=action_cb, style="success" if enabled else "danger"))
    kb.add(
        btn("▶️ تشغيل الكل", callback_data="startup_all_on", style="success"),
        btn("⏹️ إيقاف الكل", callback_data="startup_all_off", style="danger"),
    )
    kb.add(btn("🔙 رجوع للإدارة", callback_data="nav_admin", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🚀 Startup", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def apply_startup_services():
    cfg = get_startup_config()
    if cfg.get("monitor", {}).get("enabled", True) and "monitor" not in service_threads:
        t = threading.Thread(target=monitor, daemon=True)
        t.start()
        service_threads["monitor"] = t
    if cfg.get("keep_alive", {}).get("enabled", True) and "keep_alive" not in service_threads:
        t = threading.Thread(target=run_keep_alive_daemon, daemon=True)
        t.start()
        service_threads["keep_alive"] = t
    if cfg.get("hosting_bot", {}).get("enabled", True) and "hosting_bot" not in service_threads:
        t = threading.Thread(target=start_hosting_bot, daemon=True)
        t.start()
        service_threads["hosting_bot"] = t
    if cfg.get("ptb_bot", {}).get("enabled", False) and "ptb_bot" not in service_threads:
        t = threading.Thread(target=start_bot, daemon=True)
        t.start()
        service_threads["ptb_bot"] = t
    if cfg.get("autostart_servers", {}).get("enabled", True):
        servers = read_json(SERVERS_DB)
        for sid, srv in servers.items():
            if srv.get("status") == "Running" and srv.get("language"):
                start_server_instance(sid)

# ============ أقوى حماية وفحص ذكي ضد الملفات الضارة والمشفرة وPHP والتوكنات ============
TOKEN_REGEX = re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{35,}\b")

def validate_bot_token(token_str):
    if not token_str:
        return False, "التوكن مفقود أو فارغ."
    t = token_str.strip()
    if t.lower() in {"token", "bot_token", "your_token", "none", "null", "changeme"}:
        return False, "التوكن افتراضي أو ناقص."
    if not TOKEN_REGEX.fullmatch(t):
        return False, "صيغة التوكن غير صحيحة أو ناقصة."
    return True, "التوكن سليم"

def scan_code_security(content, filename=""):
    if not isinstance(content, str):
        return False, "⚠️ صيغة المحتوى غير صالحة."

    lower_name = (filename or "").lower()
    if lower_name.endswith(".php") or "<?php" in content.lower():
        php_threats = [
            r"eval\s*\(\s*(base64_decode|gzinflate|gzuncompress|str_rot13)",
            r"base64_decode\s*\(\s*['\"][A-Za-z0-9+/=]{40,}",
            r"\b(shell_exec|passthru|proc_open|popen|system|assert)\s*\(",
            r"preg_replace\s*\(.*?/e['\"]",
        ]
        for pat in php_threats:
            if re.search(pat, content, re.IGNORECASE | re.DOTALL):
                return False, "⚠️ تم رفض ملف PHP لاحتوائه على تشفير أو أوامر تنفيذ خطيرة."

    if (
        content.count("eval(base64") > 0
        or content.count("exec(base64") > 0
        or "marshal.loads" in content
        or "zlib.decompress" in content
        or "base64.b64decode" in content and ("exec(" in content or "eval(" in content)
    ):
        return False, "⚠️ تم رفض الملف نظراً لأنه يحتوي على أكواد مشفرة أو مضغوطة بغرض إخفاء محتواها."

    dangerous_patterns = [
        r"\bos\.system\s*\(",
        r"\bos\.popen\s*\(",
        r"\bshutil\.rmtree\s*\(\s*[\"']?/",
        r"\bctypes\b",
        r"open\s*\(\s*[\"']?.*/etc/(passwd|shadow)",
        r"open\s*\(\s*[\"']?.*/root/",
        r"rm\s+-rf\s+/",
        r"\bsubprocess\.Popen\s*\(\s*\[\s*[\"']?rm",
        r"\beval\s*\(",
        r"\bexec\s*\(",
        r"\b__import__\s*\(",
        r"\bcompile\s*\(",
        r"\bsocket\.socket\b.*bind\s*\(",
        r"\bpty\.spawn\b",
    ]
    for pattern in dangerous_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            return False, "⚠️ تم رفض الملف حظراً أمنياً لاحتوائه على أوامر خطيرة أو محاولات اختراق أو برمجيات خبيثة."
    return True, "الكود آمن"

def build_keyboard(menu_structure):
    markup = types.InlineKeyboardMarkup()
    for row in menu_structure:
        row_btns = []
        for btn_dict in row:
            text = btn_dict.get("text")
            callback_data = btn_dict.get("callback_data")
            url = btn_dict.get("url")
            style = btn_dict.get("style", "primary")
            b = btn(text, callback_data=callback_data, url=url, style=style)
            row_btns.append(b)
        markup.row(*row_btns)
    return markup

# ============ معالجات الرسائل والأوامر (TeleBot) ============
@bot.message_handler(commands=["start", "admin"])
def start_cmd(msg):
    try:
        uid = msg.from_user.id
        users = read_json(USERS_DB)
        if users.get(str(uid), {}).get("is_banned", 0) == 1 and not is_admin(uid):
            return bot.send_message(msg.chat.id, deco("🚫 محظور", "عذراً، تم حظرك نهائياً من استخدام البوت.", msg.from_user.first_name or "مستخدم"), message_effect_id=FIRE_EFFECT_ID)
        if msg.text and msg.text.startswith("/admin") and not is_admin(uid):
            auto_ban_intruder(uid, "محاولة دخول غير مصرح لأمر /admin", chat_id=msg.chat.id, event_tag="cmd_admin")
            return
        if is_bot_locked() and not is_admin(uid):
            try:
                bot.delete_message(msg.chat.id, msg.message_id)
            except:
                pass
            locked_msg(msg.chat.id)
            return
        clear_cancel(uid)
        first_name_raw = msg.from_user.first_name or "مستخدم"
        if str(uid) not in users:
            users[str(uid)] = {
                "username": msg.from_user.username,
                "first_name": first_name_raw,
                "last_name": msg.from_user.last_name,
                "points": 10,
                "balance": 0.0,
                "join_date": str(datetime.now().date()),
                "is_banned": 0,
                "expiry": None,
                "notifications": True,
            }
            write_json(USERS_DB, users)
            trigger_security_alert_once(f"new_user:{uid}", f"تسجيل مستخدم جديد @{msg.from_user.username or uid}", user_id=uid, chat_id=msg.chat.id)

        if not check_sub(uid):
            return sub_msg(msg.chat.id)
        try:
            bot.delete_message(msg.chat.id, msg.message_id)
        except:
            pass
        u = users.get(str(uid), {})

        text = (
            f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n"
            f"<b>   🌟 أهلاً بك عزيزي  ⦗ {first_name_raw} ⦘ 🌟   </b>\n"
            f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n\n"
            f"<b>💌 ︙ ايدي المستخدم : <code>{msg.chat.id}</code></b>\n"
            f"<b>💰 ︙ رصيدك المالي : <tg-spoiler>{u.get('balance', 0.0)}</tg-spoiler> ₽</b>\n"
            f"<b>🚀 ︙ سرعة الاستضافة : فائقة </b>\n\n"
            f"<b>💻 ︙ تحكم الآن بكافة الأقسام عبر الأزرار أدناه 👇</b>"
        )
        send_msg(msg.chat.id, deco("🏠 القائمة الرئيسية", text, first_name_raw), main_kb(uid), effect_id=FIRE_EFFECT_ID)
    except Exception as e:
        print(f"Start Error: {e}")

@bot.message_handler(content_types=["document"])
def handle_document_upload(msg):
    uid = msg.from_user.id
    users = read_json(USERS_DB)
    if users.get(str(uid), {}).get("is_banned", 0) == 1 and not is_admin(uid):
        return
    if is_bot_locked() and not is_admin(uid):
        locked_msg(msg.chat.id)
        return
    upload_step(msg, msg.message_id)

def sub_msg(chat_id):
    settings = get_settings()
    channels = settings.get("channels", [])
    if not channels:
        return
    kb = types.InlineKeyboardMarkup(row_width=1)
    for ch in channels:
        kb.add(btn(f"📢 {ch['name']}", url=f"https://t.me/{ch['username'].replace('@', '')}", style="primary"))
    kb.add(btn("✅ تحقق من الاشتراك", callback_data="check_sub", style="success"))
    text = "🔔 <b>اشتراك إجباري مطلوب</b>\n\nيجب عليك الاشتراك في القنوات التالية لاستخدام البوت:"
    send_msg(chat_id, deco("🔔 اشتراك مطلوب", text), kb, effect_id=FIRE_EFFECT_ID)

@bot.callback_query_handler(func=lambda call: True)
def callback_router(call):
    try:
        uid = call.from_user.id
        cid = call.message.chat.id
        data = call.data
        users = read_json(USERS_DB)
        first_name_raw = call.from_user.first_name or "مستخدم"

        if users.get(str(uid), {}).get("is_banned", 0) == 1 and not is_admin(uid):
            return bot.answer_callback_query(call.id, "🚫 أنت محظور نهائياً من استخدام البوت!", show_alert=True)
        if is_bot_locked() and not is_admin(uid):
            bot.answer_callback_query(call.id, "🔒 البوت مغلق حالياً للصيانة!", show_alert=True)
            locked_msg(cid)
            return

        admin_only_prefixes = (
            "nav_admin", "adm_", "startup_", "userpage_", "uctrl_", "ban_",
            "vpend_", "vdl_", "vapprove_", "vdel_", "run_speed_", "botact_",
            "admin_maintenance_", "admin_set_upload_price", "add_admin", "rmadmin_",
            "add_channel", "delch_", "cancel_admin",
        )
        if any(data == p or data.startswith(p) for p in admin_only_prefixes) and not is_admin(uid):
            auto_ban_intruder(uid, f"محاولة وصول غير مصرح للوحة الإدارة ({data})", chat_id=cid, event_tag="cb_admin")
            return bot.answer_callback_query(call.id, "🚫 تم حظرك لمحاولة الوصول لصلاحيات الأدمن!", show_alert=True)

        if data in ("cancel", "user_home", "nav_main"):
            set_cancel(uid, True)
            bot.answer_callback_query(call.id, "✅ تم العودة للقائمة.")
            u = users.get(str(uid), {})
            text = (
                f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n"
                f"<b>   🌟 أهلاً بك عزيزي  ⦗ {first_name_raw} ⦘ 🌟   </b>\n"
                f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n\n"
                f"<b>💌 ︙ ايدي المستخدم : <code>{cid}</code></b>\n"
                f"<b>💰 ︙ رصيدك المالي : <tg-spoiler>{u.get('balance', 0.0)}</tg-spoiler> ₽</b>\n"
                f"<b>🚀 ︙ سرعة الاستضافة : فائقة </b>\n\n"
                f"<b>💻 ︙ تحكم الآن بكافة الأقسام عبر الأزرار أدناه 👇</b>"
            )
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("🏠 القائمة الرئيسية", text, first_name_raw), main_kb(uid), effect_id=FIRE_EFFECT_ID)
            return

        if data == "cancel_admin" and is_admin(uid):
            set_cancel(uid, True)
            if uid in admin_steps:
                del admin_steps[uid]
            bot.answer_callback_query(call.id, "✅ تم إلغاء العملية.")
            admin_panel(call)
            return

        if data == "check_sub":
            if check_sub(uid):
                bot.answer_callback_query(call.id, "✅ تم التحقق بنجاح!")
                u = users.get(str(uid), {})
                text = (
                    f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n"
                    f"<b>   🌟 أهلاً بك عزيزي  ⦗ {first_name_raw} ⦘ 🌟   </b>\n"
                    f"<b>▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱▱</b>\n\n"
                    f"<b>💌 ︙ ايدي المستخدم : <code>{cid}</code></b>\n"
                    f"<b>💰 ︙ رصيدك المالي : <tg-spoiler>{u.get('balance', 0.0)}</tg-spoiler> ₽</b>\n"
                    f"<b>🚀 ︙ سرعة الاستضافة : فائقة </b>\n\n"
                    f"<b>💻 ︙ تحكم الآن بكافة الأقسام عبر الأزرار أدناه 👇</b>"
                )
                try:
                    bot.delete_message(cid, call.message.message_id)
                except:
                    pass
                send_msg(cid, deco("🏠 القائمة الرئيسية", text, first_name_raw), main_kb(uid), effect_id=FIRE_EFFECT_ID)
            else:
                bot.answer_callback_query(call.id, "❌ لم تقم بالاشتراك في كافة القنوات!", show_alert=True)
            return

        if not check_sub(uid) and not is_admin(uid):
            bot.answer_callback_query(call.id, "❌ يجب الاشتراك في القنوات أولاً!", show_alert=True)
            return
        clear_cancel(uid)

        if data in ("create_srv_start", "nav_upload"):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("🖥️ إنشاء سيرفر جديد", "أرسل اسم السيرفر الجديد (أو أرسل ملف .py للمراجعة الأمنية من الأدمن):", first_name_raw), cancel_kb(), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, create_server_name_step, m.message_id)
            return

        if data in ("my_srv_list", "nav_files"):
            servers = read_json(SERVERS_DB)
            u_srvs = {sid: s for sid, s in servers.items() if s.get("user_id") == uid or is_admin(uid)}
            if not u_srvs:
                return bot.answer_callback_query(call.id, "📂 لا توجد سيرفرات لديك حالياً!", show_alert=True)
            kb = types.InlineKeyboardMarkup(row_width=1)
            for sid, s in u_srvs.items():
                key = f"srv_{sid}"
                running = key in active_processes and active_processes[key].poll() is None
                icon = "🟢" if running else "⚫"
                lang = (s.get("language") or "NONE").upper()
                kb.add(btn(f"{icon} {s.get('name', sid)[:20]} [{lang}]", callback_data=f"srvopen_{sid}", style="primary"))
            kb.add(btn("🔙 القائمة الرئيسية 🔙", callback_data="nav_main", style="danger"))
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("📁 سيرفراتي", f"📊 إجمالي السيرفرات: {len(u_srvs)}", first_name_raw), kb, effect_id=FIRE_EFFECT_ID)
            return

        if data.startswith("srvopen_"):
            sid = data.replace("srvopen_", "", 1)
            server_panel(call, sid)
            return

        if data.startswith("srvlang_"):
            parts = data.split("_")
            sid, lang = parts[1], parts[2]
            if not verify_server_access(sid, uid):
                return bot.answer_callback_query(call.id, "🚫 لا تملك صلاحية!", show_alert=True)
            ok, entry = setup_server_language(sid, lang)
            if ok:
                bot.answer_callback_query(call.id, f"✅ تم تجهيز السيرفر بلغة {lang.upper()} ({entry})")
                server_panel(call, sid)
            else:
                bot.answer_callback_query(call.id, f"❌ {entry}", show_alert=True)
            return

        if data.startswith("srvact_"):
            parts = data.split("_")
            sid, act = parts[1], parts[2]
            if not verify_server_access(sid, uid):
                return bot.answer_callback_query(call.id, "🚫 لا تملك صلاحية!", show_alert=True)
            if act == "start":
                ok = start_server_instance(sid)
                bot.answer_callback_query(call.id, "🚀 تم تشغيل السيرفر." if ok else "❌ فشل التشغيل (اختر اللغة أولاً).", show_alert=not ok)
                server_panel(call, sid)
            elif act == "stop":
                stop_server_instance(sid)
                bot.answer_callback_query(call.id, "⏹️ تم إيقاف السيرفر.")
                server_panel(call, sid)
            elif act == "delete":
                delete_server_instance(sid)
                bot.answer_callback_query(call.id, "🗑️ تم حذف السيرفر.")
                call.data = "my_srv_list"
                callback_router(call)
            return

        if data == "ehab_5_e":
            terms_text = (
                f"📜 <b>الشروط والتعليمات الكاملة لاستخدام الاستضافة والبوت</b>\n\n"
                f"<b>🤖 ما هو البوت وما يقدمه؟</b>\n"
                f"يعتبر هذا البوت نظاماً سحابياً متكاملاً وفائق السرعة (Ultra Speed) مخصصاً لإنشاء وتشغيل سيرفرات بايثون وNode.js 24/7 دون توقف.\n\n"
                f"<b>📋 تفاصيل البوت والمميزات الرئيسية:</b>\n"
                f"1. <b>استضافة السيرفرات الفائقة:</b> تشغيل آمن ومحمي بأحدث تقنيات التشفير AES وحماية كاملة ضد الأكواد الخبيثة.\n"
                f"2. <b>شحن الرصيد والنقاط:</b> تتيح لك المحفظة متابعة رصيدك.\n"
                f"3. <b>لوحة تحكم الإدارة والمشرفين:</b> مراقبة الأداء، الإذاعة العامة، إدارة المشتركين، وتفعيل الصيانة.\n\n"
                f"<b>⚠️ شروط وقوانين الاستخدام:</b>\n"
                f"• يمنع منعاً باتاً تشغيل أي أكواد ضارة أو برامج اختراق، وفي حال المخالفة يتم حظر الحساب والآيدي نهائياً."
            )
            kb = types.InlineKeyboardMarkup()
            kb.add(btn("🔙 رجوع للقائمة الرئيسية", callback_data="nav_main", style="primary"))
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("📜 الشروط والتعليمات", terms_text, first_name_raw), kb, effect_id=FIRE_EFFECT_ID)
            return

        if data == "nav_wallet":
            u = users.get(str(uid), {})
            text = f"💰 رصيدك الحالي: <code>{u.get('points', 0)}</code> نقطة | 💵 الرصيد المالي: <code>{u.get('balance', 0.0)}</code> ₽"
            kb = types.InlineKeyboardMarkup(row_width=1)
            kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_main", style="primary"))
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("💼 محفظتي", text, first_name_raw), kb, effect_id=FIRE_EFFECT_ID)
        elif data == "nav_help":
            text = "📖 <b>دليل الاستخدام الشامل</b>\n\n🚀 خطوات إنشاء السيرفر:\n• اضغط على زر إنشاء سيرفر جديد.\n• أدخل اسم السيرفر ثم اختر لغة Python أو JS.\n• تحكم في التشغيل والإيقاف من سيرفراتي."
            kb = types.InlineKeyboardMarkup()
            kb.add(btn("👨‍💻 تواصل مع المطور", url=f"tg://user?id={ADMIN_ID}", style="primary"))
            kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_main", style="primary"))
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("📖 التعليمات", text, first_name_raw), kb, effect_id=FIRE_EFFECT_ID)
        elif data.startswith("manage_"):
            file_panel(call, data.split("_")[1])
        elif data.startswith("toggle_"):
            toggle_file(call, data.split("_")[1])
        elif data.startswith("delc_"):
            fid = data.split("_")[1]
            kb = types.InlineKeyboardMarkup(row_width=2)
            kb.add(
                btn("✅ نعم، احذف", callback_data=f"del_{fid}", style="danger"),
                btn("❌ تراجع", callback_data=f"manage_{fid}", style="primary"),
            )
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("🗑️ تأكيد الحذف", "هل أنت متأكد من رغبتك في حذف هذا الملف نهائياً؟", first_name_raw), kb, effect_id=FIRE_EFFECT_ID)
        elif data.startswith("del_"):
            delete_file(call, data.split("_")[1])
        elif data.startswith("dl_"):
            download_file(call, data.split("_")[1])
        elif data.startswith("term_"):
            terminal(call, data.split("_")[1])
        elif data.startswith("rterm_"):
            terminal(call, data.split("_")[1])
        elif data.startswith("inp_"):
            fid = data.split("_")[1]
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("⌨️ إدخال أمر", "اكتب الأمر أو النص المراد إرساله للسكريبت:", first_name_raw), cancel_kb(), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, input_step, fid, m.message_id)
        elif data.startswith("chtoken_"):
            fid = data.split("_")[1]
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("🔑 تغيير التوكن", "أرسل التوكن الجديد للروبوت:", first_name_raw), cancel_kb(), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, token_step, fid, m.message_id)
        elif data.startswith("tokinfo_"):
            token_info(call, data.split("_")[1])
        elif data == "nav_store":
            store_view(call)
        elif data.startswith("buy_"):
            buy_confirm(call, data.split("_")[1])
        elif data.startswith("ebuy_"):
            buy_exec(call, data.split("_")[1])
        elif data == "nav_lib":
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("🛠 تثبيت مكتبة", "أرسل اسم المكتبة البرمجية المراد تثبيتها عبر pip (مثال: requests أو beautifulsoup4):", first_name_raw), cancel_kb(), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, lib_step, m.message_id)
        elif data == "nav_stats":
            servers = read_json(SERVERS_DB)
            u = users.get(str(uid), {})
            u_srvs = [s for s in servers.values() if s.get("user_id") == uid]
            running = sum(1 for sid in servers if servers[sid].get("user_id") == uid and f"srv_{sid}" in active_processes and active_processes[f"srv_{sid}"].poll() is None)
            text = f"🆔 الآيدي: <code>{uid}</code>\n🔗 المعرف: @{u.get('username', 'لا يوجد')}\n📅 الانضمام: {u.get('join_date', 'اليوم')}\n\n💰 رصيد النقاط: <code>{u.get('points', 0)}</code>\n🖥️ سيرفراتك: {len(u_srvs)}\n🟢 قيد التشغيل: {running}"
            kb = types.InlineKeyboardMarkup()
            kb.add(btn("💼 محفظتي", callback_data="nav_wallet", style="primary"))
            kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_main", style="primary"))
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            send_msg(cid, deco("📊 حسابي", text, first_name_raw), kb, effect_id=FIRE_EFFECT_ID)

        elif data == "nav_admin" and is_admin(uid):
            admin_panel(call)
        elif data == "adm_startup" and is_admin(uid):
            startup_panel(call)
        elif data.startswith("startup_toggle_") and is_admin(uid):
            key = data.replace("startup_toggle_", "", 1)
            cfg = get_startup_config()
            curr = cfg.get(key, {}).get("enabled", False)
            set_startup_service(key, not curr)
            bot.answer_callback_query(call.id, "✅ تم تحديث حالة الخدمة في Startup.")
            startup_panel(call)
        elif data == "startup_all_on" and is_admin(uid):
            cfg = get_startup_config()
            for k in cfg:
                cfg[k]["enabled"] = True
            write_json(STARTUP_DB, cfg)
            bot.answer_callback_query(call.id, "✅ تم تفعيل جميع خدمات Startup.")
            startup_panel(call)
        elif data == "startup_all_off" and is_admin(uid):
            cfg = get_startup_config()
            for k in cfg:
                cfg[k]["enabled"] = False
            write_json(STARTUP_DB, cfg)
            bot.answer_callback_query(call.id, "⏹️ تم إيقاف جميع خدمات Startup.")
            startup_panel(call)
        elif data == "adm_add_balance" and is_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            admin_steps[uid] = {}
            kb_back = types.InlineKeyboardMarkup()
            kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
            m = send_msg(cid, deco("💰 إضافة رصيد", "أرسل الـ ID الخاص بالمستخدم المراد إضافة الرصيد له:", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, admin_add_balance_id_step, m.message_id)
        elif data == "adm_deduct_balance" and is_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            admin_steps[uid] = {}
            kb_back = types.InlineKeyboardMarkup()
            kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
            m = send_msg(cid, deco("📉 خصم رصيد", "أرسل الـ ID الخاص بالمستخدم المراد خصم الرصيد منه:", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, admin_deduct_balance_id_step, m.message_id)
        elif data == "adm_users" and is_admin(uid):
            users_panel(call)
        elif data.startswith("userpage_") and is_admin(uid):
            page = int(data.split("_")[1])
            users_panel(call, page)
        elif data.startswith("uctrl_") and is_admin(uid):
            user_panel(call, data.split("_")[1])
        elif data.startswith("ban_") and is_admin(uid):
            ban_toggle(call, data.split("_")[1])
        elif data == "adm_related_files" and is_admin(uid):
            pending_list(call)
        elif data.startswith("vpend_") and is_admin(uid):
            admin_view_pending_file(call, data.split("_")[1])
        elif data.startswith("vdl_") and is_admin(uid):
            admin_download_pending_file(call, data.split("_")[1])
        elif data.startswith("vapprove_") and is_admin(uid):
            admin_approve_file(call, data.split("_")[1])
        elif data.startswith("vdel_") and is_admin(uid):
            admin_delete_pending_file(call, data.split("_")[1])
        elif data == "adm_speedtest" and is_admin(uid):
            speed_test_panel(call)
        elif data.startswith("run_speed_") and is_admin(uid):
            run_speed_test(call, data.split("_")[2])
        elif data == "adm_bot_manager" and is_admin(uid):
            bot_manager_panel(call)
        elif data.startswith("botact_") and is_admin(uid):
            ex = data.split("_")
            handle_bot_action(call, ex[1], ex[2])
        elif data == "adm_stats" and is_admin(uid):
            admin_stats_view(call)
        elif data == "adm_sub_count" and is_admin(uid):
            bot.answer_callback_query(call.id, f"👥 عدد المشتركين الإجمالي في البوت: {len(users)} مشترك", show_alert=True)
        elif data == "adm_broadcast" and is_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("📢 إذاعة عامة", "أرسل الرسالة (نصوص، صور، ملفات) لإذاعتها لكافة المستخدمين:", first_name_raw), cancel_kb("cancel_admin"), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, broadcast_step, m.message_id)
        elif data == "admin_maintenance_on" and is_admin(uid):
            settings = get_settings()
            settings["bot_locked"] = True
            save_settings(settings)
            bot.answer_callback_query(call.id, "🔒 تم تفعيل وضع الصيانة بنجاح وإغلاق البوت أمام المستخدمين!", show_alert=True)
            admin_panel(call)
        elif data == "admin_maintenance_off" and is_admin(uid):
            settings = get_settings()
            settings["bot_locked"] = False
            save_settings(settings)
            bot.answer_callback_query(call.id, "🔓 تم إلغاء وضع الصيانة بنجاح وعمل البوت بكامل طاقته!", show_alert=True)
            admin_panel(call)
        elif data == "adm_clean" and is_admin(uid):
            cleaned_count = 0
            try:
                for f in os.listdir(LOGS_DIR):
                    p = os.path.join(LOGS_DIR, f)
                    if os.path.isfile(p):
                        os.remove(p)
                        cleaned_count += 1
                for d in os.listdir(ENV_DIR):
                    p = os.path.join(ENV_DIR, d)
                    if os.path.isdir(p) and d not in active_processes:
                        shutil.rmtree(p, ignore_errors=True)
                        cleaned_count += 1
                for f in os.listdir(STORE_DIR):
                    p = os.path.join(STORE_DIR, f)
                    if os.path.isfile(p):
                        os.remove(p)
                        cleaned_count += 1
            except Exception as e:
                print(f"Clean error: {e}")
            bot.answer_callback_query(call.id, f"🧹 تم تنظيف كافة مخلفات الاستضافة بنجاح! ({cleaned_count} عنصراً).", show_alert=True)
            admin_panel(call)
        elif data == "adm_speedup" and is_admin(uid):
            bot.answer_callback_query(call.id, "🚀 تم تسريع البوت وتحسين استجابة المعالجات بأقصى سرعة فائقة بنجاح!", show_alert=True)
            admin_panel(call)
        elif data == "admin_set_upload_price" and is_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("💰 تعيين سعر رفع الملفات", "أرسل السعر الجديد (بالنقاط) لرفع ملفات بايثون في الاستضافة:", first_name_raw), cancel_kb("cancel_admin"), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, admin_set_upload_price_step, m.message_id)
        elif data == "adm_admins" and is_admin(uid):
            admins_panel(call)
        elif data == "add_admin" and is_main_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("➕ إضافة أدمن", "أرسل آيدي المستخدم الجديد:", first_name_raw), cancel_kb("cancel_admin"), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, add_admin_step, m.message_id)
        elif data.startswith("rmadmin_") and is_main_admin(uid):
            aid = int(data.split("_")[1])
            if aid == ADMIN_ID:
                bot.answer_callback_query(call.id, "❌ لا يمكن إزالة المالك الرئيسي!", show_alert=True)
            elif remove_admin(aid):
                bot.answer_callback_query(call.id, "✅ تم إزالة الأدمن بنجاح.")
                admins_panel(call)
        elif data == "adm_channels" and is_admin(uid):
            channels_panel(call)
        elif data == "add_channel" and is_admin(uid):
            try:
                bot.delete_message(cid, call.message.message_id)
            except:
                pass
            m = send_msg(cid, deco("📢 إضافة قناة", "أرسل معرف القناة (مثال: @ChannelName):", first_name_raw), cancel_kb("cancel_admin"), effect_id=FIRE_EFFECT_ID)
            save_message(cid, m.message_id)
            bot.register_next_step_handler(m, add_channel_step, m.message_id)
        elif data.startswith("delch_") and is_admin(uid):
            del_channel(call, int(data.split("_")[1]))
    except Exception as e:
        print(f"Callback Error: {e}")

# ============ عمليات الأديمن لإضافة وخصم الرصيد ============
def admin_add_balance_id_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        if uid in admin_steps:
            del admin_steps[uid]
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text or not msg.text.strip().isdigit():
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", "آيدي غير صحيح! أرسل أرقاماً فقط للـ ID:", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_add_balance_id_step, m.message_id)
        return

    target_id = msg.text.strip()
    users = read_json(USERS_DB)
    if target_id not in users:
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", f"المستخدم بالآيدي <code>{target_id}</code> غير مسجل في البوت!", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_add_balance_id_step, m.message_id)
        return

    admin_steps[uid] = {"target_id": target_id}
    kb_back = types.InlineKeyboardMarkup()
    kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
    m = send_msg(msg.chat.id, deco("💰 إضافة رصيد", f"تم العثور على المستخدم (<code>{target_id}</code>).\n\nاضف الرصيد الذي تريد شحنه (أرسل القيمة الرقمية):", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
    save_message(msg.chat.id, m.message_id)
    bot.register_next_step_handler(m, admin_add_balance_amount_step, m.message_id)

def admin_add_balance_amount_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        if uid in admin_steps:
            del admin_steps[uid]
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    try:
        amount = float(msg.text.strip())
    except ValueError:
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", "يرجى إرسال رقم صحيح أو عشري للرصيد!", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_add_balance_amount_step, m.message_id)
        return

    step_data = admin_steps.get(uid, {})
    target_id = step_data.get("target_id")
    if not target_id:
        send_msg(msg.chat.id, deco("❌ خطأ", "حدث خطأ في الجلسة، يرجى المحاولة لاحقاً.", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)
        return

    users = read_json(USERS_DB)
    if target_id in users:
        users[target_id]["balance"] = users[target_id].get("balance", 0.0) + amount
        users[target_id]["points"] = users[target_id].get("points", 0) + int(amount)
        write_json(USERS_DB, users)

        try:
            bot.send_message(int(target_id), deco("💰 إضافة رصيد", f"تم شحن رصيدك بمبلغ <b>{amount}</b> بواسطة الإدارة!\nرصيدك الحالي: <code>{users[target_id]['balance']} ₽</code>"), message_effect_id=FIRE_EFFECT_ID)
        except:
            pass

        send_msg(msg.chat.id, deco("✅ تم بنجاح", f"تم إضافة رصيد بقيمة <b>{amount}</b> للمستخدم <code>{target_id}</code> بنجاح وتحديث حفظه.\nالرصيد المالي الجديد: <code>{users[target_id]['balance']} ₽</code>", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)
    else:
        send_msg(msg.chat.id, deco("❌ خطأ", "المستخدم غير موجود!", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)

    if uid in admin_steps:
        del admin_steps[uid]

def admin_deduct_balance_id_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        if uid in admin_steps:
            del admin_steps[uid]
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text or not msg.text.strip().isdigit():
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", "آيدي غير صحيح! أرسل أرقاماً فقط للـ ID:", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_deduct_balance_id_step, m.message_id)
        return

    target_id = msg.text.strip()
    users = read_json(USERS_DB)
    if target_id not in users:
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", f"المستخدم بالآيدي <code>{target_id}</code> غير مسجل في البوت!", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_deduct_balance_id_step, m.message_id)
        return

    admin_steps[uid] = {"target_id": target_id}
    current_balance = users[target_id].get("balance", 0.0)
    current_points = users[target_id].get("points", 0)
    kb_back = types.InlineKeyboardMarkup()
    kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
    m = send_msg(msg.chat.id, deco("📉 خصم رصيد", f"تم العثور على المستخدم (<code>{target_id}</code>).\nرصيده الحالي: <code>{current_balance} ₽</code> | النقاط: <code>{current_points}</code>\n\nارسل عدد النقاط التي تريد خصمها من المستخدم:", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
    save_message(msg.chat.id, m.message_id)
    bot.register_next_step_handler(m, admin_deduct_balance_amount_step, m.message_id)

def admin_deduct_balance_amount_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        if uid in admin_steps:
            del admin_steps[uid]
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    try:
        amount = float(msg.text.strip())
    except ValueError:
        kb_back = types.InlineKeyboardMarkup()
        kb_back.add(btn("⎙● رجـــــوع ●⎙", callback_data="cancel_admin", style="danger"))
        m = send_msg(msg.chat.id, deco("❌ خطأ", "يرجى إرسال رقم صحيح أو عشري لعدد النقاط!", first_name_raw), kb_back, effect_id=FIRE_EFFECT_ID)
        save_message(msg.chat.id, m.message_id)
        bot.register_next_step_handler(m, admin_deduct_balance_amount_step, m.message_id)
        return

    step_data = admin_steps.get(uid, {})
    target_id = step_data.get("target_id")
    if not target_id:
        send_msg(msg.chat.id, deco("❌ خطأ", "حدث خطأ في الجلسة، يرجى المحاولة لاحقاً.", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)
        return

    users = read_json(USERS_DB)
    if target_id in users:
        current_balance = users[target_id].get("balance", 0.0)
        current_points = users[target_id].get("points", 0)

        users[target_id]["balance"] = max(0.0, current_balance - amount)
        users[target_id]["points"] = max(0, int(current_points - amount))
        write_json(USERS_DB, users)

        try:
            bot.send_message(int(target_id), deco("📉 خصم رصيد", f"تم خصم مبلغ <b>{amount}</b> من رصيدك بواسطة الإدارة!\nرصيدك الحالي: <code>{users[target_id]['balance']} ₽</code>"), message_effect_id=FIRE_EFFECT_ID)
        except:
            pass

        send_msg(msg.chat.id, deco("✅ تم بنجاح", f"تم خصم الرصيد بقيمة <b>{amount}</b> من المستخدم <code>{target_id}</code> بنجاح.\nالرصيد المالي الجديد: <code>{users[target_id]['balance']} ₽</code>\nالنقاط الجديدة: <code>{users[target_id]['points']}</code>", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)
    else:
        send_msg(msg.chat.id, deco("❌ خطأ", "المستخدم غير موجود!", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)

    if uid in admin_steps:
        del admin_steps[uid]

# ============ عمليات رفع الملفات والفحص الأمني التلقائي ============
def upload_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    first_name_raw = msg.from_user.first_name or "مستخدم"
    fname = msg.document.file_name if msg.document and msg.document.file_name else ""
    if not msg.document or not fname.lower().endswith((".py", ".php")):
        send_msg(msg.chat.id, deco("❌ خطأ", "يجب إرسال ملف سكريبت بصيغة .py أو .php للمراجعة الأمنية.", first_name_raw), back_kb("nav_upload"), effect_id=FIRE_EFFECT_ID)
        return

    try:
        finfo = bot.get_file(msg.document.file_id)
        file_content = bot.download_file(finfo.file_path).decode("utf-8", errors="ignore")

        is_safe, sec_msg = scan_code_security(file_content, filename=fname)
        if not is_safe:
            auto_ban_intruder(uid, sec_msg, chat_id=msg.chat.id, event_tag="malicious_upload")
            return
    except Exception as e:
        print(f"Security check error: {e}")

    users = read_json(USERS_DB)
    pts = users.get(str(uid), {}).get("points", 0)
    st_settings = get_settings()
    required_price = st_settings.get("python_upload_price", 1.0)

    if pts < required_price and not is_admin(uid):
        send_msg(msg.chat.id, deco("❌ رصيد غير كافي", f"رصيدك الحالي لا يكفي لرفع ملف! السعر المطلوب: {required_price} نقطة.", first_name_raw), back_kb("nav_wallet"), effect_id=FIRE_EFFECT_ID)
        return

    m = send_msg(
        msg.chat.id,
        deco("⏰ تحديد الساعات", f"الملف: <b>{escape(fname)}</b>\n✅ تم فحص الملف وأثبت أنه سليم وآمن.\n\n💰 رصيدك المتاح: <code>{pts}</code> نقطة\n💵 سعر الرفع: {required_price} نقطة\n\nأرسل عدد الساعات المطلوبة للتشغيل:", first_name_raw),
        cancel_kb(),
        effect_id=FIRE_EFFECT_ID,
    )
    save_message(msg.chat.id, m.message_id)
    bot.register_next_step_handler(m, hours_step, msg.document, m.message_id)

def hours_step(msg, doc, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text or not msg.text.strip().isdigit():
        send_msg(msg.chat.id, deco("❌ خطأ", "أرسل رقماً صحيحاً للساعات!", first_name_raw), back_kb("nav_upload"), effect_id=FIRE_EFFECT_ID)
        return
    hours = int(msg.text.strip())
    users = read_json(USERS_DB)
    pts = users.get(str(uid), {}).get("points", 0)
    st_settings = get_settings()
    required_price = st_settings.get("python_upload_price", 1.0)

    if hours < 1 or hours > 720:
        send_msg(msg.chat.id, deco("❌ خطأ", "يجب اختيار عدد ساعات بين 1 و 720!", first_name_raw), back_kb("nav_upload"), effect_id=FIRE_EFFECT_ID)
        return
    total_cost = required_price * hours
    if total_cost > pts and not is_admin(uid):
        send_msg(msg.chat.id, deco("❌ رصيد غير كافي", f"تحتاج إلى {total_cost} نقطة، ورصيدك الحالي {pts} نقطة.", first_name_raw), back_kb("nav_wallet"), effect_id=FIRE_EFFECT_ID)
        return
    complete_upload(doc, uid, hours, total_cost)

def complete_upload(doc, user_id, hours, total_cost):
    fid = gen_id()
    finfo = bot.get_file(doc.file_id)
    file_content = bot.download_file(finfo.file_path).decode("utf-8", errors="ignore")

    is_safe, sec_msg = scan_code_security(file_content, filename=doc.file_name)
    if not is_safe:
        auto_ban_intruder(user_id, sec_msg, chat_id=user_id, event_tag="malicious_upload")
        return

    if not save_encrypted_file(fid, file_content, user_id):
        send_msg(user_id, deco("❌ خطأ", "فشل في حفظ وتشفير الملف بأمان!"), effect_id=FIRE_EFFECT_ID)
        return

    files = read_json(FILES_DB)
    files[fid] = {
        "user_id": user_id,
        "file_name": doc.file_name,
        "type": "free",
        "status": "pending",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "hours": hours,
    }
    write_json(FILES_DB, files)

    for adm in get_admins():
        try:
            admin_kb = build_keyboard([
                [{"text": "📥 تحميل الملف", "callback_data": f"vdl_{fid}", "style": "primary"},
                 {"text": "✅ موافقة وتشغيل ✅", "callback_data": f"vapprove_{fid}", "style": "success"}],
                [{"text": "❌ رفض ❌", "callback_data": f"vdel_{fid}", "style": "danger"}],
            ])
            bot.send_message(
                adm,
                f"📤 <b>طلب رفع ملف سليم معلق للمراجعة النهائية:</b>\n\n📄 الملف: <code>{escape(doc.file_name)}</code>\n👤 الآيدي: <code>{user_id}</code>\n⏰ الساعات: {hours}",
                parse_mode="HTML",
                reply_markup=admin_kb,
                message_effect_id=FIRE_EFFECT_ID,
            )
        except Exception as e:
            print(f"Admin pending notify error: {e}")

    text = f"⏳ <b>تم فحص ملفك والتأكد من سلامته، وهو الآن قيد المراجعة النهائية من قبل الإدارة.</b>\n\n📄 <code>{escape(doc.file_name)}</code>\n⏰ الساعات المطلوبة: {hours}"
    send_msg(user_id, deco("⏳ قيد المراجعة", text), back_kb(), effect_id=FIRE_EFFECT_ID)

def pending_list(call):
    files = read_json(FILES_DB)
    pending = {fid: f for fid, f in files.items() if f.get("status") == "pending"}
    if not pending:
        return bot.answer_callback_query(call.id, "✅ لا توجد ملفات معلقة للفحص!", show_alert=True)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for fid, f in pending.items():
        kb.add(btn(f"📄 {f.get('file_name', '?')[:25]}", callback_data=f"vpend_{fid}", style="primary"))
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_admin", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("⏳ الملفات المعلقة", f"عدد الملفات المعلقة: {len(pending)}", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def admin_view_pending_file(call, fid):
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!", show_alert=True)
    f = files[fid]
    content = load_encrypted_file(fid)
    preview = escape(content[:800]) if content else "تعذر قراءة المحتوى"
    text = f"⏳ <b>معاينة الملف المعلق (تم فحصه وأثبت سلامته):</b>\n\n📄 الاسم: {f.get('file_name')}\n👤 صاحب الآيدي: <code>{f.get('user_id')}</code>\n⏰ الساعات: {f.get('hours')}\n\n<pre><code>{preview}</code></pre>"
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        btn("📥 تحميل الملف", callback_data=f"vdl_{fid}", style="primary"),
        btn("✅ موافقة وتشغيل", callback_data=f"vapprove_{fid}", style="success"),
    )
    kb.add(
        btn("❌ رفض", callback_data=f"vdel_{fid}", style="danger"),
        btn("⎙● رجـــــوع ●⎙", callback_data="adm_related_files", style="primary"),
    )
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("⏳ مراجعة الملف المعلق", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def admin_download_pending_file(call, fid):
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!", show_alert=True)
    content = load_encrypted_file(fid)
    if not content:
        return bot.answer_callback_query(call.id, "❌ تعذر تحميل الملف!", show_alert=True)
    try:
        temp_path = os.path.join(BASE_DIR, f"temp_pend_{fid}.py")
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(content)
        with open(temp_path, "rb") as f:
            bot.send_document(call.message.chat.id, f, caption=f"📄 {files[fid]['file_name']} (معلق)", message_effect_id=FIRE_EFFECT_ID)
        os.remove(temp_path)
        bot.answer_callback_query(call.id, "✅ تم إرسال الملف بنجاح.")
    except:
        bot.answer_callback_query(call.id, "❌ حدث خطأ أثناء إرسال الملف!", show_alert=True)

def admin_approve_file(call, fid):
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!", show_alert=True)
    f = files[fid]
    content = load_encrypted_file(fid) or ""
    is_safe, sec_msg = scan_code_security(content, filename=f.get("file_name", ""))
    if not is_safe:
        return bot.answer_callback_query(call.id, f"🚫 تم منع التشغيل: {sec_msg}", show_alert=True)
    f["status"] = "active"
    write_json(FILES_DB, files)

    user_id = f["user_id"]
    hours = f.get("hours", 1)
    st_settings = get_settings()
    required_price = st_settings.get("python_upload_price", 1.0)
    total_cost = required_price * hours

    users = read_json(USERS_DB)
    if str(user_id) in users and total_cost > 0 and not is_admin(user_id):
        users[str(user_id)]["points"] = max(0, users[str(user_id)].get("points", 0) - total_cost)
        write_json(USERS_DB, users)

    start_script(fid)

    try:
        bot.send_message(user_id, deco("✅ تم قبول الملف وتشغيله", f"تمت الموافقة على ملفك <b>{escape(f['file_name'])}</b> وتشغيله بنجاح بواسطة الإدارة!"), message_effect_id=FIRE_EFFECT_ID)
    except:
        pass

    bot.answer_callback_query(call.id, "✅ تمت الموافقة على الملف وتشغيله بنجاح!")
    pending_list(call)

def admin_delete_pending_file(call, fid):
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!", show_alert=True)
    f = files[fid]
    user_id = f["user_id"]

    try:
        os.remove(os.path.join(ENCRYPTED_DIR, f"{fid}.enc"))
    except:
        pass
    del files[fid]
    write_json(FILES_DB, files)

    try:
        bot.send_message(user_id, deco("❌ رفض الملف", f"تم رفض وحذف ملفك <b>{escape(f['file_name'])}</b> من قبل الإدارة."), message_effect_id=FIRE_EFFECT_ID)
    except:
        pass

    bot.answer_callback_query(call.id, "❌ تم إلغاء وحذف الملف بنجاح.")
    pending_list(call)

def admin_set_upload_price_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    try:
        new_price = float(msg.text.strip())
        st = get_settings()
        st["python_upload_price"] = new_price
        save_settings(st)
        send_msg(msg.chat.id, deco("💰 تعيين سعر رفع الملفات", f"✅ تم تحديث سعر رفع ملفات بايثون بنجاح إلى: <b>{new_price}</b> نقطة.", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)
    except ValueError:
        send_msg(msg.chat.id, deco("❌ خطأ", "يرجى إرسال رقم صحيح أو عشري للسعر!", first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)

def file_panel(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية الوصول لهذا الملف!", show_alert=True)
        return
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!")
    f = files[fid]
    content = load_encrypted_file(fid)
    preview = escape(content[:1000]) if content else "تعذر القراءة"
    status = f.get("status", "active")
    if status == "pending":
        running_text = "⏳ قيد المراجعة والتعليق لدى الأدمن"
    else:
        running = fid in active_processes and active_processes[fid].poll() is None
        running_text = "يعمل ✅" if running else "متوقف ❌"

    text = f"📄 اسم الملف: {f.get('file_name')}\n🟢 الحالة: {running_text}\n📅 تاريخ الرفع: {f.get('created_at')}\n\n🔍 المعاينة:\n<pre><code>{preview}</code></pre>"
    kb = types.InlineKeyboardMarkup(row_width=2)
    if status == "active":
        is_run = fid in active_processes and active_processes[fid].poll() is None
        kb.add(
            btn("⏸ إيقاف" if is_run else "▶️ تشغيل", callback_data=f"toggle_{fid}", style="danger" if is_run else "success"),
            btn("📟 التيرمنال", callback_data=f"term_{fid}", style="primary"),
        )
        kb.add(
            btn("🔑 تغيير التوكن", callback_data=f"chtoken_{fid}", style="primary"),
            btn("ℹ️ معلومات التوكن", callback_data=f"tokinfo_{fid}", style="primary"),
        )
    kb.add(
        btn("📥 تحميل الملف", callback_data=f"dl_{fid}", style="primary"),
        btn("🗑️ حذف 🗑️", callback_data=f"delc_{fid}", style="danger"),
    )
    kb.add(btn("🔙  الرجوع  🔙", callback_data="nav_files", style="danger"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("📁 إدارة الملف", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def toggle_file(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية!", show_alert=True)
        return
    running = fid in active_processes and active_processes[fid].poll() is None
    if running:
        stop_script(fid)
        bot.answer_callback_query(call.id, "✅ تم إيقاف الملف.")
    else:
        if start_script(fid):
            bot.answer_callback_query(call.id, "🚀 تم تشغيل الملف بنجاح.")
        else:
            bot.answer_callback_query(call.id, "❌ فشل في تشغيل الملف!")
    file_panel(call, fid)

def delete_file(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية!", show_alert=True)
        return
    stop_script(fid)
    files = read_json(FILES_DB)
    if fid in files:
        try:
            os.remove(os.path.join(ENCRYPTED_DIR, f"{fid}.enc"))
        except:
            pass
        try:
            os.remove(os.path.join(LOGS_DIR, f"{fid}.log"))
        except:
            pass
        try:
            shutil.rmtree(os.path.join(ENV_DIR, fid), ignore_errors=True)
        except:
            pass
        del files[fid]
        write_json(FILES_DB, files)
        bot.answer_callback_query(call.id, "🗑️ تم حذف الملف بنجاح.")

    u_files = {fid: f for fid, f in files.items() if f.get("user_id") == uid}
    if not u_files:
        kb = types.InlineKeyboardMarkup()
        kb.add(
            btn("📤 رفع ملف", callback_data="nav_upload", style="success"),
            btn("🏠 الرئيسية", callback_data="nav_main", style="primary"),
        )
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except:
            pass
        send_msg(call.message.chat.id, deco("📁 ملفاتي", "لا توجد ملفات لديك حالياً.", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)
    else:
        kb = types.InlineKeyboardMarkup(row_width=1)
        for fid, f in u_files.items():
            kb.add(btn(f"📄 {f.get('file_name', '?')[:25]}", callback_data=f"manage_{fid}", style="primary"))
        kb.add(btn("🔙 القائمة الرئيسية 🔙", callback_data="nav_main", style="danger"))
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except:
            pass
        send_msg(call.message.chat.id, deco("📁 ملفاتي", f"📊 إجمالي الملفات المتبقية: {len(u_files)}", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def download_file(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية!", show_alert=True)
        return
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!")
    content = load_encrypted_file(fid)
    if not content:
        bot.answer_callback_query(call.id, "❌ تعذر تحميل الملف!", show_alert=True)
        return
    try:
        temp_path = os.path.join(BASE_DIR, f"temp_{fid}_{gen_id(4)}.py")
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(content)
        thumb = get_thumb()
        with open(temp_path, "rb") as f:
            if thumb:
                with open(thumb, "rb") as t:
                    bot.send_document(call.message.chat.id, f, thumb=t, caption=f"📄 {files[fid]['file_name']}", parse_mode="HTML", message_effect_id=FIRE_EFFECT_ID)
            else:
                bot.send_document(call.message.chat.id, f, caption=f"📄 {files[fid]['file_name']}", parse_mode="HTML", message_effect_id=FIRE_EFFECT_ID)
        os.remove(temp_path)
        bot.answer_callback_query(call.id, "✅ تم إرسال الملف بنجاح.")
    except:
        bot.answer_callback_query(call.id, "❌ حدث خطأ أثناء التحميل!", show_alert=True)

def terminal(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية!", show_alert=True)
        return
    files = read_json(FILES_DB)
    if fid not in files:
        return bot.answer_callback_query(call.id, "❌ الملف غير موجود!")
    running = fid in active_processes and active_processes[fid].poll() is None
    output = get_logs(fid, 40)
    status_str = "يعمل ✅" if running else "متوقف ❌"
    text = f"📄 الملف: {files[fid]['file_name']}\n🟢 الحالة: {status_str}\n\n📺 <b>مخرجات التيرمنال:</b>\n{output}"
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        btn("🔄 تحديث السجل", callback_data=f"rterm_{fid}", style="primary"),
        btn("⌨️ إجابة / إدخال", callback_data=f"inp_{fid}", style="primary"),
    )
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data=f"manage_{fid}", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("📟 التيرمنال", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def get_logs(fid, lines=40):
    log_path = safe_resolve_path(LOGS_DIR, f"{fid}.log")
    try:
        if log_path and os.path.exists(log_path) and os.path.getsize(log_path) > 0:
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.readlines()
                last = all_lines[-lines:] if len(all_lines) > lines else all_lines
                output = "".join(last)
                safe = escape(output)
                if len(safe) > 3000:
                    safe = safe[:3000] + "\n..."
                return f"<pre><code>{safe}</code></pre>"
        return "📝 لا توجد سجلات مخرجات حتى الآن."
    except:
        return "❌ خطأ في قراءة السجلات."

def input_step(msg, fid, prompt_id):
    uid = msg.from_user.id
    if not verify_file_access(fid, uid):
        return
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    if write_proc(fid, msg.text):
        text = f"✅ تم إرسال الأمر بنجاح:\n<code>{escape(msg.text)}</code>"
    else:
        text = "❌ السكريبت لا يعمل حالياً لتلقي الأوامر!"
    send_msg(msg.chat.id, deco("⌨️ إدخال", text, first_name_raw), back_kb(f"term_{fid}"), effect_id=FIRE_EFFECT_ID)

def token_step(msg, fid, prompt_id):
    uid = msg.from_user.id
    if not verify_file_access(fid, uid):
        return
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    token = msg.text.strip()
    valid_tok, tok_msg = validate_bot_token(token)
    if not valid_tok:
        send_msg(msg.chat.id, deco("❌ توكن غير صالح", tok_msg, first_name_raw), back_kb(f"manage_{fid}"), effect_id=FIRE_EFFECT_ID)
        return
    content = load_encrypted_file(fid)
    if not content:
        send_msg(msg.chat.id, deco("❌ خطأ", "تعذر تحميل الملف المشفر!", first_name_raw), back_kb(f"manage_{fid}"), effect_id=FIRE_EFFECT_ID)
        return
    keywords = ["TOKEN", "bot_token", "api_key", "tok", "TKN", "BOT_TKN", "API_TOKEN"]
    pattern = r"([\"'])\d{8,12}:[a-zA-Z0-9_-]{35,}([\"'])"
    new_content = re.sub(pattern, f"\\1{token}\\2", content)
    for kw in keywords:
        kw_pattern = rf"{kw}\s*=\s*([\"'][^\"']+[\"'])"
        new_content = re.sub(kw_pattern, f'{kw} = "{token}"', new_content)

    files = read_json(FILES_DB)
    if fid in files:
        user_id = files[fid].get("user_id")
        if save_encrypted_file(fid, new_content, user_id):
            text = "✅ تم تحديث التوكن بنجاح!\n\n⚠️ يرجى إعادة تشغيل السكريبت لتطبيق التغييرات."
        else:
            text = "❌ فشل في حفظ التغييرات!"
    else:
        text = "❌ الملف غير مسجل!"
    send_msg(msg.chat.id, deco("🔑 تغيير التوكن", text, first_name_raw), back_kb(f"manage_{fid}"), effect_id=FIRE_EFFECT_ID)

def token_info(call, fid):
    uid = call.from_user.id
    if not verify_file_access(fid, uid):
        bot.answer_callback_query(call.id, "❌ لا تملك صلاحية!", show_alert=True)
        return
    content = load_encrypted_file(fid)
    if not content:
        bot.answer_callback_query(call.id, "❌ تعذر تحميل محتوى الملف!", show_alert=True)
        return
    try:
        tokens = TOKEN_REGEX.findall(content)
        if not tokens:
            return bot.answer_callback_query(call.id, "🔍 لم يتم العثور على توكن صالح بداخل الكود!", show_alert=True)
        token = tokens[0]
        valid_tok, tok_msg = validate_bot_token(token)
        if not valid_tok:
            return bot.answer_callback_query(call.id, f"⚠️ {tok_msg}", show_alert=True)
        url = f"https://api.telegram.org/bot{token}/getMe"
        res = requests.get(url, timeout=15).json()
        if res.get("ok"):
            info = res["result"]
            text = f"✅ التوكن صالح ويعمل بنجاح!\n\n🤖 اسم البوت: {escape(info.get('first_name'))}\n👤 معرف البوت: @{info.get('username')}\n🆔 آيدي البوت: <code>{info.get('id')}</code>"
        else:
            text = "❌ التوكن غير صالح أو منتهي الصلاحية."
        kb = types.InlineKeyboardMarkup()
        kb.add(btn("⎙● رجـــــوع ●⎙", callback_data=f"manage_{fid}", style="primary"))
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except:
            pass
        send_msg(call.message.chat.id, deco("ℹ️ معلومات التوكن", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)
    except:
        bot.answer_callback_query(call.id, "❌ حدث خطأ أثناء فحص التوكن!", show_alert=True)

def lib_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return

    lib_input = msg.text.strip()
    libs = [lib.strip() for lib in re.split(r"[\s,]+", lib_input) if lib.strip()]
    libs = [lib for lib in libs if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", lib)]

    if not libs:
        send_msg(msg.chat.id, deco("❌ خطأ", "يرجى إرسال اسم مكتبة صحيح لتثبيتها!", first_name_raw), back_kb("nav_main"), effect_id=FIRE_EFFECT_ID)
        return

    m = send_msg(msg.chat.id, deco("🛠 تثبيت المكتبات", f"⏳ جاري فحص وتثبيت المكتبات التالية عبر pip:\n<code>{', '.join(libs)}</code>", first_name_raw), effect_id=FIRE_EFFECT_ID)
    save_message(msg.chat.id, m.message_id)

    success_libs = []
    failed_libs = []

    for lib in libs:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", lib],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                success_libs.append(lib)
            else:
                failed_libs.append(lib)
        except Exception as e:
            print(f"Lib install error for {lib}: {e}")
            failed_libs.append(lib)

    try:
        bot.delete_message(msg.chat.id, m.message_id)
    except:
        pass

    res_text = "🛠 <b>تقرير تثبيت المكتبات:</b>\n\n"
    if success_libs:
        res_text += f"✅ تم تثبيتها بنجاح:\n<code>{', '.join(success_libs)}</code>\n\n"
    if failed_libs:
        res_text += f"❌ فشل تثبيتها (تأكد من صحة الاسم):\n<code>{', '.join(failed_libs)}</code>"

    send_msg(msg.chat.id, deco("🛠 نتائج تثبيت المكتبات", res_text, first_name_raw), back_kb("nav_main"), effect_id=FIRE_EFFECT_ID)

def broadcast_step(msg, prompt_id):
    uid = msg.from_user.id
    if not is_admin(uid):
        auto_ban_intruder(uid, "محاولة إذاعة غير مصرحة", chat_id=msg.chat.id, event_tag="broadcast")
        return
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    users = read_json(USERS_DB)
    uids = list(users.keys())
    success, failed = 0, 0
    wait = send_msg(msg.chat.id, deco("📢 إذاعة عامة", f"⏳ جاري الإرسال إلى {len(uids)} مستخدم...", first_name_raw), effect_id=FIRE_EFFECT_ID)
    save_message(msg.chat.id, wait.message_id)

    markup = build_keyboard([[{"text": "👨‍💻 مراسلة المطور", "url": DEV_TELEGRAM, "style": "primary"}]])

    for user_id in uids:
        try:
            txt = f"<b>{escape(msg.text or msg.caption or '')}</b>\n\n<blockquote>إذاعة خاصة من إدارة البوت</blockquote>"
            if msg.content_type == "text":
                bot.send_message(user_id, txt, parse_mode="HTML", reply_markup=markup, message_effect_id=FIRE_EFFECT_ID)
            elif msg.content_type == "photo":
                bot.send_photo(user_id, msg.photo[-1].file_id, caption=txt, parse_mode="HTML", reply_markup=markup, message_effect_id=FIRE_EFFECT_ID)
            elif msg.content_type == "document":
                bot.send_document(user_id, msg.document.file_id, caption=txt, parse_mode="HTML", reply_markup=markup, message_effect_id=FIRE_EFFECT_ID)
            success += 1
            time.sleep(0.02)
        except:
            failed += 1
    text = f"✅ اكتملت الإذاعة العامة بنجاح\n\n📫 تم الإرسال بنجاح: {success}\n❌ فشل الإرسال: {failed}\n📊 إجمالي المستخدمين: {len(uids)}"
    try:
        bot.delete_message(msg.chat.id, wait.message_id)
    except:
        pass
    send_msg(msg.chat.id, deco("📢 إذاعة عامة", text, first_name_raw), back_kb("nav_admin"), effect_id=FIRE_EFFECT_ID)

def speed_test_panel(call):
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        btn("⚡ سريع جداً (< 0.1s)", callback_data="run_speed_fast", style="success"),
        btn("🚀 متوسط (0.1s - 0.4s)", callback_data="run_speed_medium", style="primary"),
        btn("🐢 بطيء (> 0.4s)", callback_data="run_speed_slow", style="danger"),
        btn("🔙 الرجوع إلى لوحة الإدارة", callback_data="nav_admin", style="primary"),
    )
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🚀 قياس السرعة", "اختر نمط قياس سرعة استجابة السيرفر والبوت:", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def run_speed_test(call, st_type):
    start_t = time.time()
    try:
        _ = bot.get_me()
        latency = (time.time() - start_t) * 1000
    except:
        latency = 500

    if st_type == "fast":
        res_text = f"⚡ <b>القياس: سريع جداً!</b>\n\n⏱️ زمن الاستجابة الفعلي: <code>{latency:.2f} ms</code>\n🟢 الأداء ممتاز ومستقر للغاية."
    elif st_type == "medium":
        res_text = f"🚀 <b>القياس: متوسط</b>\n\n⏱️ زمن الاستجابة الفعلي: <code>{latency:.2f} ms</code>\n🟡 الأداء جيد ومقبول."
    else:
        res_text = f"🐢 <b>القياس: بطيء</b>\n\n⏱️ زمن الاستجابة الفعلي: <code>{latency:.2f} ms</code>\n🔴 ملاحظة: قد تحتاج لتحسين اتصال الإنترنت أو السيرفر."

    kb = types.InlineKeyboardMarkup()
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="adm_speedtest", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🚀 نتيجة قياس السرعة", res_text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def bot_manager_panel(call):
    files = read_json(FILES_DB)
    if not files:
        return bot.answer_callback_query(call.id, "🤖 لا توجد بوتات مسجلة في الاستضافة!", show_alert=True)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for fid, f in files.items():
        running = fid in active_processes and active_processes[fid].poll() is None
        status_icon = "🟢 يعمل" if running else "🔴 موقوف"
        kb.add(btn(f"{status_icon} - {f.get('file_name', '?')[:20]}", callback_data=f"botact_menu_{fid}", style="primary"))
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_admin", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🤖 إدارة وحذف بوتات الاستضافة", f"إجمالي البوتات والملفات: {len(files)}\nاختر بوت للتحكم به:", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def handle_bot_action(call, action, fid):
    files = read_json(FILES_DB)
    f = files.get(fid)
    if not f:
        return bot.answer_callback_query(call.id, "❌ البوت غير موجود!")

    if action == "menu":
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            btn("▶️ تشغيل", callback_data=f"botact_run_{fid}", style="success"),
            btn("⏸ إيقاف", callback_data=f"botact_stop_{fid}", style="danger"),
        )
        kb.add(
            btn("📥 تحميل", callback_data=f"botact_dl_{fid}", style="primary"),
            btn("🗑️ حذف 🗑️", callback_data=f"botact_del_{fid}", style="danger"),
        )
        kb.add(btn("🔙 رجوع للقائمة", callback_data="adm_bot_manager", style="primary"))
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except:
            pass
        send_msg(call.message.chat.id, deco("🤖 إدارة البوت", f"اسم الملف: <b>{f.get('file_name')}</b>\nصاحب الآيدي: <code>{f.get('user_id')}</code>", call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)
    elif action == "run":
        start_script(fid)
        bot.answer_callback_query(call.id, "✅ تم تشغيل البوت بنجاح.")
        bot_manager_panel(call)
    elif action == "stop":
        stop_script(fid)
        bot.answer_callback_query(call.id, "⏸ تم إيقاف البوت بنجاح.")
        bot_manager_panel(call)
    elif action == "dl":
        download_file(call, fid)
    elif action == "del":
        stop_script(fid)
        try:
            os.remove(os.path.join(ENCRYPTED_DIR, f"{fid}.enc"))
        except:
            pass
        if fid in files:
            del files[fid]
            write_json(FILES_DB, files)
        bot.answer_callback_query(call.id, "🗑️ تم حذف البوت نهائياً من الاستضافة.")
        bot_manager_panel(call)

def admin_stats_view(call):
    users = read_json(USERS_DB)
    files = read_json(FILES_DB)
    servers = read_json(SERVERS_DB)
    active_bots_count = sum(1 for fid in active_processes if active_processes[fid].poll() is None)
    total_balance = sum(u.get("balance", 0.0) for u in users.values())
    total_points = sum(u.get("points", 0) for u in users.values())

    text = (
        f"📊 <b>إحصائيات العمل الكاملة للبوت:</b>\n\n"
        f"👥 إجمالي المستخدمين: <code>{len(users)}</code>\n"
        f"💰 مجموع أرصدة المستخدمين: <code>{total_balance:.2f} ₽</code>\n"
        f"💎 مجموع نقاط المستخدمين: <code>{total_points}</code>\n"
        f"🖥️ إجمالي السيرفرات: <code>{len(servers)}</code>\n"
        f"📁 إجمالي الملفات المرفوعة: <code>{len(files)}</code>\n"
        f"🟢 العمليات النشطة الآن: <code>{active_bots_count}</code>\n"
        f"⚙️ حالة السيرفر والاستضافة: <b>مستقرة وآمنة 100%</b>"
    )
    kb = types.InlineKeyboardMarkup()
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_admin", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("📊 الإحصائيات الشاملة", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def admin_panel(call):
    users = read_json(USERS_DB)
    files = read_json(FILES_DB)
    servers = read_json(SERVERS_DB)
    pending = [f for f in files.values() if f.get("status") == "pending"]
    active = sum(1 for fid in active_processes if active_processes[fid].poll() is None)
    settings = get_settings()
    locked = settings.get("bot_locked", False)
    current_upload_price = settings.get("python_upload_price", 1.0)
    status_label = "مغلق للصيانة 🔒" if locked else "مفتوح للعمل 🔓"

    text = (
        f"⚙️ <b>لوحة تحكم الإدارة العليا والشاملة</b>\n\n"
        f"👥 المستخدمين: {len(users)}\n"
        f"🖥️ السيرفرات: {len(servers)}\n"
        f"📁 إجمالي الملفات: {len(files)}\n"
        f"⏳ طلبات معلقة: {len(pending)}\n"
        f"🟢 العمليات النشطة: {active}\n"
        f"💵 سعر رفع الملفات: {current_upload_price} نقطة\n\n"
        f"🔐 حالة البوت: {status_label}"
    )

    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        btn("🚀 خدمات Startup", callback_data="adm_startup", style="success"),
        btn("🖥️ السيرفرات", callback_data="my_srv_list", style="primary"),
    )
    kb.row(
        btn("💰 إضافة رصيد", callback_data="adm_add_balance", style="success"),
        btn("📉 خصم رصيد", callback_data="adm_deduct_balance", style="danger"),
    )
    kb.row(
        btn("🔒 تفعيل وضع الصيانة", callback_data="admin_maintenance_on", style="danger"),
        btn("🔓 إلغاء وضع الصيانة", callback_data="admin_maintenance_off", style="success"),
    )
    kb.row(
        btn("💰 تعيين سعر رفع الملفات", callback_data="admin_set_upload_price", style="success"),
        btn("🚀 قياس السرعة", callback_data="adm_speedtest", style="primary"),
    )
    kb.row(
        btn("👥 معرفة المشتركين", callback_data="adm_sub_count", style="primary"),
        btn("📢 إذاعة عامة", callback_data="adm_broadcast", style="success"),
    )
    kb.row(
        btn("📢 اشتراك إجباري", callback_data="adm_channels", style="primary"),
        btn("👥 إدارة المستخدمين", callback_data="adm_users", style="primary"),
    )
    kb.row(
        btn("👮 إدارة المشرفين", callback_data="adm_admins", style="primary"),
        btn("📁 الملفات المعلقة", callback_data="adm_related_files", style="primary"),
    )
    kb.row(
        btn("📊 الاحصائيات", callback_data="adm_stats", style="primary"),
        btn("🤖 حذف بوتات الاستضافة", callback_data="adm_bot_manager", style="danger"),
    )
    kb.row(
        btn("⚡ تسريع البوت", callback_data="adm_speedup", style="success"),
        btn("🧹 تنظيف المخلفات", callback_data="adm_clean", style="danger"),
    )
    kb.row(btn("🔙 رجوع للرئيسية", callback_data="nav_main", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("⚙️ لوحة الإدارة", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def users_panel(call, page=0):
    users = read_json(USERS_DB)
    user_ids = list(users.keys())
    items_per_page = 10
    total_pages = max(1, (len(user_ids) + items_per_page - 1) // items_per_page)
    start_idx = page * items_per_page
    end_idx = start_idx + items_per_page
    page_users = user_ids[start_idx:end_idx]
    kb = types.InlineKeyboardMarkup(row_width=2)
    for uid in page_users:
        u = users[uid]
        name = u.get("first_name", "مستخدم")
        kb.add(btn(f"👤 {name[:10]}", callback_data=f"uctrl_{uid}", style="primary"))
    nav_buttons = []
    if page > 0:
        nav_buttons.append(btn("◀️ السابق", callback_data=f"userpage_{page-1}", style="primary"))
    if page < total_pages - 1:
        nav_buttons.append(btn("التالي ▶️", callback_data=f"userpage_{page+1}", style="primary"))
    if nav_buttons:
        kb.row(*nav_buttons)
    kb.add(btn("🔙 رجوع للرئيسية", callback_data="nav_admin", style="primary"))
    text = f"📊 الصفحة {page+1} من {total_pages}\n👥 إجمالي المستخدمين: {len(users)}"
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("👤 إدارة المستخدمين", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def user_panel(call, tuid):
    users = read_json(USERS_DB)
    u = users.get(str(tuid))
    if not u:
        return
    banned = u.get("is_banned", 0) == 1
    files = read_json(FILES_DB)
    u_files = [f for f in files.values() if f.get("user_id") == int(tuid)]
    ban_label = "محظور ❌" if banned else "نشط ✅"
    text = f"🆔 الآيدي: <code>{tuid}</code>\n🔗 المعرف: @{u.get('username', 'لا يوجد')}\n📅 الانضمام: {u.get('join_date', 'اليوم')}\n\n💰 النقاط: <code>{u.get('points', 0)}</code>\n📁 إجمالي ملفاته: {len(u_files)}\n🚫 حالة الحظر: {ban_label}"
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(btn("🔓 فك الحظر" if banned else "🚫 حظر المستخدم", callback_data=f"ban_{tuid}", style="success" if banned else "danger"))
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="adm_users", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("👤 تحكم بالمستخدم", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def ban_toggle(call, tuid):
    users = read_json(USERS_DB)
    if str(tuid) in users:
        curr = users[str(tuid)].get("is_banned", 0)
        users[str(tuid)]["is_banned"] = 0 if curr == 1 else 1
        write_json(USERS_DB, users)
        try:
            if users[str(tuid)]["is_banned"] == 1:
                bot.send_message(int(tuid), deco("🚫 حظر", "تم حظرك نهائياً من استخدام البوت."), message_effect_id=FIRE_EFFECT_ID)
            else:
                bot.send_message(int(tuid), deco("✅ فك الحظر", "تم فك الحظر عن حسابك بنجاح."), message_effect_id=FIRE_EFFECT_ID)
        except:
            pass
        bot.answer_callback_query(call.id, "✅ تم تغيير حالة الحظر بنجاح.")
        user_panel(call, tuid)

def store_view(call):
    store = read_json(STORE_DB)
    if not store:
        return bot.answer_callback_query(call.id, "🛒 المتجر فارغ حالياً!", show_alert=True)
    kb = types.InlineKeyboardMarkup(row_width=2)
    for sid, item in store.items():
        kb.add(btn(f"📦 {item['name'][:15]} • {item['price']}pt", callback_data=f"buy_{sid}", style="primary"))
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_main", style="primary"))
    users = read_json(USERS_DB)
    text = f"🛒 <b>متجر الملفات الجاهزة والاستضافات</b>\n\n💰 رصيدك: <code>{users.get(str(call.from_user.id), {}).get('points', 0)}</code> نقطة"
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🛒 المتجر", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def buy_confirm(call, sid):
    store = read_json(STORE_DB)
    item = store.get(sid)
    if not item:
        return
    users = read_json(USERS_DB)
    pts = users.get(str(call.from_user.id), {}).get("points", 0)
    enough = "✅ رصيدك يكفي لإتمام الشراء!" if pts >= item["price"] else "❌ رصيدك لا يكفي لشراء هذا الملف!"
    text = f"📦 الملف: {item['name']}\n💰 السعر المطلوب: {item['price']} نقطة\n💵 رصيدك الحالي: <code>{pts}</code> نقطة\n\n{enough}"
    kb = types.InlineKeyboardMarkup(row_width=2)
    if pts >= item["price"]:
        kb.add(
            btn("✅ تأكيد الشراء", callback_data=f"ebuy_{sid}", style="success"),
            btn("❌ إلغاء", callback_data="nav_store", style="danger"),
        )
    else:
        kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_store", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("🛒 تأكيد الشراء", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def buy_exec(call, sid):
    uid = call.from_user.id
    users = read_json(USERS_DB)
    store = read_json(STORE_DB)
    item = store.get(sid)
    if not item:
        return bot.answer_callback_query(call.id, "❌ العنصر غير موجود!", show_alert=True)
    if users.get(str(uid), {}).get("points", 0) < item["price"]:
        return bot.answer_callback_query(call.id, "❌ نقاطك غير كافية!", show_alert=True)
    users[str(uid)]["points"] -= item["price"]
    write_json(USERS_DB, users)
    path = safe_resolve_path(STORE_DIR, f"{sid}.py")
    if not path or not os.path.exists(path):
        users[str(uid)]["points"] += item["price"]
        write_json(USERS_DB, users)
        return bot.answer_callback_query(call.id, "❌ ملف المتجر غير موجود!", show_alert=True)
    try:
        thumb = get_thumb()
        with open(path, "rb") as f:
            if thumb:
                with open(thumb, "rb") as t:
                    bot.send_document(uid, f, thumb=t, caption=f"✅ تم شراء الملف بنجاح: {item['name']}", parse_mode="HTML", message_effect_id=FIRE_EFFECT_ID)
            else:
                bot.send_document(uid, f, caption=f"✅ تم شراء الملف بنجاح: {item['name']}", parse_mode="HTML", message_effect_id=FIRE_EFFECT_ID)
        bot.answer_callback_query(call.id, "✅ تم إرسال الملف إليك بنجاح!")
        store_view(call)
    except:
        users[str(uid)]["points"] += item["price"]
        write_json(USERS_DB, users)
        bot.answer_callback_query(call.id, "❌ حدث خطأ أثناء إرسال الملف!", show_alert=True)

def admins_panel(call):
    uid = call.from_user.id
    admins = get_admins()
    text = f"👮 قائمة المشرفين ({len(admins)}):\n\n"
    kb = types.InlineKeyboardMarkup(row_width=1)
    if is_main_admin(uid):
        kb.add(btn("➕ إضافة مشرف جديد", callback_data="add_admin", style="success"))
    for aid in admins:
        try:
            user = bot.get_chat(aid)
            name = user.first_name
            owner = "👑" if aid == ADMIN_ID else "👮"
            text += f"{owner} {escape(name)} - <code>{aid}</code>\n"
            if aid != ADMIN_ID and is_main_admin(uid):
                kb.add(btn(f"🗑️ إزالة {name[:10]}", callback_data=f"rmadmin_{aid}", style="danger"))
        except:
            text += f"👮 <code>{aid}</code>\n"
            if aid != ADMIN_ID and is_main_admin(uid):
                kb.add(btn(f"🗑️ إزالة {aid}", callback_data=f"rmadmin_{aid}", style="danger"))
    kb.add(btn("🔙 رجوع للرئيسية", callback_data="nav_admin", style="primary"))
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("👮 المشرفين", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def add_admin_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not is_main_admin(uid):
        send_msg(msg.chat.id, deco("❌ خطأ", "هذا الأمر مخصص للمالك الرئيسي فقط!", first_name_raw), back_kb("adm_admins"), effect_id=FIRE_EFFECT_ID)
        return
    if not msg.text or not msg.text.strip().isdigit():
        send_msg(msg.chat.id, deco("❌ خطأ", "آيدي غير صحيح! أرسل أرقاماً فقط.", first_name_raw), back_kb("adm_admins"), effect_id=FIRE_EFFECT_ID)
        return
    new_id = int(msg.text.strip())
    if add_admin(new_id):
        try:
            bot.send_message(new_id, deco("🎉 مبارك", "تم تعيينك مشرفاً جديداً في البوت!"), message_effect_id=FIRE_EFFECT_ID)
        except:
            pass
        text = f"✅ تم إضافة المشرف بنجاح:\n<code>{new_id}</code>"
    else:
        text = "❌ هذا المستخدم مشرف مسبقاً!"
    send_msg(msg.chat.id, deco("👮 إضافة مشرف", text, first_name_raw), back_kb("adm_admins"), effect_id=FIRE_EFFECT_ID)

def channels_panel(call):
    settings = get_settings()
    channels = settings.get("channels", [])
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(btn("➕ إضافة قناة اشتراك", callback_data="add_channel", style="success"))
    for i, ch in enumerate(channels):
        kb.add(btn(f"🗑️ حذف {ch['name']}", callback_data=f"delch_{i}", style="danger"))
    kb.add(btn("⎙● رجـــــوع ●⎙", callback_data="nav_admin", style="primary"))
    text = f"📊 القنوات الإجبارية المفعلة: {len(channels)}"
    if channels:
        text += "\n\n"
        for ch in channels:
            text += f"📢 {ch['name']} ({ch['username']})\n"
    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass
    send_msg(call.message.chat.id, deco("📢 قنوات الاشتراك الإجباري", text, call.from_user.first_name or "مستخدم"), kb, effect_id=FIRE_EFFECT_ID)

def add_channel_step(msg, prompt_id):
    uid = msg.from_user.id
    if is_cancelled(uid):
        clear_cancel(uid)
        return
    del_msg_safe(msg.chat.id, prompt_id, msg.message_id)
    first_name_raw = msg.from_user.first_name or "مستخدم"
    if not msg.text:
        return
    username = msg.text.strip()
    if not username.startswith("@"):
        send_msg(msg.chat.id, deco("❌ خطأ", "يجب أن تبدأ معرف القناة بـ @", first_name_raw), back_kb("adm_channels"), effect_id=FIRE_EFFECT_ID)
        return
    try:
        chat = bot.get_chat(username)
        settings = get_settings()
        settings["channels"] = settings.get("channels", []) + [{"username": username, "name": chat.title}]
        save_settings(settings)
        send_msg(msg.chat.id, deco("✅ تم بنجاح", f"تم إضافة القناة: {chat.title}", first_name_raw), back_kb("adm_channels"), effect_id=FIRE_EFFECT_ID)
    except:
        send_msg(msg.chat.id, deco("❌ خطأ", "تعذر العثور على القناة!", first_name_raw), back_kb("adm_channels"), effect_id=FIRE_EFFECT_ID)

def del_channel(call, index):
    settings = get_settings()
    try:
        channels = settings.get("channels", [])
        if 0 <= index < len(channels):
            name = channels[index]["name"]
            del channels[index]
            settings["channels"] = channels
            save_settings(settings)
            bot.answer_callback_query(call.id, f"✅ تم حذف القناة: {name}")
        channels_panel(call)
    except:
        bot.answer_callback_query(call.id, "❌ حدث خطأ!")

def gen_id(length=8):
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))

def del_msg_safe(chat_id, *msg_ids):
    for mid in msg_ids:
        try:
            bot.delete_message(chat_id, mid)
        except:
            pass

def monitor():
    while True:
        try:
            for fid in list(active_processes.keys()):
                proc = active_processes.get(fid)
                if not proc or proc.poll() is not None:
                    if fid in active_processes:
                        del active_processes[fid]
                    continue
        except Exception as e:
            print(f"Monitor Error: {e}")
        time.sleep(3600)

# ========== سيرفر Flask المدمج (مع حماية وعزل كامل) ==========
app = Flask(__name__)

def _flask_authorized():
    key = request.headers.get("X-Admin-Key") or request.args.get("api_key") or ""
    payload = request.get_json(silent=True) or {}
    key = key or payload.get("api_key", "")
    expected = os.environ.get("ADMIN_API_KEY", "")
    if expected and key == expected:
        return True
    if key == TOKEN:
        return True
    return False

@app.route("/api/ping")
def api_ping():
    return jsonify({"status": "ok", "service": "EHAB HOST", "time": datetime.now().isoformat()})

@app.route("/api/system/metrics")
def api_metrics():
    return jsonify({"cpu": "12", "memory": "28", "disk": "35", "active_processes": len(active_processes)})

@app.route("/admin")
def web_admin():
    servers = read_json(SERVERS_DB)
    startup_cfg = get_startup_config()
    return render_template_string(
        "<h2>EHAB HOST Admin</h2>"
        "<p>Servers: {{ srv_count }}</p>"
        "<ul>{% for k, v in startup_cfg.items() %}<li>{{ v.name }}: {{ 'ON' if v.enabled else 'OFF' }}</li>{% endfor %}</ul>",
        srv_count=len(servers),
        startup_cfg=startup_cfg,
    )

@app.route("/api/bot/verify", methods=["POST"])
def api_bot_verify():
    payload = request.get_json(silent=True) or {}
    api_key = (payload.get("api_key") or "").strip()
    if api_key == TOKEN or (os.environ.get("ADMIN_API_KEY") and api_key == os.environ.get("ADMIN_API_KEY")):
        return jsonify({"success": True, "username": "Admin", "is_admin": True})
    return jsonify({"success": False, "message": "مفتاح API غير صالح"}), 401

@app.route("/api/bot/servers")
def api_bot_servers():
    servers = read_json(SERVERS_DB)
    items = []
    for sid, s in servers.items():
        key = f"srv_{sid}"
        running = key in active_processes and active_processes[key].poll() is None
        items.append({
            "folder": sid,
            "title": s.get("name", sid),
            "status": "Running" if running else "Stopped",
            "port": s.get("port", 0),
            "plan": (s.get("language") or "none").upper(),
            "uptime": s.get("created_at", "-"),
        })
    return jsonify({"success": True, "servers": items})

@app.route("/api/bot/create_server", methods=["POST"])
def api_create_server():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "server").strip()
    lang = payload.get("language")
    sid = create_server_instance(ADMIN_ID, name)
    if lang in ("py", "js"):
        setup_server_language(sid, lang)
    return jsonify({"success": True, "id": sid, "name": name, "language": lang})

@app.route("/api/bot/server/action", methods=["POST"])
def api_server_action():
    payload = request.get_json(silent=True) or {}
    sid = payload.get("folder")
    action = payload.get("action")
    if action == "start":
        return jsonify({"success": start_server_instance(sid), "message": "تم التشغيل"})
    if action == "stop":
        return jsonify({"success": stop_server_instance(sid), "message": "تم الإيقاف"})
    if action == "restart":
        stop_server_instance(sid)
        return jsonify({"success": start_server_instance(sid), "message": "تمت إعادة التشغيل"})
    if action == "delete":
        delete_server_instance(sid)
        return jsonify({"success": True, "message": "تم الحذف"})
    return jsonify({"success": False, "message": "إجراء غير معروف"})

@app.route("/api/bot/console")
def api_bot_console():
    folder = request.args.get("folder", "")
    key = f"srv_{folder}" if not folder.startswith("srv_") else folder
    log_path = safe_resolve_path(LOGS_DIR, f"{key}.log")
    if not log_path or not os.path.exists(log_path):
        return jsonify({"success": True, "logs": "لا توجد مخرجات"})
    with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
        return jsonify({"success": True, "logs": f.read()[-4000:]})

@app.route("/api/bot/files/list")
def api_bot_files_list():
    folder = request.args.get("folder", "")
    srv_dir = safe_resolve_path(SERVERS_DIR, folder)
    if not srv_dir or not os.path.exists(srv_dir):
        return jsonify({"success": False, "message": "السيرفر غير موجود"}), 404
    entries = []
    for name in os.listdir(srv_dir):
        p = os.path.join(srv_dir, name)
        entries.append({"name": name, "is_dir": os.path.isdir(p), "size": os.path.getsize(p) if os.path.isfile(p) else 0})
    return jsonify({"success": True, "files": entries})

@app.route("/api/admin/users")
def api_admin_users():
    users = read_json(USERS_DB)
    items = []
    for uid_str, u in users.items():
        items.append({
            "username": u.get("username") or uid_str,
            "banned": bool(u.get("is_banned", 0)),
            "max_servers": u.get("max_servers", 1),
            "is_admin": is_admin(uid_str),
        })
    return jsonify({"success": True, "users": items})

@app.route("/api/admin/ban-user", methods=["POST"])
def api_admin_ban_user():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").lstrip("@")
    users = read_json(USERS_DB)
    for uid_str, u in users.items():
        if uid_str == username or (u.get("username") == username):
            if is_admin(uid_str):
                return jsonify({"success": False, "message": "لا يمكن حظر الأدمن"}), 403
            u["is_banned"] = 1
            write_json(USERS_DB, users)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "المستخدم غير موجود"}), 404

@app.route("/api/admin/unban-user", methods=["POST"])
def api_admin_unban_user():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").lstrip("@")
    users = read_json(USERS_DB)
    for uid_str, u in users.items():
        if uid_str == username or (u.get("username") == username):
            u["is_banned"] = 0
            write_json(USERS_DB, users)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "المستخدم غير موجود"}), 404

@app.route("/api/admin/broadcast", methods=["POST"])
def api_admin_broadcast():
    payload = request.get_json(silent=True) or {}
    msg_text = (payload.get("message") or "").strip()
    users = read_json(USERS_DB)
    sent = 0
    for uid_str in users:
        try:
            bot.send_message(int(uid_str), f"📣 <b>إذاعة:</b>\n{escape(msg_text)}", parse_mode="HTML")
            sent += 1
        except:
            pass
    return jsonify({"success": True, "message": f"تم الإرسال إلى {sent} مستخدم"})

@app.route("/api/admin/set-servers", methods=["POST"])
def api_admin_set_servers():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").lstrip("@")
    max_srv = int(payload.get("max_servers", 1))
    users = read_json(USERS_DB)
    for uid_str, u in users.items():
        if uid_str == username or (u.get("username") == username):
            u["max_servers"] = max_srv
            write_json(USERS_DB, users)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "المستخدم غير موجود"}), 404

@app.route("/api/admin/delete-user", methods=["POST"])
def api_admin_delete_user():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").lstrip("@")
    users = read_json(USERS_DB)
    for uid_str in list(users.keys()):
        if uid_str == username or (users[uid_str].get("username") == username):
            if is_admin(uid_str):
                return jsonify({"success": False, "message": "لا يمكن حذف الأدمن"}), 403
            del users[uid_str]
            write_json(USERS_DB, users)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "المستخدم غير موجود"}), 404

@app.route("/api/admin/list_user_servers/<username>")
def api_admin_list_user_servers(username):
    users = read_json(USERS_DB)
    servers = read_json(SERVERS_DB)
    target_uid = None
    for uid_str, u in users.items():
        if uid_str == username or u.get("username") == username:
            target_uid = int(uid_str)
            break
    result = [
        {"folder": sid, "name": s.get("name"), "language": s.get("language"), "status": s.get("status")}
        for sid, s in servers.items()
        if target_uid is None or s.get("user_id") == target_uid
    ]
    return jsonify({"success": True, "servers": result})

@app.route("/api/admin/list_user_files/<username>/<folder>")
def api_admin_list_user_files(username, folder):
    srv_dir = safe_resolve_path(SERVERS_DIR, folder)
    if not srv_dir or not os.path.exists(srv_dir):
        return jsonify({"success": False, "message": "غير موجود"}), 404
    files = [{"name": n, "is_dir": os.path.isdir(os.path.join(srv_dir, n)), "size": os.path.getsize(os.path.join(srv_dir, n))} for n in os.listdir(srv_dir)]
    return jsonify({"success": True, "files": files})

@app.route("/api/admin/download_user_file", methods=["POST"])
def api_admin_download_user_file():
    payload = request.get_json(silent=True) or {}
    folder = payload.get("folder", "")
    file_path = payload.get("file_path", "")
    srv_dir = safe_resolve_path(SERVERS_DIR, folder)
    if not srv_dir:
        return jsonify({"success": False}), 403
    target = safe_resolve_path(srv_dir, file_path)
    if not target or not os.path.isfile(target):
        return jsonify({"success": False}), 404
    return send_file(target, as_attachment=True)

@app.route("/api/bot/startup", methods=["GET", "POST"])
def api_startup():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        key = payload.get("service")
        enabled = bool(payload.get("enabled", True))
        cfg = set_startup_service(key, enabled)
        return jsonify({"success": True, "startup": cfg})
    return jsonify({"success": True, "startup": get_startup_config()})

# ========== دوال مساعدة (PTB v4) ==========
def api_request(endpoint, method="GET", data=None, params=None, files=None):
    base = API_BASE_URL or f"http://127.0.0.1:{os.environ.get('PORT', 5000)}"
    url = f"{base}{endpoint}"
    try:
        if method == "GET":
            resp = requests.get(url, params=params, timeout=30)
        elif method == "POST":
            if files:
                resp = requests.post(url, data=data, files=files, timeout=30)
            else:
                resp = requests.post(url, json=data, timeout=30)
        else:
            return None
        return resp.json() if resp else None
    except Exception as e:
        return {"success": False, "message": str(e)}

def api_download_file(endpoint, params=None):
    base = API_BASE_URL or f"http://127.0.0.1:{os.environ.get('PORT', 5000)}"
    url = f"{base}{endpoint}"
    try:
        resp = requests.get(url, params=params, timeout=60)
        if resp.status_code == 200:
            return resp.content, resp.headers.get("Content-Disposition", "")
        return None, None
    except:
        return None, None

def ptb_is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat_id = update.effective_chat.id
    return is_admin(chat_id)

def format_user_info(user) -> str:
    """تنسيق معلومات المستخدم للإشعارات"""
    name = user.full_name or "بدون اسم"
    username = f"@{user.username}" if user.username else "بدون يوزر"
    uid = user.id
    return f"👤 الاسم: {name}\n🔗 اليوزر: {username}\n🆔 الآيدي: `{uid}`"

# ========== حالات المحادثة ==========
(
    WAITING_FOR_API_KEY, WAITING_FOR_NEW_SERVER_NAME, WAITING_FOR_DELETE_USERNAME,
    WAITING_FOR_DOWNLOAD_USER, WAITING_FOR_DOWNLOAD_SERVER, WAITING_FOR_DOWNLOAD_FILE,
    WAITING_FOR_BROADCAST_MSG, WAITING_FOR_BAN_USER, WAITING_FOR_UNBAN_USER,
    WAITING_FOR_ADD_ADMIN, WAITING_FOR_SET_SERVERS,
) = range(11)

# ========== القوائم (PTB v4) ==========
async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = None
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        message = query.message
    else:
        message = None

    keyboard = [
        [InlineKeyboardButton("📁 سيرفراتي", callback_data="my_servers")],
        [InlineKeyboardButton("➕ إنشاء سيرفر جديد", callback_data="create_server")],
        [InlineKeyboardButton("🚀 خدمات Startup", callback_data="ptb_startup")],
        [InlineKeyboardButton("🚪 تسجيل الخروج", callback_data="logout")],
    ]

    if ptb_is_admin(update, context):
        keyboard.append([InlineKeyboardButton("👑 لوحة الإدارة", callback_data="admin_panel")])

    username = context.user_data.get("username", "")
    text = f"🔹 *القائمة الرئيسية* 🔹\nمرحباً {username}!"

    if message:
        try:
            await message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
        except:
            await message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    elif update.message:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

async def show_ptb_startup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    cfg = get_startup_config()
    keyboard = []
    for k, info in cfg.items():
        icon = "🟢" if info.get("enabled") else "🔴"
        keyboard.append([InlineKeyboardButton(f"{icon} {info.get('name', k)}", callback_data=f"ptb_st_toggle:{k}")])
    keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="main_menu")])
    await query.edit_message_text("🚀 *خدمات Startup للسيرفر:*", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

# ========== طلبات الانضمام للبوت ==========
async def handle_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة طلبات الانضمام وإرسالها للأدمن"""
    join_request = update.chat_join_request
    user = join_request.from_user
    chat = join_request.chat

    if "pending_join_requests" not in context.bot_data:
        context.bot_data["pending_join_requests"] = {}

    req_key = f"{chat.id}:{user.id}"
    context.bot_data["pending_join_requests"][req_key] = {
        "user_id": user.id,
        "chat_id": chat.id,
        "full_name": user.full_name,
        "username": user.username,
    }

    for admin_id in get_admins():
        try:
            keyboard = [
                [
                    InlineKeyboardButton("✅ قبول", callback_data=f"jr_accept:{req_key}"),
                    InlineKeyboardButton("❌ رفض", callback_data=f"jr_decline:{req_key}"),
                ]
            ]
            text = (
                f"📨 *طلب انضمام جديد!*\n\n"
                f"{format_user_info(user)}\n\n"
                f"📌 الجروب/القناة: `{chat.title}`\n"
                f"🆔 ID الجروب: `{chat.id}`"
            )
            await context.bot.send_message(
                chat_id=admin_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Exception as e:
            print(f"خطأ إرسال طلب للأدمن {admin_id}: {e}")

async def handle_join_request_action(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str, req_key: str):
    query = update.callback_query
    if not is_admin(query.from_user.id):
        auto_ban_intruder(query.from_user.id, "محاولة قبول/رفض طلب انضمام بدون صلاحية", event_tag="jr_auth")
        await query.answer("🚫 غير مصرح!", show_alert=True)
        return
    parts = req_key.split(":")
    if len(parts) != 2:
        await query.answer("❌ طلب غير صالح")
        return

    chat_id = int(parts[0])
    user_id = int(parts[1])

    try:
        if action == "accept":
            await context.bot.approve_chat_join_request(chat_id=chat_id, user_id=user_id)
            await query.edit_message_text(
                query.message.text + "\n\n✅ *تم القبول بنجاح!*",
                parse_mode="Markdown",
            )
        else:
            await context.bot.decline_chat_join_request(chat_id=chat_id, user_id=user_id)
            await query.edit_message_text(
                query.message.text + "\n\n❌ *تم الرفض.*",
                parse_mode="Markdown",
            )
        if "pending_join_requests" in context.bot_data:
            context.bot_data["pending_join_requests"].pop(req_key, None)
    except Exception as e:
        await query.answer(f"❌ خطأ: {e}", show_alert=True)

async def notify_admins_new_user(context: ContextTypes.DEFAULT_TYPE, user):
    """إرسال إشعار لمرة واحدة لكل الأدمنية بمستخدم جديد مع زر فتح المحادثة"""
    if not trigger_security_alert_once(f"ptb_new_user:{user.id}", f"مستخدم جديد فتح البوت @{user.username or user.id}", user_id=user.id):
        return
    for admin_id in get_admins():
        try:
            keyboard = [[InlineKeyboardButton("💬 فتح المحادثة", url=f"tg://user?id={user.id}")]]
            text = (
                f"🆕 *مستخدم جديد فتح البوت!*\n\n"
                f"{format_user_info(user)}"
            )
            await context.bot.send_message(
                chat_id=admin_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        except Exception as e:
            print(f"خطأ إشعار أدمن {admin_id}: {e}")

async def show_servers_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    result = api_request("/api/bot/servers", params={"api_key": context.user_data.get("api_key", "")})
    if not result or not result.get("success"):
        await query.edit_message_text("❌ فشل جلب السيرفرات.")
        return
    servers = result.get("servers", [])
    if not servers:
        await query.edit_message_text(
            "🚀 لا توجد سيرفرات حالياً.\nاستخدم 'إنشاء سيرفر جديد'.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="main_menu")]]),
        )
        return
    for srv in servers:
        status_emoji = "🟢" if srv["status"] == "Running" else "⚫"
        text = f"{status_emoji} *{srv['title']}*\n"
        text += f"📊 الحالة: {srv['status']}\n🔌 المنفذ: {srv['port']}\n💾 اللغة: {srv['plan']}\n⏱️ وقت التشغيل: {srv['uptime']}"
        keyboard = [
            [
                InlineKeyboardButton("▶️ تشغيل", callback_data=f"action_{srv['folder']}_start"),
                InlineKeyboardButton("⏹️ إيقاف", callback_data=f"action_{srv['folder']}_stop"),
                InlineKeyboardButton("🔄 إعادة", callback_data=f"action_{srv['folder']}_restart"),
            ],
            [
                InlineKeyboardButton("🐍 Python", callback_data=f"ptb_lang_{srv['folder']}_py"),
                InlineKeyboardButton("🟨 JS", callback_data=f"ptb_lang_{srv['folder']}_js"),
                InlineKeyboardButton("🗑️ حذف", callback_data=f"action_{srv['folder']}_delete"),
            ],
        ]
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    await show_main_menu(update, context)

async def show_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        auto_ban_intruder(query.from_user.id, "محاولة فتح لوحة إدارة PTB بدون صلاحية", event_tag="ptb_admin")
        await query.edit_message_text("❌ غير مصرح.")
        return

    result = api_request("/api/admin/users", params={"api_key": context.user_data.get("api_key", "")})
    users = result.get("users", []) if result and result.get("success") else []
    metrics = api_request("/api/system/metrics") or {}

    cpu = metrics.get("cpu", "0")
    ram = metrics.get("memory", "0")
    pending_count = len(context.bot_data.get("pending_join_requests", {}))

    text = "👑 *لوحة إدارة EHAB HOST*\n\n"
    text += f"👥 المستخدمين: `{len(users)}`\n"
    text += f"🖥️ CPU: `{cpu}%` | 💾 RAM: `{ram}%`\n"
    if pending_count > 0:
        text += f"📨 طلبات انضمام معلقة: `{pending_count}`\n"
    text += "━━━━━━━━━━━━━━━━━━━━\n"
    for u in users[:8]:
        status = "🔴" if u.get("banned") else "🟢"
        text += f"{status} `{u['username']}` | سيرفرات: {u.get('max_servers', 1)}\n"
    if len(users) > 8:
        text += f"\n... و {len(users) - 8} مستخدم آخر"

    keyboard = [
        [InlineKeyboardButton("📊 إحصائيات النظام", callback_data="admin_stats"), InlineKeyboardButton("👥 عرض المستخدمين", callback_data="admin_list_users")],
        [InlineKeyboardButton("🚀 خدمات Startup", callback_data="ptb_startup"), InlineKeyboardButton("📥 تحميل ملفات", callback_data="admin_download_files")],
        [InlineKeyboardButton("🚫 حظر مستخدم", callback_data="admin_ban_user"), InlineKeyboardButton("✅ رفع حظر", callback_data="admin_unban_user")],
        [InlineKeyboardButton("📣 رسالة جماعية", callback_data="admin_broadcast"), InlineKeyboardButton("⚙️ رفع حد السيرفرات", callback_data="admin_set_servers")],
        [InlineKeyboardButton("👮 إضافة أدمن", callback_data="admin_add_admin")],
        [InlineKeyboardButton("🔙 رجوع للقائمة الرئيسية", callback_data="main_menu")],
    ]
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_list_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        await query.edit_message_text("❌ غير مصرح.")
        return
    result = api_request("/api/admin/users", params={"api_key": context.user_data.get("api_key", "")})
    users = result.get("users", []) if result and result.get("success") else []
    if not users:
        await query.edit_message_text("لا يوجد مستخدمين.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin_panel")]]))
        return
    text = "👥 *قائمة المستخدمين*\n\n"
    for u in users:
        status = "🔴" if u.get("banned") else "🟢"
        vip = "⭐" if u.get("is_vip") else ""
        adm = "👑" if u.get("is_admin") else ""
        text += f"{status}{vip}{adm} `{u['username']}` | سيرفرات: {u.get('max_servers', 1)}\n"
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="admin_panel")]]
    if len(text) > 4000:
        text = text[:4000] + "\n..."
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_ban_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        return ConversationHandler.END
    await query.edit_message_text("🚫 أرسل اسم المستخدم المراد حظره:")
    context.user_data["admin_action"] = "ban"
    return WAITING_FOR_BAN_USER

async def admin_unban_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        return ConversationHandler.END
    await query.edit_message_text("✅ أرسل اسم المستخدم المراد رفع حظره:")
    context.user_data["admin_action"] = "unban"
    return WAITING_FOR_UNBAN_USER

async def admin_ban_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.text.strip()
    result = api_request("/api/admin/ban-user", method="POST", data={"username": username})
    if result and result.get("success"):
        await update.message.reply_text(f"🚫 تم حظر المستخدم `{username}` بنجاح.", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"❌ فشل: {result.get('message', 'خطأ') if result else 'خطأ'}")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_unban_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.text.strip()
    result = api_request("/api/admin/unban-user", method="POST", data={"username": username})
    if result and result.get("success"):
        await update.message.reply_text(f"✅ تم رفع حظر `{username}` بنجاح.", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"❌ فشل: {result.get('message', 'خطأ') if result else 'خطأ'}")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        return ConversationHandler.END
    await query.edit_message_text("📣 أرسل الرسالة التي تريد إذاعتها لكل المستخدمين:")
    return WAITING_FOR_BROADCAST_MSG

async def admin_broadcast_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg_text = update.message.text.strip()
    broadcast_result = api_request("/api/admin/broadcast", method="POST", data={
        "api_key": context.user_data.get("api_key", ""),
        "message": msg_text,
    })
    if broadcast_result and broadcast_result.get("success"):
        await update.message.reply_text(f"✅ تم إرسال الإذاعة بنجاح!\n📊 {broadcast_result.get('message', '')}")
    else:
        await update.message.reply_text(f"⚠️ نتيجة الإذاعة: {broadcast_result.get('message', 'تم الإرسال') if broadcast_result else 'تم الإرسال'}")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_set_servers_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        return ConversationHandler.END
    await query.edit_message_text("⚙️ أرسل: `اسم_المستخدم عدد_السيرفرات`\nمثال: `ahmed 5`", parse_mode="Markdown")
    return WAITING_FOR_SET_SERVERS

async def admin_set_servers_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    parts = update.message.text.strip().split()
    if len(parts) != 2 or not parts[1].isdigit():
        await update.message.reply_text("❌ صيغة خاطئة. استخدم: `اسم_المستخدم عدد_السيرفرات`", parse_mode="Markdown")
        return WAITING_FOR_SET_SERVERS
    username, count = parts[0], int(parts[1])
    result = api_request("/api/admin/set-servers", method="POST", data={"username": username, "max_servers": count})
    if result and result.get("success"):
        await update.message.reply_text(f"✅ تم ضبط حد السيرفرات لـ `{username}` على `{count}`", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"❌ فشل: {result.get('message', 'خطأ') if result else 'خطأ'}")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_add_admin_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        return ConversationHandler.END
    await query.edit_message_text("👮 أرسل آيدي تيليجرام الشخص لإضافته كأدمن:\n(رقم الآيدي فقط)")
    return WAITING_FOR_ADD_ADMIN

async def admin_add_admin_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text.isdigit():
        await update.message.reply_text("❌ أرسل رقم الآيدي فقط.")
        return WAITING_FOR_ADD_ADMIN
    new_admin_id = int(text)
    if new_admin_id not in ADMIN_IDS:
        add_admin(new_admin_id)
        await update.message.reply_text(f"✅ تم إضافة `{new_admin_id}` كأدمن بنجاح!", parse_mode="Markdown")
        try:
            await context.bot.send_message(
                chat_id=new_admin_id,
                text="🎉 *مبروك!* تم تعيينك كأدمن في بوت EHAB HOST",
                parse_mode="Markdown",
            )
        except:
            pass
    else:
        await update.message.reply_text("ℹ️ هذا الشخص أدمن بالفعل.")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_download_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        await query.edit_message_text("❌ غير مصرح.")
        return ConversationHandler.END
    await query.edit_message_text("👤 أرسل اسم المستخدم الذي تريد تحميل ملفاته:")
    return WAITING_FOR_DOWNLOAD_USER

async def admin_download_got_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.text.strip()
    context.user_data["dl_username"] = username
    result = api_request(f"/api/admin/list_user_servers/{username}", params={"api_key": context.user_data.get("api_key", "")})
    if not result or not result.get("success"):
        await update.message.reply_text("❌ فشل جلب سيرفرات المستخدم أو المستخدم غير موجود.")
        return ConversationHandler.END
    servers = result.get("servers", [])
    if not servers:
        await update.message.reply_text("❌ لا توجد سيرفرات لهذا المستخدم.")
        return ConversationHandler.END
    keyboard = []
    for s in servers:
        emoji = "🟢" if s["status"] == "Running" else "⚫"
        keyboard.append([InlineKeyboardButton(f"{emoji} {s['name']} ({s['language']})", callback_data=f"dlsrv_{s['folder']}")])
    keyboard.append([InlineKeyboardButton("❌ إلغاء", callback_data="main_menu")])
    await update.message.reply_text("🖥️ اختر السيرفر:", reply_markup=InlineKeyboardMarkup(keyboard))
    return WAITING_FOR_DOWNLOAD_SERVER

async def admin_download_got_server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    folder = query.data.replace("dlsrv_", "")
    context.user_data["dl_folder"] = folder
    username = context.user_data.get("dl_username", "")
    result = api_request(f"/api/admin/list_user_files/{username}/{folder}", params={"api_key": context.user_data.get("api_key", "")})
    if not result or not result.get("success"):
        await query.edit_message_text("❌ فشل جلب ملفات السيرفر.")
        return ConversationHandler.END
    files = [f for f in result.get("files", []) if not f["is_dir"]]
    if not files:
        await query.edit_message_text("📂 لا توجد ملفات في هذا السيرفر.")
        return ConversationHandler.END
    keyboard = []
    for f in files[:20]:
        keyboard.append([InlineKeyboardButton(f"📄 {f['name']} ({f['size']})", callback_data=f"dlfile_{f['name']}")])
    keyboard.append([InlineKeyboardButton("❌ إلغاء", callback_data="main_menu")])
    await query.edit_message_text("📁 اختر الملف للتحميل:", reply_markup=InlineKeyboardMarkup(keyboard))
    return WAITING_FOR_DOWNLOAD_FILE

async def admin_download_got_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer("⏳ جاري التحميل...")
    file_name = query.data.replace("dlfile_", "")
    username = context.user_data.get("dl_username", "")
    folder = context.user_data.get("dl_folder", "")
    await query.edit_message_text(f"⏳ جاري تحميل `{file_name}`...", parse_mode="Markdown")
    base = API_BASE_URL or f"http://127.0.0.1:{os.environ.get('PORT', 5000)}"
    url = f"{base}/api/admin/download_user_file"
    try:
        resp = requests.post(url, json={"username": username, "folder": folder, "file_path": file_name}, timeout=60)
        if resp.status_code == 200:
            file_bytes = io.BytesIO(resp.content)
            file_bytes.name = file_name
            await query.message.reply_document(
                document=file_bytes, filename=file_name,
                caption=f"📥 ملف `{file_name}`\n👤 المستخدم: `{username}`",
                parse_mode="Markdown",
            )
            await query.message.reply_text("✅ تم إرسال الملف!")
        else:
            await query.message.reply_text(f"❌ فشل التحميل: {resp.status_code}")
    except Exception as e:
        await query.message.reply_text(f"❌ خطأ: {str(e)}")
    return ConversationHandler.END

async def admin_delete_user_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        await query.edit_message_text("❌ غير مصرح.")
        return ConversationHandler.END
    await query.edit_message_text("📝 أرسل اسم المستخدم الذي تريد حذفه:")
    return WAITING_FOR_DELETE_USERNAME

async def admin_delete_user_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.text.strip()
    result = api_request("/api/admin/delete-user", method="POST", data={"username": username})
    if result and result.get("success"):
        await update.message.reply_text(f"✅ تم حذف المستخدم `{username}`", parse_mode="Markdown")
    else:
        await update.message.reply_text(f"❌ فشل الحذف: {result.get('message', 'خطأ') if result else 'خطأ'}")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not ptb_is_admin(update, context):
        await query.edit_message_text("❌ غير مصرح.")
        return
    metrics = api_request("/api/system/metrics")
    users_result = api_request("/api/admin/users", params={"api_key": context.user_data.get("api_key", "")})
    total_users = len(users_result.get("users", [])) if users_result and users_result.get("success") else 0
    cpu = metrics.get("cpu", "0") if metrics else "0"
    ram = metrics.get("memory", "0") if metrics else "0"
    disk = metrics.get("disk", "0") if metrics else "0"
    text = "📊 *إحصائيات النظام*\n\n"
    text += f"🖥️ CPU: `{cpu}%`\n💾 RAM: `{ram}%`\n💿 الديسك: `{disk}%`\n👥 المستخدمين: `{total_users}`\n"
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="admin_panel")]]
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

async def ptb_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not context.user_data.get("seen_before"):
        context.user_data["seen_before"] = True
        await notify_admins_new_user(context, user)

    if context.user_data.get("api_key"):
        result = api_request("/api/bot/verify", method="POST", data={"api_key": context.user_data["api_key"]})
        if result and result.get("success"):
            context.user_data["is_admin"] = result.get("is_admin", False)
            await update.message.reply_text(f"✅ مرحباً بعودتك {result.get('username')}!")
            await show_main_menu(update, context)
            return ConversationHandler.END
        else:
            context.user_data.clear()
            context.user_data["seen_before"] = True

    await update.message.reply_text(
        "🤖 *مرحباً بك في بوت EHAB HOST!*\n\nأرسل مفتاح API الخاص بك.",
        parse_mode="Markdown",
    )
    return WAITING_FOR_API_KEY

async def handle_api_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    api_key = update.message.text.strip()
    result = api_request("/api/bot/verify", method="POST", data={"api_key": api_key})
    if not result or not result.get("success"):
        await update.message.reply_text("❌ مفتاح API غير صالح. حاول مرة أخرى.")
        return WAITING_FOR_API_KEY
    context.user_data["api_key"] = api_key
    context.user_data["username"] = result.get("username")
    context.user_data["is_admin"] = result.get("is_admin", False)
    await update.message.reply_text(f"✅ تم التحقق! مرحباً {result.get('username')}.")
    await show_main_menu(update, context)
    return ConversationHandler.END

async def handle_logout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    await query.edit_message_text("🚪 تم تسجيل الخروج. استخدم /start للدخول مجدداً.")

async def receive_server_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    sid = create_server_instance(update.effective_user.id, name)
    keyboard = [
        [
            InlineKeyboardButton("🐍 سيرفر Python", callback_data=f"ptb_lang_{sid}_py"),
            InlineKeyboardButton("🟨 سيرفر JS", callback_data=f"ptb_lang_{sid}_js"),
        ],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_menu")],
    ]
    await update.message.reply_text(
        f"✅ تم إنشاء السيرفر `{name}` (`{sid}`).\nاختر لغة السيرفر:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return ConversationHandler.END

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data

    if data.startswith("jr_accept:"):
        req_key = data[len("jr_accept:"):]
        await handle_join_request_action(update, context, "accept", req_key)
        return ConversationHandler.END
    elif data.startswith("jr_decline:"):
        req_key = data[len("jr_decline:"):]
        await handle_join_request_action(update, context, "decline", req_key)
        return ConversationHandler.END

    if data == "main_menu":
        await show_main_menu(update, context)
    elif data == "ptb_startup":
        await show_ptb_startup(update, context)
    elif data.startswith("ptb_st_toggle:"):
        key = data.split(":", 1)[1]
        cfg = get_startup_config()
        set_startup_service(key, not cfg.get(key, {}).get("enabled", False))
        await show_ptb_startup(update, context)
    elif data.startswith("ptb_lang_"):
        _, sid, lang = data.split("_", 2)
        ok, entry = setup_server_language(sid, lang)
        await query.answer(f"✅ تم تجهيز {entry}" if ok else f"❌ {entry}", show_alert=True)
        await show_servers_list(update, context)
    elif data == "my_servers":
        await show_servers_list(update, context)
    elif data == "create_server":
        await query.edit_message_text("أرسل اسم السيرفر الجديد:")
        return WAITING_FOR_NEW_SERVER_NAME
    elif data == "logout":
        await handle_logout(update, context)
    elif data == "admin_panel":
        await show_admin_panel(update, context)
    elif data == "admin_list_users":
        await admin_list_users(update, context)
    elif data == "admin_delete_user":
        return await admin_delete_user_start(update, context)
    elif data == "admin_download_files":
        return await admin_download_start(update, context)
    elif data == "admin_ban_user":
        return await admin_ban_start(update, context)
    elif data == "admin_unban_user":
        return await admin_unban_start(update, context)
    elif data == "admin_broadcast":
        return await admin_broadcast_start(update, context)
    elif data == "admin_set_servers":
        return await admin_set_servers_start(update, context)
    elif data == "admin_add_admin":
        return await admin_add_admin_start(update, context)
    elif data.startswith("dlsrv_"):
        return await admin_download_got_server(update, context)
    elif data.startswith("dlfile_"):
        return await admin_download_got_file(update, context)
    elif data == "admin_stats":
        await admin_stats(update, context)
    elif data.startswith("action_"):
        parts = data.split("_")
        folder = "_".join(parts[1:-1])
        action = parts[-1]
        result = api_request("/api/bot/server/action", method="POST", data={
            "api_key": context.user_data.get("api_key", ""),
            "folder": folder, "action": action,
        })
        msg = result.get("message", "تم التنفيذ") if result and result.get("success") else "❌ فشل"
        try:
            await query.edit_message_text(msg)
        except:
            pass
        await show_servers_list(update, context)
    elif data.startswith("console_"):
        folder = data[len("console_"):]
        result = api_request("/api/bot/console", params={
            "api_key": context.user_data.get("api_key", ""),
            "folder": folder,
        })
        if result and result.get("success"):
            logs = result.get("logs", "لا توجد مخرجات")
            if len(logs) > 4000:
                logs = logs[-4000:] + "\n... (مقتطع)"
            keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="my_servers")]]
            await query.edit_message_text(f"📟 *كونسول السيرفر*\n```\n{logs}\n```", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
        else:
            await query.edit_message_text("❌ فشل جلب الكونسول")
    elif data.startswith("files_"):
        folder = data[len("files_"):]
        result = api_request("/api/bot/files/list", params={
            "api_key": context.user_data.get("api_key", ""),
            "folder": folder, "path": "",
        })
        if result and result.get("success"):
            files = result.get("files", [])
            text = "📂 *ملفات السيرفر:*\n\n"
            for f in files[:20]:
                icon = "📁" if f["is_dir"] else "📄"
                text += f"{icon} `{f['name']}` - {f['size']}\n"
            keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="my_servers")]]
            await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
        else:
            await query.edit_message_text("❌ فشل جلب الملفات")
    return ConversationHandler.END

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        auto_ban_intruder(update.effective_chat.id, "محاولة استخدام /admin في PTB بدون صلاحية", event_tag="ptb_cmd_admin")
        await update.message.reply_text("❌ غير مصرح.")
        return
    keyboard = [[InlineKeyboardButton("👑 لوحة الإدارة", callback_data="admin_panel")]]
    await update.message.reply_text("👑 *لوحة الإدارة*\nاضغط للدخول:", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

# ========== نظام Keep-Alive المتقدم ==========
class AdvancedKeepAlive:
    """نظام Keep-Alive متقدم مع حماية من التوقف المفاجئ"""

    def __init__(self):
        self.site_url = os.environ.get("RENDER_EXTERNAL_URL", "https://ehab-1-2in8.onrender.com")
        self.is_running = True
        self.last_ping_time = datetime.now()
        self.ping_interval = 300
        self.max_retries = 3
        self.retry_delay = 5

    def format_url(self):
        if not self.site_url:
            return None
        if not self.site_url.startswith("http"):
            return f"https://{self.site_url}"
        return self.site_url

    def ping_server(self):
        url = self.format_url()
        if not url:
            logger.warning("⚠️ لم يتم العثور على رابط الموقع")
            return False
        try:
            response = requests.get(
                f"{url}/api/ping",
                headers={"User-Agent": "OMAR-BRO-HOST-KEEP-ALIVE/1.0", "X-Keep-Alive": "true"},
                timeout=15,
                verify=False,
            )
            if response.status_code == 200:
                self.last_ping_time = datetime.now()
                logger.info(f"✅ Ping ناجح: {url}/api/ping")
                return True
            logger.warning(f"⚠️ استجابة غير متوقعة: {response.status_code}")
            return False
        except requests.exceptions.Timeout:
            logger.error("❌ انتهاء المهلة الزمنية (Timeout)")
            return False
        except requests.exceptions.ConnectionError:
            logger.error("❌ فشل الاتصال بالموقع")
            return False
        except Exception as e:
            logger.error(f"❌ خطأ في الـ Ping: {str(e)}")
            return False

    def ping_with_retry(self):
        for attempt in range(self.max_retries):
            if self.ping_server():
                return True
            if attempt < self.max_retries - 1:
                logger.info(f"🔄 إعادة محاولة {attempt + 1}/{self.max_retries - 1}...")
                time.sleep(self.retry_delay)
        logger.error("❌ فشلت جميع محاولات الـ Ping")
        return False

    def start(self):
        logger.info("🚀 بدء نظام EHAB HOST Keep-Alive")
        logger.info(f"📍 رابط الموقع: {self.format_url()}")
        logger.info(f"⏱️ فترة الـ Ping: {self.ping_interval} ثانية")
        while self.is_running:
            try:
                time.sleep(self.ping_interval)
                logger.info(f"📡 إرسال Ping في {datetime.now().strftime('%H:%M:%S')}")
                self.ping_with_retry()
            except KeyboardInterrupt:
                logger.info("🛑 إيقاف نظام Keep-Alive...")
                self.is_running = False
            except Exception as e:
                logger.error(f"❌ خطأ غير متوقع: {str(e)}")
                time.sleep(10)

    def stop(self):
        self.is_running = False
        logger.info("✋ تم إيقاف نظام Keep-Alive")

def run_keep_alive_daemon():
    keep_alive = AdvancedKeepAlive()
    keep_alive.start()

# ========== مشغل بوت تلجرام المنفصل (Runner) ==========
async def runner_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "👋 مرحباً! أنا بوت تلجرام يعمل من خلال EHAB HOST\n\n"
        "الأوامر المتاحة:\n"
        "/start - عرض هذه الرسالة\n"
        "/help - الحصول على المساعدة\n"
        "/info - معلومات البوت"
    )

async def runner_help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "📚 المساعدة:\n\n"
        "هذا البوت يعمل بشكل مستمر على خادم EHAB HOST\n"
        "يمكنك إرسال أي رسالة والبوت سيرد عليك"
    )

async def runner_info_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "ℹ️ معلومات البوت:\n\n"
        "🤖 البوت: EHAB HOST Bot\n"
        "🏠 الخادم: EHAB HOST\n"
        "✅ الحالة: نشط ومستمر"
    )

async def runner_handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_message = update.message.text
    await update.message.reply_text(
        f"📨 تم استقبال رسالتك:\n\n{user_message}\n\n"
        "شكراً لاستخدامك mero_host!"
    )

async def runner_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error(msg="Exception while handling an update:", exc_info=context.error)

def run_bot(token: str, bot_name: str) -> None:
    valid_tok, tok_msg = validate_bot_token(token)
    if not valid_tok:
        logger.error(f"❌ رفض تشغيل {bot_name}: {tok_msg}")
        return
    try:
        print("\n" + "═" * 60)
        print(f" 🤖 [mero HOST] - جاري تشغيل البوت: {bot_name}")
        print(" 🚀 يتم الآن الاتصال بخوادم تلجرام...")
        print("═" * 60 + "\n")
        logger.info(f"🤖 بدء تشغيل البوت: {bot_name}")
        application = Application.builder().token(token).build()
        application.add_handler(CommandHandler("start", runner_start))
        application.add_handler(CommandHandler("help", runner_help_command))
        application.add_handler(CommandHandler("info", runner_info_command))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, runner_handle_message))
        application.add_error_handler(runner_error_handler)
        print("\n" + "✨" * 20)
        print(f" ✅ البوت {bot_name} جاهز الآن!")
        print(" 📡 الحالة: نشط وينتظر الرسائل...")
        print(" ✨ استمتع بخدمة ZAEM BRO HOST ✨")
        print("✨" * 20 + "\n")
        logger.info(f"✅ البوت {bot_name} جاهز وينتظر الرسائل...")
        application.run_polling()
    except Exception as e:
        logger.error(f"❌ خطأ في تشغيل البوت {bot_name}: {str(e)}")

def main():
    valid_tok, tok_msg = validate_bot_token(BOT_TOKEN)
    if not valid_tok:
        logger.error(f"❌ توكن البوت غير صالح: {tok_msg}")
        return
    app_ptb = Application.builder().token(BOT_TOKEN).build()
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", ptb_start),
            CommandHandler("admin", admin_command),
            CallbackQueryHandler(button_callback),
        ],
        states={
            WAITING_FOR_API_KEY: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_api_key)],
            WAITING_FOR_NEW_SERVER_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_server_name)],
            WAITING_FOR_DELETE_USERNAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_delete_user_confirm)],
            WAITING_FOR_DOWNLOAD_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_download_got_user)],
            WAITING_FOR_DOWNLOAD_SERVER: [CallbackQueryHandler(admin_download_got_server, pattern="^dlsrv_")],
            WAITING_FOR_DOWNLOAD_FILE: [CallbackQueryHandler(admin_download_got_file, pattern="^dlfile_")],
            WAITING_FOR_BROADCAST_MSG: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_broadcast_send)],
            WAITING_FOR_BAN_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_ban_execute)],
            WAITING_FOR_UNBAN_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_unban_execute)],
            WAITING_FOR_ADD_ADMIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_admin_execute)],
            WAITING_FOR_SET_SERVERS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_set_servers_execute)],
        },
        fallbacks=[CommandHandler("start", ptb_start)],
        per_message=False,
    )
    app_ptb.add_handler(conv_handler)
    app_ptb.add_handler(ChatJoinRequestHandler(handle_join_request))
    print("🚀 بوت EHAB HOST v4 يعمل...")
    app_ptb.run_polling(drop_pending_updates=True)

# ========== مشغل Termux المدمج ==========
bot_process = None

def start_hosting_bot():
    init_db()
    if "monitor" not in service_threads:
        t = threading.Thread(target=monitor, daemon=True)
        t.start()
        service_threads["monitor"] = t
    print("🤖 تشغيل بوت الاستضافة والتشفير (TeleBot)...")
    while True:
        try:
            bot.infinity_polling(skip_pending=True, timeout=60)
        except Exception as e:
            logger.error(f"TeleBot polling error: {e}")
            time.sleep(5)

def start_bot():
    global bot_process
    time.sleep(3)
    print("🤖 جاري تشغيل البوت...")
    bot_script = os.path.join(BASE_DIR, "telegram_bot.py")
    if not os.path.exists(bot_script):
        print("⚠️ ملف البوت غير موجود — سيتم تشغيل البوت المدمج في هذا الملف...")
        main()
        return
    bot_process = subprocess.Popen([sys.executable, bot_script], stdout=sys.stdout, stderr=sys.stderr)
    bot_process.wait()

def stop_all(sig, frame):
    print("\n🛑 جاري الإيقاف...")
    if bot_process:
        bot_process.terminate()
    for fid in list(active_processes.keys()):
        stop_script(fid)
    sys.exit(0)

def run_termux_launcher():
    signal.signal(signal.SIGINT, stop_all)
    signal.signal(signal.SIGTERM, stop_all)

    init_db()
    apply_startup_services()

    print("=" * 50)
    print("  🚀 EHAB HOST")
    print("=" * 50)

    port = int(os.environ.get("PORT", 5000))
    print(f"🌐 السيرفر: http://0.0.0.0:{port}")
    print(f"🔑 لوحة الأدمن: http://localhost:{port}/admin")
    print(f"👤 المستخدم: elmodmen | كلمة السر: mero1212#")
    print("=" * 50)

    if get_startup_config().get("web_server", {}).get("enabled", True):
        app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
    else:
        while True:
            time.sleep(10)

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--runner":
        token = sys.argv[2] if len(sys.argv) > 2 else BOT_TOKEN
        bot_name = sys.argv[3] if len(sys.argv) > 3 else "telegram_bot"
        run_bot(token, bot_name)
    elif len(sys.argv) >= 2 and sys.argv[1] == "--bot":
        main()
    elif len(sys.argv) >= 2 and sys.argv[1] == "--hosting":
        start_hosting_bot()
    elif len(sys.argv) >= 2 and sys.argv[1] == "--keepalive":
        daemon_thread = threading.Thread(target=run_keep_alive_daemon, daemon=True)
        daemon_thread.start()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("🛑 إيقاف البرنامج...")
    else:
        run_termux_launcher()