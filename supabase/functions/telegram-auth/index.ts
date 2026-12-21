import { createClient } from "https://esm.sh/@supabase/supabase-js@2.49.1";

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-supabase-api-version",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Max-Age": "86400",
  "Vary": "Origin",
};
const json = (body: unknown, status=200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type":"application/json" } });

async function hmac(key: Uint8Array, data: string) {
  const k = await crypto.subtle.importKey("raw", key, {name:"HMAC", hash:"SHA-256"}, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(data)));
}
const hex = (b: Uint8Array) => [...b].map(x=>x.toString(16).padStart(2,"0")).join("");
function safeEqual(a:string,b:string) {
  if(a.length!==b.length) return false;
  let v=0; for(let i=0;i<a.length;i++) v|=a.charCodeAt(i)^b.charCodeAt(i);
  return v===0;
}
async function validateInitData(raw:string, botToken:string) {
  if(!raw || raw.length>8192) throw new Error("telegram_init_data_missing");
  const p=new URLSearchParams(raw), hash=p.get("hash")||"";
  if(!/^[a-f0-9]{64}$/i.test(hash)) throw new Error("telegram_hash_invalid");
  p.delete("hash");
  const pairs=[...p.entries()].sort(([a],[b])=>a < b ? -1 : a > b ? 1 : 0).map(([k,v])=>k+"="+v);
  const secret=await hmac(new TextEncoder().encode("WebAppData"),botToken);
  const expected=hex(await hmac(secret,pairs.join("\n")));
  if(!safeEqual(expected,hash.toLowerCase())) throw new Error("telegram_signature_invalid");
  const authDate=Number(p.get("auth_date")), now=Math.floor(Date.now()/1000);
  if(!Number.isFinite(authDate)||authDate>now+60||now-authDate>3600) throw new Error("telegram_auth_data_expired");
  const userRaw=p.get("user");
  if(!userRaw) throw new Error("telegram_user_missing");
  const user=JSON.parse(userRaw);
  if(!Number.isSafeInteger(user.id)||user.id<=0) throw new Error("telegram_user_id_invalid");
  const username=String(user.username||"").replace(/^@/,"").toLowerCase();
  return {id:user.id,username,first_name:String(user.first_name||"").slice(0,80),last_name:String(user.last_name||"").slice(0,80)};
}

Deno.serve(async req => {
  if(req.method==="OPTIONS") return new Response(null,{status:204,headers:cors});
  if(req.method!=="POST") return json({error:"method_not_allowed"},405);
  try {
    const body=await req.json().catch(()=>({}));
    const action=String(body.action||"");
    const password=String(body.password||"");
    if(action!=="register"&&action!=="login"&&action!=="set_admin_username") return json({error:"invalid_action"},400);
    if(action!=="set_admin_username"&&(password.length<8||password.length>128)) return json({error:"password_must_be_8_to_128_characters"},400);
    const botToken=Deno.env.get("TELEGRAM_BOT_TOKEN")||"";
    const url=Deno.env.get("SUPABASE_URL")||"";
    const secretBag=Deno.env.get("SUPABASE_SECRET_KEYS")||"";
    let serviceKey=Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")||Deno.env.get("SUPABASE_SECRET_KEY")||"";
    if(!serviceKey&&secretBag){try{const parsed=JSON.parse(secretBag);serviceKey=parsed.default||Object.values(parsed)[0] as string||"";}catch{}}
    const keyBag=Deno.env.get("SUPABASE_PUBLISHABLE_KEYS")||"";
    let publishable=Deno.env.get("SUPABASE_ANON_KEY")||Deno.env.get("SUPABASE_PUBLISHABLE_KEY")||"";
    if(!publishable&&keyBag){try{const parsed=JSON.parse(keyBag);publishable=parsed.default||Object.values(parsed)[0] as string||"";}catch{}}
    if(!botToken||!url||!serviceKey||!publishable) return json({error:"server_secrets_not_configured"},500);
    const admin=createClient(url,serviceKey,{auth:{autoRefreshToken:false,persistSession:false}});
    if(action==="set_admin_username") {
      const token=(req.headers.get("Authorization")||"").replace(/^Bearer\\s+/i,"");
      if(!token) return json({error:"admin_session_required"},401);
      const client=createClient(url,publishable,{auth:{autoRefreshToken:false,persistSession:false}});
      const verified=await client.auth.getUser(token);
      const authUser=verified.data.user;
      if(verified.error||!authUser) return json({error:"invalid_session"},401);
      const found=await admin.from("game_profiles").select("id,role,status").eq("id",authUser.id).maybeSingle();
      if(found.error||!found.data) return json({error:"profile_not_found"},404);
      if(!["owner","manager"].includes(found.data.role)||found.data.status!=="active") return json({error:"admin_only"},403);
      const next=String(body.loginUsername||"").trim().replace(/^@/,"").toLowerCase();
      if(!/^[a-z][a-z0-9_]{4,31}$/.test(next)) return json({error:"admin_username_invalid"},400);
      const changed=await admin.from("game_profiles").update({admin_login_username:next}).eq("id",authUser.id).select("admin_login_username").single();
      if(changed.error) return json({error:changed.error.code==="23505"?"admin_username_taken":"admin_username_update_failed"},400);
      return json({admin_login_username:changed.data.admin_login_username});
    }
    const tg=await validateInitData(String(body.initData||""),botToken);
    const email="tg_"+tg.id+"@telegram.invalid";
    const lookup=await admin.from("game_profiles").select("id,username,admin_login_username,role,status,coins,telegram_user_id,suspended_until").eq("telegram_user_id",tg.id).maybeSingle();
    if(lookup.error) throw new Error("profile_lookup_failed:"+lookup.error.message);
    let profile:any=lookup.data;
    let authId:string;
    const ownerTelegramId=Deno.env.get("OWNER_TELEGRAM_ID")||"";
    if(action==="register") {
      if(!/^[a-z][a-z0-9_]{4,31}$/.test(tg.username)) return json({error:"telegram_username_required"},400);
      if(!profile) {
        const created=await admin.auth.admin.createUser({
          email,password,email_confirm:true,
          user_metadata:{username:tg.username,display_name:[tg.first_name,tg.last_name].filter(Boolean).join(" "),telegram_user_id:tg.id}
        });
        if(created.error) throw new Error("account_create_failed:"+created.error.message);
        authId=created.data.user.id;
        const wait=await admin.from("game_profiles").select("id,username,admin_login_username,role,status,coins,telegram_user_id,suspended_until").eq("id",authId).single();
        if(wait.error) throw new Error("profile_bootstrap_failed:"+wait.error.message);
        profile=wait.data;
      } else {
        authId=profile.id;
        const updated=await admin.auth.admin.updateUserById(authId,{password});
        if(updated.error) throw new Error("account_password_setup_failed:"+updated.error.message);
      }
    } else {
      if(!profile) return json({error:"account_not_registered"},404);
      const supplied=String(body.loginUsername||"").trim().toLowerCase();
      const expected=["owner","manager"].includes(profile.role)?String(profile.admin_login_username||profile.username).toLowerCase():String(profile.username).toLowerCase();
      const isEmail=/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(supplied);
      // Signed Telegram initData proves the Telegram identity; password is
      // still checked against the existing linked Auth account below.
      if(!supplied||(!isEmail&&supplied.replace(/^@/,"")!==expected)) return json({error:"invalid_login_identifier"},401);
      authId=profile.id;
    }
    if(profile && profile.status==="suspended" && profile.suspended_until && new Date(profile.suspended_until).getTime()<=Date.now()) {
      const restored=await admin.from("game_profiles").update({status:"active",suspended_until:null,updated_at:new Date().toISOString()}).eq("id",profile.id).select("id,username,admin_login_username,role,status,coins,telegram_user_id,suspended_until").single();
      if(restored.error) throw new Error("expired_suspension_restore_failed");
      profile=restored.data;
    }
    if(ownerTelegramId && String(tg.id)===ownerTelegramId) {
      const own=await admin.from("game_profiles").update({role:"owner",status:"active"}).eq("id",authId);
      if(own.error) throw new Error("owner_bootstrap_failed:"+own.error.message);
      profile.role="owner";profile.status="active";
    }
    const client=createClient(url,publishable,{auth:{autoRefreshToken:false,persistSession:false}});
    const signed=await client.auth.signInWithPassword({email,password});
    if(signed.error||!signed.data.session) {
      if(action==="register") throw new Error("session_issue_failed:"+(signed.error?.message||"no_session"));
      return json({error:"invalid_password"},401);
    }
    const fresh=await admin.from("game_profiles").select("id,username,admin_login_username,role,status,coins,telegram_user_id,suspended_until").eq("id",authId).single();
    if(fresh.error) throw new Error("profile_read_failed:"+fresh.error.message);
    profile=fresh.data;
    return json({
      session:signed.data.session,
      profile:{id:profile.id,telegram_user_id:profile.telegram_user_id,username:profile.username,admin_login_username:profile.admin_login_username,role:profile.role,status:profile.status,coins:profile.coins}
    });
  } catch(e) {
    const message=e instanceof Error?e.message:"unknown_error";
    return json({error:message},400);
  }
});
