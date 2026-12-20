# Deployment refresh: restart Telegram bot after previous workflow runs were cancelled.
#!/usr/bin/env python3
"""Afshin VPN Manager: public Telegram accounts, shop and subscription dashboard."""
import json, os, time, urllib.parse, urllib.request, urllib.error, hashlib, secrets, hmac
from pathlib import Path
from datetime import datetime, timezone

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_ID = (os.environ.get("ADMIN_TELEGRAM_ID", "").strip() or os.environ.get("TELEGRAM_CHAT_ID", "").strip() or "279207339")
DB_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
DB_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}/"
BASE = "https://raw.githubusercontent.com/siamak950/afshin/master/"
OFFSET_FILE = Path("bot_offset.txt")
STATE_FILE = Path("bot_state.json")
BATCH_SIZE = 10
COOLDOWN_SECONDS = 600
try:
    USER_STATE = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
except Exception:
    USER_STATE = {}

def http_json(url, data=None, headers=None, method=None, timeout=35):
    body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:500]}") from exc

def api(method, data=None, timeout=35):
    result = http_json(API + method, data, {"Content-Type":"application/json"}, timeout=timeout)
    if not result.get("ok"):
        description = result.get("description", "unknown Telegram API error")
        code = result.get("error_code", "unknown")
        raise RuntimeError(f"Telegram API error {code} in {method}: {description}")
    return result["result"]

def db_ready():
    return bool(DB_URL and DB_KEY)

def log_event(user, event_type, details=None):
    """Best-effort activity logging; analytics must never interrupt bot service."""
    if not db_ready() or not user or not user.get("id"):
        return
    try:
        db("activity_logs", "POST", payload={
            "telegram_id": str(user["id"]),
            "event_type": str(event_type)[:80],
            "details": details or {}
        }, prefer="return=minimal")
    except Exception as exc:
        print(f"Activity log failed: {type(exc).__name__}: {exc}", flush=True)

def db_rpc(function_name,payload):
    if not db_ready(): raise RuntimeError("Supabase secrets are not configured")
    url=f"{DB_URL}/rest/v1/rpc/{function_name}"
    headers={"apikey":DB_KEY,"Authorization":f"Bearer {DB_KEY}","Content-Type":"application/json"}
    return http_json(url,payload,headers,method="POST")

def db(table, method="GET", params=None, payload=None, prefer=None):
    if not db_ready():
        raise RuntimeError("Supabase secrets are not configured")
    query = urllib.parse.urlencode(params or {}, doseq=True)
    url = f"{DB_URL}/rest/v1/{table}" + (f"?{query}" if query else "")
    headers = {"apikey":DB_KEY, "Authorization":f"Bearer {DB_KEY}", "Content-Type":"application/json"}
    if prefer: headers["Prefer"] = prefer
    return http_json(url, payload, headers, method=method)

def send(chat_id, text, markup=None):
    # Telegram text limit is 4096 characters.
    if len(text) > 3900:
        text = text[:3880] + "\n…"
    data = {"chat_id":chat_id, "text":text, "disable_web_page_preview":True}
    if markup: data["reply_markup"] = markup
    api("sendMessage", data)

def answer_callback(callback_id, text=""):
    api("answerCallbackQuery", {"callback_query_id":callback_id, "text":text})

def send_document(chat_id, filename, caption):
    url = BASE + urllib.parse.quote(filename)
    api("sendDocument", {"chat_id":chat_id, "document":url, "caption":caption})

def send_photo(chat_id, photo, caption=None, markup=None):
    data={"chat_id":chat_id,"photo":photo}
    if caption: data["caption"]=caption[:1000]
    if markup: data["reply_markup"]=markup
    api("sendPhoto",data)

def config_menu(chat):
    markup={"inline_keyboard":[[{"text":"📥 دریافت ۱۰ کانفیگ","callback_data":"get:configs"}]]}
    send(chat,"📥 با هر بار دریافت، ۱۰ کانفیگ برایت ارسال می‌شود. برای دریافت بسته بعدی باید ۱۰ دقیقه صبر کنی. فهرست اصلی هر ۸ ساعت به‌روزرسانی می‌شود.",markup)

def proxy_menu(chat):
    markup={"inline_keyboard":[
        [{"text":"🛰 دریافت ۱۰ پروکسی MTProto","callback_data":"get:mtproto"}],
        [{"text":"🔌 دریافت ۱۰ پروکسی SOCKS5","callback_data":"get:socks5"}]
    ]}
    send(chat,"🛰 یکی از انواع پروکسی را انتخاب کن. هر ۱۰ دقیقه می‌توانی یک بسته ۱۰تایی دریافت کنی. فهرست اصلی هر ۸ ساعت به‌روزرسانی می‌شود.",markup)
def save_user_state():
    STATE_FILE.write_text(json.dumps(USER_STATE, ensure_ascii=False, separators=(",",":")), encoding="utf-8")

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 240000).hex()
    return salt, digest

def verify_admin_password(password, salt, expected):
    _, actual = password_hash(password, salt)
    return hmac.compare_digest(actual, expected)

def is_primary_admin(chat):
    return str(chat) == str(ADMIN_ID)

def customer_authenticated(chat):
    if is_primary_admin(chat) or is_admin(chat):
        return True
    if not db_ready(): return False
    try:
        now = datetime.now(timezone.utc).isoformat()
        sessions = db("customer_sessions", params={"telegram_id":f"eq.{chat}","expires_at":f"gt.{now}","select":"telegram_id","limit":"1"})
        accounts = db("customer_accounts", params={"telegram_id":f"eq.{chat}","active":"eq.true","select":"telegram_id","limit":"1"}) if sessions else []
        return bool(sessions and accounts)
    except Exception as exc:
        print(f"Customer session check failed: {type(exc).__name__}: {exc}", flush=True)
        return False

def begin_customer_access(chat):
    markup={"inline_keyboard":[
        [{"text":"🔑 ورود مشتریان","callback_data":"customer:login"}],
        [{"text":"📝 ساخت حساب مشتری","callback_data":"customer:register"}]
    ]}
    send(chat,"🔐 برای استفاده از حساب، خریدها و کیف پول وارد شو یا حساب مشتری بساز.\n\nحساب جدید به همین شناسه تلگرام متصل می‌شود و سوابق قبلی‌ات حفظ خواهد شد.",markup)

def customer_registration_message(chat,text,message_id=None):
    state=USER_STATE.setdefault(str(chat),{})
    step=state.get("customer_register_step")
    if not step: return False
    if step=="username":
        username=text.strip().lower()
        if not (3<=len(username)<=32) or not all(ch.isascii() and (ch.isalnum() or ch=="_") for ch in username):
            send(chat,"نام کاربری معتبر نیست. فقط حروف انگلیسی، عدد و _ و بین ۳ تا ۳۲ کاراکتر مجاز است:")
            return True
        state["customer_register_username"]=username
        state["customer_register_step"]="password"
        save_user_state()
        send(chat,"حالا رمز عبور را بفرست (حداقل ۱۰ کاراکتر). پیام رمز برای حذف از چت تلاش می‌شود.")
        return True
    if message_id:
        try: api("deleteMessage",{"chat_id":chat,"message_id":message_id},timeout=10)
        except Exception: pass
    username=state.get("customer_register_username","")
    state.pop("customer_register_step",None); state.pop("customer_register_username",None); save_user_state()
    if len(text)<10 or len(text)>256:
        send(chat,"⛔ رمز باید بین ۱۰ تا ۲۵۶ کاراکتر باشد. دوباره ثبت‌نام را شروع کن.",menu()); return True
    try:
        existing=db("customer_accounts",params={"or":f"(username.eq.{username},telegram_id.eq.{chat})","select":"username,telegram_id","limit":"1"})
        if existing:
            send(chat,"⛔ برای این تلگرام قبلاً حساب ساخته شده یا نام کاربری متعلق به شخص دیگری است. از گزینه ورود استفاده کن.",menu())
            begin_customer_access(chat); return True
        salt,digest=password_hash(text)
        db("customer_accounts","POST",payload={"username":username,"telegram_id":str(chat),"password_salt":salt,"password_hash":digest,"active":True},prefer="return=minimal")
        expiry=datetime.fromtimestamp(time.time()+100*365*24*60*60,timezone.utc).isoformat()
        db("customer_sessions","POST",payload={"telegram_id":str(chat),"expires_at":expiry},prefer="resolution=merge-duplicates,return=minimal")
        USER_STATE.setdefault(str(chat),{}).pop("bot_logged_out",None); save_user_state()
        # Send a one-time celebration sticker after successful first-time registration.
        # Configure WELCOME_STICKER_FILE_ID with a Telegram sticker file_id in the host environment.
        sticker_id = os.environ.get("WELCOME_STICKER_FILE_ID", "").strip()
        if sticker_id:
            try:
                api("sendSticker", {"chat_id":chat, "sticker":sticker_id})
            except Exception as sticker_exc:
                print(f"Welcome sticker failed: {type(sticker_exc).__name__}: {sticker_exc}", flush=True)
                send(chat,"🎉🎊 ثبت‌نامت با موفقیت انجام شد! به خانواده AFSHIN خوش اومدی 🥳",menu())
        else:
            send(chat,"🎉🎊 ثبت‌نامت با موفقیت انجام شد! به خانواده AFSHIN خوش اومدی 🥳\n\nبرای فعال‌کردن استیکر جشن، مدیر باید شناسه استیکر را در تنظیمات ربات ثبت کند.",menu())
    except Exception as exc:
        print(f"Customer registration failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ ثبت‌نام انجام نشد. جدول‌های customer_accounts و customer_sessions را در Supabase ایجاد کن.",menu())
    return True

def customer_login_message(chat,text,message_id=None):
    state=USER_STATE.setdefault(str(chat),{})
    step=state.get("customer_login_step")
    if not step: return False
    if step=="username":
        username=text.strip().lower()
        if not username or len(username)>64:
            send(chat,"نام کاربری معتبر نیست. دوباره وارد کن:"); return True
        state["customer_login_username"]=username; state["customer_login_step"]="password"; save_user_state()
        send(chat,"حالا رمز عبور را وارد کن. پیام رمز برای حذف از چت تلاش می‌شود.")
        return True
    if message_id:
        try: api("deleteMessage",{"chat_id":chat,"message_id":message_id},timeout=10)
        except Exception: pass
    username=state.get("customer_login_username","")
    state.pop("customer_login_step",None); state.pop("customer_login_username",None)
    try:
        rows=db("customer_accounts",params={"username":f"eq.{username}","telegram_id":f"eq.{chat}","active":"eq.true","select":"password_salt,password_hash","limit":"1"})
        if not rows or not verify_admin_password(text,rows[0].get("password_salt",""),rows[0].get("password_hash","")):
            save_user_state(); send(chat,"⛔ نام کاربری یا رمز اشتباه است، یا حساب به شناسه تلگرام شما متصل نیست.",menu()); begin_customer_access(chat); return True
        expiry=datetime.fromtimestamp(time.time()+100*365*24*60*60,timezone.utc).isoformat()
        db("customer_sessions","POST",payload={"telegram_id":str(chat),"expires_at":expiry},prefer="resolution=merge-duplicates,return=minimal")
        USER_STATE.setdefault(str(chat),{}).pop("bot_logged_out",None); save_user_state()
        send(chat,"✅ با موفقیت وارد حساب شدی. سوابق و خریدهای قبلی‌ات حفظ شده‌اند.\nبرای دیدن هر بخش، دکمه همان بخش را از منوی پایین انتخاب کن.",menu())
    except Exception as exc:
        print(f"Customer login failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ ورود انجام نشد. کمی بعد دوباره تلاش کن.",menu())
    return True

def is_admin(chat):
    state = USER_STATE.get(str(chat), {})
    if is_primary_admin(chat):
        return not state.get("admin_main_logged_out", False)
    if not db_ready():
        return False
    try:
        rows = db("admin_sessions", params={"telegram_id":f"eq.{chat}", "expires_at":f"gt.{datetime.now(timezone.utc).isoformat()}", "select":"telegram_id", "limit":"1"})
        return bool(rows)
    except Exception:
        return False

def begin_admin_login(chat):
    markup = {"inline_keyboard":[
        [{"text":"🔑 ورود با حساب مدیر","callback_data":"admin:login"}],
        [{"text":"📝 ثبت‌نام مدیر جدید","callback_data":"admin:register"}]
    ]}
    send(chat, "🔐 بخش مدیران\nاگر قبلاً حساب داری وارد شو؛ در غیر این صورت درخواست ثبت‌نام بفرست. ثبت‌نام مدیر جدید پس از تأیید مدیر اصلی فعال می‌شود.", markup)

def begin_admin_registration(chat):
    state = USER_STATE.setdefault(str(chat), {})
    state["admin_register_step"] = "username"
    state.pop("admin_register_username", None)
    save_user_state()
    send(chat, "📝 ثبت‌نام مدیر\nیک نام کاربری انگلیسی انتخاب کن (۳ تا ۳۲ حرف/عدد یا _):")

def admin_registration_message(chat, text, message_id=None):
    state = USER_STATE.setdefault(str(chat), {})
    step = state.get("admin_register_step")
    if not step:
        return False
    if step == "username":
        username = text.strip()
        if not (3 <= len(username) <= 32) or not all(ch.isascii() and (ch.isalnum() or ch == "_") for ch in username):
            send(chat, "نام کاربری معتبر نیست. فقط حروف انگلیسی، عدد و _ و بین ۳ تا ۳۲ کاراکتر مجاز است:")
            return True
        state["admin_register_username"] = username
        state["admin_register_step"] = "password"
        save_user_state()
        send(chat, "حالا رمز عبور را بفرست (حداقل ۱۰ کاراکتر). پیام رمز برای حذف از چت تلاش می‌شود.")
        return True
    if message_id:
        try: api("deleteMessage", {"chat_id":chat, "message_id":message_id}, timeout=10)
        except Exception: pass
    username = state.get("admin_register_username", "")
    state.pop("admin_register_step", None)
    state.pop("admin_register_username", None)
    save_user_state()
    if len(text) < 10 or len(text) > 256:
        send(chat, "⛔ رمز باید بین ۱۰ تا ۲۵۶ کاراکتر باشد. دوباره از بخش مدیران ثبت‌نام کن.", menu())
        return True
    try:
        existing = db("admin_accounts", params={"or":f"(username.eq.{username},telegram_id.eq.{chat})", "select":"username", "limit":"1"})
        if existing:
            send(chat, "⛔ این نام کاربری یا شناسه تلگرام قبلاً برای حساب مدیر ثبت شده است.", menu())
            return True
        salt, digest = password_hash(text)
        db("admin_accounts", "POST", payload={
            "username":username, "telegram_id":str(chat), "password_salt":salt,
            "password_hash":digest, "active":False
        }, prefer="return=minimal")
        send(chat, "✅ درخواست ثبت‌نامت ثبت شد. بعد از تأیید مدیر اصلی می‌توانی با همین نام کاربری و رمز وارد شوی.", menu())
        if ADMIN_ID:
            send(ADMIN_ID, f"📝 درخواست مدیر جدید\nنام کاربری: {username}\nشناسه تلگرام: {chat}\nبرای تأیید: /adminapprove {username}\nبرای رد: /adminremove {username}")
    except Exception as exc:
        print(f"Admin registration failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat, "⚠️ ثبت‌نام انجام نشد. اتصال Supabase و جدول admin_accounts را بررسی کن.", menu())
    return True

def finish_admin_login(chat, username, password):
    try:
        rows = db("admin_accounts", params={"username":f"eq.{username}", "active":"eq.true", "select":"username,telegram_id,password_salt,password_hash", "limit":"1"})
        if not rows or str(rows[0].get("telegram_id")) != str(chat):
            return False
        row = rows[0]
        return verify_admin_password(password, row.get("password_salt",""), row.get("password_hash",""))
    except Exception as exc:
        print(f"Admin login failed: {type(exc).__name__}: {exc}", flush=True)
        return False

def admin_login_message(chat, text, message_id=None):
    state = USER_STATE.setdefault(str(chat), {})
    step = state.get("admin_login_step")
    if not step:
        return False
    if step == "username":
        if not text or len(text) > 64 or "|" in text:
            send(chat, "نام کاربری معتبر نیست. دوباره وارد کن:")
            return True
        state["admin_login_username"] = text.strip()
        state["admin_login_step"] = "password"
        save_user_state()
        send(chat, "حالا رمز عبور مدیر را وارد کن. پیام رمز بلافاصله برای حذف ارسال می‌شود.")
        return True
    if message_id:
        try: api("deleteMessage", {"chat_id":chat, "message_id":message_id}, timeout=10)
        except Exception: pass
    username = state.get("admin_login_username", "")
    state.pop("admin_login_step", None)
    state.pop("admin_login_username", None)
    if finish_admin_login(chat, username, text):
        expiry = datetime.fromtimestamp(time.time() + 100*365*24*60*60, timezone.utc).isoformat()
        db("admin_sessions", "POST", payload={"telegram_id":str(chat), "expires_at":expiry}, prefer="resolution=merge-duplicates,return=minimal")
        save_user_state()
        send(chat, "✅ ورود مدیر با موفقیت انجام شد. دسترسی مدیریت تا زمانی که خودت از حساب خارج شوی فعال می‌ماند.\nبرای بازکردن امکانات مدیریت، دکمه «پنل مدیریت» را انتخاب کن.", menu())
    else:
        try: db("admin_sessions", "DELETE", {"telegram_id":f"eq.{chat}"})
        except Exception: pass
        save_user_state()
        send(chat, "⛔ نام کاربری یا رمز عبور اشتباه است، یا این حساب برای شناسه تلگرام شما ثبت نشده.", menu())
    return True

def send_batch(chat, user_id, kind):
    # Separate cursor, cooldown and sent-history for each user's exact feed.
    user_state = USER_STATE.setdefault(str(user_id), {})
    entry = user_state.setdefault(kind, {"last": 0, "index": 0, "sent": []})
    now = time.time()
    remaining = COOLDOWN_SECONDS - (now - float(entry.get("last", 0)))
    if remaining > 0:
        mins = max(1, int((remaining + 59) // 60))
        return f"⏳ برای دریافت بسته بعدی {mins} دقیقه دیگر صبر کن."

    filename = {"configs":"configs.txt", "mtproto":"mtproto.txt", "socks5":"socks5.txt"}[kind]
    path = Path(filename)
    if not path.exists():
        return "⚠️ فایل فهرست هنوز آماده نیست. کمی بعد دوباره امتحان کن."
    lines = [x.strip() for x in path.read_text(encoding="utf-8", errors="ignore").splitlines()
             if x.strip() and not x.lstrip().startswith("#")]
    if not lines:
        return "⚠️ فعلاً موردی در این فهرست وجود ندارد. بعداً دوباره امتحان کن."

    # Keep a per-user history so a refreshed/reordered source cannot resend old items.
    sent = set(entry.get("sent", []))
    start = min(max(0, int(entry.get("index", 0))), len(lines))
    order = list(range(start, len(lines))) + list(range(0, start))
    selected = [(idx, lines[idx]) for idx in order if lines[idx] not in sent][:BATCH_SIZE]
    if not selected:
        return "✅ تمام موارد این فهرست را قبلاً دریافت کرده‌ای. با اضافه‌شدن موارد جدید به فهرست، دریافت ادامه پیدا می‌کند."

    title = {"configs":"📥 کانفیگ‌های V2Ray / Xray",
             "mtproto":"🛰 پروکسی‌های MTProto",
             "socks5":"🔌 پروکسی‌های SOCKS5"}[kind]
    chunks, current = [], title + "\n━━━━━━━━━━━━━━\n"
    for n, (idx, line) in enumerate(selected, 1):
        item = f"{n}. {line}\n"
        if len(current) + len(item) > 3700 and len(current) > len(title) + 20:
            chunks.append(current.rstrip())
            current = title + " (ادامه)\n━━━━━━━━━━━━━━\n"
        current += item
    chunks.append(current.rstrip())
    for chunk in chunks:
        send(chat, chunk)

    for _, line in selected:
        sent.add(line)
    entry["sent"] = list(sent)
    # Cursor moves to the position immediately after the last item delivered.
    entry["index"] = (selected[-1][0] + 1) % len(lines)
    entry["last"] = now
    save_user_state()
    return f"✅ {len(selected)} مورد جدید ارسال شد. هیچ‌کدام از موارد قبلی تکرار نشده‌اند. بسته بعدی ۱۰ دقیقه دیگر در دسترس است."


def perform_logout(chat):
    """End the current bot session without deleting customer purchases or delivery history."""
    tid = str(chat)
    state = USER_STATE.setdefault(tid, {})
    # Preserve per-user delivery cursors and sent-item history to prevent duplicate feeds.
    preserved = {key: state[key] for key in ("configs", "mtproto", "socks5") if key in state}
    state.clear()
    state.update(preserved)
    # Require an explicit /start before any account view is available again.
    state["bot_logged_out"] = True
    if tid == ADMIN_ID:
        # The primary admin is identified by Telegram ID, so /start reactivates this fixed admin identity.
        state["admin_main_logged_out"] = True
    if db_ready():
        try:
            db("admin_sessions", "DELETE", {"telegram_id": f"eq.{tid}"})
            db("customer_sessions", "DELETE", {"telegram_id": f"eq.{tid}"})
        except Exception as exc:
            print(f"Session logout failed: {type(exc).__name__}: {exc}", flush=True)
    save_user_state()
    send(tid,
         "✅ از نشست ربات خارج شدی.\nاطلاعات حساب، خریدها و کیف پول حذف نشده‌اند.\n"
         "برای شروع دوباره /start را بزن. مدیران فرعی برای ورود مجدد باید از بخش «ورود مدیران» وارد شوند.\n\n"
         "نکته: حساب مشتری به شناسه تلگرام متصل است؛ تلگرام امکان خروج مستقل از هویت تلگرام را به ربات نمی‌دهد.",
         menu())

def send_role_menu(chat):
    """Show a role-colored menu banner with role-appropriate interactive actions."""
    if str(chat) == ADMIN_ID and not USER_STATE.get(str(chat), {}).get("admin_main_logged_out", False):
        color, role = "0756b8", "مدیر اصلی"
        rows = [
            [{"text":"🛠 پنل مدیریت","callback_data":"admin:home"}],
            [{"text":"🛒 بررسی سفارش‌ها","callback_data":"admin:orders"}],
            [{"text":"👥 کاربران","callback_data":"admin:users"},{"text":"📊 آمار","callback_data":"admin:stats"}],
            [{"text":"⚙️ تنظیمات","callback_data":"admin:settings"}],
            [{"text":"🚪 خروج از حساب","callback_data":"admin:logout"}]
        ]
        caption = "🔵 منوی مدیر اصلی\nدسترسی کامل مدیریت از دکمه‌های زیر."
    elif is_admin(chat):
        color, role = "168447", "مدیر"
        rows = [
            [{"text":"🛒 بررسی سفارش‌ها","callback_data":"admin:orders"}],
            [{"text":"🚪 خروج از حساب","callback_data":"admin:logout"}]
        ]
        caption = "🟢 منوی مدیر\nامکان بررسی و تأیید یا رد سفارش‌ها."
    else:
        color, role = "151515", "مشتری"
        rows = [
            [{"text":"👤 مشاهده حساب کاربری خودم","callback_data":"customer:account"}],
            [{"text":"🚪 خروج از حساب","callback_data":"account:logout"}]
        ]
        caption = "⚫ منوی مشتری\nدسترسی این بخش فقط برای مشاهده حساب کاربری خودت است."
    photo = f"https://placehold.co/900x500/{color}/ffffff/png?text=AFSHIN+VPN+%7C+{urllib.parse.quote(role)}"
    markup = {"inline_keyboard": rows}
    try:
        send_photo(chat, photo, caption, markup)
    except Exception as exc:
        print(f"Role menu image failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat, caption, markup)


# ---------------- Free-play chance game ----------------
CHANCE_BUCKETS = [
    "🔻 افت شدید (۴٪ یا بیشتر)", "📉 افت ملایم (۱٪ تا ۴٪)",
    "➖ تقریباً بدون تغییر (±۱٪)", "📈 رشد ملایم (۱٪ تا ۴٪)", "🚀 رشد شدید (۴٪ یا بیشتر)"
]
CHANCE_SPARK = "▁▂▃▄▅▆▇█"

def chance_create_round():
    if not db_ready(): raise RuntimeError("Supabase is not configured")
    now=datetime.now(timezone.utc)
    seed=secrets.token_bytes(32)
    start=1000.0
    path=[round(start,4)]
    price=start
    for step in range(1,61):
        digest=hmac.new(seed,str(step).encode("ascii"),hashlib.sha256).digest()
        move=(int.from_bytes(digest[:4],"big")/4294967295.0)*0.03-0.015
        if digest[4] < 8:
            move += (0.055 if digest[5] & 1 else -0.055)
        price=max(100.0,min(5000.0,price*(1.0+move)))
        path.append(round(price,4))
    payload={"starts_at":now.isoformat(),"ends_at":(now+__import__("datetime").timedelta(seconds=60)).isoformat(),
      "start_price":start,"price_path":path,"seed_hash":hashlib.sha256(seed).hexdigest(),"secret_seed":seed.hex(),"status":"active"}
    try:
        rows=db("chance_game_rounds","POST",payload=payload,prefer="return=representation")
        return rows[0]
    except Exception:
        active=db("chance_game_rounds",params={"status":"eq.active","select":"*","limit":"1"})
        if active: return active[0]
        raise

def chance_get_round():
    rows=db("chance_game_rounds",params={"status":"eq.active","select":"*","limit":"1"})
    if rows:
        row=rows[0]
        ends=datetime.fromisoformat(row["ends_at"].replace("Z","+00:00"))
        if datetime.now(timezone.utc)>=ends:
            db_rpc("chance_settle_round",{"p_round_id":int(row["id"])})
        else:
            return row
    return chance_create_round()

def chance_wallet(chat):
    rows=db("chance_game_wallets",params={"telegram_id":f"eq.{chat}","select":"points,last_daily_claim","limit":"1"})
    return rows[0] if rows else {"points":0,"last_daily_claim":None}

def chance_bucket_for(price,start):
    change=price/start-1
    if change<=-0.04: return 0
    if change < -0.01: return 1
    if change <= 0.01: return 2
    if change < 0.04: return 3
    return 4


# ---------------- Football prediction game (free, non-cash points) ----------------
FOOTBALL_STATUS = {
    "NS":"⏳ شروع‌نشده", "1H":"🟢 نیمه اول", "HT":"⏸ بین دو نیمه",
    "2H":"🟢 نیمه دوم", "ET":"🟢 وقت اضافه", "P":"⚽ ضربات پنالتی",
    "FT":"🏁 پایان", "AET":"🏁 پایان وقت اضافه", "PEN":"🏁 پایان با پنالتی",
    "PST":"📅 به تعویق افتاده", "CANC":"❌ لغو شده", "ABD":"⚠️ نیمه‌تمام"
}
FOOTBALL_PICKS = {"1":"برد میزبان","X":"مساوی","2":"برد مهمان"}
# Persian display names for common clubs; unknown Latin names are transliterated for readability.
FOOTBALL_TEAM_FA = {
 "Persepolis FC":"پرسپولیس","Persepolis":"پرسپولیس","Esteghlal FC":"استقلال","Esteghlal":"استقلال",
 "Tractor SC":"تراکتور","Tractor":"تراکتور","Sepahan SC":"سپاهان","Sepahan":"سپاهان",
 "Foolad FC":"فولاد","Foolad":"فولاد","Zob Ahan FC":"ذوب‌آهن","Zob Ahan":"ذوب‌آهن",
 "Gol Gohar Sirjan":"گل‌گهر سیرجان","Malavan":"ملوان","Aluminium Arak":"آلومینیوم اراک",
 "Chadormalu SC":"چادرملو","Kheybar Khorramabad":"خیبر خرم‌آباد","Shams Azar Qazvin":"شمس‌آذر قزوین",
 "Manchester City":"منچسترسیتی","Manchester United":"منچستریونایتد","Real Madrid":"رئال مادرید",
 "Barcelona":"بارسلونا","Atletico Madrid":"اتلتیکو مادرید","Liverpool":"لیورپول",
 "Arsenal":"آرسنال","Chelsea":"چلسی","Tottenham":"تاتنهام","Bayern Munich":"بایرن مونیخ",
 "Borussia Dortmund":"بروسیا دورتموند","Paris Saint Germain":"پاری‌سن‌ژرمن","PSG":"پاری‌سن‌ژرمن",
 "Inter":"اینتر","AC Milan":"آث میلان","Juventus":"یوونتوس","Napoli":"ناپولی"
}
FOOTBALL_LEAGUE_FA = {"Persian Gulf Pro League":"لیگ برتر خلیج فارس","Azadegan League":"لیگ آزادگان","Hazfi Cup":"جام حذفی","Iran":"ایران"}
def football_fa_name(name):
    name=str(name or "")
    if name in FOOTBALL_TEAM_FA: return FOOTBALL_TEAM_FA[name]
    # Conservative character transliteration for names not in the curated list.
    table={"a":"ا","b":"ب","c":"ک","d":"د","e":"e","f":"ف","g":"گ","h":"ه","i":"ی","j":"ج","k":"ک","l":"ل","m":"م","n":"ن","o":"و","p":"پ","q":"ق","r":"ر","s":"س","t":"ت","u":"و","v":"و","w":"و","x":"کس","y":"ی","z":"ز"}
    import re
    words=re.sub(r"\\s+"," ",name).strip().split(" ")
    return " ".join("".join(table.get(ch.lower(),ch) for ch in word) for word in words)
def football_fa_league(name):
    return FOOTBALL_LEAGUE_FA.get(str(name or ""), football_fa_name(name))


def football_wallet(chat):
    rows=db("football_wallets",params={"telegram_id":f"eq.{chat}","select":"points","limit":"1"})
    if not rows:
        db("football_wallets","POST",{"on_conflict":"telegram_id"},{"telegram_id":str(chat)},
           "resolution=ignore-duplicates,return=minimal")
        rows=db("football_wallets",params={"telegram_id":f"eq.{chat}","select":"points","limit":"1"})
    return int(rows[0].get("points") or 0) if rows else 0


def football_league_search(chat, query):
    now=datetime.now(timezone.utc)
    end=now+__import__("datetime").timedelta(days=2)
    rows=db("football_matches",params={
      "status_short":"eq.NS","kickoff_at":f"gte.{now.isoformat()}",
      "select":"fixture_id,league_id,league_name,league_country,home_name,away_name,kickoff_at",
      "order":"kickoff_at.asc","limit":"1000"})
    q=query.strip().casefold()
    aliases={"لیگ برتر ایران":"persian gulf pro league","لیگ برتر خلیج فارس":"persian gulf pro league","ایران":"iran","لیگ آزادگان":"azadegan league","جام حذفی":"hazfi cup"}
    q=aliases.get(q,q)
    found={}
    for row in rows:
        kickoff=datetime.fromisoformat(row["kickoff_at"].replace("Z","+00:00"))
        if kickoff>end: continue
        league=str(row.get("league_name") or "")
        country=str(row.get("league_country") or "")
        if q not in league.casefold() and q not in country.casefold(): continue
        lid=str(row.get("league_id") or league)
        found.setdefault(lid,{"id":lid,"name":league,"country":country,"count":0})
        found[lid]["count"]+=1
    matches=sorted(found.values(),key=lambda x:(x["country"],x["name"]))[:25]
    if not matches:
        send(chat,f"🔎 برای «{query}» در مسابقات ثبت‌شده طی ۴۸ ساعت آینده بازی‌ای پیدا نشد.\nنام لیگ یا کشور را کوتاه‌تر جست‌وجو کن.",{"inline_keyboard":[[{"text":"🔍 جست‌وجوی دوباره","callback_data":"football:search"}],[{"text":"⬅️ فوتبال","callback_data":"football:home"}]]})
        return
    keyboard=[[{"text":f"🏆 {x['name'][:28]} · {x['country'][:18]} ({x['count']})","callback_data":f"football:league:{x['id']}"}] for x in matches]
    keyboard += [[{"text":"🔍 جست‌وجوی دوباره","callback_data":"football:search"}],[{"text":"⬅️ فوتبال","callback_data":"football:home"}]]
    send(chat,f"🔎 نتایج جست‌وجوی «{query}»\nمسابقات موجود در ۴۸ ساعت آینده:",{"inline_keyboard":keyboard})

def football_league_matches(chat, league_id):
    now=datetime.now(timezone.utc)
    end=now+__import__("datetime").timedelta(days=2)
    rows=db("football_matches",params={
      "league_id":f"eq.{league_id}","status_short":"eq.NS",
      "kickoff_at":f"gte.{now.isoformat()}",
      "select":"fixture_id,league_name,league_country,home_name,away_name,kickoff_at",
      "order":"kickoff_at.asc","limit":"100"})
    rows=[r for r in rows if datetime.fromisoformat(r["kickoff_at"].replace("Z","+00:00"))<=end]
    if not rows:
        send(chat,"برای این لیگ در ۴۸ ساعت آینده مسابقه‌ای باقی نمانده است.",{"inline_keyboard":[[{"text":"🔍 جست‌وجوی لیگ","callback_data":"football:search"}],[{"text":"⬅️ فوتبال","callback_data":"football:home"}]]})
        return
    lines=[f"🏆 {football_fa_league(rows[0].get('league_name'))} · {rows[0].get('league_country') or ''}","━━━━━━━━━━━━━━","بازی‌های دو روز آینده؛ زمان‌ها به UTC هستند:"]
    keyboard=[]
    for r in rows[:25]:
        lines.append(f"\n⚽ {football_fa_name(r['home_name'])} - {football_fa_name(r['away_name'])}\n🕒 {fmt_date(r.get('kickoff_at'))}")
        keyboard.append([{"text":f"⚽ {football_fa_name(r['home_name'])[:15]} - {football_fa_name(r['away_name'])[:15]}","callback_data":f"football:match:{int(r['fixture_id'])}"}])
    keyboard += [[{"text":"🔍 جست‌وجوی لیگ دیگر","callback_data":"football:search"}],[{"text":"⬅️ فوتبال","callback_data":"football:home"}]]
    send(chat,"\n".join(lines),{"inline_keyboard":keyboard})

def football_search_start(chat):
    USER_STATE.setdefault(str(chat),{})["football_search_step"]="league"
    save_user_state()
    send(chat,"🔍 نام لیگ یا کشور را وارد کن. مثال: لیگ برتر ایران، ایران، Premier League\nبازی‌های ۴۸ ساعت آینده جست‌وجو می‌شوند. برای لغو /cancel را بفرست.")

def football_home(chat,user):
    if not db_ready():
        send(chat,"⚽ بخش فوتبال فعلاً به پایگاه داده متصل نیست."); return
    try:
        profile_for(user)
        balance=football_wallet(chat)
        live=db("football_matches",params={"status_short":"in.(1H,HT,2H,ET,P)","select":"fixture_id,league_name,league_country,home_name,away_name,home_logo,away_logo,kickoff_at,status_short,elapsed,home_goals,away_goals","order":"kickoff_at.asc","limit":"12"})
        now=datetime.now(timezone.utc).isoformat()
        upcoming=db("football_matches",params={"status_short":"eq.NS","kickoff_at":f"gte.{now}","select":"fixture_id,league_name,league_country,home_name,away_name,kickoff_at,status_short,elapsed,home_goals,away_goals","order":"kickoff_at.asc","limit":"20"})
        seen=set()
        matches=[]
        for row in live+upcoming:
            fid=int(row["fixture_id"])
            if fid not in seen:
                seen.add(fid); matches.append(row)
        matches=matches[:12]
        lines=["⚽ پیش‌بینی مسابقات فوتبال","━━━━━━━━━━━━━━",
          f"🪙 موجودی امتیاز فوتبال: {balance:,}",
          "امتیازها مجازی‌اند و به کیف پول اینترنت یا پرداخت واقعی متصل نیستند.",
          "", "🟢 زنده و نزدیک‌ترین مسابقات:"]
        keyboard=[]
        if not matches:
            lines.append("فعلاً مسابقه‌ای در فهرست داده‌های دریافتی نیست.")
        for row in matches:
            status=FOOTBALL_STATUS.get(row.get("status_short"),row.get("status_short") or "نامشخص")
            score=(f"{row.get('home_goals') or 0} - {row.get('away_goals') or 0}"
                   if row.get("status_short") in ("1H","HT","2H","ET","P","FT","AET","PEN") else "هنوز شروع نشده")
            minute=f" | دقیقه {row.get('elapsed')}" if row.get("elapsed") is not None else ""
            league=football_fa_league(row.get("league_name") or "مسابقه")
            country=row.get("league_country") or ""
            lines.append(f"\n{league} {('· '+country) if country else ''}\n{football_fa_name(row.get('home_name'))}  {score}  {football_fa_name(row.get('away_name'))}\n{status}{minute}")
            keyboard.append([{"text":f"⚽ {football_fa_name(row.get('home_name'))[:16]} - {football_fa_name(row.get('away_name'))[:16]}",
                              "callback_data":f"football:match:{int(row['fixture_id'])}"}])
        keyboard += [[{"text":"🔍 جست‌وجوی لیگ و بازی‌های ۴۸ ساعت آینده","callback_data":"football:search"}],
                     [{"text":"🔄 تازه‌سازی مسابقات","callback_data":"football:home"}],
                     [{"text":"📋 پیش‌بینی‌های من","callback_data":"football:mine"}],
                     [{"text":"⬅️ بازگشت به شرط‌بندی","callback_data":"chance:home"}]]
        send(chat,"\n".join(lines),{"inline_keyboard":keyboard})
    except Exception as exc:
        print(f"Football home failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ فهرست فوتبال آماده نیست. migration فوتبال و کلید API را بررسی کن.")

def football_match_page(chat,fixture_id):
    rows=db("football_matches",params={"fixture_id":f"eq.{int(fixture_id)}","select":"*","limit":"1"})
    if not rows:
        send(chat,"این مسابقه هنوز از سرویس اطلاعات فوتبال دریافت نشده است."); return
    row=rows[0]; status=row.get("status_short") or "NS"
    score=f"{row.get('home_goals') if row.get('home_goals') is not None else '-'} - {row.get('away_goals') if row.get('away_goals') is not None else '-'}"
    text_out=(f"⚽ {football_fa_name(row.get('home_name'))}  مقابل  {football_fa_name(row.get('away_name'))}\n"
      f"🏆 {football_fa_league(row.get('league_name') or 'مسابقه')} | {FOOTBALL_LEAGUE_FA.get(row.get('league_country'), football_fa_name(row.get('league_country') or ''))}\n"
      f"📊 نتیجه: {score}\n{FOOTBALL_STATUS.get(status,status)}"
      +(f" | دقیقه {row.get('elapsed')}" if row.get("elapsed") is not None else "")
      +f"\n🕒 شروع: {fmt_date(row.get('kickoff_at'))}\n\n"
      "پیش‌بینی فقط تا پیش از شروع مسابقه باز است. امتیازها غیرمالی‌اند.")
    keyboard=[]
    if status=="NS":
        keyboard=[[{"text":"1️⃣ برد میزبان","callback_data":f"football:pick:{int(fixture_id)}:1"}],
                  [{"text":"❎ مساوی","callback_data":f"football:pick:{int(fixture_id)}:X"}],
                  [{"text":"2️⃣ برد مهمان","callback_data":f"football:pick:{int(fixture_id)}:2"}]]
    keyboard.append([{"text":"🔙 فهرست مسابقات","callback_data":"football:home"}])
    send(chat,text_out,{"inline_keyboard":keyboard})

def football_submit_bet(chat,text):
    state=USER_STATE.setdefault(str(chat),{})
    if state.get("football_bet_step")!="stake": return False
    if text=="/cancel":
        state.pop("football_bet_step",None); state.pop("football_fixture_id",None); state.pop("football_pick",None); save_user_state()
        send(chat,"ثبت پیش‌بینی لغو شد."); return True
    try:
        stake=int(text.replace(",","").replace("٬","").strip())
        if not 1<=stake<=1000000000000: raise ValueError("range")
        result=db_rpc("football_place_prediction",{
          "p_telegram_id":str(chat),"p_fixture_id":int(state["football_fixture_id"]),
          "p_pick":str(state["football_pick"]),"p_stake":stake})
        if not result.get("ok"):
            send(chat,"⛔ "+str(result.get("error","ثبت پیش‌بینی انجام نشد"))); return True
        fixture_id=int(state["football_fixture_id"])
        state.pop("football_bet_step",None); state.pop("football_fixture_id",None); state.pop("football_pick",None); save_user_state()
        send(chat,f"✅ پیش‌بینی فوتبال ثبت شد.\nمبلغ: {stake:,} امتیاز\nموجودی: {int(result.get('points') or 0):,}\n\nدر صورت درست بودن پیش‌بینی، ۳ برابر مبلغ به امتیاز فوتبال اضافه می‌شود.")
        football_match_page(chat,fixture_id)
    except Exception as exc:
        print(f"Football prediction failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⛔ مبلغ معتبر وارد کن یا /cancel بزن. اگر خطا ادامه داشت migration فوتبال را بررسی کن.")
    return True

def football_my_predictions(chat):
    rows=db("football_predictions",params={"telegram_id":f"eq.{chat}","select":"fixture_id,pick,stake_points,payout_points,status,created_at","order":"created_at.desc","limit":"15"})
    if not rows:
        send(chat,"📋 هنوز پیش‌بینی فوتبالی ثبت نکرده‌ای.",{"inline_keyboard":[[{"text":"⚽ مسابقات فوتبال","callback_data":"football:home"}]]}); return
    lines=["📋 پیش‌بینی‌های اخیر تو","━━━━━━━━━━━━━━"]
    for p in rows:
        match=db("football_matches",params={"fixture_id":f"eq.{p['fixture_id']}","select":"home_name,away_name,home_goals,away_goals","limit":"1"})
        title=(f"{match[0].get('home_name')} - {match[0].get('away_name')}" if match else f"مسابقه #{p['fixture_id']}")
        status={"pending":"در انتظار نتیجه","won":"برنده","lost":"بازنده","refunded":"امتیاز برگشت داده شد"}.get(p.get("status"),p.get("status"))
        lines.append(f"\n{title}\nانتخاب: {FOOTBALL_PICKS.get(p['pick'],p['pick'])} | مبلغ: {int(p['stake_points']):,}\nوضعیت: {status} | دریافتی: {int(p.get('payout_points') or 0):,}")
    send(chat,"\n".join(lines),{"inline_keyboard":[[{"text":"⚽ بازگشت به فوتبال","callback_data":"football:home"}]]})

def chance_home(chat,user):
    if not db_ready(): send(chat,"🎲 بازی شانس فعلاً به پایگاه داده متصل نیست."); return
    try:
        profile_for(user)
        row=chance_get_round()
        path=row.get("price_path") or []
        if isinstance(path,str): path=json.loads(path)
        start_time=datetime.fromisoformat(row["starts_at"].replace("Z","+00:00"))
        elapsed=max(0,min(60,int((datetime.now(timezone.utc)-start_time).total_seconds())))
        current=float(path[elapsed]) if path else float(row["start_price"])
        points=int(chance_wallet(chat).get("points") or 0)
        values=path[:elapsed+1] if path else [current]
        lo=min(values); hi=max(values); span=max(0.000001,hi-lo)
        spark="".join(CHANCE_SPARK[min(7,int((float(v)-lo)/span*7))] for v in values[-48:])
        remaining=max(0,60-int((datetime.now(timezone.utc)-start_time).total_seconds()))
        recent=db("chance_game_rounds",params={"status":"eq.settled","select":"id,result_bucket,final_price","order":"id.desc","limit":"1"})
        last_text=(f"\nنتیجه دور قبل: {CHANCE_BUCKETS[int(recent[0]['result_bucket'])]} | قیمت نهایی {float(recent[0]['final_price']):.2f}" if recent and recent[0].get("result_bucket") is not None else "")
        text_out=(f"🎲 بازار شانس | دور #{row['id']}\n━━━━━━━━━━━━━━\n"
          f"امتیاز بازی: {points:,}\nقیمت شروع: {float(row['start_price']):.2f}\nقیمت فعلی: {current:.2f}\n"
          f"زمان باقی‌مانده: {remaining} ثانیه\n\n{spark}\n\n"
          "پیش‌بینی کن قیمت نهایی این دور در کدام محدوده قرار می‌گیرد.\n"
          "در صورت پیش‌بینی درست، ۴ برابر امتیاز شرط به کیف امتیاز بازی برمی‌گردد.\n"
          "هر روز ۱۰۰ امتیاز رایگان دریافت کن. امتیازها خریدنی، قابل‌انتقال یا نقدشدنی نیستند."
          +last_text)
        rows_markup=[[{"text":label,"callback_data":f"chance:bet:{i}"}] for i,label in enumerate(CHANCE_BUCKETS)]
        rows_markup += [[{"text":"🎁 دریافت ۱۰۰ امتیاز روزانه","callback_data":"chance:daily"}],
                        [{"text":"👥 مسابقات گروهی","callback_data":"chance:group"}],
                        [{"text":"⚽ پیش‌بینی فوتبال","callback_data":"football:home"}],
                        [{"text":"🔄 تازه‌سازی نمودار","callback_data":"chance:home"}]]
        send(chat,text_out,{"inline_keyboard":rows_markup})
    except Exception as exc:
        print(f"Chance game display failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ بازی شانس آماده نیست. مطمئن شو migration بازی در Supabase اجرا شده است.")


def chance_admin_settings():
    rows=db("chance_admin_settings",params={"id":"eq.1","select":"group_entry_points","limit":"1"})
    return rows[0] if rows else {"group_entry_points":10}

def chance_admin_panel(chat):
    cfg=chance_admin_settings()
    waiting=db("chance_group_rooms",params={"status":"eq.waiting","select":"id","limit":"1000"})
    running=db("chance_group_rooms",params={"status":"eq.matched","select":"id","limit":"1000"})
    finished=db("chance_group_rooms",params={"status":"in.(settled,cancelled)","select":"id","limit":"1000"})
    send(chat,
      "🎯 مدیریت بازی شانس\n━━━━━━━━━━━━━━\n"
      f"ورودی پیش‌فرض مسابقات گروهی: {int(cfg.get('group_entry_points') or 10):,} امتیاز رایگان\n"
      f"در صف انتظار: {len(waiting)} اتاق\nدر حال اجرا: {len(running)} اتاق\nپایان‌یافته/لغوشده: {len(finished)} اتاق\n\n"
      "امتیازهای این بازی رایگان‌اند و به کیف پول پولی متصل نیستند.",
      {"inline_keyboard":[
        [{"text":"✏️ تغییر مبلغ ورود مسابقات","callback_data":"admin:chance:entry"}],
        [{"text":f"⏳ صف انتظار ({len(waiting)})","callback_data":"admin:chance:rooms:waiting"}],
        [{"text":f"▶️ مسابقات در حال اجرا ({len(running)})","callback_data":"admin:chance:rooms:matched"}],
        [{"text":f"🏁 برندگان و بازندگان ({len(finished)})","callback_data":"admin:chance:rooms:settled"}],
        [{"text":"👤 مشاهده/ویرایش امتیاز بازیکن","callback_data":"admin:chance:player"}],
        [{"text":"📋 فهرست بازیکنان و موجودی","callback_data":"admin:chance:players"}],
        [{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]
      ]})

def chance_admin_rooms(chat,status):
    labels={"waiting":"⏳ صف انتظار","matched":"▶️ در حال اجرا","settled":"🏁 نتایج مسابقات"}
    rows=db("chance_group_rooms",params={"status":f"eq.{status}","select":"id,capacity,stake_points,total_pool,round_id,created_at,ends_at,result_bucket","order":"created_at.desc","limit":"15"})
    if not rows:
        send(chat,f"{labels.get(status,status)}: موردی پیدا نشد.",{"inline_keyboard":[[{"text":"⬅️ مدیریت بازی شانس","callback_data":"admin:chance"}]]}); return
    for room in rows:
        players=db("chance_group_players",params={"room_id":f"eq.{room['id']}","select":"telegram_id,prediction_bucket,payout_points","order":"joined_at.asc","limit":"100"})
        lines=[f"{labels.get(status,status)} | اتاق #{room['id']}",
          f"ظرفیت: {len(players)}/{room['capacity']} | ورودی: {int(room['stake_points']):,} امتیاز",
          f"مجموع امتیازها: {int(room.get('total_pool') or 0):,} | دور: #{room.get('round_id')}"]
        if room.get("ends_at"): lines.append(f"پایان: {fmt_date(room.get('ends_at'))}")
        if status=="settled" and room.get("result_bucket") is not None:
            lines.append(f"نتیجه: {CHANCE_BUCKETS[int(room['result_bucket'])]}")
        lines.append("بازیکنان:")
        for p in players:
            pred=CHANCE_BUCKETS[int(p["prediction_bucket"])] if p.get("prediction_bucket") is not None else "بدون پیش‌بینی"
            outcome=("برنده" if int(p.get("payout_points") or 0)>0 else "بازنده/بدون جایزه") if status=="settled" else "در انتظار"
            lines.append(f"• {p['telegram_id']} | {pred} | {outcome} | دریافتی: {int(p.get('payout_points') or 0)}")
        send(chat,"\n".join(lines))
    send(chat,"برای برگشت به مدیریت بازی از دکمه زیر استفاده کن.",{"inline_keyboard":[[{"text":"⬅️ مدیریت بازی شانس","callback_data":"admin:chance"}]]})

def chance_admin_player_start(chat):
    state=USER_STATE.setdefault(str(chat),{})
    state["chance_admin_step"]="player"
    save_user_state()
    send(chat,"شناسه تلگرام بازیکن و مقدار تغییر امتیاز را با | جدا کن.\nمثال افزایش: 123456|50\nمثال کاهش: 123456|-20\nبرای مشاهده موجودی 123456|0 وارد کن.\nبرای لغو /cancel را بفرست.")
 
def chance_admin_players(chat):
    rows=db("chance_game_wallets",params={"select":"telegram_id,points","order":"points.desc","limit":"30"})
    if not rows:
        send(chat,"👥 هنوز کیف پول بازی برای بازیکنی ساخته نشده است.",{"inline_keyboard":[[{"text":"⬅️ مدیریت بازی شانس","callback_data":"admin:chance"}]]})
        return
    keyboard=[]
    lines=["👥 بازیکنان و موجودی امتیاز بازی","━━━━━━━━━━━━━━"]
    for row in rows:
        tid=str(row.get("telegram_id") or "")
        points=int(row.get("points") or 0)
        lines.append(f"• {tid} | {points:,} سکه")
        if tid.isdigit():
            keyboard.append([{"text":f"👤 {tid} | {points:,}","callback_data":f"admin:chance:player:{tid}"}])
    keyboard.append([{"text":"⬅️ مدیریت بازی شانس","callback_data":"admin:chance"}])
    send(chat,"\n".join(lines),{"inline_keyboard":keyboard})

def chance_admin_player_history(chat,tid):
    rows=db("chance_admin_point_adjustments",params={"telegram_id":f"eq.{tid}","select":"delta_points,balance_after,admin_telegram_id,reason,created_at","order":"created_at.desc","limit":"10"})
    lines=[f"📜 گردش امتیاز بازیکن {tid}","━━━━━━━━━━━━━━"]
    if not rows: lines.append("سابقه‌ای برای تغییر دستی امتیاز ثبت نشده است.")
    for row in rows:
        delta=int(row.get("delta_points") or 0)
        lines.append(f"• {'+' if delta>0 else ''}{delta:,} | موجودی: {int(row.get('balance_after') or 0):,}\nمدیر: {row.get('admin_telegram_id')} | {fmt_date(row.get('created_at'))}")
    send(chat,"\n".join(lines),{"inline_keyboard":[[{"text":"✏️ تغییر موجودی","callback_data":f"admin:chance:player:{tid}"}],[{"text":"⬅️ فهرست بازیکنان","callback_data":"admin:chance:players"}]]})

def chance_group_menu(chat):
    caps=[2,4,10,20,50,100]
    entry=int(chance_admin_settings().get("group_entry_points") or 10)
    markup={"inline_keyboard":[[{"text":f"👥 مسابقه {n} نفره","callback_data":f"chance:group:cap:{n}"}] for n in caps]+[[{"text":"🔙 بازگشت","callback_data":"chance:home"}]]}
    send(chat,f"👥 مسابقات گروهی\n━━━━━━━━━━━━━━\nظرفیت اتاق را انتخاب کن. مبلغ ورود فعلی {entry:,} امتیاز است.\n\nورودی فقط از امتیاز رایگان بازی کسر می‌شود؛ توکن کیف پول اصلی قابل استفاده نیست.",markup)

def chance_group_page(chat,room_id):
    try:
        rooms=db("chance_group_rooms",params={"id":f"eq.{int(room_id)}","select":"*","limit":"1"})
        if not rooms: send(chat,"این اتاق پیدا نشد."); return
        room=rooms[0]
        players=db("chance_group_players",params={"room_id":f"eq.{int(room_id)}","select":"telegram_id,prediction_bucket","order":"joined_at.asc"})
        mine=next((p for p in players if str(p.get("telegram_id"))==str(chat)),None)
        if not mine: send(chat,"تو عضو این اتاق نیستی."); return
        status=room.get("status")
        if status=="waiting":
            markup={"inline_keyboard":[[{"text":"❌ لغو درخواست و بازگشت امتیاز","callback_data":f"chance:group:cancel:{room_id}"}],[{"text":"🔄 تازه‌سازی وضعیت","callback_data":f"chance:group:room:{room_id}"}]]}
            send(chat,f"⏳ در صف مسابقه گروهی\nاتاق #{room_id}\nظرفیت: {len(players)}/{room['capacity']} نفر\nورودی هر نفر: {int(room['stake_points']):,} امتیاز\n\nبه محض تکمیل ظرفیت مسابقه شروع می‌شود.",markup); return
        if status=="matched":
            ends=datetime.fromisoformat(room["ends_at"].replace("Z","+00:00"))
            remaining=max(0,int((ends-datetime.now(timezone.utc)).total_seconds()))
            if remaining==0:
                rounds=db("chance_game_rounds",params={"id":f"eq.{int(room['round_id'])}","select":"id,status,ends_at,result_bucket","limit":"1"})
                if rounds:
                    rr=rounds[0]
                    if rr.get("status")!="settled":
                        db_rpc("chance_settle_round",{"p_round_id":int(room["round_id"])})
                        rounds=db("chance_game_rounds",params={"id":f"eq.{int(room['round_id'])}","select":"id,status,result_bucket","limit":"1"})
                    if rounds and rounds[0].get("result_bucket") is not None:
                        result=db_rpc("chance_group_settle",{"p_room_id":int(room_id),"p_result_bucket":int(rounds[0]["result_bucket"])})
                        if result.get("ok"):
                            send(chat,f"🏁 مسابقه تمام شد!\nبرندگان: {result.get('winners',0)} نفر\nاستخر امتیاز: {int(room.get('total_pool') or 0):,}\nبرای دیدن موجودی، بازی را تازه‌سازی کن.")
                            return
            markup={"inline_keyboard":[[{"text":label,"callback_data":f"chance:group:predict:{room_id}:{i}"}] for i,label in enumerate(CHANCE_BUCKETS)]+[[{"text":"🔄 تازه‌سازی اتاق","callback_data":f"chance:group:room:{room_id}"}]]}
            pred=("ثبت‌شده: "+CHANCE_BUCKETS[int(mine["prediction_bucket"])] if mine.get("prediction_bucket") is not None else "هنوز پیش‌بینی نکردی.")
            send(chat,f"🎯 مسابقه گروهی #{room_id}\nشرکت‌کنندگان: {len(players)}/{room['capacity']}\nمجموع امتیازها: {int(room['total_pool']):,}\nزمان باقی‌مانده: {remaining} ثانیه\nوضعیت تو: {pred}\n\nمحدوده نهایی نمودار را انتخاب کن. برندگان، استخر امتیاز را به‌طور مساوی تقسیم می‌کنند.",markup if mine.get("prediction_bucket") is None else {"inline_keyboard":[[{"text":"🔄 تازه‌سازی اتاق","callback_data":f"chance:group:room:{room_id}"}]]}); return
        if status=="settled":
            send(chat,f"🏁 مسابقه #{room_id} تسویه شده است. نتیجه: {CHANCE_BUCKETS[int(room.get('result_bucket') or 0)]}\nموجودی امتیاز بازی: {int(chance_wallet(chat).get('points') or 0):,}"); return
        send(chat,"این اتاق بسته شده است.")
    except Exception as exc:
        print(f"Chance group page failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ نمایش اتاق ممکن نشد. migration مسابقات گروهی را بررسی کن.")

def chance_group_submit_stake(chat,text):
    state=USER_STATE.setdefault(str(chat),{})
    if state.get("chance_group_step")!="stake": return False
    if text=="/cancel":
        state.pop("chance_group_step",None); state.pop("chance_group_capacity",None); save_user_state()
        send(chat,"درخواست مسابقه لغو شد."); return True
    raw=text.replace(",","").replace("٬","").strip()
    if not raw.isdigit() or not 1<=int(raw)<=1000:
        send(chat,"ورودی باید بین ۱ تا ۱۰۰۰ امتیاز بازی باشد. برای لغو /cancel را بفرست."); return True
    try:
        row=chance_get_round()
        result=db_rpc("chance_group_join",{"p_telegram_id":str(chat),"p_capacity":int(state["chance_group_capacity"]),"p_stake":int(raw),"p_round_id":int(row["id"])})
        state.pop("chance_group_step",None); state.pop("chance_group_capacity",None); save_user_state()
        if not result.get("ok"):
            send(chat,"⛔ "+str(result.get("error","ورود به مسابقه انجام نشد"))); return True
        room_id=int(result["room_id"])
        send(chat,f"✅ درخواستت ثبت شد!\nاتاق: #{room_id}\nشرکت‌کنندگان: {result['players']}/{result['capacity']}\nامتیاز ورودی: {int(raw):,}\nموجودی باقی‌مانده: {int(result.get('points',0)):,}\n\nبرای دیدن وضعیت اتاق از دکمه زیر استفاده کن.",{"inline_keyboard":[[{"text":"👥 مشاهده اتاق","callback_data":f"chance:group:room:{room_id}"}]]})
        if result.get("status")=="matched":
            chance_group_page(chat,room_id)
    except Exception as exc:
        print(f"Chance group join failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ ثبت درخواست انجام نشد. مطمئن شو migration مسابقات گروهی اجرا شده است.")
    return True

def chance_submit_bet(chat,text):
    state=USER_STATE.setdefault(str(chat),{})
    if state.get("chance_bet_step")!="amount": return False
    if text=="/cancel":
        state.pop("chance_bet_step",None); state.pop("chance_bet_round",None); state.pop("chance_bet_bucket",None); save_user_state()
        send(chat,"ثبت پیش‌بینی لغو شد."); return True
    raw=text.replace(",","").replace("٬","").strip()
    if not raw.isdigit() or not 1<=int(raw)<=1000:
        send(chat,"مبلغ باید عددی بین ۱ تا ۱۰۰۰ امتیاز باشد. برای لغو /cancel را بفرست."); return True
    try:
        chosen_bucket=int(state["chance_bet_bucket"])
        result=db_rpc("chance_place_prediction",{"p_telegram_id":str(chat),"p_round_id":int(state["chance_bet_round"]),
          "p_bucket":int(state["chance_bet_bucket"]),"p_wager":int(raw)})
        state.pop("chance_bet_step",None); state.pop("chance_bet_round",None); state.pop("chance_bet_bucket",None); save_user_state()
        if result.get("ok"):
            send(chat,f"✅ پیش‌بینی ثبت شد!\nمحدوده: {CHANCE_BUCKETS[chosen_bucket]}\nشرط: {int(raw)} امتیاز\nموجودی باقی‌مانده: {int(result.get('points',0)):,} امتیاز")
        else: send(chat,"⛔ "+str(result.get("error","ثبت پیش‌بینی انجام نشد")))
        chance_home(chat,{"id":int(chat)})
    except Exception as exc:
        print(f"Chance bet failed: {type(exc).__name__}: {exc}",flush=True)
        send(chat,"⚠️ ثبت پیش‌بینی ناموفق بود. ممکن است دور تمام شده باشد یا migration اجرا نشده باشد.")
    return True


def ai_chat_start(chat):
    state=USER_STATE.setdefault(str(chat),{})
    state["ai_chat_active"]=True
    state["ai_chat_history"]=[]
    save_user_state()
    send(chat,"🤖 گفت‌وگو با هوش مصنوعی فعال شد!\nسؤالت را بفرست تا پاسخ بدهم. برای پایان /end و برای شروع دوباره /newchat را بزن.")

def ai_chat_reply(chat, prompt):
    key=os.environ.get("OPENAI_API_KEY","").strip()
    if not key:
        send(chat,"⚠️ سرویس هوش مصنوعی هنوز به کلید API متصل نشده است. مدیر باید Secret با نام OPENAI_API_KEY را در GitHub ثبت کند.")
        return
    state=USER_STATE.setdefault(str(chat),{})
    history=state.setdefault("ai_chat_history",[])
    history.append({"role":"user","content":prompt[:3500]})
    history=history[-12:]
    payload={
        "model":os.environ.get("OPENAI_MODEL","gpt-4o-mini").strip() or "gpt-4o-mini",
        "messages":[
            {"role":"system","content":"تو دستیار هوشمند ربات افشین هستی. همیشه فارسی روان و دوستانه پاسخ بده، مگر کاربر زبان دیگری بخواهد. پاسخ‌ها دقیق، کاربردی و نسبتاً مختصر باشند. اگر درباره خدمات یا قیمت‌های جاری ربات اطلاعات قطعی نداری، حدس نزن و کاربر را به پشتیبانی راهنمایی کن. هرگز رمز عبور، کد یک‌بارمصرف یا اطلاعات حساس بانکی درخواست نکن. ادعا نکن به حساب یا اطلاعات خصوصی کاربر دسترسی داری."}
        ]+history
    }
    try:
        api("sendChatAction",{"chat_id":chat,"action":"typing"})
        result=http_json("https://api.openai.com/v1/chat/completions",payload,
            {"Authorization":"Bearer "+key,"Content-Type":"application/json"},method="POST",timeout=55)
        answer=result.get("choices",[{}])[0].get("message",{}).get("content","").strip()
        if not answer: raise RuntimeError("AI returned an empty answer")
        history.append({"role":"assistant","content":answer})
        state["ai_chat_history"]=history[-12:]
        save_user_state()
        send(chat,answer,{"keyboard":[[{"text":"🔚 پایان چت هوش مصنوعی"},{"text":"🆕 گفت‌وگوی جدید"}],[{"text":"🔙 بازگشت به منوی اصلی"}]],"resize_keyboard":True})
    except Exception as exc:
        history.pop()
        state["ai_chat_history"]=history
        save_user_state()
        print("AI chat request failed: {}: {}".format(type(exc).__name__,exc),flush=True)
        send(chat,"⚠️ فعلاً پاسخ هوش مصنوعی دریافت نشد. کمی بعد دوباره تلاش کن.")

def menu():
    return {"keyboard":[
        [{"text":"🔐 ورود / ثبت‌نام مشتری"},{"text":"🛡 ورود مدیر"}],
        [{"text":"🤖 چت با هوش مصنوعی"}],
        [{"text":"🎮 لیوان و توپ","web_app":{"url":"https://siamak950.github.io/afshin/"}}],
        [{"text":"🌐 بخش اینترنت"}],
        [{"text":"🎯 شرط‌بندی"}],
        [{"text":"🛍 بخش فروش"}],
        [{"text":"🚪 خروج از حساب"}]
    ],"resize_keyboard":True,"is_persistent":True}

def internet_menu(chat):
    markup={"keyboard":[
        [{"text":"🛒 فروش بسته‌های اینترنتی"},{"text":"📥 دریافت کانفیگ رایگان"}],
        [{"text":"🛰 دریافت پروکسی رایگان"},{"text":"👤 حساب کاربری من"}],
        [{"text":"💰 کیف پول"},{"text":"📦 خریدهای من"}],
        [{"text":"📡 اشتراک‌های فعال"},{"text":"🔄 تعویض کانفیگ"}],
        [{"text":"📊 حجم و زمان باقی‌مانده"},{"text":"📞 پشتیبانی"}],
        [{"text":"🔙 بازگشت به منوی اصلی"}]
    ],"resize_keyboard":True,"is_persistent":True}
    send(chat,"🌐 بخش اینترنت\nفروش بسته‌ها، دریافت کانفیگ و پروکسی و مدیریت اشتراک‌ها:",markup)

def profile_for(user):
    tid = str(user["id"])
    rows = db("profiles", params={"telegram_id":f"eq.{tid}","select":"*","limit":"1"})
    if rows:
        patch = {"first_name":user.get("first_name",""),"last_name":user.get("last_name",""),"username":user.get("username")}
        db("profiles", "PATCH", {"telegram_id":f"eq.{tid}"}, patch, "return=minimal")
        return rows[0]
    payload = {"telegram_id":tid,"first_name":user.get("first_name",""),"last_name":user.get("last_name",""),"username":user.get("username")}
    rows = db("profiles","POST",{"on_conflict":"telegram_id"},payload,"resolution=merge-duplicates,return=representation")
    return rows[0] if rows else payload

def fmt_date(value):
    if not value: return "نامشخص"
    try: return datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception: return str(value)

def account(chat, user):
    if not customer_authenticated(chat):
        begin_customer_access(chat)
        return
    if str(chat) != str(user.get("id", "")):
        send(chat, "🔒 برای حفظ حریم خصوصی، مشاهده حساب فقط در گفت‌وگوی خصوصی با ربات امکان‌پذیر است.", menu())
        return
    if not db_ready():
        send(chat, "👤 پایگاه داده در دسترس نیست.", menu())
        return
    tid = str(user["id"])
    p = profile_for(user)
    customer = db("customer_accounts", params={"telegram_id":f"eq.{tid}", "active":"eq.true", "select":"username,created_at", "limit":"1"})
    admin = db("admin_accounts", params={"telegram_id":f"eq.{tid}", "active":"eq.true", "select":"username,created_at", "limit":"1"}) if is_admin(chat) else []
    orders = db("orders", params={"telegram_id":f"eq.{tid}", "select":"id,product_name,price,status,created_at", "order":"created_at.desc", "limit":"50"})
    subs = db("subscriptions", params={"telegram_id":f"eq.{tid}", "select":"id,order_id,service_type,total_gb,used_gb,starts_at,expires_at,status,config_text,created_at", "order":"created_at.desc", "limit":"30"})
    name = " ".join(x for x in [user.get("first_name"), user.get("last_name")] if x) or "کاربر تلگرام"
    account_name = customer[0].get("username") if customer else (admin[0].get("username") if admin else user.get("username"))
    role = "مدیر اصلی" if is_primary_admin(chat) else ("مدیر" if is_admin(chat) else "مشتری")
    lines = [
        "👤 حساب کاربری شما", "━━━━━━━━━━━━━━",
        f"نوع حساب: {role}",
        f"نام: {name}",
        f"نام کاربری حساب: {account_name or 'ثبت نشده'}",
        f"شناسه تلگرام: {tid}",
        f"تاریخ عضویت: {fmt_date(p.get('created_at'))}",
        f"تعداد سفارش‌ها: {len(orders)}",
        f"تعداد اشتراک‌ها: {len(subs)}"
    ]
    send(chat, "\n".join(lines), menu())
    if orders:
        labels = {"pending":"در انتظار تأیید", "approved":"تأیید شده", "rejected":"رد شده", "cancelled":"لغو شده"}
        order_lines = ["🛒 سفارش‌ها و خریدهای شما", "━━━━━━━━━━━━━━"]
        for o in orders:
            order_lines.append(f"سفارش #{o.get('id')} | {o.get('product_name') or 'بسته'}\nمبلغ: {int(o.get('price') or 0):,}\nوضعیت: {labels.get(o.get('status'), o.get('status'))}\nتاریخ خرید: {fmt_date(o.get('created_at'))}")
        send(chat, "\n\n".join(order_lines), menu())
    if not subs:
        send(chat, "📦 هنوز بسته یا کانفیگ اختصاصی برای این حساب ثبت نشده است.", menu())
        return
    now = datetime.now(timezone.utc)
    for s in subs:
        total = s.get("total_gb")
        used = float(s.get("used_gb") or 0)
        left = max(0.0, float(total) - used) if total is not None else None
        expiry = None
        if s.get("expires_at"):
            try: expiry = datetime.fromisoformat(s["expires_at"].replace("Z", "+00:00"))
            except Exception: expiry = None
        expired = bool(expiry and expiry <= now) or s.get("status") == "expired"
        status = "منقضی شده" if expired else ("فعال" if s.get("status") == "active" else s.get("status") or "نامشخص")
        volume_text = f"{left:.2f} از {float(total):.2f} گیگابایت باقی‌مانده (مصرف: {used:.2f} گیگابایت)" if left is not None else "حجم نامحدود"
        details = [
            f"📡 بسته و کانفیگ اشتراک #{s.get('id')}",
            "━━━━━━━━━━━━━━",
            f"نوع سرویس: {s.get('service_type') or 'VPN'}",
            f"شماره سفارش: #{s.get('order_id')}" if s.get("order_id") else "شماره سفارش: ثبت نشده",
            f"وضعیت: {status}",
            f"حجم: {volume_text}",
            f"تاریخ خرید/ثبت: {fmt_date(s.get('created_at'))}",
            f"شروع اعتبار: {fmt_date(s.get('starts_at'))}",
            f"پایان اعتبار: {fmt_date(s.get('expires_at'))}"
        ]
        if s.get("config_text"):
            details.extend(["", "🔑 کانفیگ خریداری‌شده:", str(s["config_text"])[:1800]])
        send(chat, "\n".join(details), menu())

def wallet_page(chat,user):
    tid=str(user["id"])
    db("wallets","POST",payload={"telegram_id":tid,"balance":0},prefer="resolution=ignore-duplicates,return=minimal")
    rows=db("wallets",params={"telegram_id":f"eq.{tid}","select":"balance","limit":"1"})
    balance=int(rows[0].get("balance") or 0) if rows else 0
    tx=db("wallet_transactions",params={"telegram_id":f"eq.{tid}","select":"amount,description,created_at","order":"created_at.desc","limit":"6"})
    lines=["💰 کیف پول شما","━━━━━━━━━━━━━━",f"موجودی: {balance:,} توکن"]
    for x in tx:
        lines.append(f"• {int(x.get('amount') or 0):+,} توکن | {x.get('description') or 'تراکنش'} | {fmt_date(x.get('created_at'))}")
    markup={"inline_keyboard":[[{"text":"➕ شارژ کیف پول","callback_data":"wallet:topup"}],[{"text":"📜 گردش حساب","callback_data":"wallet:history"}]]}
    send(chat,"\n".join(lines),markup)

def wallet_topup_start(chat):
    USER_STATE.setdefault(str(chat),{})["wallet_topup_step"]="amount"
    save_user_state()
    send(chat,"مبلغ واریز را به تومان وارد کن (حداقل ۱۰٬۰۰۰ و فقط مضرب ۱٬۰۰۰). هر ۱٬۰۰۰ تومان = ۱ توکن.")

def wallet_history(chat,user):
    tx=db("wallet_transactions",params={"telegram_id":f"eq.{user['id']}","select":"amount,description,created_at","order":"created_at.desc","limit":"30"})
    if not tx: send(chat,"هنوز تراکنشی ثبت نشده است.",menu()); return
    lines=["📜 گردش کیف پول"]
    for x in tx:
        lines.append(f"{int(x.get('amount') or 0):+,} توکن | {x.get('description') or 'تراکنش'} | {fmt_date(x.get('created_at'))}")
    send(chat,"\n".join(lines),menu())

def config_change_start(chat,user):
    subs=db("subscriptions",params={"telegram_id":f"eq.{user['id']}","status":"eq.active","select":"id,service_type","order":"created_at.desc","limit":"20"})
    if not subs: send(chat,"اشتراک فعالی برای تعویض کانفیگ پیدا نشد.",menu()); return
    USER_STATE.setdefault(str(chat),{})["config_change_step"]="reason"
    save_user_state()
    lines=["🔄 اشتراک‌های فعال شما:"]+[f"#{x['id']} | {x.get('service_type')}" for x in subs]
    lines.append("شماره اشتراک و دلیل تعویض را به این شکل بفرست: شماره | دلیل")
    send(chat,"\n".join(lines))

def ensure_config_packages():
    """Create the four standard VPN packages if missing; safe to run repeatedly."""
    if not db_ready():
        raise RuntimeError("Supabase is not configured")
    packages = [
        (10, 100),
        (20, 200),
        (50, 300),
        (100, 800),
    ]
    for volume, price in packages:
        rows = db("products", params={
            "volume_gb": f"eq.{volume}",
            "service_type": "eq.VPN",
            "select": "id",
            "order": "id.asc",
            "limit": "1"
        })
        product = {
            "name": f"بسته کانفیگ {volume} گیگ",
            "service_type": "VPN",
            "price": price,
            "volume_gb": volume,
            "duration_days": None,
            "active": True
        }
        if rows:
            db("products", "PATCH", {"id": f"eq.{rows[0]['id']}"}, product, "return=minimal")
        else:
            db("products", "POST", payload=product, prefer="return=minimal")


def shop(chat):
    if not db_ready():
        send(chat,"🛒 فروشگاه موقتاً غیرفعال است؛ اتصال پایگاه داده بعداً راه‌اندازی می‌شود.",menu()); return
    try:
        ensure_config_packages()
        products = db("products",params={"active":"eq.true","select":"id,name,service_type,price,volume_gb,duration_days","order":"created_at.asc"})
    except Exception as exc:
        print(f"Shop package initialization failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat,"⚠️ بارگذاری بسته‌های فروشگاه انجام نشد. اتصال Supabase و دسترسی جدول products را بررسی کن.",menu()); return
    if not products:
        send(chat,"🛒 فروشگاه فعلاً محصول فعالی ندارد. بعداً دوباره سر بزن.",menu()); return
    package_prices = {10:100, 20:200, 50:300, 100:800}
    config_products = []
    other_products = []
    for p in products:
        volume = int(float(p.get("volume_gb") or 0))
        is_config_package = volume in package_prices and any(k in str(p.get("service_type","")).lower() for k in ("vpn","config","کانفیگ","vless","vmess"))
        (config_products if is_config_package else other_products).append(p)
    # Show the four standard packages first, in ascending volume order.
    config_products.sort(key=lambda p: int(float(p.get("volume_gb") or 0)))
    for p in (config_products + other_products)[:20]:
        volume = int(float(p.get("volume_gb") or 0))
        is_config_package = volume in package_prices and any(k in str(p.get("service_type","")).lower() for k in ("vpn","config","کانفیگ","vless","vmess"))
        price = package_prices[volume] if is_config_package else int(p.get("price") or 0)
        title = f"📦 بسته کانفیگ {volume} گیگ" if is_config_package else p["name"]
        state = USER_STATE.setdefault(str(chat), {})
        quantity = max(1, min(20, int(state.get(f"shop_qty_{p['id']}", 1))))
        total_price = price + (quantity - 1) * 10
        text = f"{title}\nنوع: {p.get('service_type','VPN')}\nحجم: {p.get('volume_gb') or 'نامحدود'} GB\nمدت: {p.get('duration_days') or 'نامحدود'} روز\nقیمت پایه (۱ کاربر): {price} توکن\nتعداد کاربران: {quantity}\nمبلغ کل: {total_price} توکن"
        markup={"inline_keyboard":[[{"text":"➖","callback_data":f"qty:{p['id']}:dec"},{"text":f"👤 {quantity} کاربر","callback_data":f"qty:{p['id']}:{quantity}"},{"text":"➕","callback_data":f"qty:{p['id']}:inc"}],[{"text":f"🛍 ثبت سفارش | {total_price} توکن","callback_data":f"buy:{p['id']}:{quantity}"}]]}
        send(chat,text,markup)


def admin_market_catalog(chat):
    rows=db("digital_market_listings",params={"is_admin_product":"eq.true","select":"id,title,category,price_toman,duration_label,stock_quantity,status","order":"created_at.desc","limit":"40"})
    kb=[[{"text":f"#{x['id']} | {str(x.get('title') or '')[:22]} | موجودی {int(x.get('stock_quantity') or 0)}","callback_data":f"admin:market:item:{x['id']}"}] for x in rows or []]
    kb.insert(0,[{"text":"➕ افزودن محصول","callback_data":"admin:market:add"}]); kb.append([{"text":"💳 تنظیم شماره کارت","callback_data":"admin:market:card"},{"text":"🧾 سفارش‌ها","callback_data":"admin:market:orders"}]); kb.append([{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}])
    send(chat,"🛍 مدیریت فروشگاه",{"inline_keyboard":kb})

def admin_market_add_start(chat, cat=None):
    if not is_primary_admin(chat): send(chat,"⛔ فقط مدیر اصلی."); return
    if cat is None:
        send(chat,"دسته محصول را انتخاب کن:",{"inline_keyboard":[[{"text":"🤖 هوش مصنوعی","callback_data":"admin:market:addcat:ai_premium"}],[{"text":"📱 شماره مجازی","callback_data":"admin:market:addcat:virtual_numbers"}],[{"text":"🎨 طراحی","callback_data":"admin:market:addcat:design"}],[{"text":"🎬 ویدئو","callback_data":"admin:market:addcat:video"}],[{"text":"💻 نرم‌افزار","callback_data":"admin:market:addcat:software"}],[{"text":"⬅️ بازگشت","callback_data":"admin:market"}]]}); return
    st=USER_STATE.setdefault(str(chat),{}); st["admin_market_add_category"]=cat; st["admin_market_add_step"]="details"; save_user_state()
    send(chat,"مشخصات را با | جدا کن:\nعنوان | توضیحات | قیمت تومان | مدت اعتبار | موجودی\nمثال: اشتراک یک‌ماهه | فعال‌سازی رسمی | 250000 | ۳۰ روز | 5\nلغو: /cancel")

def admin_market_item(chat, lid):
    rows=db("digital_market_listings",params={"id":f"eq.{lid}","is_admin_product":"eq.true","select":"id,title,price_toman,duration_label,stock_quantity,status","limit":"1"})
    if not rows: send(chat,"محصول پیدا نشد."); return
    p=rows[0]
    send(chat,f"📦 {p['title']}\\nقیمت: {int(p.get('price_toman') or 0):,} تومان\\nاعتبار: {p.get('duration_label') or '-'}\\nموجودی: {int(p.get('stock_quantity') or 0)}\\nوضعیت: {p.get('status')}",{"inline_keyboard":[[{"text":"💰 قیمت","callback_data":f"admin:market:editprice:{lid}"},{"text":"📦 موجودی","callback_data":f"admin:market:editstock:{lid}"}],[{"text":"⏯ فعال/متوقف","callback_data":f"admin:market:toggle:{lid}"}],[{"text":"🗑 حذف","callback_data":f"admin:market:delete:{lid}"}],[{"text":"⬅️ فهرست","callback_data":"admin:market"}]]})

def digital_market(chat, category=None):
    if not db_ready():
        send(chat, "🛍 بازار اکانت‌ها پس از اجرای migration بازار در Supabase فعال می‌شود.", menu()); return
    categories = {
        "ai_premium": "🤖 حساب‌های پرمیوم هوش مصنوعی", "virtual_numbers": "📱 شماره‌های مجازی",
        "design": "🎨 طراحی و گرافیک",
        "video": "🎬 تدوین و ویدئو", "education": "📚 آموزش",
        "gaming": "🎮 بازی", "software": "💻 نرم‌افزار", "other": "📦 سایر"
    }
    if category not in categories:
        markup={"inline_keyboard":[
            [{"text":label,"callback_data":f"market:cat:{key}"}]
            for key,label in categories.items()
        ]}
        markup["inline_keyboard"].append([{"text":"➕ درخواست ثبت محصول","callback_data":"market:sell"}])
        send(chat,"🛍 بخش فروش\n━━━━━━━━━━━━━━\n🤖 خرید و فروش اشتراک‌ها و حساب‌های پرمیوم هوش مصنوعی\n📱 خرید و فروش شماره‌های مجازی\n\nآگهی‌ها پس از بررسی مدیر نمایش داده می‌شوند. فقط اشتراک یا حسابی را عرضه کن که انتقال آن طبق قوانین ارائه‌دهنده مجاز باشد؛ اطلاعات ورود شخصی یا حساب‌های غیرقابل‌انتقال پذیرفته نیست.",markup)
        return
    rows=db("digital_market_listings",params={"category":f"eq.{category}","status":"eq.active","select":"id,title,description,price_toman,duration_label,stock_quantity,is_admin_product","order":"created_at.desc","limit":"20"})
    if not rows:
        send(chat,f"{categories[category]}\n\nفعلاً محصول تأییدشده‌ای در این دسته وجود ندارد.",{"inline_keyboard":[[{"text":"⬅️ بازگشت به بازار","callback_data":"market:home"}]]}); return
    for row in rows:
        stock=int(row.get("stock_quantity") or 0)
        stock_line=f"\nموجودی: {'نامحدود' if not row.get('is_admin_product') else stock}"
        body=f"🛍 {row['title']}\nقیمت: {int(row.get('price_toman') or 0):,} تومان\nاعتبار: {row.get('duration_label') or 'طبق توضیحات'}{stock_line}\n\n{(row.get('description') or '')[:700]}"
        buttons=[] if row.get("is_admin_product") and stock<=0 else [[{"text":"🛒 درخواست خرید","callback_data":f"market:buy:{row['id']}"}]]
        if not buttons: buttons=[[{"text":"⛔ ناموجود","callback_data":"market:home"}]]
        send(chat,body,{"inline_keyboard":buttons})



def auction_close_expired():
    if not db_ready(): return
    now=datetime.now(timezone.utc).isoformat()
    rows=db("auctions","PATCH",{"status":"eq.active","ends_at":"lte."+now},{"status":"ended","updated_at":now},"return=representation")
    for a in rows or []:
        bids=db("auction_bids",params={"auction_id":f"eq.{a['id']}","select":"bidder_telegram_id,bid_amount","order":"bid_amount.desc,created_at.asc","limit":"1"})
        if bids:
            winner=bids[0]
            send(winner["bidder_telegram_id"],f"🏆 مزایده «{a['title']}» تمام شد. پیشنهاد برنده شما {int(winner['bid_amount']):,} توکن است. برای پرداخت و تحویل با فروشنده هماهنگ کن.")
            send(a["seller_telegram_id"],f"🔔 مزایده «{a['title']}» تمام شد. برنده {winner['bidder_telegram_id']} با پیشنهاد {int(winner['bid_amount']):,} توکن است. تسویه خارج از ربات انجام می‌شود.")
        else: send(a["seller_telegram_id"],f"⌛ مزایده «{a['title']}» بدون پیشنهاد تمام شد.")

def auction_create_start(chat,user):
    if not is_primary_admin(chat) or not is_admin(chat): send(chat,"⛔ فقط مدیر اصلی اجازه ایجاد مزایده دارد."); return
    if not db_ready(): send(chat,"⛔ اتصال Supabase فعال نیست."); return
    profile_for(user)
    st=USER_STATE.setdefault(str(chat),{})
    for k in list(st):
        if k.startswith("auction_create_"): st.pop(k,None)
    st["auction_create_step"]="title"; save_user_state()
    send(chat,"🆕 عنوان کالا را بفرست (۳ تا ۱۲۰ نویسه). لغو: /cancel")

def auction_create_finish(chat,photo_id=None):
    from datetime import timedelta
    st=USER_STATE.setdefault(str(chat),{}); now=datetime.now(timezone.utc)
    payload={"seller_telegram_id":str(chat),"title":st["auction_create_title"],"description":st.get("auction_create_description",""),
      "start_price":int(st["auction_create_start_price"]),"current_price":int(st["auction_create_start_price"]),
      "min_increment":int(st["auction_create_increment"]),"starts_at":now.isoformat(),
      "ends_at":(now+timedelta(hours=int(st["auction_create_hours"]))).isoformat(),"status":"active"}
    if photo_id: payload["photo_file_id"]=photo_id
    rows=db("auctions","POST",payload=payload,prefer="return=representation")
    for k in list(st):
        if k.startswith("auction_create_"): st.pop(k,None)
    save_user_state()
    if rows:
        a=rows[0]; send(chat,f"✅ مزایده #{a['id']} ایجاد شد و اکنون فعال است.\n{a['title']} | قیمت پایه: {int(a['start_price']):,} توکن | پایان: {fmt_date(a['ends_at'])}",{"inline_keyboard":[[{"text":"دیدن مزایده‌ها","callback_data":"auction:home"},{"text":"مدیریت","callback_data":"admin:auctions"}]]})
    else: send(chat,"⚠️ ذخیره مزایده انجام نشد. migration را بررسی کن.")

def auction_admin_page(chat):
    if not is_primary_admin(chat): send(chat,"⛔ فقط مدیر اصلی."); return
    auction_close_expired()
    rows=db("auctions",params={"status":"in.(active,ended,cancelled)","select":"id,title,current_price,ends_at,status","order":"created_at.desc","limit":"20"})
    kb=[[{"text":"➕ ایجاد مزایده","callback_data":"admin:auction:create"}]]
    lines=["🛠 مدیریت مزایده‌ها","━━━━━━━━━━━━━━"]
    for a in rows:
        lines.append(f"#{a['id']} {a['title']} | {a['status']} | {int(a['current_price']):,} توکن")
        if a["status"]=="active":
            kb.append([{"text":f"⏹ پایان #{a['id']}","callback_data":f"admin:auction:end:{a['id']}"},
                       {"text":f"❌ لغو #{a['id']}","callback_data":f"admin:auction:cancel:{a['id']}"}])
    if not rows: lines.append("هنوز مزایده‌ای ثبت نشده است.")
    send(chat,"\n".join(lines),{"inline_keyboard":kb})

def auction_list(chat):
    auction_close_expired()
    rows=db("auctions",params={"status":"eq.active","ends_at":"gt."+datetime.now(timezone.utc).isoformat(),"select":"id,title,description,photo_file_id,current_price,start_price,min_increment,ends_at","order":"ends_at.asc","limit":"20"})
    if not rows:
        send(chat,"🔨 فعلاً مزایده فعالی وجود ندارد.",{"inline_keyboard":[[{"text":"🔄 تازه‌سازی","callback_data":"auction:home"}]]}); return
    for a in rows:
        markup={"inline_keyboard":[
          [{"text":"📈 نمودار زنده قیمت","callback_data":f"auction:chart:{a['id']}"},{"text":"👀 دنبال‌کردن","callback_data":f"auction:watch:{a['id']}"}],
          [{"text":"💬 ثبت پیشنهاد","callback_data":f"auction:bid:{a['id']}"}]]}
        caption=f"🔨 {a['title']}\nقیمت شروع: {int(a['start_price']):,} توکن\nبالاترین پیشنهاد: {int(a['current_price']):,} توکن\nحداقل افزایش: {int(a['min_increment']):,} توکن\nپایان: {fmt_date(a['ends_at'])}\n\n{(a.get('description') or '')[:500]}"
        if a.get("photo_file_id"): send_photo(chat,a["photo_file_id"],caption,markup)
        else: send(chat,caption,markup)

def auction_chart_url(auction_id):
    auction=db("auctions",params={"id":f"eq.{auction_id}","select":"id,title,start_price,current_price,min_increment,ends_at,status","limit":"1"})
    if not auction: return None
    bids=db("auction_bids",params={"auction_id":f"eq.{auction_id}","select":"bid_amount,created_at","order":"created_at.asc","limit":"60"})
    labels=[]; values=[]
    for b in bids:
        try: labels.append(datetime.fromisoformat(b["created_at"].replace("Z","+00:00")).astimezone(timezone.utc).strftime("%H:%M:%S"))
        except Exception: labels.append(str(len(labels)+1))
        values.append(int(b["bid_amount"]))
    if not values:
        labels=["شروع"]; values=[int(auction[0]["start_price"])]
    config={"type":"line","data":{"labels":labels,"datasets":[{"label":"قیمت پیشنهاد (توکن)","data":values,"borderColor":"#22c55e","backgroundColor":"rgba(34,197,94,0.15)","fill":True,"tension":0.28,"pointRadius":3}]},"options":{"plugins":{"title":{"display":True,"text":str(auction[0]["title"])[:70]},"legend":{"display":True}},"scales":{"x":{"title":{"display":True,"text":"زمان ثبت پیشنهاد"}},"y":{"beginAtZero":False,"title":{"display":True,"text":"توکن"}}}}}
    return "https://quickchart.io/chart?"+urllib.parse.urlencode({"width":900,"height":440,"format":"png","backgroundColor":"white","c":json.dumps(config,separators=(",",":"),ensure_ascii=False)})

def auction_show_chart(chat, auction_id, notify=False):
    a=db("auctions",params={"id":f"eq.{auction_id}","select":"id,title,current_price,ends_at,status","limit":"1"})
    if not a:
        if not notify: send(chat,"⛔ مزایده پیدا نشد.")
        return
    chart=auction_chart_url(auction_id)
    if not chart:
        if not notify: send(chat,"⛔ ساخت نمودار ممکن نشد.")
        return
    caption=f"📈 نمودار تغییرات قیمت\n{a[0]['title']}\nبالاترین پیشنهاد: {int(a[0]['current_price']):,} توکن\nپایان: {fmt_date(a[0]['ends_at'])}"
    try: send_photo(chat,chart,caption,{"inline_keyboard":[[{"text":"🔄 به‌روزرسانی نمودار","callback_data":f"auction:chart:{auction_id}"},{"text":"💬 پیشنهاد قیمت","callback_data":f"auction:bid:{auction_id}"}]]})
    except Exception as exc:
        print(f"Auction chart delivery failed: {type(exc).__name__}: {exc}",flush=True)
        if not notify: send(chat,"⚠️ ارسال نمودار انجام نشد. کمی بعد دوباره تلاش کن.")

def auction_watch(chat, auction_id):
    db("auction_watchers","POST",payload={"auction_id":int(auction_id),"telegram_id":str(chat)},prefer="resolution=merge-duplicates,return=minimal")
    send(chat,"👀 این مزایده را دنبال می‌کنی. با ثبت هر پیشنهاد جدید، نمودار و قیمت تازه برایت ارسال می‌شود.")
    auction_show_chart(chat,auction_id)

def auction_place_bid(chat, auction_id, amount):
    result=db_rpc("place_auction_bid",{"p_auction_id":int(auction_id),"p_bidder_telegram_id":str(chat),"p_bid_amount":int(amount)})
    if not isinstance(result,dict) or not result.get("ok"):
        reason=(result or {}).get("error","پیشنهاد ثبت نشد") if isinstance(result,dict) else "پیشنهاد ثبت نشد"
        send(chat,f"⛔ {reason}"); return
    send(chat,f"✅ پیشنهاد {int(amount):,} توکن ثبت شد. بالاترین قیمت جدید: {int(result.get('current_price',amount)):,} توکن")
    auction_show_chart(chat,auction_id)
    watchers=db("auction_watchers",params={"auction_id":f"eq.{auction_id}","select":"telegram_id","limit":"100"})
    for watcher in watchers:
        target=str(watcher["telegram_id"])
        if target != str(chat):
            auction_show_chart(target,auction_id,notify=True)


def my_orders(chat, user):
    if not db_ready():
        send(chat,"📦 تاریخچه خریدها تا زمان اتصال پایگاه داده در دسترس نیست.",menu()); return
    rows=db("orders",params={"telegram_id":f"eq.{user['id']}","select":"id,product_name,price,status,created_at","order":"created_at.desc","limit":"20"})
    if not rows: send(chat,"هنوز خریدی ثبت نکرده‌ای.",menu()); return
    labels={"pending":"در انتظار تأیید","approved":"تأیید شده","rejected":"رد شده","cancelled":"لغو شده"}
    lines=["📦 تاریخچه خریدهای شما","━━━━━━━━━━━━━━"]
    for r in rows:
        lines.append(f"#{r['id']} | {r.get('product_name') or 'اشتراک'}\nمبلغ: {r.get('price',0)} | وضعیت: {labels.get(r.get('status'),r.get('status'))}\n{fmt_date(r.get('created_at'))}")
    send(chat,"\n\n".join(lines),menu())

def subscriptions(chat,user):
    if not db_ready():
        send(chat,"📡 نمایش اشتراک‌ها تا زمان اتصال پایگاه داده غیرفعال است.",menu()); return
    rows=db("subscriptions",params={"telegram_id":f"eq.{user['id']}","select":"*","order":"created_at.desc","limit":"30"})
    if not rows: send(chat,"📡 هنوز اشتراک اختصاصی برای حسابت ثبت نشده است.",menu()); return
    lines=["📡 اشتراک‌های شما","━━━━━━━━━━━━━━"]
    for s in rows:
        total=s.get("total_gb")
        used=float(s.get("used_gb") or 0)
        expired=bool(s.get("expires_at") and datetime.fromisoformat(s["expires_at"].replace("Z","+00:00")) <= datetime.now(timezone.utc))
        left=max(0,float(total)-used) if total is not None else None
        lines.append(f"سرویس: {s.get('service_type','VPN')} | وضعیت: {s.get('status')}\nحجم: {left:.2f} از {float(total):.2f} GB باقی‌مانده" if left is not None else f"سرویس: {s.get('service_type','VPN')} | حجم نامحدود\nوضعیت: {s.get('status')}")
        lines.append(f"شروع: {fmt_date(s.get('starts_at'))}\nانقضا: {fmt_date(s.get('expires_at'))}\nوضعیت زمانی: {'منقضی شده' if expired else 'معتبر'}")
        if s.get("config_text"): lines.append("کانفیگ:\n"+s["config_text"][:1200])
        lines.append("━━━━━━━━━━━━━━")
    send(chat,"\n".join(lines),menu())

def request_purchase(chat,user,product_id,quantity=1):
    """Charge the wallet and fulfill the purchase atomically in Supabase."""
    quantity=max(1,min(20,int(quantity)))
    try:
        result=db_rpc("purchase_product_with_wallet", {
            "p_telegram_id":str(user["id"]),
            "p_product_id":int(product_id),
            "p_quantity":quantity
        })
    except Exception as exc:
        print(f"Automatic purchase RPC failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat,"⚠️ خرید خودکار فعلاً در دسترس نیست. لطفاً چند دقیقه بعد دوباره تلاش کن.",menu())
        return "error"
    if not isinstance(result,dict) or not result.get("ok"):
        error=result.get("error","unknown") if isinstance(result,dict) else "unknown"
        if error=="insufficient_balance":
            markup={"inline_keyboard":[[{"text":"➕ شارژ کیف پول","callback_data":"wallet:topup"}]]}
            send(chat,f"💳 موجودی کیف پول کافی نیست.\nموجودی فعلی: {int(result.get('balance',0)):,} توکن\nمبلغ موردنیاز: {int(result.get('required',0)):,} توکن\n\nبرای تکمیل خرید، ابتدا کیف پولت را شارژ کن.",markup)
            return "insufficient_balance"
        elif error=="out_of_stock":
            send(chat,"⛔ موجودی کانفیگ این بسته برای تعداد انتخابی کافی نیست. تعداد کاربران را کمتر کن یا بعداً دوباره امتحان کن.",menu())
            return "out_of_stock"
        elif error=="product_unavailable":
            send(chat,"⛔ این محصول دیگر در دسترس نیست.",menu())
            return "product_unavailable"
        else:
            send(chat,"⛔ خرید انجام نشد. هیچ مبلغی از کیف پول کم نشده است.",menu())
            return "error"
    orders=result.get("orders") or []
    if not orders:
        send(chat,"⛔ خریدی ثبت نشد. اگر مبلغی از کیف پول کم شده، با پشتیبانی تماس بگیر.",menu())
        return "error"
    total=int(result.get("charged",0))
    remaining=int(result.get("balance",0))
    product_name=result.get("product_name","بسته خریداری‌شده")
    for item in orders:
        order_id=item.get("order_id")
        config_text=item.get("config_text")
        if config_text:
            send(chat,
                 f"🎉 خرید شما با موفقیت انجام شد!\n"
                 f"شماره سفارش: #{order_id}\n"
                 f"محصول: {item.get('product_name',product_name)}\n"
                 f"\nکانفیگ اختصاصی شما:\n{config_text}",menu())
        else:
            product_info=db("products",params={"id":f"eq.{product_id}","select":"*","limit":"1"})
            product=product_info[0] if product_info else {"name":product_name}
            delivery_file,delivery_title=product_delivery_file(product)
            send(chat,f"🎉 خرید شما با موفقیت انجام شد!\nشماره سفارش: #{order_id}\nمحصول: {product_name}\n\nفایل خریداری‌شده در حال ارسال است.",menu())
            send_document(chat,delivery_file,f"🎁 سفارش #{order_id} | {delivery_title}")
    log_event(user,"purchase",{"label":product_name,"quantity":len(orders),"total_tokens":total,"order_ids":[x.get("order_id") for x in orders]})
    send(chat,f"✅ پرداخت و فعال‌سازی خودکار انجام شد.\nتعداد کاربران: {len(orders)}\nمبلغ کسرشده: {total:,} توکن\nموجودی باقی‌مانده: {remaining:,} توکن",menu())
    return "success"

def admin_stats(chat):
    if not db_ready():
        send(chat, "⚠️ پایگاه داده وصل نیست؛ گزارش‌ها در دسترس نیستند."); return
    try:
        users = db("profiles", params={"select":"telegram_id", "limit":"1000"})
        since = (datetime.now(timezone.utc) - __import__("datetime").timedelta(days=7)).isoformat()
        events = db("activity_logs", params={"select":"telegram_id,event_type,created_at,details", "created_at":f"gte.{since}", "order":"created_at.desc", "limit":"5000"})
        today = datetime.now(timezone.utc).date().isoformat()
        today_events = [e for e in events if str(e.get("created_at", ""))[:10] == today]
        active_today = len({e.get("telegram_id") for e in today_events})
        active_week = len({e.get("telegram_id") for e in events})
        counts = {}
        for e in events:
            counts[e.get("event_type", "unknown")] = counts.get(e.get("event_type", "unknown"), 0) + 1
        lines = ["📊 گزارش آماری ربات", "━━━━━━━━━━━━━━",
                 f"👥 کل کاربران ثبت‌شده: {len(users)}" + ("+" if len(users) >= 1000 else ""),
                 f"🟢 کاربران فعال امروز: {active_today}",
                 f"📅 کاربران فعال ۷ روز اخیر: {active_week}",
                 f"📥 درخواست دریافت کانفیگ: {counts.get('configs', 0)}",
                 f"🛰 درخواست MTProto: {counts.get('mtproto', 0)}",
                 f"🔌 درخواست SOCKS5: {counts.get('socks5', 0)}",
                 f"📁 دانلود فایل: {counts.get('file_download', 0)}",
                 f"🛒 درخواست خرید: {counts.get('purchase', 0)}",
                 f"💬 پیام‌ها/ورودها: {counts.get('message', 0)}"]
        lines += ["", "برای گزارش یک کاربر: /user شناسه_تلگرام"]
        send(chat, "\n".join(lines))
    except Exception as exc:
        print(f"Stats failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat, "⚠️ گزارش‌گیری انجام نشد. بررسی کن جدول activity_logs در Supabase ساخته شده باشد.")

def admin_user_report(chat, telegram_id):
    if not db_ready():
        send(chat, "⚠️ پایگاه داده وصل نیست؛ گزارش‌ها در دسترس نیستند."); return
    tid = str(telegram_id).strip()
    if not tid.isdigit():
        send(chat, "فرمت: /user شناسه_عددی_تلگرام"); return
    try:
        profiles = db("profiles", params={"telegram_id":f"eq.{tid}", "select":"*", "limit":"1"})
        if not profiles:
            send(chat, "کاربری با این شناسه در جدول کاربران پیدا نشد."); return
        p = profiles[0]
        events = db("activity_logs", params={"telegram_id":f"eq.{tid}", "select":"event_type,created_at,details", "order":"created_at.desc", "limit":"100"})
        orders = db("orders", params={"telegram_id":f"eq.{tid}", "select":"id,status,product_name,created_at", "order":"created_at.desc", "limit":"50"})
        subs = db("subscriptions", params={"telegram_id":f"eq.{tid}", "select":"id,status,service_type,created_at", "order":"created_at.desc", "limit":"50"})
        name = " ".join(x for x in [p.get("first_name"), p.get("last_name")] if x) or "بدون نام"
        counts = {}
        for e in events:
            k=e.get("event_type", "unknown"); counts[k]=counts.get(k,0)+1
        last = fmt_date(events[0].get("created_at")) if events else "ثبت نشده"
        lines = [f"👤 گزارش کاربر {name}", "━━━━━━━━━━━━━━",
                 f"شناسه: {tid}", f"نام کاربری: @{p.get('username') or 'ندارد'}",
                 f"عضویت: {fmt_date(p.get('created_at'))}", f"آخرین فعالیت ثبت‌شده: {last}",
                 f"تعداد رویدادهای ثبت‌شده: {len(events)}",
                 f"📥 کانفیگ: {counts.get('configs',0)} | 🛰 MTProto: {counts.get('mtproto',0)} | 🔌 SOCKS5: {counts.get('socks5',0)}",
                 f"📁 دانلود فایل: {counts.get('file_download',0)}",
                 f"🛒 خریدها: {len(orders)} | 📡 اشتراک‌ها: {len(subs)}", "", "آخرین فعالیت‌ها:"]
        for e in events[:12]:
            detail=e.get("details") or {}
            lines.append(f"• {e.get('event_type')} | {fmt_date(e.get('created_at'))}" + (f" | {detail.get('label')}" if detail.get('label') else ""))
        if orders:
            lines += ["", "آخرین سفارش‌ها:"]
            for o in orders[:5]: lines.append(f"• #{o.get('id')} {o.get('product_name')} | {o.get('status')} | {fmt_date(o.get('created_at'))}")
        send(chat, "\n".join(lines))
    except Exception as exc:
        print(f"User report failed: {type(exc).__name__}: {exc}", flush=True)
        send(chat, "⚠️ گزارش کاربر دریافت نشد. جدول activity_logs را در Supabase بررسی کن.")

def admin_panel(chat):
    if not is_primary_admin(chat):
        pending=db("orders",params={"status":"eq.pending","select":"id","limit":"100"})
        markup={"inline_keyboard":[[{"text":f"🛒 بررسی سفارش‌ها ({len(pending)})","callback_data":"admin:orders"}]]}
        send(chat,"🟢 پنل مدیر معمولی\n━━━━━━━━━━━━━━\nدسترسی شما محدود به مشاهده و بررسی سفارش‌های خرید است.",markup)
        return
    pending=db("orders",params={"status":"eq.pending","select":"id","limit":"100"})
    products=db("products",params={"select":"id","limit":"100"})
    lines=["🔐 پنل مدیریت Afshin VPN","━━━━━━━━━━━━━━",
           f"🛒 سفارش‌های منتظر بررسی: {len(pending)}",
           f"📦 تعداد محصولات ثبت‌شده: {len(products)}",
           "", "از دکمه‌های زیر برای مدیریت ربات استفاده کن."]
    markup={"inline_keyboard":[
        [{"text":f"🛒 درخواست‌های خرید ({len(pending)})","callback_data":"admin:orders"},{"text":"👥 مدیریت کاربران","callback_data":"admin:users"}],
        [{"text":"📦 کانفیگ‌ها و موجودی","callback_data":"admin:stock"},{"text":"🛍 مدیریت فروش","callback_data":"admin:market"}],
        [{"text":"⚙️ تنظیمات و پشتیبانی","callback_data":"admin:settings"},{"text":"📊 آمار ربات","callback_data":"admin:stats"}],
        [{"text":"💰 درخواست‌های شارژ کیف پول","callback_data":"admin:topups"}],
        [{"text":"🛍 مدیریت بازار اکانت‌ها","callback_data":"admin:market"},{"text":"🧾 سفارش‌های فروش","callback_data":"admin:market:orders"}],
        [{"text":"🎯 مدیریت شرط‌بندی و امتیازها","callback_data":"admin:chance"}],
        [{"text":"🧩 راهنمای مدیریت همه بخش‌ها","callback_data":"admin:guide"}]
    ]}
    send(chat,"\n".join(lines),markup)

def admin_users_page(chat):
    rows=db("profiles",params={"select":"telegram_id,first_name,last_name,username,created_at","order":"created_at.desc","limit":"15"})
    if not rows:
        send(chat,"هنوز کاربری ثبت نشده است."); return
    keyboard=[]
    for p in rows:
        tid=str(p["telegram_id"])
        name=" ".join(x for x in [p.get("first_name"),p.get("last_name")] if x) or "بدون نام"
        keyboard.append([{"text":f"{name[:22]} | {tid}","callback_data":f"admin:user:{tid}"}])
    keyboard.append([{"text":"⬅️ بازگشت به پنل","callback_data":"admin:home"}])
    send(chat,"👥 کاربران ربات\nبرای دیدن وضعیت و مدیریت دسترسی، یک کاربر را انتخاب کن:",{"inline_keyboard":keyboard})

def admin_user_card(chat, tid):
    rows=db("profiles",params={"telegram_id":f"eq.{tid}","select":"telegram_id,first_name,last_name,username,created_at","limit":"1"})
    if not rows:
        send(chat,"کاربر پیدا نشد."); return
    p=rows[0]
    access=db("user_access",params={"telegram_id":f"eq.{tid}","select":"blocked,reason","limit":"1"})
    blocked=bool(access and access[0].get("blocked"))
    name=" ".join(x for x in [p.get("first_name"),p.get("last_name")] if x) or "بدون نام"
    status="⛔ مسدود" if blocked else "✅ دسترسی فعال"
    action={"text":"🔓 وصل‌کردن دسترسی","callback_data":f"admin:unblock:{tid}"} if blocked else {"text":"⛔ قطع دسترسی","callback_data":f"admin:block:{tid}"}
    send(chat,f"👤 اطلاعات کاربر\nنام: {name}\nشناسه: {tid}\nنام کاربری: @{p.get('username') or 'ندارد'}\nوضعیت: {status}\nتاریخ عضویت: {fmt_date(p.get('created_at'))}",{"inline_keyboard":[[action],[{"text":"📋 گزارش فعالیت","callback_data":f"admin:report:{tid}"}],[{"text":"⬅️ فهرست کاربران","callback_data":"admin:users"}]]})

def admin_orders_page(chat):
    rows=db("orders",params={"status":"eq.pending","select":"id,telegram_id,product_name,price,created_at","order":"created_at.asc","limit":"30"})
    if not rows:
        send(chat,"✅ هیچ درخواست خرید در انتظار بررسی نیست.",{"inline_keyboard":[[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]}); return
    for o in rows:
        text=f"🛒 درخواست خرید #{o['id']}\nکاربر: {o['telegram_id']}\nمحصول: {o.get('product_name') or 'نامشخص'}\nمبلغ: {o.get('price',0)}\nتاریخ: {fmt_date(o.get('created_at'))}"
        markup={"inline_keyboard":[
            [{"text":"✅ تأیید و ارسال محصول","callback_data":f"admin:approve:{o['id']}"},{"text":"❌ رد درخواست","callback_data":f"admin:reject:{o['id']}"}],
            [{"text":"👤 مشاهده کاربر","callback_data":f"admin:user:{o['telegram_id']}"}]
        ]}
        send(chat,text,markup)

def admin_stock_page(chat):
    """Show independent available inventory for each standard config package."""
    ensure_config_packages()
    products=db("products",params={"active":"eq.true","service_type":"eq.VPN","select":"id,name,volume_gb","order":"volume_gb.asc"})
    lines=["📦 موجودی تفکیکی کانفیگ‌ها","━━━━━━━━━━━━━━"]
    for volume in (10,20,50,100):
        matches=[p for p in products if int(float(p.get("volume_gb") or 0))==volume]
        if not matches:
            lines.append(f"❌ بسته {volume} گیگ: محصول ثبت نشده")
            continue
        product=matches[0]
        available=db("inventory",params={"product_id":f"eq.{product['id']}","status":"eq.available","select":"id","limit":"1000"})
        lines.append(f"🔹 بسته {volume} گیگ\nشناسه محصول: {product['id']}\nکانفیگ آماده: {len(available)} عدد")
    keyboard=[[{"text":f"⚙️ مدیریت بسته {v} گیگ","callback_data":f"admin:pkg:{v}"}] for v in (10,20,50,100)]
    lines += ["","برای مدیریت، افزودن، ویرایش و حذف کانفیگ‌های هر بسته، دکمه همان بسته را بزن."]
    send(chat,"\n".join(lines),{"inline_keyboard":keyboard+[[{"text":"🔄 به‌روزرسانی","callback_data":"admin:stock"}],[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]})
    return
    send(chat,"\n\n".join(lines),{"inline_keyboard":[[{"text":"🔄 به‌روزرسانی موجودی","callback_data":"admin:stock"}],[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]})

def admin_config_package_page(chat, volume):
    """Manage available configs and inspect active subscriptions for one package size."""
    if volume not in (10,20,50,100):
        send(chat,"⛔ بسته نامعتبر است."); return
    products=db("products",params={"active":"eq.true","service_type":"eq.VPN","volume_gb":f"eq.{volume}","select":"id,name,volume_gb","order":"id.asc","limit":"1"})
    if not products:
        send(chat,f"⛔ محصول {volume} گیگ پیدا نشد.",{"inline_keyboard":[[{"text":"⬅️ موجودی بسته‌ها","callback_data":"admin:stock"}]]}); return
    product=products[0]
    items=db("inventory",params={"product_id":f"eq.{product['id']}","status":"eq.available","select":"id,config_text,created_at","order":"id.asc","limit":"15"})
    subs=db("subscriptions",params={"service_type":"eq.VPN","status":"eq.active","total_gb":f"eq.{volume}","select":"id,telegram_id,order_id,total_gb,used_gb,config_text,created_at","order":"created_at.desc","limit":"15"})
    lines=[f"📦 مدیریت کانفیگ‌های بسته {volume} گیگ","━━━━━━━━━━━━━━",
           f"🟢 موجودی آماده: {len(items)} کانفیگ",
           f"👥 کانفیگ‌های فعال کاربران: {len(subs)}"]
    keyboard=[[{"text":"➕ افزودن کانفیگ جدید","callback_data":f"admin:cfgadd:{product['id']}"}]]
    for item in items:
        preview=str(item.get("config_text") or "").replace("\n"," ")[:32]
        lines.append(f"\n🆕 موجودی #{item['id']} | آماده تخصیص\n{preview}")
        keyboard.append([{"text":f"✏️ ویرایش موجودی #{item['id']}","callback_data":f"admin:cfgedit:inv:{item['id']}"},
                         {"text":f"🗑 حذف #{item['id']}","callback_data":f"admin:cfgdel:inv:{item['id']}"}])
    for sub in subs:
        total=float(sub.get("total_gb") or volume)
        used=float(sub.get("used_gb") or 0)
        remaining=max(0,total-used)
        lines.append(f"\n👤 اشتراک #{sub['id']} | کاربر {sub.get('telegram_id')}\nمصرف‌شده: {used:.2f} گیگ | باقی‌مانده: {remaining:.2f} از {total:.2f} گیگابایت")
        keyboard.append([{"text":f"✏️ ویرایش کانفیگ اشتراک #{sub['id']}","callback_data":f"admin:cfgedit:sub:{sub['id']}"},
                         {"text":f"📊 ثبت مصرف #{sub['id']}","callback_data":f"admin:cfgusage:{sub['id']}"},
                         {"text":f"⛔ غیرفعال‌سازی #{sub['id']}","callback_data":f"admin:cfgdel:sub:{sub['id']}"}])
    keyboard += [[{"text":"⬅️ بازگشت به موجودی بسته‌ها","callback_data":"admin:stock"}]]
    send(chat,"\n".join(lines),{"inline_keyboard":keyboard})

def admin_config_edit_start(chat, kind, item_id):
    if kind=="inv":
        rows=db("inventory",params={"id":f"eq.{item_id}","status":"eq.available","select":"id,config_text","limit":"1"})
        if not rows:
            send(chat,"⛔ این کانفیگ آماده پیدا نشد یا قبلاً تخصیص داده شده است."); return
        current=rows[0].get("config_text") or ""
    else:
        rows=db("subscriptions",params={"id":f"eq.{item_id}","status":"eq.active","select":"id,config_text","limit":"1"})
        if not rows:
            send(chat,"⛔ اشتراک فعال پیدا نشد."); return
        current=rows[0].get("config_text") or ""
    state=USER_STATE.setdefault(str(chat),{})
    state["admin_config_step"]="edit"
    state["admin_config_kind"]=kind
    state["admin_config_id"]=int(item_id)
    save_user_state()
    send(chat,f"✏️ متن جدید کانفیگ {kind} #{item_id} را در یک پیام بفرست.\n\nمتن فعلی:\n{current[:900]}\n\nبرای لغو /cancel را بفرست.")

def admin_config_delete_confirm(chat, kind, item_id):
    label="کانفیگ آماده" if kind=="inv" else "اشتراک فعال کاربر"
    send(chat,f"⚠️ مطمئنی {label} شماره #{item_id} حذف/غیرفعال شود؟",{"inline_keyboard":[
        [{"text":"بله، انجام بده","callback_data":f"admin:cfgconfirm:{kind}:{item_id}"}],
        [{"text":"لغو","callback_data":"admin:stock"}]
    ]})

def admin_config_delete(chat, kind, item_id):
    if kind=="inv":
        changed=db("inventory","DELETE",{"id":f"eq.{item_id}","status":"eq.available"} ,prefer="return=representation")
        if changed:
            send(chat,f"🗑 کانفیگ آماده #{item_id} حذف شد.")
        else:
            send(chat,"⛔ کانفیگ پیدا نشد یا قبلاً تخصیص داده شده است.")
    else:
        rows=db("subscriptions",params={"id":f"eq.{item_id}","status":"eq.active","select":"id,telegram_id,config_text","limit":"1"})
        if not rows:
            send(chat,"⛔ اشتراک فعال پیدا نشد."); return
        sub=rows[0]
        db("subscriptions","PATCH",{"id":f"eq.{item_id}","status":"eq.active"},{"status":"disabled"},"return=minimal")
        db("inventory","PATCH",{"assigned_to":f"eq.{sub['telegram_id']}","status":"eq.assigned","config_text":f"eq.{sub.get('config_text') or ''}"},{"status":"disabled"},"return=minimal")
        send(chat,f"⛔ اشتراک #{item_id} غیرفعال شد. سابقه آن برای گزارش‌گیری حفظ شده است.")
        try: send(sub["telegram_id"],f"⚠️ اشتراک شماره #{item_id} توسط مدیریت غیرفعال شد.")
        except Exception: pass

def admin_settings_page(chat):
    rows=db("bot_settings",params={"key":"eq.support_username","select":"value","limit":"1"})
    support=rows[0].get("value") if rows else "@tootayana"
    market_rows=db("bot_settings",params={"key":"eq.market_card_number","select":"value","limit":"1"})
    market_card=market_rows[0].get("value") if market_rows else "ثبت نشده"
    wallet_rows=db("bot_settings",params={"key":"eq.wallet_card","select":"value","limit":"1"})
    wallet_card=wallet_rows[0].get("value") if wallet_rows else "ثبت نشده"
    send(chat,f"⚙️ تنظیمات ربات\n━━━━━━━━━━━━━━\nپشتیبانی فعلی: {support}\n\n💳 شماره کارت بخش فروش: {market_card}\nبرای تغییر شماره کارت فروش، دستور زیر را بفرست:\n/setmarketcard 1234567890123456\n\n💰 شماره کارت شارژ کیف پول: {wallet_card}\nبرای تغییر شماره کارت شارژ کیف پول:\n/setwalletcard شماره_کارت\n\nبرای تغییر آیدی پشتیبانی:\n/setsupport @username\n\nمدیریت محصولات و موجودی: /addproduct و /addstock\nمشاهده موجودی تفکیکی: /stock\nمشاهده آمار: /stats",{"inline_keyboard":[[{"text":"📦 موجودی بسته‌ها","callback_data":"admin:stock"}],[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]})

def is_user_blocked(tid):
    if not db_ready() or str(tid)==ADMIN_ID:
        return False
    try:
        rows=db("user_access",params={"telegram_id":f"eq.{tid}","select":"blocked","limit":"1"})
        return bool(rows and rows[0].get("blocked"))
    except Exception as exc:
        print(f"User access check failed: {type(exc).__name__}: {exc}",flush=True)
        return False

def product_delivery_file(product):
    """Choose the exact downloadable file for the purchased product category."""
    kind = " ".join(str(product.get(k) or "") for k in ("service_type", "name")).lower()
    if any(key in kind for key in ("mtproto", "mt-proto", "تلگرام", "telegram proxy")):
        return "mtproto.txt", "🛰 پروکسی‌های MTProto"
    if any(key in kind for key in ("socks5", "socks 5", "socks", "سوکس")):
        return "socks5.txt", "🔌 پروکسی‌های SOCKS5"
    # VPN / V2Ray / Xray products are delivered from the config list.
    return "configs.txt", "📥 کانفیگ‌های VPN"

def admin_command(chat, text):
    if not is_admin(chat):
        send(chat,"⛔ ابتدا از گزینه «🔐 ورود مدیران» وارد حساب مدیریت شو."); return
    if not db_ready():
        send(chat,"⚠️ پایگاه داده هنوز وصل نیست؛ دستورات مدیریت فروش و اشتراک موقتاً غیرفعال‌اند.")
        return
    cmd,_,arg=text.partition(" ")
    if not is_primary_admin(chat) and cmd not in ("/admin", "/approve", "/reject"):
        send(chat,"⛔ این دستور فقط برای مدیر اصلی فعال است."); return
    if cmd=="/admin": admin_panel(chat); return
    if cmd=="/setmarketcard":
        card=arg.strip().replace(" ","")
        if not card.isdigit() or len(card)!=16:
            send(chat,"فرمت: /setmarketcard 1234567890123456"); return
        db("bot_settings","POST",payload={"key":"market_card_number","value":card},prefer="resolution=merge-duplicates,return=minimal")
        send(chat,"شماره کارت مقصد بازار ذخیره شد."); return
    if cmd=="/setwalletcard":
        card=arg.strip()
        if len(card)<10 or len(card)>40:
            send(chat,"فرمت: /setwalletcard شماره_کارت"); return
        db("bot_settings","POST",payload={"key":"wallet_card","value":card},prefer="resolution=merge-duplicates,return=minimal")
        send(chat,"✅ شماره کارت شارژ کیف پول ذخیره شد."); return
    if cmd=="/topups":
        rows=db("wallet_topups",params={"status":"eq.pending","select":"id,telegram_id,amount,receipt_file_id,created_at","order":"created_at.desc","limit":"20"})
        if not rows:
            send(chat,"📭 هیچ درخواست شارژِ در انتظار بررسی وجود ندارد."); return
        send(chat,f"💰 {len(rows)} درخواست شارژ در انتظار بررسی:")
        for row in rows:
            tid=int(row["id"])
            markup={"inline_keyboard":[[{"text":"✅ تأیید شارژ","callback_data":f"wallet:approve:{tid}"},{"text":"❌ رد درخواست","callback_data":f"wallet:reject:{tid}"}]]}
            caption=f"💰 درخواست شارژ #{tid}\nکاربر: {row['telegram_id']}\nمبلغ: {int(row['amount']):,} تومان\nثبت: {fmt_date(row.get('created_at'))}"
            if row.get("receipt_file_id"):
                send_photo(chat,row["receipt_file_id"],caption,markup)
            else:
                send(chat,caption+"\n⚠️ تصویر رسید ذخیره نشده است.",markup)
        return
    if cmd=="/setsupport":
        handle=arg.strip().lstrip("@")
        if not handle or not all(ch.isalnum() or ch=="_" for ch in handle):
            send(chat,"فرمت: /setsupport @username"); return
        db("bot_settings","POST",payload={"key":"support_username","value":"@"+handle},prefer="resolution=merge-duplicates,return=minimal")
        send(chat,"✅ آیدی پشتیبانی ربات به‌روزرسانی شد."); return
    if cmd=="/adminadd":
        if str(chat) != ADMIN_ID:
            send(chat, "⛔ فقط مدیر اصلی می‌تواند مدیر جدید تعریف کند."); return
        parts=arg.split("|")
        if len(parts)!=3 or not all(x.strip() for x in parts):
            send(chat, "فرمت: /adminadd نام_کاربری|رمز_عبور|شناسه_تلگرام"); return
        username,password,telegram_id=[x.strip() for x in parts]
        if len(password)<10 or not telegram_id.isdigit():
            send(chat, "رمز باید حداقل ۱۰ کاراکتر و شناسه تلگرام عددی باشد."); return
        salt,digest=password_hash(password)
        try:
            db("admin_accounts","POST",payload={"username":username,"telegram_id":telegram_id,"password_salt":salt,"password_hash":digest,"active":True},prefer="resolution=merge-duplicates,return=minimal")
            send(chat, "✅ حساب مدیر ساخته شد. رمز به‌صورت هش ذخیره شده است.")
        except Exception as exc:
            print(f"Admin account creation failed: {type(exc).__name__}: {exc}", flush=True)
            send(chat, "⚠️ ساخت حساب مدیر انجام نشد. جدول admin_accounts و یکتا بودن نام کاربری/شناسه را بررسی کن.")
        return
    if cmd=="/adminapprove":
        if str(chat) != ADMIN_ID:
            send(chat, "⛔ فقط مدیر اصلی می‌تواند درخواست مدیر را تأیید کند."); return
        username=arg.strip()
        if not username:
            send(chat, "فرمت: /adminapprove نام_کاربری"); return
        rows=db("admin_accounts","PATCH",{"username":f"eq.{username}","active":"eq.false"},{"active":True},"return=representation")
        if rows:
            send(chat, f"✅ حساب مدیر «{username}» فعال شد.")
            try:
                send(rows[0]["telegram_id"], "🎉 درخواست مدیریتت تأیید شد. حالا از بخش «ورود مدیران» با نام کاربری و رمز ثبت‌شده وارد شو.", menu())
            except Exception: pass
        else:
            send(chat, "درخواست فعالِ در انتظار تأیید با این نام کاربری پیدا نشد.")
        return
    if cmd=="/adminremove":
        if str(chat) != ADMIN_ID:
            send(chat, "⛔ فقط مدیر اصلی می‌تواند مدیر حذف کند."); return
        username=arg.strip()
        if not username:
            send(chat, "فرمت: /adminremove نام_کاربری"); return
        db("admin_accounts","PATCH",{"username":f"eq.{username}"},{"active":False},"return=minimal")
        send(chat, "✅ دسترسی این مدیر غیرفعال شد."); return
    if cmd=="/stats": admin_stats(chat); return
    if cmd=="/user":
        admin_user_report(chat, arg); return
    if cmd=="/stock":
        try: admin_stock_page(chat)
        except Exception as exc:
            print(f"Inventory overview failed: {type(exc).__name__}: {exc}", flush=True)
            send(chat,"⚠️ دریافت موجودی انجام نشد. جدول‌های products و inventory را بررسی کن.")
        return
    if cmd=="/addproduct":
        parts=arg.split("|")
        if len(parts)!=5: send(chat,"فرمت: /addproduct نام|نوع|قیمت|حجمGB|روز"); return
        name,kind,price,volume,days=parts
        row={"name":name.strip(),"service_type":kind.strip(),"price":int(price),"volume_gb":None if volume.strip().lower()=="unlimited" else float(volume),"duration_days":None if days.strip().lower()=="unlimited" else int(days),"active":True}
        db("products","POST",payload=row,prefer="return=representation")
        send(chat,"✅ محصول ساخته شد."); return
    if cmd=="/addstock":
        parts=arg.split("|",1)
        if len(parts)!=2 or not parts[1].strip():
            send(chat,"فرمت: /addstock شناسه_محصول|متن_کانفیگ\nبرای دیدن شناسه و موجودی هر بسته دستور /stock را بزن.")
            return
        try:
            product_id=int(parts[0].strip())
            products=db("products",params={"id":f"eq.{product_id}","active":"eq.true","select":"id,name,volume_gb,service_type","limit":"1"})
            if not products:
                send(chat,"⛔ محصول فعالی با این شناسه پیدا نشد. برای دیدن شناسه بسته‌ها /stock را بزن.")
                return
            product=products[0]
            kind=str(product.get("service_type") or "").lower()
            volume=int(float(product.get("volume_gb") or 0))
            if volume not in (10,20,50,100) or not any(k in kind for k in ("vpn","config","کانفیگ","vless","vmess")):
                send(chat,"⛔ این شناسه مربوط به بسته کانفیگ ۱۰، ۲۰، ۵۰ یا ۱۰۰ گیگ نیست. موجودی این بخش جداگانه مدیریت می‌شود.")
                return
            db("inventory","POST",payload={"product_id":product_id,"config_text":parts[1].strip(),"status":"available"},prefer="return=minimal")
            available=db("inventory",params={"product_id":f"eq.{product_id}","status":"eq.available","select":"id","limit":"1000"})
            send(chat,f"✅ یک کانفیگ به موجودی بسته {volume} گیگ اضافه شد.\nشناسه محصول: {product_id}\nموجودی آماده این بسته: {len(available)} عدد\n\nبرای مشاهده موجودی همه بسته‌ها /stock را بزن.")
        except Exception as exc:
            print(f"Add inventory failed: {type(exc).__name__}: {exc}",flush=True)
            send(chat,"⚠️ افزودن کانفیگ انجام نشد. شناسه محصول و اتصال پایگاه داده را بررسی کن.")
        return
    if cmd in ("/approve","/reject"):
        oid=int(arg.strip())
        orders=db("orders",params={"id":f"eq.{oid}","select":"*","limit":"1"})
        if not orders: send(chat,"سفارش پیدا نشد."); return
        order=orders[0]
        if order.get("status") != "pending":
            send(chat,"این سفارش قبلاً بررسی شده است."); return
        if cmd=="/reject":
            changed=db("orders","PATCH",{"id":f"eq.{oid}","status":"eq.pending"},{"status":"rejected"},"return=representation")
            if changed: send(order["telegram_id"],f"❌ سفارش #{oid} تأیید نشد.")
            send(chat,"سفارش رد شد." if changed else "این سفارش قبلاً بررسی شده است."); return
        products=db("products",params={"id":f"eq.{order['product_id']}","select":"*","limit":"1"})
        if not products: send(chat,"⛔ محصول این سفارش پیدا نشد."); return
        product=products[0]
        delivery_file, delivery_title=product_delivery_file(product)
        # Proxy categories are delivered directly from their matching list file;
        # they do not consume VPN configuration inventory or create VPN subscriptions.
        kind=" ".join(str(product.get(k) or "") for k in ("service_type","name")).lower()
        is_proxy=delivery_file in ("mtproto.txt","socks5.txt")
        if is_proxy:
            changed=db("orders","PATCH",{"id":f"eq.{oid}","status":"eq.pending"},{"status":"approved"},"return=representation")
            if not changed: send(chat,"این سفارش قبلاً بررسی شده است."); return
            send(order["telegram_id"],f"🎉 سفارش #{oid} تأیید شد!\nمحصول: {order.get('product_name') or product.get('name')}\n\nفایل اختصاصی بخش {delivery_title} برایت ارسال می‌شود.",menu())
            send_document(order["telegram_id"],delivery_file,f"🎁 سفارش #{oid} | {delivery_title}")
            send(chat,f"✅ سفارش #{oid} تأیید شد و فایل {delivery_file} برای مشتری ارسال شد."); return
        stock=db("inventory",params={"product_id":f"eq.{order['product_id']}","status":"eq.available","select":"*","order":"id.asc","limit":"1"})
        if not stock: send(chat,"⛔ برای این محصول کانفیگ اختصاصی موجود نیست. ابتدا /addstock بزن."); return
        item=stock[0]
        # Reserve one unique config before activating the order.
        reserved=db("inventory","PATCH",{"id":f"eq.{item['id']}","status":"eq.available"},{"status":"assigned","assigned_to":order["telegram_id"]},"return=representation")
        if not reserved: send(chat,"⛔ این کانفیگ هم‌زمان به سفارش دیگری اختصاص داده شد؛ دوباره بررسی کن."); return
        expiry=None
        if product.get("duration_days"):
            from datetime import timedelta
            expiry=(datetime.now(timezone.utc)+timedelta(days=int(product["duration_days"]))).isoformat()
        sub={"telegram_id":order["telegram_id"],"order_id":oid,"service_type":product.get("service_type","VPN"),"total_gb":product.get("volume_gb"),"used_gb":0,"starts_at":datetime.now(timezone.utc).isoformat(),"expires_at":expiry,"status":"active","config_text":item["config_text"]}
        db("subscriptions","POST",payload=sub,prefer="return=minimal")
        changed=db("orders","PATCH",{"id":f"eq.{oid}","status":"eq.pending"},{"status":"approved"},"return=representation")
        if not changed:
            send(chat,"⚠️ وضعیت سفارش تغییر کرده؛ برای جلوگیری از ارسال تکراری، با پشتیبانی فنی بررسی کن."); return
        send(order["telegram_id"],f"🎉 سفارش #{oid} تأیید شد!\n\nاشتراک شما فعال شد.\nنوع: {sub['service_type']}\nحجم: {product.get('volume_gb') or 'نامحدود'} GB\nمدت: {product.get('duration_days') or 'نامحدود'} روز\n\nکانفیگ اختصاصی:\n{item['config_text']}",menu())
        send_document(order["telegram_id"],delivery_file,f"📦 فایل بخش خریداری‌شده | سفارش #{oid} | {delivery_title}")
        send(chat,f"✅ سفارش #{oid} تأیید شد؛ اشتراک فعال و فایل {delivery_file} برای مشتری ارسال شد."); return
    if cmd=="/setusage":
        parts=arg.split("|")
        if len(parts)!=2: send(chat,"فرمت: /setusage شناسه_اشتراک|حجم_مصرفیGB"); return
        db("subscriptions","PATCH",{"id":f"eq.{int(parts[0])}"},{"used_gb":float(parts[1])},"return=minimal")
        send(chat,"✅ میزان مصرف به‌روزرسانی شد."); return
    send(chat,"دستور مدیریت نامعتبر است. /admin")

def handle_message(message):
    chat=str(message.get("chat",{}).get("id",""))
    user=message.get("from",{})
    text=(message.get("text") or "").strip()
    state=USER_STATE.setdefault(str(chat),{})
    if str(chat) != str(user.get("id","")):
        send(chat,"🔒 برای امنیت حساب و رمز عبور، ربات را در گفت‌وگوی خصوصی باز کن.")
        return
    # Logout must take priority over unfinished login/registration forms.
    if text in ("🚪 خروج از حساب کاربری", "/logout"):
        perform_logout(chat)
        return
    if text == "/start":
        if is_primary_admin(chat):
            USER_STATE.setdefault(str(chat),{}).pop("admin_main_logged_out",None)
            save_user_state()
            send(chat,"🌟 خوش برگشتی! ورود مدیر فعال است. برای دیدن هر بخش، دکمه مربوطه را از منوی پایین انتخاب کن.",menu()); return
        if db_ready(): profile_for(user)
        if customer_authenticated(chat):
            send(chat,"🌟 خوش برگشتی! حسابت فعاله. هر بخش رو فقط با انتخاب دکمه مربوطه باز کن.",menu())
        else:
            send(chat,"🌟 به Afshin VPN Manager خوش آمدی! برای ادامه وارد حساب شو یا حساب مشتری بساز.",menu()); begin_customer_access(chat)
        return
    if state.get("ai_chat_active"):
        if text in ("/end","🔚 پایان چت هوش مصنوعی","🔙 بازگشت به منوی اصلی"):
            state["ai_chat_active"]=False; state["ai_chat_history"]=[]; save_user_state()
            send(chat,"گفت‌وگوی هوش مصنوعی پایان یافت.",menu()); return
        if text in ("/newchat","🆕 گفت‌وگوی جدید"):
            state["ai_chat_history"]=[]
            save_user_state()
            send(chat,"🆕 گفت‌وگوی تازه شروع شد. سؤالت را بفرست."); return
        # A tap on any main-menu button must leave AI mode and run that menu action.
        # Recognize every reply-keyboard button so no menu action is swallowed by AI mode.
        main_menu_buttons = {
            "🔐 ورود / ثبت‌نام مشتری","🛡 ورود مدیر","🤖 چت با هوش مصنوعی",
            "🌐 بخش اینترنت","🎯 شرط‌بندی","🛍 بخش فروش","🚪 خروج از حساب",
            "🚪 خروج از حساب کاربری","🔙 بازگشت به منوی اصلی",
            "🛒 فروش بسته‌های اینترنتی","📥 دریافت کانفیگ رایگان",
            "🛰 دریافت پروکسی رایگان","👤 حساب کاربری من","💰 کیف پول",
            "📦 خریدهای من","📡 اشتراک‌های فعال","🔄 تعویض کانفیگ",
            "📊 حجم و زمان باقی‌مانده","📞 پشتیبانی",
            "🔚 پایان چت هوش مصنوعی","🆕 گفت‌وگوی جدید"
        }
        if text in main_menu_buttons or text.startswith("/"):
            state["ai_chat_active"]=False
            state["ai_chat_history"]=[]
            save_user_state()
        elif text:
            ai_chat_reply(chat,text); return
    if text in ("🤖 چت با هوش مصنوعی","/ai"):
        ai_chat_start(chat); return
    if state.get("market_card_edit"):
        if text=="/cancel": state.pop("market_card_edit",None); save_user_state(); send(chat,"لغو شد."); return
        card="".join(ch for ch in text if ch.isdigit())
        if len(card)!=16: send(chat,"شماره کارت ۱۶ رقمی وارد کن. لغو: /cancel"); return
        db("bot_settings","POST",payload={"key":"market_card_number","value":card},prefer="resolution=merge-duplicates,return=minimal")
        state.pop("market_card_edit",None); save_user_state(); send(chat,"✅ شماره کارت ذخیره شد."); return
    if state.get("admin_market_add_step")=="details":
        if text=="/cancel": state.pop("admin_market_add_step",None); state.pop("admin_market_add_category",None); save_user_state(); send(chat,"لغو شد."); return
        p=[x.strip() for x in text.split("|")]
        if len(p)!=5 or not p[0] or not p[1] or not p[2].replace(",","").isdigit() or not p[4].isdigit() or int(p[2].replace(",",""))<1 or int(p[4])<0: send(chat,"قالب: عنوان | توضیحات | قیمت تومان | مدت اعتبار | موجودی"); return
        profile_for(user)
        db("digital_market_listings","POST",payload={"seller_telegram_id":str(chat),"category":state["admin_market_add_category"],"title":p[0],"description":p[1],"price_tokens":1,"price_toman":int(p[2].replace(",","")),"duration_label":p[3],"delivery_method":"manual","status":"active","is_admin_product":True,"stock_quantity":int(p[4])},prefer="return=minimal")
        state.pop("admin_market_add_step",None); state.pop("admin_market_add_category",None); save_user_state(); send(chat,"✅ محصول اضافه شد.",{"inline_keyboard":[[{"text":"🛍 مدیریت فروشگاه","callback_data":"admin:market"}]]}); return
    if state.get("admin_market_edit_step"):
        if text=="/cancel": state.pop("admin_market_edit_step",None); state.pop("admin_market_edit_id",None); save_user_state(); send(chat,"لغو شد."); return
        step=state["admin_market_edit_step"]; raw=text.replace(",","").strip()
        if not raw.isdigit() or (step=="price" and int(raw)<1): send(chat,"عدد معتبر وارد کن. لغو: /cancel"); return
        lid=int(state["admin_market_edit_id"]); col="price_toman" if step=="price" else "stock_quantity"
        db("digital_market_listings","PATCH",{"id":f"eq.{lid}","is_admin_product":"eq.true"},{col:int(raw),"updated_at":datetime.now(timezone.utc).isoformat()},"return=minimal")
        state.pop("admin_market_edit_step",None); state.pop("admin_market_edit_id",None); save_user_state(); send(chat,"✅ محصول ویرایش شد."); return
    if state.get("market_order_receipt_listing_id"):
        if text=="/cancel":
            state.pop("market_order_receipt_listing_id",None); save_user_state(); send(chat,"ثبت سفارش لغو شد."); return
        if len(text)<8 or len(text)>1500:
            send(chat,"متن رسید باید بین ۸ تا ۱۵۰۰ نویسه باشد. دوباره بفرست یا /cancel بزن."); return
        try:
            lid=int(state["market_order_receipt_listing_id"])
            items=db("digital_market_listings",params={"id":f"eq.{lid}","status":"eq.active","select":"id,title,seller_telegram_id,price_toman,stock_quantity,is_admin_product","limit":"1"})
            if not items: raise RuntimeError("listing unavailable")
            item=items[0]
            if item.get("is_admin_product") and int(item.get("stock_quantity") or 0)<=0: raise RuntimeError("out of stock")
            created=db("digital_market_orders","POST",payload={"listing_id":lid,"buyer_telegram_id":str(chat),"seller_telegram_id":str(item["seller_telegram_id"]),"price_tokens":1,"price_toman":int(item["price_toman"]),"receipt_text":text,"status":"awaiting_admin"},prefer="return=representation")
            oid=created[0]["id"]; state.pop("market_order_receipt_listing_id",None); save_user_state()
            send(chat,"سفارش #{} ثبت شد. رسید برای مدیر ارسال شد. پس از تأیید واریز، تحویل محصول شروع می‌شود.".format(oid))
            if ADMIN_ID: send(ADMIN_ID,"رسید سفارش بازار #{}\nمحصول: {}\nمبلغ: {:,} تومان\nخریدار: {}\nفروشنده: {}\n\nرسید:\n{}".format(oid,item["title"],int(item["price_toman"]),chat,item["seller_telegram_id"],text[:1200]),{"inline_keyboard":[[{"text":"🛒 بررسی سفارش‌ها","callback_data":"admin:market:orders"}]]})
        except Exception as exc:
            print("Marketplace receipt failed: {}".format(exc),flush=True); send(chat,"ثبت سفارش انجام نشد. کمی بعد دوباره تلاش کن.")
        return
    if state.get("market_sell_step") == "details":
        if text == "/cancel":
            state.pop("market_sell_step",None); state.pop("market_sell_category",None); save_user_state()
            send(chat,"ثبت آگهی لغو شد."); return
        parts=[x.strip() for x in text.split("|")]
        if len(parts)!=4 or not parts[0] or not parts[1] or not parts[2].isdigit() or int(parts[2])<1 or len(parts[0])>100 or len(parts[1])>2000 or len(parts[3])>80:
            send(chat,"قالب درست نیست. چهار بخش را با | جدا کن و قیمت را عدد مثبت وارد کن. لغو: /cancel"); return
        try:
            if not db_ready(): raise RuntimeError("Supabase is not configured")
            profile_for(user)
            db("digital_market_listings","POST",payload={"seller_telegram_id":str(chat),"category":state.get("market_sell_category"),"title":parts[0],"description":parts[1],"price_tokens":1,"price_toman":int(parts[2].replace(",","").replace("٬","")),"duration_label":parts[3],"delivery_method":"manual","status":"pending"},prefer="return=minimal")
            state.pop("market_sell_step",None); state.pop("market_sell_category",None); save_user_state()
            send(chat,"✅ آگهی ثبت شد و برای بررسی مدیر ارسال شد. پس از تأیید در فهرست فروش نمایش داده می‌شود.",menu())
            if ADMIN_ID: send(ADMIN_ID,f"🛍 آگهی فروش جدید\nفروشنده: {chat}\nعنوان: {parts[0]}\nبرای بررسی به پنل مدیریت بازار برو.")
        except Exception as exc:
            print(f"Marketplace listing submission failed: {type(exc).__name__}: {exc}",flush=True)
            send(chat,"⚠️ ثبت آگهی انجام نشد. migration بازار را بررسی کن.")
        return
    if customer_login_message(chat,text,message.get("message_id")): return
    if customer_registration_message(chat,text,message.get("message_id")): return
    if admin_login_message(chat,text,message.get("message_id")): return
    if admin_registration_message(chat,text,message.get("message_id")): return
    if not is_primary_admin(chat) and not is_admin(chat) and not customer_authenticated(chat):
        if text in ("🔐 ورود مدیران","🛡 ورود مدیر"):
            begin_admin_login(chat); return
        if text in ("🔐 ورود / ثبت‌نام مشتری","🔐 ورود یا ثبت‌نام"):
            begin_customer_access(chat); return
        begin_customer_access(chat); return
    if not text:
        if message.get("photo") and state.get("auction_create_step")=="photo":
            if not is_primary_admin(chat): send(chat,"⛔ فقط مدیر اصلی."); return
            try: auction_create_finish(chat,message["photo"][-1].get("file_id"))
            except Exception as exc: print(f"Auction creation failed: {exc}",flush=True); send(chat,"⚠️ ساخت مزایده ناموفق بود. migration دیتابیس را اجرا کن.")
            return
        if message.get("photo") and state.get("wallet_topup_step")=="receipt":
            amount=int(state.get("wallet_topup_amount") or 0)
            photo_id=message["photo"][-1].get("file_id")
            rows=db("wallet_topups","POST",payload={"telegram_id":str(user["id"]),"amount":amount,"receipt_file_id":photo_id,"status":"pending"},prefer="return=representation")
            topup_id=rows[0]["id"]
            state.pop("wallet_topup_step",None); state.pop("wallet_topup_amount",None); save_user_state()
            send(chat,f"✅ رسید ثبت شد. درخواست شارژ #{topup_id} در انتظار تأیید است.",menu())
            if ADMIN_ID:
                markup={"inline_keyboard":[[{"text":"✅ تأیید شارژ","callback_data":f"wallet:approve:{topup_id}"},{"text":"❌ رد درخواست","callback_data":f"wallet:reject:{topup_id}"}]]}
                send_photo(ADMIN_ID,photo_id,f"💰 شارژ #{topup_id} | کاربر {user['id']} | واریزی {amount:,} تومان | {amount//1000:,} توکن",markup)
            return
        return
    if state.get("football_search_step")=="league":
        state.pop("football_search_step",None); save_user_state()
        if text=="/cancel":
            send(chat,"جست‌وجو لغو شد."); return
        if not 2<=len(text)<=80:
            send(chat,"نام لیگ را بین ۲ تا ۸۰ نویسه وارد کن یا /cancel بزن.")
            state["football_search_step"]="league"; save_user_state(); return
        football_league_search(chat,text); return
    if football_submit_bet(chat,text): return
    if chance_group_submit_stake(chat,text): return
    if chance_submit_bet(chat,text): return
    if state.get("chance_admin_step"):
        if not is_primary_admin(chat):
            state.pop("chance_admin_step",None); save_user_state(); send(chat,"⛔ فقط مدیر اصلی مجاز است."); return
        step=state.get("chance_admin_step")
        if text=="/cancel":
            state.pop("chance_admin_step",None); save_user_state(); send(chat,"عملیات لغو شد."); return
        try:
            if step=="entry":
                value=int(text.replace(",","").replace("٬","").strip())
                if not 1<=value<=1000: raise ValueError("range")
                db("chance_admin_settings","PATCH",{"id":"eq.1"},{"group_entry_points":value,"updated_at":datetime.now(timezone.utc).isoformat()},"return=minimal")
                state.pop("chance_admin_step",None); save_user_state()
                send(chat,f"✅ مبلغ ورود مسابقات گروهی روی {value:,} امتیاز تنظیم شد.")
                chance_admin_panel(chat); return
            if step=="player_delta":
                tid=str(state.get("chance_admin_target") or "")
                delta=int(text.replace(",","").replace("٬","").strip())
                if not tid.isdigit() or delta==0 or abs(delta)>1000000: raise ValueError("range")
                result=db_rpc("chance_admin_adjust_points",{"p_telegram_id":tid,"p_delta":delta,"p_admin_telegram_id":str(chat),"p_reason":"تغییر امتیاز از پنل مدیریت"})
                if not result.get("ok"): send(chat,"⛔ "+str(result.get("error","تغییر امتیاز انجام نشد"))); return
                state.pop("chance_admin_step",None); state.pop("chance_admin_target",None); save_user_state()
                points=int(result.get("points") or 0)
                send(chat,f"✅ موجودی بازیکن {tid} به‌روزرسانی شد.\nتغییر: {delta:+,}\nموجودی جدید: {points:,} امتیاز")
                try: send(tid,f"ℹ️ امتیاز بازی شما توسط مدیر تغییر کرد. موجودی جدید: {points:,}")
                except Exception: pass
                chance_admin_player_history(chat,tid); return
            if step=="player":
                parts=text.split("|",1)
                if len(parts)!=2 or not parts[0].strip(): raise ValueError("format")
                tid=parts[0].strip(); delta=int(parts[1].replace(",","").replace("٬","").strip())
                if delta==0:
                    current=db("chance_game_wallets",params={"telegram_id":f"eq.{tid}","select":"points","limit":"1"})
                    balance=int(current[0].get("points") or 0) if current else 0
                    state.pop("chance_admin_step",None); save_user_state()
                    send(chat,f"👤 بازیکن {tid}\nموجودی امتیاز بازی: {balance:,}")
                    chance_admin_panel(chat); return
                result=db_rpc("chance_admin_adjust_points",{"p_telegram_id":tid,"p_delta":delta,"p_admin_telegram_id":str(chat),"p_reason":"تغییر امتیاز از پنل مدیریت"})
                if not result.get("ok"): send(chat,"⛔ "+str(result.get("error","تغییر امتیاز انجام نشد"))); return
                state.pop("chance_admin_step",None); save_user_state()
                send(chat,f"✅ امتیاز بازیکن {tid} تغییر کرد.\nموجودی جدید: {int(result.get('points') or 0):,} امتیاز")
                try: send(tid,f"ℹ️ امتیاز بازی شما توسط مدیریت تغییر کرد. موجودی جدید: {int(result.get('points') or 0):,}")
                except Exception: pass
                chance_admin_panel(chat); return
        except Exception:
            send(chat,"⛔ ورودی نامعتبر است. عدد معتبر وارد کن یا /cancel بزن."); return
    if state.get("admin_usage_step")=="used_gb":
        if text=="/cancel":
            state.pop("admin_usage_step",None); state.pop("admin_usage_id",None); save_user_state()
            send(chat,"ثبت مصرف لغو شد."); return
        if not is_primary_admin(chat):
            state.pop("admin_usage_step",None); state.pop("admin_usage_id",None); save_user_state()
            send(chat,"⛔ فقط مدیر اصلی می‌تواند مصرف را ثبت کند."); return
        try:
            used=float(text.replace(",","").strip())
            if used<0: raise ValueError("negative")
            sid=int(state.get("admin_usage_id") or 0)
            rows=db("subscriptions","PATCH",{"id":f"eq.{sid}","status":"eq.active"},{"used_gb":used},"return=representation")
            state.pop("admin_usage_step",None); state.pop("admin_usage_id",None); save_user_state()
            if rows:
                total=float(rows[0].get("total_gb") or 0)
                remaining=max(0,total-used)
                send(chat,f"✅ مصرف اشتراک #{sid} ثبت شد.\nمصرف‌شده: {used:.2f} گیگ\nباقی‌مانده: {remaining:.2f} گیگ")
                admin_config_package_page(chat,int(total) if int(total) in (10,20,50,100) else 10)
            else: send(chat,"⛔ اشتراک فعال پیدا نشد.")
        except Exception:
            send(chat,"عدد معتبر وارد کن؛ مثلاً 3.5. برای لغو /cancel را بفرست.")
        return
    if state.get("admin_config_step"):
        if not is_primary_admin(chat):
            state.pop("admin_config_step",None); state.pop("admin_config_kind",None); state.pop("admin_config_id",None); state.pop("admin_config_product_id",None); save_user_state()
            send(chat,"⛔ این عملیات فقط برای مدیر اصلی فعال است."); return
        if text=="/cancel":
            for key in ("admin_config_step","admin_config_kind","admin_config_id","admin_config_product_id","admin_usage_step","admin_usage_id"): state.pop(key,None)
            save_user_state(); send(chat,"عملیات لغو شد."); return
        step=state.get("admin_config_step")
        if step=="add":
            product_id=int(state.get("admin_config_product_id") or 0)
            products=db("products",params={"id":f"eq.{product_id}","active":"eq.true","select":"id,volume_gb","limit":"1"})
            if not products or not text:
                send(chat,"متن کانفیگ خالی است یا بسته پیدا نشد. دوباره متن را بفرست یا /cancel بزن."); return
            db("inventory","POST",payload={"product_id":product_id,"config_text":text,"status":"available"},prefer="return=minimal")
            volume=int(float(products[0].get("volume_gb") or 0))
            for key in ("admin_config_step","admin_config_kind","admin_config_id","admin_config_product_id"): state.pop(key,None)
            save_user_state(); send(chat,f"✅ کانفیگ جدید به موجودی بسته {volume} گیگ اضافه شد.")
            admin_config_package_page(chat,volume); return
        if step=="edit":
            kind=state.get("admin_config_kind"); item_id=int(state.get("admin_config_id") or 0)
            if not text:
                send(chat,"متن کانفیگ خالی است. متن جدید را بفرست یا /cancel بزن."); return
            if kind=="inv":
                changed=db("inventory","PATCH",{"id":f"eq.{item_id}","status":"eq.available"},{"config_text":text},"return=representation")
                volume_rows=db("products",params={"id":f"eq.{changed[0]['product_id']}","select":"volume_gb","limit":"1"}) if changed else []
            else:
                before=db("subscriptions",params={"id":f"eq.{item_id}","status":"eq.active","select":"id,telegram_id,total_gb,config_text","limit":"1"})
                changed=db("subscriptions","PATCH",{"id":f"eq.{item_id}","status":"eq.active"},{"config_text":text},"return=representation")
                volume_rows=[{"volume_gb":changed[0].get("total_gb")} ] if changed else []
                if changed:
                    old_config=(before[0].get("config_text") or "") if before else ""
                    db("inventory","PATCH",{"assigned_to":f"eq.{changed[0]['telegram_id']}","status":"eq.assigned","config_text":f"eq.{old_config}"},{"config_text":text},"return=minimal")
                    try: send(changed[0]["telegram_id"],f"✏️ کانفیگ اشتراک #{item_id} توسط مدیریت به‌روزرسانی شد.\nکانفیگ جدید:\n{text[:3000]}")
                    except Exception: pass
            for key in ("admin_config_step","admin_config_kind","admin_config_id","admin_config_product_id"): state.pop(key,None)
            save_user_state()
            if changed:
                send(chat,f"✅ کانفیگ #{item_id} ویرایش شد.")
                volume=int(float((volume_rows[0].get("volume_gb") if volume_rows else 10) or 10))
                admin_config_package_page(chat,volume)
            else: send(chat,"⛔ موردی برای ویرایش پیدا نشد.")
            return
    if state.get("auction_create_step"):
        step=state["auction_create_step"]
        if text=="/cancel":
            for k in list(state):
                if k.startswith("auction_create_"): state.pop(k,None)
            save_user_state(); send(chat,"ایجاد مزایده لغو شد."); return
        if not is_primary_admin(chat):
            for k in list(state):
                if k.startswith("auction_create_"): state.pop(k,None)
            save_user_state(); send(chat,"⛔ فقط مدیر اصلی مجاز است."); return
        if step=="title":
            if not 3<=len(text)<=120: send(chat,"عنوان باید ۳ تا ۱۲۰ نویسه باشد."); return
            state["auction_create_title"]=text; state["auction_create_step"]="description"
            send(chat,"توضیحات کالا را بفرست یا /skip."); save_user_state(); return
        if step=="description":
            if text!="/skip" and len(text)>1000: send(chat,"توضیحات حداکثر ۱۰۰۰ نویسه."); return
            state["auction_create_description"]="" if text=="/skip" else text
            state["auction_create_step"]="start_price"; send(chat,"قیمت پایه را به توکن وارد کن:"); save_user_state(); return
        if step=="start_price":
            v=text.replace(",","").replace("٬","").strip()
            if not v.isdigit() or int(v)<=0: send(chat,"قیمت پایه باید عدد صحیح مثبت باشد."); return
            state["auction_create_start_price"]=int(v); state["auction_create_step"]="increment"
            send(chat,"حداقل افزایش هر پیشنهاد را وارد کن:"); save_user_state(); return
        if step=="increment":
            v=text.replace(",","").replace("٬","").strip()
            if not v.isdigit() or int(v)<=0: send(chat,"حداقل افزایش باید عدد مثبت باشد."); return
            state["auction_create_increment"]=int(v); state["auction_create_step"]="hours"
            send(chat,"مدت مزایده به ساعت (۱ تا ۷۲۰):"); save_user_state(); return
        if step=="hours":
            if not text.isdigit() or not 1<=int(text)<=720: send(chat,"مدت باید ۱ تا ۷۲۰ ساعت باشد."); return
            state["auction_create_hours"]=int(text); state["auction_create_step"]="photo"
            send(chat,"عکس کالا را بفرست یا /skip. لغو: /cancel"); save_user_state(); return
        if step=="photo" and text=="/skip":
            try: auction_create_finish(chat)
            except Exception as exc: print(f"Auction creation failed: {exc}",flush=True); send(chat,"⚠️ ساخت مزایده ناموفق بود. migration دیتابیس را اجرا کن.")
            return
        if step=="photo": send(chat,"عکس را بفرست یا /skip را وارد کن."); return
    if state.get("auction_bid_step")=="amount":
        if text=="/cancel":
            state.pop("auction_bid_step",None); state.pop("auction_bid_id",None); save_user_state()
            send(chat,"ثبت پیشنهاد لغو شد."); return
        if not text.replace(",","").isdigit() or int(text.replace(",",""))<=0:
            send(chat,"مبلغ پیشنهاد باید عدد صحیح مثبت باشد. برای لغو /cancel را بفرست."); return
        aid=int(state.get("auction_bid_id") or 0); amount=int(text.replace(",",""))
        state.pop("auction_bid_step",None); state.pop("auction_bid_id",None); save_user_state()
        auction_place_bid(chat,aid,amount); return
    if state.get("wallet_topup_step")=="amount":
        value=text.replace(",","").replace("٬","").strip()
        if not value.isdigit() or not 10000<=int(value)<=50000000 or int(value)%1000:
            send(chat,"مبلغ باید بین ۱۰٬۰۰۰ تا ۵۰٬۰۰۰٬۰۰۰ تومان و مضرب ۱٬۰۰۰ باشد."); return
        amount=int(value)
        card=db("bot_settings",params={"key":"eq.wallet_card","select":"value","limit":"1"})
        if not card:
            state.pop("wallet_topup_step",None); save_user_state()
            send(chat,"شماره کارت هنوز توسط مدیریت ثبت نشده است. با پشتیبانی تماس بگیر.",menu()); return
        state["wallet_topup_amount"]=amount; state["wallet_topup_step"]="receipt"; save_user_state()
        send(chat,f"مبلغ واریز: {amount:,} تومان\nاعتبار دریافتی: {amount//1000:,} توکن\nشماره کارت: {card[0]['value']}\nپس از واریز، تصویر رسید را ارسال کن.")
        return
    if state.get("config_change_step")=="reason":
        parts=text.split("|",1)
        if len(parts)!=2 or not parts[0].strip().isdigit() or not parts[1].strip():
            send(chat,"فرمت: شماره_اشتراک | دلیل تعویض"); return
        sid=int(parts[0].strip())
        owned=db("subscriptions",params={"id":f"eq.{sid}","telegram_id":f"eq.{user['id']}","status":"eq.active","select":"id","limit":"1"})
        if not owned: send(chat,"این اشتراک فعال متعلق به حساب شما نیست.",menu())
        else:
            req=db("config_change_requests","POST",payload={"telegram_id":str(user["id"]),"subscription_id":sid,"reason":parts[1].strip(),"status":"pending"},prefer="return=representation")
            rid=req[0]["id"]
            send(chat,f"✅ درخواست تعویض کانفیگ #{rid} ثبت شد.",menu())
            if ADMIN_ID: send(ADMIN_ID,f"🔄 درخواست تعویض کانفیگ #{rid} از کاربر {user['id']} برای اشتراک #{sid}\nدلیل: {parts[1].strip()}")
        state.pop("config_change_step",None); save_user_state(); return
    if admin_login_message(chat, text, message.get("message_id")):
        return
    if admin_registration_message(chat, text, message.get("message_id")):
        return
    if text in ("🔐 ورود مدیران","🛡 ورود مدیر"):
        begin_admin_login(chat)
        return
    if text in ("🔐 ورود / ثبت‌نام مشتری","🔐 ورود یا ثبت‌نام"):
        begin_customer_access(chat)
        return
    if is_user_blocked(user.get("id")):
        send(chat,"⛔ دسترسی شما به ربات توسط مدیریت غیرفعال شده است. برای پیگیری با پشتیبانی تماس بگیر.")
        return
    if text.startswith("/adminadd ") and str(chat) == ADMIN_ID:
        try: api("deleteMessage", {"chat_id":chat, "message_id":message.get("message_id")}, timeout=10)
        except Exception: pass
    if text.startswith(("/admin","/stats","/user","/stock","/addproduct","/addstock","/approve","/reject","/setusage","/setsupport","/setwalletcard","/topups")):
        admin_command(chat,text); return
    # Create or refresh a profile only when the database is configured.
    if db_ready(): profile_for(user)
    known_actions = {"🌐 بخش اینترنت","🎯 شرط‌بندی","🏷 مناقصه‌ها","🔙 بازگشت به منوی اصلی","🛒 فروش بسته‌های اینترنتی","👤 حساب کاربری من","🛒 فروشگاه","📦 خریدهای من","📡 اشتراک‌های فعال","📥 دریافت کانفیگ","🛰 پروکسی تلگرام","🎲 بازار شانس","📊 حجم و زمان باقی‌مانده","📞 پشتیبانی","/help","راهنما","/me","/account","/shop","/orders","/subscriptions","/usage","/configs","/config","/proxies","/proxy"}
    log_event(user, "message", {"label": text if text in known_actions else "پیام متنی"})
    normalized=text.lower()
    if normalized in ("🤖 چت با هوش مصنوعی","/ai"): ai_chat_start(chat)
    elif normalized in ("🌐 بخش اینترنت",): internet_menu(chat)
    elif normalized in ("🔙 بازگشت به منوی اصلی",): send(chat,"منوی اصلی:",menu())
    elif normalized in ("📥 دریافت کانفیگ رایگان","📥 دریافت کانفیگ","/configs","/config"): config_menu(chat)
    elif normalized in ("🛰 دریافت پروکسی رایگان","🛰 پروکسی تلگرام","/proxies","/proxy"): proxy_menu(chat)
    elif normalized in ("👤 حساب کاربری من","/me","/account"): account(chat,user)
    elif normalized in ("💰 کیف پول","/wallet"): wallet_page(chat,user)
    elif normalized in ("🔄 تعویض کانفیگ","/changeconfig"): config_change_start(chat,user)
    elif normalized in ("🛒 فروش بسته‌های اینترنتی","🛒 فروشگاه","/shop"): shop(chat)
    elif normalized in ("🛍 بخش فروش","🛍 بازار اکانت‌ها","/market"): digital_market(chat)
    elif normalized in ("🎯 شرط‌بندی","🎲 بازار شانس","/chance"): chance_home(chat,user)
    elif normalized in ("📦 خریدهای من","/orders"): my_orders(chat,user)
    elif normalized in ("📡 اشتراک‌های فعال","/subscriptions"): subscriptions(chat,user)
    elif normalized in ("📊 حجم و زمان باقی‌مانده","/usage"): subscriptions(chat,user)
    elif normalized in ("📞 پشتیبانی","/support"):
        rows=db("bot_settings",params={"key":"eq.support_username","select":"value","limit":"1"}) if db_ready() else []
        handle=(rows[0].get("value") if rows else "@tootayana").lstrip("@")
        support_markup={"inline_keyboard":[[{"text":"💬 گفت‌وگو با پشتیبانی","url":f"https://t.me/{handle}"}]]}
        send(chat,"برای ارتباط مستقیم با پشتیبانی روی دکمه زیر بزن:",support_markup)
    elif normalized in ("/help","راهنما"): send(chat,"از منوی پایین برای حساب، فروشگاه و اشتراک‌ها استفاده کن.",menu())
    else: send(chat,"از دکمه‌های منو استفاده کن یا /start را بزن.",menu())

def handle_callback(query):
    data=query.get("data","")
    msg=query.get("message",{})
    chat=str(msg.get("chat",{}).get("id",""))
    user=query.get("from",{})
    try:
        if data in ("customer:register","customer:login","customer:account") and str(chat) != str(user.get("id","")):
            answer_callback(query["id"],"این بخش فقط در گفت‌وگوی خصوصی فعال است")
            return
        if data in ("account:logout", "admin:logout"):
            perform_logout(chat)
            answer_callback(query["id"], "از نشست ربات خارج شدی")
            return
        if data == "customer:register":
            state=USER_STATE.setdefault(str(chat),{}); state["customer_register_step"]="username"; state.pop("customer_register_username",None); save_user_state()
            send(chat,"📝 ساخت حساب مشتری\nیک نام کاربری انگلیسی انتخاب کن (۳ تا ۳۲ حرف/عدد یا _):")
            answer_callback(query["id"],"فرم ثبت‌نام باز شد"); return
        if data == "customer:login":
            state=USER_STATE.setdefault(str(chat),{}); state["customer_login_step"]="username"; state.pop("customer_login_username",None); save_user_state()
            send(chat,"🔑 ورود مشتریان\nنام کاربری حسابت را وارد کن:")
            answer_callback(query["id"],"فرم ورود باز شد"); return
        if data == "customer:account":
            if not customer_authenticated(chat):
                answer_callback(query["id"],"ابتدا وارد حساب مشتری شو"); begin_customer_access(chat); return
            # The account view is always scoped to the Telegram ID of the caller.
            if str(user.get("id", "")) != str(chat):
                answer_callback(query["id"], "دسترسی نامعتبر")
                return
            account(chat, user)
            answer_callback(query["id"], "حساب کاربری خودت")
            return
        if data == "admin:login":
            state = USER_STATE.setdefault(str(chat), {})
            state["admin_login_step"] = "username"
            state.pop("admin_login_username", None)
            save_user_state()
            send(chat, "🔐 ورود مدیران\nنام کاربری مدیر را وارد کن:")
            answer_callback(query["id"], "فرم ورود باز شد")
            return
        if data == "admin:register":
            begin_admin_registration(chat)
            answer_callback(query["id"], "فرم ثبت‌نام باز شد")
            return
        if data=="ai:chat":
            ai_chat_start(chat); answer_callback(query["id"],"چت هوش مصنوعی فعال شد"); return
        if not customer_authenticated(chat):
            answer_callback(query["id"], "ابتدا وارد حساب مشتری شو")
            begin_customer_access(chat)
            return
        if data == "football:home":
            football_home(chat,user); answer_callback(query["id"],"مسابقات فوتبال"); return
        if data == "football:mine":
            football_my_predictions(chat); answer_callback(query["id"],"پیش‌بینی‌های تو"); return
        if data == "football:search":
            football_search_start(chat); answer_callback(query["id"],"نام لیگ را وارد کن"); return
        if data.startswith("football:league:"):
            league_id=data.rsplit(":",1)[1]
            if not league_id.isdigit(): answer_callback(query["id"],"شناسه لیگ نامعتبر"); return
            football_league_matches(chat,int(league_id)); answer_callback(query["id"],"بازی‌های لیگ"); return
        if data.startswith("football:match:"):
            fixture_id=int(data.rsplit(":",1)[1]); football_match_page(chat,fixture_id)
            answer_callback(query["id"],"جزئیات مسابقه"); return
        if data.startswith("football:pick:"):
            parts=data.split(":")
            fixture_id=int(parts[2]); pick=parts[3]
            if pick not in ("1","X","2"): answer_callback(query["id"],"انتخاب نامعتبر"); return
            row=db("football_matches",params={"fixture_id":f"eq.{fixture_id}","select":"home_name,away_name,status_short","limit":"1"})
            if not row or row[0].get("status_short")!="NS":
                answer_callback(query["id"],"مهلت پیش‌بینی این مسابقه تمام شده است"); return
            state=USER_STATE.setdefault(str(chat),{})
            state["football_bet_step"]="stake"; state["football_fixture_id"]=fixture_id; state["football_pick"]=pick; save_user_state()
            send(chat,f"⚽ انتخاب تو: {FOOTBALL_PICKS[pick]}\nمقدار امتیاز فوتبال را وارد کن. موجودی این کیف پول از کیف پول اینترنت جداست. برای لغو /cancel را بفرست.")
            answer_callback(query["id"],"انتخاب ثبت شد"); return
        if data == "chance:group":
            chance_group_menu(chat); answer_callback(query["id"],"ظرفیت مسابقه را انتخاب کن"); return
        if data.startswith("chance:group:cap:"):
            capacity=int(data.rsplit(":",1)[1])
            if capacity not in (2,4,10,20,50,100): answer_callback(query["id"],"ظرفیت نامعتبر"); return
            state=USER_STATE.setdefault(str(chat),{}); state["chance_group_step"]="stake"; state["chance_group_capacity"]=capacity; save_user_state()
            send(chat,f"🎟 مسابقه {capacity} نفره با ورودی تنظیم‌شده توسط مدیر ثبت می‌شود.")
            answer_callback(query["id"],"در حال ثبت درخواست")
            chance_group_submit_stake(chat,str(int(chance_admin_settings().get("group_entry_points") or 10)))
            return
        if data.startswith("chance:group:room:"):
            room_id=int(data.rsplit(":",1)[1]); chance_group_page(chat,room_id); answer_callback(query["id"],"وضعیت اتاق"); return
        if data.startswith("chance:group:cancel:"):
            room_id=int(data.rsplit(":",1)[1])
            result=db_rpc("chance_group_cancel",{"p_telegram_id":str(chat),"p_room_id":room_id})
            answer_callback(query["id"],"امتیاز برگشت داده شد" if result.get("ok") else result.get("error","لغو انجام نشد"))
            chance_group_page(chat,room_id) if result.get("ok") else None
            return
        if data.startswith("chance:group:predict:"):
            parts=data.split(":"); room_id=int(parts[3]); bucket=int(parts[4])
            result=db_rpc("chance_group_predict",{"p_telegram_id":str(chat),"p_room_id":room_id,"p_bucket":bucket})
            answer_callback(query["id"],"پیش‌بینی ثبت شد" if result.get("ok") else result.get("error","ثبت نشد"))
            chance_group_page(chat,room_id); return
        if data == "chance:home":
            chance_home(chat,user); answer_callback(query["id"],"نمودار به‌روز شد"); return
        if data == "chance:daily":
            result=db_rpc("chance_claim_daily",{"p_telegram_id":str(chat)})
            if result.get("ok"): answer_callback(query["id"],"۱۰۰ امتیاز رایگان دریافت شد")
            else: answer_callback(query["id"],"هنوز زمان دریافت روزانه نرسیده است")
            chance_home(chat,user); return
        if data.startswith("chance:bet:"):
            bucket=int(data.rsplit(":",1)[1])
            if not 0<=bucket<=4: answer_callback(query["id"],"گزینه نامعتبر"); return
            row=chance_get_round()
            state=USER_STATE.setdefault(str(chat),{}); state["chance_bet_step"]="amount"
            state["chance_bet_round"]=int(row["id"]); state["chance_bet_bucket"]=bucket; save_user_state()
            send(chat,f"🎯 پیش‌بینی تو: {CHANCE_BUCKETS[bucket]}\nمبلغ امتیاز بازی را از ۱ تا ۱۰۰۰ وارد کن. برای لغو /cancel را بفرست.")
            answer_callback(query["id"],"محدوده پیش‌بینی انتخاب شد"); return
        if data == "market:home":
            digital_market(chat); answer_callback(query["id"], "بازار اکانت‌ها"); return
        if data.startswith("market:cat:"):
            digital_market(chat, data.split(":",2)[2]); answer_callback(query["id"], "فهرست محصولات"); return
        if data == "market:sell":
            state=USER_STATE.setdefault(str(chat),{}); state["market_sell_step"]="category"; save_user_state()
            send(chat,"➕ ثبت آگهی فروش\nدسته را انتخاب کن:",{"inline_keyboard":[[{"text":"🤖 حساب پرمیوم هوش مصنوعی","callback_data":"market:sellcat:ai_premium"}],[{"text":"📱 شماره مجازی","callback_data":"market:sellcat:virtual_numbers"}]]})
            answer_callback(query["id"],"انتخاب دسته آگهی"); return
        if data.startswith("market:sellcat:"):
            cat=data.rsplit(":",1)[1]
            if cat not in ("ai_premium","virtual_numbers"): answer_callback(query["id"],"دسته نامعتبر"); return
            state=USER_STATE.setdefault(str(chat),{}); state["market_sell_category"]=cat; state["market_sell_step"]="details"; save_user_state()
            send(chat,"اطلاعات آگهی را در یک پیام و با | جدا کن:\nعنوان | توضیحات | قیمت به تومان | مدت/اعتبار\nمثال: اشتراک AI یک‌ماهه | فعال‌سازی با دعوت رسمی | 250000 | ۳۰ روز\n\nرمز عبور یا کد یک‌بارمصرف ارسال نکن. فقط موارد قابل‌انتقال و مجاز پذیرفته می‌شوند. لغو: /cancel")
            answer_callback(query["id"],"منتظر مشخصات آگهی"); return
        if data.startswith("market:buy:"):
            lid=int(data.rsplit(":",1)[1])
            rows=db("digital_market_listings",params={"id":f"eq.{lid}","status":"eq.active","select":"id,title,seller_telegram_id,price_toman","limit":"1"})
            if not rows or not rows[0].get("price_toman"): answer_callback(query["id"],"محصول یا قیمت ریالی پیدا نشد"); return
            if rows[0].get("is_admin_product") and int(rows[0].get("stock_quantity") or 0)<=0: answer_callback(query["id"],"این محصول ناموجود است"); return
            item=rows[0]
            if str(item["seller_telegram_id"])==str(chat): answer_callback(query["id"],"نمی‌توانی محصول خودت را بخری"); return
            cards=db("bot_settings",params={"key":"eq.market_card_number","select":"value","limit":"1"})
            if not cards: cards=db("bot_settings",params={"key":"eq.wallet_card","select":"value","limit":"1"})
            card=str(cards[0].get("value") or "").strip() if cards else ""
            if not card: answer_callback(query["id"],"شماره کارت تنظیم نشده"); send(chat,"شماره کارت مقصد بازار هنوز توسط مدیر تنظیم نشده است."); return
            state=USER_STATE.setdefault(str(chat),{}); state["market_order_receipt_listing_id"]=lid; save_user_state()
            send(chat,"سفارش: {}\nمبلغ: {:,} تومان\nشماره کارت: {}\n\nپس از واریز، متن رسید شامل نام واریزکننده، مبلغ، زمان و کد پیگیری را بفرست. لغو: /cancel".format(item["title"],int(item["price_toman"]),card))
            answer_callback(query["id"],"اطلاعات پرداخت ارسال شد"); return
        if data == "auction:home":
            auction_list(chat); answer_callback(query["id"],"فهرست مزایده‌ها"); return
        if data.startswith("auction:chart:"):
            aid=int(data.rsplit(":",1)[1]); auction_show_chart(chat,aid); answer_callback(query["id"],"نمودار به‌روزرسانی شد"); return
        if data.startswith("auction:watch:"):
            aid=int(data.rsplit(":",1)[1]); auction_watch(chat,aid); answer_callback(query["id"],"مزایده دنبال می‌شود"); return
        if data.startswith("auction:bid:"):
            aid=int(data.rsplit(":",1)[1])
            state=USER_STATE.setdefault(str(chat),{}); state["auction_bid_step"]="amount"; state["auction_bid_id"]=aid; save_user_state()
            send(chat,"💬 مبلغ پیشنهادی خودت را به توکن وارد کن. مبلغ باید حداقل به اندازه افزایش مجاز از پیشنهاد فعلی بیشتر باشد. برای لغو /cancel را بفرست.")
            answer_callback(query["id"],"منتظر مبلغ پیشنهاد"); return
        if data == "wallet:topup":
            wallet_topup_start(chat)
            answer_callback(query["id"], "مبلغ شارژ را وارد کن")
            return
        if data == "wallet:history":
            wallet_history(chat, user)
            answer_callback(query["id"], "گردش حساب")
            return
        if data.startswith(("wallet:approve:", "wallet:reject:")):
            if not is_primary_admin(chat) or not is_admin(chat):
                answer_callback(query["id"], "فقط مدیر می‌تواند درخواست را بررسی کند")
                return
            _, action, raw_id = data.split(":", 2)
            topup_id = int(raw_id)
            if action == "approve":
                result = db_rpc("approve_wallet_topup", {"p_topup_id": topup_id})
                if isinstance(result, dict) and result.get("ok"):
                    send(chat, f"✅ شارژ #{topup_id} تأیید و به کیف پول اضافه شد.")
                    send(result["telegram_id"], f"🎉 کیف پول شما {int(result.get('tokens', int(result['amount'])//1000)):,} توکن شارژ شد.", menu())
                    answer_callback(query["id"], "شارژ تأیید شد")
                else:
                    answer_callback(query["id"], "این درخواست قبلاً بررسی شده است")
            else:
                rows = db("wallet_topups", "PATCH", {"id": f"eq.{topup_id}", "status": "eq.pending"}, {"status": "rejected", "reviewed_at": datetime.now(timezone.utc).isoformat()}, "return=representation")
                if rows:
                    send(rows[0]["telegram_id"], f"❌ درخواست شارژ #{topup_id} رد شد.", menu())
                    answer_callback(query["id"], "درخواست رد شد")
                else:
                    answer_callback(query["id"], "این درخواست قبلاً بررسی شده است")
            return
        if data.startswith("admin:"):
            if not is_admin(chat):
                answer_callback(query["id"], "دسترسی مدیریت نداری")
                return
            if not is_primary_admin(chat) and data not in ("admin:home", "admin:orders") and not data.startswith(("admin:approve:", "admin:reject:")):
                answer_callback(query["id"], "این بخش فقط برای مدیر اصلی فعال است")
                return
            if data == "admin:chance":
                chance_admin_panel(chat); answer_callback(query["id"],"مدیریت بازی شانس"); return
            if data == "admin:chance:entry":
                state=USER_STATE.setdefault(str(chat),{}); state["chance_admin_step"]="entry"; save_user_state()
                current=int(chance_admin_settings().get("group_entry_points") or 10)
                send(chat,f"مبلغ ورود جدید را از ۱ تا ۱۰۰۰ امتیاز رایگان وارد کن.\nمبلغ فعلی: {current}\nبرای لغو /cancel را بفرست.")
                answer_callback(query["id"],"منتظر مبلغ جدید"); return
            if data.startswith("admin:chance:rooms:"):
                status=data.rsplit(":",1)[1]
                if status not in ("waiting","matched","settled"): answer_callback(query["id"],"وضعیت نامعتبر"); return
                chance_admin_rooms(chat,status); answer_callback(query["id"],"فهرست مسابقات"); return
            if data == "admin:chance:player":
                chance_admin_player_start(chat); answer_callback(query["id"],"شناسه بازیکن را وارد کن"); return
            if data == "admin:chance:players":
                chance_admin_players(chat); answer_callback(query["id"],"فهرست بازیکنان"); return
            if data.startswith("admin:chance:player:"):
                tid=data.rsplit(":",1)[1]
                if not tid.isdigit(): answer_callback(query["id"],"شناسه نامعتبر"); return
                current=db("chance_game_wallets",params={"telegram_id":f"eq.{tid}","select":"points","limit":"1"})
                balance=int(current[0].get("points") or 0) if current else 0
                state=USER_STATE.setdefault(str(chat),{}); state["chance_admin_step"]="player_delta"; state["chance_admin_target"]=tid; save_user_state()
                send(chat,f"👤 بازیکن {tid}\nموجودی فعلی: {balance:,} امتیاز\n\nمقدار تغییر را وارد کن. برای افزایش عدد مثبت و برای کاهش عدد منفی بفرست. مثال: 50 یا -20\nبرای مشاهده گردش امتیاز، دکمه زیر را بزن.\nبرای لغو /cancel")
                send(chat,"گردش تغییرات:",{"inline_keyboard":[[{"text":"📜 تاریخچه امتیاز","callback_data":f"admin:chance:history:{tid}"}]]})
                answer_callback(query["id"],"منتظر مقدار تغییر"); return
            if data.startswith("admin:chance:history:"):
                tid=data.rsplit(":",1)[1]
                if not tid.isdigit(): answer_callback(query["id"],"شناسه نامعتبر"); return
                chance_admin_player_history(chat,tid); answer_callback(query["id"],"تاریخچه امتیاز"); return
            if data == "admin:topups":
                admin_command(chat,"/topups"); answer_callback(query["id"],"درخواست‌های شارژ"); return
            if data == "admin:market:orders":
                rows=db("digital_market_orders",params={"status":"in.(awaiting_admin,paid,delivering)","select":"id,listing_id,buyer_telegram_id,seller_telegram_id,price_toman,receipt_text,status","order":"created_at.asc","limit":"30"})
                if not rows: send(chat,"سفارش باز بازار وجود ندارد."); answer_callback(query["id"],"فهرست سفارش‌ها"); return
                for o in rows:
                    body="سفارش #{} | {:,} تومان\nخریدار: {}\nفروشنده: {}\nوضعیت: {}\nرسید: {}".format(o["id"],int(o.get("price_toman") or 0),o["buyer_telegram_id"],o["seller_telegram_id"],o["status"],(o.get("receipt_text") or "")[:900])
                    if o["status"]=="awaiting_admin": buttons=[[{"text":"✅ تأیید پرداخت","callback_data":"admin:marketorder:approve:{}".format(o["id"])},{"text":"❌ رد پرداخت","callback_data":"admin:marketorder:reject:{}".format(o["id"])}]]
                    elif o["status"]=="paid": buttons=[[{"text":"📦 شروع تحویل","callback_data":"admin:marketorder:deliver:{}".format(o["id"])}]]
                    else: buttons=[[{"text":"✅ تحویل تکمیل شد","callback_data":"admin:marketorder:complete:{}".format(o["id"])}]]
                    send(chat,body,{"inline_keyboard":buttons})
                answer_callback(query["id"],"سفارش‌های بازار"); return
            if data.startswith("admin:marketorder:"):
                _,_,action,raw_id=data.split(":"); oid=int(raw_id)
                moves={"approve":("awaiting_admin","paid"),"reject":("awaiting_admin","rejected"),"deliver":("paid","delivering"),"complete":("delivering","completed")}
                if action not in moves: answer_callback(query["id"],"عملیات نامعتبر"); return
                before,after=moves[action]
                changed=db("digital_market_orders","PATCH",{"id":"eq.{}".format(oid),"status":"eq."+before},{"status":after,"updated_at":datetime.now(timezone.utc).isoformat()},"return=representation")
                if changed:
                    o=changed[0]
                    if action=="approve":
                        send(o["buyer_telegram_id"],"پرداخت سفارش #{} تأیید شد.".format(oid))
                        send(o["seller_telegram_id"],"پرداخت سفارش #{} تأیید شد. لطفاً محصول را برای خریدار ارسال کن. شناسه خریدار: {}".format(oid,o["buyer_telegram_id"]))
                    elif action=="reject": send(o["buyer_telegram_id"],"پرداخت سفارش #{} تأیید نشد. با پشتیبانی تماس بگیر.".format(oid))
                    elif action=="deliver": send(o["buyer_telegram_id"],"تحویل سفارش #{} آغاز شد.".format(oid))
                    else:
                        li=db("digital_market_listings",params={"id":f"eq.{o.get('listing_id')}","select":"id,is_admin_product,stock_quantity","limit":"1"})
                        if li and li[0].get("is_admin_product"):
                            remain=max(0,int(li[0].get("stock_quantity") or 0)-1)
                            db("digital_market_listings","PATCH",{"id":f"eq.{o.get('listing_id')}","is_admin_product":"eq.true"},{"stock_quantity":remain,"status":"active" if remain>0 else "paused","updated_at":datetime.now(timezone.utc).isoformat()},"return=minimal")
                        send(o["buyer_telegram_id"],"تحویل سفارش #{} تکمیل شد.".format(oid))
                        send(o["seller_telegram_id"],"سفارش #{} تکمیل شد.".format(oid))
                    send(chat,"وضعیت سفارش به‌روزرسانی شد.")
                else: send(chat,"سفارش قبلاً بررسی شده یا وجود ندارد.")
                answer_callback(query["id"],"انجام شد"); return
            if data == "admin:market":
                admin_market_catalog(chat); answer_callback(query["id"],"مدیریت فروشگاه"); return
            if data == "admin:market:add": admin_market_add_start(chat); answer_callback(query["id"],"افزودن محصول"); return
            if data.startswith("admin:market:addcat:"): admin_market_add_start(chat,data.rsplit(":",1)[1]); answer_callback(query["id"],"دسته انتخاب شد"); return
            if data.startswith("admin:market:item:"): admin_market_item(chat,int(data.rsplit(":",1)[1])); answer_callback(query["id"],"محصول"); return
            if data == "admin:market:card":
                st=USER_STATE.setdefault(str(chat),{}); st["market_card_edit"]=True; save_user_state(); send(chat,"شماره کارت ۱۶ رقمی جدید را بفرست. لغو: /cancel"); answer_callback(query["id"],"منتظر شماره کارت"); return
            if data.startswith(("admin:market:editprice:","admin:market:editstock:")):
                step="price" if ":editprice:" in data else "stock"; lid=int(data.rsplit(":",1)[1]); st=USER_STATE.setdefault(str(chat),{}); st["admin_market_edit_step"]=step; st["admin_market_edit_id"]=lid; save_user_state(); send(chat,"قیمت جدید به تومان را بفرست:" if step=="price" else "موجودی جدید را بفرست (صفر یعنی ناموجود)."); answer_callback(query["id"],"منتظر عدد"); return
            if data.startswith("admin:market:toggle:"):
                lid=int(data.rsplit(":",1)[1]); rows=db("digital_market_listings",params={"id":f"eq.{lid}","is_admin_product":"eq.true","select":"status","limit":"1"})
                if rows:
                    status="paused" if rows[0].get("status")=="active" else "active"; db("digital_market_listings","PATCH",{"id":f"eq.{lid}","is_admin_product":"eq.true"},{"status":status,"updated_at":datetime.now(timezone.utc).isoformat()},"return=minimal")
                admin_market_item(chat,lid); answer_callback(query["id"],"وضعیت تغییر کرد"); return
            if data.startswith("admin:market:delete:"):
                lid=int(data.rsplit(":",1)[1]); db("digital_market_listings","PATCH",{"id":f"eq.{lid}","is_admin_product":"eq.true"},{"status":"paused","stock_quantity":0,"updated_at":datetime.now(timezone.utc).isoformat()},"return=minimal"); send(chat,"محصول از فروش خارج شد."); answer_callback(query["id"],"انجام شد"); return
                if not rows:
                    send(chat,"🛍 بازار اکانت‌ها: هنوز آگهی‌ای ثبت نشده است.",{"inline_keyboard":[[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]})
                else:
                    for item in rows:
                        label={"pending":"در انتظار بررسی","active":"فعال","paused":"متوقف","sold":"فروخته‌شده","rejected":"ردشده"}.get(item.get("status"),item.get("status"))
                        markup={"inline_keyboard":[]}
                        if item.get("status")=="pending":
                            markup["inline_keyboard"]=[[{"text":"✅ تأیید و انتشار","callback_data":f"admin:market:approve:{item['id']}"},{"text":"❌ رد آگهی","callback_data":f"admin:market:reject:{item['id']}"}]]
                        send(chat,f"🛍 آگهی #{item['id']} | {item.get('title')}\\nدسته: {item.get('category')} | قیمت: {int(item.get('price_toman') or 0):,} تومان\\nفروشنده: {item.get('seller_telegram_id')} | وضعیت: {label}",markup)
                answer_callback(query["id"],"فهرست آگهی‌های بازار"); return
            if data.startswith("admin:market:approve:") or data.startswith("admin:market:reject:"):
                action,listing_id=data.split(":")[2],int(data.rsplit(":",1)[1])
                status="active" if action=="approve" else "rejected"
                changed=db("digital_market_listings","PATCH",{"id":f"eq.{listing_id}","status":"eq.pending"},{"status":status,"approved_by":str(chat) if status=="active" else None,"approved_at":datetime.now(timezone.utc).isoformat() if status=="active" else None,"updated_at":datetime.now(timezone.utc).isoformat()},"return=representation")
                if changed:
                    seller=str(changed[0].get("seller_telegram_id"))
                    send(seller,"✅ آگهی شما تأیید و منتشر شد." if status=="active" else "❌ آگهی فروش شما تأیید نشد.")
                send(chat,"وضعیت آگهی به‌روزرسانی شد.")
                answer_callback(query["id"],"انجام شد"); return
            if data == "admin:guide":
                send(chat,"🧩 راهنمای پنل مدیریت\\n━━━━━━━━━━━━━━\\n🛒 سفارش‌ها: بررسی و تأیید/رد درخواست‌ها\\n👥 کاربران: مشاهده پروفایل، گزارش فعالیت و مسدود/آزادسازی\\n📦 کانفیگ‌ها: افزودن، ویرایش، حذف، ثبت مصرف و غیرفعال‌سازی اشتراک\\n🛍 فروش: بررسی و تأیید یا رد آگهی‌ها\\n💰 شارژ کیف پول: بررسی رسید و تأیید/رد\\n🛍 بازار اکانت‌ها: مشاهده آگهی‌ها\\n⚙️ تنظیمات: پشتیبانی و تنظیمات موجود\\n📊 آمار: گزارش فعالیت ربات\\n\\nدسترسی کامل فقط برای مدیر اصلی محفوظ است.",{"inline_keyboard":[[{"text":"⬅️ پنل مدیریت","callback_data":"admin:home"}]]})
                answer_callback(query["id"],"راهنمای مدیریت"); return
            if data == "admin:auctions":
                auction_admin_page(chat); answer_callback(query["id"],"مدیریت مزایده‌ها"); return
            if data == "admin:auction:create":
                auction_create_start(chat,user); answer_callback(query["id"],"فرم ایجاد مزایده"); return
            if data.startswith("admin:auction:end:"):
                aid=int(data.rsplit(":",1)[1])
                db("auctions","PATCH",{"id":f"eq.{aid}","status":"eq.active"},{"ends_at":datetime.now(timezone.utc).isoformat()},"return=minimal")
                auction_close_expired(); auction_admin_page(chat); answer_callback(query["id"],"مزایده پایان یافت"); return
            if data.startswith("admin:auction:cancel:"):
                aid=int(data.rsplit(":",1)[1])
                changed=db("auctions","PATCH",{"id":f"eq.{aid}","status":"eq.active"},{"status":"cancelled","updated_at":datetime.now(timezone.utc).isoformat()},"return=representation")
                if changed: send(changed[0]["seller_telegram_id"],f"❌ مزایده «{changed[0]['title']}» توسط مدیریت لغو شد.")
                auction_admin_page(chat); answer_callback(query["id"],"مزایده لغو شد"); return
            if data == "admin:home":
                admin_panel(chat); answer_callback(query["id"], "پنل مدیریت"); return
            if data == "admin:users":
                admin_users_page(chat); answer_callback(query["id"], "فهرست کاربران"); return
            if data == "admin:orders":
                admin_orders_page(chat); answer_callback(query["id"], "درخواست‌های خرید"); return
            if data == "admin:settings":
                admin_settings_page(chat); answer_callback(query["id"], "تنظیمات"); return
            if data == "admin:stats":
                admin_stats(chat); answer_callback(query["id"], "آمار"); return
            if data == "admin:stock":
                admin_stock_page(chat); answer_callback(query["id"], "موجودی تفکیکی بسته‌ها"); return
            if data.startswith("admin:pkg:"):
                volume=int(data.rsplit(":",1)[1]); admin_config_package_page(chat,volume); answer_callback(query["id"],f"مدیریت بسته {volume} گیگ"); return
            if data.startswith("admin:cfgadd:"):
                product_id=int(data.rsplit(":",1)[1])
                state=USER_STATE.setdefault(str(chat),{}); state["admin_config_step"]="add"; state["admin_config_product_id"]=product_id; save_user_state()
                send(chat,"➕ متن کامل کانفیگ جدید را در یک پیام بفرست. برای لغو /cancel را بزن.")
                answer_callback(query["id"],"منتظر متن کانفیگ"); return
            if data.startswith("admin:cfgusage:"):
                sid=int(data.rsplit(":",1)[1])
                state=USER_STATE.setdefault(str(chat),{}); state["admin_usage_step"]="used_gb"; state["admin_usage_id"]=sid; save_user_state()
                send(chat,f"📊 مقدار مصرف‌شده اشتراک #{sid} را به گیگابایت وارد کن.\nمثال: 3.5")
                answer_callback(query["id"],"منتظر مقدار مصرف"); return
            if data.startswith("admin:cfgedit:"):
                _,_,kind,item_id=data.split(":",3); admin_config_edit_start(chat,kind,int(item_id)); answer_callback(query["id"],"متن کانفیگ را ارسال کن"); return
            if data.startswith("admin:cfgdel:"):
                _,_,kind,item_id=data.split(":",3); admin_config_delete_confirm(chat,kind,int(item_id)); answer_callback(query["id"],"تأیید حذف"); return
            if data.startswith("admin:cfgconfirm:"):
                _,_,kind,item_id=data.split(":",3); admin_config_delete(chat,kind,int(item_id)); admin_stock_page(chat); answer_callback(query["id"],"عملیات انجام شد"); return
            if data.startswith("admin:user:"):
                admin_user_card(chat, data.split(":", 2)[2]); answer_callback(query["id"], ""); return
            if data.startswith("admin:report:"):
                admin_user_report(chat, data.split(":", 2)[2]); answer_callback(query["id"], ""); return
            if data.startswith("admin:block:") or data.startswith("admin:unblock:"):
                action, tid = data.split(":", 2)[1:]
                blocked = action == "block"
                db("user_access", "POST", payload={"telegram_id": tid, "blocked": blocked, "reason": "تغییر وضعیت از پنل مدیریت"}, prefer="resolution=merge-duplicates,return=minimal")
                try:
                    send(tid, "⛔ دسترسی شما توسط مدیریت غیرفعال شد." if blocked else "✅ دسترسی شما دوباره فعال شد.")
                except Exception:
                    pass
                admin_user_card(chat, tid); answer_callback(query["id"], "وضعیت دسترسی ذخیره شد"); return
            if data.startswith("admin:approve:"):
                admin_command(chat, "/approve " + data.rsplit(":", 1)[1]); answer_callback(query["id"], "درخواست بررسی شد"); return
            if data.startswith("admin:reject:"):
                admin_command(chat, "/reject " + data.rsplit(":", 1)[1]); answer_callback(query["id"], "درخواست بررسی شد"); return
            answer_callback(query["id"], "دکمه نامعتبر")
            return
        if not customer_authenticated(chat):
            answer_callback(query["id"],"ابتدا وارد حساب مشتری شو"); begin_customer_access(chat); return
        if data.startswith("get:"):
            kind=data.split(":",1)[1]
            if kind not in ("configs","mtproto","socks5"):
                answer_callback(query["id"],"درخواست نامعتبر"); return
            result=send_batch(chat,user.get("id"),kind)
            log_event(user, kind, {"label": result[:160]})
            answer_callback(query["id"],result[:190])
            return
        if data.startswith("file:"):
            filename=data.split(":",1)[1]
            allowed={"configs.txt","configs_base64.txt","mtproto.txt","socks5.txt"}
            if filename not in allowed:
                answer_callback(query["id"],"فایل نامعتبر"); return
            answer_callback(query["id"],"در حال ارسال فایل…")
            send_document(chat,filename,"📡 فهرست به‌روز شده Afshin VPN Bot")
            log_event(user, "file_download", {"label": filename})
            return
        if not db_ready():
            answer_callback(query["id"],"فروشگاه موقتاً غیرفعال است")
            if chat: send(chat,"🛒 ثبت سفارش تا زمان اتصال پایگاه داده موقتاً غیرفعال است.",menu())
            return
        if data.startswith("qty:"):
            parts=data.split(":")
            if len(parts)!=3: answer_callback(query["id"],"درخواست نامعتبر"); return
            pid=int(parts[1])
            state=USER_STATE.setdefault(str(chat),{})
            current=max(1,min(20,int(state.get(f"shop_qty_{pid}",1))))
            if parts[2]=="inc": current=min(20,current+1)
            elif parts[2]=="dec": current=max(1,current-1)
            else: current=max(1,min(20,int(parts[2])))
            state[f"shop_qty_{pid}"]=current
            save_user_state()
            products=db("products",params={"id":f"eq.{pid}","active":"eq.true","select":"id,volume_gb,service_type","limit":"1"})
            if not products: answer_callback(query["id"],"محصول پیدا نشد"); return
            p=products[0]
            package_prices = {10:100, 20:200, 50:300, 100:800}
            volume = int(float(p.get("volume_gb") or 0))
            is_config_package = volume in package_prices and any(k in str(p.get("service_type","")).lower() for k in ("vpn","config","کانفیگ","vless","vmess"))
            base_price = package_prices[volume] if is_config_package else int(p.get("price") or 0)
            total_price = base_price + (current - 1) * 10
            title = f"بسته کانفیگ {volume} گیگ" if is_config_package else "بسته انتخابی"
            markup={"inline_keyboard":[[{"text":"➖","callback_data":f"qty:{pid}:dec"},{"text":f"👤 {current} کاربر","callback_data":f"qty:{pid}:{current}"},{"text":"➕","callback_data":f"qty:{pid}:inc"}],[{"text":f"🛍 ثبت سفارش | {total_price} توکن","callback_data":f"buy:{pid}:{current}"}]]}
            answer_callback(query["id"],f"{current} کاربر | {total_price} توکن")
            send(chat,f"📦 {title}\nقیمت پایه (۱ کاربر): {base_price} توکن\nتعداد کاربران: {current}\nهزینه کاربران اضافه: {(current-1)*10} توکن\nمبلغ کل: {total_price} توکن",markup)
            return
        if data.startswith("buy:"):
            parts=data.split(":")
            status=request_purchase(chat,user,int(parts[1]),int(parts[2]) if len(parts)>2 else 1)
            if status=="success":
                answer_callback(query["id"],"خرید با موفقیت انجام شد")
            elif status=="insufficient_balance":
                answer_callback(query["id"],"موجودی کافی نیست؛ کیف پول را شارژ کن")
            elif status=="out_of_stock":
                answer_callback(query["id"],"موجودی این بسته کافی نیست")
            elif status=="product_unavailable":
                answer_callback(query["id"],"این محصول در دسترس نیست")
            else:
                answer_callback(query["id"],"خرید انجام نشد؛ پیام ربات را بررسی کن")
        else: answer_callback(query["id"],"درخواست نامعتبر")
    except Exception as exc:
        answer_callback(query["id"],"خطا در ثبت درخواست")
        print(f"Callback failed: {type(exc).__name__}: {exc}")

def main():
    if not TOKEN: raise SystemExit("TELEGRAM_BOT_TOKEN is missing.")
    # This bot uses long polling. Remove a stale webhook without discarding queued updates.
    api("deleteWebhook", {"drop_pending_updates": False}, timeout=20)
    me=api("getMe",timeout=20)
    print("Database mode: " + ("connected credentials configured" if db_ready() else "DISABLED (bot runs without database)"))
    print("Authenticated as @"+me.get("username","unknown"))
    commands=[
      {"command":"start","description":"شروع و ساخت حساب کاربری"},
      {"command":"shop","description":"فروشگاه اشتراک‌ها"},
      {"command":"configs","description":"دریافت کانفیگ‌ها"},
      {"command":"proxies","description":"دریافت پروکسی تلگرام"},
      {"command":"me","description":"حساب کاربری من"},
      {"command":"orders","description":"خریدهای من"},
      {"command":"subscriptions","description":"اشتراک‌های فعال"},
      {"command":"usage","description":"حجم و زمان باقی‌مانده"},
      {"command":"admin","description":"پنل مدیریت"},
      {"command":"adminadd","description":"افزودن حساب مدیر (مدیر اصلی)"},
      {"command":"adminremove","description":"حذف دسترسی مدیر (مدیر اصلی)"},
      {"command":"adminapprove","description":"تأیید ثبت‌نام مدیر (مدیر اصلی)"},
      {"command":"stats","description":"گزارش آماری مدیریت"},
      {"command":"user","description":"گزارش فعالیت یک کاربر"}
    ]
    api("setMyCommands",{"commands":json.dumps(commands,ensure_ascii=False),"language_code":"fa"})
    offset=int(OFFSET_FILE.read_text().strip()) if OFFSET_FILE.exists() and OFFSET_FILE.read_text().strip().isdigit() else 0
    deadline=time.monotonic()+(5*60*60+50*60)
    retry_delay = 2
    last_auction_sweep=0.0
    while time.monotonic()<deadline:
        if db_ready() and time.monotonic()-last_auction_sweep>=60:
            try:
                auction_close_expired()
            except Exception as exc:
                print(f"Auction expiry check skipped: {type(exc).__name__}: {exc}",flush=True)
            last_auction_sweep=time.monotonic()
        try:
            updates=api("getUpdates",{"offset":offset,"timeout":20,"allowed_updates":json.dumps(["message","callback_query"])},timeout=30)
            retry_delay = 2
        except Exception as exc:
            message = str(exc)
            print(f"Polling connection failed: {type(exc).__name__}: {message}", flush=True)
            if "Telegram API error 401" in message:
                raise
            time.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 20)
            continue
        for update in updates:
            offset=max(offset,int(update["update_id"])+1)
            try:
                if "message" in update: handle_message(update["message"])
                elif "callback_query" in update: handle_callback(update["callback_query"])
            except Exception as exc:
                print(f"Update failed: {type(exc).__name__}: {exc}")
                target=update.get("message",{}).get("chat",{}).get("id")
                if target:
                    try: send(str(target),"خطایی رخ داد. کمی بعد دوباره تلاش کن.")
                    except Exception: pass
        OFFSET_FILE.write_text(str(offset)+"\n",encoding="ascii")
        save_user_state()

if __name__=="__main__": main()