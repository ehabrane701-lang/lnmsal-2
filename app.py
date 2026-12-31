import os
import json
import re
import subprocess
import psutil
import socket
import sys
import hashlib
import secrets
import time
import threading
import shutil
import zipfile
import tempfile
import signal
import logging
import sqlite3
import platform
import uuid
import base64
import gc
from logging.handlers import RotatingFileHandler
from datetime import datetime, timedelta
from urllib.parse import quote

import requests
import telebot
from telebot import types
from flask import (
    Flask, request, jsonify, session, redirect, url_for,
    make_response, send_file, Response
)
from sqlalchemy import (
    create_engine, Column, String, Integer, Boolean,
    DateTime, Float, Text, text
)
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_DIR = os.path.join(BASE_DIR, "USERS")
LOGS_DIR = os.path.join(BASE_DIR, "LOGS")
PENDING_BOTS_DIR = os.path.join(BASE_DIR, "pending_bots")
ACTIVE_BOTS_DIR = os.path.join(BASE_DIR, "active_bots")
HOSTING_MANAGER_DIR = os.path.join(BASE_DIR, "hosting_manager")

for directory in [USERS_DIR, LOGS_DIR, PENDING_BOTS_DIR, ACTIVE_BOTS_DIR, HOSTING_MANAGER_DIR]:
    try:
        os.makedirs(directory, exist_ok=True)
    except Exception as e:
        fallback_base = "/tmp/bot_hosting" if os.access("/tmp", os.W_OK) else os.getcwd()
        BASE_DIR = fallback_base
        USERS_DIR = os.path.join(BASE_DIR, "USERS")
        LOGS_DIR = os.path.join(BASE_DIR, "LOGS")
        PENDING_BOTS_DIR = os.path.join(BASE_DIR, "pending_bots")
        ACTIVE_BOTS_DIR = os.path.join(BASE_DIR, "active_bots")
        HOSTING_MANAGER_DIR = os.path.join(BASE_DIR, "hosting_manager")
        for d in [USERS_DIR, LOGS_DIR, PENDING_BOTS_DIR, ACTIVE_BOTS_DIR, HOSTING_MANAGER_DIR]:
            os.makedirs(d, exist_ok=True)
        try:
            sys.stderr.write(f"Fallback directories applied due to: {e}\n")
        except Exception:
            pass
        break

uploaded_files_dir = ACTIVE_BOTS_DIR
BOT_DATA_DB = os.path.join(HOSTING_MANAGER_DIR, "bot_data.db")
CHANNEL_USERNAME = os.environ.get("CHANNEL_USERNAME", "")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "ehab736")
ADMIN_PASSWORD_RAW = os.environ.get("ADMIN_PASSWORD", "ehab736")

# ============== إعداد نظام السجلات (Logging) ==============
STANDARD_LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

def _build_rotating_handler(filename, level=logging.INFO, fmt=STANDARD_LOG_FORMAT):
    handler = RotatingFileHandler(
        os.path.join(LOGS_DIR, filename),
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(fmt))
    return handler

def setup_app_logger():
    log = logging.getLogger("elmodmen_host")
    log.setLevel(logging.INFO)
    log.propagate = False
    if log.handlers:
        return log

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter(STANDARD_LOG_FORMAT))

    app_file_handler = _build_rotating_handler("app.log", level=logging.INFO)
    error_file_handler = _build_rotating_handler("error.log", level=logging.ERROR)
    security_file_handler = _build_rotating_handler("bot_security.log", level=logging.WARNING)

    log.addHandler(console_handler)
    log.addHandler(app_file_handler)
    log.addHandler(error_file_handler)
    log.addHandler(security_file_handler)

    wz_logger = logging.getLogger("werkzeug")
    wz_logger.setLevel(logging.INFO)
    wz_logger.propagate = False
    if not wz_logger.handlers:
        wz_logger.addHandler(console_handler)
        wz_logger.addHandler(app_file_handler)
        wz_logger.addHandler(error_file_handler)

    telebot_logger = telebot.logger
    telebot_logger.setLevel(logging.ERROR)
    telebot_logger.propagate = False
    telebot_logger.handlers.clear()
    telebot_logger.addHandler(console_handler)
    telebot_logger.addHandler(app_file_handler)
    telebot_logger.addHandler(error_file_handler)

    return log

logger = setup_app_logger()
secure_bot_logger = logging.getLogger("SecureBot")
if not secure_bot_logger.handlers:
    secure_bot_logger.setLevel(logging.INFO)
    secure_bot_logger.propagate = False
    sec_handler = _build_rotating_handler("bot_security.log", level=logging.INFO)
    sec_err_handler = _build_rotating_handler("error.log", level=logging.ERROR)
    sec_console = logging.StreamHandler(sys.stdout)
    sec_console.setLevel(logging.INFO)
    sec_console.setFormatter(logging.Formatter(STANDARD_LOG_FORMAT))
    secure_bot_logger.addHandler(sec_handler)
    secure_bot_logger.addHandler(sec_err_handler)
    secure_bot_logger.addHandler(sec_console)

def _install_global_exception_hooks():
    def _sys_excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical("Uncaught main exception", exc_info=(exc_type, exc_value, exc_tb))

    def _thread_excepthook(args):
        if issubclass(args.exc_type, SystemExit):
            return
        logger.error(
            "Uncaught exception in thread %s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_excepthook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_excepthook

_install_global_exception_hooks()

# ============== هياكل بيانات البوت والأمان ==============
bot_scripts = {}
stored_tokens = {}
user_subscriptions = {}
user_files = {}
active_users = set()
banned_users = set()
pending_approvals = {}

bot_locked = False
free_mode = False
bot = None

# ============== Docker Support ==============
DOCKER_AVAILABLE = False
try:
    result_check = subprocess.run(["docker", "info"], capture_output=True, timeout=5)
    DOCKER_AVAILABLE = result_check.returncode == 0
    logger.info("فحص Docker: متاح=%s", DOCKER_AVAILABLE)
except Exception as e:
    DOCKER_AVAILABLE = False
    logger.warning("فحص Docker غير متاح: %s", e, exc_info=True)

def get_container_name(folder):
    digest = hashlib.sha1(folder.encode("utf-8")).hexdigest()[:8]
    clean = re.sub(r"[^a-z0-9_-]", "_", ("elmodmen_" + folder).lower())
    return f"{clean[:54]}_{digest}"[:63]

def generate_dockerfile(language, server_path):
    lang = (language or "").lower()
    if lang == "python":
        return """FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt* ./
RUN pip install --no-cache-dir -r requirements.txt 2>/dev/null || echo "no requirements"
COPY . .
ENV PORT=8080
EXPOSE 8080
CMD ["python", "-u", "main.py"]
"""
    if lang in ("nodejs", "javascript", "js"):
        return """FROM node:20-slim
WORKDIR /app
COPY package*.json ./
RUN npm install --omit=dev 2>/dev/null || echo "no package.json"
COPY . .
ENV PORT=8080
EXPOSE 8080
CMD ["node", "index.js"]
"""
    return None

def create_docker_container(folder, language, path, ram_limit=256, cpu_limit=0.5, storage_limit=100):
    if not DOCKER_AVAILABLE:
        return False, "Docker غير متاح"
    container_name = get_container_name(folder)
    dockerfile_path = os.path.join(path, "Dockerfile")
    if not os.path.exists(dockerfile_path):
        content = generate_dockerfile(language, path)
        if content:
            with open(dockerfile_path, "w", encoding="utf-8") as f:
                f.write(content)
    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True)
    image_digest = hashlib.sha1(folder.encode("utf-8")).hexdigest()[:10]
    image_name = f"elmodmen_{re.sub(r'[^a-z0-9_-]', '_', folder.lower())[:100]}_{image_digest}:latest"
    build_result = subprocess.run(
        ["docker", "build", "-t", image_name, "."],
        cwd=path, capture_output=True, text=True, timeout=300
    )
    if build_result.returncode != 0:
        logger.error("Docker build failed for %s: %s", folder, build_result.stderr[-500:])
        return False, build_result.stderr[-500:]
    run_cmd = [
        "docker", "run", "-d",
        "--name", container_name,
        "--memory", f"{ram_limit}m",
        "--cpus", str(cpu_limit),
        "--security-opt", "no-new-privileges",
        "--tmpfs", "/tmp:size=50m",
        "-v", f"{path}:/app",
        image_name
    ]
    run_result = subprocess.run(run_cmd, capture_output=True, text=True, timeout=30)
    if run_result.returncode != 0:
        logger.error("Docker run failed for %s: %s", folder, run_result.stderr[-500:])
        return False, run_result.stderr[-500:]
    return True, run_result.stdout.strip()

def stop_docker_container(folder):
    if DOCKER_AVAILABLE:
        res = subprocess.run(["docker", "stop", get_container_name(folder)], capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            logger.warning("Docker stop warning for %s: %s", folder, (res.stderr or "").strip())

def remove_docker_container(folder):
    if DOCKER_AVAILABLE:
        cname = get_container_name(folder)
        image_digest = hashlib.sha1(folder.encode("utf-8")).hexdigest()[:10]
        iname = f"elmodmen_{re.sub(r'[^a-z0-9_-]', '_', folder.lower())[:100]}_{image_digest}:latest"
        subprocess.run(["docker", "stop", cname], capture_output=True, timeout=15)
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True, timeout=10)
        subprocess.run(["docker", "rmi", "-f", iname], capture_output=True, timeout=10)

def get_docker_logs(folder, lines=500):
    if not DOCKER_AVAILABLE:
        return None
    res = subprocess.run(
        ["docker", "logs", "--tail", str(lines), get_container_name(folder)],
        capture_output=True, text=True, timeout=10
    )
    if res.returncode != 0:
        logger.warning("Docker logs failed for %s: %s", folder, (res.stderr or "").strip())
        return None
    return (res.stdout + res.stderr)[-10000:]

def get_docker_stats(folder):
    if not DOCKER_AVAILABLE:
        return None
    res = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", '{"cpu":"{{.CPUPerc}}","mem":"{{.MemUsage}}"}', get_container_name(folder)],
        capture_output=True, text=True, timeout=10
    )
    if res.returncode == 0 and res.stdout.strip():
        try:
            return json.loads(res.stdout.strip())
        except Exception as e:
            logger.error("Failed parsing docker stats for %s: %s", folder, e, exc_info=True)
            return None
    return None

def is_docker_running(folder):
    if not DOCKER_AVAILABLE:
        return False
    res = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Running}}", get_container_name(folder)],
        capture_output=True, text=True, timeout=5
    )
    return res.stdout.strip() == "true"

# ============== تهيئة Flask وقاعدة البيانات ==============
app = Flask(__name__, static_folder=BASE_DIR)
app.secret_key = os.environ.get("SECRET_KEY", "ELMODMEN_HOST_STABLE_SECRET_KEY_2026")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{os.path.join(BASE_DIR, 'db.sqlite')}"
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=10)
db_session = scoped_session(sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False))
Base = declarative_base()
Base.query = db_session.query_property()

@app.after_request
def add_cors_headers(response):
    response.headers.setdefault("Access-Control-Allow-Origin", "*")
    response.headers.setdefault("Access-Control-Allow-Headers", "Content-Type, Authorization, X-API-Key")
    response.headers.setdefault("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, PATCH, OPTIONS")
    return response

@app.teardown_appcontext
def shutdown_session(exception=None):
    if exception is not None:
        logger.error("استثناء أثناء الطلب: %s", exception, exc_info=True)
    db_session.remove()

@app.errorhandler(Exception)
def handle_unhandled_exception(e):
    logger.exception("خطأ غير معالج: %s", e)
    return jsonify({"success": False, "message": "حدث خطأ داخلي في السيرفر"}), 500

# ============== الجداول ==============
class User(Base):
    __tablename__ = "users"
    username = Column(String(50), primary_key=True)
    email = Column(String(120), nullable=True)
    password = Column(String(128), nullable=False)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)
    max_servers = Column(Integer, default=3)
    expiry_days = Column(Integer, default=365)
    last_login = Column(DateTime, nullable=True)
    telegram_id = Column(String(50), nullable=True)
    api_key = Column(String(128), nullable=True)
    is_unlimited = Column(Boolean, default=False)
    max_file_size_mb = Column(Integer, default=100)
    is_vip = Column(Boolean, default=False)
    is_banned = Column(Boolean, default=False)
    ban_ip = Column(String(100), nullable=True)
    ban_reason = Column(String(200), nullable=True)
    is_pending = Column(Boolean, default=False)

class Server(Base):
    __tablename__ = "servers"
    folder = Column(String(120), primary_key=True)
    owner = Column(String(50), nullable=False)
    name = Column(String(100), nullable=False)
    path = Column(String(500), nullable=False)
    type = Column(String(20), default="Python")
    language = Column(String(20), default="python")
    status = Column(String(20), default="Stopped")
    created_at = Column(DateTime, default=datetime.now)
    startup_file = Column(String(200), default="")
    pid = Column(Integer, nullable=True)
    port = Column(Integer, nullable=True)
    plan = Column(String(20), default="free")
    storage_limit = Column(Integer, default=100)
    ram_limit = Column(Integer, default=256)
    cpu_limit = Column(Float, default=0.5)
    start_time = Column(Float, nullable=True)

class Notification(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    is_read = Column(Boolean, default=False)

class Log(Base):
    __tablename__ = "logs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    message = Column(Text)
    timestamp = Column(DateTime, default=datetime.now)

Base.metadata.create_all(bind=engine)

for alter_sql in [
    "ALTER TABLE servers ADD COLUMN language VARCHAR(20) DEFAULT 'python'",
    "ALTER TABLE users ADD COLUMN is_pending BOOLEAN DEFAULT 0",
    "ALTER TABLE users ADD COLUMN email VARCHAR(120)"
]:
    try:
        with engine.begin() as conn:
            conn.execute(text(alter_sql))
    except Exception as e:
        logger.debug("Migration skipped or failed (%s): %s", alter_sql, e)

def hash_password(pw):
    return hashlib.sha256(pw.encode("utf-8")).hexdigest()

def create_default_admin():
    try:
        if not db_session.query(User).filter_by(username=ADMIN_USERNAME).first():
            admin = User(
                username=ADMIN_USERNAME,
                email="admin@ehabhost.local",
                password=hash_password(ADMIN_PASSWORD_RAW),
                is_admin=True,
                max_servers=999999,
                expiry_days=3650,
                is_unlimited=True,
                max_file_size_mb=500,
                api_key=secrets.token_hex(24)
            )
            db_session.add(admin)
            db_session.commit()
    except Exception as e:
        db_session.rollback()
        logger.exception("فشل إنشاء المسؤول: %s", e)

create_default_admin()

def get_auth_user():
    u = session.get("username")
    if u:
        return u
    api_key = (
        request.headers.get("X-API-Key")
        or request.args.get("api_key")
        or ""
    ).strip()
    auth_header = request.headers.get("Authorization", "")
    if not api_key and auth_header.lower().startswith("bearer "):
        api_key = auth_header[7:].strip()
    if api_key:
        user = db_session.query(User).filter_by(api_key=api_key).first()
        if user and not user.is_banned:
            return user.username
    return None

# ============== الحماية من الملفات الضارة والمسارات (عزل كامل لكل مستخدم) ==============
BLOCKED_PATTERNS = [
    ".env", ".key", ".pem", ".p12", ".pfx", "id_rsa", "id_ed25519",
    "credentials", "secrets", "shadow", "passwd", "htpasswd"
]
DANGEROUS_EXTENSIONS = {".exe", ".dll", ".bat", ".cmd", ".scr", ".com", ".msi", ".vbs"}

def is_safe_path(base_dir, target_path):
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(target_path)
    return target_real == base_real or target_real.startswith(base_real + os.sep)

def get_user_root_dir(username):
    safe_user = re.sub(r"[^A-Za-z0-9_-]", "_", str(username or "guest"))
    root = os.path.join(USERS_DIR, safe_user)
    os.makedirs(os.path.join(root, "SERVERS"), exist_ok=True)
    os.makedirs(os.path.join(root, "PENDING_BOTS"), exist_ok=True)
    os.makedirs(os.path.join(root, "ACTIVE_BOTS"), exist_ok=True)
    return root

def is_user_isolated_path(username, target_path):
    return is_safe_path(get_user_root_dir(username), target_path)

def scan_malicious_content(filename, content_bytes):
    lower_name = (filename or "").lower()
    _, ext = os.path.splitext(lower_name)
    if ext in DANGEROUS_EXTENSIONS:
        return False, f"الامتداد {ext} محظور لأسباب أمنية"
    for pat in BLOCKED_PATTERNS:
        if pat in lower_name:
            return False, f"اسم الملف يحتوي على نمط حساس محظور ({pat})"
    sample = content_bytes[:65536].decode("utf-8", errors="ignore")
    signatures = [
        r"rm\s+-rf\s+/", r":\(\)\{\s*:\|\:&\s*\};:",
        r"eval\s*\(\s*base64_decode", r'subprocess\.call\(\s*\[?["\']?rm["\']?',
        r"wget\s+http.*\|\s*sh", r"curl\s+http.*\|\s*sh"
    ]
    for sig in signatures:
        if re.search(sig, sample, re.IGNORECASE):
            return False, "تم رصد محتوى ضار محتمل داخل الملف"
    return True, "OK"

def sanitize_name(name):
    name = os.path.basename((name or "").strip())
    name = re.sub(r"[^A-Za-z0-9\-\_\.\u0600-\u06FF]", "_", name)
    return name[:180]

def get_user(username):
    return db_session.query(User).filter_by(username=username).first()

def get_user_servers_dir(username):
    path = os.path.join(get_user_root_dir(username), "SERVERS")
    os.makedirs(path, exist_ok=True)
    return path

def is_admin(username):
    if username == ADMIN_USERNAME:
        return True
    u = get_user(username)
    return bool(u and u.is_admin)

def get_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception as e:
        logger.warning("Failed to detect local IP: %s", e)
        return "127.0.0.1"

def get_public_ip():
    try:
        return requests.get("https://api.ipify.org", timeout=2).text.strip()
    except Exception as e:
        logger.warning("Failed to detect public IP: %s", e)
        return get_ip()

PORT_RANGE_START = 8100
PORT_RANGE_END = 9100
port_alloc_lock = threading.Lock()

def get_assigned_port():
    with port_alloc_lock:
        used = {srv.port for srv in db_session.query(Server).all() if srv.port}
        for port in range(PORT_RANGE_START, PORT_RANGE_END):
            if port not in used:
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(0.1)
                        if s.connect_ex(("127.0.0.1", port)) != 0:
                            return port
                except Exception as e:
                    logger.debug("Port check fallback on %s: %s", port, e)
                    return port
        return PORT_RANGE_START

# ============== قاعدة بيانات ووظائف الأمان للبوت (SQLite معزول) ==============
bot_db_lock = threading.Lock()

def _bot_conn():
    return sqlite3.connect(BOT_DATA_DB, timeout=30, check_same_thread=False)

def init_db():
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, expiry TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS user_files (user_id INTEGER, file_name TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS active_users (user_id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE IF NOT EXISTS banned_users (user_id INTEGER PRIMARY KEY, reason TEXT, ban_date TEXT)")
            c.execute("""
                CREATE TABLE IF NOT EXISTS pending_uploads (
                    user_id INTEGER,
                    file_name TEXT,
                    temp_path TEXT,
                    libraries TEXT,
                    request_time TEXT,
                    PRIMARY KEY (user_id, file_name)
                )
            """)
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل في تهيئة قاعدة بيانات البوت: %s", e, exc_info=True)
            raise
        finally:
            conn.close()

def save_pending_upload(user_id, file_name, temp_path, libraries):
    try:
        safe_fname = sanitize_name(file_name)
        user_pending_dir = os.path.join(get_user_root_dir(str(user_id)), "PENDING_BOTS")
        os.makedirs(user_pending_dir, exist_ok=True)
        isolated_temp = os.path.join(user_pending_dir, safe_fname)
        if temp_path and os.path.exists(temp_path) and os.path.abspath(temp_path) != os.path.abspath(isolated_temp):
            shutil.copy2(temp_path, isolated_temp)
            temp_path = isolated_temp
        with bot_db_lock:
            conn = _bot_conn()
            try:
                c = conn.cursor()
                libraries_str = json.dumps(libraries or [])
                c.execute("""
                    INSERT OR REPLACE INTO pending_uploads
                    (user_id, file_name, temp_path, libraries, request_time)
                    VALUES (?, ?, ?, ?, ?)
                """, (user_id, safe_fname, temp_path, libraries_str, datetime.now().isoformat()))
                conn.commit()
            finally:
                conn.close()
        secure_bot_logger.info(f"تم حفظ طلب الرفع للمستخدم {user_id} - الملف: {safe_fname}")
    except Exception as e:
        secure_bot_logger.error(f"فشل في حفظ طلب الرفع: {e}", exc_info=True)

def load_pending_uploads():
    try:
        with bot_db_lock:
            conn = _bot_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT * FROM pending_uploads")
                uploads = c.fetchall()
            finally:
                conn.close()
        result = {}
        for user_id, file_name, temp_path, libraries_str, request_time in uploads:
            libraries = json.loads(libraries_str) if libraries_str else []
            result[(user_id, file_name)] = {
                "temp_path": temp_path,
                "libraries": libraries,
                "request_time": datetime.fromisoformat(request_time)
            }
        secure_bot_logger.info(f"تم تحميل {len(result)} طلب رفع من قاعدة البيانات")
        return result
    except Exception as e:
        secure_bot_logger.error(f"فشل في تحميل طلبات الرفع: {e}", exc_info=True)
        return {}

def remove_pending_upload(user_id, file_name):
    try:
        with bot_db_lock:
            conn = _bot_conn()
            try:
                c = conn.cursor()
                c.execute("DELETE FROM pending_uploads WHERE user_id = ? AND file_name = ?", (user_id, file_name))
                conn.commit()
            finally:
                conn.close()
        secure_bot_logger.info(f"تم حذف طلب الرفع للمستخدم {user_id} - الملف: {file_name}")
    except Exception as e:
        secure_bot_logger.error(f"فشل في حذف طلب الرفع: {e}", exc_info=True)

def cleanup_old_requests():
    try:
        with bot_db_lock:
            conn = _bot_conn()
            try:
                c = conn.cursor()
                week_ago = (datetime.now() - timedelta(days=7)).isoformat()
                c.execute("SELECT user_id, file_name, temp_path FROM pending_uploads WHERE request_time < ?", (week_ago,))
                old_requests = c.fetchall()
                for user_id, file_name, temp_path in old_requests:
                    user_root = get_user_root_dir(str(user_id))
                    if temp_path and os.path.exists(temp_path) and is_safe_path(user_root, temp_path):
                        try:
                            if os.path.isdir(temp_path):
                                shutil.rmtree(temp_path)
                            else:
                                os.remove(temp_path)
                        except Exception as e:
                            secure_bot_logger.error(f"فشل في حذف الملف المؤقت {temp_path}: {e}", exc_info=True)
                    pending_file_path = os.path.join(user_root, "PENDING_BOTS", sanitize_name(file_name))
                    if os.path.exists(pending_file_path) and is_safe_path(user_root, pending_file_path):
                        try:
                            if os.path.isdir(pending_file_path):
                                shutil.rmtree(pending_file_path)
                            else:
                                os.remove(pending_file_path)
                        except Exception as e:
                            secure_bot_logger.error(f"فشل في حذف الملف من pending_bots: {e}", exc_info=True)
                c.execute("DELETE FROM pending_uploads WHERE request_time < ?", (week_ago,))
                deleted_count = len(old_requests)
                conn.commit()
            finally:
                conn.close()
        secure_bot_logger.info(f"تم تنظيف {deleted_count} طلب قديم")
        return deleted_count
    except Exception as e:
        secure_bot_logger.error(f"فشل في تنظيف الطلبات القديمة: {e}", exc_info=True)
        return 0

def load_data():
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM subscriptions")
            for user_id, expiry in c.fetchall():
                user_subscriptions[user_id] = {"expiry": datetime.fromisoformat(expiry)}
            c.execute("SELECT * FROM user_files")
            for user_id, file_name in c.fetchall():
                user_files.setdefault(user_id, []).append(file_name)
            c.execute("SELECT * FROM active_users")
            for (user_id,) in c.fetchall():
                active_users.add(user_id)
            c.execute("SELECT user_id FROM banned_users")
            for (user_id,) in c.fetchall():
                banned_users.add(user_id)
        except Exception as e:
            secure_bot_logger.error("فشل في تحميل بيانات البوت: %s", e, exc_info=True)
        finally:
            conn.close()

    global pending_approvals
    pending_uploads = load_pending_uploads()
    for key, value in pending_uploads.items():
        pending_approvals[key] = value
    secure_bot_logger.info(f"تم تحميل {len(pending_approvals)} طلب معلق")
    cleaned_count = cleanup_old_requests()
    if cleaned_count > 0:
        secure_bot_logger.info(f"تم تنظيف {cleaned_count} طلب قديم عند بدء التشغيل")

def save_subscription(user_id, expiry):
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR REPLACE INTO subscriptions (user_id, expiry) VALUES (?, ?)", (user_id, expiry.isoformat()))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل حفظ الاشتراك للمستخدم %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def remove_subscription_db(user_id):
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM subscriptions WHERE user_id = ?", (user_id,))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل حذف الاشتراك للمستخدم %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def save_user_file(user_id, file_name):
    safe_name = sanitize_name(file_name)
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT INTO user_files (user_id, file_name) VALUES (?, ?)", (user_id, safe_name))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل حفظ ملف المستخدم %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def remove_user_file_db(user_id, file_name):
    safe_name = sanitize_name(file_name)
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM user_files WHERE user_id = ? AND file_name = ?", (user_id, safe_name))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل حذف ملف المستخدم %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def add_active_user(user_id):
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO active_users (user_id) VALUES (?)", (user_id,))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل إضافة مستخدم نشط %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def remove_active_user(user_id):
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM active_users WHERE user_id = ?", (user_id,))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل إزالة مستخدم نشط %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()

def ban_user(user_id, reason):
    banned_users.add(user_id)
    with bot_db_lock:
        conn = _bot_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR REPLACE INTO banned_users (user_id, reason, ban_date) VALUES (?, ?, ?)", (user_id, reason, datetime.now().isoformat()))
            conn.commit()
        except Exception as e:
            secure_bot_logger.error("فشل حظر المستخدم %s: %s", user_id, e, exc_info=True)
        finally:
            conn.close()
    secure_bot_logger.warning(f"تم حظر المستخدم {user_id} بسبب: {reason}")

def unban_user(user_id):
    if user_id in banned_users:
        banned_users.remove(user_id)
        with bot_db_lock:
            conn = _bot_conn()
            try:
                c = conn.cursor()
                c.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
                conn.commit()
            except Exception as e:
                secure_bot_logger.error("فشل إلغاء حظر المستخدم %s: %s", user_id, e, exc_info=True)
            finally:
                conn.close()
        secure_bot_logger.info(f"تم إلغاء حظر المستخدم {user_id}")
        return True
    return False

def is_user_subscribed_to_channel(user_id):
    if not bot or not CHANNEL_USERNAME:
        return True
    try:
        chat_member = bot.get_chat_member(CHANNEL_USERNAME, user_id)
        return chat_member.status in ["member", "administrator", "creator"]
    except Exception as e:
        secure_bot_logger.error(f"فشل في التحقق من اشتراك المستخدم في القناة: {e}", exc_info=True)
        return False

def extract_imports_from_file(file_path):
    """استخراج جميع المكتبات المستوردة من ملف بايثون"""
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as file:
            content = file.read()
        import_patterns = [
            r"^\s*import\s+(\w+)",
            r"^\s*from\s+(\w+)\s+import",
            r"^\s*import\s+(\w+\.\w+)",
            r"^\s*from\s+(\w+\.\w+)\s+import"
        ]
        imports = []
        for pattern in import_patterns:
            imports.extend(re.findall(pattern, content, re.MULTILINE))
        standard_libs = {
            "os", "sys", "re", "json", "time", "datetime", "math", "random",
            "threading", "subprocess", "shutil", "tempfile", "logging",
            "hashlib", "socket", "platform", "uuid", "base64", "sqlite3",
            "urllib", "itertools", "collections", "functools", "operator",
            "pathlib", "typing", "enum", "calendar", "csv", "html", "http",
            "email", "ssl", "zipfile", "gzip", "tarfile", "pickle",
            "shelve", "dbm", "xml", "webbrowser", "cgi", "cgitb",
            "wsgiref", "ftplib", "poplib", "imaplib", "nntplib",
            "smtplib", "telnetlib", "select", "selectors", "asyncio",
            "signal", "mmap", "errno", "glob", "fnmatch", "linecache",
            "shlex", "stat", "filecmp", "fileinput", "ast", "symtable",
            "symbol", "token", "keyword", "tokenize", "py_compile",
            "compileall", "dis", "pickletools", "code", "codeop",
            "resource", "getopt", "argparse", "getpass", "ctypes",
            "struct", "weakref", "types", "copy", "pprint", "reprlib",
            "numbers", "cmath", "decimal", "fractions", "statistics",
            "bisect", "array", "graphlib"
        }
        filtered_imports = []
        for lib in set(imports):
            base_lib = lib.split(".")[0]
            if base_lib not in standard_libs:
                filtered_imports.append(lib)
        return filtered_imports
    except Exception as e:
        secure_bot_logger.error(f"خطأ في استخراج المكتبات من {file_path}: {e}", exc_info=True)
        return []

# ============== دعم ملفات JS ومكتبات Node.js تلقائياً ==============
DEFAULT_JS_DEPENDENCIES = {
    "express": "^4.21.2",
    "socket.io": "^4.8.1",
    "ws": "^8.18.0",
    "uuid": "^11.0.3",
    "multer": "^1.4.5-lts.1",
}

def extract_js_imports(server_path):
    """استخراج حزم npm المطلوبة من ملفات .js داخل مجلد السيرفر"""
    builtin_node = {
        "http", "https", "fs", "path", "url", "os", "events", "stream",
        "crypto", "util", "child_process", "querystring", "zlib", "net",
        "tls", "dns", "assert", "buffer", "timers", "readline", "perf_hooks"
    }
    found = set()
    if not os.path.exists(server_path):
        return found
    for root, _, files in os.walk(server_path):
        if "node_modules" in root:
            continue
        for fname in files:
            if not fname.endswith(".js"):
                continue
            fp = os.path.join(root, fname)
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                for m in re.findall(r"""require\(\s*["']([@a-zA-Z0-9._/-]+)["']\s*\)""", content):
                    pkg = m.split("/")[0] if not m.startswith("@") else "/".join(m.split("/")[:2])
                    if pkg and pkg not in builtin_node and not m.startswith("."):
                        found.add(pkg)
                for m in re.findall(r"""from\s+["']([@a-zA-Z0-9._/-]+)["']""", content):
                    pkg = m.split("/")[0] if not m.startswith("@") else "/".join(m.split("/")[:2])
                    if pkg and pkg not in builtin_node and not m.startswith("."):
                        found.add(pkg)
            except Exception as e:
                logger.warning("فشل فحص استيرادات JS في %s: %s", fp, e)
    return found

def ensure_js_project_ready(server_path, log_handle=None):
    """تأكيد وجود package.json بالحزم المطلوبة وتثبيت node_modules تلقائياً"""
    pkg_path = os.path.join(server_path, "package.json")
    detected = extract_js_imports(server_path)
    deps = dict(DEFAULT_JS_DEPENDENCIES)
    for pkg in detected:
        if pkg not in deps:
            deps[pkg] = "latest"

    if not os.path.exists(pkg_path):
        pkg_data = {
            "name": os.path.basename(server_path) or "js-app",
            "version": "1.0.0",
            "main": "index.js",
            "scripts": {"start": "node index.js"},
            "dependencies": deps,
        }
        with open(pkg_path, "w", encoding="utf-8") as f:
            json.dump(pkg_data, f, indent=2, ensure_ascii=False)
    else:
        try:
            with open(pkg_path, "r", encoding="utf-8", errors="ignore") as f:
                pkg_data = json.load(f)
            if not isinstance(pkg_data, dict):
                pkg_data = {}
            cur_deps = pkg_data.get("dependencies") or {}
            changed = False
            for k, v in deps.items():
                if k not in cur_deps:
                    cur_deps[k] = v
                    changed = True
            if changed or "dependencies" not in pkg_data:
                pkg_data["dependencies"] = cur_deps
                with open(pkg_path, "w", encoding="utf-8") as f:
                    json.dump(pkg_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning("تعذر تحديث package.json في %s: %s", server_path, e)

    npm_bin = shutil.which("npm")
    if not npm_bin:
        if log_handle:
            log_handle.write("[WARN] npm غير متوفر في البيئة الحالية.\n")
            log_handle.flush()
        return False

    node_modules_dir = os.path.join(server_path, "node_modules")
    missing_pkgs = [p for p in ("express", "socket.io", "ws", "uuid", "multer") if not os.path.exists(os.path.join(node_modules_dir, p))]
    if not os.path.exists(node_modules_dir) or missing_pkgs:
        if log_handle:
            log_handle.write(f"[AUTO-INSTALL] تثبيت حزم Node.js تلقائياً في {server_path}...\n")
            log_handle.flush()
        try:
            res = subprocess.run(
                [npm_bin, "install", "--no-audit", "--no-fund"],
                cwd=server_path, capture_output=True, text=True, timeout=300
            )
            if log_handle:
                if res.stdout:
                    log_handle.write(res.stdout[-4000:] + "\n")
                if res.stderr:
                    log_handle.write(res.stderr[-4000:] + "\n")
                log_handle.flush()
            return res.returncode == 0
        except Exception as e:
            logger.error("فشل تثبيت حزم Node.js في %s: %s", server_path, e, exc_info=True)
            if log_handle:
                log_handle.write(f"[ERROR] npm install failed: {e}\n")
                log_handle.flush()
            return False
    return True

def modify_bot_database_path(script_path, new_db_path, bot_folder):
    """تعديل مسار قاعدة البيانات والملفات ليكون كل شيء في مجلد البوت المعزول"""
    try:
        with open(script_path, "r", encoding="utf-8", errors="ignore") as file:
            content = file.read()

        data_dir = os.path.join(bot_folder, "data")
        logs_dir = os.path.join(bot_folder, "logs")
        temp_dir = os.path.join(bot_folder, "temp")
        assets_dir = os.path.join(bot_folder, "assets")
        for directory in [data_dir, logs_dir, temp_dir, assets_dir]:
            os.makedirs(directory, exist_ok=True)

        db_file_name = os.path.basename(new_db_path)
        patterns = [
            (r'sqlite3\.connect\(["\']([^"\']*\.db)["\']\)', f'sqlite3.connect(os.path.join(BASE_DIR, "{db_file_name}"))'),
            (r'sqlite3\.connect\(["\']([^"\']*\.sqlite)["\']\)', f'sqlite3.connect(os.path.join(BASE_DIR, "{db_file_name}"))'),
        ]
        modified_content = content
        for pattern, replacement in patterns:
            modified_content = re.sub(pattern, replacement, modified_content)

        setup_code = f"""
# ✅ إعدادات المسارات - مضافة تلقائياً
import os as _os
import sqlite3 as _sqlite3

BASE_DIR = _os.path.dirname(_os.path.abspath(__file__))
DATA_DIR = _os.path.join(BASE_DIR, "data")
LOGS_DIR = _os.path.join(BASE_DIR, "logs")
TEMP_DIR = _os.path.join(BASE_DIR, "temp")
ASSETS_DIR = _os.path.join(BASE_DIR, "assets")
DB_PATH = _os.path.join(BASE_DIR, "{db_file_name}")

for _d in [DATA_DIR, LOGS_DIR, TEMP_DIR, ASSETS_DIR]:
    _os.makedirs(_d, exist_ok=True)
"""
        lines = modified_content.splitlines()
        imports_end = 0
        for i, line in enumerate(lines):
            if line.startswith(("import ", "from ")) or not line.strip():
                imports_end = i
            else:
                break
        lines.insert(imports_end + 1, setup_code)
        modified_script_path = os.path.join(bot_folder, f"modified_{sanitize_name(os.path.basename(script_path))}")
        with open(modified_script_path, "w", encoding="utf-8") as file:
            file.write("\n".join(lines))
        secure_bot_logger.info(f"✅ تم إعداد البوت بمسارات منفصلة في: {bot_folder}")
        return modified_script_path
    except Exception as e:
        secure_bot_logger.error(f"❌ فشل في تعديل مسارات البوت: {e}", exc_info=True)
        return script_path

def install_libraries(libraries):
    results = []
    for lib in libraries:
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", lib])
            results.append(f"✅ {lib} - تم التثبيت بنجاح")
            secure_bot_logger.info(f"تم تثبيت المكتبة {lib} بنجاح")
        except subprocess.CalledProcessError:
            try:
                subprocess.check_call([sys.executable, "-m", "pip", "install", lib, "--upgrade"])
                results.append(f"✅ {lib} - تم التثبيت مع التحديث")
            except subprocess.CalledProcessError as e:
                secure_bot_logger.error("فشل تثبيت المكتبة %s بعد التحديث: %s", lib, e, exc_info=True)
                results.append(f"❌ {lib} - فشل في التثبيت: {e}")
        except Exception as e:
            secure_bot_logger.error("خطأ غير متوقع أثناء تثبيت %s: %s", lib, e, exc_info=True)
            results.append(f"❌ {lib} - خطأ: {e}")
    return results

def install_single_library(library_name):
    try:
        result = subprocess.run([
            sys.executable, "-m", "pip", "install", library_name,
            "--no-cache-dir", "--timeout", "30", "--retries", "1", "--user"
        ], capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            return f"✅ تم تثبيت المكتبة {library_name} بنجاح"
        result = subprocess.run([
            sys.executable, "-m", "pip", "install", library_name,
            "--no-dependencies", "--no-cache-dir", "--user"
        ], capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            return f"✅ تم تثبيت {library_name} (بدون تبعيات)"
        secure_bot_logger.warning("فشل تثبيت %s: %s", library_name, (result.stderr or "")[-200:])
        return f"❌ فشل في تثبيت {library_name}"
    except subprocess.TimeoutExpired:
        secure_bot_logger.error("انتهى وقت تثبيت المكتبة %s", library_name)
        return f"⏰ انتهى وقت تثبيت {library_name}"
    except Exception as e:
        secure_bot_logger.error("خطأ في تثبيت %s: %s", library_name, e, exc_info=True)
        return f"❌ خطأ في تثبيت {library_name}: {str(e)[:50]}"

def install_libraries_safe(libraries):
    results = []
    for i, lib in enumerate(libraries):
        try:
            if i > 0:
                time.sleep(10)
            memory = psutil.virtual_memory()
            if memory.percent > 80:
                secure_bot_logger.warning("إيقاف تثبيت المكتبات بسبب ارتفاع الذاكرة: %s%%", memory.percent)
                results.append(f"🛑 إيقاف التثبيت - الذاكرة {memory.percent}%")
                break
            secure_bot_logger.info(f"جاري تثبيت المكتبة {i+1}/{len(libraries)}: {lib}")
            result = subprocess.run([
                sys.executable, "-m", "pip", "install", lib,
                "--no-cache-dir", "--timeout", "45", "--user", "--no-warn-script-location"
            ], capture_output=True, text=True, timeout=90)
            if result.returncode == 0:
                results.append(f"✅ {lib} - ناجح")
            else:
                alt = subprocess.run([
                    sys.executable, "-m", "pip", "install", lib, "--no-dependencies", "--user"
                ], capture_output=True, text=True, timeout=60)
                results.append(f"✅ {lib} - ناجح (بدون تبعيات)" if alt.returncode == 0 else f"❌ {lib} - فشل")
        except Exception as e:
            secure_bot_logger.error("خطأ أثناء التثبيت الآمن للمكتبة %s: %s", lib, e, exc_info=True)
            results.append(f"❌ {lib} - خطأ: {str(e)[:30]}")
    return results

init_db()
load_data()

# ============== تشغيل ومراقبة السيرفرات ==============
running_procs = {}
running_log_handles = {}
TELEGRAM_BOTS = {}
BOTS_CONFIG_FILE = os.path.join(BASE_DIR, "bots_config.json")

def load_bots_config():
    if os.path.exists(BOTS_CONFIG_FILE):
        try:
            with open(BOTS_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error("فشل قراءة bots_config.json: %s", e, exc_info=True)
    return {}

def save_bots_config(cfg):
    try:
        with open(BOTS_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error("فشل حفظ bots_config.json: %s", e, exc_info=True)

def start_server_process(folder):
    srv = db_session.query(Server).filter_by(folder=folder).first()
    if not srv:
        return False
    if DOCKER_AVAILABLE and srv.plan != "free":
        ok, err = create_docker_container(folder, srv.language, srv.path, srv.ram_limit, srv.cpu_limit, srv.storage_limit)
        if ok:
            srv.status = "Running"
            srv.pid = None
            srv.start_time = time.time()
            db_session.commit()
            return True
        logger.warning("Docker start fallback for %s: %s", folder, err)

    main_file = srv.startup_file
    entries = os.listdir(srv.path) if os.path.exists(srv.path) else []
    lang = (srv.language or "python").lower()
    if not main_file:
        if lang == "python":
            pys = [f for f in entries if f.endswith(".py") and f not in ("out.log", "server.log", "meta.json")]
            if pys:
                main_file = "main.py" if "main.py" in pys else pys[0]
        elif lang in ("nodejs", "javascript", "js"):
            for cand in ("index.js", "app.js", "server.js"):
                if cand in entries:
                    main_file = cand
                    break
            if not main_file:
                js_files = [f for f in entries if f.endswith(".js")]
                if js_files:
                    main_file = js_files[0]
        elif lang == "php":
            if "index.php" in entries:
                main_file = "index.php"
        if main_file:
            srv.startup_file = main_file
            db_session.commit()
        else:
            logger.warning("لا يوجد ملف تشغيل رئيسي للسيرفر %s", folder)
            return False

    file_path = os.path.join(srv.path, main_file)
    if not is_user_isolated_path(srv.owner, file_path) or not os.path.exists(file_path):
        logger.warning("ملف التشغيل غير موجود أو خارج العزل: %s", file_path)
        return False

    port = srv.port or get_assigned_port()
    srv.port = port
    db_session.commit()

    log_path = os.path.join(srv.path, "out.log")
    log_file = open(log_path, "a", encoding="utf-8")
    sep = "=" * 50
    log_file.write(f"\n{sep}\n🚀 بدء التشغيل - {datetime.now()}\n📁 {main_file} | 🔌 {port} | 🌐 {srv.language}\n{sep}\n")
    log_file.flush()

    env = os.environ.copy()
    env["PORT"] = str(port)
    env["SERVER_PORT"] = str(port)
    env["BASE_PATH"] = f"/p/{folder}"
    env["NODE_PATH"] = os.path.join(srv.path, "node_modules")

    if lang in ("nodejs", "javascript", "js"):
        ensure_js_project_ready(srv.path, log_file)
        cmd = ["node", main_file]
    elif lang == "php":
        cmd = ["php", "-S", f"0.0.0.0:{port}", "-t", srv.path]
    else:
        cmd = [sys.executable, "-u", main_file]

    try:
        proc = subprocess.Popen(
            cmd, cwd=srv.path, stdout=log_file, stderr=subprocess.STDOUT,
            env=env, preexec_fn=os.setsid if hasattr(os, "setsid") else None
        )
    except Exception as e:
        logger.error("فشل تشغيل عملية السيرفر %s: %s", folder, e, exc_info=True)
        try:
            log_file.close()
        except Exception:
            pass
        return False

    old_handle = running_log_handles.pop(folder, None)
    if old_handle:
        try:
            old_handle.close()
        except Exception as e:
            logger.warning("فشل إغلاق ملف السجل القديم لـ %s: %s", folder, e)
    running_log_handles[folder] = log_file
    running_procs[folder] = proc
    srv.status = "Running"
    srv.pid = proc.pid
    srv.start_time = time.time()
    db_session.commit()
    return True

def stop_server_process(folder, force_kill=False):
    srv = db_session.query(Server).filter_by(folder=folder).first()
    if force_kill:
        remove_docker_container(folder)
    else:
        stop_docker_container(folder)
    proc = running_procs.pop(folder, None)
    handle = running_log_handles.pop(folder, None)
    if handle:
        try:
            handle.close()
        except Exception as e:
            logger.warning("فشل إغلاق مقبض السجل لـ %s: %s", folder, e)
    pid = srv.pid if srv else None
    target_pid = proc.pid if proc else pid
    if target_pid:
        try:
            p = psutil.Process(target_pid)
            for ch in p.children(recursive=True):
                try:
                    ch.kill() if force_kill else ch.terminate()
                except Exception as e:
                    logger.debug("Failed stopping child process %s: %s", ch.pid, e)
            if force_kill:
                p.kill()
            else:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except Exception:
                    p.kill()
        except Exception as e:
            logger.warning("فشل إيقاف العملية PID=%s للسيرفر %s: %s", target_pid, folder, e)
    if srv:
        srv.status = "Stopped"
        srv.pid = None
        db_session.commit()

def restart_server(folder):
    stop_server_process(folder)
    time.sleep(0.5)
    return start_server_process(folder)

def process_monitor():
    while True:
        try:
            for srv in db_session.query(Server).filter_by(status="Running"):
                if srv.pid:
                    if not psutil.pid_exists(srv.pid):
                        logger.warning("توقف غير متوقع للسيرفر %s (PID=%s)", srv.folder, srv.pid)
                        srv.status = "Stopped"
                        srv.pid = None
                        db_session.commit()
                elif DOCKER_AVAILABLE and srv.plan != "free":
                    if not is_docker_running(srv.folder):
                        logger.warning("توقف حاوية Docker للسيرفر %s", srv.folder)
                        srv.status = "Stopped"
                        db_session.commit()
        except Exception as e:
            logger.error("خطأ في مراقب العمليات: %s", e, exc_info=True)
            db_session.rollback()
        finally:
            db_session.remove()
        time.sleep(15)

threading.Thread(target=process_monitor, name="ProcessMonitor", daemon=True).start()

# ============== الواجهة الموحدة الكاملة (HTML/CSS/JS) ==============
UNIFIED_HTML = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EHAB HOST — منصة الاستضافة والمشاريع الموحدة</title>
<style>
:root{
  --bg:#f8fafc;--panel:#ffffff;--panel2:#f1f5f9;--panel3:#e2e8f0;--border:#e2e8f0;
  --text:#0f172a;--muted:#64748b;--accent:#2563eb;--accent2:#1d4ed8;
  --ok:#059669;--danger:#dc2626;--warn:#d97706;--purple:#7c3aed;
  --radius:14px;--shadow:0 12px 32px rgba(15,23,42,.08);
}
*{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
html,body{height:100%}
body{background:var(--bg);color:var(--text);min-height:100vh;display:flex;flex-direction:column;overflow-x:hidden}
.hidden{display:none!important}
::-webkit-scrollbar{width:7px;height:7px}
::-webkit-scrollbar-track{background:#f1f5f9}
::-webkit-scrollbar-thumb{background:#cbd5e1;border-radius:99px}
::-webkit-scrollbar-thumb:hover{background:#94a3b8}
.auth-wrap{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px;background:radial-gradient(circle at top,#dbeafe,#f8fafc 62%)}
.auth-card{width:100%;max-width:450px;background:var(--panel);border:1px solid var(--border);border-radius:18px;padding:30px;box-shadow:0 20px 50px rgba(15,23,42,.1)}
.auth-brand{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.auth-tabs{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:20px;background:#f1f5f9;padding:5px;border-radius:12px;border:1px solid var(--border)}
.auth-tabs button{padding:10px;border:none;border-radius:9px;background:transparent;color:var(--muted);font-weight:700;cursor:pointer;transition:.18s}
.auth-tabs button.active{background:var(--accent);color:#fff;box-shadow:0 4px 12px rgba(37,99,235,.28)}
.field{margin-bottom:14px}
.field label{display:block;font-size:13px;color:#334155;margin-bottom:6px;font-weight:600}
.field input,.field select,.field textarea{width:100%;padding:11px 13px;border-radius:10px;border:1px solid #cbd5e1;background:#ffffff;color:var(--text);outline:none;transition:.18s;font-size:14px}
.field input:focus,.field select:focus,.field textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(37,99,235,.15)}
.btn{padding:10px 15px;border-radius:10px;border:1px solid #cbd5e1;background:#ffffff;color:var(--text);font-weight:700;cursor:pointer;display:inline-flex;align-items:center;gap:6px;justify-content:center;font-size:13px;transition:.16s;user-select:none;white-space:nowrap;box-shadow:0 1px 2px rgba(15,23,42,.04)}
.btn:hover{background:#f1f5f9;transform:translateY(-1px)}
.btn:active{transform:translateY(0)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff;box-shadow:0 4px 12px rgba(37,99,235,.22)}
.btn.primary:hover{background:var(--accent2)}
.btn.danger{background:#fef2f2;border-color:#fca5a5;color:var(--danger)}
.btn.danger:hover{background:#fee2e2}
.btn.ok{background:#ecfdf5;border-color:#6ee7b7;color:var(--ok)}
.btn.ok:hover{background:#d1fae5}
.btn.warn{background:#fffbeb;border-color:#fcd34d;color:var(--warn)}
.btn.warn:hover{background:#fef3c7}
.btn.purple{background:#f5f3ff;border-color:#c4b5fd;color:var(--purple)}
.btn.purple:hover{background:#ede9fe}
.btn.sm{padding:7px 12px;font-size:12px;border-radius:9px}
.btn.lg{padding:12px 20px;font-size:14px}
.app-shell{display:flex;flex:1;min-height:100vh}
.sidebar{width:262px;background:var(--panel);border-left:1px solid var(--border);padding:18px 14px;display:flex;flex-direction:column;gap:8px;position:sticky;top:0;height:100vh;flex-shrink:0;z-index:40;transition:.25s;box-shadow:-4px 0 20px rgba(15,23,42,.03)}
.brand{font-size:18px;font-weight:900;padding:6px 10px 16px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;gap:8px;color:var(--accent)}
.nav-item{padding:11px 13px;border-radius:11px;color:#475569;cursor:pointer;display:flex;align-items:center;gap:10px;font-weight:700;border:1px solid transparent;transition:.16s;font-size:14px}
.nav-item:hover,.nav-item.active{background:#f1f5f9;color:var(--text);border-color:var(--border)}
.nav-item.active{border-color:#bfdbfe;background:#eff6ff;color:var(--accent)}
.mode-pill{font-size:11px;padding:5px 9px;border-radius:999px;background:#ecfdf5;border:1px solid #6ee7b7;color:#047857;text-align:center;font-weight:700}
.main{flex:1;display:flex;flex-direction:column;min-width:0}
.topbar{min-height:66px;background:var(--panel);border-bottom:1px solid var(--border);padding:10px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;position:sticky;top:0;z-index:30;box-shadow:0 2px 10px rgba(15,23,42,.03)}
.topbar-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.mobile-menu-btn{display:none}
.content{padding:20px;display:flex;flex-direction:column;gap:18px;max-width:1400px;width:100%;margin:0 auto}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px}
.stats-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:var(--radius);padding:18px;display:flex;flex-direction:column;gap:12px;box-shadow:0 4px 16px rgba(15,23,42,.04)}
.card-hero{background:linear-gradient(135deg,#eff6ff 0%,#ffffff 70%);border-color:#bfdbfe}
.stat-value{font-size:28px;font-weight:900;letter-spacing:-.5px;color:#0f172a}
.stat-sub{font-size:12px;color:var(--muted)}
.badge{padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;display:inline-flex;align-items:center;gap:5px}
.badge.run{background:#ecfdf5;color:#047857;border:1px solid #a7f3d0}
.badge.off{background:#fef2f2;color:#b91c1c;border:1px solid #fecaca}
.badge.warn{background:#fffbeb;color:#b45309;border:1px solid #fde68a}
.badge.py{background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe}
.badge.js{background:#fefce8;color:#a16207;border:1px solid #fde047}
.badge.php{background:#f5f3ff;color:#6d28d9;border:1px solid #ddd6fe}
.srv-card{transition:.18s;cursor:pointer}
.srv-card:hover{border-color:var(--accent);transform:translateY(-2px);box-shadow:0 10px 24px rgba(37,99,235,.09)}
.srv-card.selected{border-color:var(--accent);box-shadow:0 0 0 2px rgba(37,99,235,.18)}
.srv-meta{display:flex;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.control-bar{background:#f8fafc;border:1px solid var(--border);border-radius:12px;padding:12px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.file-row{display:flex;align-items:center;justify-content:space-between;padding:11px 13px;border-radius:11px;background:#f8fafc;border:1px solid var(--border);gap:10px;position:relative;transition:.15s}
.file-row:hover{border-color:#93c5fd;background:#eff6ff}
.file-info{display:flex;align-items:center;gap:10px;min-width:0;flex:1}
.file-name{font-weight:700;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#0f172a}
.file-name:hover{color:var(--accent)}
.menu-wrap{position:relative}
.menu-pop{position:absolute;left:0;top:100%;margin-top:6px;background:var(--panel);border:1px solid var(--border);border-radius:11px;min-width:185px;z-index:80;box-shadow:0 14px 36px rgba(15,23,42,.14);overflow:hidden}
.menu-pop button{width:100%;text-align:right;padding:10px 13px;background:transparent;border:none;color:var(--text);cursor:pointer;font-size:13px;display:flex;align-items:center;gap:8px;transition:.12s}
.menu-pop button:hover{background:#f1f5f9}
.logs{background:#0f172a;color:#86efac;border:1px solid #1e293b;border-radius:12px;padding:14px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;line-height:1.6;white-space:pre-wrap;min-height:180px;max-height:360px;overflow:auto;direction:ltr;text-align:left}
.logs.compact{min-height:125px;max-height:180px;font-size:12px}
.lang-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.lang-card{background:#f8fafc;border:2px solid var(--border);border-radius:12px;padding:14px 10px;text-align:center;cursor:pointer;transition:.16s;display:flex;flex-direction:column;align-items:center;gap:6px}
.lang-card:hover{border-color:#93c5fd;background:#eff6ff}
.lang-card.selected{border-color:var(--accent);background:#eff6ff;box-shadow:0 0 0 3px rgba(37,99,235,.14)}
.lang-icon{font-size:26px}
.chip{padding:5px 10px;border-radius:999px;background:#f8fafc;border:1px solid var(--border);color:#334155;font-size:12px;cursor:pointer;transition:.15s;font-family:ui-monospace,monospace}
.chip:hover{border-color:var(--accent);color:var(--accent);background:#eff6ff}
.modal{position:fixed;inset:0;background:rgba(15,23,42,.45);backdrop-filter:blur(4px);display:flex;align-items:center;justify-content:center;padding:16px;z-index:120}
.modal-box{width:100%;max-width:660px;background:var(--panel);border:1px solid var(--border);border-radius:16px;padding:22px;display:flex;flex-direction:column;gap:15px;max-height:92vh;overflow:auto;box-shadow:0 24px 60px rgba(15,23,42,.2)}
.modal-box.sm{max-width:460px}
.toast{position:fixed;bottom:22px;left:22px;background:#0f172a;border:1px solid #334155;color:#fff;padding:12px 18px;border-radius:12px;z-index:220;opacity:0;transform:translateY(12px);transition:.22s;pointer-events:none;box-shadow:0 12px 30px rgba(15,23,42,.28);font-weight:700;font-size:13px}
.toast.show{opacity:1;transform:translateY(0)}
.sidebar-backdrop{display:none;position:fixed;inset:0;background:rgba(15,23,42,.4);z-index:35}
@media(max-width:900px){
  .mobile-menu-btn{display:inline-flex}
  .sidebar{position:fixed;right:-280px;top:0;bottom:0;height:100vh}
  .sidebar.open{right:0}
  .sidebar-backdrop.open{display:block}
  .lang-grid{grid-template-columns:1fr}
  .topbar{padding:10px 14px}
  .content{padding:14px}
}
</style>
</head>
<body>

<div id="authScreen" class="auth-wrap">
  <div class="auth-card">
    <div class="auth-brand">
      <h2>⚡ EHAB HOST</h2>
      <span class="badge run">v2.0 موحدة</span>
    </div>
    <p style="color:var(--muted);font-size:13px;margin-bottom:18px">منصة استضافة وتشغيل مشاريع Python و JavaScript و PHP بأمان</p>

    <div class="auth-tabs">
      <button id="tabLogin" class="active" onclick="switchAuthTab('login')">تسجيل الدخول</button>
      <button id="tabRegister" onclick="switchAuthTab('register')">إنشاء حساب</button>
    </div>

    <div id="loginForm">
      <div class="field">
        <label>اسم المستخدم</label>
        <input id="loginUser" placeholder="مثال: ehab736" autocomplete="username" onkeydown="if(event.key==='Enter')doLogin()">
      </div>
      <div class="field">
        <label>كلمة السر</label>
        <input id="loginPass" type="password" placeholder="••••••••" autocomplete="current-password" onkeydown="if(event.key==='Enter')doLogin()">
      </div>
      <label class="row" style="margin-bottom:14px;font-size:13px;color:var(--muted);cursor:pointer">
        <input type="checkbox" id="loginRemember" checked> تذكرني وحفظ كلمة السر
      </label>
      <div style="display:flex;flex-direction:column;gap:9px">
        <button class="btn primary lg" style="width:100%" onclick="doLogin()">🔐 تسجيل الدخول</button>
      </div>
    </div>

    <div id="registerForm" class="hidden">
      <div class="field"><label>اسم المستخدم</label><input id="regUser" placeholder="اسم المستخدم"></div>
      <div class="field"><label>البريد الإلكتروني</label><input id="regEmail" type="email" placeholder="name@example.com"></div>
      <div class="field"><label>كلمة السر</label><input id="regPass" type="password" placeholder="••••••••"></div>
      <div class="field"><label>التحقق من كلمة السر</label><input id="regPass2" type="password" placeholder="••••••••"></div>
      <label class="row" style="margin-bottom:14px;font-size:13px;color:var(--muted);cursor:pointer">
        <input type="checkbox" id="regAgree"> أوافق على شروط الاستخدام وسياسة الخصوصية
      </label>
      <button class="btn ok lg" style="width:100%" onclick="doRegister()">✅ إنشاء الحساب</button>
    </div>
  </div>
</div>

<div id="appShell" class="app-shell hidden">
  <div id="sidebarBackdrop" class="sidebar-backdrop" onclick="toggleMobileSidebar(false)"></div>

  <aside id="sidebar" class="sidebar">
    <div class="brand">
      <span>⚡ EHAB HOST</span>
      <span id="userBadge" class="badge run">user</span>
    </div>
    <div id="modePill" class="mode-pill">🟢 متصل بالخادم الحقيقي</div>

    <div class="nav-item active" data-sec="home" onclick="navTo('home')">🏠 الصفحة الرئيسية</div>
    <div class="nav-item" data-sec="servers" onclick="navTo('servers')">🖥️ السيرفرات</div>
    <div class="nav-item" data-sec="files" onclick="navTo('files')">📁 إدارة الملفات</div>
    <div class="nav-item" data-sec="logs" onclick="navTo('logs')">📜 السجلات ووحدة التحكم</div>
    <div class="nav-item" data-sec="pricing" onclick="navTo('pricing')">💎 تحديد الأسعار</div>
    <div class="nav-item" data-sec="bots" onclick="navTo('bots')">🤖 بوتات تلجرام</div>
    <div class="nav-item" data-sec="backend" onclick="navTo('backend')">🐍 كود الباك إند (Python)</div>

    <div style="margin-top:auto"></div>
    <button class="btn primary" style="width:100%" onclick="openCreateServerModal()">➕ إنشاء سيرفر جديد</button>
    <button class="btn danger" style="width:100%" onclick="doLogout()">🚪 تسجيل خروج</button>
  </aside>

  <div class="main">
    <header class="topbar">
      <div class="row">
        <button class="btn sm mobile-menu-btn" onclick="toggleMobileSidebar(true)">☰</button>
        <div>
          <strong id="pageTitle" style="font-size:16px;display:block">الصفحة الرئيسية</strong>
          <span id="activeServerLabel" style="color:var(--muted);font-size:12px">لا يوجد سيرفر محدد</span>
        </div>
      </div>

      <div class="topbar-actions">
        <button class="btn primary sm" onclick="openCreateServerModal()">➕ إنشاء سيرفر</button>
        <button class="btn danger sm" onclick="deleteCurrentServer()">🗑️ حذف سيرفر</button>
        <input type="file" id="uploadInput" accept=".js,.py,.php,.json,.txt,.html,.css,.env.example" multiple class="hidden" onchange="handleFilesUpload(this.files); this.value='';">
        <input type="file" id="zipUploadInput" accept=".zip" class="hidden" onchange="handleZipUpload(this.files); this.value='';">
      </div>
    </header>

    <div class="content">
      <section id="sec-home">
        <div class="card card-hero" style="margin-bottom:14px">
          <div class="row" style="justify-content:space-between">
            <div>
              <h2 style="margin-bottom:4px">مرحباً بك في لوحة تحكم السيرفرات 🚀</h2>
              <p style="color:var(--muted);font-size:13px">أنشئ سيرفر Python أو JavaScript أو PHP، ارفع ملفاتك، وتحكم بالتشغيل ورابط المشاركة المرتبط بالمنفذ.</p>
            </div>
            <div class="row">
              <button class="btn primary lg" onclick="openCreateServerModal()">➕ إنشاء سيرفر جديد</button>
              <button class="btn" onclick="navTo('files')">📁 فتح إدارة الملفات</button>
            </div>
          </div>
        </div>

        <div class="stats-grid" id="statsGrid" style="margin-bottom:14px"></div>

        <div class="card" style="margin-bottom:14px">
          <div class="row" style="justify-content:space-between">
            <h3>🖥️ السيرفرات المرتبة</h3>
            <button class="btn sm" onclick="navTo('servers')">عرض الكل</button>
          </div>
          <div class="grid" id="homeServersGrid"></div>
        </div>

        <div class="card">
          <div class="row" style="justify-content:space-between">
            <h3>🔗 رابط المشروع والتنفيذ المباشر (مرتبط بمنفذ السيرفر)</h3>
            <span id="sharePortBadge" class="badge py">Port: —</span>
          </div>
          <div class="row" style="margin-top:4px">
            <input id="projectShareUrl" readonly dir="ltr" style="flex:1;min-width:220px;padding:11px 12px;border-radius:10px;border:1px solid var(--border);background:#0f172a;color:#93c5fd;font-family:ui-monospace,monospace;font-size:13px">
            <button class="btn primary sm" onclick="copyShareUrl()">📋 نسخ الرابط</button>
            <a id="projectOpenLink" target="_blank" rel="noopener" class="btn ok sm" style="text-decoration:none" onclick="return handleOpenProjectLink(event)">🌐 فتح التنفيذ</a>
          </div>
        </div>
      </section>

      <section id="sec-servers" class="hidden">
        <div class="card" style="margin-bottom:14px">
          <div class="row" style="justify-content:space-between">
            <div>
              <h3>🖥️ جميع السيرفرات</h3>
              <p style="color:var(--muted);font-size:12px">اختر سيرفراً لإدارة ملفاته أو تشغيله أو مشاركة رابطه.</p>
            </div>
            <button class="btn primary" onclick="openCreateServerModal()">➕ إنشاء سيرفر جديد</button>
          </div>
        </div>
        <div class="grid" id="serversGrid"></div>
      </section>

      <section id="sec-files" class="hidden">
        <div class="card" style="margin-bottom:14px">
          <div class="row" style="justify-content:space-between">
            <div class="row">
              <strong style="font-size:16px" id="filesHeaderTitle">ملفات السيرفر المحدد</strong>
              <span id="filesServerStatusBadge" class="badge off">متوقف</span>
              <span id="filesServerLangBadge" class="badge py">Python</span>
              <span id="filesServerPortBadge" class="badge warn">Port: 8100</span>
            </div>
            <div class="row">
              <button class="btn ok sm" onclick="serverAction('start')">▶️ تشغيل</button>
              <button class="btn warn sm" onclick="serverAction('restart')">🔄 إعادة تشغيل</button>
              <button class="btn sm" onclick="serverAction('stop')">⏹️ إيقاف</button>
              <button class="btn danger sm" onclick="serverAction('kill')">✖️ إنهاء الجلسة</button>
            </div>
          </div>

          <div class="control-bar">
            <div class="row" style="flex:1;min-width:220px">
              <span style="font-size:12px;color:var(--muted);font-weight:700">🔗 رابط المشاركة:</span>
              <input id="filesShareUrl" readonly dir="ltr" style="flex:1;min-width:180px;padding:7px 10px;border-radius:8px;border:1px solid var(--border);background:#0f172a;color:#93c5fd;font-family:ui-monospace,monospace;font-size:12px">
            </div>
            <div class="row">
              <button class="btn primary sm" onclick="copyShareUrl()">📋 نسخ</button>
              <a id="filesOpenLink" target="_blank" rel="noopener" class="btn ok sm" style="text-decoration:none" onclick="return handleOpenProjectLink(event)">🌐 فتح</a>
            </div>
          </div>

          <div class="row" style="justify-content:space-between;padding-top:4px;border-top:1px solid var(--border)">
            <div class="row">
              <button class="btn primary sm" onclick="triggerUpload()">⬆️ رفع ملفات (.js)</button>
              <button class="btn purple sm" onclick="openCreateFolderModal()">📁 إنشاء مجلد</button>
              <button class="btn sm" onclick="openRenameFolderModal()">✏️ تعديل مجلد</button>
              <button class="btn warn sm" onclick="triggerZipUpload()">🗜️ رفع مضغوط (ZIP)</button>
              <button class="btn sm" onclick="installRequirements()">📦 تثبيت المكتبات تلقائياً</button>
            </div>
            <div class="row">
              <button class="btn sm" onclick="navTo('logs')">💻 وحدة التحكم</button>
              <button class="btn danger sm" onclick="deleteSelectedFiles()">🗑️ حذف المحدد</button>
              <button class="btn danger sm" onclick="deleteCurrentServer()">🗑️ حذف السيرفر</button>
            </div>
          </div>

          <div id="filesList" style="display:flex;flex-direction:column;gap:8px;margin-top:6px"></div>
        </div>

        <div class="card">
          <div class="row" style="justify-content:space-between">
            <h4>💻 وحدة التحكم السريعة</h4>
            <div class="row">
              <button class="btn sm" onclick="navTo('logs')">توسيع السجلات ↗</button>
              <button class="btn sm" onclick="repairLogs()">🛠️ إصلاح السجلات</button>
            </div>
          </div>
          <div id="filesCompactLogs" class="logs compact">جاهز — يتم تشغيل التطبيقات تلقائياً عند رفع/ربط الملفات أو بالضغط على "تشغيل".</div>
        </div>
      </section>

      <section id="sec-logs" class="hidden">
        <div class="card">
          <div class="row" style="justify-content:space-between">
            <div>
              <h3>📜 سجلات التشغيل الحية (وحدة التحكم)</h3>
              <span style="font-size:12px;color:var(--muted)">تحكم يدوي كامل بالعملية: تشغيل، إعادة تشغيل، إيقاف، أو إنهاء الجلسة.</span>
            </div>
            <div class="row">
              <button class="btn ok sm" onclick="serverAction('start')">▶️ تشغيل</button>
              <button class="btn warn sm" onclick="serverAction('restart')">🔄 إعادة تشغيل</button>
              <button class="btn sm" onclick="serverAction('stop')">⏹️ إيقاف</button>
              <button class="btn danger sm" onclick="serverAction('kill')">✖️ إنهاء الجلسة</button>
              <button class="btn sm" onclick="repairLogs()">🛠️ إصلاح السجلات</button>
            </div>
          </div>
          <div id="logsBox" class="logs">لا توجد سجلات بعد</div>
        </div>
      </section>

      <section id="sec-pricing" class="hidden">
        <div class="card" style="margin-bottom:14px">
          <h3>💎 باقات الاستضافة وتحديد الأسعار</h3>
          <p style="color:var(--muted);font-size:13px">اختر الباقة المناسبة لزيادة عدد السيرفرات والذاكرة ومساحة التخزين.</p>
        </div>
        <div class="grid" id="pricingGrid"></div>
      </section>

      <section id="sec-bots" class="hidden">
        <div class="card">
          <h3>🤖 إدارة بوتات تلجرام</h3>
          <div class="row" style="margin-top:8px">
            <input id="botName" placeholder="اسم البوت (مثال: support_bot)" style="min-width:190px;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--bg);color:var(--text)">
            <input id="botToken" placeholder="Bot Token (مثال: 123456:ABC-DEF...)" style="flex:1;min-width:220px;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--bg);color:var(--text)">
            <button class="btn ok" onclick="startBot()">▶️ تشغيل البوت</button>
          </div>
          <div id="botsList" style="display:flex;flex-direction:column;gap:8px;margin-top:12px"></div>
        </div>
      </section>

      <section id="sec-backend" class="hidden">
        <div class="card">
          <div class="row" style="justify-content:space-between">
            <div>
              <h3>🐍 كود الباك إند الكامل (bot_host.py)</h3>
              <p style="color:var(--muted);font-size:12px">يتضمن جميع الدوال والجداول والمجلدات وتثبيت المكتبات بعد إصلاح الأخطاء وعزل ملفات المستخدمين.</p>
            </div>
            <div class="row">
              <button class="btn primary sm" onclick="copyBackendCode()">📋 نسخ الكود</button>
              <button class="btn ok sm" onclick="downloadBackendCode()">⬇️ تحميل bot_host.py</button>
            </div>
          </div>
          <pre id="pythonBackendCode" class="logs" style="max-height:480px"></pre>
        </div>
      </section>
    </div>
  </div>
</div>

<div id="createServerModal" class="modal hidden" onclick="if(event.target===this)closeModal('createServerModal')">
  <div class="modal-box sm">
    <div class="row" style="justify-content:space-between">
      <h3>➕ إنشاء سيرفر جديد</h3>
      <button class="btn sm" onclick="closeModal('createServerModal')">✖</button>
    </div>

    <div class="field">
      <label>1️⃣ اختر لغة / نوع السيرفر</label>
      <div class="lang-grid">
        <div class="lang-card selected" data-lang="python" onclick="selectCreateLang('python')">
          <div class="lang-icon">🐍</div>
          <strong>Python</strong>
          <span style="font-size:11px;color:var(--muted)">Flask / Bot / AI</span>
        </div>
        <div class="lang-card" data-lang="nodejs" onclick="selectCreateLang('nodejs')">
          <div class="lang-icon">🟨</div>
          <strong>JS (Node.js)</strong>
          <span style="font-size:11px;color:var(--muted)">Express / Bot / API</span>
        </div>
        <div class="lang-card" data-lang="php" onclick="selectCreateLang('php')">
          <div class="lang-icon">🐘</div>
          <strong>PHP</strong>
          <span style="font-size:11px;color:var(--muted)">Web / API</span>
        </div>
      </div>
    </div>

    <div class="field">
      <div class="row" style="justify-content:space-between;margin-bottom:6px">
        <label style="margin:0">2️⃣ اسم السيرفر</label>
        <button class="btn sm" type="button" onclick="autoGenerateServerName()">🎲 توليد اسم تلقائي</button>
      </div>
      <input id="newServerName" placeholder="اكتب اسم السيرفر أو اضغط توليد تلقائي">
      <div id="nameSuggestions" class="row" style="margin-top:8px"></div>
    </div>

    <div class="field">
      <label>3️⃣ اختر الباقة</label>
      <select id="newServerPlan">
        <option value="free">مجاني — 256MB RAM · 100MB تخزين</option>
        <option value="pro">احترافي — 1024MB RAM · 2GB تخزين</option>
        <option value="vip">VIP غير محدود — 4096MB RAM · 20GB تخزين</option>
      </select>
    </div>

    <div class="row" style="justify-content:flex-end">
      <button class="btn" onclick="closeModal('createServerModal')">إلغاء</button>
      <button class="btn primary" onclick="submitCreateServer()">🚀 إنشاء السيرفر الآن</button>
    </div>
  </div>
</div>

<div id="createFolderModal" class="modal hidden" onclick="if(event.target===this)closeModal('createFolderModal')">
  <div class="modal-box sm">
    <div class="row" style="justify-content:space-between">
      <h3>📁 إنشاء مجلد جديد</h3>
      <button class="btn sm" onclick="closeModal('createFolderModal')">✖</button>
    </div>
    <div class="field">
      <label>اسم المجلد</label>
      <input id="newFolderName" placeholder="مثال: static أو handlers أو utils" onkeydown="if(event.key==='Enter')submitCreateFolder()">
    </div>
    <div class="row" style="justify-content:flex-end">
      <button class="btn" onclick="closeModal('createFolderModal')">إلغاء</button>
      <button class="btn purple" onclick="submitCreateFolder()">إنشاء المجلد</button>
    </div>
  </div>
</div>

<div id="renameModal" class="modal hidden" onclick="if(event.target===this)closeModal('renameModal')">
  <div class="modal-box sm">
    <div class="row" style="justify-content:space-between">
      <h3 id="renameModalTitle">إعادة تسمية</h3>
      <button class="btn sm" onclick="closeModal('renameModal')">✖</button>
    </div>
    <div class="field">
      <label id="renameModalLabel">الاسم الجديد</label>
      <input id="renameModalInput" onkeydown="if(event.key==='Enter')confirmRenameModal()">
    </div>
    <div class="row" style="justify-content:flex-end">
      <button class="btn" onclick="closeModal('renameModal')">إلغاء</button>
      <button class="btn primary" onclick="confirmRenameModal()">حفظ</button>
    </div>
  </div>
</div>

<div id="detailsModal" class="modal hidden" onclick="if(event.target===this)closeModal('detailsModal')">
  <div class="modal-box sm">
    <div class="row" style="justify-content:space-between">
      <h3>ℹ️ تفاصيل الملف</h3>
      <button class="btn sm" onclick="closeModal('detailsModal')">✖</button>
    </div>
    <div id="detailsBody" style="display:flex;flex-direction:column;gap:8px;font-size:14px"></div>
    <div class="row" style="justify-content:flex-end">
      <button class="btn primary" onclick="closeModal('detailsModal')">إغلاق</button>
    </div>
  </div>
</div>

<div id="editorModal" class="modal hidden" onclick="if(event.target===this)closeEditor()">
  <div class="modal-box">
    <div class="row" style="justify-content:space-between">
      <strong id="editorTitle">تعديل ملف</strong>
      <button class="btn sm" onclick="closeEditor()">✖</button>
    </div>
    <textarea id="editorArea" rows="18" dir="ltr" style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace;text-align:left;line-height:1.5;background:#050811;color:#e2e8f0;padding:12px;border-radius:10px;border:1px solid var(--border)"></textarea>
    <div class="row" style="justify-content:flex-end">
      <button class="btn" onclick="closeEditor()">إلغاء</button>
      <button class="btn primary" onclick="saveEditorFile()">💾 حفظ التعديلات</button>
    </div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
let currentUser = null;
let currentServer = null;
let serversCache = [];
let selectedFiles = new Set();
let editingFile = null;
let selectedCreateLang = "python";
let renameCallback = null;

function escapeHtml(s){
  return String(s ?? "").replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
}

function escapeJs(s){
  return String(s ?? "").replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

function toast(msg){
  if(!msg) return;
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(()=>el.classList.remove("show"), 2700);
}

function openModal(id){ document.getElementById(id).classList.remove("hidden"); }
function closeModal(id){ document.getElementById(id).classList.add("hidden"); }

function toggleMobileSidebar(open){
  document.getElementById("sidebar").classList.toggle("open", open);
  document.getElementById("sidebarBackdrop").classList.toggle("open", open);
}

document.addEventListener("click", (e)=>{
  if(!e.target.closest(".menu-wrap")){
    document.querySelectorAll(".menu-pop").forEach(m=>m.classList.add("hidden"));
  }
});

function switchAuthTab(mode){
  document.getElementById("tabLogin").classList.toggle("active", mode==="login");
  document.getElementById("tabRegister").classList.toggle("active", mode==="register");
  document.getElementById("loginForm").classList.toggle("hidden", mode!=="login");
  document.getElementById("registerForm").classList.toggle("hidden", mode!=="register");
}

async function doRegister(){
  const username = document.getElementById("regUser").value.trim();
  const email = document.getElementById("regEmail").value.trim();
  const password = document.getElementById("regPass").value;
  const password2 = document.getElementById("regPass2").value;
  const agree = document.getElementById("regAgree").checked;
  if(!username || !email || !password) return toast("أكمل جميع الحقول المطلوبة");
  if(password !== password2) return toast("كلمتا السر غير متطابقتين");
  if(!agree) return toast("يجب الموافقة على شروط الاستخدام");

  const r = await fetch("/api/auth/register", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({username, email, password})
  });
  const d = await r.json();
  toast(d.message || "");
  if(d.success){
    localStorage.setItem("saved_user", username);
    localStorage.setItem("saved_pass", password);
    document.getElementById("loginUser").value = username;
    document.getElementById("loginPass").value = password;
    switchAuthTab("login");
  }
}

async function doLogin(){
  const username = document.getElementById("loginUser").value.trim();
  const password = document.getElementById("loginPass").value;
  const remember = document.getElementById("loginRemember").checked;
  if(!username) return toast("أدخل اسم المستخدم");

  const r = await fetch("/api/login", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({username, password, remember_me:remember})
  });
  const d = await r.json();
  toast(d.message || "");
  if(d.success){
    if(remember){
      localStorage.setItem("saved_user", username);
      localStorage.setItem("saved_pass", password);
    }
    enterApp(d.username);
  }
}

async function doLogout(){
  await fetch("/api/logout", {method:"POST"});
  currentUser = null;
  document.getElementById("appShell").classList.add("hidden");
  document.getElementById("authScreen").classList.remove("hidden");
  toast("تم تسجيل الخروج");
}

function enterApp(username){
  currentUser = username;
  document.getElementById("authScreen").classList.add("hidden");
  document.getElementById("appShell").classList.remove("hidden");
  document.getElementById("userBadge").textContent = username;
  navTo("home");
  refreshAll();
}

function navTo(sec){
  toggleMobileSidebar(false);
  document.querySelectorAll(".nav-item").forEach(el=>el.classList.toggle("active", el.dataset.sec===sec));
  ["home","servers","files","logs","pricing","bots","backend"].forEach(s=>{
    document.getElementById("sec-"+s).classList.toggle("hidden", s!==sec);
  });
  const titles = {
    home:"الصفحة الرئيسية",
    servers:"السيرفرات",
    files:"إدارة الملفات",
    logs:"السجلات ووحدة التحكم",
    pricing:"تحديد الأسعار",
    bots:"بوتات تلجرام",
    backend:"كود الباك إند (Python)"
  };
  document.getElementById("pageTitle").textContent = titles[sec] || sec;
  if(sec==="pricing") renderPricing();
  if(sec==="files") loadFiles();
  if(sec==="logs") pollStats();
  if(sec==="bots") loadBots();
  if(sec==="backend") renderBackendCode();
}

async function refreshAll(){
  if(!currentUser) return;
  const r = await fetch("/api/servers");
  if(r.status===401) return;
  const d = await r.json();
  serversCache = d.servers || [];
  if(!currentServer && serversCache.length){
    currentServer = serversCache[0].folder;
  } else if(currentServer && !serversCache.some(s=>s.folder===currentServer)){
    currentServer = serversCache.length ? serversCache[0].folder : null;
  }
  updateShareUrl();
  renderStats(d.stats || {});
  renderServers();
  if(currentServer){
    await loadFiles();
    await pollStats();
  } else {
    document.getElementById("filesList").innerHTML = `<div style="color:var(--muted);padding:14px;text-align:center">لا يوجد سيرفر محدد — اضغط "إنشاء سيرفر" للبدء.</div>`;
    document.getElementById("logsBox").textContent = "لا يوجد سيرفر محدد";
    document.getElementById("filesCompactLogs").textContent = "لا يوجد سيرفر محدد";
  }
}

function getActiveServerObj(){
  return serversCache.find(x=>x.folder===currentServer) || null;
}

function buildShareUrl(srv){
  if(!srv) return "";
  return `${location.origin}/p/${encodeURIComponent(srv.folder)}/`;
}

function updateShareUrl(){
  const srv = getActiveServerObj();
  const label = document.getElementById("activeServerLabel");
  const input = document.getElementById("projectShareUrl");
  const link = document.getElementById("projectOpenLink");
  const portBadge = document.getElementById("sharePortBadge");

  const filesInput = document.getElementById("filesShareUrl");
  const filesLink = document.getElementById("filesOpenLink");
  const filesTitle = document.getElementById("filesHeaderTitle");
  const filesStatus = document.getElementById("filesServerStatusBadge");
  const filesLang = document.getElementById("filesServerLangBadge");
  const filesPort = document.getElementById("filesServerPortBadge");

  if(!srv){
    label.textContent = "لا يوجد سيرفر محدد";
    input.value = "";
    link.href = "#";
    portBadge.textContent = "Port: —";
    if(filesInput) filesInput.value = "";
    if(filesLink) filesLink.href = "#";
    if(filesTitle) filesTitle.textContent = "ملفات السيرفر المحدد";
    return;
  }

  const url = buildShareUrl(srv);
  label.textContent = `السيرفر النشط: ${srv.title} (Port ${srv.port})`;
  input.value = url;
  link.href = url;
  portBadge.textContent = `Port: ${srv.port}`;

  if(filesInput) filesInput.value = url;
  if(filesLink) filesLink.href = url;
  if(filesTitle) filesTitle.textContent = `ملفات: ${srv.title}`;
  if(filesStatus){
    const running = srv.status === "Running";
    filesStatus.className = `badge ${running ? "run" : "off"}`;
    filesStatus.textContent = running ? "يعمل الآن" : "متوقف";
  }
  if(filesLang){
    filesLang.className = `badge ${srv.language === "nodejs" ? "js" : (srv.language === "php" ? "php" : "py")}`;
    filesLang.textContent = srv.language === "nodejs" ? "JS (Node.js)" : (srv.language === "php" ? "PHP" : "Python");
  }
  if(filesPort) filesPort.textContent = `Port: ${srv.port}`;
}

function copyShareUrl(){
  const v = document.getElementById("projectShareUrl").value;
  if(!v) return toast("لا يوجد رابط لنسخه");
  navigator.clipboard.writeText(v).then(()=>toast("تم نسخ رابط المشروع المرتبط بالمنفذ")).catch(()=>fallbackCopy(v));
}
function fallbackCopy(text){
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
  toast("تم نسخ رابط المشروع المرتبط بالمنفذ");
}

function handleOpenProjectLink(e){
  const srv = getActiveServerObj();
  if(!srv){
    e.preventDefault();
    toast("اختر سيرفراً أولاً");
    return false;
  }
  return true;
}

function renderStats(st){
  document.getElementById("statsGrid").innerHTML = `
    <div class="card">
      <span class="stat-sub">السيرفرات المستخدمة</span>
      <div class="stat-value">${escapeHtml(st.used||0)} <span style="font-size:16px;color:var(--muted)">/ ${escapeHtml(st.total||0)}</span></div>
      <span class="stat-sub">مرتبة وجاهزة للإدارة الفورية</span>
    </div>
    <div class="card">
      <span class="stat-sub">المساحة المستخدمة</span>
      <div class="stat-value">${escapeHtml(st.disk_used||0)} <span style="font-size:16px;color:var(--muted)">MB</span></div>
      <span class="stat-sub">تخزين سريع SSD</span>
    </div>
    <div class="card">
      <span class="stat-sub">الصلاحية المتبقية</span>
      <div class="stat-value">${escapeHtml(st.expiry||365)} <span style="font-size:16px;color:var(--muted)">يوم</span></div>
      <span class="stat-sub">حالة الحساب: نشط</span>
    </div>
  `;
}

function serverCardHTML(s){
  const isSel = s.folder === currentServer;
  const isRun = s.status === "Running";
  const langLabel = s.language === "nodejs" ? "JS (Node.js)" : (s.language === "php" ? "PHP" : "Python");
  const langCls = s.language === "nodejs" ? "js" : (s.language === "php" ? "php" : "py");
  const jsFolder = escapeJs(s.folder);
  return `
    <div class="card srv-card ${isSel ? "selected" : ""}" onclick="selectServer('${jsFolder}')">
      <div class="row" style="justify-content:space-between">
        <strong style="font-size:15px">${escapeHtml(s.title)}</strong>
        <span class="badge ${isRun ? "run" : "off"}">${isRun ? "● يعمل" : "● متوقف"}</span>
      </div>
      <div class="srv-meta">
        <span class="badge ${langCls}">${escapeHtml(langLabel)}</span>
        <span class="badge warn">Port: ${escapeHtml(s.port)}</span>
        <span>RAM: ${escapeHtml(s.ram_limit)}MB</span>
      </div>
      <div class="row" style="margin-top:4px" onclick="event.stopPropagation()">
        <button class="btn primary sm" onclick="selectServer('${jsFolder}');navTo('files')">📁 فتح الملفات</button>
        <button class="btn ok sm" onclick="selectServer('${jsFolder}');serverAction('start')">▶ تشغيل</button>
        <button class="btn sm" onclick="selectServer('${jsFolder}');serverAction('stop')">⏹ إيقاف</button>
        <button class="btn danger sm" onclick="selectServer('${jsFolder}');deleteCurrentServer()">🗑 حذف</button>
      </div>
    </div>
  `;
}

function renderServers(){
  const html = serversCache.map(serverCardHTML).join("") || `<div class="card">لا توجد سيرفرات بعد — اضغط "إنشاء سيرفر جديد" للبدء.</div>`;
  document.getElementById("serversGrid").innerHTML = html;
  const homeGrid = document.getElementById("homeServersGrid");
  if(homeGrid) homeGrid.innerHTML = html;
}

function selectServer(folder){
  currentServer = folder;
  selectedFiles.clear();
  updateShareUrl();
  renderServers();
  loadFiles();
  pollStats();
}

function openCreateServerModal(){
  selectCreateLang("python");
  renderNameSuggestions("python");
  document.getElementById("newServerName").value = generateSuggestedName("python");
  openModal("createServerModal");
}

function selectCreateLang(lang){
  selectedCreateLang = lang;
  document.querySelectorAll(".lang-card").forEach(el=>{
    el.classList.toggle("selected", el.dataset.lang === lang);
  });
  renderNameSuggestions(lang);
}

function generateSuggestedName(lang){
  const prefix = lang === "nodejs" ? "js-app" : (lang === "php" ? "php-site" : "py-bot");
  const num = Math.floor(100 + Math.random() * 899);
  return `${prefix}-${num}`;
}

function autoGenerateServerName(){
  document.getElementById("newServerName").value = generateSuggestedName(selectedCreateLang);
}

function renderNameSuggestions(lang){
  const box = document.getElementById("nameSuggestions");
  const samples = [generateSuggestedName(lang), generateSuggestedName(lang), generateSuggestedName(lang)];
  box.innerHTML = `<span style="font-size:11px;color:var(--muted)">اقتراحات سريعة:</span>` +
    samples.map(s=>`<span class="chip" onclick="document.getElementById('newServerName').value='${escapeJs(s)}'">${escapeHtml(s)}</span>`).join("");
}

async function submitCreateServer(){
  const name = document.getElementById("newServerName").value.trim() || generateSuggestedName(selectedCreateLang);
  const plan = document.getElementById("newServerPlan").value || "free";
  const r = await fetch("/api/server/add", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({ name, language:selectedCreateLang, plan })
  });
  const d = await r.json();
  toast(d.message || "");
  if(d.success){
    closeModal("createServerModal");
    if(d.folder) currentServer = d.folder;
    await refreshAll();
    navTo("files");
  }
}

async function deleteCurrentServer(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  const r = await fetch(`/api/server/action/${encodeURIComponent(currentServer)}/delete`, {method:"POST"});
  const d = await r.json();
  toast(d.message || "");
  currentServer = null;
  await refreshAll();
}

function openRenameFolderModal(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  const srv = getActiveServerObj();
  document.getElementById("renameModalTitle").textContent = "✏️ تعديل اسم المجلد / السيرفر";
  document.getElementById("renameModalLabel").textContent = "الاسم الجديد";
  document.getElementById("renameModalInput").value = srv ? srv.title : currentServer;
  renameCallback = async (newName)=>{
    const r = await fetch(`/api/server/rename/${encodeURIComponent(currentServer)}`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({name:newName})
    });
    const d = await r.json();
    toast(d.message || "تم التعديل");
    await refreshAll();
  };
  openModal("renameModal");
}

async function confirmRenameModal(){
  const val = document.getElementById("renameModalInput").value.trim();
  if(!val) return toast("أدخل اسماً صالحاً");
  closeModal("renameModal");
  if(renameCallback) await renameCallback(val);
}

async function serverAction(act){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  const r = await fetch(`/api/server/action/${encodeURIComponent(currentServer)}/${act}`, {method:"POST"});
  const d = await r.json();
  toast(d.message || "تم تنفيذ الأمر");
  await refreshAll();
}

function triggerUpload(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  document.getElementById("uploadInput").click();
}

function triggerZipUpload(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  document.getElementById("zipUploadInput").click();
}

async function handleFilesUpload(fileList){
  if(!currentServer || !fileList.length) return;
  const fd = new FormData();
  for(const f of fileList) fd.append("files[]", f);
  const r = await fetch(`/api/files/upload/${encodeURIComponent(currentServer)}`, {method:"POST", body:fd});
  const d = await r.json();
  toast(d.message || "تم الرفع والتشغيل التلقائي");
  await refreshAll();
}

async function handleZipUpload(fileList){
  if(!currentServer || !fileList.length) return;
  const fd = new FormData();
  fd.append("files[]", fileList[0]);
  const r = await fetch(`/api/files/upload/${encodeURIComponent(currentServer)}`, {method:"POST", body:fd});
  const d = await r.json();
  toast(d.message || "تم رفع الملف المضغوط والتشغيل التلقائي");
  await refreshAll();
}

function openCreateFolderModal(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  document.getElementById("newFolderName").value = "";
  openModal("createFolderModal");
}

async function submitCreateFolder(){
  const name = document.getElementById("newFolderName").value.trim();
  if(!name) return toast("أدخل اسم المجلد");
  const r = await fetch(`/api/files/mkdir/${encodeURIComponent(currentServer)}`, {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({name})
  });
  const d = await r.json();
  toast(d.message || "");
  if(d.success){
    closeModal("createFolderModal");
    await loadFiles();
  }
}

async function loadFiles(){
  if(!currentServer || !currentUser) return;
  const r = await fetch(`/api/files/list/${encodeURIComponent(currentServer)}`);
  if(!r.ok) return;
  const files = await r.json();
  const box = document.getElementById("filesList");
  const srv = getActiveServerObj();
  if(!Array.isArray(files) || !files.length){
    box.innerHTML = `<div style="color:var(--muted);padding:16px;text-align:center;border:1px dashed var(--border);border-radius:10px">لا توجد ملفات بعد — ارفع ملفات أو ملف ZIP أو أنشئ مجلداً جديداً.</div>`;
    return;
  }
  box.innerHTML = files.map((f, i)=>{
    const isStartup = srv && srv.startup === f.name;
    const safeName = escapeHtml(f.name);
    const jsName = escapeJs(f.name);
    const jsSize = escapeJs(f.size || "");
    const jsMod = escapeJs(f.modified || "");
    return `
      <div class="file-row">
        <div class="file-info">
          <input type="checkbox" ${selectedFiles.has(f.name) ? "checked" : ""} onchange="toggleSelect('${jsName}', this.checked)">
          <span style="font-size:18px">${f.is_dir ? "📁" : "📄"}</span>
          <div style="min-width:0">
            <div class="file-name" onclick="${f.is_dir ? "" : `openEditor('${jsName}')`}">${safeName} ${isStartup ? '<span class="badge run">ملف التشغيل</span>' : ""}</div>
            <div style="color:var(--muted);font-size:11px">${escapeHtml(f.size)} · ${escapeHtml(f.modified || "")}</div>
          </div>
        </div>
        <div class="menu-wrap">
          <button class="btn sm" onclick="toggleMenu(event, ${i})">⋮</button>
          <div id="menu-${i}" class="menu-pop hidden">
            <button onclick="downloadFile('${jsName}')">⬇️ تنزيل</button>
            <button onclick="openEditor('${jsName}')">✏️ تعديل</button>
            <button onclick="renameFile('${jsName}')">🏷️ إعادة تسمية</button>
            <button onclick="setStartup('${jsName}')">🚀 تعيين كملف تشغيل</button>
            <button onclick="showFileDetails('${jsName}','${jsSize}','${jsMod}')">ℹ️ تفاصيل الملف</button>
            <button style="color:#fca5a5" onclick="deleteSingleFile('${jsName}')">🗑️ حذف الملف</button>
          </div>
        </div>
      </div>
    `;
  }).join("");
}

function toggleMenu(e, i){
  e.stopPropagation();
  document.querySelectorAll(".menu-pop").forEach((m, idx)=>{
    if(idx!==i) m.classList.add("hidden");
  });
  const el = document.getElementById("menu-"+i);
  if(el) el.classList.toggle("hidden");
}

function toggleSelect(name, checked){
  if(checked) selectedFiles.add(name); else selectedFiles.delete(name);
}

function downloadFile(name){
  location.href = `/api/files/download/${encodeURIComponent(currentServer)}/${encodeURIComponent(name)}`;
}

async function openEditor(name){
  const r = await fetch(`/api/files/content/${encodeURIComponent(currentServer)}/${encodeURIComponent(name)}`);
  const d = await r.json();
  editingFile = name;
  document.getElementById("editorTitle").textContent = "✏️ تعديل: " + name;
  document.getElementById("editorArea").value = d.content || "";
  openModal("editorModal");
}
function closeEditor(){ closeModal("editorModal"); }

async function saveEditorFile(){
  const content = document.getElementById("editorArea").value;
  const r = await fetch(`/api/files/save/${encodeURIComponent(currentServer)}/${encodeURIComponent(editingFile)}`, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({content})
  });
  const d = await r.json();
  toast(d.message || "تم الحفظ");
  closeEditor();
  loadFiles();
}

function renameFile(oldName){
  document.getElementById("renameModalTitle").textContent = "🏷️ إعادة تسمية الملف";
  document.getElementById("renameModalLabel").textContent = "الاسم الجديد للملف";
  document.getElementById("renameModalInput").value = oldName;
  renameCallback = async (newName)=>{
    if(newName === oldName) return;
    const r = await fetch(`/api/files/rename/${encodeURIComponent(currentServer)}`, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({old:oldName, new:newName})
    });
    const d = await r.json();
    toast(d.message || "تمت إعادة التسمية");
    loadFiles();
  };
  openModal("renameModal");
}

async function deleteSingleFile(name){
  const r = await fetch(`/api/files/delete/${encodeURIComponent(currentServer)}`, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({names:[name]})
  });
  const d = await r.json();
  toast(d.message || "تم الحذف");
  loadFiles();
}

async function deleteSelectedFiles(){
  if(!selectedFiles.size) return toast("حدد ملفات أولاً");
  const r = await fetch(`/api/files/delete/${encodeURIComponent(currentServer)}`, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({names:[...selectedFiles]})
  });
  const d = await r.json();
  selectedFiles.clear();
  toast(d.message || "تم الحذف");
  loadFiles();
}

async function setStartup(filename){
  const r = await fetch(`/api/server/set-startup/${encodeURIComponent(currentServer)}`, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({filename})
  });
  const d = await r.json();
  toast(d.message || "تم التعيين");
  await refreshAll();
}

function showFileDetails(name, size, modified){
  document.getElementById("detailsBody").innerHTML = `
    <div class="file-row"><span style="color:var(--muted)">الاسم:</span><strong>${escapeHtml(name)}</strong></div>
    <div class="file-row"><span style="color:var(--muted)">الحجم:</span><strong>${escapeHtml(size)}</strong></div>
    <div class="file-row"><span style="color:var(--muted)">آخر تعديل:</span><strong>${escapeHtml(modified || "—")}</strong></div>
    <div class="file-row"><span style="color:var(--muted)">السيرفر:</span><strong>${escapeHtml(currentServer || "—")}</strong></div>
  `;
  openModal("detailsModal");
}

async function installRequirements(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  const r = await fetch(`/api/server/install/${encodeURIComponent(currentServer)}`, {method:"POST"});
  const d = await r.json();
  toast(d.message || "تم تثبيت المتطلبات");
  pollStats();
}

async function pollStats(){
  if(!currentServer || !currentUser) return;
  const r = await fetch(`/api/server/stats/${encodeURIComponent(currentServer)}`);
  if(!r.ok) return;
  const d = await r.json();
  const text = d.logs || "لا توجد سجلات بعد";
  document.getElementById("logsBox").textContent = text;
  const compact = document.getElementById("filesCompactLogs");
  if(compact) compact.textContent = text;
}

async function repairLogs(){
  if(!currentServer) return toast("اختر سيرفراً أولاً");
  const r = await fetch(`/api/server/logs/repair/${encodeURIComponent(currentServer)}`, {method:"POST"});
  const d = await r.json();
  toast(d.message || "تم إصلاح السجلات");
  pollStats();
}

function renderPricing(){
  const plans = [
    {id:"free", name:"مجاني", price:"$0", specs:"3 سيرفرات · 256MB RAM · 100MB تخزين"},
    {id:"pro", name:"احترافي", price:"$9/شهر", specs:"15 سيرفر · 1024MB RAM · 2GB تخزين"},
    {id:"vip", name:"VIP غير محدود", price:"$29/شهر", specs:"سيرفرات غير محدودة · 4096MB RAM · 20GB تخزين"}
  ];
  document.getElementById("pricingGrid").innerHTML = plans.map(p=>`
    <div class="card">
      <h3>${escapeHtml(p.name)}</h3>
      <h2 style="color:var(--accent);font-size:28px">${escapeHtml(p.price)}</h2>
      <p style="color:var(--muted);font-size:13px">${escapeHtml(p.specs)}</p>
      <button class="btn primary" onclick="selectPlan('${escapeJs(p.id)}')">تفعيل الباقة</button>
    </div>
  `).join("");
}

async function selectPlan(plan){
  const r = await fetch("/api/pricing/select", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({plan})
  });
  const d = await r.json();
  toast(d.message || "تم تحديث الباقة");
  refreshAll();
}

async function startBot(){
  const name = document.getElementById("botName").value.trim() || "telegram_bot";
  const token = document.getElementById("botToken").value.trim();
  const r = await fetch("/api/telegram/start", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({name, token})
  });
  const d = await r.json();
  toast(d.message || "تم تشغيل البوت");
  document.getElementById("botName").value = "";
  document.getElementById("botToken").value = "";
  loadBots();
}

async function loadBots(){
  if(!currentUser) return;
  const r = await fetch("/api/telegram/list");
  if(!r.ok) return;
  const d = await r.json();
  document.getElementById("botsList").innerHTML = (d.bots||[]).map(b=>`
    <div class="file-row">
      <strong>🤖 ${escapeHtml(b.name)}</strong>
      <span class="badge ${b.status==="running" ? "run" : "off"}">${b.status === "running" ? "● يعمل" : "● متوقف"}</span>
    </div>
  `).join("") || `<div style="color:var(--muted);font-size:13px">لا توجد بوتات مضافة حالياً</div>`;
}

const PYTHON_BACKEND_SOURCE = "__BACKEND_SOURCE__";

function renderBackendCode(){
  const el = document.getElementById("pythonBackendCode");
  if(el && !el.textContent) el.textContent = PYTHON_BACKEND_SOURCE;
}

function copyBackendCode(){
  navigator.clipboard.writeText(PYTHON_BACKEND_SOURCE).then(()=>toast("تم نسخ كود الباك إند (Python)")).catch(()=>fallbackCopy(PYTHON_BACKEND_SOURCE));
}

function downloadBackendCode(){
  const blob = new Blob([PYTHON_BACKEND_SOURCE], { type:"text/x-python;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "bot_host.py";
  a.click();
  URL.revokeObjectURL(a.href);
  toast("تم تحميل bot_host.py");
}

window.addEventListener("DOMContentLoaded", async ()=>{
  renderBackendCode();
  const su = localStorage.getItem("saved_user");
  const sp = localStorage.getItem("saved_pass");
  if(su) document.getElementById("loginUser").value = su;
  if(sp) document.getElementById("loginPass").value = sp;

  const r = await fetch("/api/current_user");
  const d = await r.json();
  if(d.success){
    enterApp(d.username);
  }
  setInterval(()=>{
    if(currentUser && currentServer) pollStats();
  }, 5000);
});
</script>
</body>
</html>
"""

# ============== المسارات (Routes) ==============
@app.route("/")
@app.route("/login")
@app.route("/index.html")
@app.route("/admin")
def unified_page():
    try:
        with open(os.path.abspath(__file__), "r", encoding="utf-8", errors="replace") as f:
            src_text = f.read()
    except Exception as e:
        logger.error("فشل قراءة مصدر الباك إند: %s", e, exc_info=True)
        src_text = ""
    safe_json_src = json.dumps(src_text).replace("</", "<\\/")
    html = UNIFIED_HTML.replace('"__BACKEND_SOURCE__"', safe_json_src)
    return Response(html, mimetype="text/html; charset=utf-8")

@app.route("/api/auth/register", methods=["POST"])
@app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip()
    password = (data.get("password") or "").strip()
    if not username or not password:
        return jsonify({"success": False, "message": "اسم المستخدم وكلمة السر مطلوبان"}), 400
    if len(password) < 6:
        return jsonify({"success": False, "message": "كلمة السر يجب أن تكون 6 أحرف على الأقل"}), 400
    if get_user(username):
        return jsonify({"success": False, "message": "اسم المستخدم موجود بالفعل"}), 409
    try:
        user = User(
            username=username, email=email, password=hash_password(password),
            is_admin=(username == ADMIN_USERNAME), max_servers=3, expiry_days=365,
            max_file_size_mb=100, api_key=secrets.token_hex(24)
        )
        db_session.add(user)
        db_session.commit()
        get_user_root_dir(username)
        logger.info("تم إنشاء حساب جديد: %s", username)
        return jsonify({"success": True, "message": "تم إنشاء الحساب بنجاح، يمكنك تسجيل الدخول الآن"})
    except Exception as e:
        db_session.rollback()
        logger.error("فشل إنشاء حساب للمستخدم %s: %s", username, e, exc_info=True)
        return jsonify({"success": False, "message": "تعذر إنشاء الحساب"}), 500

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    user = get_user(username)
    if not user or user.password != hash_password(password):
        logger.warning("محاولة دخول فاشلة للمستخدم: %s", username)
        return jsonify({"success": False, "message": "بيانات الدخول غير صحيحة"}), 401
    if user.is_banned:
        logger.warning("محاولة دخول لحساب محظور: %s", username)
        return jsonify({"success": False, "message": "الحساب محظور"}), 403
    user.last_login = datetime.now()
    db_session.commit()
    session["username"] = username
    session.permanent = bool(data.get("remember_me", False))
    return jsonify({
        "success": True, "message": "تم تسجيل الدخول بنجاح",
        "username": username, "is_admin": user.is_admin, "api_key": user.api_key
    })

@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    resp = make_response(jsonify({"success": True, "message": "تم تسجيل الخروج"}))
    resp.set_cookie("remember_token", "", expires=0)
    return resp

@app.route("/api/current_user")
def api_current_user():
    u = get_auth_user()
    if not u:
        return jsonify({"success": False})
    user = get_user(u)
    return jsonify({"success": True, "username": u, "is_admin": bool(user and user.is_admin), "api_key": user.api_key if user else None})

@app.route("/api/pricing/select", methods=["POST"])
def select_pricing():
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    user = get_user(u)
    plan = ((request.get_json(silent=True) or {}).get("plan") or "free").lower()
    plans = {
        "free": (3, 256, 0.5, 100, False),
        "pro": (15, 1024, 2.0, 2048, False),
        "vip": (999999, 4096, 4.0, 20480, True),
    }
    max_srv, ram, cpu, storage, vip = plans.get(plan, plans["free"])
    user.max_servers = max_srv
    user.is_vip = vip
    user.is_unlimited = vip
    for srv in db_session.query(Server).filter_by(owner=u):
        srv.plan = plan
        srv.ram_limit = ram
        srv.cpu_limit = cpu
        srv.storage_limit = storage
    db_session.commit()
    return jsonify({"success": True, "message": f"تم تفعيل باقة {plan.upper()}"})

# ============== السيرفرات ==============
@app.route("/api/servers")
@app.route("/servers")
def list_servers():
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    user = get_user(u)
    rows = db_session.query(Server).filter_by(owner=u).all()
    servers = []
    total_disk = 0.0
    for s in rows:
        disk = 0
        if os.path.exists(s.path) and is_user_isolated_path(u, s.path):
            for root, _, files in os.walk(s.path):
                for f in files:
                    fp = os.path.join(root, f)
                    if os.path.exists(fp):
                        try:
                            disk += os.path.getsize(fp)
                        except OSError as e:
                            logger.warning("تعذر قراءة حجم الملف %s: %s", fp, e)
        disk_mb = round(disk / (1024 * 1024), 2)
        total_disk += disk_mb
        servers.append({
            "folder": s.folder, "title": s.name, "language": s.language,
            "startup_file": s.startup_file, "startup": s.startup_file,
            "status": s.status, "port": s.port or "--", "plan": s.plan,
            "ram_limit": s.ram_limit, "storage_limit": s.storage_limit,
            "disk_used": disk_mb
        })
    return jsonify({
        "success": True, "servers": servers,
        "stats": {
            "used": len(servers),
            "total": user.max_servers if user else 3,
            "expiry": user.expiry_days if user else 365,
            "disk_used": round(total_disk, 2)
        }
    })

@app.route("/api/server/add", methods=["POST"])
@app.route("/add", methods=["POST"])
def add_server():
    u = get_auth_user()
    if not u:
        return jsonify({"success": False, "message": "غير مصرح"}), 401
    user = get_user(u)
    count = db_session.query(Server).filter_by(owner=u).count()
    if user and count >= user.max_servers:
        return jsonify({"success": False, "message": "وصلت للحد الأقصى من السيرفرات"}), 400
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "My Server").strip()
    lang = (data.get("language") or "python").strip().lower()
    plan = (data.get("plan") or "free").strip().lower()
    folder = f"{u}_{re.sub(r'[^A-Za-z0-9_-]', '_', name)}_{int(time.time())}"
    path = os.path.join(get_user_servers_dir(u), folder)
    os.makedirs(path, exist_ok=True)
    open(os.path.join(path, "out.log"), "w", encoding="utf-8").close()
    if lang in ("nodejs", "javascript", "js"):
        ensure_js_project_ready(path)
    assigned_port = get_assigned_port()
    srv = Server(
        folder=folder, owner=u, name=name, path=path,
        language=lang, type=lang.upper(), plan=plan,
        port=assigned_port, status="Stopped"
    )
    db_session.add(srv)
    db_session.commit()
    return jsonify({"success": True, "folder": folder, "port": assigned_port, "message": f"✅ تم إنشاء السيرفر {name}"})

@app.route("/api/server/rename/<folder>", methods=["POST"])
def rename_server_folder(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False, "message": "غير موجود"}), 404
    new_name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not new_name:
        return jsonify({"success": False, "message": "الاسم مطلوب"}), 400
    srv.name = new_name
    db_session.commit()
    return jsonify({"success": True, "message": "✅ تم تعديل اسم المجلد"})

@app.route("/api/server/action/<folder>/<action>", methods=["POST"])
def server_action(folder, action):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False, "message": "غير مصرح"}), 403
    if action == "start":
        ok = start_server_process(folder)
        return jsonify({"success": ok, "message": "✅ تم التشغيل" if ok else "فشل التشغيل (تأكد من وجود ملف رئيسي)"})
    if action == "stop":
        stop_server_process(folder, force_kill=False)
        return jsonify({"success": True, "message": "🛑 تم الإيقاف"})
    if action == "kill":
        stop_server_process(folder, force_kill=True)
        return jsonify({"success": True, "message": "✖️ تم إنهاء الجلسة قسرياً"})
    if action == "restart":
        ok = restart_server(folder)
        return jsonify({"success": ok, "message": "✅ تم إعادة التشغيل"})
    if action == "delete":
        stop_server_process(folder, force_kill=True)
        remove_docker_container(folder)
        if os.path.exists(srv.path) and is_safe_path(get_user_servers_dir(u), srv.path):
            shutil.rmtree(srv.path, ignore_errors=True)
        db_session.delete(srv)
        db_session.commit()
        return jsonify({"success": True, "message": "🗑️ تم حذف السيرفر"})
    return jsonify({"success": False})

@app.route("/api/server/stats/<folder>")
def server_stats(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    log_path = os.path.join(srv.path, "out.log")
    logs = ""
    if os.path.exists(log_path) and is_user_isolated_path(u, log_path):
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                logs = "\n".join(f.read().splitlines()[-400:])
        except Exception as e:
            logger.error("فشل قراءة سجل السيرفر %s: %s", folder, e, exc_info=True)
    return jsonify({"success": True, "status": srv.status, "logs": logs, "port": srv.port, "ip": get_public_ip()})

@app.route("/api/server/logs/repair/<folder>", methods=["POST"])
def repair_server_logs(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    log_path = os.path.join(srv.path, "out.log")
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(f"[SYSTEM] Log repaired at {datetime.now().isoformat()}\n")
        return jsonify({"success": True, "message": "✅ تم إصلاح السجلات"})
    except Exception as e:
        logger.error("فشل إصلاح سجل السيرفر %s: %s", folder, e, exc_info=True)
        return jsonify({"success": False, "message": "تعذر إصلاح السجلات"}), 500

@app.route("/api/server/set-startup/<folder>", methods=["POST"])
def set_startup(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    filename = sanitize_name((request.get_json(silent=True) or {}).get("filename") or "")
    fp = os.path.join(srv.path, filename)
    if not is_user_isolated_path(u, fp) or not os.path.exists(fp):
        return jsonify({"success": False, "message": "الملف غير موجود"}), 404
    srv.startup_file = filename
    db_session.commit()
    auto_ok = restart_server(folder) if srv.status == "Running" else start_server_process(folder)
    return jsonify({
        "success": True,
        "auto_started": auto_ok,
        "message": f"✅ تم تعيين {filename} كملف تشغيل" + (" وتم التشغيل تلقائياً" if auto_ok else "")
    })

@app.route("/api/server/install/<folder>", methods=["POST"])
def install_reqs(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    lang = (srv.language or "python").lower()
    log_path = os.path.join(srv.path, "out.log")
    lf = open(log_path, "a", encoding="utf-8")
    if lang in ("nodejs", "javascript", "js"):
        ok = ensure_js_project_ready(srv.path, lf)
        lf.close()
        return jsonify({"success": ok, "message": "✅ تم تثبيت حزم Node.js تلقائياً" if ok else "تعذر تثبيت حزم Node.js"})
    req_path = os.path.join(srv.path, "requirements.txt")
    if not os.path.exists(req_path):
        lf.close()
        return jsonify({"success": False, "message": "requirements.txt غير موجود"})
    lf.write("\n📦 تثبيت المكتبات...\n")
    lf.flush()
    try:
        subprocess.Popen(
            [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
            cwd=srv.path, stdout=lf, stderr=subprocess.STDOUT
        )
    except Exception as e:
        logger.error("فشل بدء تثبيت requirements.txt للسيرفر %s: %s", folder, e, exc_info=True)
        lf.close()
        return jsonify({"success": False, "message": "تعذر بدء التثبيت"}), 500
    lf.close()
    return jsonify({"success": True, "message": "📦 بدأ تثبيت المكتبات"})

# ============== الملفات ==============
@app.route("/api/files/list/<folder>")
def list_files(folder):
    u = get_auth_user()
    if not u:
        return jsonify([]), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv or not os.path.exists(srv.path) or not is_user_isolated_path(u, srv.path):
        return jsonify([])
    items = []
    for f in os.listdir(srv.path):
        if f in ("out.log", "server.log", "meta.json"):
            continue
        fp = os.path.join(srv.path, f)
        st = os.stat(fp)
        items.append({
            "name": f, "is_dir": os.path.isdir(fp),
            "size": f"{st.st_size / 1024:.1f} KB",
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        })
    return jsonify(sorted(items, key=lambda x: (not x["is_dir"], x["name"].lower())))

@app.route("/api/files/mkdir/<folder>", methods=["POST"])
def make_server_dir(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    name = sanitize_name((request.get_json(silent=True) or {}).get("name") or "")
    if not name:
        return jsonify({"success": False, "message": "اسم المجلد مطلوب"}), 400
    dest = os.path.join(srv.path, name)
    if not is_user_isolated_path(u, dest):
        return jsonify({"success": False, "message": "مسار غير مسموح"}), 403
    os.makedirs(dest, exist_ok=True)
    return jsonify({"success": True, "message": f"📁 تم إنشاء المجلد {name}"})

@app.route("/api/files/upload/<folder>", methods=["POST"])
def upload_files(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    files = request.files.getlist("files[]")
    saved = 0
    uploaded_js = []
    uploaded_py = []
    for f in files:
        if not f or not f.filename:
            continue
        raw = f.read()
        ok, reason = scan_malicious_content(f.filename, raw)
        if not ok:
            logger.warning("رفض رفع ملف %s للمستخدم %s: %s", f.filename, u, reason)
            return jsonify({"success": False, "message": f"تم رفض {f.filename}: {reason}"}), 400
        safe = sanitize_name(f.filename)
        dest = os.path.join(srv.path, safe)
        if not is_user_isolated_path(u, dest):
            return jsonify({"success": False, "message": "مسار غير مسموح"}), 403
        with open(dest, "wb") as out:
            out.write(raw)
        if safe.lower().endswith(".js"):
            uploaded_js.append(safe)
        if safe.lower().endswith(".py"):
            uploaded_py.append(safe)
        if safe.lower().endswith(".zip"):
            with zipfile.ZipFile(dest, "r") as z:
                for member in z.namelist():
                    if member.endswith("/"):
                        continue
                    m_ok, m_reason = scan_malicious_content(member, z.read(member)[:65536])
                    if not m_ok:
                        logger.warning("رفض ملف داخل ZIP (%s) للمستخدم %s: %s", member, u, m_reason)
                        return jsonify({"success": False, "message": f"تم رفض ملف داخل ZIP ({member}): {m_reason}"}), 400
                    m_dest = os.path.join(srv.path, member)
                    if is_user_isolated_path(u, m_dest):
                        os.makedirs(os.path.dirname(m_dest), exist_ok=True)
                        with open(m_dest, "wb") as mf:
                            mf.write(z.read(member))
                        if member.lower().endswith(".js"):
                            uploaded_js.append(os.path.basename(member))
                        if member.lower().endswith(".py"):
                            uploaded_py.append(os.path.basename(member))
        saved += 1

    if (srv.language or "").lower() in ("nodejs", "javascript", "js") or uploaded_js:
        if not srv.startup_file and uploaded_js:
            srv.startup_file = "index.js" if "index.js" in uploaded_js else uploaded_js[0]
            db_session.commit()
        ensure_js_project_ready(srv.path)
    elif not srv.startup_file and uploaded_py:
        srv.startup_file = "main.py" if "main.py" in uploaded_py else uploaded_py[0]
        db_session.commit()

    # تشغيل التطبيق تلقائياً عند ربط/رفع الملفات
    auto_started = False
    if saved > 0:
        auto_started = restart_server(folder) if srv.status == "Running" else start_server_process(folder)

    return jsonify({
        "success": True,
        "auto_started": auto_started,
        "message": f"✅ تم رفع {saved} ملف بأمان" + (" وتم التشغيل التلقائي" if auto_started else "")
    })

@app.route("/api/files/content/<folder>/<path:filename>")
def get_file_content(folder, filename):
    u = get_auth_user()
    if not u:
        return jsonify({"content": ""}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"content": ""}), 403
    fp = os.path.join(srv.path, filename)
    if not is_user_isolated_path(u, fp) or not os.path.isfile(fp):
        return jsonify({"content": ""}), 404
    with open(fp, "r", encoding="utf-8", errors="replace") as f:
        return jsonify({"content": f.read()})

@app.route("/api/files/save/<folder>/<path:filename>", methods=["POST"])
def save_file(folder, filename):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    fp = os.path.join(srv.path, filename)
    if not is_user_isolated_path(u, fp):
        return jsonify({"success": False}), 403
    content = (request.get_json(silent=True) or {}).get("content", "")
    ok, reason = scan_malicious_content(filename, content.encode("utf-8"))
    if not ok:
        logger.warning("رفض حفظ ملف %s للمستخدم %s: %s", filename, u, reason)
        return jsonify({"success": False, "message": reason}), 400
    with open(fp, "w", encoding="utf-8") as f:
        f.write(content)
    return jsonify({"success": True, "message": "✅ تم حفظ الملف"})

@app.route("/api/files/rename/<folder>", methods=["POST"])
def rename_file(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    data = request.get_json(silent=True) or {}
    old_p = os.path.join(srv.path, data.get("old", ""))
    new_p = os.path.join(srv.path, sanitize_name(data.get("new", "")))
    if not is_user_isolated_path(u, old_p) or not is_user_isolated_path(u, new_p):
        return jsonify({"success": False}), 403
    try:
        os.rename(old_p, new_p)
        return jsonify({"success": True, "message": "✅ تمت إعادة التسمية"})
    except Exception as e:
        logger.error("تعذر إعادة تسمية الملف في %s: %s", folder, e, exc_info=True)
        return jsonify({"success": False, "message": f"تعذر إعادة التسمية: {e}"}), 400

@app.route("/api/files/delete/<folder>", methods=["POST"])
def delete_files(folder):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    names = (request.get_json(silent=True) or {}).get("names", [])
    deleted = 0
    for n in names:
        fp = os.path.join(srv.path, n)
        if is_user_isolated_path(u, fp) and os.path.exists(fp):
            try:
                shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
                deleted += 1
            except Exception as e:
                logger.warning("فشل حذف %s: %s", fp, e, exc_info=True)
    return jsonify({"success": True, "message": f"🗑️ تم حذف {deleted} ملف"})

@app.route("/api/files/download/<folder>/<path:filename>")
def download_file(folder, filename):
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"success": False}), 403
    fp = os.path.join(srv.path, filename)
    if not is_user_isolated_path(u, fp) or not os.path.isfile(fp):
        return jsonify({"success": False}), 404
    return send_file(fp, as_attachment=True)

# ============== رابط المشروع والبروكسي (تشغيل تلقائي عند الربط) ==============
@app.route("/p/<folder>/", defaults={"subpath": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
@app.route("/p/<folder>/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def project_runner_link(folder, subpath):
    if request.method == "OPTIONS":
        return ("", 204)
    u = get_auth_user()
    if not u:
        return jsonify({"error": "Unauthorized"}), 401
    srv = db_session.query(Server).filter_by(folder=folder, owner=u).first()
    if not srv:
        return jsonify({"error": "Project not found"}), 404

    # تشغيل تلقائي عند أي ربط/طلب على الرابط
    if srv.status != "Running":
        start_server_process(folder)

    if srv.port:
        for _ in range(6):
            try:
                url = f"http://127.0.0.1:{srv.port}/{subpath}"
                if request.query_string:
                    url += "?" + request.query_string.decode("utf-8", errors="ignore")
                headers = {
                    k: v for k, v in request.headers
                    if k.lower() not in ("host", "connection", "content-length")
                }
                resp = requests.request(request.method, url, headers=headers, data=request.get_data(), timeout=15)
                out = make_response(resp.content, resp.status_code)
                for k, v in resp.headers.items():
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding", "connection"):
                        out.headers[k] = v
                return out
            except requests.exceptions.ConnectionError:
                time.sleep(0.35)
            except Exception as e:
                logger.warning("Proxy fallback for %s (%s): %s", folder, subpath, e)
                break

    target = subpath or srv.startup_file or "index.html"
    fp = os.path.join(srv.path, target)
    if not is_user_isolated_path(u, fp) or not os.path.isfile(fp):
        return jsonify({"status": srv.status, "port": srv.port, "message": "المشروع جاهز للتشغيل أو الملف غير موجود"}), 200
    return send_file(fp)

@app.route("/proxy/<int:port>/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def proxy(port, path):
    if request.method == "OPTIONS":
        return ("", 204)
    u = get_auth_user()
    if not u:
        return jsonify({"error": "Unauthorized"}), 401
    if port < PORT_RANGE_START or port > PORT_RANGE_END:
        return jsonify({"error": "Invalid port"}), 400
    owned_srv = db_session.query(Server).filter_by(owner=u, port=port).first()
    if not owned_srv and not is_admin(u):
        return jsonify({"error": "Forbidden port"}), 403
    if owned_srv and owned_srv.status != "Running":
        start_server_process(owned_srv.folder)
    url = f"http://127.0.0.1:{port}/{path}"
    if request.query_string:
        url += "?" + request.query_string.decode("utf-8", errors="ignore")
    headers = {
        k: v for k, v in request.headers
        if k.lower() not in ("host", "connection", "content-length")
    }
    try:
        resp = requests.request(request.method, url, headers=headers, data=request.get_data(), timeout=30)
        out = make_response(resp.content, resp.status_code)
        for k, v in resp.headers.items():
            if k.lower() not in ("content-encoding", "content-length", "transfer-encoding", "connection"):
                out.headers[k] = v
        return out
    except requests.exceptions.ConnectionError as e:
        logger.warning("Proxy connection refused on port %s: %s", port, e)
        return jsonify({"error": "Connection refused"}), 503
    except Exception as e:
        logger.error("Proxy error on port %s: %s", port, e, exc_info=True)
        return jsonify({"error": str(e)}), 500

# ============== بوتات تلجرام ==============
@app.route("/api/telegram/start", methods=["POST"])
def start_telegram_bot():
    u = get_auth_user()
    if not u:
        return jsonify({"success": False}), 401
    data = request.get_json(silent=True) or {}
    name = sanitize_name(data.get("name") or "telegram_bot")
    token = (data.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "التوكن مطلوب"}), 400
    runner = os.path.join(BASE_DIR, "telegram_bot.py")
    if not os.path.exists(runner):
        return jsonify({"success": False, "message": "ملف telegram_bot.py غير موجود"}), 404
    log_path = os.path.join(LOGS_DIR, f"{name}.log")
    lf = open(log_path, "a", encoding="utf-8")
    try:
        proc = subprocess.Popen([sys.executable, "-u", runner, token, name], stdout=lf, stderr=subprocess.STDOUT)
    except Exception as e:
        logger.error("فشل تشغيل بوت تيليجرام %s: %s", name, e, exc_info=True)
        lf.close()
        return jsonify({"success": False, "message": "تعذر تشغيل البوت"}), 500
    lf.close()
    TELEGRAM_BOTS[name] = proc
    cfg = load_bots_config()
    cfg[name] = {"status": "running", "started_at": datetime.now().isoformat(), "token": token[:16] + "..."}
    save_bots_config(cfg)
    return jsonify({"success": True, "message": f"تم تشغيل البوت {name}"})

@app.route("/api/telegram/list")
def list_telegram_bots():
    if not get_auth_user():
        return jsonify({"success": False}), 401
    cfg = load_bots_config()
    bots = []
    for name, info in cfg.items():
        proc = TELEGRAM_BOTS.get(name)
        running = bool(proc and proc.poll() is None)
        bots.append({"name": name, "status": "running" if running else "stopped", "started_at": info.get("started_at")})
    return jsonify({"success": True, "bots": bots})

if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 21910)))
    logger.info("بدء تشغيل خادم EHAB HOST على المنفذ %s", port)
    app.run(host="0.0.0.0", port=port, debug=False)
