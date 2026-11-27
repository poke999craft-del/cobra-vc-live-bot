import os
import re
import gc
import html
import inspect
import asyncio
import hashlib
import io
import json
import logging
import random
import shutil
import time
import traceback
from datetime import datetime
from urllib.parse import urlparse
from aiohttp import web
import aiohttp

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, ConversationHandler, filters
)
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.utils import get_peer_id
from telethon.errors import (
    SessionPasswordNeededError, PhoneCodeInvalidError,
    PhoneCodeExpiredError, PasswordHashInvalidError,
    PhoneNumberInvalidError, PhoneNumberBannedError,
    PhoneNumberFloodError, FloodWaitError,
    AuthKeyUnregisteredError, AuthKeyInvalidError,
    UserDeactivatedError, UserDeactivatedBanError
)
from telethon.tl.functions.channels import JoinChannelRequest, GetFullChannelRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest, ImportChatInviteRequest, GetFullChatRequest
)
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.phone import (
    LeaveGroupCallRequest, EditGroupCallParticipantRequest, GetGroupCallRequest
)
from telethon.tl.types import (
    InputPeerSelf, InputPeerUser, UpdateGroupCallParticipants,
    Channel
)

from pytgcalls import PyTgCalls
from pytgcalls.types import GroupCallConfig
from pytgcalls.exceptions import (
    NoActiveGroupCall, NotInCallError, MTProtoClientNotConnected
)


# ── Styled Inline Button (Bot API 9.4+) ──────────────────────
class Btn(InlineKeyboardButton):
    """InlineKeyboardButton with style support (Bot API 9.4+)."""
    def __init__(self, *args, style: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._style = style

    def to_dict(self, *args, **kwargs):
        d = super().to_dict(*args, **kwargs)
        if getattr(self, "_style", ""):
            d["style"] = self._style
        return d


# ── Styled Reply Keyboard Button (Bot API 9.4+) ───────────────
class SBtn(KeyboardButton):
    """KeyboardButton with style support (Bot API 9.4+)."""
    def __init__(self, *args, style: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._style = style

    def to_dict(self, *args, **kwargs):
        d = super().to_dict(*args, **kwargs)
        if getattr(self, "_style", ""):
            d["style"] = self._style
        return d


def _h(s) -> str:
    """Escape text safely for Telegram HTML parse mode."""
    return html.escape(str(s or ""))


logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
# Silence noisy library logs to save CPU & disk I/O
for _noisy in ("httpx", "httpcore", "telegram", "telethon", "pytgcalls", "ntgcalls", "aiohttp.access"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

# ════════════════════════════════════════════════════
# BOT CONFIGURATION — সব তথ্য শুধু এই এক জায়গায় বসাবেন
#
# নিচের চারটি লাইনের quotation mark (" ") এর ভেতরে নিজের তথ্য Paste করুন।
# ════════════════════════════════════════════════════

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OWNER_ID  = "7930734250"
API_ID    = "36143175"
API_HASH  = "7e1aa04bf6d659a0de1c82e2f4cb8a00"

# Configuration validation — ভুল/ফাঁকা তথ্য থাকলে শুরুতেই স্পষ্ট Error দেখাবে।
_REQUIRED_VALUES = {
    "BOT_TOKEN": BOT_TOKEN,
    "OWNER_ID": OWNER_ID,
    "API_ID": API_ID,
    "API_HASH": API_HASH,
}
_PLACEHOLDER_PREFIX = "PASTE_YOUR_"
_missing = [
    key for key, value in _REQUIRED_VALUES.items()
    if not isinstance(value, str) or not value.strip()
    or value.strip().startswith(_PLACEHOLDER_PREFIX)
]
if _missing:
    raise RuntimeError(
        "প্রথমে bot.py-এর একদম উপরের BOT CONFIGURATION অংশে এই তথ্যগুলো বসান: "
        + ", ".join(_missing)
    )

BOT_TOKEN = BOT_TOKEN.strip()
OWNER_ID  = OWNER_ID.strip()
API_ID    = API_ID.strip()
API_HASH  = API_HASH.strip()

if not OWNER_ID.isdigit():
    raise RuntimeError("OWNER_ID-তে শুধু আপনার Telegram Numeric User ID দিন।")
if not API_ID.isdigit():
    raise RuntimeError("API_ID-তে শুধু সংখ্যার Telegram API ID দিন।")
if ":" not in BOT_TOKEN or len(BOT_TOKEN) < 30:
    raise RuntimeError("BOT_TOKEN সঠিক নয়। @BotFather থেকে পাওয়া সম্পূর্ণ Bot Token দিন।")
if not re.fullmatch(r"[0-9a-fA-F]{32}", API_HASH):
    raise RuntimeError("API_HASH সঠিক নয়। my.telegram.org থেকে পাওয়া 32-character API Hash দিন।")

OWNER_ID = int(OWNER_ID)
API_ID   = int(API_ID)

# ডেটা ফাইলের জায়গা — সবসময় bot.py এর নিজের ফোল্ডারে সেভ হবে (হোস্টিং প্যানেল/VPS উভয়ের জন্য নিরাপদ)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", "").strip() or _SCRIPT_DIR
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = _SCRIPT_DIR
ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")
ADMIN_FILE    = os.path.join(DATA_DIR, "admins.json")
AI_CHAT_FILE  = os.path.join(DATA_DIR, "ai_chat.json")
AUTO_BIO_FILE = os.path.join(DATA_DIR, "auto_bio.json")
DM_ALERT_FILE = os.path.join(DATA_DIR, "dm_alert_admins.json")
CUSTOM_NAME_FILE = os.path.join(DATA_DIR, "custom_name.json")
DP_PHOTOS_DIR = os.path.join(DATA_DIR, "dp_photos")
DP_SEED_DIR = os.path.join(_SCRIPT_DIR, "assets", "dp_seed")
LIVE_PARTICIPANTS_FILE = os.path.join(DATA_DIR, "live_participants.json")
DP_GENDER_FILE = os.path.join(DATA_DIR, "dp_gender.json")
PORT = int(os.environ.get("PORT", "10000"))

# ─── LOW-LOAD TUNING CONSTANTS ────────────────────────────────────────────────
KEEPALIVE_INTERVAL   = max(20.0, float(os.environ.get("KEEPALIVE_INTERVAL", "45")))
JOIN_CONCURRENCY     = 2      # 2 at a time prevents WebRTC ICE/DTLS CPU spikes
REJOIN_CONCURRENCY   = 2      # Smooth auto-rejoin without CPU spikes
CHECK_CONCURRENCY    = 4      # Gentle health-check concurrency
LEAVE_CONCURRENCY    = 4      # Fast yet safe clean leave
ENTITY_CACHE_LIMIT   = 50     # Cut Telethon default 5000-entity cache to save RAM
MAX_OTP_ATTEMPTS     = 3
MAX_2FA_ATTEMPTS     = 3
ACCOUNTS_PER_PAGE    = 8
ERROR_ALERT_COOLDOWN = 30.0

_TELETHON_SUPPORTS_ENTITY_LIMIT = (
    "entity_cache_limit" in inspect.signature(TelegramClient.__init__).parameters
)

# ─── DEVICE PROFILES (Per-Account Unique Fingerprint) ─────────────────────────
DEVICE_PROFILES = [
    {"device_model": "Samsung Galaxy S24 Ultra", "system_version": "Android 14", "app_version": "11.2.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Samsung Galaxy S23",       "system_version": "Android 14", "app_version": "11.1.3", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Samsung Galaxy A55 5G",    "system_version": "Android 14", "app_version": "11.2.0", "lang_code": "en", "system_lang_code": "en-GB"},
    {"device_model": "Google Pixel 8 Pro",       "system_version": "Android 15", "app_version": "11.3.0", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Google Pixel 7a",          "system_version": "Android 14", "app_version": "11.1.0", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Xiaomi 14",                "system_version": "Android 14", "app_version": "11.2.2", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Redmi Note 13 Pro",        "system_version": "Android 14", "app_version": "11.0.4", "lang_code": "en", "system_lang_code": "en-IN"},
    {"device_model": "OnePlus 12",               "system_version": "Android 14", "app_version": "11.2.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "OnePlus Nord 4",           "system_version": "Android 14", "app_version": "11.1.2", "lang_code": "en", "system_lang_code": "en-GB"},
    {"device_model": "POCO F6",                  "system_version": "Android 14", "app_version": "11.0.8", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Realme GT 6",              "system_version": "Android 14", "app_version": "11.2.0", "lang_code": "en", "system_lang_code": "en-IN"},
    {"device_model": "Vivo V30 Pro",             "system_version": "Android 14", "app_version": "11.1.5", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "OPPO Reno12",              "system_version": "Android 14", "app_version": "11.1.1", "lang_code": "en", "system_lang_code": "en-US"},
    {"device_model": "Nothing Phone (2)",        "system_version": "Android 14", "app_version": "11.2.3", "lang_code": "en", "system_lang_code": "en-GB"},
]

# ─── STATES ────────────────────────────────────────────────────────────────────
(
    MAIN_MENU,
    WAIT_PHONE,
    WAIT_CODE,
    WAIT_2FA,
    WAIT_LINK,
    WAIT_COUNT,
    WAIT_IMPORT,
    WAIT_PROXY,
    WAIT_AICHAT_LIVE,
    WAIT_AICHAT_CHANNEL,
    WAIT_CN_FIRST,
    WAIT_CN_LAST,
    WAIT_CN_APPEND,
    WAIT_BIO,
    WAIT_DMALERT,
    WAIT_DP,
    WAIT_SCAN_LINK,
) = range(17)

_MENU_BUTTON_REGEX = r"^(✦|◉|⬩➤|➤|⌖|▸|⟭|✙)"


# ─── RESILIENT STORAGE (DISK + IN-MEMORY MIRROR) ───────────────────────────────
_memory_accounts = None


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        logging.error("Could not read %s: %s", path, exc)
        return default


def _atomic_json_write(path, data) -> bool:
    """Write JSON safely with fallback for container/panel filesystems."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            pass

    payload = json.dumps(data, indent=2, ensure_ascii=False)
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except OSError as exc:
        logging.warning("Atomic write failed for %s (%s), trying direct write", path, exc)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
            return True
        except OSError as exc2:
            logging.error("Direct write also failed for %s: %s", path, exc2)
            return False
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def load_accounts() -> dict:
    global _memory_accounts
    if os.path.exists(ACCOUNTS_FILE):
        value = _load_json(ACCOUNTS_FILE, None)
        if isinstance(value, dict):
            parsed = {
                str(k): v for k, v in value.items()
                if isinstance(v, dict) and isinstance(v.get("session"), str) and len(v.get("session", "")) >= 10
            }
            _memory_accounts = dict(parsed)
            return parsed
    if isinstance(_memory_accounts, dict):
        return dict(_memory_accounts)
    _memory_accounts = {}
    return {}


def save_accounts(data: dict) -> bool:
    """Persist accounts to disk and always keep in-memory mirror synced."""
    global _memory_accounts
    if not isinstance(data, dict):
        raise ValueError("Accounts data must be a dictionary")
    _memory_accounts = dict(data)
    return _atomic_json_write(ACCOUNTS_FILE, data)


def _deterministic_device(phone: str) -> dict:
    digest = hashlib.sha256(phone.encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(DEVICE_PROFILES)
    return dict(DEVICE_PROFILES[idx])


def _random_device() -> dict:
    return dict(random.choice(DEVICE_PROFILES))


def _resolve_device(phone: str, info: dict = None) -> dict:
    dev = (info or {}).get("device") if isinstance(info, dict) else None
    if isinstance(dev, dict) and dev.get("device_model") and dev.get("system_version"):
        return {
            "device_model": str(dev["device_model"]),
            "system_version": str(dev["system_version"]),
            "app_version": str(dev.get("app_version") or "11.2.0"),
            "lang_code": str(dev.get("lang_code") or "en"),
            "system_lang_code": str(dev.get("system_lang_code") or "en-US"),
        }
    return _deterministic_device(phone)


# ─── PROXY PARSER ──────────────────────────────────────────────────────────────
def parse_proxy_string(proxy_str: str):
    """Parse proxy string into a Telethon-compatible proxy dict."""
    raw = (proxy_str or "").strip()
    if not raw:
        return None

    scheme = "socks5"
    host = None
    port = None
    username = None
    password = None

    if "://" in raw:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "socks5").lower()
        if scheme == "https":
            scheme = "http"
        if scheme not in ("socks5", "socks4", "http"):
            raise ValueError(f"Unsupported proxy protocol: {scheme}")
        host = parsed.hostname
        port = parsed.port
        username = parsed.username
        password = parsed.password
    else:
        parts = raw.split(":")
        if len(parts) == 2:
            host, port_s = parts
            port = int(port_s)
        elif len(parts) == 4:
            host, port_s, username, password = parts
            port = int(port_s)
        elif len(parts) == 3 and parts[0].lower() in ("socks5", "socks4", "http"):
            scheme, host, port_s = parts[0].lower(), parts[1], parts[2]
            port = int(port_s)
        elif len(parts) == 5 and parts[0].lower() in ("socks5", "socks4", "http"):
            scheme, host, port_s, username, password = (
                parts[0].lower(), parts[1], parts[2], parts[3], parts[4]
            )
            port = int(port_s)
        else:
            raise ValueError(
                "Invalid proxy format. Use socks5://user:pass@host:port or host:port:user:pass"
            )

    if not host or not port or not (1 <= int(port) <= 65535):
        raise ValueError("Invalid proxy host or port.")

    proxy_dict = {
        "proxy_type": scheme,
        "addr": host,
        "port": int(port),
        "rdns": True,
    }
    if username:
        proxy_dict["username"] = username
    if password:
        proxy_dict["password"] = password
    return proxy_dict


def _mask_proxy(proxy_str: str) -> str:
    if not proxy_str:
        return "Direct"
    try:
        p = parse_proxy_string(proxy_str)
        if not p:
            return "Direct"
        auth = "⛭ " if p.get("username") else ""
        return f"{auth}{p['proxy_type']}://{p['addr']}:{p['port']}"
    except Exception:
        return "Invalid"


def parse_import_data(data):
    """Normalize exported accounts data to {phone: {name, session, ...}}."""
    entries = {}
    invalid = 0
    items = []
    if isinstance(data, dict):
        if "session" in data and "phone" in data:
            items = [(data.get("phone"), data)]
        else:
            items = list(data.items())
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "phone" in item:
                items.append((item.get("phone"), item))
            else:
                invalid += 1
    else:
        raise ValueError("File format not recognized")

    for phone_raw, info in items:
        if not isinstance(info, dict):
            invalid += 1
            continue
        session = str(info.get("session") or "").strip()
        phone = re.sub(r"[\s\-()]+", "", str(phone_raw or info.get("phone") or ""))
        if phone and not phone.startswith("+") and phone.isdigit():
            phone = "+" + phone
        if not phone or len(session) < 20:
            invalid += 1
            continue
        name = str(info.get("name") or phone).strip()
        entry = {
            "name": name,
            "session": session,
            "device": _resolve_device(phone, info),
        }
        proxy_val = str(info.get("proxy") or "").strip()
        if proxy_val:
            try:
                parse_proxy_string(proxy_val)
                entry["proxy"] = proxy_val
            except ValueError:
                pass
        entries[phone] = entry
    return entries, invalid


# ─── RUNTIME STATE ─────────────────────────────────────────────────────────────
pending_clients  = {}
active_clients   = {}
live_sessions    = {}
live_handlers    = {}
call_engines     = {}
live_state       = {}
last_dead_phones = {}
_global_watchdog_task = None
_bot_app_ref = None
_last_error_alert_at = 0.0
_last_mute_at: dict = {}


# ─── KEYBOARDS & UI HELPERS ────────────────────────────────────────────────────
def main_kb():
    return ReplyKeyboardMarkup([
        [SBtn("✦ 𝐀𝐝𝐝 𝐀𝐜𝐜𝐨𝐮𝐧𝐭", style="primary"), SBtn("◉ 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary")],
        [SBtn("⬩➤ 𝐈𝐦𝐩𝐨𝐫𝐭 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary"), SBtn("➤ 𝐄𝐱𝐩𝐨𝐫𝐭 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary")],
        [SBtn("⌖ 𝐂𝐡𝐞𝐜𝐤 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary"), SBtn("▸ 𝐋𝐢𝐯𝐞 𝐒𝐭𝐚𝐭𝐮𝐬", style="primary")],
        [SBtn("⟭ 𝐉𝐨𝐢𝐧 𝐋𝐢𝐯𝐞 𝐍𝐨𝐰", style="success"), SBtn("✙ 𝐋𝐞𝐚𝐯𝐞 𝐋𝐢𝐯𝐞", style="danger")],
    ], resize_keyboard=True)


def live_kb():
    return ReplyKeyboardMarkup([
        [SBtn("✦ 𝐀𝐝𝐝 𝐀𝐜𝐜𝐨𝐮𝐧𝐭", style="primary"), SBtn("◉ 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary")],
        [SBtn("⬩➤ 𝐈𝐦𝐩𝐨𝐫𝐭 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary"), SBtn("➤ 𝐄𝐱𝐩𝐨𝐫𝐭 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary")],
        [SBtn("⌖ 𝐂𝐡𝐞𝐜𝐤 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬", style="primary"), SBtn("▸ 𝐋𝐢𝐯𝐞 𝐒𝐭𝐚𝐭𝐮𝐬", style="success")],
        [SBtn("⟭ 𝐉𝐨𝐢𝐧 𝐋𝐢𝐯𝐞 𝐍𝐨𝐰", style="primary"), SBtn("✙ 𝐋𝐞𝐚𝐯𝐞 𝐋𝐢𝐯𝐞", style="danger")],
    ], resize_keyboard=True)


def _kb_for_chat(chat_id):
    return live_kb() if chat_id in live_sessions else main_kb()


def _progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return "░" * width
    filled = int(round((done / total) * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def _format_duration(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _process_ram_mb() -> float:
    """Read current bot RSS memory in MB on Linux (zero extra dependencies)."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024.0, 1)
    except Exception:
        pass
    return 0.0


def is_owner(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id == OWNER_ID)


def load_admins():
    """Load admins.json. New format: {"owners": [uid], "admins": {"uid": {limit, expires_at, granted_by, created_at}}}.
    Old list format migrates in-memory: each id becomes an admin with ALL limit, PERM expiry."""
    value = _load_json(ADMIN_FILE, [])
    data = {"owners": [], "admins": {}}
    if isinstance(value, list):
        for x in value:
            try:
                uid = int(x)
            except (TypeError, ValueError):
                continue
            data["admins"][str(uid)] = {
                "limit": None, "expires_at": None,
                "granted_by": OWNER_ID, "created_at": int(time.time()),
            }
        return data
    if isinstance(value, dict):
        try:
            data["owners"] = [int(x) for x in (value.get("owners") or [])]
        except (TypeError, ValueError):
            data["owners"] = []
        raw_admins = value.get("admins") or {}
        if isinstance(raw_admins, dict):
            for k, v in raw_admins.items():
                try:
                    uid = int(k)
                except (TypeError, ValueError):
                    continue
                if isinstance(v, dict):
                    data["admins"][str(uid)] = {
                        "limit": v.get("limit"),
                        "expires_at": v.get("expires_at"),
                        "granted_by": v.get("granted_by", OWNER_ID),
                        "created_at": v.get("created_at"),
                    }
        return data
    return data


def save_admins(data):
    _atomic_json_write(ADMIN_FILE, data)


def _is_owner_id(uid) -> bool:
    return uid == OWNER_ID or uid in (admins.get("owners") or [])


def _admin_record(uid: int):
    return (admins.get("admins") or {}).get(str(uid))


def _prune_expired_admins() -> bool:
    """Drop expired admin records (lazy expiry — no background loop). Persists if anything changed."""
    now = int(time.time())
    recs = admins.get("admins") or {}
    expired = [k for k, v in recs.items()
               if isinstance(v, dict) and v.get("expires_at") and v["expires_at"] <= now]
    if not expired:
        return False
    for k in expired:
        recs.pop(k, None)
    save_admins(admins)
    return True


def is_admin_user(uid: int) -> bool:
    if _is_owner_id(uid):
        return True
    rec = _admin_record(uid)
    if not rec:
        return False
    if rec.get("expires_at") and rec["expires_at"] <= int(time.time()):
        _prune_expired_admins()
        return False
    return True


def _admin_limit(uid: int):
    """Account limit for an admin; None = unlimited (owner or ALL)."""
    if _is_owner_id(uid):
        return None
    rec = _admin_record(uid)
    return None if rec is None else rec.get("limit")


def _admin_remaining_seconds(uid: int):
    """Seconds left for an admin; None = permanent / owner."""
    if _is_owner_id(uid):
        return None
    rec = _admin_record(uid)
    if not rec or not rec.get("expires_at"):
        return None
    return rec["expires_at"] - int(time.time())


def _can_grant(uid: int) -> bool:
    """Only owners and owner-granted (direct) admins may grant. One delegation level only."""
    if _is_owner_id(uid):
        return True
    rec = _admin_record(uid)
    if not rec:
        return False
    return _is_owner_id(rec.get("granted_by"))


def _parse_duration(s: str):
    """'1D'→86400, '12H'→43200, '30M'→1800, '60S'→60, 'PERM'/'0'→None. Bad → -1."""
    t = (s or "").strip().upper()
    if t in ("PERM", "0", ""):
        return None
    m = re.fullmatch(r"(\d+)([SMHD])", t)
    if not m:
        return -1
    return int(m.group(1)) * {"S": 1, "M": 60, "H": 3600, "D": 86400}[m.group(2)]


def _parse_limit(s: str):
    """'ALL' → None (unlimited); digits → int; bad → -1."""
    t = (s or "").strip().upper()
    if t == "ALL":
        return None
    if t.isdigit():
        return int(t)
    return -1


def _fmt_remaining(seconds):
    """Short remaining time: PERM / '2d 3h' / '45m' / '30s'."""
    if seconds is None:
        return "PERM"
    s = max(0, int(seconds))
    if s >= 86400:
        d, r = divmod(s, 86400)
        h = r // 3600
        return f"{d}d {h}h" if h else f"{d}d"
    if s >= 3600:
        h, r = divmod(s, 3600)
        m = r // 60
        return f"{h}h {m}m" if m else f"{h}h"
    if s >= 60:
        m, sec = divmod(s, 60)
        return f"{m}m {sec}s" if sec else f"{m}m"
    return f"{s}s"


def _can_grant_to(granter_id: int, limit, duration_seconds):
    """Check a grant against the granter's own caps. Returns (ok, reason)."""
    if _is_owner_id(granter_id):
        return True, ""
    rec = _admin_record(granter_id)
    if not rec:
        return False, "not admin"
    own_limit = rec.get("limit")
    if limit is not None and own_limit is not None and limit > own_limit:
        return False, "limit"
    if duration_seconds is not None:
        rem = _admin_remaining_seconds(granter_id)
        if rem is not None and duration_seconds > rem:
            return False, "time"
    return True, ""


admins = load_admins()
_prune_expired_admins()


def is_admin(update: Update) -> bool:
    u = update.effective_user
    return bool(u and is_admin_user(u.id))


# ─── TELETHON CLIENT MANAGEMENT (LOW-RAM OPTIMIZED) ────────────────────────────
def _new_client(session_str: str = "", device: dict = None, proxy_str: str = None) -> TelegramClient:
    """Create a lightweight Telethon client with low entity cache & unique device profile."""
    dev = device or _random_device()
    proxy = parse_proxy_string(proxy_str) if proxy_str else None
    kwargs = {
        "device_model": dev.get("device_model", "Samsung Galaxy S23"),
        "system_version": dev.get("system_version", "Android 14"),
        "app_version": dev.get("app_version", "11.2.0"),
        "lang_code": dev.get("lang_code", "en"),
        "system_lang_code": dev.get("system_lang_code", "en-US"),
        "auto_reconnect": True,
        "connection_retries": 3,
        "retry_delay": 2,
        "request_retries": 2,
        "flood_sleep_threshold": 30,
    }
    if _TELETHON_SUPPORTS_ENTITY_LIMIT:
        kwargs["entity_cache_limit"] = ENTITY_CACHE_LIMIT
    if proxy is not None:
        kwargs["proxy"] = proxy
    return TelegramClient(StringSession(session_str), API_ID, API_HASH, **kwargs)


async def _cleanup_pending(ctx: ContextTypes.DEFAULT_TYPE, phone: str = None):
    target = phone or ctx.user_data.get("phone")
    if target:
        client = pending_clients.pop(target, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                logging.debug("Pending client disconnect failed", exc_info=True)
    for key in ("phone", "code_hash", "otp_attempts", "2fa_attempts", "pending_device"):
        ctx.user_data.pop(key, None)


async def _drop_client(phone: str):
    client = active_clients.pop(phone, None)
    if client is not None:
        try:
            await client.disconnect()
        except Exception:
            pass


async def get_client(phone: str, info: dict) -> TelegramClient:
    """Return a connected, authorized Telethon client for a phone."""
    session_str = info["session"]
    proxy_str = info.get("proxy")
    device = _resolve_device(phone, info)

    c = active_clients.get(phone)
    if c is not None:
        try:
            if not c.is_connected():
                await c.connect()
            if await c.is_user_authorized():
                return c
        except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
            pass
        except Exception:
            pass
        await _drop_client(phone)
        call_engines.pop(phone, None)

    c = _new_client(session_str, device=device, proxy_str=proxy_str)
    try:
        await c.connect()
    except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
        try:
            await c.disconnect()
        except Exception:
            pass
        raise RuntimeError(
            f"{phone}: Session expired / banned — add this account again with OTP."
        )
    except Exception:
        try:
            await c.disconnect()
        except Exception:
            pass
        raise

    try:
        if not await c.is_user_authorized():
            try:
                await c.disconnect()
            except Exception:
                pass
            raise RuntimeError(
                f"{phone}: Session expired / logged out — add this account again with OTP."
            )
    except RuntimeError:
        raise
    except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
        try:
            await c.disconnect()
        except Exception:
            pass
        raise RuntimeError(
            f"{phone}: Session expired / logged out — add this account again with OTP."
        )

    active_clients[phone] = c
    return c


# ─── /start & MAIN MENU ────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("✙ Owner/admin only.")
        return ConversationHandler.END
    await _cleanup_pending(ctx)
    ctx.user_data.pop("proxy_target", None)
    chat_id = update.effective_chat.id
    n = len(load_accounts())
    await update.message.reply_text(
        f"✦ <b>𝐋𝐈𝐕𝐄 𝐉𝐎𝐈𝐍𝐄𝐑 𝐁𝐎𝐓 (𝐋𝐈𝐓𝐄)</b>\n"
        f"▰▰▰▰▰▰▰\n"
        f"▸ 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬: <b>{n}</b>\n"
        f"▸ 𝐂𝐡𝐨𝐨𝐬𝐞 𝐚𝐧 𝐨𝐩𝐭𝐢𝐨𝐧\n"
        f"&lt;/&gt; <b>Developed by @COBRA_VC_LIVE</b>",
        parse_mode="HTML",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


async def menu_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("✙ Owner/admin only.")
        return ConversationHandler.END
    t = update.message.text or ""
    if "✦" in t:
        return await add_start(update, ctx)
    elif "◉" in t:
        return await show_list(update, ctx)
    elif "⬩➤" in t or "𝐈𝐦𝐩𝐨𝐫𝐭" in t:
        return await import_start(update, ctx)
    elif "➤" in t or "𝐄𝐱𝐩𝐨𝐫𝐭" in t:
        return await export_accounts(update, ctx)
    elif "⌖" in t or "𝐂𝐡𝐞𝐜𝐤 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬" in t:
        return await check_accounts_handler(update, ctx)
    elif "▸" in t or "𝐋𝐢𝐯𝐞 𝐒𝐭𝐚𝐭𝐮𝐬" in t:
        return await live_status_handler(update, ctx)
    elif "⟭" in t:
        return await live_start(update, ctx)
    elif "✙ 𝐋𝐞𝐚𝐯𝐞 𝐋𝐢𝐯𝐞" in t:
        return await live_leave_reply(update, ctx)
    await update.message.reply_text(
        "Use buttons ▸",
        reply_markup=_kb_for_chat(update.effective_chat.id)
    )
    return MAIN_MENU


# ─── ADD ACCOUNT (BULLETPROOF SAVE + AUTO-DELETE 2FA + QUICK BACKUP) ──────────
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await _cleanup_pending(ctx)
    n = len(load_accounts())
    await update.message.reply_text(
        f"✦  <b>𝐀𝐃𝐃 𝐀𝐂𝐂𝐎𝐔𝐍𝐓</b>\n"
        f"▰▰▰▰▰▰▰\n"
        f"▸ 𝐒𝐚𝐯𝐞𝐝: {n}\n"
        f"▸ 𝐒𝐞𝐧𝐝 𝐧𝐮𝐦𝐛𝐞𝐫 › +8801XXXXXXXXX\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_PHONE


async def got_phone(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    chat_id = update.effective_chat.id

    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)

    phone = re.sub(r"[\s\-()]+", "", raw)
    if phone.isdigit():
        phone = "+" + phone

    if not re.fullmatch(r"\+\d{7,15}", phone):
        await update.message.reply_text(
            "⌖ 𝐈𝐧𝐯𝐚𝐥𝐢𝐝 𝐧𝐮𝐦𝐛𝐞𝐫.\n"
            "Example: <code>+8801712345678</code>\n\n"
            "Send again or /cancel.",
            parse_mode="HTML"
        )
        return WAIT_PHONE

    if phone in load_accounts():
        await update.message.reply_text(
            "⌖ Number already saved!",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    await _cleanup_pending(ctx, phone)
    device = _random_device()
    ctx.user_data["phone"] = phone
    ctx.user_data["otp_attempts"] = 0
    ctx.user_data["2fa_attempts"] = 0
    ctx.user_data["pending_device"] = device

    status_msg = await update.message.reply_text("〇 𝐒𝐞𝐧𝐝𝐢𝐧𝐠 𝐎𝐓𝐏...")
    c = _new_client("", device=device)
    pending_clients[phone] = c

    try:
        await c.connect()
        r = await c.send_code_request(phone)
        ctx.user_data["code_hash"] = r.phone_code_hash
        await status_msg.edit_text(
            "➤  <b>𝐎𝐓𝐏 𝐒𝐄𝐍𝐓!</b>\n"
            "▰▰▰▰▰▰▰\n"
            "Code sent to your Telegram app.\n\n"
            "✦ <b>Tip:</b> Send like <code>1 2 3 4 5</code>\n\n"
            "Enter code ▸ (or /cancel)",
            parse_mode="HTML"
        )
        return WAIT_CODE
    except PhoneNumberInvalidError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("✙ Invalid number. Check country code.")
        return WAIT_PHONE
    except PhoneNumberBannedError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("✙ Number banned by Telegram.")
        await update.message.reply_text("Main menu ▸", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except PhoneNumberFloodError:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text("〇 Too many OTP tries. Try later.")
        await update.message.reply_text("Main menu ▸", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text(f"〇 Wait {e.seconds}s, try again.")
        await update.message.reply_text("Main menu ▸", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] send_code_request failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await status_msg.edit_text(f"✙ OTP error: {e}")
        await update.message.reply_text("Main menu ▸", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU


async def got_code(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id = update.effective_chat.id
    phone   = ctx.user_data.get("phone")
    client  = pending_clients.get(phone) if phone else None
    if not client or not ctx.user_data.get("code_hash"):
        await _cleanup_pending(ctx)
        await update.message.reply_text(
            "✙ Session expired. Add again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    code = re.sub(r"\D", "", raw)
    if not (4 <= len(code) <= 8):
        await update.message.reply_text(
            "⌖ Send OTP code (e.g. <code>1 2 3 4 5</code>), or /cancel.",
            parse_mode="HTML"
        )
        return WAIT_CODE

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(
            phone=phone,
            code=code,
            phone_code_hash=ctx.user_data["code_hash"]
        )
    except SessionPasswordNeededError:
        ctx.user_data["2fa_attempts"] = 0
        await update.message.reply_text(
            "⛭  <b>𝐓𝐖𝐎-𝐅𝐀𝐂𝐓𝐎𝐑 𝐀𝐔𝐓𝐇</b>\n"
            "▰▰▰▰▰▰▰\n"
            "2FA enabled. Password auto-deletes.\n\n"
            "Enter password ▸ (or /cancel)",
            parse_mode="HTML"
        )
        return WAIT_2FA
    except PhoneCodeInvalidError:
        attempts = ctx.user_data.get("otp_attempts", 0) + 1
        ctx.user_data["otp_attempts"] = attempts
        left = MAX_OTP_ATTEMPTS - attempts
        if left > 0:
            await update.message.reply_text(
                f"✙ Wrong OTP. Try again ({left} left), or /cancel."
            )
            return WAIT_CODE
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            "✙ Too many wrong OTPs. Cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except PhoneCodeExpiredError:
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            "✙ OTP expired. Tap ✦ 𝐀𝐝𝐝 𝐀𝐜𝐜𝐨𝐮𝐧𝐭 for a new code.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            f"〇 Flood wait: {e.seconds}s.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] sign_in failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await update.message.reply_text(
            f"✙ Login error: {e}",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    # Keep _save_account outside sign_in's try/except so a UI/disk hiccup
    # never falsely reports a login error after Telegram already authorized.
    return await _save_account(update, ctx, client, phone)


async def got_2fa(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END

    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        await _cleanup_pending(ctx)
        return await menu_handler(update, ctx)

    chat_id  = update.effective_chat.id
    phone    = ctx.user_data.get("phone")
    client   = pending_clients.get(phone) if phone else None
    password = raw

    try:
        await update.message.delete()
    except Exception:
        pass

    if not client:
        await _cleanup_pending(ctx)
        await ctx.bot.send_message(
            chat_id,
            "✙ Session expired. Add again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    if not password:
        await ctx.bot.send_message(chat_id, "⌖ Enter 2FA password, or /cancel.")
        return WAIT_2FA

    try:
        if not client.is_connected():
            await client.connect()
        await client.sign_in(password=password)
    except PasswordHashInvalidError:
        attempts = ctx.user_data.get("2fa_attempts", 0) + 1
        ctx.user_data["2fa_attempts"] = attempts
        left = MAX_2FA_ATTEMPTS - attempts
        if left > 0:
            await ctx.bot.send_message(
                chat_id,
                f"✙ Wrong 2FA password. ({left} left), or /cancel."
            )
            return WAIT_2FA
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            "✙ Too many wrong passwords. Cancelled.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except FloodWaitError as e:
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"〇 Flood wait: {e.seconds}s.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    except Exception as e:
        logging.exception(f"[LOGIN] 2FA sign_in failed for {phone}")
        await _cleanup_pending(ctx, phone)
        await ctx.bot.send_message(
            chat_id,
            f"✙ 2FA login failed: {e}",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    return await _save_account(update, ctx, client, phone)


async def _save_account(update: Update, ctx: ContextTypes.DEFAULT_TYPE, client: TelegramClient, phone: str):
    chat_id = update.effective_chat.id
    device = ctx.user_data.get("pending_device") or _deterministic_device(phone)

    name = phone
    try:
        me = await client.get_me()
        if me is not None:
            name = f"{me.first_name or ''} {me.last_name or ''}".strip() or phone
    except Exception as e:
        logging.warning(f"[LOGIN] get_me failed for {phone}, using phone as name: {e}")

    session_str = client.session.save() or ""
    pending_clients.pop(phone, None)
    try:
        await client.disconnect()
    except Exception:
        pass
    for key in ("phone", "code_hash", "otp_attempts", "2fa_attempts", "pending_device"):
        ctx.user_data.pop(key, None)

    if len(session_str) < 20:
        await ctx.bot.send_message(
            chat_id,
            "✙ Login OK, session empty. Try again.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    accs = load_accounts()
    uid = update.effective_user.id if update.effective_user else None
    if phone not in accs and uid is not None and not _is_owner_id(uid):
        lim = _admin_limit(uid)
        if lim is not None:
            mine = sum(1 for v in accs.values() if isinstance(v, dict) and v.get("added_by") == uid)
            if mine >= lim:
                await ctx.bot.send_message(
                    chat_id,
                    "✙ Account limit reached.",
                    reply_markup=_kb_for_chat(chat_id)
                )
                return MAIN_MENU
    accs[phone] = {
        "name": name,
        "session": session_str,
        "device": device,
        "added_by": uid,
    }
    saved_to_disk = save_accounts(accs)
    total_now = len(load_accounts())

    disk_note = (
        ""
        if saved_to_disk
        else "\n⌖ <b>Note:</b> Disk write failed — kept in RAM. Tap Backup Now!"
    )
    await ctx.bot.send_message(
        chat_id,
        f"❀  <b>𝐀𝐂𝐂𝐎𝐔𝐍𝐓 𝐒𝐀𝐕𝐄𝐃!</b>\n"
        f"▰▰▰▰▰▰▰\n"
        f"  〇  𝐍𝐚𝐦𝐞   »  {_h(name)}\n"
        f"  ▸  𝐏𝐡𝐨𝐧𝐞  »  <code>{_h(phone)}</code>\n"
        f"  ▸  𝐃𝐞𝐯𝐢𝐜𝐞 »  {_h(device['device_model'])}\n"
        f"  ▸  𝐓𝐨𝐭𝐚𝐥  »  {total_now}\n"
        f"▰▰▰▰▰▰▰{disk_note}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [Btn("➤ 𝐃𝐨𝐰𝐧𝐥𝐨𝐚𝐝 𝐁𝐚𝐜𝐤𝐮𝐩", callback_data="quick_export", style="primary")]
        ])
    )
    await ctx.bot.send_message(
        chat_id,
        "Ready ▸",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


# ─── PAGINATED ACCOUNT LIST & PER-ACCOUNT PROXY MANAGER ───────────────────────
def _build_accounts_page(accs: dict, page: int):
    items = list(accs.items())
    total = len(items)
    total_pages = max(1, (total + ACCOUNTS_PER_PAGE - 1) // ACCOUNTS_PER_PAGE)
    page = max(1, min(page, total_pages))

    start = (page - 1) * ACCOUNTS_PER_PAGE
    slice_items = items[start:start + ACCOUNTS_PER_PAGE]

    lines = [
        f"◉  𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒  (𝐏𝐚𝐠𝐞 {page}/{total_pages})\n"
        f"▰▰▰▰▰▰▰\n"
    ]
    buttons = []
    for idx, (ph, info) in enumerate(slice_items, start=start + 1):
        dev_name = _resolve_device(ph, info)["device_model"]
        proxy_badge = "𖤓" if info.get("proxy") else "✦"
        live_badge = " ◉" if ph in live_state else ""
        lines.append(
            f"  #{idx}  〇 {info['name']}{live_badge}\n"
            f"       ▸ {ph}\n"
            f"       ▸ {dev_name}  |  {proxy_badge} {_mask_proxy(info.get('proxy'))}\n"
        )
        short_ph = ph if len(ph) <= 15 else ph[:12] + "…"
        buttons.append([
            Btn(f"𖤓 𝐏𝐫𝐨𝐱𝐲 {short_ph}", callback_data=f"proxy_menu:{ph}", style="primary"),
            Btn("✙ 𝐑𝐞𝐦𝐨𝐯𝐞", callback_data=f"remove:{ph}", style="danger"),
        ])

    lines.append(f"▰▰▰▰▰▰▰\n▸ 𝐓𝐨𝐭𝐚𝐥 » {total}")

    if total_pages > 1:
        nav = []
        if page > 1:
            nav.append(Btn("⟬ 𝐏𝐫𝐞𝐯", callback_data=f"acc_page:{page - 1}", style="primary"))
        nav.append(Btn(f"❀ {page}/{total_pages}", callback_data="noop"))
        if page < total_pages:
            nav.append(Btn("𝐍𝐞𝐱𝐭 ⟭", callback_data=f"acc_page:{page + 1}", style="primary"))
        buttons.append(nav)

    buttons.append([Btn("✙ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐀𝐥𝐥", callback_data="remove_all", style="danger")])
    _ai_on = load_ai_chat().get("enabled", False)
    buttons.append([
        Btn(f"✦ {_b('AI Chat')}: {_b('ON') if _ai_on else _b('OFF')}", callback_data="aichat", style="primary"),
        Btn(f"✦ {_b('Custom Name')}", callback_data="customname", style="primary"),
    ])
    buttons.append([
        Btn(f"✦ {_b('Auto Bio')}", callback_data="autobio", style="primary"),
        Btn(f"✦ {_b('Auto DP')}", callback_data="autodp", style="primary"),
    ])
    buttons.append([
        Btn(f"✦ {_b('DM Alert')}", callback_data="dmalert", style="primary"),
        Btn(f"✦ {_b('User Scan')}", callback_data="userscan", style="primary"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def show_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    accs = load_accounts()
    chat_id = update.effective_chat.id
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU
    text, markup = _build_accounts_page(accs, 1)
    await update.message.reply_text(text, reply_markup=markup)
    return MAIN_MENU


async def accounts_page_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    try:
        page = int(q.data.split(":", 1)[1])
    except ValueError:
        page = 1
    accs = load_accounts()
    if not accs:
        await q.edit_message_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    text, markup = _build_accounts_page(accs, page)
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def proxy_menu_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⌖ Account not found.")
        return MAIN_MENU
    current = _mask_proxy(info.get("proxy"))
    buttons = [
        [Btn("࿐ 𝐒𝐞𝐭 𝐏𝐫𝐨𝐱𝐲", callback_data=f"proxy_set:{phone}", style="primary")],
    ]
    if info.get("proxy"):
        buttons.append([Btn("✙ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐏𝐫𝐨𝐱𝐲", callback_data=f"proxy_clear:{phone}", style="danger")])
    buttons.append([Btn("⟬ 𝐁𝐚𝐜𝐤", callback_data="acc_page:1")])
    await q.edit_message_text(
        f"𖤓  𝐏𝐑𝐎𝐗𝐘 𝐒𝐄𝐓𝐓𝐈𝐍𝐆𝐒\n"
        f"▰▰▰▰▰▰▰\n"
        f"  〇  {info.get('name', phone)}\n"
        f"  ▸  {phone}\n"
        f"  ➤  𝐂𝐮𝐫𝐫𝐞𝐧𝐭 » {current}\n"
        f"▰▰▰▰▰▰▰\n"
        f"Supported: SOCKS5 / SOCKS4 / HTTP",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return MAIN_MENU


async def proxy_set_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    if phone not in load_accounts():
        await q.edit_message_text("⌖ Account not found.")
        return MAIN_MENU
    ctx.user_data["proxy_target"] = phone
    await q.edit_message_text(
        f"𖤓  𝐒𝐄𝐓 𝐏𝐑𝐎𝐗𝐘 𝐅𝐎𝐑 {phone}\n"
        f"▰▰▰▰▰▰▰\n"
        f"Send proxy:\n\n"
        f"• socks5://user:pass@ip:port\n"
        f"• socks5://ip:port\n"
        f"• http://user:pass@ip:port\n"
        f"• ip:port:user:pass\n\n"
        f"Send `none` to clear, or /cancel."
    )
    return WAIT_PROXY


async def got_proxy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        ctx.user_data.pop("proxy_target", None)
        return await menu_handler(update, ctx)

    phone = ctx.user_data.get("proxy_target")
    accs = load_accounts()
    if not phone or phone not in accs:
        ctx.user_data.pop("proxy_target", None)
        await update.message.reply_text("⌖ Account not found.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    try:
        await update.message.delete()
    except Exception:
        pass

    if raw.lower() in ("none", "clear", "remove", "off"):
        accs[phone].pop("proxy", None)
        save_accounts(accs)
        _drop_engine(phone)
        await _drop_client(phone)
        ctx.user_data.pop("proxy_target", None)
        await ctx.bot.send_message(
            chat_id,
            f"❀ Proxy removed — {phone}.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU

    try:
        parse_proxy_string(raw)
    except ValueError as e:
        await ctx.bot.send_message(
            chat_id,
            f"✙ {e}\nSend a valid proxy or /cancel."
        )
        return WAIT_PROXY

    accs[phone]["proxy"] = raw
    save_accounts(accs)
    _drop_engine(phone)
    await _drop_client(phone)
    ctx.user_data.pop("proxy_target", None)
    await ctx.bot.send_message(
        chat_id,
        f"❀  𝐏𝐑𝐎𝐗𝐘 𝐒𝐀𝐕𝐄𝐃!\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ▸  {phone}\n"
        f"  𖤓  {_mask_proxy(raw)}\n"
        f"▰▰▰▰▰▰▰\n"
        f"Proxy applies on next connect.",
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


async def proxy_clear_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    if phone not in accs:
        await q.edit_message_text("⌖ Account not found.")
        return MAIN_MENU
    accs[phone].pop("proxy", None)
    save_accounts(accs)
    _drop_engine(phone)
    await _drop_client(phone)
    await q.edit_message_text(
        f"❀ Proxy removed — {phone}.",
        reply_markup=InlineKeyboardMarkup([
            [Btn("⟬ 𝐁𝐚𝐜𝐤", callback_data="acc_page:1")]
        ])
    )
    return MAIN_MENU


# ─── HEALTH CHECKER (LOW-RAM: DISCONNECTS IDLE ACCOUNTS AFTER CHECK) ──────────
async def check_accounts_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐭𝐨 𝐜𝐡𝐞𝐜𝐤.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    total = len(accs)
    msg = await update.message.reply_text(
        f"⌖  𝐂𝐇𝐄𝐂𝐊𝐈𝐍𝐆 𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒...\n"
        f"[{_progress_bar(0, total)}] 0/{total}"
    )

    sem = asyncio.Semaphore(CHECK_CONCURRENCY)
    lock = asyncio.Lock()
    done = 0
    active_list = []
    dead_list = []
    net_err_list = []
    updated_names = False
    last_edit = 0.0

    async def _check_one(phone: str, info: dict):
        nonlocal done, updated_names, last_edit
        async with sem:
            was_in_live = phone in live_state
            try:
                client = await get_client(phone, info)
                me = await client.get_me()
                new_name = (
                    f"{me.first_name or ''} {me.last_name or ''}".strip() or phone
                    if me is not None else phone
                )
                async with lock:
                    if info.get("name") != new_name:
                        accs[phone]["name"] = new_name
                        updated_names = True
                    active_list.append(phone)
            except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError):
                async with lock:
                    dead_list.append((phone, "Expired / Banned"))
            except RuntimeError as e:
                async with lock:
                    dead_list.append((phone, str(e).split(": ", 1)[-1]))
            except Exception as e:
                async with lock:
                    net_err_list.append((phone, f"{type(e).__name__}: {e}"))
            finally:
                if not was_in_live and phone not in live_state:
                    await _drop_client(phone)
                async with lock:
                    done += 1
                    now = time.monotonic()
                    if done == total or (now - last_edit) >= 1.8:
                        last_edit = now
                        try:
                            await msg.edit_text(
                                f"⌖  𝐂𝐇𝐄𝐂𝐊𝐈𝐍𝐆 𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒...\n"
                                f"[{_progress_bar(done, total)}] {done}/{total}\n"
                                f"❀ {len(active_list)}  |  ✙ {len(dead_list)}  |  ⌖ {len(net_err_list)}"
                            )
                        except Exception:
                            pass

    await asyncio.gather(*(_check_one(ph, inf) for ph, inf in list(accs.items())))
    gc.collect()

    if updated_names:
        save_accounts(accs)

    dead_phones = [ph for ph, _ in dead_list]
    if dead_phones:
        last_dead_phones[chat_id] = dead_phones
    else:
        last_dead_phones.pop(chat_id, None)

    lines = [
        "⌖  𝐀𝐂𝐂𝐎𝐔𝐍𝐓 𝐇𝐄𝐀𝐋𝐓𝐇 𝐑𝐄𝐏𝐎𝐑𝐓",
        "▰▰▰▰▰▰▰",
        f"  ❀  𝐀𝐜𝐭𝐢𝐯𝐞  »  {len(active_list)}",
        f"  ✙  𝐃𝐞𝐚𝐝   »  {len(dead_list)}",
        f"  ⌖  𝐍𝐞𝐭    »  {len(net_err_list)}",
        f"  ▸  𝐓𝐨𝐭𝐚𝐥  »  {total}",
        "▰▰▰▰▰▰▰",
    ]
    if dead_list:
        lines.append("\n✙ 𝐃𝐞𝐚𝐝 𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬:")
        for ph, reason in dead_list[:10]:
            lines.append(f"• {ph} — {reason}")
        if len(dead_list) > 10:
            lines.append(f"  ...and {len(dead_list) - 10} more")
    if net_err_list:
        lines.append("\n⌖ 𝐍𝐞𝐭 / 𝐏𝐫𝐨𝐱𝐲 𝐈𝐬𝐬𝐮𝐞𝐬:")
        for ph, reason in net_err_list[:5]:
            lines.append(f"• {ph} — {reason[:60]}")

    markup = None
    if dead_phones:
        markup = InlineKeyboardMarkup([
            [Btn(f"✙ 𝐑𝐞𝐦𝐨𝐯𝐞 𝐃𝐞𝐚𝐝 ({len(dead_phones)})", callback_data="remove_dead", style="danger")]
        ])

    await msg.edit_text("\n".join(lines), reply_markup=markup)
    return MAIN_MENU


async def remove_dead_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer()
    chat_id = q.message.chat_id
    dead_phones = last_dead_phones.pop(chat_id, [])
    if not dead_phones:
        await q.edit_message_text("⌖ No dead queued. Run ⌖ 𝐂𝐡𝐞𝐜𝐤 first.")
        return

    accs = load_accounts()
    removed = 0
    for ph in dead_phones:
        if ph in accs:
            accs.pop(ph, None)
            await _teardown_account(ph)
            for cid, sess in list(live_sessions.items()):
                if ph in sess.get("phones", []):
                    sess["phones"] = [x for x in sess["phones"] if x != ph]
                    sess.get("calls", {}).pop(ph, None)
                    if not sess["phones"]:
                        live_sessions.pop(cid, None)
            removed += 1
    save_accounts(accs)
    gc.collect()
    await q.edit_message_text(
        f"✙  𝐃𝐄𝐀𝐃 𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒 𝐂𝐋𝐄𝐀𝐍𝐄𝐃\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ✙  𝐑𝐞𝐦𝐨𝐯𝐞𝐝 » {removed}\n"
        f"  ▸  𝐑𝐞𝐦𝐚𝐢𝐧𝐢𝐧𝐠 » {len(accs)}\n"
        f"▰▰▰▰▰▰▰"
    )


# ─── EXPORT / IMPORT / QUICK BACKUP ───────────────────────────────────────────
async def _send_export_file(chat_id: int, ctx: ContextTypes.DEFAULT_TYPE):
    accs = load_accounts()
    if not accs:
        await ctx.bot.send_message(
            chat_id,
            "➤ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐭𝐨 𝐞𝐱𝐩𝐨𝐫𝐭.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return
    data = json.dumps(accs, indent=2, ensure_ascii=False).encode("utf-8")
    filename = (
        f"live-joiner-accounts-{len(accs)}-"
        f"{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    )
    await ctx.bot.send_document(
        chat_id=chat_id,
        document=io.BytesIO(data),
        filename=filename,
        caption=(
            f"➤ 𝐄𝐱𝐩𝐨𝐫𝐭𝐞𝐝 {len(accs)} accounts.\n"
            "⌖ Keep private — restore via ⬩➤ 𝐈𝐦𝐩𝐨𝐫𝐭."
        ),
    )


async def export_accounts(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    await _send_export_file(update.effective_chat.id, ctx)
    return MAIN_MENU


async def quick_export_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer("➤ 𝐒𝐞𝐧𝐝𝐢𝐧𝐠 𝐛𝐚𝐜𝐤𝐮𝐩...")
    await _send_export_file(q.message.chat_id, ctx)


async def cmd_backup(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    await _send_export_file(update.effective_chat.id, ctx)


async def import_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    n = len(load_accounts())
    await update.message.reply_text(
        "⬩➤  𝐈𝐌𝐏𝐎𝐑𝐓 𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒\n"
        "▰▰▰▰▰▰▰\n"
        f"  𝐒𝐚𝐯𝐞𝐝: {n}\n\n"
        "Send the .json file ▸\n"
        "Send /cancel to go back."
    )
    return WAIT_IMPORT


async def got_import_file(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    doc = update.message.document if update.message else None
    if not doc:
        raw = (update.message.text or "").strip() if update.message else ""
        if re.match(_MENU_BUTTON_REGEX, raw):
            return await menu_handler(update, ctx)
        await update.message.reply_text(
            "⌖ Upload the .json file, or /cancel."
        )
        return WAIT_IMPORT
    try:
        if doc.file_size and doc.file_size > 2 * 1024 * 1024:
            raise ValueError("File is larger than the 2 MB import limit")
        if not (doc.file_name or "").lower().endswith(".json"):
            raise ValueError("Please upload a .json file")
        tg_file = await doc.get_file()
        buf = io.BytesIO()
        await tg_file.download_to_memory(buf)
        data = json.loads(buf.getvalue().decode("utf-8"))
        entries, invalid = parse_import_data(data)
    except Exception as e:
        await update.message.reply_text(
            f"✙ Could not read file: {e}\n"
            "Upload the exported file.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    if not entries:
        await update.message.reply_text(
            "⌖ No valid accounts in file.",
            reply_markup=_kb_for_chat(chat_id)
        )
        return MAIN_MENU
    accs = load_accounts()
    added = 0
    skipped = 0
    cap_skipped = 0
    uid = update.effective_user.id if update.effective_user else None
    lim = None if (uid is None or _is_owner_id(uid)) else _admin_limit(uid)
    mine = 0
    if lim is not None:
        mine = sum(1 for v in accs.values() if isinstance(v, dict) and v.get("added_by") == uid)
    for phone, info in entries.items():
        if phone in accs:
            skipped += 1
            continue
        if lim is not None and mine + added >= lim:
            cap_skipped += 1
            continue
        info["added_by"] = uid
        accs[phone] = info
        added += 1
    if added:
        save_accounts(accs)
    import_done = (
        "❀  𝐈𝐌𝐏𝐎𝐑𝐓 𝐃𝐎𝐍𝐄\n"
        "▰▰▰▰▰▰▰\n"
        f"  ❀  𝐀𝐝𝐝𝐞𝐝 » {added}\n"
        f"  ⟭  𝐒𝐚𝐯𝐞𝐝 » {skipped}\n"
        f"  ✙  𝐈𝐧𝐯𝐚𝐥𝐢𝐝 » {invalid}\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ▸  𝐓𝐨𝐭𝐚𝐥 » {len(accs)}\n"
    )
    if cap_skipped:
        import_done += f"✙ Limit reached — {cap_skipped} not added.\n"
    import_done += "\nReady to join live."
    await update.message.reply_text(
        import_done,
        reply_markup=_kb_for_chat(chat_id)
    )
    return MAIN_MENU


# ─── LISTENER-ONLY LIVE JOINING (ONE-CLICK JOIN ALL + ULTRA-LOW LOAD) ─────────
async def live_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if not load_accounts():
        await update.message.reply_text("✙ Add an account first.", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    if chat_id in live_sessions:
        sess = live_sessions[chat_id]
        elapsed = _format_duration(time.monotonic() - sess.get("started_at", time.monotonic()))
        in_live = len(sess.get("phones", []))
        remaining = max(0, len(load_accounts()) - in_live)
        await update.message.reply_text(
            f"⌖  𝐋𝐈𝐕𝐄 𝐒𝐄𝐒𝐒𝐈𝐎𝐍 𝐀𝐋𝐑𝐄𝐀𝐃𝐘 𝐀𝐂𝐓𝐈𝐕𝐄!\n"
            f"▰▰▰▰▰▰▰\n"
            f"  ➤  𝐋𝐢𝐧𝐤 » {sess.get('link', 'N/A')}\n"
            f"  〇  𝐀𝐜𝐜𝐨𝐮𝐧𝐭𝐬 » {in_live}\n"
            f"  ▸  𝐋𝐞𝐟𝐭 » {remaining}\n"
            f"  〇  𝐔𝐩𝐭𝐢𝐦𝐞 » {elapsed}\n"
            f"▰▰▰▰▰▰▰\n"
            f"Leave current to join new?",
            reply_markup=InlineKeyboardMarkup([
                [Btn("➤ 𝐀𝐝𝐝 𝐌𝐨𝐫𝐞", callback_data="live_add_more", style="success")],
                [Btn("⟡ 𝐋𝐞𝐚𝐯𝐞 𝐎𝐥𝐝 & 𝐉𝐨𝐢𝐧 𝐍𝐞𝐰", callback_data="live_replace", style="danger")],
                [Btn("▸ 𝐕𝐢𝐞𝐰 𝐒𝐭𝐚𝐭𝐮𝐬", callback_data="status_refresh", style="primary"),
                 Btn("✙ 𝐂𝐚𝐧𝐜𝐞𝐥", callback_data="cancel_remove")],
            ])
        )
        return MAIN_MENU

    return await _prompt_live_link(update.message)


async def _prompt_live_link(message):
    await message.reply_text(
        "✦  𝐉𝐎𝐈𝐍 𝐋𝐈𝐕𝐄\n"
        "▰▰▰▰▰▰▰\n"
        "Send live link or username:\n\n"
        "  @channelname\n"
        "  t.me/channelname\n"
        "  t.me/+xxxxxxxx\n"
        "▰▰▰▰▰▰▰\n"
        "Send /cancel to go back."
    )
    return WAIT_LINK


async def live_replace_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    chat_id = q.message.chat_id
    await q.edit_message_text("〇 Leaving previous live...")
    left = await _do_leave(chat_id)
    await q.edit_message_text(f"❀ Left previous live ({max(0, left)}).")
    return await _prompt_live_link(q.message)


async def live_add_more_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Top up a running live with more accounts (no leave needed)."""
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    chat_id = q.message.chat_id
    sess = live_sessions.get(chat_id)
    if not sess:
        await q.edit_message_text("⌖ No live session.")
        return MAIN_MENU
    accs = load_accounts()
    in_live = set(sess.get("phones", []))
    remaining = len([ph for ph in accs.keys() if ph not in in_live])
    if remaining == 0:
        await q.edit_message_text("❀ 𝐀𝐥𝐥 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐚𝐥𝐫𝐞𝐚𝐝𝐲 𝐢𝐧 𝐥𝐢𝐯𝐞.")
        return MAIN_MENU
    ctx.user_data["live_link"] = sess.get("link")
    ctx.user_data["add_mode"] = True
    buttons = [[Btn(f"⟭ 𝐉𝐨𝐢𝐧 𝐀𝐥𝐥 ({remaining})", callback_data=f"join_cnt:{remaining}", style="success")]]
    presets = [n for n in (5, 10, 20, 30, 50) if n < remaining]
    if presets:
        row = [Btn(f"〇 {n}", callback_data=f"join_cnt:{n}", style="primary") for n in presets[:4]]
        buttons.append(row)
    buttons.append([Btn("✙ 𝐂𝐚𝐧𝐜𝐞𝐥", callback_data="cancel_join", style="danger")])
    await q.edit_message_text(
        f"〇  𝐀𝐃𝐃 𝐌𝐎𝐑𝐄\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ▸  𝐋𝐞𝐟𝐭 » {remaining}\n\n"
        f"Tap a button or type a number (1 - {remaining}):",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return WAIT_COUNT


async def got_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    link = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, link):
        return await menu_handler(update, ctx)
    if len(link) > 512 or not (link.startswith("@") or "t.me/" in link or "telegram.me/" in link):
        await update.message.reply_text("⌖ Send valid @username or link, or /cancel.")
        return WAIT_LINK
    ctx.user_data["live_link"] = link
    accs = load_accounts()
    total = len(accs)
    if total == 0:
        await update.message.reply_text("✙ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐬𝐚𝐯𝐞𝐝.", reply_markup=main_kb())
        return MAIN_MENU
    if total == 1:
        ctx.user_data["join_count"] = 1
        return await _do_join(update.effective_chat.id, ctx)

    buttons = [[Btn(f"⟭ 𝐉𝐨𝐢𝐧 𝐀𝐥𝐥 ({total})", callback_data=f"join_cnt:{total}", style="success")]]
    presets = [n for n in (5, 10, 20, 30, 50) if n < total]
    if presets:
        row = [Btn(f"〇 {n}", callback_data=f"join_cnt:{n}", style="primary") for n in presets[:4]]
        buttons.append(row)
    buttons.append([Btn("✙ 𝐂𝐚𝐧𝐜𝐞𝐥", callback_data="cancel_join", style="danger")])

    await update.message.reply_text(
        f"〇  𝐒𝐄𝐋𝐄𝐂𝐓 𝐂𝐎𝐔𝐍𝐓\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ➤  𝐓𝐚𝐫𝐠𝐞𝐭 » {link}\n"
        f"  ▸  𝐒𝐚𝐯𝐞𝐝 » {total}\n\n"
        f"Tap a button or type a number (1 - {total}):",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return WAIT_COUNT


async def got_count_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    if not ctx.user_data.get("live_link"):
        await q.edit_message_text("⌖ Link expired. Tap ⟭ 𝐉𝐨𝐢𝐧 again.")
        return MAIN_MENU
    accs = load_accounts()
    if ctx.user_data.get("add_mode"):
        sess = live_sessions.get(q.message.chat_id)
        in_live = set(sess.get("phones", [])) if sess else set()
        total = len([p for p in accs if p not in in_live])
    else:
        total = len(accs)
    try:
        n = int(q.data.split(":", 1)[1])
        n = max(1, min(n, total or 1))
    except ValueError:
        n = total
    ctx.user_data["join_count"] = n
    try:
        await q.edit_message_text(f"❀ Selected {n}. Joining...")
    except Exception:
        pass
    return await _do_join(q.message.chat_id, ctx)


async def cancel_join_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ctx.user_data.pop("live_link", None)
    ctx.user_data.pop("join_count", None)
    ctx.user_data.pop("add_mode", None)
    try:
        await q.edit_message_text("✙ Live join cancelled.")
    except Exception:
        pass
    return MAIN_MENU


async def got_count(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    accs = load_accounts()
    if ctx.user_data.get("add_mode"):
        sess = live_sessions.get(update.effective_chat.id)
        in_live = set(sess.get("phones", [])) if sess else set()
        total = len([p for p in accs if p not in in_live])
    else:
        total = len(accs)
    try:
        n = int(raw)
        if not 1 <= n <= total:
            raise ValueError
    except ValueError:
        await update.message.reply_text(f"⌖ Enter a number (1 - {total}) or /cancel.")
        return WAIT_COUNT
    ctx.user_data["join_count"] = n
    return await _do_join(update.effective_chat.id, ctx)


async def _fetch_active_call(client: TelegramClient, entity):
    try:
        if isinstance(entity, Channel):
            full = await client(GetFullChannelRequest(entity))
        else:
            full = await client(GetFullChatRequest(entity.id))
        return getattr(full.full_chat, "call", None)
    except Exception:
        try:
            full = await client(GetFullChatRequest(entity.id))
            return getattr(full.full_chat, "call", None)
        except Exception:
            return None


async def _do_join(chat_id: int, ctx: ContextTypes.DEFAULT_TYPE):
    link   = ctx.user_data["live_link"]
    count  = ctx.user_data["join_count"]
    accs   = load_accounts()
    add_mode = bool(ctx.user_data.pop("add_mode", None))
    existing = live_sessions.get(chat_id) if add_mode else None
    if existing is not None:
        in_live = set(existing.get("phones", []))
        phones = [ph for ph in accs.keys() if ph not in in_live][:count]
    else:
        phones = list(accs.keys())[:count]

    if chat_id in live_sessions and not add_mode:
        await _do_leave(chat_id)

    msg = await ctx.bot.send_message(
        chat_id,
        f"⟭  𝐉𝐎𝐈𝐍𝐈𝐍𝐆 𝐋𝐈𝐕𝐄...\n"
        f"[{_progress_bar(0, len(phones))}] 0/{len(phones)}\n"
        f"❀ 0  |  ✙ 0"
    )

    sem = asyncio.Semaphore(JOIN_CONCURRENCY)
    lock = asyncio.Lock()
    joined = []
    calls_map = {}
    errors = []
    done = 0
    last_edit = 0.0

    async def _join_one(idx: int, phone: str):
        nonlocal done, last_edit
        info = accs.get(phone)
        if not info:
            return
        async with sem:
            if idx > 0:
                await asyncio.sleep(random.uniform(0.8, 1.6))
            try:
                if phone in live_state:
                    await _teardown_account(phone)

                client = await get_client(phone, info)
                entity = await _resolve_and_join(client, link)
                if entity is None:
                    await _drop_client(phone)
                    async with lock:
                        errors.append(f"{phone}: Could not resolve link/invite")
                    return

                call = await _fetch_active_call(client, entity)
                if call is None:
                    await _drop_client(phone)
                    async with lock:
                        errors.append("No active live/voice chat found — please start the live first")
                    return

                me = await client.get_me()
                engine = await _get_engine(phone, client)
                vchat = get_peer_id(entity)
                await _engine_join_listener(phone, engine, vchat, call, me, client)

                for old_h in live_handlers.pop(phone, []):
                    try:
                        client.remove_event_handler(old_h)
                    except Exception:
                        pass

                handler = _make_remute_handler(client, call, me.id, phone)
                client.add_event_handler(handler, events.Raw(UpdateGroupCallParticipants))
                live_handlers.setdefault(phone, []).append(handler)

                live_state[phone] = {
                    "engine": engine,
                    "chat_id": vchat,
                    "call": call,
                    "client": client,
                    "me": me,
                    "link": link,
                    "owner_chat_id": chat_id,
                    "rejoins": 0,
                    "fails": 0,
                    "status": "ACTIVE",
                }

                async with lock:
                    calls_map[phone] = call
                    joined.append(phone)
                logging.info(f"[{phone}] ❀ Joined live (listener-only, zero-FFmpeg)")
            except NoActiveGroupCall:
                _drop_engine(phone)
                await _drop_client(phone)
                async with lock:
                    errors.append(f"{phone}: No active live call found")
            except MTProtoClientNotConnected:
                _drop_engine(phone)
                await _drop_client(phone)
                async with lock:
                    errors.append(f"{phone}: MTProto disconnected — reset, please retry")
            except Exception as e:
                _drop_engine(phone)
                await _drop_client(phone)
                logging.exception(f"[{phone}] Live join failed")
                async with lock:
                    errors.append(f"{phone}: {type(e).__name__}: {e}")
            finally:
                async with lock:
                    done += 1
                    now = time.monotonic()
                    if done < len(phones) and (now - last_edit) >= 2.0:
                        last_edit = now
                        try:
                            await msg.edit_text(
                                f"⟭  𝐉𝐎𝐈𝐍𝐈𝐍𝐆 𝐋𝐈𝐕𝐄...\n"
                                f"[{_progress_bar(done, len(phones))}] {done}/{len(phones)}\n"
                                f"❀ {len(joined)}  |  ✙ {done - len(joined)}"
                            )
                        except Exception:
                            pass

    await asyncio.gather(*(_join_one(i, ph) for i, ph in enumerate(phones)))

    if not joined:
        gc.collect()
        detail = "\n".join(f"• {x}" for x in dict.fromkeys(errors)) or "• Unknown reason"
        await msg.edit_text("✙ Join failed.\n\n⌖ Reason:\n" + detail)
        await ctx.bot.send_message(chat_id, "Main menu ▸", reply_markup=_kb_for_chat(chat_id))
        return MAIN_MENU

    if add_mode and existing is not None:
        merged = list(dict.fromkeys(list(existing.get("phones", [])) + joined))
        existing["phones"] = merged
        existing.setdefault("calls", {}).update(calls_map)
        _ensure_global_watchdog()
        await msg.edit_text(
            f"❀  𝐀𝐃𝐃𝐄𝐃 𝐓𝐎 𝐋𝐈𝐕𝐄\n"
            f"▰▰▰▰▰▰▰\n"
            f"  ❀  𝐀𝐝𝐝𝐞𝐝 » {len(joined)}\n"
            f"  ▸  𝐈𝐧 𝐋𝐢𝐯𝐞 » {len(merged)}\n"
            f"▰▰▰▰▰▰▰"
        )
        await ctx.bot.send_message(
            chat_id,
            "❀ Accounts in live, silent ▸",
            reply_markup=live_kb()
        )
        if len(phones) > len(joined) and errors:
            uniq = list(dict.fromkeys(errors))[:4]
            await ctx.bot.send_message(
                chat_id,
                "⌖ Failed to join:\n" + "\n".join(f"• {x}" for x in uniq)
            )
        return MAIN_MENU

    live_sessions[chat_id] = {
        "phones": joined,
        "calls": calls_map,
        "link": link,
        "started_at": time.monotonic(),
    }
    _ensure_global_watchdog()

    ram = _process_ram_mb()
    ram_line = f"  ✦  𝐑𝐀𝐌 » {ram} MB\n" if ram else ""
    await msg.edit_text(
        f"◉  𝐋𝐈𝐕𝐄 𝐀𝐂𝐓𝐈𝐕𝐄\n"
        f"▰▰▰▰▰▰▰\n\n"
        f"  ❀  𝐉𝐨𝐢𝐧𝐞𝐝 » {len(joined)}\n"
        f"  ✙  𝐅𝐚𝐢𝐥𝐞𝐝 » {len(phones) - len(joined)}\n"
        f"  ✦  𝐌𝐨𝐝𝐞 » Listener-Only\n"
        f"  ✙  𝐀𝐮𝐝𝐢𝐨 » Muted\n"
        f"{ram_line}\n"
        f"▰▰▰▰▰▰▰\n"
        f"  Auto-rejoin on ✓"
    )
    await ctx.bot.send_message(
        chat_id,
        "❀ Accounts in live, silent ▸",
        reply_markup=live_kb()
    )
    if len(phones) > len(joined) and errors:
        uniq = list(dict.fromkeys(errors))[:4]
        await ctx.bot.send_message(
            chat_id,
            "⌖ Failed to join:\n" + "\n".join(f"• {x}" for x in uniq)
        )
    return MAIN_MENU


async def _resolve_and_join(client: TelegramClient, link: str):
    try:
        if "t.me/+" in link or "telegram.me/+" in link or "joinchat/" in link:
            invite_hash = (
                link.split("/+")[-1] if "/+" in link
                else link.split("joinchat/")[-1]
            ).strip().split("?")[0].strip("/")
            try:
                check = await client(CheckChatInviteRequest(invite_hash))
                if hasattr(check, "chat"):
                    return check.chat
                result = await client(ImportChatInviteRequest(invite_hash))
                return result.chats[0] if result.chats else None
            except Exception:
                result = await client(ImportChatInviteRequest(invite_hash))
                return result.chats[0] if result.chats else None
        else:
            username = (
                link.replace("https://", "").replace("http://", "")
                .replace("telegram.me/", "").replace("t.me/", "")
                .replace("@", "").strip().split("/")[0].split("?")[0]
            )
            entity = await client.get_entity(username)
            try:
                await client(JoinChannelRequest(entity))
            except Exception:
                pass
            return entity
    except Exception as e:
        logging.error(f"[RESOLVE] {link} → {e}")
        return None


def _make_remute_handler(client: TelegramClient, call, me_id: int, phone: str = None):
    async def handler(ev):
        for p in ev.participants:
            uid = getattr(p.peer, "user_id", None)
            if uid != me_id:
                continue
            if getattr(p, "left", False):
                logging.warning(f"[KICKED] {phone} left live → watchdog will rejoin")
                continue
            if not p.muted:
                now = time.monotonic()
                if now - _last_mute_at.get(me_id, 0) < 60:
                    continue
                _last_mute_at[me_id] = now
                try:
                    await client(EditGroupCallParticipantRequest(
                        call=call, participant=InputPeerSelf(), muted=True,
                    ))
                except Exception as ex:
                    logging.warning(f"[AUTO-MUTE] Failed for {me_id}: {ex}")
    return handler


def _drop_engine(phone: str):
    call_engines.pop(phone, None)


async def _get_engine(phone: str, client: TelegramClient) -> PyTgCalls:
    eng = call_engines.get(phone)
    if eng is not None:
        bound = getattr(eng, "mtproto_client", None)
        if bound is not client or not client.is_connected():
            _drop_engine(phone)
            eng = None
    if eng is None:
        eng = PyTgCalls(client, workers=1)
        call_engines[phone] = eng
    if not getattr(eng, "_is_running", False):
        await eng.start()
    return eng


async def _engine_join_listener(phone: str, engine: PyTgCalls, chat_id: int,
                                call, me, client: TelegramClient):
    """Join voice chat purely as a silent listener (no FFmpeg, no media stream)."""
    try:
        join_as = InputPeerUser(user_id=me.id, access_hash=me.access_hash)
    except Exception:
        join_as = me

    await engine.play(
        chat_id,
        None,
        config=GroupCallConfig(join_as=join_as, auto_start=False)
    )
    try:
        await engine.mute(chat_id)
    except Exception as e:
        logging.debug(f"[{phone}] engine mute: {e}")
    try:
        await client(EditGroupCallParticipantRequest(
            call=call, participant=InputPeerSelf(), muted=True
        ))
    except Exception as e:
        logging.debug(f"[{phone}] mtproto mute: {e}")


async def _conn_state(engine: PyTgCalls, chat_id: int):
    try:
        calls = await engine.calls
        if chat_id not in calls:
            return False, "NOT_IN_CALL"
        return True, "OK"
    except MTProtoClientNotConnected:
        return False, "MTPROTO_DISCONNECTED"
    except Exception:
        return True, "UNKNOWN"


# ─── SINGLE GLOBAL WATCHDOG (SAVES CPU & RAM) ─────────────────────────────────
async def _smart_rebuild_and_rejoin(phone: str, state: dict):
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        raise RuntimeError(f"{phone}: account removed")

    client = state["client"]
    need_rebuild = False
    try:
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            need_rebuild = True
    except Exception:
        need_rebuild = True

    if need_rebuild:
        _drop_engine(phone)
        await _drop_client(phone)
        client = await get_client(phone, info)
        state["client"] = client
        state["me"] = await client.get_me()

    engine = await _get_engine(phone, client)
    state["engine"] = engine

    if state.get("link"):
        try:
            entity = await _resolve_and_join(client, state["link"])
            if entity is not None:
                fresh_call = await _fetch_active_call(client, entity)
                if fresh_call is not None:
                    state["call"] = fresh_call
                    state["chat_id"] = get_peer_id(entity)
                    owner_cid = state.get("owner_chat_id")
                    if owner_cid in live_sessions:
                        live_sessions[owner_cid]["calls"][phone] = fresh_call
                else:
                    raise NoActiveGroupCall()
        except NoActiveGroupCall:
            raise
        except Exception as e:
            logging.debug(f"[WATCHDOG] {phone} call refresh skipped: {e}")

    await _engine_join_listener(
        phone, state["engine"], state["chat_id"],
        state["call"], state["me"], state["client"]
    )

    if need_rebuild:
        for old_h in live_handlers.pop(phone, []):
            try:
                client.remove_event_handler(old_h)
            except Exception:
                pass
        handler = _make_remute_handler(client, state["call"], state["me"].id, phone)
        client.add_event_handler(handler, events.Raw(UpdateGroupCallParticipants))
        live_handlers.setdefault(phone, []).append(handler)


async def _rejoin_single(sem: asyncio.Semaphore, phone: str, state: dict):
    async with sem:
        if live_state.get(phone) is not state:
            return
        try:
            state["status"] = "RECONNECTING"
            await _smart_rebuild_and_rejoin(phone, state)
            state["rejoins"] = state.get("rejoins", 0) + 1
            state["fails"] = 0
            state["status"] = "ACTIVE"
        except NoActiveGroupCall:
            state["status"] = "ENDED"
            logging.warning(f"[WATCHDOG] {phone} ✙ live ended")
        except (AuthKeyUnregisteredError, AuthKeyInvalidError, UserDeactivatedError, UserDeactivatedBanError, RuntimeError) as e:
            state["status"] = "SESSION_DEAD"
            logging.error(f"[WATCHDOG] {phone} ✙ session dead: {e}")
        except MTProtoClientNotConnected:
            state["fails"] = state.get("fails", 0) + 1
            state["status"] = "RECONNECTING"
            _drop_engine(phone)
            await _drop_client(phone)
        except Exception:
            state["fails"] = state.get("fails", 0) + 1
            state["status"] = "RECONNECTING"
            logging.exception(f"[WATCHDOG] {phone} ⌖ rejoin failed")


async def _cleanup_ended_sessions():
    """Auto-free RAM if every account in a live session saw the live end."""
    for chat_id, sess in list(live_sessions.items()):
        phones = sess.get("phones", [])
        if not phones:
            live_sessions.pop(chat_id, None)
            continue
        statuses = [live_state.get(ph, {}).get("status", "ENDED") for ph in phones]
        if all(st in ("ENDED", "SESSION_DEAD") for st in statuses):
            link = sess.get("link", "Live")
            await _do_leave(chat_id)
            if _bot_app_ref is not None:
                try:
                    await _bot_app_ref.bot.send_message(
                        chat_id,
                        f"◉ Live ended ({link}).\n"
                        f"{len(phones)} accounts disconnected.",
                        reply_markup=main_kb()
                    )
                except Exception:
                    pass


async def _global_watchdog_loop():
    """Single lightweight loop monitoring all live accounts."""
    logging.info(f"[WATCHDOG] Global monitor started (every {KEEPALIVE_INTERVAL}s)")
    rejoin_sem = asyncio.Semaphore(REJOIN_CONCURRENCY)
    try:
        while live_state:
            await asyncio.sleep(KEEPALIVE_INTERVAL)
            if not live_state:
                break

            to_rejoin = []
            for phone, state in list(live_state.items()):
                if state.get("status") in ("ENDED", "SESSION_DEAD"):
                    continue
                in_call, st_name = await _conn_state(state["engine"], state["chat_id"])
                if in_call and state["client"].is_connected():
                    state["status"] = "ACTIVE"
                else:
                    logging.warning(f"[WATCHDOG] {phone} ⟡ {st_name} → queued for rejoin")
                    to_rejoin.append((phone, state))
                await asyncio.sleep(0.15)

            if to_rejoin:
                await asyncio.gather(
                    *(_rejoin_single(rejoin_sem, ph, st) for ph, st in to_rejoin)
                )

            await _cleanup_ended_sessions()
    except asyncio.CancelledError:
        logging.info("[WATCHDOG] Global monitor stopped")
        raise


def _ensure_global_watchdog():
    global _global_watchdog_task
    if _global_watchdog_task is None or _global_watchdog_task.done():
        _global_watchdog_task = asyncio.create_task(_global_watchdog_loop())


def _stop_global_watchdog():
    global _global_watchdog_task
    if _global_watchdog_task and not _global_watchdog_task.done():
        _global_watchdog_task.cancel()
    _global_watchdog_task = None


# ─── LIVE STATUS DASHBOARD & CLEAN LEAVE ──────────────────────────────────────
def _build_live_status(chat_id: int):
    ram = _process_ram_mb()
    ram_line = f"  ✦  𝐑𝐀𝐌 » {ram} MB\n" if ram else ""
    session = live_sessions.get(chat_id)
    if not session:
        return (
            f"▸  𝐋𝐈𝐕𝐄 𝐒𝐓𝐀𝐓𝐔𝐒\n"
            f"▰▰▰▰▰▰▰\n"
            f"  ✙  𝐒𝐭𝐚𝐭𝐮𝐬 » Offline\n"
            f"  〇  𝐈𝐧 𝐋𝐢𝐯𝐞 » 0\n"
            f"{ram_line}"
            f"▰▰▰▰▰▰▰\n"
            f"Tap ⟭ 𝐉𝐨𝐢𝐧 𝐋𝐢𝐯𝐞 𝐍𝐨𝐰 to start."
        ), None

    phones = session.get("phones", [])
    elapsed = _format_duration(time.monotonic() - session.get("started_at", time.monotonic()))
    active_cnt = 0
    reconn_cnt = 0
    dead_cnt = 0
    total_rejoins = 0

    for ph in phones:
        st = live_state.get(ph, {})
        status = st.get("status", "UNKNOWN")
        total_rejoins += st.get("rejoins", 0)
        if status == "ACTIVE":
            active_cnt += 1
        elif status == "RECONNECTING":
            reconn_cnt += 1
        else:
            dead_cnt += 1

    text = (
        f"▸  𝐋𝐈𝐕𝐄 𝐒𝐓𝐀𝐓𝐔𝐒\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ◉  𝐒𝐭𝐚𝐭𝐮𝐬 » LISTENING\n"
        f"  ➤  𝐓𝐚𝐫𝐠𝐞𝐭 » {session.get('link', 'N/A')}\n"
        f"  〇  𝐔𝐩𝐭𝐢𝐦𝐞 » {elapsed}\n"
        f"  ❀  𝐈𝐧 𝐂𝐚𝐥𝐥 » {active_cnt}/{len(phones)}\n"
        f"  ⟡  𝐑𝐞𝐜𝐨𝐧𝐧𝐞𝐜𝐭𝐢𝐧𝐠 » {reconn_cnt}\n"
        f"  ⌖  𝐄𝐧𝐝𝐞𝐝 » {dead_cnt}\n"
        f"  ⛭  𝐑𝐞𝐣𝐨𝐢𝐧𝐬 » {total_rejoins}\n"
        f"{ram_line}"
        f"▰▰▰▰▰▰▰"
    )
    markup = InlineKeyboardMarkup([
        [
            Btn("⟡ 𝐑𝐞𝐟𝐫𝐞𝐬𝐡", callback_data="status_refresh", style="primary"),
            Btn("✙ 𝐋𝐞𝐚𝐯𝐞 𝐋𝐢𝐯𝐞", callback_data="dash_leave", style="danger"),
        ],
    ])
    return text, markup


async def live_status_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    text, markup = _build_live_status(chat_id)
    await update.message.reply_text(text, reply_markup=markup or _kb_for_chat(chat_id))
    return MAIN_MENU


async def status_refresh_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer("⟡ Refreshed")
    text, markup = _build_live_status(q.message.chat_id)
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass


async def _teardown_account(phone: str):
    """Leave live call, drop engine, remove handlers, and disconnect client to free RAM."""
    state = live_state.pop(phone, None)
    client = active_clients.get(phone) or (state.get("client") if state else None)
    if state and state.get("engine") and state.get("chat_id") is not None:
        try:
            await state["engine"].leave_call(state["chat_id"])
        except NotInCallError:
            pass
        except Exception:
            logging.debug("Could not leave call via engine", exc_info=True)
    elif state and state.get("call") and client and client.is_connected():
        try:
            await client(LeaveGroupCallRequest(call=state["call"], source=0))
        except Exception:
            pass

    if client:
        for handler in live_handlers.pop(phone, []):
            try:
                client.remove_event_handler(handler)
            except Exception:
                pass
    else:
        live_handlers.pop(phone, None)

    _drop_engine(phone)
    active_clients.pop(phone, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


async def _do_leave(chat_id: int) -> int:
    session = live_sessions.pop(chat_id, None)
    if not session:
        return -1

    phones = list(session.get("phones", []))
    sem = asyncio.Semaphore(LEAVE_CONCURRENCY)
    left = 0
    lock = asyncio.Lock()

    async def _leave_one(phone: str):
        nonlocal left
        async with sem:
            try:
                await _teardown_account(phone)
                async with lock:
                    left += 1
            except Exception as e:
                logging.error(f"[LEAVE] {phone}: {e}")

    await asyncio.gather(*(_leave_one(ph) for ph in phones))

    if not live_state:
        _stop_global_watchdog()
    gc.collect()
    return left


async def live_leave_reply(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    chat_id = update.effective_chat.id
    if chat_id not in live_sessions:
        await update.message.reply_text("⌖ No live session.", reply_markup=main_kb())
        return MAIN_MENU
    await update.message.reply_text("〇 Leaving live, freeing RAM...")
    left = await _do_leave(chat_id)
    ram = _process_ram_mb()
    ram_line = f"  ✦  𝐑𝐀𝐌 » {ram} MB\n" if ram else ""
    await update.message.reply_text(
        f"▸  𝐒𝐄𝐒𝐒𝐈𝐎𝐍 𝐄𝐍𝐃𝐄𝐃\n"
        f"▰▰▰▰▰▰▰\n"
        f"  ❀  𝐋𝐞𝐟𝐭\n"
        f"  ▸  𝐋𝐞𝐟𝐭 » {left}\n"
        f"{ram_line}"
        f"▰▰▰▰▰▰▰",
        reply_markup=main_kb()
    )
    return MAIN_MENU


async def dash_leave_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer("〇 Leaving live...")
    chat_id = q.message.chat_id
    left = await _do_leave(chat_id)
    await q.edit_message_text(f"▸ Left live ({max(0, left)}). RAM freed.")
    await ctx.bot.send_message(chat_id, "Main menu ▸", reply_markup=main_kb())


# ─── REMOVE ACCOUNT CALLBACKS ─────────────────────────────────────────────────
async def remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.get(phone)
    if not info:
        await q.edit_message_text("⌖ Account not found.")
        return
    name = info.get("name", phone)
    await q.edit_message_text(
        f"⌖  𝐂𝐎𝐍𝐅𝐈𝐑𝐌 𝐑𝐄𝐌𝐎𝐕𝐄\n"
        f"▰▰▰▰▰▰▰\n"
        f"  〇  {name}\n"
        f"  ▸  {phone}\n\n"
        f"  Remove this account?",
        reply_markup=InlineKeyboardMarkup([
            [
                Btn("❀ 𝐘𝐞𝐬, 𝐑𝐞𝐦𝐨𝐯𝐞", callback_data=f"confirm_remove:{phone}", style="success"),
                Btn("✙ 𝐂𝐚𝐧𝐜𝐞𝐥",      callback_data="cancel_remove",           style="danger"),
            ]
        ])
    )


async def remove_all_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer()
    n = len(load_accounts())
    await q.edit_message_text(
        f"⌖  𝐂𝐎𝐍𝐅𝐈𝐑𝐌 𝐑𝐄𝐌𝐎𝐕𝐄 𝐀𝐋𝐋\n"
        f"▰▰▰▰▰▰▰\n"
        f"  Remove all {n} accounts?",
        reply_markup=InlineKeyboardMarkup([
            [
                Btn("❀ 𝐘𝐞𝐬, 𝐑𝐞𝐦𝐨𝐯𝐞 𝐀𝐥𝐥", callback_data="confirm_remove_all", style="success"),
                Btn("✙ 𝐂𝐚𝐧𝐜𝐞𝐥",          callback_data="cancel_remove",      style="danger"),
            ]
        ])
    )


async def confirm_remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer()
    phone = q.data.split(":", 1)[1]
    accs = load_accounts()
    info = accs.pop(phone, None)
    if info is None:
        await q.edit_message_text("⌖ Account not found.")
        return
    name = info.get("name", phone)
    await _teardown_account(phone)
    for chat_id, session in list(live_sessions.items()):
        if phone in session.get("phones", []):
            session["phones"] = [x for x in session["phones"] if x != phone]
            session.get("calls", {}).pop(phone, None)
            if not session["phones"]:
                live_sessions.pop(chat_id, None)
    if not live_state:
        _stop_global_watchdog()
    save_accounts(accs)
    gc.collect()
    await q.edit_message_text(
        f"❀  𝐀𝐂𝐂𝐎𝐔𝐍𝐓 𝐑𝐄𝐌𝐎𝐕𝐄𝐃\n"
        f"▰▰▰▰▰▰▰\n"
        f"  〇  {name} removed.\n"
        f"▰▰▰▰▰▰▰\n"
        f"  𝐑𝐞𝐦𝐚𝐢𝐧𝐢𝐧𝐠 » {len(accs)}"
    )


async def confirm_remove_all_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return
    await q.answer()
    accs = load_accounts()
    for phone in list(accs.keys()):
        await _teardown_account(phone)
    live_sessions.clear()
    _stop_global_watchdog()
    save_accounts({})
    gc.collect()
    await q.edit_message_text(
        "❀  𝐀𝐋𝐋 𝐀𝐂𝐂𝐎𝐔𝐍𝐓𝐒 𝐑𝐄𝐌𝐎𝐕𝐄𝐃\n"
        "▰▰▰▰▰▰▰\n"
        "  All accounts removed."
    )


async def cancel_remove_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("✙ Cancelled.")


async def noop_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


# ─── ADMIN COMMANDS ────────────────────────────────────────────────────────────
async def cmd_add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    me = update.effective_user.id if update.effective_user else None
    if not is_admin_user(me):
        await update.message.reply_text("✙ Owner/admin only.")
        return
    if not ctx.args:
        await update.message.reply_text(
            "❀ <b>𝐔𝐬𝐚𝐠𝐞:</b> <code>/add user_id [limit|ALL] [1D|12H|PERM]</code>\n"
            "Example: <code>/add 123456789 100 1D</code>",
            parse_mode="HTML"
        )
        return
    try:
        uid = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("✙ user_id must be a number.")
        return
    if _is_owner_id(uid):
        await update.message.reply_text("⌖ Already an owner.")
        return
    if not _can_grant(me):
        await update.message.reply_text("✙ Grant not allowed.")
        return
    limit = None
    duration = None
    if len(ctx.args) >= 2:
        limit = _parse_limit(ctx.args[1])
        if limit == -1:
            await update.message.reply_text("✙ Bad limit. Use a number or ALL.")
            return
    if len(ctx.args) >= 3:
        duration = _parse_duration(ctx.args[2])
        if duration == -1:
            await update.message.reply_text("✙ Bad time. Use 1D, 12H, 30M or PERM.")
            return
    ok, why = _can_grant_to(me, limit, duration)
    if not ok:
        if why == "limit":
            await update.message.reply_text("✙ Over your limit.")
        elif why == "time":
            await update.message.reply_text("✙ Over your time.")
        else:
            await update.message.reply_text("✙ Grant not allowed.")
        return
    now = int(time.time())
    recs = admins.setdefault("admins", {})
    recs[str(uid)] = {
        "limit": limit,
        "expires_at": (now + duration) if duration else None,
        "granted_by": me,
        "created_at": now,
    }
    save_admins(admins)
    lim_txt = "ALL" if limit is None else str(limit)
    exp_txt = "PERM" if not duration else _fmt_remaining(duration)
    await update.message.reply_text(
        f"❀ <b>𝐀𝐝𝐦𝐢𝐧 𝐚𝐝𝐝𝐞𝐝:</b> <code>{uid}</code> » {lim_txt} » {exp_txt}",
        parse_mode="HTML"
    )


async def cmd_addowner(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    me = update.effective_user.id if update.effective_user else None
    if not _is_owner_id(me):
        await update.message.reply_text("✙ Owner only.")
        return
    if not ctx.args:
        await update.message.reply_text(
            "❀ <b>𝐔𝐬𝐚𝐠𝐞:</b> <code>/addowner user_id</code>",
            parse_mode="HTML"
        )
        return
    try:
        uid = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("✙ user_id must be a number.")
        return
    if _is_owner_id(uid):
        await update.message.reply_text("⌖ Already an owner.")
        return
    (admins.get("admins") or {}).pop(str(uid), None)
    owners = admins.setdefault("owners", [])
    if uid not in owners:
        owners.append(uid)
    save_admins(admins)
    await update.message.reply_text(f"❀ <b>𝐎𝐰𝐧𝐞𝐫 𝐚𝐝𝐝𝐞𝐝:</b> <code>{uid}</code>", parse_mode="HTML")


async def cmd_rmowner(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    me = update.effective_user.id if update.effective_user else None
    if not _is_owner_id(me):
        await update.message.reply_text("✙ Owner only.")
        return
    if not ctx.args:
        await update.message.reply_text(
            "❀ <b>𝐔𝐬𝐚𝐠𝐞:</b> <code>/rmowner user_id</code>",
            parse_mode="HTML"
        )
        return
    try:
        uid = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("✙ user_id must be a number.")
        return
    if uid == OWNER_ID:
        await update.message.reply_text("✙ Root owner can't be removed.")
        return
    owners = admins.get("owners") or []
    if uid not in owners:
        await update.message.reply_text(f"⌖ <code>{uid}</code> is not an owner.", parse_mode="HTML")
        return
    owners.remove(uid)
    save_admins(admins)
    await update.message.reply_text(f"✙ <code>{uid}</code> owner removed.", parse_mode="HTML")


async def cmd_rm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    me = update.effective_user.id if update.effective_user else None
    if not _is_owner_id(me):
        await update.message.reply_text("✙ Owner only.")
        return
    if not ctx.args:
        recs = admins.get("admins") or {}
        admins_list = "\n".join(f"• <code>{a}</code>" for a in sorted(recs, key=int)) or "(no admins)"
        await update.message.reply_text(
            "❀ <b>𝐔𝐬𝐚𝐠𝐞:</b> <code>/rm user_id</code>\n\n<b>𝐀𝐝𝐦𝐢𝐧𝐬:</b>\n" + admins_list,
            parse_mode="HTML"
        )
        return
    try:
        uid = int(ctx.args[0])
    except ValueError:
        await update.message.reply_text("✙ user_id must be a number.")
        return
    if _is_owner_id(uid):
        await update.message.reply_text("⌖ Owner — use /rmowner.", parse_mode="HTML")
        return
    recs = admins.get("admins") or {}
    if str(uid) not in recs:
        await update.message.reply_text(f"⌖ <code>{uid}</code> is not an admin.", parse_mode="HTML")
        return
    recs.pop(str(uid), None)
    save_admins(admins)
    await update.message.reply_text(f"✙ <code>{uid}</code> admin removed.", parse_mode="HTML")


async def cmd_admins(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    _prune_expired_admins()
    lines = ["✮ <b>𝐎𝐰𝐧𝐞𝐫𝐬:</b>"]
    owner_ids = [OWNER_ID] + [o for o in (admins.get("owners") or []) if o != OWNER_ID]
    for o in owner_ids:
        lines.append(f"• <code>{o}</code> » ALL » PERM")
    recs = admins.get("admins") or {}
    lines.append("\n<b>𝐀𝐝𝐦𝐢𝐧𝐬:</b>")
    if not recs:
        lines.append("(no admins)")
    for k in sorted(recs, key=lambda x: int(x)):
        v = recs[k]
        lim = "ALL" if v.get("limit") is None else str(v["limit"])
        rem = _fmt_remaining(_admin_remaining_seconds(int(k)))
        by = v.get("granted_by", OWNER_ID)
        lines.append(f"• <code>{k}</code> » {lim} » {rem} » by <code>{by}</code>")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await _cleanup_pending(ctx)
    for key in ("live_link", "join_count", "proxy_target", "cn_firsts", "cn_part"):
        ctx.user_data.pop(key, None)
    if update.message:
        await update.message.reply_text(
            "✙ Cancelled.",
            reply_markup=_kb_for_chat(update.effective_chat.id)
        )
    return MAIN_MENU


# ─── GLOBAL ERROR HANDLER ──────────────────────────────────────────────────────
async def global_error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    global _last_error_alert_at
    logging.error("Unhandled bot exception:", exc_info=ctx.error)
    now = time.monotonic()
    if (now - _last_error_alert_at) < ERROR_ALERT_COOLDOWN:
        return
    _last_error_alert_at = now
    tb = "".join(traceback.format_exception(type(ctx.error), ctx.error, ctx.error.__traceback__))
    snippet = tb[-1800:] if len(tb) > 1800 else tb
    try:
        await ctx.bot.send_message(OWNER_ID, f"✙ 𝐁𝐨𝐭 𝐄𝐫𝐫𝐨𝐫 𝐀𝐥𝐞𝐫𝐭:\n\n{snippet}")
    except Exception:
        logging.debug("Could not send error alert to owner", exc_info=True)


# ─── HEALTH CHECK SERVER ───────────────────────────────────────────────────────
async def health_handler(request):
    return web.json_response(
        {
            "status": "ok",
            "service": "telegram-live-joiner-lite",
            "accounts": len(load_accounts()),
            "active_live_accounts": len(live_state),
            "ram_mb": _process_ram_mb(),
        },
        status=200
    )


async def start_health_server():
    web_app = web.Application()
    web_app.router.add_get("/", health_handler)
    web_app.router.add_get("/health", health_handler)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info(f"❀ Health server running on port {PORT}")
    return runner


# ════════════════════════════════════════════════════════════════════
# V3 — AI CHAT / CUSTOM NAME / AUTO BIO / AUTO DP / DM ALERT / USER SCAN
# (inbound replies only — this bot never sends an unsolicited DM)
# ════════════════════════════════════════════════════════════════════

DIV = "▰▰▰▰▰▰▰"

_BOLD_SRC = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_BOLD_DST = "𝐀𝐁𝐂𝐃𝐄𝐅𝐆𝐇𝐈𝐉𝐊𝐋𝐌𝐍𝐎𝐏𝐐𝐑𝐒𝐓𝐔𝐕𝐖𝐗𝐘𝐙𝐚𝐛𝐜𝐝𝐞𝐟𝐠𝐡𝐢𝐣𝐤𝐥𝐦𝐧𝐨𝐩𝐪𝐫𝐬𝐭𝐮𝐯𝐰𝐱𝐲𝐳𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗"
_BOLD_MAP = str.maketrans(_BOLD_SRC, _BOLD_DST)


def _b(s) -> str:
    """ASCII → bold serif alphabet (same look as v2 headings)."""
    return str(s).translate(_BOLD_MAP)


# ─── V3 CONFIG FILES ────────────────────────────────────────────────────────
def load_ai_chat():
    d = _load_json(AI_CHAT_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("enabled", False)
    d.setdefault("live_link", "")
    d.setdefault("channel_link", "")
    d.setdefault("pitched", {})
    return d


def save_ai_chat(d):
    return _atomic_json_write(AI_CHAT_FILE, d)


def load_auto_bio():
    d = _load_json(AUTO_BIO_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("bios", [])
    return d


def save_auto_bio(d):
    return _atomic_json_write(AUTO_BIO_FILE, d)


def load_dm_alert():
    d = _load_json(DM_ALERT_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("enabled", True)
    d.setdefault("admins", [])
    return d


def save_dm_alert(d):
    return _atomic_json_write(DM_ALERT_FILE, d)


def load_custom_name():
    d = _load_json(CUSTOM_NAME_FILE, {})
    if not isinstance(d, dict):
        d = {}
    d.setdefault("backups", {})
    d.setdefault("suffix", {})
    return d


def save_custom_name(d):
    return _atomic_json_write(CUSTOM_NAME_FILE, d)


def _dm_alert_targets():
    """DM alert recipients: ALL owners always, plus any extra admins."""
    d = load_dm_alert()
    ids = [OWNER_ID] + [o for o in (admins.get("owners") or []) if o != OWNER_ID]
    for x in (d.get("admins") or []):
        try:
            v = int(x)
        except (TypeError, ValueError):
            continue
        if v not in ids:
            ids.append(v)
    return ids


def load_dp_gender():
    d = _load_json(DP_GENDER_FILE, {})
    return d if isinstance(d, dict) else {}


def save_dp_gender(d):
    return _atomic_json_write(DP_GENDER_FILE, d)


def _load_live_participant_ids():
    """IDs from the last User Scan (live_participants.json). Empty set if none."""
    d = _load_json(LIVE_PARTICIPANTS_FILE, {})
    if not isinstance(d, dict):
        return set()
    out = set()
    for x in (d.get("ids") or []):
        try:
            out.add(int(x))
        except (TypeError, ValueError):
            pass
    return out


# ─── AI CHAT ENGINE (BUILT-IN RULES ONLY — NO EXTERNAL AI, NO NETWORK) ─────
_BN_RE = re.compile(r"[\u0980-\u09ff]")

_AI_INTENTS = [
    ("bye", ["bye", "goodbye", "good bye", "আল্লাহ হাফেজ", "বিদায়", "বিদায়", "টা টা"]),
    ("thanks", ["thanks", "thank you", "thank", "ধন্যবাদ", "থ্যাংকস", "শুকরিয়া", "শুকরিয়া"]),
    ("how", ["how are you", "how r u", "how are u", "কেমন আছেন", "কেমন আছো", "কেমন আছ", "ভালো আছেন", "কেমন আছিস"]),
    ("name", ["your name", "what is your name", "whats your name", "what's your name", "নাম কি", "নাম কী", "তোমার নাম", "আপনার নাম", "নামটা কি"]),
    ("work", ["what do you do", "what do u do", "what is your work", "your work", "কি করেন", "কী করেন", "কাজ কি", "কাজ কী", "কি কাজ করেন", "কী কাজ করেন", "পেশা কি", "পেশা কী"]),
    ("from", ["where are you from", "where r u from", "কোথা থেকে", "কোথায় থাকেন", "কোথায় থাকেন", "বাড়ি কোথায়", "বাড়ি কোথায়", "দেশ কোথায়", "কোন দেশ"]),
    ("channel", ["channel", "চ্যানেল", "signal", "সিগন্যাল", "profit", "লাভ", "join", "জয়েন", "জয়েন", "link", "লিংক", "লিঙ্ক", "group", "গ্রুপ"]),
    ("greeting", ["hello", "hi", "hey", "hii", "hiii", "salam", "assalamu alaikum", "assalamualaikum", "আসসালামু আলাইকুম", "সালাম", "আদাব", "হাই", "হ্যালো", "নমস্কার"]),
]

_AI_REPLIES = {
    "greeting": {
        "bn": ["ওয়ালাইকুম আসসালাম! কেমন আছেন?", "হ্যালো! ভালো আছেন তো?", "হাই! কেমন আছেন?"],
        "en": ["Hello! How are you?", "Hi there! How are you doing?", "Hey! How is it going?"],
    },
    "how": {
        "bn": ["আলহামদুলিল্লাহ ভালো আছি। আপনি কেমন আছেন?", "ভালো আছি। আপনি কেমন আছেন?", "আমি ভালো আছি, আপনি?"],
        "en": ["I am good, thanks! How about you?", "Doing well! And you?", "I am fine. How are you?"],
    },
    "work": {
        "bn": ["আমি লাইভে থাকি আর চ্যানেলের কাজ করি। আপনি কি করেন?", "আমি এই চ্যানেলের কাজ করি। আপনার কাজ কি?"],
        "en": ["I stay on the live and work for the channel. What do you do?", "I work for this channel. What is your work?"],
    },
    "from": {
        "bn": ["আমি বাংলাদেশ থেকে। আপনি কোথা থেকে?", "আমি বাংলাদেশের। আপনার বাড়ি কোথায়?"],
        "en": ["I am from Bangladesh. Where are you from?", "I am from Bangladesh. Where do you live?"],
    },
    "thanks": {
        "bn": ["আপনাকেও ধন্যবাদ!", "স্বাগতম! আর কিছু জানতে চান?"],
        "en": ["You are welcome!", "Anytime! Anything else you want to know?"],
    },
    "bye": {
        "bn": ["আল্লাহ হাফেজ! আবার কথা হবে।", "বিদায়! ভালো থাকবেন।"],
        "en": ["Bye! Talk again soon.", "Goodbye! Take care."],
    },
    "fallback": {
        "bn": ["আচ্ছা, বুঝলাম। আপনি কি করেন?", "ভালো বলছেন। আপনার নাম কি?", "হুম, ঠিক আছে। আপনি কোথা থেকে?"],
        "en": ["I see. What do you do?", "Nice! What is your name?", "Got it. Where are you from?"],
    },
}


def _is_bengali(text: str) -> bool:
    return bool(_BN_RE.search(text or ""))


def _norm_text(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"[^\w\s\u0980-\u09ff]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def ai_detect_intent(text: str) -> str:
    padded = " " + _norm_text(text) + " "
    for intent, keys in _AI_INTENTS:
        for k in keys:
            if " " + k + " " in padded:
                return intent
    return "fallback"


def ai_reply(text: str, account_name: str = ""):
    """Reply for one incoming DM. Returns (reply_text, want_pitch).
    Pure function — no network, no external AI."""
    intent = ai_detect_intent(text)
    lang = "bn" if _is_bengali(text) else "en"
    if intent == "channel":
        return "", True
    if intent == "name":
        name = (account_name or "").strip()
        if lang == "bn":
            base = f"আমার নাম {name}।" if name else "আমার নাম জানতে চাইছেন?"
            return base + " আপনার নাম কি?", False
        base = f"My name is {name}." if name else "You want to know my name?"
        return base + " What is yours?", False
    return random.choice(_AI_REPLIES[intent][lang]), False


def ai_pitch_text(live_link: str, channel_link: str, lang: str = "bn") -> str:
    if lang == "bn":
        return (
            "দয়া করে আমাদের চ্যানেলটিতে জয়েন করুন, এখানে প্রফিটের সম্মুখীন হবেন।\n"
            f"▸ {_b('Live')} » {live_link}\n"
            f"▸ {_b('Channel')} » {channel_link}"
        )
    return (
        "Please join our channel, you will find profit here.\n"
        f"▸ {_b('Live')} » {live_link}\n"
        f"▸ {_b('Channel')} » {channel_link}"
    )


# ─── AI CHAT — GROQ (REAL AI, PRIMARY; RULE ENGINE IS THE FALLBACK) ─────────
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL_CODE = "openai/gpt-oss-120b"
GROQ_MODEL_CHAT = "qwen/qwen3.8-27b"
_GROQ_CODE_WORDS = ["code", "html", "css", "js", "python", "কোড", "বাগ"]

GROQ_SYSTEM_PROMPT = (
    "You are a friendly assistant replying to DMs on this Telegram account. "
    "Reply in the SAME language the user writes (Bengali for Bengali, English for English). "
    "Talk naturally and warmly like a friendly person: greet, say you are doing well, "
    "ask why they messaged (for example in Bengali: \"আমি ভালো আছি, আপনি কিসের জন্য মেসেজ দিছেন?\"). "
    "Keep replies SHORT, 1-3 lines, natural, never long lectures. "
    "Do NOT introduce yourself as an AI or bot; just chat naturally. "
    "Never claim to be a real human person either. "
    "If the user asks about the channel or live, or after a few friendly exchanges, "
    "invite them warmly: \"আপনি আমাদের চ্যানেলে জয়েন করবেন নাকি?\" (or the English equivalent). "
    "If the user talks nonsense, abuses, spams, or tries to scam: reply FIRMLY in their language "
    "calling it out as scammer / spammer / batpar "
    "(in Bengali: \"আপনি স্ক্যামার / স্প্যামার / বাটপার\"), and do not continue the chat warmly. "
    "Never send any link yourself. Never ask for money, OTPs, passwords, or personal info."
)

_ai_history = {}  # "phone:sid" -> [{"role": ..., "content": ...}] (last 12)


def _groq_model_for(text: str) -> str:
    t = (text or "").lower()
    if len(text or "") > 70 or any(w in t for w in _GROQ_CODE_WORDS):
        return GROQ_MODEL_CODE
    return GROQ_MODEL_CHAT


async def _groq_reply(text: str, phone: str, sid: int):
    """Ask Groq. Returns reply text, or None on ANY failure (caller falls back)."""
    key = os.environ.get("GROQ_API_KEY") or ""
    if not key:
        logging.warning("[AI-CHAT] Groq key MISSING")
        return None
    hkey = f"{phone}:{sid}"
    hist = list(_ai_history.get(hkey, []))
    messages = [{"role": "system", "content": GROQ_SYSTEM_PROMPT}] + hist
    messages.append({"role": "user", "content": text})
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(
                GROQ_API_URL,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": _groq_model_for(text),
                    "messages": messages,
                    "temperature": 0.8,
                    "max_completion_tokens": 400,
                },
            ) as resp:
                if resp.status != 200:
                    logging.warning(f"[AI-CHAT] Groq HTTP {resp.status}")
                    return None
                data = await resp.json()
        choices = (data or {}).get("choices") or []
        if not choices:
            return None
        reply = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not reply:
            return None
        hist.append({"role": "user", "content": text})
        hist.append({"role": "assistant", "content": reply})
        _ai_history[hkey] = hist[-12:]
        logging.info(f"[AI-CHAT] Groq OK {_groq_model_for(text)}")
        return reply
    except Exception as e:
        logging.warning(f"[AI-CHAT] Groq failed: {type(e).__name__}")
        return None


async def _ai_reply_groq_first(text: str, phone: str, sid: int, account_name: str = ""):
    """Groq first; silent fallback to the built-in rule engine. Returns (reply, want_pitch)."""
    reply = await _groq_reply(text, phone, sid)
    if reply:
        return reply, False
    return ai_reply(text, account_name)


# ─── CUSTOM NAME HELPERS (PURE) ─────────────────────────────────────────────
RANDOM_NAMES = [
    "MD Rakib", "MD Jakir", "MD Sakib", "MD Rahman", "MD Zubayer", "MD Tanvir",
    "MD Arif", "MD Fahim", "MD Naim", "MD Rafi", "MD Sohel", "MD Imran",
    "MD Hridoy", "MD Siam", "MD Rayhan", "MD Parvez", "MD Shohag", "MD Rony",
    "MD Akash", "MD Mamun", "MD Jubayer", "MD Ashik", "MD Sabbir", "MD Nasim",
]

GIRL_NAMES = [
    "Maya", "Nusrat", "Jannat", "Priya", "Riya", "Anika", "Tanha", "Mim",
    "Nisha", "Sara", "Tisha", "Zara", "Lamia", "Sadia", "Faria", "Nadia",
    "Ritu", "Keya", "Bristy", "Tonni", "Payel", "Rupa", "Shila", "Mitu",
]

_DP_BOY_NAMES = [
    "MD Rakib", "MD Sakib", "MD Jakir", "MD Rahman", "MD Zubayer", "Prince",
    "MD Tanvir", "MD Rifat", "MD Arif", "MD Fahim", "MD Naim", "MD Shuvo",
    "MD Hridoy", "MD Siam", "MD Rayhan", "MD Imran", "MD Sabbir", "MD Arman",
    "MD Emon", "MD Rony", "MD Sakil", "MD Mehedi", "MD Rana", "MD Jubayer",
]

# Natural full names (default draw for Random names + DP auto-name).
# Real Bangladeshi first+last names — no celebrities, no fake titles.
REAL_NAMES_BOY = [
    "MD Rakib Hasan", "MD Tanvir Ahmed", "MD Arif Hossain", "MD Rifat Chowdhury",
    "MD Sakib Rahman", "MD Naim Uddin", "MD Fahim Islam", "MD Sohel Rana",
    "MD Imran Hossain", "MD Hridoy Ahmed", "MD Siam Hossain", "MD Rayhan Kabir",
    "MD Parvez Alam", "MD Shohag Mia", "MD Mamun Rashid", "MD Jubayer Ahmed",
    "MD Ashik Rahman", "MD Sabbir Hossain", "MD Nasim Ali", "MD Mehedi Hasan",
    "MD Emon Chowdhury", "MD Shakil Ahmed", "MD Rony Das", "MD Akash Saha",
]

REAL_NAMES_GIRL = [
    "Nusrat Jahan", "Maya Akter", "Priya Das", "Tanha Rahman",
    "Riya Sultana", "Anika Tasnim", "Mim Akter", "Nisha Chowdhury",
    "Sara Islam", "Tisha Ahmed", "Zara Khan", "Lamia Hasan",
    "Sadia Rahman", "Faria Akter", "Nadia Sultana", "Ritu Das",
    "Keya Ahmed", "Bristy Roy", "Tonni Akter", "Payel Ghosh",
    "Rupa Saha", "Shila Rani", "Mitu Rahman", "Jannat Akter",
]

# Natural built-in bios (used when the admin has no custom bio list).
# Short, realistic, premium — what a real young Bangladeshi person writes.
BOY_BIOS = [
    "ঢাকা থেকে। ক্রিকেট আর গান ভালোবাসি।",
    "চট্টগ্রাম থেকে। ঘুরতে ভালোবাসি, নিজের মতো থাকি।",
    "Coffee, books and late night chats.",
    "ফুটবল খেলি, ছবি তুলি, ঘুরতে ভালোবাসি।",
    "সিলেট থেকে। চা আর আড্ডা, এইটুকুই জীবন।",
    "Bike rides, good food, simple life.",
    "ঢাকা বিশ্ববিদ্যালয়। বই পড়ি, স্বপ্ন দেখি।",
    "গান শুনি, গিটার বাজাই, মাঝে মাঝে লিখি।",
    "খুলনা থেকে। নদী, বৃষ্টি আর পুরনো গান ভালো লাগে।",
    "Gym, cricket and weekend trips.",
    "রাজশাহী থেকে। আমের শহর, শান্ত মানুষ।",
    "Photography lover. Dhaka streets, my lens.",
]

GIRL_BIOS = [
    "ঢাকা থেকে। বই আর বৃষ্টি ভালোবাসি।",
    "Coffee, cats and cozy evenings.",
    "চট্টগ্রাম থেকে। সমুদ্র ভালোবাসি, নিজের মতো থাকি।",
    "গান গাই, ছবি আঁকি, স্বপ্ন দেখি।",
    "Sylhet. Tea, books and slow mornings.",
    "ভ্রমণ ভালোবাসি। পাহাড় আর সমুদ্র, দুটোই প্রিয়।",
    "ঢাকা বিশ্ববিদ্যালয়। নাচ শিখি, হাসতে ভালোবাসি।",
    "Makeup, mehendi and good vibes.",
    "বরিশাল থেকে। নদী আর নৌকা, ছোটবেলার স্মৃতি।",
    "Books, biryani and late night talks.",
    "কুমিল্লা থেকে। রান্না করতে ভালোবাসি, শান্ত জীবন।",
    "Photography and sunsets. Chasing golden hour.",
]


def _pick_bio_for_account(phone, idx=0, custom_bios=None):
    """Bio for one account. The admin's custom list (when given) wins;
    otherwise gender-aware built-in pool: boy -> BOY_BIOS, girl -> GIRL_BIOS,
    unknown gender -> combined pool, cycled by account index."""
    if custom_bios:
        return custom_bios[idx % len(custom_bios)]
    genders = load_dp_gender()
    g = genders.get(phone)
    if g == "girl":
        pool = GIRL_BIOS
    elif g == "boy":
        pool = BOY_BIOS
    else:
        pool = BOY_BIOS + GIRL_BIOS
    return pool[idx % len(pool)]


def _split_name(full: str):
    parts = (full or "").strip().split(None, 1)
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def _join_name(first: str, last: str) -> str:
    return (first + " " + last).strip()


def _append_name_part(full: str, part: str, text: str) -> str:
    first, last = _split_name(full)
    text = (text or "").strip()
    if part == "first":
        first = (first + " " + text).strip() if first else text
    else:
        last = (last + " " + text).strip() if last else text
    return _join_name(first, last)


def _cycle_names(firsts, lasts, count):
    out = []
    for i in range(count):
        f = firsts[i % len(firsts)] if firsts else ""
        l = lasts[i % len(lasts)] if lasts else ""
        out.append(_join_name(f, l))
    return out


def _random_names(count, phones=None):
    """Random names. If phones given, each account gets a gender-matched name:
    girl -> REAL_NAMES_GIRL, boy -> REAL_NAMES_BOY, unknown -> mixed pool."""
    if phones:
        genders = load_dp_gender()
        out = []
        for ph in phones:
            g = genders.get(ph)
            if g == "girl":
                pool = REAL_NAMES_GIRL
            elif g == "boy":
                pool = REAL_NAMES_BOY
            else:
                pool = REAL_NAMES_BOY + REAL_NAMES_GIRL
            out.append(random.choice(pool))
        return out
    pool = list(REAL_NAMES_BOY + REAL_NAMES_GIRL)
    random.shuffle(pool)
    return [pool[i % len(pool)] for i in range(count)]


def _parse_lines(text: str, limit: int = 100):
    seen = []
    for line in (text or "").splitlines():
        t = line.strip()
        if t and t not in seen:
            seen.append(t)
        if len(seen) >= limit:
            break
    return seen


def _valid_link(link: str) -> bool:
    t = (link or "").strip()
    if not t or len(t) > 512:
        return False
    return t.startswith("@") or "t.me/" in t or "telegram.me/" in t or t.startswith("http")


# ─── USER SCAN HELPERS (PURE) ───────────────────────────────────────────────
def _extract_scan_users(participants, users_by_id, me_id=None):
    """participants: objects with .peer.user_id; users_by_id: {id: user obj}.
    Returns [{id, username, name}] — collection only, never messages anyone."""
    out = []
    seen = set()
    for p in participants or []:
        peer = getattr(p, "peer", None)
        uid = getattr(peer, "user_id", None)
        if not uid or uid in seen:
            continue
        if me_id and uid == me_id:
            continue
        seen.add(uid)
        u = (users_by_id or {}).get(uid)
        if u is not None:
            name = f"{getattr(u, 'first_name', '') or ''} {getattr(u, 'last_name', '') or ''}".strip()
            uname = getattr(u, "username", "") or ""
        else:
            name, uname = "", ""
        out.append({"id": uid, "username": uname, "name": name})
    return out


def _dp_photo_list():
    """ALL stored photos: flat (untagged) + boy/ + girl/ subfolders."""
    try:
        os.makedirs(DP_PHOTOS_DIR, exist_ok=True)
        out = []
        for root, _dirs, files in os.walk(DP_PHOTOS_DIR):
            for f in files:
                if f.lower().endswith((".jpg", ".jpeg", ".png")):
                    out.append(os.path.join(root, f))
        return sorted(out)
    except OSError:
        return []


def _dp_photo_list_by_gender(g):
    """Photos for one gender: that gender's folder + flat (untagged) photos."""
    try:
        os.makedirs(DP_PHOTOS_DIR, exist_ok=True)
        out = []
        for f in os.listdir(DP_PHOTOS_DIR):
            p = os.path.join(DP_PHOTOS_DIR, f)
            if os.path.isfile(p) and f.lower().endswith((".jpg", ".jpeg", ".png")):
                out.append(p)
        sub = os.path.join(DP_PHOTOS_DIR, g)
        if os.path.isdir(sub):
            for f in os.listdir(sub):
                p = os.path.join(sub, f)
                if os.path.isfile(p) and f.lower().endswith((".jpg", ".jpeg", ".png")):
                    out.append(p)
        return sorted(out)
    except OSError:
        return []


def _seed_dp_photos():
    """Seed bundled AI portraits (assets/dp_seed/<gender>/) into
    DATA_DIR/dp_photos/<gender>/ at startup. Copies EVERY bundled file
    whose filename is NOT already present in the target folder — never
    overwrites or deletes existing/admin photos. Missing assets folder
    (e.g. old image) -> skip silently with one warning."""
    try:
        for gender in ("boy", "girl"):
            dest = os.path.join(DP_PHOTOS_DIR, gender)
            os.makedirs(dest, exist_ok=True)
            src = os.path.join(DP_SEED_DIR, gender)
            if not os.path.isdir(src):
                logging.warning(f"[DP] seed folder missing: {src}")
                continue
            existing = set(os.listdir(dest))
            n = 0
            for f in sorted(os.listdir(src)):
                if not f.lower().endswith((".jpg", ".jpeg", ".png")):
                    continue
                if f in existing:
                    continue
                shutil.copyfile(os.path.join(src, f), os.path.join(dest, f))
                n += 1
            if n:
                logging.info(f"[DP] seeded {n} {gender} photos")
    except Exception:
        logging.exception("[DP] seed failed")


# ─── BULK PROFILE RUN (NAME / BIO / DP — SPACED OUT, FLOOD-SAFE) ───────────
_bulk_busy = False


async def _bulk_profile_run(chat_id, ctx, title, worker):
    """worker(phone, client, info, idx) → new display name or None.
    2s gap between accounts; FloodWait → wait once + retry, else skip.
    Returns (ok, fails). Edits a progress message."""
    accs = load_accounts()
    phones = list(accs.keys())
    total = len(phones)
    msg = await ctx.bot.send_message(
        chat_id,
        f"✦ {_b(title)}\n{DIV}\n  〇 0/{total}"
    )
    ok = 0
    fails = []
    names_changed = {}
    for idx, phone in enumerate(phones):
        info = accs.get(phone)
        if not info:
            continue
        try:
            client = await get_client(phone, info)
            new_name = await worker(phone, client, info, idx)
            if new_name:
                names_changed[phone] = new_name
            ok += 1
        except FloodWaitError as e:
            wait = min(int(getattr(e, "seconds", 30) or 30), 180)
            try:
                await asyncio.sleep(wait)
                client = await get_client(phone, info)
                new_name = await worker(phone, client, info, idx)
                if new_name:
                    names_changed[phone] = new_name
                ok += 1
            except Exception as ex:
                fails.append(f"{phone}: {type(ex).__name__}")
        except Exception as ex:
            fails.append(f"{phone}: {type(ex).__name__}")
        finally:
            if phone not in live_state:
                await _drop_client(phone)
        done_n = idx + 1
        if done_n % 5 == 0 or done_n == total:
            try:
                await msg.edit_text(
                    f"✦ {_b(title)}\n{DIV}\n  〇 {done_n}/{total}\n  ❀ {ok}  |  ✙ {len(fails)}"
                )
            except Exception:
                pass
        if done_n < total:
            await asyncio.sleep(2.0)
    if names_changed:
        accs = load_accounts()
        for ph, nm in names_changed.items():
            if ph in accs:
                accs[ph]["name"] = nm
        save_accounts(accs)
    return ok, fails


async def _bulk_run_guarded(chat_id, ctx, title, worker):
    """One bulk run at a time. Runs in background; reports when done."""
    global _bulk_busy
    if _bulk_busy:
        await ctx.bot.send_message(chat_id, "⌖ Busy — wait for the current run.")
        return
    _bulk_busy = True
    try:
        ok, fails = await _bulk_profile_run(chat_id, ctx, title, worker)
        lines = [
            f"❀ {_b(title)} — {_b('Done')}",
            DIV,
            f"  ❀ {_b('OK')} » {ok}",
            f"  ✙ {_b('Failed')} » {len(fails)}",
        ]
        for f in fails[:5]:
            lines.append(f"• {f}")
        await ctx.bot.send_message(chat_id, "\n".join(lines))
    except Exception as e:
        logging.exception("[BULK] run failed")
        try:
            await ctx.bot.send_message(chat_id, f"✙ Bulk run failed: {e}")
        except Exception:
            pass
    finally:
        _bulk_busy = False


# ─── DM LISTENERS (AI CHAT + DM ALERT — INBOUND ONLY) ───────────────────────
_dm_handlers = {}         # phone -> handler
_dm_handler_clients = {}  # phone -> client object the handler is on
_dm_me_ids = {}           # phone -> own user id
_dm_listener_task = None
_ai_exchanges = {}        # "phone:sender_id" -> user message count


def _dm_listeners_on() -> bool:
    # DM Alert is always ON — listeners always run.
    return True


def _ensure_dm_listeners():
    global _dm_listener_task
    if not _dm_listeners_on():
        return
    if _dm_listener_task is None or _dm_listener_task.done():
        _dm_listener_task = asyncio.create_task(_dm_listener_loop())


def _stop_dm_listeners():
    global _dm_listener_task
    if _dm_listener_task and not _dm_listener_task.done():
        _dm_listener_task.cancel()
    _dm_listener_task = None


async def _dm_listener_loop():
    logging.info("[DM] listener loop started")
    try:
        while _dm_listeners_on():
            accs = load_accounts()
            for phone, info in list(accs.items()):
                if not _dm_listeners_on():
                    break
                try:
                    client = await get_client(phone, info)
                except Exception as e:
                    logging.warning(f"[DM] connect failed {phone}: {e}")
                    continue
                if _dm_handler_clients.get(phone) is not client:
                    old_client = _dm_handler_clients.pop(phone, None)
                    old_h = _dm_handlers.pop(phone, None)
                    if old_client is not None and old_h is not None:
                        try:
                            old_client.remove_event_handler(old_h)
                        except Exception:
                            pass
                    try:
                        me = await client.get_me()
                        if me is not None:
                            _dm_me_ids[phone] = me.id
                    except Exception:
                        pass
                    handler = _make_dm_handler(phone, client)
                    try:
                        client.add_event_handler(handler, events.NewMessage(incoming=True))
                        _dm_handlers[phone] = handler
                        _dm_handler_clients[phone] = client
                    except Exception as e:
                        logging.warning(f"[DM] attach failed {phone}: {e}")
                await asyncio.sleep(1.5)
            await asyncio.sleep(30)
    except asyncio.CancelledError:
        logging.info("[DM] listener loop stopped")
        raise
    except Exception:
        logging.exception("[DM] listener loop error")


def _make_dm_handler(phone, client):
    async def handler(event):
        try:
            if not event.is_private:
                return
            sender = await event.get_sender()
            if sender is None or getattr(sender, "bot", False):
                return
            sid = getattr(sender, "id", None)
            if not sid or sid < 1000 or sid == 777000:
                return
            me_id = _dm_me_ids.get(phone)
            if me_id and sid == me_id:
                return
            text = (event.raw_text or "").strip()
            if not text:
                return
            asyncio.create_task(_handle_dm(phone, client, sid, sender, text))
        except Exception:
            logging.exception(f"[DM] handler error for {phone}")
    return handler


async def _handle_dm(phone, client, sid, sender, text):
    """DM Alert notice + AI Chat reply for one incoming DM. Never initiates."""
    try:
        if _bot_app_ref is not None:
            targets = _dm_alert_targets()
            name = f"{getattr(sender, 'first_name', '') or ''} {getattr(sender, 'last_name', '') or ''}".strip() or str(sid)
            uname = getattr(sender, "username", "") or ""
            who = f"{name} (@{uname})" if uname else name
            live_tag = f"\n  ▸ {_b('Live')} » {_b('Yes')}" if sid in _load_live_participant_ids() else ""
            note = (
                f"✦ {_b('DM Alert')}\n{DIV}\n"
                f"  ▸ {who}\n"
                f"  ▸ {_b('ID')} » <code>{sid}</code>\n"
                f"  ▸ {_b('To')} » {phone}\n"
                f"  ▸ {_b('Msg')} » {_h(text[:80])}{live_tag}"
            )
            for tid in targets:
                try:
                    await _bot_app_ref.bot.send_message(tid, note, parse_mode="HTML")
                except Exception:
                    pass
    except Exception:
        logging.exception("[DM] alert failed")
    try:
        cfg = load_ai_chat()
        if not cfg.get("enabled"):
            return
        key = f"{phone}:{sid}"
        count = _ai_exchanges.get(key, 0) + 1
        _ai_exchanges[key] = count
        pitched = cfg.get("pitched") or {}
        live_link = (cfg.get("live_link") or "").strip()
        channel_link = (cfg.get("channel_link") or "").strip()
        lang = "bn" if _is_bengali(text) else "en"
        if count >= 3 and key not in pitched and live_link and channel_link:
            await asyncio.sleep(random.uniform(2, 6))
            try:
                await client.send_message(sid, ai_pitch_text(live_link, channel_link, lang))
                pitched[key] = True
                cfg["pitched"] = pitched
                save_ai_chat(cfg)
                logging.info(f"[AI-CHAT] pitch sent {phone}->{sid}")
                logging.info(f"[AI-CHAT] pitch sent {phone}->{sid}")
            except Exception as e:
                logging.warning(f"[AI-CHAT] pitch failed {phone}->{sid}: {e}")
            return
        reply, want_pitch = await _ai_reply_groq_first(
            text, phone, sid, (load_accounts().get(phone) or {}).get("name", "")
        )
        await asyncio.sleep(random.uniform(2, 6))
        if want_pitch:
            if key not in pitched and live_link and channel_link:
                try:
                    await client.send_message(sid, ai_pitch_text(live_link, channel_link, lang))
                    pitched[key] = True
                    cfg["pitched"] = pitched
                    save_ai_chat(cfg)
                except Exception as e:
                    logging.warning(f"[AI-CHAT] pitch failed {phone}->{sid}: {e}")
            return
        if reply:
            try:
                await client.send_message(sid, reply)
            except Exception as e:
                logging.warning(f"[AI-CHAT] reply failed {phone}->{sid}: {e}")
    except Exception:
        logging.exception("[DM] AI chat failed")


# ─── V3 PANELS & CALLBACKS ──────────────────────────────────────────────────
async def _edit_accounts_page(q):
    accs = load_accounts()
    if not accs:
        await q.edit_message_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return
    text, markup = _build_accounts_page(accs, 1)
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass


async def v3_back_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await _edit_accounts_page(q)
    return MAIN_MENU


def _back_row():
    return [Btn(f"⟬ {_b('Back')}", callback_data="v3_back")]


# ── AI CHAT PANEL ──
def _aichat_panel():
    cfg = load_ai_chat()
    on = bool(cfg.get("enabled"))
    live = cfg.get("live_link") or "—"
    chan = cfg.get("channel_link") or "—"
    text = (
        f"✦ {_b('AI Chat')}\n{DIV}\n"
        f"  ▸ {_b('Status')} » {_b('ON') if on else _b('OFF')}\n"
        f"  ▸ {_b('Live')} » {live}\n"
        f"  ▸ {_b('Channel')} » {chan}\n"
        f"{DIV}\n"
        f"Replies to incoming DMs only."
    )
    markup = InlineKeyboardMarkup([
        [Btn(f"✦ {_b('Turn OFF') if on else _b('Turn ON')}", callback_data="aichat_toggle", style="primary")],
        [Btn(f"▸ {_b('Set Live Link')}", callback_data="aichat_setlive", style="primary"),
         Btn(f"▸ {_b('Set Channel Link')}", callback_data="aichat_setchan", style="primary")],
        _back_row(),
    ])
    return text, markup


async def aichat_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _aichat_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def aichat_toggle_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    cfg = load_ai_chat()
    cfg["enabled"] = not cfg.get("enabled")
    save_ai_chat(cfg)
    if cfg["enabled"]:
        _ensure_dm_listeners()
    text, markup = _aichat_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def aichat_setlive_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('AI Chat')} — {_b('Live Link')}\n{DIV}\n"
        f"Send live link ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_AICHAT_LIVE


async def aichat_setchan_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('AI Chat')} — {_b('Channel Link')}\n{DIV}\n"
        f"Send channel link ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_AICHAT_CHANNEL


async def got_aichat_live(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    if not _valid_link(raw):
        await update.message.reply_text("⌖ Send a valid link, or /cancel.")
        return WAIT_AICHAT_LIVE
    cfg = load_ai_chat()
    cfg["live_link"] = raw
    save_ai_chat(cfg)
    await update.message.reply_text(
        f"✦ {_b('AI Chat')} — {_b('Channel Link')}\n{DIV}\n"
        f"Send channel link ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_AICHAT_CHANNEL


async def got_aichat_channel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    if not _valid_link(raw):
        await update.message.reply_text("⌖ Send a valid link, or /cancel.")
        return WAIT_AICHAT_CHANNEL
    cfg = load_ai_chat()
    cfg["channel_link"] = raw
    save_ai_chat(cfg)
    text, markup = _aichat_panel()
    await update.message.reply_text(text, reply_markup=markup)
    return MAIN_MENU


# ── CUSTOM NAME PANELS ──
def _customname_panel():
    n = len(load_accounts())
    text = (
        f"✦ {_b('Custom Name')}\n{DIV}\n"
        f"  ▸ {_b('Accounts')} » {n}\n"
        f"{DIV}\n"
        f"Pick one ▸"
    )
    markup = InlineKeyboardMarkup([
        [Btn(f"✦ {_b('Random')}", callback_data="cn_random", style="primary"),
         Btn(f"✦ {_b('Custom')}", callback_data="cn_custom", style="primary")],
        _back_row(),
    ])
    return text, markup


def _cn_custom_panel():
    n = len(load_accounts())
    text = (
        f"✦ {_b('Custom Name')}\n{DIV}\n"
        f"  ▸ {_b('Accounts')} » {n}\n"
        f"{DIV}\n"
        f"Pick one ▸"
    )
    markup = InlineKeyboardMarkup([
        [Btn(f"▸ {_b('Your Custom Name')}", callback_data="cn_your", style="primary")],
        [Btn(f"▸ {_b('Last Custom Name')}", callback_data="cn_last", style="primary")],
        _back_row(),
    ])
    return text, markup


def _cn_last_panel():
    text = (
        f"✦ {_b('Last Custom Name')}\n{DIV}\n"
        f"Append text to first or last part ▸"
    )
    markup = InlineKeyboardMarkup([
        [Btn(f"▸ {_b('Last')}", callback_data="cn_append_last", style="primary"),
         Btn(f"▸ {_b('First')}", callback_data="cn_append_first", style="primary")],
        [Btn(f"✙ {_b('All Clear')}", callback_data="cn_clear", style="danger")],
        _back_row(),
    ])
    return text, markup


async def customname_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _customname_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def cn_custom_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _cn_custom_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def cn_last_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _cn_last_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def cn_random_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    n = len(load_accounts())
    if n == 0:
        await q.edit_message_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    await q.edit_message_text(
        f"✦ {_b('Random Name')}\n{DIV}\n"
        f"  ▸ {_b('Accounts')} » {n}\n"
        f"{DIV}\n"
        f"Apply random names to all?",
        reply_markup=InlineKeyboardMarkup([
            [Btn(f"❀ {_b('Yes, Apply')}", callback_data="cn_random_go", style="success"),
             Btn(f"✙ {_b('Cancel')}", callback_data="v3_back", style="danger")],
        ])
    )
    return MAIN_MENU


async def cn_random_go_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    accs = load_accounts()
    if not accs:
        await q.edit_message_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    phones = list(accs.keys())
    names = _random_names(len(accs), phones)
    targets = {}
    for ph, nm in zip(phones, names):
        f, l = _split_name(nm)
        targets[ph] = (f, l)
    photos = _dp_photo_list()

    async def worker(phone, client, info, idx):
        f, l = targets[phone]
        await client(UpdateProfileRequest(first_name=f, last_name=l))
        if photos:
            photo = random.choice(photos)
            try:
                up = await client.upload_file(photo)
                await client(UploadProfilePhotoRequest(file=up))
            except Exception as e:
                logging.warning(f"[DP] random dp failed {phone}: {e}")
        return _join_name(f, l)

    chat_id = q.message.chat_id
    await ctx.bot.send_message(chat_id, f"〇 {_b('Random Name')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "Random Name", worker))
    return MAIN_MENU


async def cn_your_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('Your Custom Name')}\n{DIV}\n"
        f"Send first names (one per line) ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_CN_FIRST


async def got_cn_first(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    firsts = _parse_lines(raw)
    if not firsts:
        await update.message.reply_text("⌖ Send at least one name, or /cancel.")
        return WAIT_CN_FIRST
    ctx.user_data["cn_firsts"] = firsts
    await update.message.reply_text(
        f"✦ {_b('Your Custom Name')}\n{DIV}\n"
        f"  ▸ {_b('First')} » {len(firsts)}\n\n"
        f"Send last names (one per line) ▸"
    )
    return WAIT_CN_LAST


async def got_cn_last(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    lasts = _parse_lines(raw)
    if not lasts:
        await update.message.reply_text("⌖ Send at least one name, or /cancel.")
        return WAIT_CN_LAST
    firsts = ctx.user_data.pop("cn_firsts", [])
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    names = _cycle_names(firsts, lasts, len(accs))
    phones = list(accs.keys())
    targets = {}
    for ph, nm in zip(phones, names):
        f, l = _split_name(nm)
        targets[ph] = (f, l)

    async def worker(phone, client, info, idx):
        f, l = targets[phone]
        await client(UpdateProfileRequest(first_name=f, last_name=l))
        return _join_name(f, l)

    chat_id = update.effective_chat.id
    await update.message.reply_text(f"〇 {_b('Custom Name')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "Custom Name", worker))
    return MAIN_MENU


async def cn_append_last_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    ctx.user_data["cn_part"] = "last"
    await q.edit_message_text(
        f"✦ {_b('Last Custom Name')} — {_b('Last')}\n{DIV}\n"
        f"Send text to append ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_CN_APPEND


async def cn_append_first_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    ctx.user_data["cn_part"] = "first"
    await q.edit_message_text(
        f"✦ {_b('Last Custom Name')} — {_b('First')}\n{DIV}\n"
        f"Send text to append ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_CN_APPEND


async def got_cn_append(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    if not raw or len(raw) > 64:
        await update.message.reply_text("⌖ Send short text (max 64), or /cancel.")
        return WAIT_CN_APPEND
    part = ctx.user_data.pop("cn_part", "last")
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    cn = load_custom_name()
    backups = cn.get("backups") or {}
    suffix = cn.get("suffix") or {}
    targets = {}
    for ph, info in accs.items():
        cur = info.get("name") or ph
        if ph not in backups:
            backups[ph] = cur
        suffix[ph] = {"part": part, "text": raw}
        targets[ph] = _append_name_part(cur, part, raw)
    cn["backups"] = backups
    cn["suffix"] = suffix
    save_custom_name(cn)

    async def worker(phone, client, info, idx):
        f, l = _split_name(targets[phone])
        await client(UpdateProfileRequest(first_name=f, last_name=l))
        return targets[phone]

    chat_id = update.effective_chat.id
    await update.message.reply_text(f"〇 {_b('Last Custom Name')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "Last Custom Name", worker))
    return MAIN_MENU


async def cn_clear_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    cn = load_custom_name()
    backups = cn.get("backups") or {}
    accs = load_accounts()
    targets = {ph: name for ph, name in backups.items() if ph in accs}
    if not targets:
        await q.answer("Nothing to clear.", show_alert=True)
        return MAIN_MENU
    cn["backups"] = {}
    cn["suffix"] = {}
    save_custom_name(cn)

    async def worker(phone, client, info, idx):
        f, l = _split_name(targets[phone])
        await client(UpdateProfileRequest(first_name=f, last_name=l))
        return targets[phone]

    chat_id = q.message.chat_id
    await ctx.bot.send_message(chat_id, f"〇 {_b('All Clear')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "All Clear", worker))
    return MAIN_MENU


# ── AUTO BIO ──
async def autobio_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('Auto Bio')}\n{DIV}\n"
        f"Send bio (one line) or list (one per line) ▸\n\n"
        f"Send 'default' for built-in natural bios ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_BIO


async def got_bio(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    # "default" -> built-in natural bios, gender-aware per account.
    # The admin's saved custom list is left untouched.
    if raw.lower() == "default":
        bios = None
    else:
        bios = _parse_lines(raw)
        if not bios:
            await update.message.reply_text("⌖ Send at least one bio, or /cancel.")
            return WAIT_BIO
        save_auto_bio({"bios": bios})
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU

    async def worker(phone, client, info, idx):
        await client(UpdateProfileRequest(about=_pick_bio_for_account(phone, idx, bios)))
        return None

    chat_id = update.effective_chat.id
    await update.message.reply_text(f"〇 {_b('Auto Bio')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "Auto Bio", worker))
    return MAIN_MENU


# ── AUTO DP ──
def _autodp_panel():
    n = len(_dp_photo_list())
    text = (
        f"✦ {_b('Auto DP')}\n{DIV}\n"
        f"  ▸ {_b('Photos')} » {n}\n"
        f"{DIV}\n"
        f"Send photos, or apply stored ▸"
    )
    markup = InlineKeyboardMarkup([
        [Btn(f"▸ {_b('Send Photos')}", callback_data="autodp_send", style="primary"),
         Btn(f"▸ {_b('Apply Stored')}", callback_data="autodp_apply", style="primary")],
        [Btn(f"▸ {_b('All')}", callback_data="autodp_all", style="primary")],
        _back_row(),
    ])
    return text, markup


async def autodp_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _autodp_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return MAIN_MENU


async def autodp_send_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('Auto DP')}\n{DIV}\n"
        f"Send photos ▸\n"
        f"Tap Done when finished.\n\n"
        f"Send /cancel to go back.",
        reply_markup=InlineKeyboardMarkup([
            [Btn(f"❀ {_b('Done')}", callback_data="autodp_done", style="success")]
        ])
    )
    return WAIT_DP


async def got_dp_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    try:
        os.makedirs(DP_PHOTOS_DIR, exist_ok=True)
        n = len(_dp_photo_list()) + 1
        path = os.path.join(DP_PHOTOS_DIR, f"dp_{int(time.time())}_{n}.jpg")
        tg_file = await update.message.photo[-1].get_file()
        await tg_file.download_to_drive(path)
        total = len(_dp_photo_list())
        ctx.user_data["dp_pending"] = path
        await update.message.reply_text(
            f"❀ {_b('Photo Saved')} » {total}\n"
            f"Boy or Girl ▸",
            reply_markup=InlineKeyboardMarkup([
                [Btn(f"▸ {_b('Boy')}", callback_data="autodp_gender:boy", style="primary"),
                 Btn(f"▸ {_b('Girl')}", callback_data="autodp_gender:girl", style="primary")],
                [Btn(f"❀ {_b('Done')}", callback_data="autodp_done", style="success")]
            ])
        )
    except Exception as e:
        logging.exception("[DP] save failed")
        await update.message.reply_text(f"✙ Photo save failed: {e}")
    return WAIT_DP


async def autodp_gender_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    gender = (q.data or "").split(":", 1)[1] if ":" in (q.data or "") else ""
    path = ctx.user_data.pop("dp_pending", None)
    if gender in ("boy", "girl") and path and os.path.isfile(path):
        try:
            dest_dir = os.path.join(DP_PHOTOS_DIR, gender)
            os.makedirs(dest_dir, exist_ok=True)
            os.replace(path, os.path.join(dest_dir, os.path.basename(path)))
            await q.edit_message_text(f"❀ {_b('Photo Saved')} » {_b(gender.capitalize())}")
        except Exception as e:
            logging.exception("[DP] gender move failed")
            await q.edit_message_text(f"✙ Photo move failed: {e}")
    else:
        await q.edit_message_text(f"⌖ {_b('No Photo')} ▸")
    return WAIT_DP


async def got_dp_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    if raw.lower() == "done":
        await _apply_dp(update.effective_chat.id, ctx)
        return MAIN_MENU
    await update.message.reply_text("⌖ Send a photo, or 'done'.")
    return WAIT_DP


async def _apply_dp(chat_id, ctx, mode="cycle"):
    photos = _dp_photo_list()
    if not photos:
        await ctx.bot.send_message(
            chat_id,
            f"✦ {_b('Auto DP')}\n{DIV}\n"
            f"  ▸ {_b('Photos')} » 0\n"
            f"{DIV}\n"
            f"Send photos first ▸"
        )
        return
    if not load_accounts():
        await ctx.bot.send_message(chat_id, "◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return

    async def worker(phone, client, info, idx):
        photo = random.choice(photos) if mode == "random" else photos[idx % len(photos)]
        up = await client.upload_file(photo)
        await client(UploadProfilePhotoRequest(file=up))
        # Auto matching name from the photo's gender (same profile-update call
        # the Custom Name worker uses). Untagged photos -> combined pool.
        if "/boy/" in photo:
            gender = "boy"
        elif "/girl/" in photo:
            gender = "girl"
        else:
            gender = None
        if gender == "girl":
            pool = REAL_NAMES_GIRL
        elif gender == "boy":
            pool = REAL_NAMES_BOY
        else:
            pool = REAL_NAMES_BOY + REAL_NAMES_GIRL
        f, l = _split_name(random.choice(pool))
        try:
            await client(UpdateProfileRequest(first_name=f, last_name=l))
        except Exception as e:
            logging.warning(f"[DP] name failed {phone}: {e}")
            return None
        if gender:
            try:
                g = load_dp_gender()
                g[phone] = gender
                save_dp_gender(g)
            except Exception:
                pass
        return _join_name(f, l)

    await ctx.bot.send_message(chat_id, f"〇 {_b('Auto DP')} — {_b('Started')} ▸")
    asyncio.create_task(_bulk_run_guarded(chat_id, ctx, "Auto DP", worker))


async def autodp_apply_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await _apply_dp(q.message.chat_id, ctx)
    return MAIN_MENU


async def autodp_all_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """All: every account gets a new DP at once (rotation through the pool)."""
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await _apply_dp(q.message.chat_id, ctx, mode="all")
    return MAIN_MENU


# ── DM ALERT ──
def _dmalert_panel():
    d = load_dm_alert()
    ids = d.get("admins") or []
    owners_n = 1 + len(admins.get("owners") or [])
    text = (
        f"✦ {_b('DM Alert')}\n{DIV}\n"
        f"  ▸ {_b('Status')} » {_b('Always ON')}\n"
        f"  ▸ {_b('Owners')} » {owners_n}\n"
        f"  ▸ {_b('Extra')} » {len(ids)}\n"
        f"{DIV}\n"
        f"Send IDs (one per line) ▸\n"
        f"'owners' = owners only."
    )
    markup = InlineKeyboardMarkup([
        _back_row(),
    ])
    return text, markup


async def dmalert_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    text, markup = _dmalert_panel()
    try:
        await q.edit_message_text(text, reply_markup=markup)
    except Exception:
        pass
    return WAIT_DMALERT


async def got_dm_alert(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    d = load_dm_alert()
    low = raw.lower()
    if low == "owners":
        d["enabled"] = True
        d["admins"] = []
        save_dm_alert(d)
        _ensure_dm_listeners()
        text, markup = _dmalert_panel()
        await update.message.reply_text(text, reply_markup=markup)
        return MAIN_MENU
    ids = []
    for line in raw.splitlines():
        t = line.strip().lstrip("@")
        if not t:
            continue
        if t.isdigit():
            ids.append(int(t))
    if not ids:
        await update.message.reply_text("⌖ Send numeric IDs, or 'owners'.")
        return WAIT_DMALERT
    d["enabled"] = True
    d["admins"] = sorted(set(ids))
    save_dm_alert(d)
    _ensure_dm_listeners()
    text, markup = _dmalert_panel()
    await update.message.reply_text(text, reply_markup=markup)
    return MAIN_MENU


# ── USER SCAN ──
async def userscan_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin_user(q.from_user.id):
        await q.answer("✙ Owner/admin only!", show_alert=True)
        return MAIN_MENU
    await q.answer()
    await q.edit_message_text(
        f"✦ {_b('User Scan')}\n{DIV}\n"
        f"Send live link ▸\n\n"
        f"Send /cancel to go back."
    )
    return WAIT_SCAN_LINK


async def got_scan_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    if re.match(_MENU_BUTTON_REGEX, raw):
        return await menu_handler(update, ctx)
    if not _valid_link(raw):
        await update.message.reply_text("⌖ Send a valid link, or /cancel.")
        return WAIT_SCAN_LINK
    chat_id = update.effective_chat.id
    accs = load_accounts()
    if not accs:
        await update.message.reply_text("◉ 𝐍𝐨 𝐚𝐜𝐜𝐨𝐮𝐧𝐭𝐬 𝐲𝐞𝐭.")
        return MAIN_MENU
    phone = next((ph for ph in accs if ph not in live_state), None)
    if phone is None:
        await update.message.reply_text("⌖ All accounts in live. Leave first.")
        return MAIN_MENU
    await update.message.reply_text(f"⌖ {_b('User Scan')} — {_b('Scanning')} ▸")
    asyncio.create_task(_run_user_scan(chat_id, ctx, phone, raw))
    return MAIN_MENU


async def _run_user_scan(chat_id, ctx, phone, link):
    try:
        info = load_accounts().get(phone)
        if not info:
            await ctx.bot.send_message(chat_id, "⌖ Account not found.")
            return
        client = await get_client(phone, info)
        entity = await _resolve_and_join(client, link)
        if entity is None:
            await _drop_client(phone)
            await ctx.bot.send_message(chat_id, "⌖ Could not resolve link.")
            return
        call = await _fetch_active_call(client, entity)
        if call is None:
            await _drop_client(phone)
            await ctx.bot.send_message(chat_id, "⌖ No active live found.")
            return
        me = await client.get_me()
        engine = await _get_engine(phone, client)
        vchat = get_peer_id(entity)
        await _engine_join_listener(phone, engine, vchat, call, me, client)
        await asyncio.sleep(3)
        result = await client(GetGroupCallRequest(call=call, limit=10000))
        users_by_id = {u.id: u for u in (result.users or [])}
        found = _extract_scan_users(
            result.participants or [], users_by_id, me.id if me else None
        )
        try:
            await engine.leave_call(vchat)
        except Exception:
            pass
        await _teardown_account(phone)
        if found:
            try:
                _atomic_json_write(LIVE_PARTICIPANTS_FILE, {
                    "live_link": link,
                    "time": int(time.time()),
                    "ids": [u["id"] for u in found],
                })
            except Exception:
                logging.exception("[SCAN] save participants failed")
        if not found:
            await ctx.bot.send_message(
                chat_id,
                f"✦ {_b('User Scan')}\n{DIV}\n  ▸ {_b('Found')} » 0"
            )
            return
        cap = 100
        shown = found[:cap]
        await ctx.bot.send_message(
            chat_id,
            f"✦ {_b('User Scan')}\n{DIV}\n  ▸ {_b('Found')} » {len(found)}"
        )
        for u in shown:
            who = u["name"] or str(u["id"])
            uname = f" (@{u['username']})" if u["username"] else ""
            await ctx.bot.send_message(
                chat_id,
                f"▸ {_b('ID')} » <code>{u['id']}</code>\n  ▸ {who}{uname}",
                parse_mode="HTML",
            )
            await asyncio.sleep(0.5)
        if len(found) > cap:
            await ctx.bot.send_message(chat_id, f"▸ ...and {len(found) - cap} more.")
    except Exception as e:
        logging.exception("[SCAN] failed")
        try:
            await _teardown_account(phone)
        except Exception:
            pass
        try:
            await ctx.bot.send_message(chat_id, f"✙ Scan failed: {type(e).__name__}")
        except Exception:
            pass


# ─── MAIN ──────────────────────────────────────────────────────────────────────
async def main():
    global _bot_app_ref
    health_runner = await start_health_server()

    app = Application.builder().token(BOT_TOKEN).build()
    _bot_app_ref = app

    conv_callbacks = [
        CallbackQueryHandler(accounts_page_cb, pattern=r"^acc_page:\d+$"),
        CallbackQueryHandler(proxy_menu_cb,    pattern=r"^proxy_menu:"),
        CallbackQueryHandler(proxy_set_cb,     pattern=r"^proxy_set:"),
        CallbackQueryHandler(proxy_clear_cb,   pattern=r"^proxy_clear:"),
        CallbackQueryHandler(live_replace_cb,  pattern=r"^live_replace$"),
        CallbackQueryHandler(live_add_more_cb, pattern=r"^live_add_more$"),
        CallbackQueryHandler(aichat_cb,          pattern=r"^aichat$"),
        CallbackQueryHandler(aichat_toggle_cb,   pattern=r"^aichat_toggle$"),
        CallbackQueryHandler(aichat_setlive_cb,  pattern=r"^aichat_setlive$"),
        CallbackQueryHandler(aichat_setchan_cb,  pattern=r"^aichat_setchan$"),
        CallbackQueryHandler(customname_cb,      pattern=r"^customname$"),
        CallbackQueryHandler(cn_custom_cb,       pattern=r"^cn_custom$"),
        CallbackQueryHandler(cn_last_cb,         pattern=r"^cn_last$"),
        CallbackQueryHandler(cn_random_cb,       pattern=r"^cn_random$"),
        CallbackQueryHandler(cn_random_go_cb,    pattern=r"^cn_random_go$"),
        CallbackQueryHandler(cn_your_cb,         pattern=r"^cn_your$"),
        CallbackQueryHandler(cn_append_last_cb,  pattern=r"^cn_append_last$"),
        CallbackQueryHandler(cn_append_first_cb, pattern=r"^cn_append_first$"),
        CallbackQueryHandler(cn_clear_cb,        pattern=r"^cn_clear$"),
        CallbackQueryHandler(autobio_cb,         pattern=r"^autobio$"),
        CallbackQueryHandler(autodp_cb,          pattern=r"^autodp$"),
        CallbackQueryHandler(autodp_send_cb,     pattern=r"^autodp_send$"),
        CallbackQueryHandler(autodp_apply_cb,    pattern=r"^autodp_apply$"),
        CallbackQueryHandler(autodp_all_cb,      pattern=r"^autodp_all$"),
        CallbackQueryHandler(dmalert_cb,         pattern=r"^dmalert$"),
        CallbackQueryHandler(userscan_cb,        pattern=r"^userscan$"),
        CallbackQueryHandler(v3_back_cb,         pattern=r"^v3_back$"),
    ]

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            MessageHandler(filters.Regex(_MENU_BUTTON_REGEX) & ~filters.COMMAND, menu_handler),
            *conv_callbacks,
        ],
        states={
            MAIN_MENU: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler),
                *conv_callbacks,
            ],
            WAIT_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_phone)],
            WAIT_CODE:  [MessageHandler(filters.TEXT & ~filters.COMMAND, got_code)],
            WAIT_2FA:   [MessageHandler(filters.TEXT & ~filters.COMMAND, got_2fa)],
            WAIT_LINK:  [MessageHandler(filters.TEXT & ~filters.COMMAND, got_link)],
            WAIT_COUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_count),
                CallbackQueryHandler(got_count_cb,   pattern=r"^join_cnt:\d+$"),
                CallbackQueryHandler(cancel_join_cb, pattern=r"^cancel_join$"),
            ],
            WAIT_IMPORT: [
                MessageHandler(filters.Document.ALL & ~filters.COMMAND, got_import_file),
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_import_file),
            ],
            WAIT_PROXY: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_proxy)],
            WAIT_AICHAT_LIVE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_aichat_live),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_AICHAT_CHANNEL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_aichat_channel),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_CN_FIRST: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_cn_first),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_CN_LAST: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_cn_last),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_CN_APPEND: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_cn_append),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_BIO: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_bio),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_DMALERT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_dm_alert),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_DP: [
                MessageHandler(filters.PHOTO & ~filters.COMMAND, got_dp_photo),
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_dp_text),
                CallbackQueryHandler(autodp_apply_cb, pattern=r"^autodp_done$"),
                CallbackQueryHandler(autodp_gender_cb, pattern=r"^autodp_gender:"),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
            WAIT_SCAN_LINK: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_scan_link),
                CallbackQueryHandler(v3_back_cb, pattern=r"^v3_back$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(remove_cb,             pattern=r"^remove:"))
    app.add_handler(CallbackQueryHandler(remove_all_cb,         pattern=r"^remove_all$"))
    app.add_handler(CallbackQueryHandler(confirm_remove_cb,     pattern=r"^confirm_remove:"))
    app.add_handler(CallbackQueryHandler(confirm_remove_all_cb, pattern=r"^confirm_remove_all$"))
    app.add_handler(CallbackQueryHandler(cancel_remove_cb,      pattern=r"^cancel_remove$"))
    app.add_handler(CallbackQueryHandler(remove_dead_cb,        pattern=r"^remove_dead$"))
    app.add_handler(CallbackQueryHandler(status_refresh_cb,     pattern=r"^status_refresh$"))
    app.add_handler(CallbackQueryHandler(dash_leave_cb,         pattern=r"^dash_leave$"))
    app.add_handler(CallbackQueryHandler(quick_export_cb,       pattern=r"^quick_export$"))
    app.add_handler(CallbackQueryHandler(noop_cb,               pattern=r"^noop$"))
    app.add_handler(CommandHandler("add",      cmd_add))
    app.add_handler(CommandHandler("addowner", cmd_addowner))
    app.add_handler(CommandHandler("rmowner",  cmd_rmowner))
    app.add_handler(CommandHandler("rm",       cmd_rm))
    app.add_handler(CommandHandler("admins", cmd_admins))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_error_handler(global_error_handler)

    print(f"✦ Bot Lite starting... (DATA_DIR={DATA_DIR})")
    async with app:
        await app.bot.delete_webhook(drop_pending_updates=True)
        await asyncio.sleep(1)
        await app.start()
        await app.updater.start_polling(
            drop_pending_updates=True,
            allowed_updates=Update.ALL_TYPES,
        )
        _ensure_dm_listeners()
        _seed_dp_photos()
        print("❀ Bot Lite is running!")
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            _stop_global_watchdog()
            _stop_dm_listeners()
            for ph in list(live_state):
                await _teardown_account(ph)
            live_sessions.clear()
            for cl in list(pending_clients.values()) + list(active_clients.values()):
                try:
                    await cl.disconnect()
                except Exception:
                    pass
            pending_clients.clear()
            active_clients.clear()
            gc.collect()
            if app.updater and app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await health_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
