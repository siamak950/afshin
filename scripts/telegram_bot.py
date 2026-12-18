#!/usr/bin/env python3
"""Afshin VPN Manager Telegram bot. Long-polls Telegram during each Actions run."""
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
# Fallback to the Telegram account ID supplied by the owner, in case the repo
# secret was not created or was given the wrong name.
ALLOWED_CHAT = (os.environ.get("TELEGRAM_CHAT_ID", "").strip() or "9222523986")
API = f"https://api.telegram.org/bot{TOKEN}/"
OFFSET_FILE = Path("bot_offset.txt")
BASE = "https://raw.githubusercontent.com/siamak950/afshin/master/"

def api(method, data=None, timeout=35):
    payload = urllib.parse.urlencode(data or {}).encode()
    req = urllib.request.Request(API + method, data=payload)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        result = json.loads(r.read().decode())
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error in {method}")
    return result["result"]

def send_text(chat_id, text):
    api("sendMessage", {"chat_id": chat_id, "text": text})

def send_file(chat_id, filename, caption=None):
    data = Path(filename).read_bytes()
    boundary = "----AfshinBotBoundary"
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n",
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{Path(filename).name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
    ]
    if caption:
        parts.insert(1, f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n")
    body = "".join(parts).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(API + "sendDocument", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        result = json.loads(r.read().decode())
    if not result.get("ok"):
        raise RuntimeError("Telegram could not send the file")

def download(url, target):
    req = urllib.request.Request(url, headers={"User-Agent": "AfshinVPNManager/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        Path(target).write_bytes(r.read(20_000_000))

def make_protocol_file(proto):
    raw = urllib.request.urlopen(BASE + "configs.txt", timeout=40).read().decode("utf-8", "ignore")
    rows = [x.strip() for x in raw.splitlines() if x.strip().lower().startswith(proto + "://")]
    Path(proto + ".txt").write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    return proto + ".txt", len(rows)

def handle(message):
    chat = str(message.get("chat", {}).get("id", ""))
    if chat != ALLOWED_CHAT:
        return
    command = (message.get("text") or "").strip().lower().split("@", 1)[0]
    if command in ("/start", "/help"):
        send_text(chat, "سلام! 🤖\nبه Afshin VPN Manager خوش اومدی.\n\n/all دریافت همه کانفیگ‌ها\n/vless کانفیگ‌های VLESS\n/vmess کانفیگ‌های VMess\n/trojan کانفیگ‌های Trojan\n/ss کانفیگ‌های Shadowsocks\n/status وضعیت آخرین جمع‌آوری\n\nفایل‌ها از منابع عمومی جمع‌آوری می‌شن و هنوز تست اتصال واقعی انجام نمی‌شه.")
    elif command == "/all":
        download(BASE + "configs.txt", "configs.txt")
        send_file(chat, "configs.txt", "همه کانفیگ‌های جمع‌آوری‌شده")
    elif command in ("/vless", "/vmess", "/trojan", "/ss", "/ssr", "/hy2", "/tuic"):
        proto = command[1:]
        filename, count = make_protocol_file(proto)
        if count:
            send_file(chat, filename, f"{proto.upper()} | تعداد: {count}")
        else:
            send_text(chat, f"فعلاً کانفیگ {proto.upper()} در فهرست نیست.")
    elif command == "/status":
        download(BASE + "status.txt", "status.txt")
        send_file(chat, "status.txt", "وضعیت آخرین به‌روزرسانی")
    else:
        send_text(chat, "دستور رو نشناختم. /help رو بفرست.")

def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing. Add it in GitHub Actions secrets.")
    me = api("getMe", timeout=20)
    print("Telegram bot authenticated as @" + me.get("username", "unknown"))
    offset = int(OFFSET_FILE.read_text().strip()) if OFFSET_FILE.exists() and OFFSET_FILE.read_text().strip().isdigit() else 0
    deadline = time.monotonic() + 230
    while time.monotonic() < deadline:
        updates = api("getUpdates", {"offset": offset, "timeout": 20, "allowed_updates": json.dumps(["message"])}, timeout=30)
        for update in updates:
            offset = max(offset, int(update["update_id"]) + 1)
            try:
                handle(update.get("message", {}))
            except Exception as exc:
                msg = update.get("message", {})
                chat = str(msg.get("chat", {}).get("id", ""))
                if chat == ALLOWED_CHAT:
                    try:
                        send_text(chat, "در دریافت فایل خطایی پیش اومد. چند دقیقه دیگه دوباره امتحان کن.")
                    except Exception:
                        pass
                print(f"Update processing failed: {type(exc).__name__}: {exc}")
        OFFSET_FILE.write_text(str(offset) + "\n", encoding="ascii")
    print("Polling window completed.")
    
if __name__ == "__main__":
    main()
