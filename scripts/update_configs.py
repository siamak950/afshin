#!/usr/bin/env python3
"""Aggregate publicly published V2Ray/Xray subscriptions every 8 hours.

Sources are community-maintained and may disappear or change format. This
collector validates URI syntax and deduplicates; it does not guarantee that a
node works on a particular Iranian ISP. Signup-based trial portals are listed
in trial_providers.txt; they cannot be scraped as shared feeds unless providers
publish a public subscription endpoint.
"""
import base64  # standard-library decoding for plain and Base64 subscription feeds
import re
import urllib.request
from datetime import datetime, timezone

# Public community feeds and aggregators. Signup-based trial portals are
# documented separately in trial_providers.txt.
SOURCES = [
    "https://raw.githubusercontent.com/Bllare/V2ray-Configs/main/ALL.txt",
    "https://raw.githubusercontent.com/0xRadikal/Free-v2ray-Configs/main/verified/configs_base64.txt",
    "https://raw.githubusercontent.com/0xRadikal/Free-v2ray-Configs/main/top100.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/vless.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/vmess.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/shadowsocks.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/trojan.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/HamrahAval.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/Irancell.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/Makhaberat.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/Samantel.txt",
    "https://raw.githubusercontent.com/V2RayRoot/V2RayConfig/main/Config/Shatel.txt",
    "https://raw.githubusercontent.com/Idolvpn/Automate-V2ray-Config-Collector/main/configs/mix_sub.txt",
    "https://raw.githubusercontent.com/Idolvpn/Automate-V2ray-Config-Collector/main/configs/lite_mix_sub.txt",
    "https://raw.githubusercontent.com/patterniha/Free-Configs/main/configs.txt",
    "https://raw.githubusercontent.com/itsyebekhe/PSG/main/subscriptions/xray/cdn",
    "https://raw.githubusercontent.com/iampedii/whitedns-sub/main/base64.txt",
    "https://openproxylist.com/v2ray/rawlist/text",
    "https://raw.githubusercontent.com/0xRadikal/Free-v2ray-Configs/main/all/configs_base64.txt",
    "https://raw.githubusercontent.com/kasesm/Free-Config/main/all_raw.txt",
    "https://raw.githubusercontent.com/PlanAslii/vira-v2ray-configs/main/all.txt",
    "https://raw.githubusercontent.com/MahanKenway/Freedom-V2Ray/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-config/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/youfoundamin/V2rayCollector/main/mixed_iran.txt",
    "https://raw.githubusercontent.com/longlon/v2ray-config/main/All_Configs_Sub.txt",
    "https://735754647.github.io/Free-Nodes/v2ray.txt",
    # MahsaNet public community-donated feeds
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mci/sub_1.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mci/sub_2.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mci/sub_3.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mci/sub_4.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mtn/sub_1.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mtn/sub_2.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mtn/sub_3.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/mtn/sub_4.txt",
    "https://raw.githubusercontent.com/mahsanet/MahsaFreeConfig/main/app/sub.txt",
]
PREFIXES = ("vless://", "vmess://", "trojan://", "ss://", "ssr://",
            "hy2://", "hysteria2://", "tuic://")
URI_RE = re.compile(r"^(?:vless|vmess|trojan|ss|ssr|hy2|hysteria2|tuic)://\S+$")

def decode_feed(raw):
    raw = raw.strip().lstrip("\ufeff")
    if "://" not in raw:
        compact = "".join(raw.split())
        try:
            decoded = base64.b64decode(compact + "=" * (-len(compact) % 4),
                                       validate=False).decode("utf-8", errors="ignore")
            if "://" in decoded:
                return decoded
        except Exception:
            pass
    return raw

nodes, seen, errors = [], set(), []
for source in SOURCES:
    try:
        req = urllib.request.Request(source, headers={"User-Agent": "afshin-config-updater/2.1"})
        with urllib.request.urlopen(req, timeout=35) as response:
            raw = response.read(8_000_000).decode("utf-8", errors="ignore")
        for line in decode_feed(raw).splitlines():
            item = line.strip().lstrip("\ufeff")
            if URI_RE.match(item) and item not in seen:
                seen.add(item)
                nodes.append(item)
    except Exception as exc:
        errors.append(f"{source}: {type(exc).__name__}: {exc}")

if not nodes:
    raise SystemExit("No valid URI collected; preserving previously published files.")

plain = "\n".join(nodes) + "\n"
with open("configs.txt", "w", encoding="utf-8") as f:
    f.write(plain)
with open("configs_base64.txt", "w", encoding="ascii") as f:
    f.write(base64.b64encode(plain.encode("utf-8")).decode("ascii") + "\n")

stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
with open("status.txt", "w", encoding="utf-8") as f:
    f.write(f"Last successful refresh: {stamp}\nUnique entries: {len(nodes)}\n")
    f.write(f"Sources configured: {len(SOURCES)}\nSources failed: {len(errors)}\n")
    if errors:
        f.write("Source errors (other sources may still have succeeded):\n")
        f.write("\n".join(errors) + "\n")
print(f"Published {len(nodes)} unique entries from {len(SOURCES)} configured sources.")
