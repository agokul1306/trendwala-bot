// Trendwala dashboard: one self-contained page, mobile-first, reads /dashboard.json (same key).
export function dashboardHtml(key) {
  return `<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex"><meta name="theme-color" content="#140F35">
<title>Trendwala desk</title>
<style>
:root{--ink:#140F35;--deep:#0B0820;--panel:#1D1747;--line:#2E2766;--cream:#FFF6E8;--quiet:#B9B2E6;
--saff:#FFA41B;--mag:#FF2E7E;--vio:#7B3BFF;--good:#3DDC97;--bad:#FF6B6B}
*{box-sizing:border-box;margin:0}
body{background:var(--ink);color:var(--cream);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
padding:max(16px,env(safe-area-inset-top)) 16px 40px;max-width:760px;margin:0 auto}
header{display:flex;align-items:center;gap:10px;margin-bottom:18px}
.logo{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,var(--saff),var(--mag) 60%,var(--vio));
display:grid;place-items:center;font-weight:900;color:#fff}
h1{font-size:20px;font-weight:800;letter-spacing:-.3px}
.upd{margin-left:auto;color:var(--quiet);font-size:12px;text-align:right}
.kpis{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;margin-bottom:14px}
@media(min-width:620px){.kpis{grid-template-columns:repeat(4,1fr)}}
.kpi{background:var(--panel);border-radius:14px;padding:12px 14px}
.kpi b{display:block;font-size:26px;font-weight:800;letter-spacing:-.5px}
.kpi span{color:var(--quiet);font-size:12.5px}
.kpi i{font-style:normal;font-size:12.5px;margin-left:4px}
.up{color:var(--good)}.down{color:var(--bad)}
section{background:var(--panel);border-radius:16px;padding:16px;margin-bottom:14px}
h2{font-size:14px;font-weight:700;color:var(--saff);margin-bottom:10px}
.steps{background:linear-gradient(135deg,#2A1E5C,#3A1A4F);border:1px solid #4B2F7A}
.steps ol{padding-left:20px}.steps li{margin:6px 0}
.bar{display:grid;grid-template-columns:110px 1fr 54px;align-items:center;gap:8px;margin:7px 0;font-size:13.5px}
.track{height:10px;background:var(--line);border-radius:6px;overflow:hidden}
.fill{height:100%;background:linear-gradient(90deg,var(--saff),var(--mag));border-radius:6px}
.num{text-align:right;color:var(--quiet);font-variant-numeric:tabular-nums}
.post{display:block;padding:10px 0;border-top:1px solid var(--line);color:inherit;text-decoration:none}
.post:first-of-type{border-top:0}
.post .h{font-weight:650}
.meta{display:flex;flex-wrap:wrap;gap:6px 10px;color:var(--quiet);font-size:12.5px;margin-top:4px}
.tag{padding:1px 8px;border-radius:6px;background:var(--line);color:var(--cream);font-size:11.5px;font-weight:700}
.note{color:var(--quiet);font-size:13px;margin:4px 0}
svg text{fill:var(--quiet);font-size:11px}
.empty{color:var(--quiet);font-size:13px}
.two{display:grid;gap:14px}@media(min-width:620px){.two{grid-template-columns:1fr 1fr}}
.two section{margin:0}
</style></head><body>
<header><div class="logo">W</div><h1>Trendwala desk</h1><div class="upd" id="upd">Loading…</div></header>
<div class="kpis" id="kpis"></div>
<section class="steps"><h2>Next steps</h2><ol id="steps"><li class="empty">Waiting for tonight's review.</li></ol></section>
<section><h2>Followers, last 30 days</h2><div id="chart"></div></section>
<div class="two">
 <section><h2>Best topics</h2><div id="cats"></div></section>
 <section><h2>Formats and times</h2><div id="fmt"></div><div id="hrs" style="margin-top:10px"></div></section>
</div>
<section style="margin-top:14px"><h2>Recent posts</h2><div id="posts"></div></section>
<section><h2>Competitors</h2><div id="comp"></div></section>
<section><h2>What the bot is learning</h2><div id="learn"></div></section>
<script>
const K=${JSON.stringify(key)};
const $=id=>document.getElementById(id);
const n=v=>v==null?"–":Number(v).toLocaleString("en-IN");
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function bars(el,rows,label){
  if(!rows||!rows.length){el.innerHTML='<p class="empty">Not enough posts yet.</p>';return}
  const max=Math.max(1,...rows.map(r=>r.avg_reach));
  el.innerHTML=(label?'<p class="note">'+label+'</p>':'')+rows.slice(0,6).map(r=>'<div class="bar"><span>'+esc(r.name)+
   ' <small style="color:var(--quiet)">('+r.posts+')</small></span><div class="track"><div class="fill" style="width:'+
   Math.max(3,100*r.avg_reach/max)+'%"></div></div><span class="num">'+n(r.avg_reach)+'</span></div>').join("");
}
function line(el,days){
  const pts=days.filter(d=>d.followers!=null);
  if(pts.length<2){el.innerHTML='<p class="empty">The chart fills in as days pass ('+pts.length+' so far).</p>';return}
  const W=700,H=180,P=28,ys=pts.map(d=>d.followers),lo=Math.min(...ys),hi=Math.max(...ys,lo+1);
  const x=i=>P+i*(W-2*P)/(pts.length-1),y=v=>H-P-(v-lo)*(H-2*P)/(hi-lo);
  const d=pts.map((p,i)=>(i?"L":"M")+x(i).toFixed(1)+" "+y(p.followers).toFixed(1)).join(" ");
  el.innerHTML='<svg viewBox="0 0 '+W+' '+H+'" width="100%" role="img" aria-label="Followers over time">'+
   '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#FFA41B"/><stop offset="1" stop-color="#FF2E7E"/></linearGradient></defs>'+
   '<path d="'+d+'" fill="none" stroke="url(#g)" stroke-width="3" stroke-linejoin="round"/>'+
   '<text x="'+P+'" y="'+(H-6)+'">'+esc(pts[0].date.slice(5))+'</text><text x="'+(W-P)+'" y="'+(H-6)+'" text-anchor="end">'+esc(pts.at(-1).date.slice(5))+'</text>'+
   '<text x="4" y="'+(y(hi)+4)+'">'+n(hi)+'</text><text x="4" y="'+(y(lo)+4)+'">'+n(lo)+'</text></svg>';
}
fetch("/dashboard.json?k="+encodeURIComponent(K)).then(r=>r.json()).then(D=>{
  const S=D.summary||{},A=D.account||{},L=D.learning||{};
  $("upd").textContent="Updated "+new Date(D.updated).toLocaleString("en-IN",{hour:"numeric",minute:"2-digit",day:"numeric",month:"short"});
  const ch=S.followers_change_7d;
  $("kpis").innerHTML=[
   ["Followers",n(S.followers),ch==null?"":'<i class="'+(ch>=0?"up":"down")+'">'+(ch>=0?"+":"")+ch+' wk</i>'],
   ["Reach today",n(A.reach),""],["Posts this week",n(S.posts_7d),'<i>'+n(S.posts_24h)+' today</i>'],
   ["Avg reach / post",n(S.avg_reach_7d),""]].map(k=>'<div class="kpi"><b>'+k[1]+k[2]+'</b><span>'+k[0]+'</span></div>').join("");
  if((L.next_steps||[]).length) $("steps").innerHTML=L.next_steps.map(s=>"<li>"+esc(s)+"</li>").join("");
  line($("chart"),D.days||[]);
  bars($("cats"),L.categories);
  bars($("fmt"),L.formats,"Average reach by format");
  bars($("hrs"),L.hours,"Average reach by time of day (IST)");
  const P=D.posts||[];
  $("posts").innerHTML=P.length?P.map(p=>'<a class="post" href="'+esc(p.permalink)+'" target="_blank" rel="noopener"><div class="h">'+
   esc(p.headline)+'</div><div class="meta">'+(p.category?'<span class="tag">'+esc(p.category)+'</span>':'')+'<span>'+esc(p.format)+'</span><span>'+
   new Date(p.posted).toLocaleString("en-IN",{hour:"numeric",minute:"2-digit",day:"numeric",month:"short"})+'</span><span>reach '+n(p.reach)+
   '</span><span>views '+n(p.views)+'</span><span>shares '+n(p.shares)+'</span><span>saves '+n(p.saved)+'</span></div>'+
   (p.review?'<div class="note" style="margin-top:4px">'+({strong:"🟢",ok:"🟡",weak:"🔴"}[String(p.review.verdict).toLowerCase()]||"🟡")+' '+esc(p.review.change)+'</div>':'')+'</a>').join(""):'<p class="empty">No posts yet.</p>';
  const C=D.competition||{};
  $("comp").innerHTML=((C.profiles||[]).filter(p=>!p.error).map(p=>'<div class="post"><div class="h">@'+esc(p.username)+
   ' <span style="color:var(--quiet);font-weight:400">'+n(p.followers)+' followers</span></div><div class="meta"><span>'+
   p.posts_per_day+' posts/day</span><span>avg '+n(p.avg_engagement)+' likes+comments</span><span>best '+esc((p.best_hours_ist||[]).join(", "))+
   ' IST</span></div>'+((p.top_posts||[])[0]?'<div class="note">Top: '+esc(p.top_posts[0].caption.slice(0,90))+' ('+n(p.top_posts[0].likes)+' likes)</div>':'')+'</div>').join("")
   ||'<p class="empty">Competitor data arrives with tonight\'s review.</p>')+
   (C.lessons||[]).map(t=>'<p class="note">🔍 '+esc(t)+'</p>').join("");
  const w=Object.entries(L.category_weight||{});
  $("learn").innerHTML=(L.notes||[]).map(t=>'<p class="note">💡 '+esc(t)+'</p>').join("")+
   (w.length?'<p class="note">Radar boosts: '+w.map(([k,v])=>esc(k)+' ×'+v).join(", ")+'</p>':'')+
   ((L.top_headlines||[]).length?'<p class="note">Best headlines: '+L.top_headlines.slice(0,3).map(esc).join(" | ")+'</p>':'')+
   '<p class="note">Posts analysed: '+n(L.posts_analysed)+'. Cards made today: '+n(D.cards_made_today)+'.</p>';
}).catch(e=>{$("upd").textContent="Could not load data";});
</script></body></html>`;
}
