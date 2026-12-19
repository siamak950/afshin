#!/usr/bin/env python3
"""Sync worldwide football fixtures and settle free-play predictions."""
import json, os, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone

API_KEY=os.environ.get("FOOTBALL_API_KEY","").strip()
DB_URL=os.environ.get("SUPABASE_URL","").strip().rstrip("/")
DB_KEY=os.environ.get("SUPABASE_SERVICE_ROLE_KEY","").strip()
BOT_TOKEN=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
API_BASE="https://v3.football.api-sports.io"

def request(url, headers=None, data=None, method=None, timeout=40):
    req=urllib.request.Request(url,data=data,headers=headers or {},method=method)
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            raw=response.read().decode("utf-8","replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail=exc.read().decode("utf-8","replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:500]}") from exc

def football_get(params):
    url=API_BASE+"/fixtures?"+urllib.parse.urlencode(params)
    result=request(url,{"x-apisports-key":API_KEY})
    errors=result.get("errors")
    if errors: raise RuntimeError(f"Football API error: {errors}")
    return result.get("response") or []

def db_request(table,method="GET",params=None,payload=None,prefer=None):
    query=urllib.parse.urlencode(params or {},doseq=True)
    url=DB_URL+"/rest/v1/"+table+("?"+query if query else "")
    headers={"apikey":DB_KEY,"Authorization":"Bearer "+DB_KEY,"Content-Type":"application/json"}
    if prefer: headers["Prefer"]=prefer
    body=None if payload is None else json.dumps(payload,ensure_ascii=False).encode()
    return request(url,headers,body,method)

def rpc(name,payload):
    url=DB_URL+"/rest/v1/rpc/"+name
    headers={"apikey":DB_KEY,"Authorization":"Bearer "+DB_KEY,"Content-Type":"application/json"}
    return request(url,headers,json.dumps(payload).encode(),"POST")

def telegram_send(chat_id,text):
    if not BOT_TOKEN: return
    url=f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        request(url,{"Content-Type":"application/json"},json.dumps({"chat_id":chat_id,"text":text}).encode(),"POST",15)
    except Exception as exc:
        print(f"Telegram notification failed for {chat_id}: {exc}",flush=True)

def map_fixture(item):
    fixture=item.get("fixture") or {}
    league=item.get("league") or {}
    teams=item.get("teams") or {}
    home=teams.get("home") or {}; away=teams.get("away") or {}
    goals=item.get("goals") or {}
    status=fixture.get("status") or {}
    date=fixture.get("date")
    if not fixture.get("id") or not date or not home.get("name") or not away.get("name"):
        return None
    return {
      "fixture_id":int(fixture["id"]),"league_id":league.get("id"),
      "league_name":league.get("name") or "Football",
      "league_country":league.get("country"),"home_name":home.get("name"),
      "away_name":away.get("name"),"home_logo":home.get("logo"),"away_logo":away.get("logo"),
      "kickoff_at":date,"status_short":status.get("short") or "NS",
      "status_long":status.get("long"),"elapsed":status.get("elapsed"),
      "home_goals":goals.get("home"),"away_goals":goals.get("away"),
      "last_api_update":datetime.now(timezone.utc).isoformat(),"updated_at":datetime.now(timezone.utc).isoformat()
    }

def main():
    if not (API_KEY and DB_URL and DB_KEY):
        raise SystemExit("Missing FOOTBALL_API_KEY, SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
    now=datetime.now(timezone.utc)
    today=now.date()
    # One request per 15-minute run: today's fixtures include live and completed scores.
    today_items=football_get({"date":today.isoformat(),"timezone":"UTC"})
    # One additional request per UTC day loads tomorrow's worldwide fixtures.
    # The current Free API plan does not include the "next" parameter.
    state=db_request("football_sync_state",params={"key":"eq.future_fixtures","select":"value","limit":"1"})
    if not state or state[0].get("value")!=today.isoformat():
        # Cache tomorrow and the day after for a rolling 48-hour league search.
        for offset in (1, 2):
            future_items=football_get({"date":(today+timedelta(days=offset)).isoformat(),"timezone":"UTC"})
            today_items.extend(future_items)
        # Explicit Iranian competitions: Persian Gulf Pro League, Azadegan League, Hazfi Cup.
        for offset in (0, 1, 2):
            for league_id in (195, 196, 576):
                iran_items=football_get({"league":league_id,"date":(today+timedelta(days=offset)).isoformat(),"timezone":"UTC"})
                today_items.extend(iran_items)
        db_request("football_sync_state","POST",{"on_conflict":"key"},
                   {"key":"future_fixtures","value":today.isoformat(),"updated_at":now.isoformat()},
                   "resolution=merge-duplicates,return=minimal")
    mapped=[row for row in (map_fixture(x) for x in today_items) if row]
    if mapped:
        db_request("football_matches","POST",{"on_conflict":"fixture_id"},mapped,
                   "resolution=merge-duplicates,return=minimal")
    settled=0
    pending_rows=db_request("football_predictions",params={
      "status":"eq.pending","select":"fixture_id","limit":"10000"})
    pending_ids={int(item["fixture_id"]) for item in pending_rows if item.get("fixture_id") is not None}
    for row in mapped:
        status=row["status_short"]
        fixture_id=row["fixture_id"]
        if fixture_id not in pending_ids:
            continue
        if status in ("FT","AET","PEN"):
            result=rpc("football_settle_match",{"p_fixture_id":fixture_id})
            if isinstance(result,dict) and result.get("ok") and not result.get("already_settled"):
                settled+=1
                predictions=db_request("football_predictions",params={
                  "fixture_id":f"eq.{fixture_id}","select":"telegram_id,pick,stake_points,payout_points,status"})
                for p in predictions:
                    won=p.get("status")=="won"
                    refunded=p.get("status")=="refunded"
                    title="🏆 پیش‌بینی فوتبال درست بود!" if won else ("↩️ امتیاز پیش‌بینی برگشت داده شد." if refunded else "نتیجه پیش‌بینی فوتبال ثبت شد.")
                    telegram_send(p["telegram_id"],f"{title}\nمسابقه #{fixture_id}\nمبلغ: {int(p.get('stake_points') or 0):,} امتیاز\nدریافتی: {int(p.get('payout_points') or 0):,} امتیاز")
        elif status in ("CANC","ABD"):
            rpc("football_void_match",{"p_fixture_id":fixture_id})
    print(f"Football sync: {len(mapped)} fixtures processed; {settled} matches settled.",flush=True)

if __name__=="__main__":
    main()
