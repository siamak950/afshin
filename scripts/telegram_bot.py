#!/usr/bin/env python3
"""Afshin VPN Manager: text lists and one-tap Telegram proxy links."""
import json, os, time, urllib.parse, urllib.request
from pathlib import Path

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_CHAT = (os.environ.get("TELEGRAM_CHAT_ID", "").strip() or "9222523986")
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

def send_text(chat_id, text):
    # Telegram text limit is 4096 characters; split safely between entries.
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > 3900 and current:
            chunks.append(current); current = ""
        current += line
    if current: chunks.append(current)
    for chunk in chunks or ["فهرست خالی است."]:
        api("sendMessage", {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": "true"})

def fetch_text(name):
    req = urllib.request.Request(BASE + name, headers={"User-Agent":"AfshinVPNManager/1.0"})
    with urllib.request.urlopen(req, timeout=40) as response:
        return response.read(12_000_000).decode("utf-8", "ignore")

def format_config_list(proto=None):
    raw = fetch_text("configs.txt")
    rows = [x.strip() for x in raw.splitlines() if x.strip() and (proto is None or x.lower().startswith(proto + "://"))]
    if not rows: return "فعلاً کانفیگی در این دسته وجود ندارد."
    title = "همه کانفیگ‌ها" if proto is None else proto.upper()
    out = [f"📡 {title} | تعداد: {len(rows)}", ""]
    for i, row in enumerate(rows, 1):
        out.extend([f"━━━━━━━━━━━━━━\n🔹 کانفیگ {i}", row, ""])
    return "\n".join(out)

def format_proxy_list(kind):
    filename = "mtproto.txt" if kind == "mtproto" else "socks5.txt"
    raw = fetch_text(filename)
    rows = [x.strip() for x in raw.splitlines() if x.strip() and not x.startswith("#")]
    if not rows: return f"فعلاً پروکسی {kind.upper()} در فهرست نیست."
    title = "MTProto تلگرام" if kind == "mtproto" else "SOCKS5 تلگرام"
    out = [f"📡 فهرست {title}", f"تعداد: {len(rows)}", ""]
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
            out.extend([f"━━━━━━━━━━━━━━\n🔹 پروکسی {i}", link, ""])
    return "\n".join(out) if len(out) > 3 else "هیچ لینک معتبر قابل نمایشی در فهرست پیدا نشد."

def handle(message):
    chat = str(message.get("chat", {}).get("id", ""))
    if chat != ALLOWED_CHAT:
        print(f"Ignored Telegram message from chat_id={chat}; configured chat_id={ALLOWED_CHAT}")
        return
    command = (message.get("text") or "").strip().lower().split("@", 1)[0]
    if command in ("/start", "/help"):
        send_text(chat, "سلام! 🤖\nبه Afshin VPN Manager خوش اومدی.\n\n/all همه کانفیگ‌ها\n/vless کانفیگ VLESS\n/vmess کانفیگ VMess\n/trojan کانفیگ Trojan\n/ss کانفیگ Shadowsocks\n/mtproto پروکسی‌های MTProto با لینک افزودن\n/socks پروکسی‌های SOCKS5 با لینک افزودن\n/proxy هر دو نوع پروکسی\n/status وضعیت به‌روزرسانی\n\nپروکسی‌های عمومی متعلق به اشخاص ثالث‌اند؛ برای اطلاعات حساس از آن‌ها استفاده نکن.")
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
