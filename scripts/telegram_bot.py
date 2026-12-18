#!/usr/bin/env python3
"""Afshin VPN Manager: text lists and one-tap Telegram proxy links."""
import json, os, time, urllib.parse, urllib.request
from pathlib import Path

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_CHAT = (os.environ.get("TELEGRAM_CHAT_ID", "").strip() or "279207339")
API = f"https://api.telegram.org/bot{TOKEN}/"
BASE = "https://raw.githubusercontent.com/siamak950/afshin/master/"
OFFSET_FILE = Path("bot_offset.txt")

def api(method, data=None, timeout=35):
    req = urllib.request.Request(API + method, data=urllib.parse.urlencode(data or {}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error in {method}")
    return result["result"]

def send_text(chat_id, text, reply_markup=None):
    # Telegram text limit is 4096 characters; split safely between entries.
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > 3900 and current:
            chunks.append(current); current = ""
        current += line
    if current: chunks.append(current)
    for chunk in chunks or ["فهرست خالی است."]:
        data = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": "true"}
        if reply_markup and len(chunks) == 1: data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        api("sendMessage", data)

def fetch_text(name):
    req = urllib.request.Request(BASE + name, headers={"User-Agent":"AfshinVPNManager/1.0"})
    with urllib.request.urlopen(req, timeout=40) as response:
        return response.read(12_000_000).decode("utf-8", "ignore")

def format_config_list(proto=None):
    raw = fetch_text("configs.txt")
    rows = [x.strip() for x in raw.splitlines() if x.strip() and (proto is None or x.lower().startswith(proto + "://"))]
    if not rows: return "فعلاً کانفیگی در این دسته وجود ندارد."
    title = "همه کانفیگ‌ها" if proto is None else proto.upper()
    out = [f"🚀✨ {title} ✨🚀", f"📦 تعداد کانفیگ‌ها: {len(rows)}", "━━━━━━━━━━━━━━━━━━", ""]
    for i, row in enumerate(rows, 1):
        out.extend(["┏━━━━━━━━━━━━━━━━━━━━", f"┃ 🚀 کانفیگ شماره {i}", "┣━━━━━━━━━━━━━━━━━━━━", f"┃ {row}", "┗━━━━━━━━━━━━━━━━━━━━", ""])
    return "\n".join(out)

def format_proxy_list(kind):
    filename = "mtproto.txt" if kind == "mtproto" else "socks5.txt"
    raw = fetch_text(filename)
    rows = [x.strip() for x in raw.splitlines() if x.strip() and not x.startswith("#")]
    if not rows: return f"فعلاً پروکسی {kind.upper()} در فهرست نیست."
    title = "MTProto تلگرام" if kind == "mtproto" else "SOCKS5 تلگرام"
    out = [f"🛰️✨ فهرست {title} ✨🛰️", f"📦 تعداد: {len(rows)}", "━━━━━━━━━━━━━━━━━━", ""]
    for i, row in enumerate(rows, 1):
        if kind == "mtproto":
            link = row if row.startswith("https://t.me/proxy?") else ""
        else:
            # Supports host:port and user:pass@host:port.
            auth, at, endpoint = row.rpartition("@")
            if not at: endpoint, auth = row, ""
            host, sep, port = endpoint.rpartition(":")
            if not sep or not port.isdigit(): continue
            params = {"server":host.strip("[]"), "port":port}
            if auth:
                user, colon, password = auth.partition(":")
                if colon: params.update({"user":user, "pass":password})
            link = "https://t.me/socks?" + urllib.parse.urlencode(params)
        if link:
            out.extend(["┏━━━━━━━━━━━━━━━━━━━━", f"┃ 🛰️ پروکسی شماره {i}", "┣━━━━━━━━━━━━━━━━━━━━", f"┃ {link}", "┗━━━━━━━━━━━━━━━━━━━━", ""])
    return "\n".join(out) if len(out) > 3 else "هیچ لینک معتبر قابل نمایشی در فهرست پیدا نشد."

def handle(message):
    chat = str(message.get("chat", {}).get("id", ""))
    if chat != ALLOWED_CHAT:
        print(f"Ignored Telegram message from chat_id={chat}; configured chat_id={ALLOWED_CHAT}")
        return
    command = (message.get("text") or "").strip().lower().split("@", 1)[0]
    buttons = {
        "📡 همه کانفیگ‌ها": "/all", "🧩 vless": "/vless",
        "💠 vmess": "/vmess", "🛡 trojan": "/trojan",
        "🔷 shadowsocks": "/ss", "🚀 mtproto": "/mtproto",
        "🌐 socks5": "/socks", "⚡ همه پروکسی‌ها": "/proxy",
        "📊 وضعیت": "/status", "ℹ️ راهنما": "/help"
    }
    command = buttons.get(command, command)
    if command in ("/start", "/help"):
        keyboard = {"keyboard": [
            [{"text":"📡 همه کانفیگ‌ها"}, {"text":"⚡ همه پروکسی‌ها"}],
            [{"text":"🧩 VLESS"}, {"text":"💠 VMESS"}, {"text":"🛡 TROJAN"}],
            [{"text":"🔷 Shadowsocks"}, {"text":"🚀 MTProto"}, {"text":"🌐 SOCKS5"}],
            [{"text":"📊 وضعیت"}, {"text":"ℹ️ راهنما"}]
        ], "resize_keyboard": True, "is_persistent": True}
        send_text(chat, "╔══════════════════════════╗\\n║   🌟 Afshin VPN Manager 🤖   ║\\n╚══════════════════════════╝\\n\\n🚀 کانفیگ‌ها و پروکسی‌های تازه\\n👇 از دکمه‌های پایین یا فهرست دستورات استفاده کن.\\n\\n🔐 پروکسی‌ها عمومی‌اند؛ برای اطلاعات حساس استفاده نکن.", keyboard)
    elif command == "/all": send_text(chat, format_config_list())
    elif command in ("/vless", "/vmess", "/trojan", "/ss", "/ssr", "/hy2", "/tuic"):
        send_text(chat, format_config_list(command[1:]))
    elif command == "/mtproto": send_text(chat, format_proxy_list("mtproto"))
    elif command == "/socks": send_text(chat, format_proxy_list("socks5"))
    elif command == "/proxy":
        send_text(chat, format_proxy_list("mtproto") + "\n\n" + format_proxy_list("socks5"))
    elif command == "/status":
        send_text(chat, fetch_text("status.txt") + "\n\n" + fetch_text("proxy_status.txt"))
    else: send_text(chat, "دستور رو نشناختم. /help رو بفرست.")

def main():
    if not TOKEN: raise SystemExit("TELEGRAM_BOT_TOKEN is missing.")
    me = api("getMe", timeout=20)
    print("Telegram bot authenticated as @" + me.get("username", "unknown"))
    commands = [
        {"command":"start","description":"🏠 شروع و نمایش منوی اصلی"},
        {"command":"help","description":"ℹ️ راهنمای ربات و دستورات"},
        {"command":"all","description":"📡 دریافت همه کانفیگ‌ها"},
        {"command":"vless","description":"🧩 کانفیگ‌های VLESS"},
        {"command":"vmess","description":"💠 کانفیگ‌های VMESS"},
        {"command":"trojan","description":"🛡 کانفیگ‌های TROJAN"},
        {"command":"ss","description":"🔷 کانفیگ‌های Shadowsocks"},
        {"command":"ssr","description":"🔹 کانفیگ‌های ShadowsocksR"},
        {"command":"hy2","description":"⚡ کانفیگ‌های Hysteria2"},
        {"command":"tuic","description":"🚀 کانفیگ‌های TUIC"},
        {"command":"mtproto","description":"📲 پروکسی‌های MTProto تلگرام"},
        {"command":"socks","description":"🌐 پروکسی‌های SOCKS5"},
        {"command":"proxy","description":"🛰️ همه پروکسی‌ها"},
        {"command":"status","description":"📊 وضعیت به‌روزرسانی فهرست‌ها"}
    ]
    api("setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False), "language_code":"fa"})
    print("Telegram command menu registered.")
    offset = int(OFFSET_FILE.read_text().strip()) if OFFSET_FILE.exists() and OFFSET_FILE.read_text().strip().isdigit() else 0
    deadline = time.monotonic() + 230
    while time.monotonic() < deadline:
        updates = api("getUpdates", {"offset":offset,"timeout":20,"allowed_updates":json.dumps(["message"])}, timeout=30)
        for update in updates:
            offset = max(offset, int(update["update_id"]) + 1)
            try: handle(update.get("message", {}))
            except Exception as exc:
                msg = update.get("message", {}); chat = str(msg.get("chat", {}).get("id", ""))
                if chat == ALLOWED_CHAT:
                    try: send_text(chat, "در دریافت فهرست خطایی پیش اومد. چند دقیقه دیگه دوباره امتحان کن.")
                    except Exception: pass
                print(f"Update processing failed: {type(exc).__name__}: {exc}")
        OFFSET_FILE.write_text(str(offset) + "\n", encoding="ascii")

if __name__ == "__main__": main()
