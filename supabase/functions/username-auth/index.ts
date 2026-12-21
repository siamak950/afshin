import { createClient } from "https://esm.sh/@supabase/supabase-js@2.49.1";

const cors = {"Access-Control-Allow-Origin":"*","Access-Control-Allow-Headers":"authorization, apikey, content-type","Access-Control-Allow-Methods":"POST, OPTIONS"};
const reply = (data:unknown,status=200) => new Response(JSON.stringify(data),{status,headers:{...cors,"Content-Type":"application/json"}});
Deno.serve(async req => {
  if(req.method==="OPTIONS") return new Response(null,{status:204,headers:cors});
  if(req.method!=="POST") return reply({error:"درخواست نامعتبر است."},405);
  try {
    const body=await req.json();
    const action=String(body.action||""), username=String(body.username||"").trim().replace(/^@/,"").toLowerCase();
    const password=String(body.password||"");
    if(!/^[a-z][a-z0-9_]{4,31}$/.test(username)) return reply({error:"نام کاربری باید ۵ تا ۳۲ کاراکتر انگلیسی باشد."},400);
    if(password.length<8||password.length>128) return reply({error:"رمز باید بین ۸ تا ۱۲۸ کاراکتر باشد."},400);
    if(action!=="register"&&action!=="login") return reply({error:"درخواست نامعتبر است."},400);
    const url=Deno.env.get("SUPABASE_URL")||"";
    const service=Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")||Deno.env.get("SUPABASE_SECRET_KEY")||"";
    const publish=Deno.env.get("SUPABASE_ANON_KEY")||Deno.env.get("SUPABASE_PUBLISHABLE_KEY")||"";
    if(!url||!service||!publish) return reply({error:"تنظیمات سرور کامل نیست."},500);
    const admin=createClient(url,service,{auth:{autoRefreshToken:false,persistSession:false}});
    let profile:any=null, email="";
    if(action==="register") {
      const exists=await admin.from("game_profiles").select("id").eq("username",username).maybeSingle();
      if(exists.error) throw exists.error;
      if(exists.data) return reply({error:"این نام کاربری قبلاً ثبت شده است."},409);
      email="player_"+username+"@players.invalid";
      const made=await admin.auth.admin.createUser({email,password,email_confirm:true,user_metadata:{username,display_name:username}});
      if(made.error) return reply({error:"ساخت حساب انجام نشد؛ نام کاربری را بررسی کن."},400);
      const got=await admin.from("game_profiles").select("id,username,admin_login_username,role,status,coins,telegram_user_id").eq("id",made.data.user.id).single();
      if(got.error) throw got.error;
      profile=got.data;
    } else {
      const found=await admin.from("game_profiles").select("id,username,admin_login_username,role,status,coins,telegram_user_id").or("username.eq."+username+",admin_login_username.eq."+username).maybeSingle();
      if(found.error||!found.data) return reply({error:"نام کاربری یا رمز عبور اشتباه است."},401);
      profile=found.data;
      if(profile.status!=="active") return reply({error:"دسترسی این حساب فعال نیست."},403);
      const auth=await admin.auth.admin.getUserById(profile.id);
      if(auth.error||!auth.data.user?.email) return reply({error:"ورود انجام نشد؛ دوباره تلاش کن."},401);
      email=auth.data.user.email;
    }
    if(profile.status!=="active") return reply({error:"دسترسی این حساب فعال نیست."},403);
    const client=createClient(url,publish,{auth:{autoRefreshToken:false,persistSession:false}});
    const signed=await client.auth.signInWithPassword({email,password});
    if(signed.error||!signed.data.session) return reply({error:"نام کاربری یا رمز عبور اشتباه است."},401);
    return reply({session:signed.data.session,profile});
  } catch(e) {
    return reply({error:"خطای سرور؛ دوباره تلاش کن."},500);
  }
});
