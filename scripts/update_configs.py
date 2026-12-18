#!/usr/bin/env python3
"""Refresh public V2Ray/Xray nodes daily. Never treat public nodes as trusted."""
import base64
import urllib.request
from datetime import datetime, timezone

SOURCES = [
    "https://raw.githubusercontent.com/Bllare/V2ray-Configs/main/ALL.txt",
    "https://raw.githubusercontent.com/0xRadikal/Free-v2ray-Configs/main/verified/configs_base64.txt",
]
PREFIXES = ("vless://", "vmess://", "trojan://", "ss://", "ssr://", "hy2://", "hysteria2://", "tuic://")

def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "afshin-config-updater/1.0"})
    with urllib.request.urlopen(req, timeout=40) as response:
        raw = response.read().decode("utf-8", errors="ignore").strip()
    # Some feeds publish a base64-encoded subscription; decode only when no URI is visible.
    if "://" not in raw:
        try:
            raw = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", errors="ignore")
        except Exception:
            pass
    return raw

nodes = []
seen = set()
errors = []
for source in SOURCES:
    try:
        for line in download(source).splitlines():
            item = line.strip()
            if item.startswith(PREFIXES) and item not in seen:
                seen.add(item)
                nodes.append(item)
    except Exception as exc:
        errors.append(f"{source}: {type(exc).__name__}: {exc}")

if not nodes:
    raise SystemExit("No valid proxy URI was collected; keeping the previous published list.")

with open("configs.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(nodes) + "\n")

stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
with open("status.txt", "w", encoding="utf-8") as f:
    f.write(f"Last successful refresh: {stamp}\nUnique entries: {len(nodes)}\n")
    if errors:
        f.write("Source errors (other sources may still have succeeded):\n")
        f.write("\n".join(errors) + "\n")
print(f"Published {len(nodes)} unique entries.")
