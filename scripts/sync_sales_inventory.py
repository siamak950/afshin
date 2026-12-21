#!/usr/bin/env python3
"""Import Cloudflare community config feed into the bot's sellable inventory.

Requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY GitHub Actions secrets.
The bot assigns each inventory row once at purchase time. This does not impose
real bandwidth, expiry, or concurrent-user limits on upstream public nodes.
"""
import json
import os
import urllib.parse
import urllib.request

FEED = "https://afshin-config-sync.afshino950.workers.dev/api/free-configs?limit=100"
PACKAGES = (10, 20, 50, 100)
PREFIXES = ("vless://", "vmess://", "trojan://", "ss://", "ssr://",
            "hy2://", "hysteria2://", "tuic://")


def request_json(url, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={
        "apikey": SERVICE_KEY,
        "Authorization": "Bearer " + SERVICE_KEY,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Prefer": "return=minimal",
        "User-Agent": "Afshin-Config-Inventory-Sync/1.0",
    })
    with urllib.request.urlopen(req, timeout=35) as response:
        raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else []


SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
if not SUPABASE_URL or not SERVICE_KEY:
    raise SystemExit("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY secret")

feed = request_json(FEED)
items = feed.get("items", []) if isinstance(feed, dict) else []
configs = []
seen = set()
for item in items:
    value = str(item.get("config", "")).strip() if isinstance(item, dict) else ""
    if value and value.lower().startswith(PREFIXES) and value not in seen:
        seen.add(value)
        configs.append(value)
if not configs:
    raise SystemExit("Cloudflare feed is empty; refusing to alter inventory")

inserted_total = 0
for volume in PACKAGES:
    q = urllib.parse.urlencode({
        "service_type": "eq.VPN",
        "volume_gb": f"eq.{volume}",
        "select": "id,duration_days",
        "order": "id.asc",
        "limit": "1",
    }, safe=",")
    products = request_json(f"{SUPABASE_URL}/rest/v1/products?{q}")
    if not products:
        print(f"Package {volume}GB not initialized by the bot yet; skipped.")
        continue
    product_id = products[0]["id"]
    if products[0].get("duration_days") != 30:
        request_json(f"{SUPABASE_URL}/rest/v1/products?id=eq.{product_id}",
                     "PATCH", {"duration_days": 30})

    iq = urllib.parse.urlencode({
        "product_id": f"eq.{product_id}",
        "select": "config_text",
        "limit": "10000",
    }, safe=",")
    existing = request_json(f"{SUPABASE_URL}/rest/v1/inventory?{iq}")
    known = {str(row.get("config_text", "")) for row in existing}
    fresh = [value for value in configs if value not in known]
    for offset in range(0, len(fresh), 100):
        batch = [{"product_id": product_id, "config_text": value, "status": "available"}
                 for value in fresh[offset:offset + 100]]
        request_json(f"{SUPABASE_URL}/rest/v1/inventory", "POST", batch)
        inserted_total += len(batch)
    print(f"{volume}GB: {len(fresh)} new inventory items; {len(known)} already present.")

print(f"Inventory sync complete. Inserted {inserted_total} package-config records.")
