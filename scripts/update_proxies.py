#!/usr/bin/env python3
"""Refresh public Telegram MTProto and SOCKS5 proxy lists."""
import re, urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

MT_SOURCES = [
 "https://raw.githubusercontent.com/iwizard7/MTProxy_list/data/working.txt",
 "https://raw.githubusercontent.com/tgmtproxy/telegram-mtproto-proxy-list/main/proxies.txt",
 "https://raw.githubusercontent.com/SoliSpirit/mtproto/master/all_proxies.txt",
 "https://raw.githubusercontent.com/ALIILAPRO/MTProtoProxy/main/mtproto.txt",
 "https://raw.githubusercontent.com/Surfboardv2ray/TGProto/main/proxies.txt",
 "https://raw.githubusercontent.com/kort0881/telegram-proxy-collector/main/verified/proxy_links_tme_clean.txt",
]
SOCKS_SOURCES = [
 "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
 "https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt",
]
def read(url):
 req=urllib.request.Request(url,headers={"User-Agent":"AfshinVPNManager/1.0"})
 with urllib.request.urlopen(req,timeout=25) as r: return r.read(8_000_000).decode("utf-8","ignore")
def valid_mt(line):
 try:
  u=urlparse(line)
  q=parse_qs(u.query)
  return u.scheme=="https" and u.netloc=="t.me" and u.path=="/proxy" and bool(q.get("server") and q.get("port") and q.get("secret"))
 except Exception: return False
mt, socks, errors = [], [], []
for src in MT_SOURCES:
 try:
  for line in read(src).splitlines():
   line=line.strip()
   if valid_mt(line) and line not in mt: mt.append(line)
 except Exception as e: errors.append(f"MTProto {src}: {type(e).__name__}")
for src in SOCKS_SOURCES:
 try:
  for line in read(src).splitlines():
   line=line.strip().replace("socks5://","").replace("socks5h://","")
   if line and not line.startswith("#") and re.fullmatch(r"(?:(?:[^:@\\s]+):(?:[^@\\s]+)@)?(?:[A-Za-z0-9.-]+|\\[[0-9a-fA-F:]+\\]):[0-9]{1,5}",line):
    if line not in socks: socks.append(line)
 except Exception as e: errors.append(f"SOCKS5 {src}: {type(e).__name__}")
if not mt and not socks: raise SystemExit("No proxy entries collected; keeping previous lists.")
if mt: open("mtproto.txt","w",encoding="utf-8").write("\n".join(mt)+"\n")
if socks: open("socks5.txt","w",encoding="utf-8").write("\n".join(socks)+"\n")
stamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
open("proxy_status.txt","w",encoding="utf-8").write(
 f"Last proxy refresh: {stamp}\nMTProto entries: {len(mt)}\nSOCKS5 entries: {len(socks)}\n"
 f"MTProto sources: {len(MT_SOURCES)}\nSOCKS5 sources: {len(SOCKS_SOURCES)}\nSources failed: {len(errors)}\n"
 + ("\n".join(errors)+"\n" if errors else ""))
print(f"Collected MTProto={len(mt)}, SOCKS5={len(socks)}")
