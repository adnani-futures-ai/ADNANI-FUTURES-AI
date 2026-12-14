import { DEFAULT_FILTER_SETTINGS, FILTER_SETTING_META, FILTER_TOGGLE_META, normalizeFilterSettings, parseFilterSetting } from "./filter-settings.mjs";

const MAIN = {
  keyboard: [
    [{ text: "👤 اشتراک من" }, { text: "💎 طرح‌ها" }],
    [{ text: "🆘 راهنما" }]
  ],
  resize_keyboard: true,
  is_persistent: true
};
const ADMIN = {
  keyboard: [
    [{ text: "📡 وضعیت رصد" }, { text: "🔎 اسکن اکنون" }],
    [{ text: "🎯 فهرست پایش" }, { text: "🕘 تاریخچه" }],
    [{ text: "📊 بررسی سیگنال‌ها" }],
    [{ text: "👥 کاربران" }, { text: "🛂 درخواست‌ها" }],
    [{ text: "💎 تعرفه‌ها" }, { text: "📣 ارسال پیام" }],
    [{ text: "📰 ریسک اخبار" }, { text: "🔔 تست اعلان" }],
    [{ text: "⚙️ فیلترهای سیگنال" }],
    [{ text: "🆘 راهنما" }]
  ],
  resize_keyboard: true,
  is_persistent: true
};
const now = () => new Date().toISOString();
function formatPrice(value,currency) {
  const amount=currency==="IRR"?Number(value):Number(value)/100;
  return new Intl.NumberFormat("fa-IR",{maximumFractionDigits:2}).format(amount)+" "+currency;
}
const adminSet = env => new Set(String(env.ADMIN_TELEGRAM_IDS || "").split(",").map(x => x.trim()).filter(Boolean));
const isAdmin = async (env, id) => adminSet(env).has(String(id)) || Boolean(await env.DB.prepare("SELECT 1 FROM bot_admins WHERE telegram_user_id=?").bind(String(id)).first());
async function send(env, chat, text, markup) {
  const r = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/sendMessage", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: chat, text, disable_web_page_preview: true, ...(markup ? { reply_markup: markup } : {}) })
  });
  const j = await r.json();
  if (!r.ok || !j.ok) throw new Error("Telegram send failed");
  return j.result;
}
async function answer(env, id, text) {
  await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/answerCallbackQuery", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ callback_query_id: id, text: text || "" })
  });
}
async function audit(env, admin, action, target, details) {
  await env.DB.prepare("INSERT INTO admin_audit_log (admin_telegram_user_id,action,target_ref,details_json,created_at) VALUES (?,?,?,?,?)")
    .bind(String(admin), action, target == null ? null : String(target), JSON.stringify(details || {}), now()).run();
}
async function state(env, id, name, payload) {
  await env.DB.prepare("INSERT INTO telegram_ui_state (telegram_user_id,state,payload_json,updated_at) VALUES (?,?,?,?) ON CONFLICT(telegram_user_id) DO UPDATE SET state=excluded.state,payload_json=excluded.payload_json,updated_at=excluded.updated_at")
    .bind(String(id), name, JSON.stringify(payload || {}), now()).run();
}
async function getState(env, id) {
  const r = await env.DB.prepare("SELECT state,payload_json FROM telegram_ui_state WHERE telegram_user_id=?").bind(String(id)).first();
  if (!r) return null;
  try { return { name:r.state, data:JSON.parse(r.payload_json || "{}") }; } catch { return null; }
}
async function clearState(env,id) { await env.DB.prepare("DELETE FROM telegram_ui_state WHERE telegram_user_id=?").bind(String(id)).run(); }
async function register(env,m) {
  const id=String(m.from.id), chat=String(m.chat.id), t=now();
  await env.DB.prepare("INSERT INTO bot_users (telegram_user_id,chat_id,username,first_name,status,joined_at,updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(telegram_user_id) DO UPDATE SET chat_id=excluded.chat_id,username=excluded.username,first_name=excluded.first_name,status=CASE WHEN excluded.status='ACTIVE' THEN 'ACTIVE' ELSE bot_users.status END,updated_at=excluded.updated_at")
    .bind(id,chat,m.from.username || null,m.from.first_name || null,adminSet(env).has(id) ? "ACTIVE" : "PENDING",t,t).run();
  if (adminSet(env).has(id)) await env.DB.prepare("INSERT OR IGNORE INTO bot_admins (telegram_user_id,chat_id,claimed_at) VALUES (?,?,?)").bind(id,chat,t).run();
}
async function status(env,chat,keyboard) {
  const r=await env.DB.prepare("SELECT completed_at,scanned_count,eligible_count,universe_count,batch_offset,status FROM scan_runs ORDER BY id DESC LIMIT 1").first();
  const w=await env.DB.prepare("SELECT COUNT(*) AS n FROM latest_watchlist").first();
  const ts=r?Date.parse(r.completed_at):NaN;
  const age=Number.isFinite(ts)?Math.max(0,Math.floor((Date.now()-ts)/60000)):null;
  const fresh=!!r&&(r.status==="COMPLETED"||r.status==="COMPLETED_WITH_GAPS")&&age!==null&&age<=3;
  const next=Number.isFinite(ts)?new Date(Math.ceil((Date.now()+1)/60000)*60000).toISOString():"پس از اولین اسکن";
  const universe=Number(r?.universe_count||100),batch=Number(r?.scanned_count||0);
  const active=await env.DB.prepare("SELECT COUNT(*) AS n FROM signal_events WHERE status IN ('MONITORING','PENDING','STARTED')").first();
  const ops=await env.DB.prepare("SELECT COUNT(*) AS n FROM ops_alert_state WHERE active=1").first();
  const news=await env.DB.prepare("SELECT state,expires_at FROM news_risk_state WHERE id=1").first();
  const newsState=news?.expires_at&&Date.parse(news.expires_at)>Date.now()?news.state:"UNKNOWN";
  const rotatingPerBatch=Math.max(1,batch-Math.min(4,Number(active?.n||0)));
  const minutes=Math.ceil(universe/rotatingPerBatch);
  await send(env,chat,"📡 وضعیت رصد KuCoin Futures\n"+(!r?"⚪ هنوز اسکن ثبت نشده":r.status==="COMPLETED_WITH_GAPS"&&age!==null&&age<=8?"🟠 رصد فعال، اما بعضی نمادها خطای داده داشتند":fresh?"🟢 رصد فعال و داده تازه":"🟠 بسته اخیر دارای خطا یا داده قدیمی")+
    "\nآخرین بسته: "+(r?.completed_at||"نامشخص")+"\nسن داده: "+(age===null?"نامشخص":age+" دقیقه")+
    "\nقراردادهای واجد شرایط KuCoin: "+(r?.eligible_count??0)+"\nیونیورس منتخب در صف: "+universe+
    "\nبررسی‌شده در آخرین بسته: "+batch+"\nموارد WATCH فعلی: "+(w?.n??0)+
    "\nچرخش کامل یونیورس: حدود "+minutes+" دقیقه"+
    "\nبسته بعدی مورد انتظار: "+next+
    "\nهشدارهای عملیاتی فعال: "+Number(ops?.n||0)+
    "\nوضعیت ریسک اخبار: "+newsState+
    "\nهر دقیقه یک بسته بررسی می‌شود؛ حداکثر ۴ سیگنال فعال برای پیگیری اولویت‌دار. یک دور کامل یونیورس معمولاً حدود ۹ تا ۱۳ دقیقه طول می‌کشد. این سامانه استریم لحظه‌ای دائمی نیست.",keyboard);
}
async function plans(env,chat,userId) {
  const r=await env.DB.prepare("SELECT id,title,description,price_minor,currency,duration_days FROM subscription_plans WHERE is_active=1 ORDER BY price_minor,id").all();
  const keyboard=userId?(await isAdmin(env,userId)?ADMIN:userKeyboard(await userFeatures(env,userId))):MAIN;
  if (!(r.results||[]).length) return send(env,chat,"فعلاً طرح فعالی وجود ندارد.",keyboard);
  for (const p of r.results) await send(env,chat,"💎 "+p.title+"\n"+(p.description||"")+"\nتعرفه: "+formatPrice(p.price_minor,p.currency)+"\nمدت: "+p.duration_days+" روز",{
    inline_keyboard:[[{text:"درخواست عضویت در این طرح",callback_data:"plan:"+p.id}]]
  });
}
async function userFeatures(env,id) {
  const r=await env.DB.prepare("SELECT p.features_json FROM user_subscriptions s JOIN subscription_plans p ON p.id=s.plan_id WHERE s.telegram_user_id=? AND s.status='ACTIVE' AND s.expires_at>? ORDER BY s.expires_at DESC LIMIT 1").bind(String(id),now()).first();
  if(!r)return new Set();
  try{return new Set(JSON.parse(r.features_json||"[]"));}catch{return new Set();}
}
function userKeyboard(features) {
  const rows=[
    [{text:"📡 وضعیت رصد"},{text:"🔎 اسکن اکنون"}],
    [{text:"🎯 فهرست پایش"},{text:"🕘 تاریخچه"}],
    [{text:"📊 بررسی سیگنال‌ها"}],
    [{text:"👤 اشتراک من"},{text:"💎 طرح‌ها"}],
    [{text:"🆘 راهنما"}]
  ];
  if(!features.has("manual_scan")) rows[0]=rows[0].filter(x=>x.text!=="🔎 اسکن اکنون");
  if(!features.has("status")) rows[0]=rows[0].filter(x=>x.text!=="📡 وضعیت رصد");
  if(!features.has("watchlist")) rows[1]=rows[1].filter(x=>x.text!=="🎯 فهرست پایش");
  if(!features.has("history")) rows[1]=rows[1].filter(x=>x.text!=="🕘 تاریخچه");
  if(!features.has("signals")) rows[2]=[];
  return {keyboard:rows.filter(x=>x.length),resize_keyboard:true,is_persistent:true};
}
export async function notifySignalSubscribers(env,text) {
  const r=await env.DB.prepare("SELECT DISTINCT u.chat_id FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id JOIN subscription_plans p ON p.id=s.plan_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>? AND p.features_json LIKE '%signals%'").bind(now()).all();
  let delivered=0;
  for(const u of r.results||[]) {
    try { await send(env,u.chat_id,text); delivered++; }
    catch(error) { console.error("Subscriber signal notification failed"); }
    if(delivered>0&&delivered%20===0) await new Promise(resolve=>setTimeout(resolve,1000));
  }
}
export async function notifyWatchSubscribers(env,text) {
  const r=await env.DB.prepare("SELECT DISTINCT u.chat_id FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id JOIN subscription_plans p ON p.id=s.plan_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>? AND p.features_json LIKE '%watch_alerts%'").bind(now()).all();
  let delivered=0,attempted=0;
  for(const u of r.results||[]) {
    attempted++;
    try { await send(env,u.chat_id,text); delivered++; }
    catch(error) { console.error("Subscriber WATCH notification failed"); }
    if(attempted%20===0) await new Promise(resolve=>setTimeout(resolve,1000));
  }
  return {attempted,delivered,failed:attempted-delivered};
}
async function mySubscription(env,id,chat) {
  const keyboard=userKeyboard(await userFeatures(env,id));
  const r=await env.DB.prepare("SELECT p.title,s.starts_at,s.expires_at FROM user_subscriptions s JOIN subscription_plans p ON p.id=s.plan_id WHERE s.telegram_user_id=? AND s.status='ACTIVE' AND s.expires_at>? ORDER BY s.expires_at DESC LIMIT 1").bind(String(id),now()).first();
  if(r) return send(env,chat,"👤 اشتراک فعال\nطرح: "+r.title+"\nشروع: "+r.starts_at+"\nپایان: "+r.expires_at,keyboard);
  const q=await env.DB.prepare("SELECT id FROM membership_requests WHERE telegram_user_id=? AND status='PENDING' ORDER BY id DESC LIMIT 1").bind(String(id)).first();
  return send(env,chat,q ? "درخواست عضویت شما در انتظار بررسی مدیر است. شماره: "+q.id : "اشتراک فعالی ندارید. از بخش طرح‌ها درخواست دهید.",keyboard);
}
async function requests(env,chat) {
  const r=await env.DB.prepare("SELECT r.id,r.telegram_user_id,r.requested_at,p.title,u.username FROM membership_requests r JOIN subscription_plans p ON p.id=r.plan_id JOIN bot_users u ON u.telegram_user_id=r.telegram_user_id WHERE r.status='PENDING' ORDER BY r.requested_at LIMIT 15").all();
  if(!(r.results||[]).length) return send(env,chat,"درخواست معوقی وجود ندارد.",ADMIN);
  for(const x of r.results) await send(env,chat,"درخواست #"+x.id+"\nکاربر: "+x.telegram_user_id+" @"+(x.username||"بدون‌نام")+"\nطرح: "+x.title+"\n"+x.requested_at,{
    inline_keyboard:[[{text:"✅ تأیید",callback_data:"approve:"+x.id},{text:"❌ رد",callback_data:"reject:"+x.id}]]
  });
}
async function adminUsers(env,chat) {
  const rows=await env.DB.prepare("SELECT u.telegram_user_id,u.first_name,u.username,u.status,s.expires_at,p.title AS plan_title FROM bot_users u LEFT JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id AND s.status='ACTIVE' AND s.expires_at>? LEFT JOIN subscription_plans p ON p.id=s.plan_id ORDER BY u.updated_at DESC LIMIT 20").bind(now()).all();
  const users=rows.results||[];
  const counts=await env.DB.prepare("SELECT status,COUNT(*) AS n FROM bot_users GROUP BY status").all();
  const summary=(counts.results||[]).map(x=>x.status+": "+x.n).join(" | ");
  if(!users.length) return send(env,chat,"👥 هنوز کاربری ثبت نشده است.\n"+summary,ADMIN);
  for(const u of users) {
    const label=(u.first_name||u.username||"کاربر")+" | "+u.telegram_user_id;
    await send(env,chat,label+"\nوضعیت: "+u.status+"\nطرح: "+(u.plan_title||"بدون اشتراک فعال")+"\nانقضا: "+(u.expires_at||"—"),{
      inline_keyboard:[[{text:"⚙️ مدیریت این عضو",callback_data:"member:"+u.telegram_user_id}]]
    });
  }
  return send(env,chat,"خلاصه کاربران: "+summary+"\nفقط ۲۰ عضو اخیر نمایش داده شدند.",ADMIN);
}
async function newsRiskPanel(env,chat) {
  const row=await env.DB.prepare("SELECT state,source,checked_at,expires_at,updated_by FROM news_risk_state WHERE id=1").first();
  const cache=await env.DB.prepare("SELECT events_json,status,fetched_at,expires_at FROM news_risk_cache WHERE id=1").first();
  const valid=!!row?.expires_at&&Date.parse(row.expires_at)>Date.now();
  const state=valid?row.state:"UNKNOWN";
  const labels={UNKNOWN:"نامشخص / مسدود",LOW:"کم‌ریسک",HIGH:"ریسک بالا",CRITICAL:"ریسک بحرانی"};
  let upcoming=[];
  try{
    if(cache?.status==="OK"&&Date.parse(cache.expires_at||"")>Date.now()){
      upcoming=JSON.parse(cache.events_json||"[]").filter(e=>Date.parse(e.timestamp)>=Date.now()-30*60_000).sort((a,b)=>Date.parse(a.timestamp)-Date.parse(b.timestamp)).slice(0,3);
    }
  }catch{upcoming=[];}
  const eventText=upcoming.length?"\nرویدادهای مهم بعدی:\n"+upcoming.map(e=>"• "+e.name+" | "+e.timestamp+" | "+(e.country||"")).join("\n"):"";
  const autoHighRisk=valid&&row?.source==="FINANCE_CALENDAR"&&["HIGH","CRITICAL"].includes(state);
  const riskButtons=[];
  if(!autoHighRisk)riskButtons.push([{text:"🟢 کم‌ریسک، ۳۰ دقیقه",callback_data:"newsrisk_set:LOW"}]);
  riskButtons.push([{text:"🟠 ریسک بالا، ۶۰ دقیقه",callback_data:"newsrisk_set:HIGH"}]);
  riskButtons.push([{text:"🔴 بحرانی، ۶۰ دقیقه",callback_data:"newsrisk_set:CRITICAL"}]);
  riskButtons.push([{text:"⚪ نامشخص و توقف سیگنال جدید",callback_data:"newsrisk_set:UNKNOWN"}]);
  return send(env,chat,"📰 کنترل ریسک خبری\nوضعیت فعلی: "+(labels[state]||state)+
    "\nمنبع: "+(row?.source||"ثبت نشده")+
    "\nآخرین بررسی: "+(row?.checked_at||"ثبت نشده")+
    "\nاعتبار تا: "+(valid?row.expires_at:"منقضی / نامشخص")+
    eventText+
    "\n\nمنبع تقویم اقتصادی خودکار در صورت تنظیم Secret مربوطه فعال می‌شود. در نبود منبع معتبر، وضعیت نامشخص می‌ماند و سیگنال جدید صادر نمی‌شود. انتخاب دستی مدیر فقط موقت است: کم‌ریسک ۳۰ دقیقه و وضعیت نامشخص/ریسک بالا/بحرانی ۶۰ دقیقه.",{
      inline_keyboard:riskButtons
    });
}
async function filterSettingsPanel(env,chat) {
  const row=await env.DB.prepare("SELECT config_json,updated_at,updated_by FROM strategy_filter_settings WHERE id=1").first();
  const config=normalizeFilterSettings(row?.config_json||null);
  const toggleLines=Object.entries(FILTER_TOGGLE_META).map(([key,meta]) =>
    "• "+meta.label+": "+(config[key]?"🟢 روشن":"🔴 خاموش")
  );
  const lines=Object.entries(FILTER_SETTING_META).map(([key,meta]) =>
    "• "+meta.label+": "+config[key]+(meta.unit?" "+meta.unit:"")
  );
  const keys=Object.keys(FILTER_SETTING_META);
  const buttons=[];
  for(let i=0;i<keys.length;i+=2){
    buttons.push(keys.slice(i,i+2).map(key=>({
      text:FILTER_SETTING_META[key].label,
      callback_data:"filteredit:"+key
    })));
  }
  for(const [key,meta] of Object.entries(FILTER_TOGGLE_META)){
    buttons.push([{text:(config[key]?"🟢 خاموش‌کردن ":"⚪ روشن‌کردن ")+meta.label,callback_data:"filtertoggle:"+key}]);
  }
  buttons.push([{text:"♻️ بازگردانی تنظیمات پیش‌فرض",callback_data:"filterreset:ask"}]);
  buttons.push([{text:"↩️ بازگشت به منوی مدیریت",callback_data:"filtercancel"}]);
  return send(env,chat,
    "⚙️ تنظیمات پیشرفته فیلترهای سیگنال\n\n"+
    "وضعیت فیلترهای قابل‌خاموش/روشن:\n"+toggleLines.join("\n")+
    "\n\nپارامترهای عددی:\n"+lines.join("\n")+
    "\n\nآخرین تغییر: "+(row?.updated_at||"مقدار پیش‌فرض")+
    "\n\nبرای روشن/خاموش‌کردن، دکمه همان فیلتر را بزن. برای تغییر عدد، دکمه پارامتر را بزن و مقدار جدید را بفرست. تغییرات فقط روی اسکن‌های بعدی اثر دارند؛ سطوح سیگنال‌های قبلی دست‌نخورده می‌مانند.\n"+
    "حدود ایمنی نقدشوندگی، اسپرد و حداقل R:R عمداً اجازه ضعیف‌کردن کنترل‌های پایه را نمی‌دهند.",
    {inline_keyboard:buttons}
  );
}
async function planAdmin(env,chat) {
  const r=await env.DB.prepare("SELECT id,title,price_minor,currency,duration_days,is_active FROM subscription_plans ORDER BY id").all();
  for(const p of r.results||[]) await send(env,chat,"💎 "+p.title+"\nتعرفه: "+formatPrice(p.price_minor,p.currency)+"\nمدت: "+p.duration_days+" روز\n"+(p.is_active?"فعال":"غیرفعال"),{
    inline_keyboard:[[{text:"✏️ تغییر تعرفه و مدت",callback_data:"edit:"+p.id},{text:p.is_active?"⏸ توقف":"▶️ فعال‌سازی",callback_data:"toggle:"+p.id}]]
  });
}
async function decide(env,reqId,admin,chat,approve) {
  const r=await env.DB.prepare("SELECT id,telegram_user_id,plan_id,status FROM membership_requests WHERE id=?").bind(Number(reqId)).first();
  if(!r || r.status!=="PENDING") return send(env,chat,"درخواست قبلاً بررسی شده یا وجود ندارد.");
  const t=now();
  if(!approve){
    const rejected=await env.DB.prepare("UPDATE membership_requests SET status='REJECTED',decided_at=?,decided_by=? WHERE id=? AND status='PENDING'").bind(t,String(admin),Number(reqId)).run();
    if(Number(rejected.meta?.changes||0)!==1) return send(env,chat,"درخواست قبلاً بررسی شده یا وجود ندارد.");
    await audit(env,admin,"MEMBERSHIP_REJECTED",reqId,{user_id:r.telegram_user_id});
    const u=await env.DB.prepare("SELECT chat_id FROM bot_users WHERE telegram_user_id=?").bind(r.telegram_user_id).first();
    if(u?.chat_id) await send(env,u.chat_id,"درخواست عضویت شما تأیید نشد.",MAIN);
    return send(env,chat,"درخواست #"+reqId+" رد شد.",ADMIN);
  }
  const p=await env.DB.prepare("SELECT id,title,price_minor,currency,duration_days FROM subscription_plans WHERE id=? AND is_active=1").bind(r.plan_id).first();
  if(!p) return send(env,chat,"طرح غیرفعال است؛ ابتدا آن را بررسی کنید.");
  const exp=new Date(Date.now()+Number(p.duration_days)*86400000).toISOString();
  const decisionToken=crypto.randomUUID();
  const results=await env.DB.batch([
    env.DB.prepare("UPDATE membership_requests SET status='APPROVED',decided_at=?,decided_by=?,decision_token=? WHERE id=? AND status='PENDING'").bind(t,String(admin),decisionToken,Number(reqId)),
    env.DB.prepare("UPDATE bot_users SET status='ACTIVE',updated_at=? WHERE telegram_user_id=? AND EXISTS (SELECT 1 FROM membership_requests WHERE id=? AND status='APPROVED' AND decision_token=?)").bind(t,r.telegram_user_id,Number(reqId),decisionToken),
    env.DB.prepare("UPDATE user_subscriptions SET status='CANCELLED' WHERE telegram_user_id=? AND status='ACTIVE' AND EXISTS (SELECT 1 FROM membership_requests WHERE id=? AND status='APPROVED' AND decision_token=?)").bind(r.telegram_user_id,Number(reqId),decisionToken),
    env.DB.prepare("INSERT INTO user_subscriptions (telegram_user_id,plan_id,status,starts_at,expires_at,price_minor_at_purchase,currency_at_purchase,approved_by,created_at) SELECT ?,?,'ACTIVE',?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM membership_requests WHERE id=? AND status='APPROVED' AND decision_token=?)").bind(r.telegram_user_id,p.id,t,exp,p.price_minor,p.currency,String(admin),t,Number(reqId),decisionToken)
  ]);
  if(Number(results?.[0]?.meta?.changes||0)!==1) return send(env,chat,"درخواست قبلاً بررسی شده یا وجود ندارد.");
  await audit(env,admin,"MEMBERSHIP_APPROVED",reqId,{user_id:r.telegram_user_id,plan_id:p.id});
  const u=await env.DB.prepare("SELECT chat_id FROM bot_users WHERE telegram_user_id=?").bind(r.telegram_user_id).first();
  if(u?.chat_id) await send(env,u.chat_id,"🎉 عضویت شما فعال شد\nطرح: "+p.title+"\nاعتبار تا: "+exp,userKeyboard(await userFeatures(env,r.telegram_user_id)));
  return send(env,chat,"درخواست #"+reqId+" تأیید شد.",ADMIN);
}
async function signalDashboard(env,chat,keyboard,isAdminUser=false) {
  const rows=await env.DB.prepare("SELECT status,COUNT(*) AS n FROM signal_events GROUP BY status").all();
  const byStatus=Object.fromEntries((rows.results||[]).map(x=>[x.status,Number(x.n)]));
  const outcomes=await env.DB.prepare("SELECT outcome,COUNT(*) AS n FROM signal_events WHERE status='FINISHED' AND outcome IS NOT NULL GROUP BY outcome").all();
  const byOutcome=Object.fromEntries((outcomes.results||[]).map(x=>[x.outcome,Number(x.n)]));
  const perf=await env.DB.prepare("SELECT COALESCE(SUM(CASE WHEN realized_r>0 THEN realized_r ELSE 0 END),0) AS gross_profit,COALESCE(SUM(CASE WHEN realized_r<0 THEN -realized_r ELSE 0 END),0) AS gross_loss,COALESCE(SUM(realized_r),0) AS net_r,COUNT(*) AS closed_count,AVG(realized_r) AS expectancy_r FROM signal_events WHERE status='FINISHED' AND realized_r IS NOT NULL").first();
  const total=await env.DB.prepare("SELECT COUNT(*) AS n FROM signal_events WHERE status<>'MONITORING'").first();
  const quality=await env.DB.prepare("SELECT AVG(quality_score) AS avg_score,COUNT(quality_score) AS scored_count FROM signal_events WHERE quality_score IS NOT NULL").first();
  const latestStrategyQuality=await env.DB.prepare("SELECT quality_json FROM signal_events WHERE strategy_version='quant-structure-breakout-2R-v3' ORDER BY created_at DESC,id DESC LIMIT 1").first();
  let strategyHealth="WARMUP";
  try{strategyHealth=JSON.parse(latestStrategyQuality?.quality_json||"{}").strategyHealth||"WARMUP";}catch{strategyHealth="UNKNOWN";}
  const closedRows=await env.DB.prepare("SELECT realized_r FROM signal_events WHERE status='FINISHED' AND realized_r IS NOT NULL ORDER BY finished_at,id").all();
  let curve=0,peak=0,maxDrawdownR=0;
  for(const row of closedRows.results||[]){curve+=Number(row.realized_r||0);peak=Math.max(peak,curve);maxDrawdownR=Math.max(maxDrawdownR,peak-curve);}
  const regimeRows=await env.DB.prepare("SELECT market_regime,COUNT(*) AS n FROM signal_events WHERE status<>'MONITORING' GROUP BY market_regime ORDER BY n DESC").all();
  const latestRun=await env.DB.prepare("SELECT id FROM scan_runs ORDER BY id DESC LIMIT 1").first();
  const latestQualityRows=latestRun
    ? await env.DB.prepare("SELECT quality_json FROM scan_items WHERE run_id=?").bind(latestRun.id).all()
    : {results:[]};
  const rejectionCounts=new Map();
  let rejectedCandidates=0,eligibleCandidates=0;
  for(const row of latestQualityRows.results||[]){
    try{
      const q=JSON.parse(row.quality_json||"{}");
      if(q.eligible) eligibleCandidates++;
      else {
        rejectedCandidates++;
        for(const reason of q.reasons||[]) rejectionCounts.set(reason,(rejectionCounts.get(reason)||0)+1);
      }
    }catch{rejectedCandidates++;}
  }
  const topRejections=[...rejectionCounts.entries()].sort((a,b)=>b[1]-a[1]).slice(0,3);
  const pf=Number(perf?.gross_loss||0)>0
    ? (Number(perf.gross_profit||0)/Number(perf.gross_loss)).toFixed(2)
    : Number(perf?.gross_profit||0)>0 ? "بدون زیان ثبت‌شده" : "داده کافی نیست";
  const fmt=n=>new Intl.NumberFormat("fa-IR").format(Number(n||0));
  const textBody=
    "📊 بررسی سیگنال‌های ADNANI FUTURES\n\n"+
    "🔭 در حال رصد: "+fmt(byStatus.MONITORING)+"\n"+
    "🟡 منتظر شروع: "+fmt(byStatus.PENDING)+"\n"+
    "🟢 شروع‌شده: "+fmt(byStatus.STARTED)+"\n"+
    "🏁 پایان‌یافته: "+fmt(byStatus.FINISHED)+"\n"+
    "✅ موفق: "+fmt(byOutcome.SUCCESS)+"\n"+
    "❌ ناموفق: "+fmt(byOutcome.FAILED)+"\n"+"⚠️ بی‌اعتبار/خنثی: "+fmt(byOutcome.NEUTRAL)+"\n"+
    "📨 کل سیگنال‌های صادرشده: "+fmt(total?.n)+"\n\n"+
    "📈 نسبت سود به ضرر (Profit Factor): "+pf+"\n"+
    "نرخ برد (فقط برد/باخت قطعی): "+(Number(byOutcome.SUCCESS||0)+Number(byOutcome.FAILED||0)>0?(100*Number(byOutcome.SUCCESS||0)/(Number(byOutcome.SUCCESS||0)+Number(byOutcome.FAILED||0))).toFixed(1)+"%":"داده کافی نیست")+"\n"+
    "امید ریاضی: "+(perf?.expectancy_r==null?"—":Number(perf.expectancy_r).toFixed(3)+"R")+
    " | افت سرمایه بیشینه: "+maxDrawdownR.toFixed(2)+"R\n"+
    "خالص عملکرد: "+Number(perf?.net_r||0).toFixed(2)+"R"+
    " | سیگنال‌های بسته‌شده: "+fmt(perf?.closed_count)+"\n"+
    "امتیاز کیفیت میانگین: "+(quality?.avg_score==null?"—":Number(quality.avg_score).toFixed(1)+"/100")+" | دارای امتیاز: "+fmt(quality?.scored_count)+"\n"+
    "سلامت تطبیقی استراتژی: "+strategyHealth+"\n"+
    "آخرین بسته: کاندیدای تأییدشده "+fmt(eligibleCandidates)+" | ردشده "+fmt(rejectedCandidates)+"\n"+
    "دلایل پرتکرار رد: "+(topRejections.map(([reason,n])=>reason+" ("+fmt(n)+")").join("، ")||"موردی ثبت نشده")+
    "\nتفکیک رژیم بازار: "+(regimeRows.results||[]).map(x=>(x.market_regime||"UNKNOWN")+": "+fmt(x.n)).join(" | ")+"\n\n"+
    "محاسبه فقط بر اساس سیگنال‌های پایان‌یافته و نتیجه ثبت‌شده است؛ WATCH به‌تنهایی سیگنال معاملاتی محسوب نمی‌شود. عملکرد R فعلاً پیش از کارمزد، فاندینگ و لغزش قیمت است. افت سرمایه بر مبنای منحنی تجمعی R محاسبه شده است.";
  return send(env,chat,textBody,{
    inline_keyboard:[
      [{text:"🔭 در حال رصد",callback_data:"sig:MONITORING"},{text:"🟡 منتظر شروع",callback_data:"sig:PENDING"}],
      [{text:"🟢 شروع‌شده",callback_data:"sig:STARTED"},{text:"🏁 پایان‌یافته",callback_data:"sig:FINISHED"}],
      [{text:"📨 همه سیگنال‌های صادرشده",callback_data:"sig:ALL"}],
      [{text:"📈 عملکرد نمادها",callback_data:"sigperf:symbol"},{text:"🧠 عملکرد استراتژی‌ها",callback_data:"sigperf:strategy"}],
      [{text:"✅ موفق‌ها",callback_data:"sig:SUCCESS"},{text:"❌ ناموفق‌ها",callback_data:"sig:FAILED"}],
      [{text:"↩️ بازگشت",callback_data:"sig:BACK"}]
    ]
  });
}
async function signalPerformance(env,chat,groupBy) {
  const column=groupBy==="strategy"?"strategy_version":"symbol";
  const title=groupBy==="strategy"?"عملکرد استراتژی‌ها":"عملکرد نمادها";
  const rows=await env.DB.prepare("SELECT "+column+" AS label,COUNT(*) AS trades,SUM(CASE WHEN realized_r>0 THEN 1 ELSE 0 END) AS wins,SUM(CASE WHEN realized_r<0 THEN 1 ELSE 0 END) AS losses,SUM(realized_r) AS net_r,AVG(realized_r) AS expectancy_r,SUM(CASE WHEN realized_r>0 THEN realized_r ELSE 0 END) AS gross_profit,SUM(CASE WHEN realized_r<0 THEN -realized_r ELSE 0 END) AS gross_loss FROM signal_events WHERE status='FINISHED' AND realized_r IS NOT NULL GROUP BY "+column+" ORDER BY trades DESC LIMIT 10").all();
  const lines=(rows.results||[]).map(x=>{
    const trades=Number(x.trades||0),wins=Number(x.wins||0),losses=Number(x.losses||0);
    const enough=trades>=30;
    const pf=Number(x.gross_loss||0)>0?(Number(x.gross_profit||0)/Number(x.gross_loss)).toFixed(2):Number(x.gross_profit||0)>0?"∞":"—";
    return "• "+x.label+" | معاملات قطعی: "+trades+
      "\n  برد/باخت: "+wins+"/"+losses+
      " | نرخ برد: "+(enough&&wins+losses>0?(100*wins/(wins+losses)).toFixed(1)+"%":"نمونه ناکافی")+
      "\n  خالص: "+Number(x.net_r||0).toFixed(2)+"R"+
      " | امید ریاضی: "+(x.expectancy_r==null?"—":Number(x.expectancy_r).toFixed(3)+"R")+
      " | PF: "+(enough?pf:"نمونه ناکافی");
  });
  return send(env,chat,"📊 "+title+"\n\n"+(lines.join("\n\n")||"هنوز نتیجه بسته‌شده‌ای برای مقایسه ثبت نشده است.")+
    "\n\nحداقل ۳۰ نتیجه قطعی برای نمایش نرخ برد و Profit Factor به‌عنوان نمونه قابل بررسی در نظر گرفته شده است. این آمار پیش از کارمزد، فاندینگ و لغزش قیمت است.",{
      inline_keyboard:[[{text:"↩️ بازگشت به آمار سیگنال",callback_data:"sig:BACK"}]]
    });
}
async function signalList(env,chat,filter,page=0) {
  const labels={MONITORING:"در حال رصد",PENDING:"منتظر شروع",STARTED:"شروع‌شده",FINISHED:"پایان‌یافته",SUCCESS:"موفق",FAILED:"ناموفق",ALL:"همه سیگنال‌های صادرشده"};
  const where=filter==="ALL"?" WHERE status<>'MONITORING'":
    ["MONITORING","PENDING","STARTED","FINISHED"].includes(filter)?" WHERE status=?":
    ["SUCCESS","FAILED"].includes(filter)?" WHERE status='FINISHED' AND outcome=?":" WHERE 1=0";
  let sql="SELECT id,symbol,direction,status,outcome,entry_price,stop_loss,take_profit_1,leverage,quality_score,market_regime,independent_vote,correlation_risk,max_correlation,correlated_symbol,exit_price,realized_r,reason,created_at,updated_at FROM signal_events"+where;
  const binds=[];
  if(["MONITORING","PENDING","STARTED","FINISHED"].includes(filter)) binds.push(filter);
  else if(filter==="SUCCESS"||filter==="FAILED") binds.push(filter);
  const count=await env.DB.prepare("SELECT COUNT(*) AS n FROM signal_events"+where).bind(...binds).first();
  const total=Number(count?.n||0),pageSize=8,maxPage=Math.max(0,Math.ceil(total/pageSize)-1);
  const current=Math.min(Math.max(0,Number(page)||0),maxPage);
  sql+=" ORDER BY created_at DESC LIMIT ? OFFSET ?";
  const r=await env.DB.prepare(sql).bind(...binds,pageSize,current*pageSize).all();
  const items=r.results||[];
  const reasonLabels={
    invalidated_before_entry:"شرایط ورود پیش از فعال‌شدن از بین رفت",
    market_reversal_after_entry:"بازگشت تأییدشده ساختار بازار پس از ورود",
    market_structure_invalidated_after_entry:"ساختار بازار پس از ورود بی‌اعتبار شد",
    stop_loss_hit:"حد ضرر فعال شد",
    take_profit_1_hit:"حد سود فعال شد",
    stop_and_target_same_candle_stop_assumed:"حد سود و ضرر در یک کندل لمس شدند؛ حد ضرر مبنا قرار گرفت",
    entry_stop_and_target_same_candle_stop_assumed:"ورود، حد سود و حد ضرر در یک کندل؛ حد ضرر مبنا قرار گرفت",
    entry_and_stop_same_candle:"ورود و حد ضرر در یک کندل لمس شدند",
    entry_and_target_same_candle:"ورود و حد سود در یک کندل لمس شدند",
    entry_trigger_crossed_before_signal_issue:"قیمت پیش از صدور سیگنال از نقطه ورود عبور کرده بود",
    confluence_lost_before_issue:"هم‌جهتی تایم‌فریم‌ها پیش از صدور از بین رفت"
  };
  const lines=items.map(x=>{
    const direction=x.direction==="LONG"?"🟢 ▲ LONG":"🔴 ▼ SHORT";
    return "#"+x.id+" | "+x.symbol+
      "\n"+direction+" | "+(labels[x.status]||x.status)+
      (x.outcome?" | "+(x.outcome==="SUCCESS"?"موفق":x.outcome==="FAILED"?"ناموفق":"بی‌اعتبار/خنثی"):"")+
      "\nEnter: "+(x.entry_price??"—")+
      "\nStop: "+(x.stop_loss??"—")+
      "\nTake profit: "+(x.take_profit_1??"—")+
      "\nLeverage: "+(x.leverage??3)+"x"+
      "\nQuality: "+(x.quality_score==null?"—":x.quality_score+"/100")+
      " | Regime: "+(x.market_regime||"UNKNOWN")+
      " | موتور دوم: "+(x.independent_vote||"NEUTRAL")+
      "\nریسک همبستگی: "+(x.correlation_risk||"UNKNOWN")+
      (x.max_correlation!=null?" | ضریب: "+Number(x.max_correlation).toFixed(2):"")+
      (x.correlated_symbol?" | نماد مرتبط: "+x.correlated_symbol:"")+
      (x.exit_price!=null?"\nقیمت خروج/ابطال: "+x.exit_price:"")+
      (x.realized_r!=null?" | نتیجه: "+Number(x.realized_r).toFixed(2)+"R":"")+
      (x.status==="FINISHED"?"\nعلت پایان: "+(reasonLabels[x.reason]||x.reason||"ثبت نشده"):"")+
      "\nثبت: "+x.created_at+"\nآخرین بررسی قیمت: "+x.updated_at;
  });
  const nav=[];
  if(current>0)nav.push({text:"⬅️ قبلی",callback_data:"sigpage:"+filter+":"+(current-1)});
  if(current<maxPage)nav.push({text:"بعدی ➡️",callback_data:"sigpage:"+filter+":"+(current+1)});
  const keyboard=nav.length?[nav,[{text:"↩️ بازگشت به آمار",callback_data:"sig:BACK"}]]:[[{text:"↩️ بازگشت به آمار",callback_data:"sig:BACK"}]];
  return send(env,chat,"📋 "+(labels[filter]||filter)+"\nصفحه "+(current+1)+" از "+Math.max(1,maxPage+1)+" | کل: "+total+"\n\n"+(lines.join("\n\n")||"موردی ثبت نشده است."),{inline_keyboard:keyboard});
}
async function callback(env,q) {
  const id=String(q.from.id),chat=String(q.message?.chat?.id||""); await answer(env,q.id);
  const data=String(q.data||"");
  if(data.startsWith("plan:")){
    const pid=Number(data.split(":")[1]);
    const p=await env.DB.prepare("SELECT id,title FROM subscription_plans WHERE id=? AND is_active=1").bind(pid).first();
    if(!p) return send(env,chat,"این طرح فعال نیست.");
    const old=await env.DB.prepare("SELECT id FROM membership_requests WHERE telegram_user_id=? AND status='PENDING' LIMIT 1").bind(id).first();
    if(old) return send(env,chat,"درخواست قبلی شما هنوز در انتظار بررسی است.");
    await env.DB.prepare("INSERT INTO membership_requests (telegram_user_id,plan_id,status,requested_at) VALUES (?,?,'PENDING',?)").bind(id,pid,now()).run();
    await send(env,chat,"درخواست طرح «"+p.title+"» ثبت شد. پس از بررسی مدیر نتیجه اعلام می‌شود.",MAIN);
    try { await sendAdmin(env,"درخواست عضویت جدید\nکاربر: "+id+"\nطرح: "+p.title); } catch {}
    return;
  }
  const a=data.split(":"),action=a[0],value=a[1];
  if(action==="sig"||action==="sigpage"){
    const admin=await isAdmin(env,id);
    const features=admin?new Set(["signals"]):await userFeatures(env,id);
    if(!features.has("signals")) return send(env,chat,"این بخش در طرح فعلی شما فعال نیست.");
    if(action==="sig"&&value==="BACK") return send(env,chat,"منوی اصلی ADNANI FUTURES",admin?ADMIN:userKeyboard(features));
    if(action==="sig"&&["MONITORING","PENDING","STARTED","FINISHED","SUCCESS","FAILED","ALL"].includes(value)) return signalList(env,chat,value);
    if(action==="sigpage"&&["MONITORING","PENDING","STARTED","FINISHED","SUCCESS","FAILED","ALL"].includes(a[1])) return signalList(env,chat,a[1],Number(a[2]||0));
  }
  if(action==="sigperf"){
    const admin=await isAdmin(env,id);
    const features=admin?new Set(["signals"]):await userFeatures(env,id);
    if(!features.has("signals"))return send(env,chat,"این بخش در طرح فعلی شما فعال نیست.");
    if(value==="symbol"||value==="strategy")return signalPerformance(env,chat,value);
  }
  if(!(await isAdmin(env,id))) return send(env,chat,"این عملیات فقط در دسترس مدیر است.");
  if(action==="sig"){
    if(value==="BACK") return send(env,chat,"منوی مدیریت ADNANI FUTURES",ADMIN);
    if(["MONITORING","PENDING","STARTED","FINISHED","SUCCESS","FAILED","ALL"].includes(value)) return signalList(env,chat,value);
  }
  if(action==="notifytest"){await send(env,chat,"🔔 پیام آزمایشی ADNANI FUTURES\nارسال واقعی پیام به این گفت‌وگو موفق شد.\nزمان: "+now());await audit(env,id,"TELEGRAM_TEST_MESSAGE_SENT",null,{chat_id:chat});return;}
  if(action==="filtercancel"){await clearState(env,id);return filterSettingsPanel(env,chat);}
  if(action==="filtertoggle"){
    const meta=FILTER_TOGGLE_META[value];
    if(!meta)return send(env,chat,"فیلتر قابل‌تغییر نیست.",ADMIN);
    const row=await env.DB.prepare("SELECT config_json FROM strategy_filter_settings WHERE id=1").first();
    const current=normalizeFilterSettings(row?.config_json||null);
    const next={...current,[value]:!current[value]};
    const t=now();
    await env.DB.prepare("INSERT INTO strategy_filter_settings (id,config_json,updated_by,updated_at) VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET config_json=excluded.config_json,updated_by=excluded.updated_by,updated_at=excluded.updated_at")
      .bind(JSON.stringify(next),id,t).run();
    await audit(env,id,"SIGNAL_FILTER_TOGGLED",value,{key:value,enabled:next[value],settings:next});
    await clearState(env,id);
    await send(env,chat,"✅ فیلتر «"+meta.label+"» "+(next[value]?"روشن شد":"خاموش شد")+". از اسکن بعدی اعمال می‌شود؛ سیگنال‌های قبلی تغییر نمی‌کنند.");
    return filterSettingsPanel(env,chat);
  }
  if(action==="filteredit"){
    const meta=FILTER_SETTING_META[value];
    if(!meta)return send(env,chat,"پارامتر تنظیمات معتبر نیست.",ADMIN);
    await state(env,id,"EDIT_FILTER_SETTING",{key:value});
    return send(env,chat,
      "✏️ تغییر "+meta.label+
      "\nمقدار فعلی را در پنل تنظیمات می‌بینی. عدد جدید را ارسال کن.\n"+
      "محدوده مجاز: "+meta.min+" تا "+meta.max+(meta.unit?" "+meta.unit:"")+
      "\nبرای لغو، دکمه زیر را بزن.",
      {inline_keyboard:[[{text:"لغو",callback_data:"filtercancel"}]]}
    );
  }
  if(action==="filterreset"&&value==="ask"){
    return send(env,chat,"آیا تنظیمات فیلترها به مقادیر پیش‌فرض برگردند؟",{
      inline_keyboard:[[{text:"تأیید بازگردانی",callback_data:"filterreset:confirm"},{text:"انصراف",callback_data:"filtercancel"}]]
    });
  }
  if(action==="filterreset"&&value==="confirm"){
    const defaults={...DEFAULT_FILTER_SETTINGS};
    const t=now();
    await env.DB.prepare("INSERT INTO strategy_filter_settings (id,config_json,updated_by,updated_at) VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET config_json=excluded.config_json,updated_by=excluded.updated_by,updated_at=excluded.updated_at")
      .bind(JSON.stringify(defaults),id,t).run();
    await audit(env,id,"SIGNAL_FILTER_SETTINGS_RESET",null,{settings:defaults});
    await clearState(env,id);
    return filterSettingsPanel(env,chat);
  }
  if(action==="newsrisk") return newsRiskPanel(env,chat);
  if(action==="newsrisk_set"){
    const stateName=String(value||"").toUpperCase();
    if(!["UNKNOWN","LOW","HIGH","CRITICAL"].includes(stateName)) return send(env,chat,"وضعیت خبری نامعتبر است.",ADMIN);
    const currentNews=await env.DB.prepare("SELECT state,source,expires_at FROM news_risk_state WHERE id=1").first();
    const currentValid=!!currentNews?.expires_at&&Date.parse(currentNews.expires_at)>Date.now();
    if(stateName==="LOW"&&currentValid&&currentNews.source==="FINANCE_CALENDAR"&&["HIGH","CRITICAL"].includes(currentNews.state)){
      return send(env,chat,"⛔ تقویم اقتصادی خودکار یک رویداد پرریسک را در پنجره فعلی شناسایی کرده است. کاهش دستی وضعیت به کم‌ریسک در این حالت مجاز نیست.",ADMIN);
    }
    const t=now();
    const duration=stateName==="LOW"?30:60;
    const expires=new Date(Date.now()+duration*60_000).toISOString();
    await env.DB.prepare("INSERT INTO news_risk_state (id,state,source,checked_at,expires_at,updated_by,updated_at) VALUES (1,?,'ADMIN_MANUAL',?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,source=excluded.source,checked_at=excluded.checked_at,expires_at=excluded.expires_at,updated_by=excluded.updated_by,updated_at=excluded.updated_at")
      .bind(stateName,t,expires,id,t).run();
    await audit(env,id,"NEWS_RISK_STATE_CHANGED",null,{state:stateName,duration_minutes:duration});
    return newsRiskPanel(env,chat);
  }
  if(action==="sigreset"){
    await audit(env,id,"SIGNALS_RESET_BLOCKED",null,{attempted_action:value||"unknown"});
    return send(env,chat,"⛔ پاک‌کردن گروهی سیگنال‌ها از تلگرام غیرفعال شده است. تاریخچه سیگنال‌ها برای حفظ سوابق و ممیزی قابل حذف نیست.",ADMIN);
  }
  if(action==="toggle"){
    await env.DB.prepare("UPDATE subscription_plans SET is_active=1-is_active,updated_at=? WHERE id=?").bind(now(),Number(value)).run();
    await audit(env,id,"PLAN_TOGGLED",value,{});
    return planAdmin(env,chat);
  }
  if(action==="member"){
    const u=await env.DB.prepare("SELECT telegram_user_id,first_name,username,status FROM bot_users WHERE telegram_user_id=?").bind(String(value)).first();
    if(!u)return send(env,chat,"عضو پیدا نشد.",ADMIN);
    const sub=await env.DB.prepare("SELECT p.title,s.expires_at FROM user_subscriptions s JOIN subscription_plans p ON p.id=s.plan_id WHERE s.telegram_user_id=? AND s.status='ACTIVE' AND s.expires_at>? ORDER BY s.expires_at DESC LIMIT 1").bind(String(value),now()).first();
    const ps=await env.DB.prepare("SELECT id,title,price_minor,currency,duration_days FROM subscription_plans WHERE is_active=1 ORDER BY id").all();
    const buttons=(ps.results||[]).map(p=>[{text:"تغییر به "+p.title,callback_data:"memberplan:"+u.telegram_user_id+":"+p.id}]);
    return send(env,chat,"مدیریت عضو: "+(u.first_name||u.username||u.telegram_user_id)+"\nشناسه: "+u.telegram_user_id+"\nوضعیت: "+u.status+"\nاشتراک فعلی: "+(sub?.title||"ندارد")+"\nانقضا: "+(sub?.expires_at||"—")+"\n\nطرح جدید را انتخاب کنید:",{inline_keyboard:buttons});
  }
  if(action==="memberplan"){
    const target=String(a[1]||""),planId=Number(a[2]);
    const user=await env.DB.prepare("SELECT telegram_user_id FROM bot_users WHERE telegram_user_id=?").bind(target).first();
    const plan=await env.DB.prepare("SELECT id,title,price_minor,currency,duration_days FROM subscription_plans WHERE id=? AND is_active=1").bind(planId).first();
    if(!user||!plan)return send(env,chat,"عضو یا طرح فعال پیدا نشد.",ADMIN);
    await state(env,id,"CONFIRM_MEMBER_PLAN",{userId:target,planId});
    return send(env,chat,"تأیید تغییر اشتراک عضو "+target+" به طرح «"+plan.title+"» با مدت "+plan.duration_days+" روز و تعرفه "+formatPrice(plan.price_minor,plan.currency)+"؟",{
      inline_keyboard:[[{text:"✅ تأیید تغییر",callback_data:"memberassign_confirm"},{text:"لغو",callback_data:"memberassign_cancel"}]]
    });
  }
  if(action==="memberassign_cancel"){
    await clearState(env,id);
    return send(env,chat,"تغییر اشتراک لغو شد.",ADMIN);
  }
  if(action==="memberassign_confirm"){
    const st=await getState(env,id);
    if(!st||st.name!=="CONFIRM_MEMBER_PLAN")return send(env,chat,"درخواست تغییر اشتراک منقضی شده است.",ADMIN);
    const target=st.data.userId,plan=await env.DB.prepare("SELECT id,title,price_minor,currency,duration_days FROM subscription_plans WHERE id=? AND is_active=1").bind(Number(st.data.planId)).first();
    const user=await env.DB.prepare("SELECT chat_id FROM bot_users WHERE telegram_user_id=?").bind(String(target)).first();
    if(!plan||!user)return send(env,chat,"عضو یا طرح دیگر در دسترس نیست؛ عملیات انجام نشد.",ADMIN);
    const t=now(),expires=new Date(Date.now()+Number(plan.duration_days)*86400000).toISOString();
    await env.DB.batch([
      env.DB.prepare("UPDATE user_subscriptions SET status='CANCELLED' WHERE telegram_user_id=? AND status='ACTIVE'").bind(String(target)),
      env.DB.prepare("UPDATE bot_users SET status='ACTIVE',updated_at=? WHERE telegram_user_id=?").bind(t,String(target)),
      env.DB.prepare("INSERT INTO user_subscriptions (telegram_user_id,plan_id,status,starts_at,expires_at,price_minor_at_purchase,currency_at_purchase,approved_by,created_at) VALUES (?,?,'ACTIVE',?,?,?,?,?,?)").bind(String(target),plan.id,t,expires,plan.price_minor,plan.currency,String(id),t)
    ]);
    await audit(env,id,"MEMBER_PLAN_ASSIGNED",target,{plan_id:plan.id,price_minor:plan.price_minor,currency:plan.currency,duration_days:plan.duration_days});
    await clearState(env,id);
    try{await send(env,user.chat_id,"✅ اشتراک شما توسط مدیر فعال/به‌روزرسانی شد.\nطرح: "+plan.title+"\nمدت: "+plan.duration_days+" روز\nپایان: "+expires,userKeyboard(await userFeatures(env,target)));}catch{}
    return send(env,chat,"اشتراک عضو "+target+" به طرح «"+plan.title+"» تغییر کرد و ثبت شد.",ADMIN);
  }
  if(action==="edit"){
    await state(env,id,"EDIT_PLAN",{id:Number(value)});
    return send(env,chat,"تعرفه جدید را در یک خط بفرست:\nقیمت‌به‌واحد‌خرد,تعداد‌روز,واحد‌پول\nنمونه: 150000,30,IRR\nبرای IRR مبلغ را به ریال و برای USD مبلغ را به سنت وارد کنید.");
  }
  if(action==="bc_user"){
    const users=await env.DB.prepare("SELECT DISTINCT u.telegram_user_id,u.first_name,u.username FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>? ORDER BY u.updated_at DESC LIMIT 20").bind(now()).all();
    const buttons=(users.results||[]).map(u=>[{text:(u.first_name||u.username||"عضو")+" | "+u.telegram_user_id,callback_data:"bc_one:"+u.telegram_user_id}]);
    if(!buttons.length)return send(env,chat,"کاربر فعالی برای ارسال پیام وجود ندارد.");
    return send(env,chat,"مخاطب پیام را انتخاب کنید:",{inline_keyboard:buttons});
  }
  if(action==="bc_one"){
    const user=await env.DB.prepare("SELECT telegram_user_id FROM bot_users WHERE telegram_user_id=? AND status='ACTIVE'").bind(String(value)).first();
    if(!user)return send(env,chat,"کاربر فعال پیدا نشد.");
    await state(env,id,"BROADCAST_TEXT",{audience:"USER",userId:String(value)});
    return send(env,chat,"متن پیام اختصاصی این کاربر را ارسال کنید. ابتدا پیش‌نمایش و تأیید نهایی نمایش داده می‌شود.");
  }
  if(action==="bc_all"||action==="bc_plan"){
    await state(env,id,"BROADCAST_TEXT",{audience:action==="bc_all"?"ALL_ACTIVE":"PLAN",planId:action==="bc_plan"?Number(value):null});
    return send(env,chat,"متن پیام را ارسال کنید. ابتدا پیش‌نمایش و سپس تأیید نهایی نمایش داده می‌شود.");
  }
  if(action==="bc_confirm"){
    const s=await getState(env,id); if(!s||s.name!=="BROADCAST_PREVIEW") return send(env,chat,"پیش‌نویس منقضی شده است.");
    const p=s.data;
    let q="SELECT DISTINCT u.telegram_user_id,u.chat_id FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>?";
    const binds=[now()];
    if(p.audience==="PLAN"){q+=" AND s.plan_id=?";binds.push(p.planId);}
    if(p.audience==="USER"){q+=" AND u.telegram_user_id=?";binds.push(p.userId);}
    const targets=await env.DB.prepare(q).bind(...binds).all();
    const list=targets.results||[];
    const ins=await env.DB.prepare("INSERT INTO admin_broadcasts (created_by,audience,audience_ref,message_text,status,total_count,created_at) VALUES (?,?,?,?,?,?,?)")
      .bind(id,p.audience,p.planId?String(p.planId):(p.userId||null),p.text,"SENDING",list.length,now()).run();
    const bid=ins.meta.last_row_id; let sent=0,failed=0;
    for(const u of list){
      let ok=false,err=null;
      try{await send(env,u.chat_id,p.text);ok=true;sent++;}catch(e){err="telegram_delivery_failed";failed++;}
      await env.DB.prepare("INSERT OR IGNORE INTO broadcast_deliveries (broadcast_id,telegram_user_id,status,attempts,last_error,sent_at) VALUES (?,?,?,?,?,?)")
        .bind(bid,u.telegram_user_id,ok?"SENT":"FAILED",1,err,ok?now():null).run();
      if((sent+failed)%20===0) await new Promise(resolve=>setTimeout(resolve,1000));
    }
    await env.DB.prepare("UPDATE admin_broadcasts SET status=?,sent_count=?,failed_count=?,completed_at=? WHERE id=?")
      .bind(failed?(sent?"PARTIAL":"FAILED"):"COMPLETED",sent,failed,now(),bid).run();
    await audit(env,id,"BROADCAST_SENT",bid,{sent,failed,total:list.length,audience:p.audience});
    await clearState(env,id);
    return send(env,chat,"گزارش ارسال #"+bid+"\nموفق: "+sent+"\nناموفق: "+failed+"\nکل: "+list.length,ADMIN);
  }
  if(action==="bc_cancel"){await clearState(env,id);return send(env,chat,"ارسال لغو شد.",ADMIN);}
}
async function textState(env,id,chat,text) {
  const s=await getState(env,id); if(!s)return false;
  if(s.name==="EDIT_PLAN"){
    const a=String(text).split(",").map(x=>x.trim()),price=Number(a[0]),days=Number(a[1]),currency=String(a[2]||"").toUpperCase();
    if(!Number.isSafeInteger(price)||price<0||!Number.isInteger(days)||days<1||days>3650||!/^[A-Z]{3}$/.test(currency)){
      await send(env,chat,"قالب نامعتبر است. نمونه: 150000,30,IRR");return true;
    }
    await env.DB.prepare("UPDATE subscription_plans SET price_minor=?,duration_days=?,currency=?,updated_at=? WHERE id=?").bind(price,days,currency,now(),s.data.id).run();
    await audit(env,id,"PLAN_TARIFF_UPDATED",s.data.id,{price_minor:price,duration_days:days,currency});
    await clearState(env,id); await send(env,chat,"تعرفه ذخیره شد. اشتراک‌های قبلی با قیمت ثبت‌شده خود باقی می‌مانند.",ADMIN);return true;
  }
  if(s.name==="EDIT_FILTER_SETTING"){
    if(!(await isAdmin(env,id))){
      await clearState(env,id);
      await send(env,chat,"⛔ دسترسی مدیر برای تغییر فیلترها لازم است.");
      return true;
    }
    const key=s.data?.key,meta=FILTER_SETTING_META[key];
    if(!meta){await clearState(env,id);await send(env,chat,"پارامتر تنظیمات معتبر نیست.");return true;}
    let value;
    try{value=parseFilterSetting(key,text);}
    catch(error){
      await send(env,chat,"عدد نامعتبر است. محدوده مجاز برای "+meta.label+": "+meta.min+" تا "+meta.max+(meta.unit?" "+meta.unit:"")+".");
      return true;
    }
    const row=await env.DB.prepare("SELECT config_json FROM strategy_filter_settings WHERE id=1").first();
    const current=normalizeFilterSettings(row?.config_json||null);
    const next=normalizeFilterSettings({...current,[key]:value});
    const t=now();
    await env.DB.prepare("INSERT INTO strategy_filter_settings (id,config_json,updated_by,updated_at) VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET config_json=excluded.config_json,updated_by=excluded.updated_by,updated_at=excluded.updated_at")
      .bind(JSON.stringify(next),id,t).run();
    await audit(env,id,"SIGNAL_FILTER_SETTING_UPDATED",key,{key,value:next[key],settings:next});
    await clearState(env,id);
    await send(env,chat,"✅ مقدار "+meta.label+" ذخیره شد: "+next[key]+(meta.unit?" "+meta.unit:"")+
      "\nآستانه‌های وابسته در صورت نیاز به‌صورت ایمن هم‌تراز شدند. این تغییر از اسکن بعدی اعمال می‌شود.");
    await filterSettingsPanel(env,chat);
    return true;
  }
  if(s.name==="BROADCAST_TEXT"){
    if(!String(text).trim()||String(text).length>3500){await send(env,chat,"متن باید بین ۱ تا ۳۵۰۰ نویسه باشد.");return true;}
    const p={...s.data,text:String(text)};
    await state(env,id,"BROADCAST_PREVIEW",p);
    const q=p.audience==="PLAN"
      ? await env.DB.prepare("SELECT COUNT(DISTINCT u.telegram_user_id) AS n FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>? AND s.plan_id=?").bind(now(),p.planId).first()
      : p.audience==="USER"
        ? await env.DB.prepare("SELECT COUNT(DISTINCT u.telegram_user_id) AS n FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>? AND u.telegram_user_id=?").bind(now(),p.userId).first()
        : await env.DB.prepare("SELECT COUNT(DISTINCT u.telegram_user_id) AS n FROM bot_users u JOIN user_subscriptions s ON s.telegram_user_id=u.telegram_user_id WHERE u.status='ACTIVE' AND s.status='ACTIVE' AND s.expires_at>?").bind(now()).first();
    return send(env,chat,"پیش‌نمایش پیام برای "+(q?.n||0)+" عضو:\n\n"+p.text+"\n\nارسال فقط با تأیید نهایی شما انجام می‌شود.",{
      inline_keyboard:[[{text:"✅ تأیید و ارسال",callback_data:"bc_confirm"},{text:"لغو",callback_data:"bc_cancel"}]]
    });
  }
  return false;
}
async function sendAdmin(env,text) {
  const r=await env.DB.prepare("SELECT chat_id FROM bot_admins").all();
  const ids=new Set((r.results||[]).map(x=>String(x.chat_id)));
  if(env.TELEGRAM_CHAT_ID) ids.add(String(env.TELEGRAM_CHAT_ID));
  for(const id of ids) await send(env,id,text,ADMIN);
}
export async function handleTelegramUpdate(update,env,ctx,manualScan) {
  if(update?.callback_query) return callback(env,update.callback_query);
  const m=update?.message;if(!m?.from?.id||!m?.chat?.id)return;
  const id=String(m.from.id),chat=String(m.chat.id),text=String(m.text||"").trim();
  await register(env,m);
  const admin=await isAdmin(env,id);
  const features=admin?new Set(["status","watchlist","history","manual_scan","watch_alerts","priority","vip","signals"]):await userFeatures(env,id);
  const keyboard=admin?ADMIN:userKeyboard(features);
  if(await textState(env,id,chat,text))return;
  const cmd=text.split(/\s+/)[0].split("@")[0].toLowerCase();
  if(cmd==="/start"||cmd==="/help"||text==="🆘 راهنما") {
    if(admin) {
      return send(env,chat,
        "🌟 خوش آمدید، مدیر ADNANI FUTURES AI\n\n"+
        "این پنل برای مدیریت سامانه پایش قراردادهای KuCoin Classic Futures با تسویه USDT طراحی شده است. از اینجا می‌توانید وضعیت رصد و تاریخچه را ببینید، اسکن دستی را اجرا کنید، درخواست‌های عضویت را بررسی کنید، طرح‌ها و تعرفه‌ها را مدیریت کنید و فقط از پنل مدیر پیام همگانی بفرستید.\n\n"+
        "⏱️ زمان‌بندی پایش: هر ۱ دقیقه؛ نه استریم لحظه‌ای و نه تضمین دریافت داده در تمام شرایط.\n"+
        "📊 خروجی فعلی: وضعیت‌های WATCH بر پایه هم‌جهتی ساختار قیمت در تایم‌فریم‌های ۴ساعته، ۱ساعته و ۱۵دقیقه. WATCH به معنی دستور ورود نیست.\n"+
        "🛡️ این ربات سفارش صرافی ثبت نمی‌کند، دارایی را جابه‌جا نمی‌کند و پرداخت اشتراک را پردازش نمی‌کند. تأیید عضویت و دریافت هزینه خارج از ربات و با تصمیم مدیر انجام می‌شود.\n\n"+
        "لطفاً پیش از فعال‌سازی اعضا، تعرفه و توضیحات هر طرح را بررسی کنید. تمام عملیات مدیریتی باید از دکمه‌های همین پنل انجام شود.",
        keyboard);
    }
    const active = features.size > 0;
    const welcome =
      "🌟 به ADNANI FUTURES AI خوش آمدید!\n"+
      "اینجا یک سامانه پایش و اطلاع‌رسانی بازار قراردادهای آتی KuCoin هست، نه دستگاه پیش‌گویی قیمت.\n\n"+
      "🔍 ربات داده‌های عمومی قراردادهای فعال USDT-M را بررسی می‌کند و ساختار حرکت قیمت را در سه بازه ۴ساعته، ۱ساعته و ۱۵دقیقه‌ای می‌سنجد. اگر جهت ساختارها هم‌سو باشد، نماد در فهرست WATCH قرار می‌گیرد.\n"+
      "⏱️ اسکن خودکار طبق برنامه تقریباً هر ۱ دقیقه اجرا می‌شود. این اتصال، استریم لحظه‌ای نیست؛ اختلال اینترنت، محدودیت API یا کمبود داده می‌تواند اسکن را به تأخیر بیندازد یا ناقص کند.\n"+
      "📩 بسته به طرح فعال، امکاناتی مانند مشاهده وضعیت رصد، فهرست WATCH، تاریخچه، اسکن دستی و هشدار تغییر وضعیت در دسترس است.\n\n"+
      "⚠️ نکات مهم و صادقانه:\n"+
      "• WATCH فقط یک وضعیت پایش است، نه توصیه قطعی خرید یا فروش و نه سیگنال تضمینی ورود.\n"+
      "• ربات سود، درصد موفقیت یا حفظ سرمایه را تضمین نمی‌کند؛ بازار فیوچرز پرریسک است و امکان از دست رفتن سرمایه وجود دارد.\n"+
      "• در نسخه فعلی سفارش واقعی ثبت نمی‌شود و هیچ API معاملاتی یا برداشت وجهی از حساب شما انجام نمی‌گیرد.\n"+
      "• پرداخت آنلاین داخل ربات فعال نیست. درخواست عضویت را ثبت می‌کنید و فعال‌سازی فقط پس از بررسی و تأیید مدیر انجام می‌شود.\n\n"+
      (active
        ? "✅ اشتراک شما فعال است. امکانات مجاز از منوی پایین قابل استفاده‌اند."
        : "🔐 هنوز اشتراک فعالی ندارید. ابتدا طرح موردنظر را ببینید و درخواست عضویت بفرستید؛ تا تأیید مدیر، امکانات اشتراکی فعال نمی‌شوند.")+
      "\n\nاز همراهی شما سپاسگزاریم. با آگاهی، احتیاط و مدیریت ریسک از ابزار استفاده کنید.";
    return send(env,chat,welcome,keyboard);
  }
  if(!admin){
    if(text==="💎 طرح‌ها"||cmd==="/plans")return plans(env,chat,id);
    if(text==="👤 اشتراک من"||cmd==="/mysub")return mySubscription(env,id,chat);
    if(!features.size)return send(env,chat,"برای دسترسی ابتدا از بخش «طرح‌ها» درخواست عضویت ثبت کنید.",MAIN);
  }
  if(text==="📡 وضعیت رصد"||cmd==="/status"){if(!admin&&!features.has("status"))return send(env,chat,"این قابلیت در طرح فعلی شما نیست.",keyboard);return status(env,chat,keyboard);}
  if(text==="🔎 اسکن اکنون"||cmd==="/scan"){if(!admin&&!features.has("manual_scan"))return send(env,chat,"اسکن دستی از امکانات طرح‌های حرفه‌ای و ویژه است.",keyboard);await send(env,chat,"اسکن شروع شد؛ نتیجه پس از تکمیل ارسال می‌شود.",keyboard);return manualScan(env,chat,ctx);}
  if(text==="🎯 فهرست پایش"||cmd==="/watchlist"){if(!admin&&!features.has("watchlist"))return send(env,chat,"این قابلیت در طرح فعلی شما نیست.",keyboard);
    const r=await env.DB.prepare("SELECT symbol,status,updated_at FROM latest_watchlist ORDER BY symbol").all();
    return send(env,chat,(r.results||[]).map(x=>x.symbol+": "+x.status).join("\n")||"فهرست پایش خالی است.",keyboard);
  }
  if(text==="🕘 تاریخچه"||cmd==="/history"){if(!admin&&!features.has("history"))return send(env,chat,"این قابلیت در طرح فعلی شما نیست.",keyboard);
    const limit=admin||features.has("extended_history")?20:5;
    const r=await env.DB.prepare("SELECT completed_at,scanned_count,status FROM scan_runs ORDER BY id DESC LIMIT ?").bind(limit).all();
    return send(env,chat,(r.results||[]).map(x=>x.completed_at+" | "+x.scanned_count+" | "+x.status).join("\n")||"تاریخچه خالی است.",keyboard);
  }
  if(text==="📊 بررسی سیگنال‌ها"||cmd==="/signals"){
    if(!admin&&!features.has("signals"))return send(env,chat,"این قابلیت در طرح فعلی شما فعال نیست.",keyboard);
    return signalDashboard(env,chat,keyboard,admin);
  }
  if(text==="👤 اشتراک من"||cmd==="/mysub")return mySubscription(env,id,chat);
  if(text==="💎 طرح‌ها"||cmd==="/plans")return plans(env,chat,id);
  if(!admin)return send(env,chat,"از دکمه‌های پنل استفاده کنید.",MAIN);
  if(text==="📰 ریسک اخبار"||cmd==="/newsrisk")return newsRiskPanel(env,chat);
  if(text==="⚙️ فیلترهای سیگنال"||cmd==="/filters")return filterSettingsPanel(env,chat);
  if(text==="🔔 تست اعلان"||cmd==="/testnotification"){await send(env,chat,"🔔 پیام آزمایشی ADNANI FUTURES\nارسال واقعی پیام به این گفت‌وگو موفق شد.\nزمان: "+now());await audit(env,id,"TELEGRAM_TEST_MESSAGE_SENT",null,{chat_id:chat});return; }
  if(text==="🛂 درخواست‌ها"||cmd==="/requests")return requests(env,chat);
  if(text==="💎 تعرفه‌ها"||cmd==="/plans_admin")return planAdmin(env,chat);
  if(text==="👥 کاربران"||cmd==="/users") return adminUsers(env,chat);
  if(text==="📣 ارسال پیام"||cmd==="/broadcast")return send(env,chat,"مخاطب را انتخاب کنید:",{
    inline_keyboard:[[{text:"همه اعضای فعال",callback_data:"bc_all"}],[{text:"انتخاب یک کاربر",callback_data:"bc_user"}],...(await env.DB.prepare("SELECT id,title FROM subscription_plans WHERE is_active=1 ORDER BY id").all()).results.map(p=>[{text:"طرح "+p.title,callback_data:"bc_plan:"+p.id}])]
  });
  return send(env,chat,"از دکمه‌های پنل استفاده کنید.",keyboard);
}
