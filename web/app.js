// ApexMill OS web client. All numbers come from the Python engine on the server (/api/*).
// This file only renders; it contains no simulation, mining or classification logic.
const NOM=25.000, TOL=0.020;
let GAUGE={"Vernier caliper":0.012,"Micrometer":0.004,"CMM":0.001};
const UNPLANNED=new Set(["Inspection Failed","Re-measurement","Rework (Regrinding)","Scrapped","Machine Breakdown","Machine Repaired","Material Rejected","Material Re-ordered","Quotation Revised","Replacement Batch Turning"]);
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const H=3600e3, DAY=864e5, fmt=(x,d=1)=>Number(x).toLocaleString(undefined,{maximumFractionDigits:d,minimumFractionDigits:d});
const inr=x=>"₹"+(x>=1e7?fmt(x/1e7,2)+" Cr":x>=1e5?fmt(x/1e5,1)+" L":Math.round(x).toLocaleString("en-IN"));
let ASSUME=null, LEVERS=[], CFG=null, ME=null, DEF={}, META=null, REV={};
const can=p=>ME&&ME.perms.includes(p);
async function api(path,body,method){
  const opt={method:method||(body===undefined?"GET":"POST"),headers:{},credentials:"same-origin"};
  if(body instanceof FormData)opt.body=body; else if(body!==undefined){opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(body)}
  const r=await fetch(path,opt); let j=null; try{j=await r.json()}catch{}
  if(r.status===401&&path!=="/api/login"){showLogin();throw new Error("Please sign in.")}
  if(!r.ok){const d=j&&j.detail;throw new Error(typeof d==="string"?d:Array.isArray(d)?d.map(x=>x.msg).join("; "):"Request failed ("+r.status+")")}
  return j;
}
function buildDEF(){DEF={
  orders:"Number of distinct case_id values (orders) in the filtered event log.",
  throughput:"Orders with a Dispatched event ÷ length of the log period in days × 7.",
  lead:"Mean time from an order's first event (RFQ Received) to its last event.",
  onTime:"Share of dispatched orders whose Dispatched timestamp is within "+ASSUME.promiseDays+" days of PO Received (assumed promise).",
  util:"Mean over CNC lathes and the grinder of production hours (turning, grinding, rework, replacement; processing time when the log has start times) ÷ (log period days × "+ASSUME.workHoursPerDay+" available hours/day).",
  fpy:"Orders whose first Final Inspection is directly followed by Inspection Passed ÷ orders that were inspected.",
  rework:"Inspected orders with at least one Rework (Regrinding) event ÷ inspected orders.",
  scrap:"Inspected orders with a Scrapped event ÷ inspected orders.",
  reject:"Inspection readings that failed the plain tolerance check ÷ all inspection readings.",
  delay:"Sum over orders of days dispatched after the promised date (0 for on-time orders).",
  cost:"Assumed rates × processing hours on CNC (₹"+ASSUME.rate.CNC+"/h), grinder (₹"+ASSUME.rate.Grinder+"/h), QC (₹"+ASSUME.rate.QC+"/h) + ₹"+ASSUME.materialPerBatch.toLocaleString()+" material per batch (again if scrapped) + ₹"+ASSUME.latePenaltyPerDay.toLocaleString()+" per late day. Queue time is not charged. Assumptions, not real costs."}}
// ================= UI =================
let RAW=null, S=null, A=null, tab=(location.hash||"#overview").slice(1), viz=null, anim=null, curSeed=7, lastP=null, pendingOrder=null, SRC="Simulated factory";
let F={sup:"",mach:"",op:"",status:"",from:"",to:""};
const IC={
overview:'<rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/><rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/>',
whatif:'<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
assistant:'<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/>',
map:'<circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><path d="M7 6h10M6 8l5 8M18 8l-5 8"/>',
bottlenecks:'<circle cx="12" cy="13" r="8"/><path d="M12 9v4l3 2M9 2h6"/>',
machines:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-2.9-1.2l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 15H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.2-2.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 10 3V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1A1.7 1.7 0 0 0 21 10h.1a2 2 0 1 1 0 4H21a1.7 1.7 0 0 0-1.6 1z"/>',
suppliers:'<path d="M1 3h15v13H1zM16 8h4l3 3v5h-7z"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/>',
qc:'<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/>',
check:'<path d="M3 17 17 3l4 4L7 21H3z"/><path d="M14 6l4 4M10 10l2 2M7 13l2 2"/>',
conformance:'<path d="M20 6 9 17l-5-5"/>',
variants:'<path d="M6 3v12M18 9v12M6 15a6 6 0 0 0 6 6h6M6 9a6 6 0 0 1 6-6h6"/>',
orders:'<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
data:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
admin:'<path d="M12 2l8 4v6c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6z"/><path d="M9 12l2 2 4-4"/>',
gepa:'<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/><circle cx="12" cy="12" r="3"/>'};
const TABS=[
["overview","Executive overview","Factory performance at a glance, with every metric defined",1],
["whatif","What-if simulator","Test process changes on a digital copy of the factory · simulated predictions",0],
["assistant","Apex Intelligence","AI copilot (Google Gemini) that answers from the loaded data through tools",1],
["map","Process map","Discovered from the event log · click any step or arrow",1],
["bottlenecks","Bottlenecks","Where waiting time piles up",1],
["machines","Machines","Utilisation, downtime, MTBF and MTTR",1],
["suppliers","Suppliers","Delivery reliability and comparison",1],
["qc","Quality","First-pass yield, false positives and gauge performance",1],
["check","Check a part","Classify one inspection reading",0],
["conformance","Conformance","Where reality breaks the designed process",1],
["variants","Variants","Every distinct path an order took",1],
["orders","Order explorer","Stage, promised date, delays and full event history",1],
["data","Data","Import, validate and map your own event log",0],
["gepa","GEPA layer","Self-improving prompt for an LLM QC classifier",0],
["admin","Activity & AI usage","Audit log, AI usage and model selection · manager only",0]];
const icon=(k,s=18)=>`<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[k]}</svg>`;
function drawNav(){$("nav").innerHTML=TABS.filter(t=>t[0]!=="admin"||can("admin")).map(([k,l])=>`<button data-t="${k}" aria-current="${k===tab}">${icon(k)}<span>${l}</span></button>`).join("")}
function go(t){if(!TABS.some(x=>x[0]===t))t="overview";tab=t;if(location.hash.slice(1)!==t)history.replaceState(null,"","#"+t);
  for(const b of $("nav").children)b.setAttribute("aria-current",b.dataset.t===t);render();window.scrollTo(0,0)}
$("nav").addEventListener("click",e=>{const b=e.target.closest("button");if(b)go(b.dataset.t)});
window.addEventListener("hashchange",()=>go(location.hash.slice(1)));

// ---------- scenario drawer ----------
const dlg=$("scn");
$("openScn").addEventListener("click",()=>{try{dlg.showModal()}catch{dlg.setAttribute("open","")}});
$("closeScn").addEventListener("click",()=>dlg.close());
dlg.addEventListener("click",e=>{if(e.target===dlg)dlg.close()});
for(const [id,out,suf] of [["n","vN",""],["dly","vD","%"],["cal","vC","%"],["warm","vW","%"],["skip","vS","%"]])$(id).addEventListener("input",()=>{$(out).textContent=$(id).value+suf});
$("apply").addEventListener("click",()=>{dlg.close();run(curSeed)});
$("regen").addEventListener("click",()=>run(Math.floor(Math.random()*9999)+1));
$("file").addEventListener("change",e=>{dlg.close();if(!can("import")){flash("Your role cannot import files.");return}uploadFile(e.target.files[0])});
function setSrc(s){SRC=s;$("srcTag").textContent=s;$("srcSide").textContent=s}
function run(sd){
  curSeed=sd;
  const p={n:+$("n").value,dly:+$("dly").value/100,cal:+$("cal").value/100,warm:+$("warm").value/100,skip:+$("skip").value/100,seed:sd};
  F={sup:"",mach:"",op:"",status:"",from:"",to:""};
  busy(true);api("/api/scenario",p).then(()=>applyFilters()).catch(e=>flash(e.message)).finally(()=>busy(false));
}
function busy(on){$("main").classList.toggle("busy",!!on)}
function flash(m){const M=$("main");M.insertAdjacentHTML("afterbegin",`<div class="banner" style="background:#ffe1dd;color:#5a1410">${esc(m)}</div>`)}

// ---------- filters ----------
let FULL=null;
async function applyFilters(){
  busy(true);
  try{const j=await api("/api/analysis",{filters:F}); META=j; FULL=j.full; REV=j.reviews||{}; lastP=j.sim?j.params:null; setSrc(j.src); RAW={sim:j.sim};
    if(j.S){S=j.S; A={...j.A,C:j.S.cases}} else {S=null;A=null}
    render()}
  catch(e){flash(e.message)} finally{busy(false)}
}
function filterBar(){
  const opts=(arr,v)=>arr.map(x=>`<option${x===v?" selected":""}>${esc(x)}</option>`).join("");
  const sups=FULL.sups, macs=FULL.macs, ops=FULL.ops;
  const iso=t=>{const d=new Date(t);return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0")};
  const t0=FULL.t0, t1=FULL.t1;
  const active=Object.values(F).some(Boolean);
  return `<div class="filters" role="search"><label>From<input type="date" data-f="from" value="${F.from||""}" min="${iso(t0)}" max="${iso(t1)}"></label><label>To<input type="date" data-f="to" value="${F.to||""}" min="${iso(t0)}" max="${iso(t1)}"></label>
  <label>Supplier<select data-f="sup"><option value="">All</option>${opts(sups,F.sup)}</select></label>
  <label>CNC machine<select data-f="mach"><option value="">All</option>${opts(macs,F.mach)}</select></label>
  <label>QC operator<select data-f="op"><option value="">All</option>${opts(ops,F.op)}</select></label>
  <label>Order status<select data-f="status"><option value="">All</option><option value="conform"${F.status==="conform"?" selected":""}>Follows process</option><option value="deviate"${F.status==="deviate"?" selected":""}>Deviates</option><option value="ontime"${F.status==="ontime"?" selected":""}>On time</option><option value="late"${F.status==="late"?" selected":""}>Late</option></select></label>
  ${active?'<button class="btn alt" id="clrF" style="min-height:38px;align-self:end">Clear filters</button>':""}<span class="fcount">${S?S.cases.length:0} of ${FULL.total} orders</span></div>`;
}
function bindFilters(){
  document.querySelectorAll("[data-f]").forEach(el=>el.addEventListener("change",()=>{F[el.dataset.f]=el.value;applyFilters()}));
  const c=$("clrF");if(c)c.addEventListener("click",()=>{F={sup:"",mach:"",op:"",status:"",from:"",to:""};applyFilters()});
}

// ---------- helpers ----------
const info=key=>`<button class="info" type="button" data-def="${key}" aria-label="How this is calculated">i</button>`;
const kpi=(l,v,d,cls="",def="")=>`<div class="kpi ${cls}"><div class="l">${l}${def?info(def):""}</div><div class="v">${v}</div>${d?`<div class="d">${d}</div>`:""}</div>`;
const barList=(items,label,val,show,hl)=>{const mx=Math.max(...items.map(val),1e-9);return `<div class="bars">${items.map(x=>`<div class="bar${hl&&hl(x)?" hl":""}"><span>${esc(label(x))}</span><span class="t"><i style="width:${Math.max(0,100*val(x)/mx).toFixed(1)}%"></i></span><span class="n">${show(x)}</span></div>`).join("")}</div>`};
function pill(v){const c=/PASS|GOOD|On time|Dispatched/.test(v)?"ok":/REMEASURE|BORDER/.test(v)?"mid":"bad";return `<span class="pill ${c}">${esc(String(v).replace("_"," "))}</span>`}
const delta=(a,b,lowGood,f)=>{if(!isFinite(a)||!isFinite(b)||Math.abs(b-a)<1e-9)return `<span class="dl">no change vs first half</span>`;const good=lowGood?b<a:b>a;return `<span class="dl ${good?"g":"b"}">${b>a?"▲":"▼"} ${f(Math.abs(b-a))} vs first half</span>`};
document.addEventListener("click",e=>{const b=e.target.closest(".info");document.querySelectorAll(".tip").forEach(t=>t.remove());
  if(b){const t=document.createElement("div");t.className="tip";t.textContent=DEF[b.dataset.def]||"";document.body.appendChild(t);const r=b.getBoundingClientRect();
    t.style.left=Math.max(8,Math.min(innerWidth-300,r.left-140))+"px";t.style.top=(r.bottom+window.scrollY+8)+"px";e.stopPropagation()}});
function issues(){
  const out=[], top=[...S.E].sort((a,b)=>b.total-a.total)[0], fp=S.loops.find(l=>l.name.startsWith("False"));
  if(top)out.push({sev:"var(--red)",t:"Biggest bottleneck",d:`${top.from} → ${top.to}: ${top.count} orders wait ${fmt(top.mean)} h on average.`,big:fmt(top.total,0)+" h",link:"bottlenecks"});
  const mw=[...A.machines].sort((a,b)=>b.downH-a.downH)[0]; if(mw&&mw.breakdowns)out.push({sev:"var(--red)",t:`Most downtime: ${mw.name}`,d:`${mw.breakdowns} breakdowns, mean time to repair ${fmt(mw.mttr)} h.`,big:fmt(mw.downH,0)+" h",link:"machines"});
  if(fp&&fp.orders)out.push({sev:"var(--amber)",t:"Good parts failed inspection",d:`${fp.orders} orders re-measured after a false fail. Calipers and warm parts are the main causes.`,big:fmt(fp.hours,0)+" h",link:"qc"});
  const sk=S.cases.filter(c=>c.dev.includes("SKIPPED")).length; if(sk)out.push({sev:"var(--amber)",t:"Shipped without final inspection",d:"Rushed orders bypassed QC. Make Final Inspection a hard gate.",big:sk+" orders",link:"conformance"});
  const s=A.suppliers; if(s.length>1)out.push({sev:"var(--amber)",t:`Least reliable supplier: ${s.at(-1).name}`,d:`${fmt(s.at(-1).onTime,0)}% of deliveries within 48 h vs ${fmt(s[0].onTime,0)}% for ${s[0].name}.`,big:s.at(-1).late+" late",link:"suppliers"});
  return out;
}

// ---------- process map ----------
function dot(minC){
  const E=S.E.filter(e=>e.count>=minC), mxW=Math.max(...E.map(e=>e.mean),1), mxC=Math.max(...E.map(e=>e.count),1);
  const nodes=new Set();E.forEach(e=>{nodes.add(e.from);nodes.add(e.to)});
  const cnt={};for(const c of S.cases)for(const a of c.acts)cnt[a]=(cnt[a]||0)+1;
  const q=s=>'"'+String(s).replace(/"/g,"'")+'"';
  let d='digraph G{rankdir=TB;bgcolor="transparent";nodesep=.4;ranksep=.42;node[shape=box style="rounded,filled" fontname="Helvetica" fontsize=12 color="#cfd5d2" penwidth=1 margin="0.16,0.07"];edge[fontname="Helvetica" fontsize=10 fontcolor="#7b837f" arrowsize=.6];';
  for(const n of nodes)d+=`${q(n)}[label=<${esc(n)}<BR/><FONT POINT-SIZE="9" COLOR="#7b837f">${cnt[n]||0}×</FONT>> fillcolor="${UNPLANNED.has(n)?"#ffe1dd":"#ffffff"}" color="${UNPLANNED.has(n)?"#f2a49c":"#cfd5d2"}"];`;
  d+='START[shape=circle label="" fillcolor="#b8f5d0" color="#1fae63" width=.28];END[shape=doublecircle label="" fillcolor="#b8f5d0" color="#1fae63" width=.22];';
  for(const [a,c] of S.starts)if(nodes.has(a))d+=`START->${q(a)}[label=" ${c}" color="#9aa29e"];`;
  for(const [a,c] of S.ends)if(nodes.has(a))d+=`${q(a)}->END[label=" ${c}" color="#9aa29e"];`;
  for(const e of E){const h=e.mean/mxW, col=h>0.45?"#d6312a":h>0.18?"#e8902f":"#3d4441";d+=`${q(e.from)}->${q(e.to)}[label=" ${e.count} · ${e.mean.toFixed(1)}h" penwidth=${(0.7+4.2*e.count/mxC).toFixed(1)} color="${col}"];`}
  return d+"}";
}
async function drawMap(boxId,minC,withAnim){
  const box=$(boxId); if(!box)return;
  if(typeof Viz==="undefined"){box.innerHTML='<div class="empty">The graph library could not load. Check your internet connection and reload. All other pages still work.</div>';return}
  try{viz=viz||new Viz();const svg=await viz.renderSVGElement(dot(minC));const vb=svg.viewBox.baseVal;svg.removeAttribute("height");svg.setAttribute("width","100%");svg.style.maxWidth=(vb&&vb.width?vb.width*1.15:900)+"px";svg.style.height="auto";box.innerHTML="";box.appendChild(svg);
    bindMapClicks(svg); if(withAnim)startAnim(svg)}
  catch(e){viz=null;box.innerHTML='<div class="empty">Could not draw the map: '+esc(e.message)+'</div>'}
}
function bindMapClicks(svg){
  const panel=$("mapDetail"); if(!panel)return;
  svg.querySelectorAll("g.node").forEach(g=>{const name=g.querySelector("title")?.textContent;if(!name||name==="START"||name==="END")return;g.style.cursor="pointer";
    g.addEventListener("click",()=>{svg.querySelectorAll(".sel").forEach(x=>x.classList.remove("sel"));g.classList.add("sel");panel.innerHTML=activityDetail(name)})});
  svg.querySelectorAll("g.edge").forEach(g=>{const t=g.querySelector("title")?.textContent||"";if(!t.includes("->")||t.startsWith("START")||t.endsWith("END"))return;g.style.cursor="pointer";
    g.addEventListener("click",()=>{svg.querySelectorAll(".sel").forEach(x=>x.classList.remove("sel"));g.classList.add("sel");const [a,b]=t.split("->");panel.innerHTML=edgeDetail(a,b)})});
}
function activityDetail(a){
  const occ=[],pre={},suc={},res={};
  for(const c of S.cases){const ev=c.events;ev.forEach((e,i)=>{if(e.act!==a)return;occ.push({c,w:i?(e.ts-ev[i-1].ts)/3.6e6:0});if(i)pre[ev[i-1].act]=(pre[ev[i-1].act]||0)+1;if(ev[i+1])suc[ev[i+1].act]=(suc[ev[i+1].act]||0)+1;res[e.res]=(res[e.res]||0)+1})}
  const top=o=>Object.entries(o).sort((x,y)=>y[1]-x[1]).slice(0,4).map(([k,v])=>`${esc(k)} <b>${v}</b>`).join("<br>")||"—";
  const w=occ.map(o=>o.w).sort((x,y)=>x-y);
  return `<h3>${esc(a)} ${UNPLANNED.has(a)?'<span class="pill bad">unplanned</span>':""}</h3><div class="kpis sm">${kpi("Times performed",occ.length)}${kpi("Orders",new Set(occ.map(o=>o.c.id)).size)}${kpi("Avg wait before",fmt(w.reduce((x,y)=>x+y,0)/Math.max(1,w.length))+" h")}${kpi("Median wait",fmt(w[Math.floor(w.length/2)]||0)+" h")}</div>
  <div class="g three" style="margin-top:12px"><div><span class="small">Comes after</span><p>${top(pre)}</p></div><div><span class="small">Goes to</span><p>${top(suc)}</p></div><div><span class="small">Done by</span><p>${top(res)}</p></div></div>`;
}
function edgeDetail(a,b){
  const rows=[];for(const c of S.cases){const ev=c.events;for(let i=1;i<ev.length;i++)if(ev[i-1].act===a&&ev[i].act===b)rows.push({id:c.id,h:(ev[i].ts-ev[i-1].ts)/3.6e6})}
  const w=rows.map(r=>r.h).sort((x,y)=>x-y), slow=[...rows].sort((x,y)=>y.h-x.h).slice(0,6);
  return `<h3>${esc(a)} → ${esc(b)}</h3><div class="kpis sm">${kpi("Orders",rows.length)}${kpi("Avg wait",fmt(w.reduce((x,y)=>x+y,0)/Math.max(1,w.length))+" h")}${kpi("Median",fmt(w[Math.floor(w.length/2)]||0)+" h")}${kpi("Slowest",fmt(w.at(-1)||0)+" h")}${kpi("Total lost",fmt(w.reduce((x,y)=>x+y,0),0)+" h")}</div>
  <p class="small" style="margin-top:10px">Slowest orders: ${slow.map(r=>`<a href="#orders" data-o="${esc(r.id)}">${esc(r.id)}</a> (${fmt(r.h)} h)`).join(" · ")}</p>`;
}
function startAnim(svg){
  stopAnim();
  const paths=new Map();
  for(const g of svg.querySelectorAll("g.edge")){const t=g.querySelector("title")?.textContent||"";const p=g.querySelector("path");if(p&&t.includes("->"))paths.set(t,{p,len:p.getTotalLength()})}
  const layer=document.createElementNS("http://www.w3.org/2000/svg","g");layer.style.pointerEvents="none";svg.querySelector("g").appendChild(layer);
  const cases=S.cases, t0=Math.min(...cases.map(c=>c.events[0].ts)), t1=Math.max(...cases.map(c=>c.events.at(-1).ts));
  const dots=cases.map(c=>{const el=document.createElementNS("http://www.w3.org/2000/svg","circle");el.setAttribute("r","4.2");el.setAttribute("fill",c.fits?"#1fae63":"#d6312a");el.setAttribute("stroke","#fff");el.setAttribute("stroke-width","1");el.style.display="none";layer.appendChild(el);return{c,el}});
  const st={clock:t0,speed:1,playing:true,last:performance.now(),raf:0};
  function frame(now){
    const dt=now-st.last;st.last=now;
    if(st.playing){st.clock+=(t1-t0)*dt/45000*st.speed;if(st.clock>t1)st.clock=t0}
    let active=0;
    for(const {c,el} of dots){const ev=c.events;let shown=false;
      if(st.clock>=ev[0].ts&&st.clock<=ev.at(-1).ts){for(let i=1;i<ev.length;i++)if(st.clock<=ev[i].ts){const P=paths.get(ev[i-1].act+"->"+ev[i].act);
        if(P){const f=(st.clock-ev[i-1].ts)/Math.max(1,ev[i].ts-ev[i-1].ts);const pt=P.p.getPointAtLength(P.len*Math.min(1,Math.max(0,f)));el.setAttribute("cx",pt.x);el.setAttribute("cy",pt.y);shown=true;active++}break}}
      el.style.display=shown?"":"none"}
    const ck=$("clk");if(ck){const d=new Date(st.clock);ck.textContent=d.toLocaleDateString(undefined,{day:"numeric",month:"short"})+" "+d.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit"})+" · "+active+" orders in flight"}
    st.raf=requestAnimationFrame(frame)}
  st.raf=requestAnimationFrame(frame);anim=st;
  const pb=$("play");if(pb)pb.onclick=()=>{st.playing=!st.playing;pb.textContent=st.playing?"Pause":"Play"};
  const sp=$("spd");if(sp)sp.onchange=()=>{st.speed=+sp.value};
  if(matchMedia("(prefers-reduced-motion: reduce)").matches){st.playing=false;if(pb)pb.textContent="Play"}
}
function stopAnim(){if(anim){cancelAnimationFrame(anim.raf);anim=null}}
const mapControls=()=>`<div class="mapbar"><button class="btn alt" id="play">Pause</button><label>Speed <select id="spd"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select></label><span class="clock" id="clk">—</span><span class="legend"><span><i style="background:#1fae63"></i>Follows process</span><span><i style="background:#d6312a"></i>Has a deviation</span></span></div>`;
function ring(pct,label){const r=50,c=2*Math.PI*r;return `<svg viewBox="0 0 120 120" role="img" aria-label="${label} ${pct}%"><circle cx="60" cy="60" r="${r}" fill="none" stroke="var(--line)" stroke-width="12"/><circle cx="60" cy="60" r="${r}" fill="none" stroke="var(--green)" stroke-width="12" stroke-linecap="round" stroke-dasharray="${(c*pct/100).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 60 60)"/><text x="60" y="66" text-anchor="middle" font-family="Space Grotesk" font-weight="700" font-size="26" fill="currentColor">${pct}%</text></svg>`}
function trend(){
  const W=A.weeks; if(W.length<2)return '<div class="empty">Not enough weeks of data for a trend.</div>';
  const mx=Math.max(...W.map(w=>w.lead)), mn=Math.min(...W.map(w=>w.lead));
  return `<div class="hist">${W.map(w=>`<div style="height:${(15+85*(w.lead-mn)/Math.max(.01,mx-mn)).toFixed(1)}%" class="${w.lead>A.k.lead*1.1?"hl":""}" title="Week ${w.w+1}: ${w.n} orders, avg lead ${fmt(w.lead)} d, on time ${fmt(w.onTime,0)}%"></div>`).join("")}</div><div class="hx"><span>Week 1</span><span>avg lead time per RFQ week (red = 10%+ above average)</span><span>Week ${W.at(-1).w+1}</span></div>`;
}

// ---------- assistant (rule-based, data-grounded) ----------
const QUESTIONS=["Why are orders getting delayed?","Which machine is causing the most downtime?","How can I reduce rework?","Which supplier performs best?","What happens if I add another inspection station?","Are operators following the standard process?","What does production cost?"];
function conf(n,effect){return n>=30&&effect>=0.2?["High","ok"]:n>=10?["Medium","mid"]:["Low","bad"]}
async function answer(qs){
  const q=qs.toLowerCase(), k=A.k, ev=[], act=[]; let head="", links=[], cf=["Medium","mid"];
  const top=[...S.E].sort((a,b)=>b.total-a.total);
  if(/delay|late|slow|lead|why.*order/.test(q)){
    const loops=[...S.loops].sort((a,b)=>b.hours-a.hours), sup=A.suppliers, totalWait=top.reduce((a,e)=>a+e.total,0);
    head=`Orders take ${fmt(k.lead)} days on average and ${fmt(100-k.onTime,0)}% miss the assumed ${ASSUME.promiseDays}-day promise. The largest share of waiting time sits in ${top[0].from} → ${top[0].to}.`;
    ev.push(`${top[0].from} → ${top[0].to}: ${fmt(top[0].total,0)} h total (${fmt(100*top[0].total/totalWait,0)}% of all waiting), ${top[0].count} orders × ${fmt(top[0].mean)} h.`);
    ev.push(`${top[1].from} → ${top[1].to}: ${fmt(top[1].total,0)} h total.`);
    ev.push(`Unplanned loops cost ${fmt(loops.reduce((a,l)=>a+l.hours,0),0)} h; the largest is ${loops[0].name} (${fmt(loops[0].hours,0)} h, ${loops[0].orders} orders).`);
    if(sup.length>1)ev.push(`${sup.at(-1).name} delivers within 48 h only ${fmt(sup.at(-1).onTime,0)}% of the time vs ${fmt(sup[0].onTime,0)}% for ${sup[0].name}.`);
    act.push("Shorten the top waiting step first (material lead time: safety stock or a second supplier).","Cut quotation revisions with a standard costing template.","Use the What-if simulator to compare these fixes before investing.");
    links=["bottlenecks","suppliers","whatif"]; cf=conf(S.cases.length,top[0].total/totalWait);
  } else if(/machine|downtime|breakdown|lathe|grinder|mtbf|mttr/.test(q)){
    const m=[...A.machines].sort((a,b)=>b.downH-a.downH);
    head=m[0].breakdowns?`${m[0].name} causes the most downtime: ${fmt(m[0].downH,0)} h across ${m[0].breakdowns} breakdowns.`:"No machine breakdowns were recorded in the filtered data.";
    m.forEach(x=>ev.push(`${x.name}: ${x.breakdowns} breakdowns, downtime ${fmt(x.downH,0)} h, MTTR ${x.mttr?fmt(x.mttr)+" h":"—"}, utilisation ${fmt(x.util,0)}%.`));
    act.push(`Schedule preventive maintenance on ${m[0].name}.`,"Keep spares for the parts that fail most and log the failure cause on every breakdown.");
    links=["machines","whatif"]; cf=conf(m.reduce((a,x)=>a+x.breakdowns,0),m[0].downH/Math.max(1,m.reduce((a,x)=>a+x.downH,0)));
  } else if(/rework|scrap|quality|reject|false|defect|inspection fail/.test(q)){
    const g=[...A.gauges].sort((a,b)=>b.fp-a.fp)[0], warm=A.fpsWarm;
    head=`First-pass yield is ${fmt(k.fpy,0)}%. ${A.nFps} of ${A.nFails} inspection failures were good parts (false positives), and ${fmt(k.rework,1)}% of inspected orders needed rework.`;
    ev.push(`${g.g} produced ${g.fp} false positives (${fmt(g.fpShare,0)}% of its failures); its uncertainty ±${g.U.toFixed(4)} mm vs tolerance ±${TOL} mm.`);
    ev.push(`${warm} of ${A.nFps} false positives were measured on parts at 30 °C or warmer.`);
    ev.push(`Rework orders: ${fmt(k.rework,1)}% · scrap: ${fmt(k.scrap,1)}% of inspected orders.`);
    act.push("Replace vernier calipers with micrometers for ±0.020 mm features.","Add a cooling buffer before Final Inspection.","Route borderline readings to the CMM instead of rework (ApexMill guard band).");
    links=["qc","check","whatif"]; cf=conf(S.q.length,A.nFps/Math.max(1,A.nFails));
  } else if(/supplier|vendor|material|deliver/.test(q)){
    const s=A.suppliers;
    head=s.length?`${s[0].name} performs best: ${fmt(s[0].onTime,0)}% of deliveries within 48 h, ${fmt(s[0].avgDel)} h on average.`:"No supplier data in the filtered log.";
    s.forEach(x=>ev.push(`${x.name}: ${x.n} deliveries, ${fmt(x.onTime,0)}% within 48 h, avg ${fmt(x.avgDel)} h, ${x.rej} rejected batches, order lead ${fmt(x.lead)} d.`));
    if(s.length>1)act.push(`Shift volume towards ${s[0].name} or set a delivery SLA with ${s.at(-1).name}.`);
    links=["suppliers","bottlenecks"]; cf=conf(s.reduce((a,x)=>a+x.n,0),s.length>1?(s[0].onTime-s.at(-1).onTime)/100:0);
  } else if(/inspection station|inspection bench|cmm|what if|what happens|add another/.test(q)){
    if(!lastP){head="The what-if simulation needs the simulated factory. Load a scenario first.";links=["whatif"];cf=["Low","bad"]}
    else{const w=await api("/api/whatif",{levers:["qwait"]}),a=w.base,b=w.proposed;
      head=`Simulated prediction: a second inspection bench changes average lead time from ${fmt(a.lead)} to ${fmt(b.lead)} days and orders within the promise from ${fmt(a.ontime,0)}% to ${fmt(b.ontime,0)}%.`;
      ev.push(`Baseline and proposal use the same ${lastP.n} simulated orders and random draws; only the inspection queue is halved.`,`Queue before Final Inspection drops by about half in the model (gamma-distributed wait, mean 12 h → 6 h).`);
      act.push("Compare with cheaper fixes (micrometers, cooling buffer) in the What-if simulator before buying a CMM.");
      links=["whatif"]; cf=["Medium","mid"]}
  } else if(/operator|follow|standard|conform|skip|bypass/.test(q)){
    const sk=S.cases.filter(c=>c.dev.includes("SKIPPED")).length, fit=S.cases.filter(c=>c.fits).length;
    head=`${fmt(100*fit/S.cases.length,0)}% of orders follow the designed process exactly. ${sk} orders skipped Final Inspection.`;
    const cnt={};for(const c of S.cases)for(const d of c.dev.split(", "))if(d!=="Follows expected process")cnt[d]=(cnt[d]||0)+1;
    Object.entries(cnt).sort((a,b)=>b[1]-a[1]).slice(0,4).forEach(([d,n])=>ev.push(`${d}: ${n} orders`));
    act.push("Make Final Inspection a hard gate before Packing.","Review rushed (expedited) orders, which account for the skipped inspections.");
    links=["conformance","variants"]; cf=conf(S.cases.length,0.3);
  } else if(/cost|money|₹|rupee|expens/.test(q)){
    head=`Estimated production cost for the filtered orders is ${inr(k.cost)} (${inr(k.cost/S.cases.length)} per order), using the assumed rates.`;
    ev.push(DEF.cost,`Late-delivery penalty share: ${inr(A.C.reduce((a,c)=>a+c.late*ASSUME.latePenaltyPerDay,0))}.`);
    act.push("Replace the assumed rates with your factory's real machine-hour rates for real figures.");
    links=["overview","whatif"]; cf=["Low","bad"];
  } else { return `<div class="ans"><p>I can answer questions about delays, machines and downtime, rework and quality, suppliers, adding an inspection station, process conformance and cost. Try one of the suggestions above.</p></div>`}
  return `<div class="ans"><div class="ah"><b>${esc(head)}</b><span class="pill ${cf[1]}">Confidence: ${cf[0]}</span></div>
  <span class="small">Evidence from the loaded data</span><ul>${ev.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>
  ${act.length?`<span class="small">Recommended actions</span><ul>${act.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`:""}
  <div class="links">${links.map(l=>`<a class="btn alt" href="#${l}">${esc(TABS.find(t=>t[0]===l)[1])} →</a>`).join("")}</div></div>`;
}

// ---------- what-if ----------
let leverOn=new Set(["qwait","cal","cool"]);
function whatif(){
  const M=$("main");
  if(!lastP){M.innerHTML='<div class="empty">The what-if simulator runs on the simulated factory model. Press <b>New scenario</b> to load it. (Imported logs cannot be re-simulated.)</div>';return}
  const base=lastP;
  M.innerHTML=`<div class="banner">Simulated predictions from the factory model · not measured results · costs use the assumptions on the Data page</div>
  <div class="g two"><div class="card"><h3>Process changes <span>tick to test</span></h3><div class="levers">${LEVERS.map(l=>`<label class="lever"><input type="checkbox" data-k="${l.k}" ${leverOn.has(l.k)?"checked":""}><span><b>${l.t}</b><small>${l.d} · invest ${inr(ASSUME.invest[l.k])}</small></span></label>`).join("")}</div><p class="note">Both runs use the same ${base.n} orders and the same random draws per order (common random numbers), so differences come from your changes.</p></div>
  <div class="card"><h3>Baseline vs proposed <span>simulated</span></h3><div id="wiK"></div>${can("save_scenario")?`<form id="svF" class="ask" style="margin-top:12px"><input id="svN" maxlength="80" placeholder="Name this scenario, e.g. Cheap quality fixes" aria-label="Scenario name"><button class="btn alt">Save scenario</button></form>`:'<p class="note">Only a manager can save scenarios.</p>'}</div></div>
  <div class="g two" style="margin-top:16px"><div class="card"><h3>Each change on its own <span>days saved per order</span></h3><div id="wiEach"></div></div>
  <div class="card"><h3>Hours lost in loops <span>baseline vs proposed</span></h3><div id="wiLoops"></div></div></div>
  <div class="card" style="margin-top:16px"><h3>Saved scenarios <span>stored on the server</span></h3><div id="svList"><p class="small">Loading…</p></div></div>`;
  const listSaved=async()=>{try{const L=await api("/api/scenarios");$("svList").innerHTML=L.length?`<div class="tbl"><table><thead><tr><th>Name</th><th>By</th><th>Changes</th><th>Lead time</th><th>On time</th><th>Investment</th><th>Saving/yr</th><th>Payback</th><th></th></tr></thead><tbody>${L.map(x=>`<tr><td><b>${esc(x.name)}</b><br><span class="small">seed ${x.params.seed} · ${new Date(x.ts*1000).toLocaleString()}</span></td><td>${esc(x.user)}</td><td style="font-size:12.5px">${x.levers.map(k=>esc((LEVERS.find(l=>l.k===k)||{t:k}).t)).join("<br>")||"none"}</td><td class="num">${fmt(x.summary.leadBase)} → ${fmt(x.summary.leadNew)} d</td><td class="num">${fmt(x.summary.onTimeBase,0)} → ${fmt(x.summary.onTimeNew,0)}%</td><td class="num">${inr(x.summary.invest)}</td><td class="num">${inr(Math.max(0,x.summary.savePerYear))}</td><td class="num">${x.summary.paybackMonths?fmt(x.summary.paybackMonths,1)+" mo":"—"}</td><td>${can("save_scenario")?`<button class="btn alt" data-del="${x.id}" style="min-height:34px">Delete</button>`:""}<button class="btn alt" data-load='${esc(JSON.stringify(x.levers))}' style="min-height:34px">Open</button></td></tr>`).join("")}</tbody></table></div>`:'<p class="small">No saved scenarios yet.</p>';
    $("svList").querySelectorAll("[data-del]").forEach(b=>b.onclick=async()=>{await api("/api/scenarios/"+b.dataset.del,undefined,"DELETE");listSaved()});
    $("svList").querySelectorAll("[data-load]").forEach(b=>b.onclick=()=>{leverOn=new Set(JSON.parse(b.dataset.load));M.querySelectorAll(".lever input").forEach(cb=>cb.checked=leverOn.has(cb.dataset.k));draw()})}catch(e){$("svList").innerHTML=`<p class="err">${esc(e.message)}</p>`}};
  listSaved();
  const svF=$("svF"); if(svF)svF.addEventListener("submit",async e=>{e.preventDefault();const n=$("svN").value.trim();if(!n){$("svN").focus();return}
    try{await api("/api/scenarios",{name:n,levers:[...leverOn]});$("svN").value="";listSaved()}catch(err){flash(err.message)}});
  const draw=async()=>{
    let W; $("wiK").classList.add("busy");
    try{W=await api("/api/whatif",{levers:[...leverOn]})}catch(e){$("wiK").innerHTML=`<p class="err">${esc(e.message)}</p>`;return}finally{$("wiK").classList.remove("busy")}
    const Ab=W.base, B=W.proposed, inv=W.invest, save=W.savePerYear, pay=W.paybackMonths, roi=W.roi;
    const row=(l,a,b,f,lowGood=true)=>{const better=lowGood?b<a:b>a, same=Math.abs(b-a)<1e-9;return `<div class="cmp"><span>${l}</span><b>${f(a)}</b><span class="arr">→</span><b class="${same?"":better?"up":"down"}">${f(b)}</b></div>`};
    $("wiK").innerHTML=`<div class="cmps">${row("Average lead time",Ab.lead,B.lead,x=>fmt(x)+" d")}${row("Slowest 10% of orders",Ab.p90,B.p90,x=>fmt(x)+" d")}${row("On-time delivery",Ab.ontime,B.ontime,x=>Math.round(x)+"%",false)}${row("Hours lost in loops",Ab.loops,B.loops,x=>fmt(x,0)+" h")}${row("Hours lost to false positives",Ab.fp,B.fp,x=>fmt(x,0)+" h")}${row("Orders with rework",Ab.rework,B.rework,x=>x)}${row("Orders with scrap",Ab.scrap,B.scrap,x=>x)}${row("Estimated cost of these orders",Ab.cost,B.cost,inr)}</div>
    <div class="roi"><div><span>Time saved</span><b>${fmt(Math.max(0,Ab.lead-B.lead))} d/order</b></div><div><span>Cost saving / year</span><b>${inr(Math.max(0,save))}</b></div><div><span>Investment</span><b>${inr(inv)}</b></div><div><span>Payback</span><b>${pay?fmt(pay,1)+" months":"—"}</b></div><div><span>1-year ROI</span><b>${roi===null?"—":fmt(roi,0)+"%"}</b></div></div>
    <p class="note">Saving counts only processing hours at assumed rates, scrap material and late-delivery penalties; queue time is not charged as cost. Throughput is set by customer demand in this model (${fmt(Ab.thru,1)} orders/week in both runs); capacity gains appear as shorter lead times. Yearly saving = cost difference × 365 ÷ ${fmt(Ab.spanD,0)}-day log period.</p>`;
    const each=W.each;
    $("wiEach").innerHTML=barList(each,x=>x.t,x=>Math.max(0,x.v),x=>(x.v>=0?"−":"+")+fmt(Math.abs(x.v),2)+" d",x=>x===each[0]);
    const rows=Ab.loopRows.map(r=>({name:r.name,a:r.hours,b:(B.loopRows.find(x=>x.name===r.name)||{hours:0}).hours})), mx=Math.max(...rows.map(r=>Math.max(r.a,r.b)),1);
    $("wiLoops").innerHTML=`<div class="bars">${rows.map(r=>`<div class="bar2"><span>${esc(r.name)}</span><span class="t"><i style="width:${(100*r.a/mx).toFixed(1)}%"></i><i class="b" style="width:${(100*r.b/mx).toFixed(1)}%"></i></span><span class="n">${fmt(r.a,0)} → ${fmt(r.b,0)} h</span></div>`).join("")}</div><div class="legend" style="margin-top:10px"><span><i style="background:var(--ink)"></i>Baseline</span><span><i style="background:var(--green)"></i>Proposed</span></div>`;
  };
  M.querySelectorAll(".lever input").forEach(cb=>cb.addEventListener("change",()=>{cb.checked?leverOn.add(cb.dataset.k):leverOn.delete(cb.dataset.k);draw()}));
  draw();
}

// ---------- data import ----------
let IMP=null;
function dataPage(){
  const M=$("main");
  M.innerHTML=`<div class="g two"><div class="card"><h3>Import an event log <span>CSV</span></h3>
  ${can("import")?`<label class="drop" for="file2"><b style="color:var(--ink)">Choose a CSV or Excel file</b><br>One row per event: an order ID, an activity name and a timestamp. Optional: start time, resource, supplier. Max 15 MB.<input type="file" id="file2" accept=".csv,.xlsx" hidden></label>`:'<p class="note">Your role can view data but not import files.</p>'}
  <p class="small" style="margin-top:10px"><a href="/api/sample.csv">Download a sample event log</a> (12 simulated orders with start and end times)</p>
  <div id="impBox" style="margin-top:14px"></div></div>
  <div class="card"><h3>Current data source</h3><p style="margin-top:0"><b>${esc(SRC)}</b>${S?` · ${S.cases.length} orders, ${S.nEvents.toLocaleString()} events, ${S.q.length} inspection readings${S.lifecycle?" · start and end times":" · one timestamp per event"}`:""}</p>
  <h3>Cost and planning assumptions <span>fictional inputs</span></h3><div class="steps">
  <div><span>Promised delivery after PO</span><b>${ASSUME.promiseDays} days</b></div><div><span>Available machine hours per day</span><b>${ASSUME.workHoursPerDay} h</b></div>
  <div><span>CNC lathe rate</span><b>₹${ASSUME.rate.CNC}/h</b></div><div><span>Grinder rate</span><b>₹${ASSUME.rate.Grinder}/h</b></div><div><span>QC bench rate</span><b>₹${ASSUME.rate.QC}/h</b></div>
  <div><span>Material per batch</span><b>₹${ASSUME.materialPerBatch.toLocaleString("en-IN")}</b></div><div><span>Late penalty per day</span><b>₹${ASSUME.latePenaltyPerDay.toLocaleString("en-IN")}</b></div>
  ${Object.entries(ASSUME.invest).map(([k,v])=>`<div><span>Investment: ${esc((LEVERS.find(l=>l.k===k)||{t:k}).t)}</span><b>${inr(v)}</b></div>`).join("")}</div>
  <p class="note">These numbers are placeholders for a demo. Replace them with your factory's figures before using any cost, ROI or payback result.</p></div></div>`;
  const f2=$("file2"); if(f2)f2.addEventListener("change",e=>uploadFile(e.target.files[0]));
  if(IMP)mapping();
}
async function uploadFile(f){
  if(!f)return; const box=$("impBox"); if(box)box.innerHTML='<p class="small">Uploading and reading…</p>';
  const fd=new FormData(); fd.append("file",f);
  try{const j=await api("/api/upload",fd); IMP={name:j.name,header:j.header,preview:j.preview,nrows:j.nrows,map:j.mapping,report:j.report}; if(tab!=="data")go("data"); else mapping()}
  catch(e){if(box)box.innerHTML=`<p class="err">${esc(e.message)}</p>`; else flash(e.message)}
}
function mapping(){
  const h=IMP.header, v=IMP.report, labels=CFG.fields;
  const sel=(k,req)=>`<label>${esc(labels[k])}${req?" *":""}<select data-m="${k}"><option value="-1">— not in file —</option>${h.map((c,i)=>`<option value="${i}"${IMP.map[k]===i?" selected":""}>${esc(c)}</option>`).join("")}</select></label>`;
  $("impBox").innerHTML=`<p class="small">File: <b>${esc(IMP.name)}</b> · ${IMP.nrows} data rows · checked on the server · your original file is not changed</p>
  <div class="form">${sel("case",1)}${sel("act",1)}${sel("ts",1)}${sel("start")}${sel("res")}${sel("sup")}</div>
  <div class="vrep">${v.msgs.map(m=>`<div class="${m[0]}">${esc(m[1])}</div>`).join("")}</div>
  <h3 style="margin-top:14px">Preview <span>first 8 rows</span></h3><div class="tbl" style="max-height:260px"><table><thead><tr>${h.map(c=>`<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${IMP.preview.map(r=>`<tr>${h.map((_,i)=>`<td>${esc(r[i]??"")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
  <button class="btn mint" id="doImp" style="margin-top:12px" ${v.ok?"":"disabled"}>Import ${v.good} valid events${v.bad?" (skip "+v.bad+" invalid)":""}</button>`;
  document.querySelectorAll("[data-m]").forEach(s=>s.addEventListener("change",async()=>{IMP.map[s.dataset.m]=+s.value;try{IMP.report=await api("/api/import",{mapping:IMP.map});mapping()}catch(e){flash(e.message)}}));
  $("doImp").addEventListener("click",async()=>{try{await api("/api/import",{mapping:IMP.map,commit:true});IMP=null;F={sup:"",mach:"",op:"",status:"",from:"",to:""};await applyFilters();go("overview")}catch(e){flash(e.message)}});
}
// ---------- render ----------
function render(){
  stopAnim(); document.querySelectorAll(".tip").forEach(t=>t.remove());
  const M=$("main"), T=TABS.find(t=>t[0]===tab); $("title").textContent=T[1]; $("sub").textContent=T[2];
  if(tab==="data"){dataPage();return}
  if(tab==="check"){checkPage();return}
  if(tab==="gepa"){gepaPage();return}
  if(tab==="whatif"){whatif();return}
  if(tab==="admin"){adminPage();return}
  if(!S){M.innerHTML=(FULL&&T[3]?filterBar():"")+'<div class="empty">No orders match these filters. Clear a filter to see data again.</div>';if(FULL)bindFilters();return}
  const k=A.k, fb=filterBar(); let h="";
  if(tab==="overview"){
    const fitPct=Math.round(100*S.cases.filter(c=>c.fits).length/S.cases.length);
    h=`<div class="kpis">${kpi("Total orders",k.orders,S.nEvents.toLocaleString()+" events","","orders")}${kpi("Throughput",fmt(k.throughput,1)+"/wk","orders dispatched per week","","throughput")}${kpi("Avg lead time",fmt(k.lead)+" d",delta(k.h1.lead,k.h2.lead,true,x=>fmt(x)+" d"),"","lead")}${kpi("On-time delivery",fmt(k.onTime,0)+"%",delta(k.h1.onTime,k.h2.onTime,false,x=>fmt(x,0)+" pts"),k.onTime<80?"warn":"hot","onTime")}${kpi("Machine utilisation",fmt(k.util,0)+"%","CNC lathes + grinder","","util")}${kpi("First-pass yield",fmt(k.fpy,0)+"%",delta(k.h1.fpy,k.h2.fpy,false,x=>fmt(x,0)+" pts"),"","fpy")}
    ${kpi("Rework",fmt(k.rework,1)+"%","of inspected orders","","rework")}${kpi("Scrap",fmt(k.scrap,1)+"%","of inspected orders","","scrap")}${kpi("Quality rejection rate",fmt(k.reject,0)+"%",k.fp+" were good parts","warn","reject")}${kpi("Total production delay",fmt(k.delay,0)+" d",k.late+" late orders",k.delay?"warn":"","delay")}${kpi("Est. production cost",inr(k.cost),"assumed rates","","cost")}</div>
    <div class="g hero" style="margin-top:16px"><div class="card"><h3>Live process <span>every dot is an order · click a step for details</span></h3>${mapControls()}<div class="mapwrap" id="mapbox"><div class="empty">Mining the process…</div></div><div id="mapDetail" class="detail"><p class="small">Click any step or arrow on the map to see its metrics.</p></div></div>
      <div class="g" style="align-content:start"><div class="card"><h3>Process health</h3><div class="ring">${ring(fitPct,"Orders following the designed process")}<div><b>${fitPct}% of orders follow the designed process</b><p class="note">Fitness ${(S.cases.reduce((a,c)=>a+c.fitness,0)/S.cases.length).toFixed(3)} · ${S.V.length} paths · ${S.cases.length-S.cases.filter(c=>c.fits).length} deviated</p></div></div></div>
      <div class="card"><h3>What to fix first</h3><div class="issues">${issues().map(i=>`<a class="issue" href="#${i.link}"><span class="sev" style="background:${i.sev}"></span><div><b>${esc(i.t)}</b><span>${esc(i.d)}</span></div><div class="big">${esc(i.big)}</div></a>`).join("")}</div></div></div></div>
    <div class="g two" style="margin-top:16px"><div class="card"><h3>Lead-time trend <span>by RFQ week</span></h3>${trend()}</div><div class="card"><h3>Time lost in unplanned loops <span>hours</span></h3>${barList(S.loops,x=>x.name,x=>x.hours,x=>fmt(x.hours,0)+" h",x=>x.name.startsWith("False"))}</div></div>`;
  }
  if(tab==="assistant"){
    const ai=CFG.ai.configured;
    h=(ai?`<div class="banner">Connected to ${esc(CFG.ai.provider)} · model <b>${esc(CFG.ai.model)}</b>. The AI can only read the loaded data through tools; each answer lists the tools it used. Data is ${RAW.sim?"simulated":"imported"}.</div>`
      :`<div class="banner" style="background:#ffe3a3;color:#4a3200">AI not connected: the server has no GEMINI_API_KEY. The questions below give rule-based answers (no AI) until a key is added.</div>`)+
    `<div class="card"><form id="askF" class="ask"><input id="askI" maxlength="1000" placeholder="${ai?"Ask anything about this factory's data":"Pick a question below (rule-based)"}" aria-label="Question"><button class="btn">Ask</button>${ai?'<button class="btn alt" type="button" id="clrChat">Clear chat</button>':""}</form>
    <div class="chips">${QUESTIONS.map(x=>`<button class="chip2" type="button">${esc(x)}</button>`).join("")}</div><div id="ansBox" class="chat"></div></div>`;
  }
  if(tab==="map"){
    h=`<div class="card">${mapControls()}<div class="mapbar"><label>Hide paths taken by fewer than <b id="mcv">1</b> orders <input type="range" id="mc" min="1" max="30" value="1"></label></div><div class="g mapgrid"><div class="mapwrap big" id="mapbox"><div class="empty">Drawing…</div></div><div id="mapDetail" class="detail side"><p class="small">Click any step or arrow to see frequency, waiting times, predecessors, successors and the slowest orders.</p></div></div>
    <p class="note">Arrow label = orders · average wait. Thicker = more orders. Grey, orange, red = short, medium, long wait. Pink = unplanned steps.</p></div>
    <div class="card" style="margin-top:16px"><h3>Activity frequency</h3>${barList(Object.entries(S.cases.flatMap(c=>c.acts).reduce((o,a)=>(o[a]=(o[a]||0)+1,o),{})).map(([a,n])=>({a,n})).sort((x,y)=>y.n-x.n),x=>x.a,x=>x.n,x=>x.n,x=>UNPLANNED.has(x.a))}<p class="note">Green = unplanned activities.</p></div>`;
  }
  if(tab==="bottlenecks"){
    const top=[...S.E].sort((a,b)=>b.total-a.total).slice(0,10);
    h=`<div class="card"><h3>Top transitions by total waiting time <span>orders × average wait</span></h3>${barList(top,x=>x.from+" → "+x.to,x=>x.total,x=>fmt(x.total,0)+" h",x=>x===top[0])}</div>
    <div class="card" style="margin-top:16px"><h3>Time before each activity <span>${S.lifecycle?"waiting vs processing":"one timestamp per event: waiting and processing cannot be separated"}</span></h3>
    ${S.lifecycle?barList([...S.W].sort((a,b)=>b.meanWait*b.n-a.meanWait*a.n).slice(0,8),x=>x.act,x=>x.meanWait*x.n,x=>fmt(x.meanWait*x.n,0)+" h waiting",(x,i)=>false):""}
    <div class="tbl"><table><thead><tr><th>Activity</th><th>Times</th><th>Avg gap h</th>${S.lifecycle?"<th>Avg waiting h</th><th>Avg processing h</th>":""}<th>Max gap h</th></tr></thead><tbody>${S.W.map(w=>`<tr><td>${esc(w.act)}</td><td class="num">${w.n}</td><td class="num">${fmt(w.mean)}</td>${S.lifecycle?`<td class="num">${fmt(w.meanWait)}</td><td class="num">${fmt(w.meanProc)}</td>`:""}<td class="num">${fmt(w.max)}</td></tr>`).join("")}</tbody></table></div>
    <p class="note">${S.lifecycle?"Waiting = previous step's end → this step's start (queues, supplier lead time, customer approval). Processing = this step's start → end. The simulator records customer, supplier, scheduling and pickup steps as instant milestones, so their whole gap counts as waiting.":"Add a start-time column when importing to separate waiting from processing."}</p></div>`;
  }
  if(tab==="machines"){
    const m=A.machines;
    h=!m.length?'<div class="empty">No machine resources in this log. Map a resource column on the Data page.</div>':`<div class="kpis">${kpi("Avg utilisation",fmt(k.util,0)+"%","","","util")}${kpi("Breakdowns",m.reduce((a,x)=>a+x.breakdowns,0))}${kpi("Downtime",fmt(m.reduce((a,x)=>a+x.downH,0),0)+" h","breakdown + repair","warn")}${kpi("Machines",m.length)}</div>
    <div class="g two" style="margin-top:16px"><div class="card"><h3>Utilisation <span>production h ÷ available h</span></h3>${barList(m,x=>x.name,x=>x.util,x=>fmt(x.util,0)+"%")}</div><div class="card"><h3>Downtime <span>hours</span></h3>${barList(m,x=>x.name,x=>x.downH,x=>fmt(x.downH,0)+" h",x=>x.downH===Math.max(...m.map(y=>y.downH))&&x.downH>0)}</div></div>
    <div class="card" style="margin-top:16px"><h3>Machine table</h3><div class="tbl"><table><thead><tr><th>Machine</th><th>Orders</th><th>Production h</th><th>Utilisation</th><th>Breakdowns</th><th>Downtime h</th><th>MTBF h</th><th>MTTR h</th><th>Capacity used</th></tr></thead><tbody>${m.map(x=>`<tr><td><b>${esc(x.name)}</b></td><td class="num">${x.jobs}</td><td class="num">${fmt(x.busy,0)}</td><td class="num">${fmt(x.util,0)}%</td><td class="num">${x.breakdowns}</td><td class="num">${fmt(x.downH,0)}</td><td class="num">${x.mtbf?fmt(x.mtbf,0):"—"}</td><td class="num">${x.mttr?fmt(x.mttr):"—"}</td><td class="num">${fmt(x.perWeek,1)} orders/wk</td></tr>`).join("")}</tbody></table></div>
    <p class="note">MTBF = production hours ÷ breakdowns. MTTR = mean hours from Machine Breakdown to Machine Repaired. Available time = ${fmt(k.spanD,0)} days × ${ASSUME.workHoursPerDay} h.</p></div>`;
  }
  if(tab==="suppliers"){
    const s=A.suppliers;
    h=!s.length?'<div class="empty">No material deliveries found (needs Material Ordered and Material Received events).</div>':`<div class="g two"><div class="card"><h3>Delivered within 48 h <span>delivery reliability</span></h3>${barList(s,x=>x.name,x=>x.onTime,x=>fmt(x.onTime,0)+"%",(x)=>x===s[0])}</div><div class="card"><h3>Average material delivery time <span>hours</span></h3>${barList(s,x=>x.name,x=>x.avgDel,x=>fmt(x.avgDel)+" h")}</div></div>
    <div class="card" style="margin-top:16px"><h3>Supplier comparison</h3><div class="tbl"><table><thead><tr><th>Supplier</th><th>Deliveries</th><th>Within 48 h</th><th>Late</th><th>Avg delivery h</th><th>Rejected batches</th><th>Order lead time</th></tr></thead><tbody>${s.map(x=>`<tr><td><b>${esc(x.name)}</b></td><td class="num">${x.n}</td><td class="num">${fmt(x.onTime,0)}%</td><td class="num">${x.late}</td><td class="num">${fmt(x.avgDel)}</td><td class="num">${x.rej}</td><td class="num">${fmt(x.lead)} d</td></tr>`).join("")}</tbody></table></div><p class="note">Delivery time = Material Ordered → first Material Received. Late = more than 48 h.</p></div>`;
  }
  if(tab==="qc"){
    if(!S.q.length){h='<div class="empty">This log has no inspection readings. Load a simulated scenario, or test a single reading in Check a part.</div>'}
    else{const g=r=>r.truth==="GOOD_PART",b=r=>r.truth==="TRUE_DEFECT",q=S.q;
    const nv={fp:q.filter(r=>r.naive==="FAIL"&&g(r)).length,c:q.filter(r=>r.naive==="FAIL"&&b(r)).length,m:q.filter(r=>r.naive==="PASS"&&b(r)).length};
    const ax={fp:q.filter(r=>r.label==="TRUE_DEFECT"&&g(r)).length,c:q.filter(r=>r.label!=="PASS"&&b(r)).length,m:q.filter(r=>r.label==="PASS"&&b(r)).length,re:q.filter(r=>r.label==="REMEASURE_CMM").length};
    h=`<div class="kpis">${kpi("First-pass yield",fmt(k.fpy,0)+"%","","hot","fpy")}${kpi("Inspection readings",q.length)}${kpi("Rejection rate",fmt(k.reject,0)+"%","","warn","reject")}${kpi("Rework",fmt(k.rework,1)+"%","","","rework")}${kpi("Scrap",fmt(k.scrap,1)+"%","","","scrap")}</div>
    <div class="g two" style="margin-top:16px"><div class="card"><h3>Plain tolerance check <span>|measured − 25.000| &gt; 0.020 → FAIL</span></h3><div class="kpis sm">${kpi("Good parts failed",nv.fp,"false positives","warn")}${kpi("Defects caught",nv.c)}${kpi("Defects missed",nv.m,"",nv.m?"warn":"")}</div></div>
    <div class="card" style="border-color:var(--green)"><h3>ApexMill classifier <span>thermal correction + guard band + note</span></h3><div class="kpis sm">${kpi("Good parts failed",ax.fp,"false positives","hot")}${kpi("Defects caught",ax.c)}${kpi("Defects missed",ax.m)}${kpi("CMM re-checks",ax.re)}</div></div></div>
    <div class="card" style="margin-top:16px"><h3>Gauge performance <span>measurement capability</span></h3><div class="tbl"><table><thead><tr><th>Gauge</th><th>Readings</th><th>Failures</th><th>False positives</th><th>Share of its failures</th><th>Uncertainty U (k=2)</th><th>Tolerance ÷ uncertainty</th></tr></thead><tbody>${A.gauges.map(x=>`<tr><td><b>${esc(x.g)}</b></td><td class="num">${x.n}</td><td class="num">${x.fail}</td><td class="num">${x.fp}</td><td class="num">${fmt(x.fpShare,0)}%</td><td class="num">±${x.U.toFixed(4)} mm</td><td class="num">${fmt(x.ratio,1)}${x.ratio<4?' <span class="pill bad">not capable</span>':' <span class="pill ok">capable</span>'}</td></tr>`).join("")}</tbody></table></div>
    <p class="note">Tolerance ÷ uncertainty = 0.040 mm ÷ (2U). A common rule of thumb asks for 4 or more. Uncertainty combines gauge error and ±1 °C temperature uncertainty (steel, α = 11.5×10⁻⁶/°C).</p></div>
    <div class="card" style="margin-top:16px"><h3>Every reading by gauge</h3><svg class="strip" id="strip" role="img" aria-label="Measured deviation by gauge"></svg><div class="legend"><span><i style="background:#1fae63"></i>Good part</span><span><i style="background:#d6312a"></i>Real defect</span><span>Dashed = ±0.020 mm</span></div></div>
    <div class="card" style="margin-top:16px"><h3>All inspections <span><input id="qs" placeholder="Search order, gauge, note…" class="search"></span></h3><div class="tbl"><table><thead><tr><th>Order</th><th>Gauge</th><th>°C</th><th>Measured</th><th>Plain</th><th>ApexMill</th><th>Truth</th><th>Reason</th><th>Engineer review</th></tr></thead><tbody id="qtb">${qRows(q)}</tbody></table></div></div>`}
  }
  if(tab==="conformance"){
    const cnt={};for(const c of S.cases)for(const d of c.dev.split(", "))if(d!=="Follows expected process")cnt[d]=(cnt[d]||0)+1;
    const devs=Object.entries(cnt).map(([d,n])=>({d,n})).sort((a,b)=>b.n-a.n), bad=S.cases.filter(c=>!c.fits).sort((a,b)=>a.fitness-b.fitness), fit=S.cases.length-bad.length;
    h=`<div class="kpis">${kpi("Fully conforming",Math.round(100*fit/S.cases.length)+"%",fit+" orders","hot")}${kpi("Average fitness",(S.cases.reduce((a,c)=>a+c.fitness,0)/S.cases.length).toFixed(3))}${kpi("Non-conforming",bad.length,"","warn")}${kpi("Skipped inspection",S.cases.filter(c=>c.dev.includes("SKIPPED")).length,"hard violation","warn")}</div>
    <div class="g two" style="margin-top:16px"><div class="card"><h3>Deviation types</h3>${barList(devs,x=>x.d,x=>x.n,x=>x.n,x=>x.d.startsWith("False"))}<p class="note">Fitness = matched steps ÷ (matched + missing + ½ extra), from aligning each order with the designed process.</p></div>
    <div class="card"><h3>PM4Py cross-check <span>token-based replay</span></h3><div id="pm4"><p class="small">Running PM4Py…</p></div></div><div class="card"><h3>Non-conforming orders</h3><div class="tbl"><table><thead><tr><th>Order</th><th>Fitness</th><th>Missing</th><th>Extra</th><th>Why</th></tr></thead><tbody>${bad.map(c=>`<tr><td><a href="#orders" data-o="${esc(c.id)}">${esc(c.id)}</a></td><td class="num">${c.fitness}</td><td class="num">${c.missing}</td><td class="num">${c.extra}</td><td>${esc(c.dev)}</td></tr>`).join("")}</tbody></table></div></div></div>`;
  }
  if(tab==="variants"){
    h=`<div class="card"><h3>${S.V.length} paths through the factory <span>top 12</span></h3>${barList(S.V.slice(0,12).map((v,i)=>({...v,i})),x=>"Variant "+(x.i+1)+" · "+x.steps+" steps",x=>x.n,x=>x.n+" orders",x=>x.i===0)}</div>
    <div class="card" style="margin-top:16px"><h3>Paths in detail</h3><div class="tbl"><table><thead><tr><th>#</th><th>Orders</th><th>Share</th><th>Path</th></tr></thead><tbody>${S.V.slice(0,40).map((v,i)=>`<tr><td>${i+1}</td><td class="num">${v.n}</td><td class="num">${(100*v.n/S.cases.length).toFixed(1)}%</td><td style="font-size:12.5px">${v.v.split(" → ").map(a=>UNPLANNED.has(a)?`<b style="color:var(--red)">${esc(a)}</b>`:esc(a)).join(" → ")}</td></tr>`).join("")}</tbody></table></div></div>`;
  }
  if(tab==="orders"){
    const sorted=[...A.C].sort((a,b)=>(b.late-a.late)||(a.fitness-b.fitness)||a.id.localeCompare(b.id));
    h=`<div class="card"><div class="form" style="grid-template-columns:minmax(0,1fr) minmax(0,2fr)"><label>Search<input id="osq" placeholder="Order ID, e.g. ORD-1042"></label><label>Order (latest and worst first)<select id="os">${sorted.map(c=>`<option value="${esc(c.id)}">${esc(c.id)} · ${c.onTime===false?"late "+fmt(c.late)+" d · ":""}${esc(c.dev)}</option>`).join("")}</select></label></div></div><div id="ov" style="margin-top:16px"></div>`;
  }
  M.innerHTML=(T[3]?fb:"")+h; bindFilters();
  M.querySelectorAll("a[data-o]").forEach(a=>a.addEventListener("click",()=>{pendingOrder=a.dataset.o}));
  if(tab==="overview")drawMap("mapbox",Math.max(1,Math.round(S.cases.length/60)),true);
  if(tab==="map"){$("mc").addEventListener("input",e=>{$("mcv").textContent=e.target.value});$("mc").addEventListener("change",e=>drawMap("mapbox",+e.target.value,true));drawMap("mapbox",1,true);
    $("mapDetail").addEventListener("click",e=>{const a=e.target.closest("a[data-o]");if(a)pendingOrder=a.dataset.o})}
  if(tab==="overview")$("mapDetail").addEventListener("click",e=>{const a=e.target.closest("a[data-o]");if(a)pendingOrder=a.dataset.o});
  if(tab==="qc"&&S.q.length){drawStrip();$("qs").addEventListener("input",e=>{const s=e.target.value.toLowerCase();$("qtb").innerHTML=qRows(S.q.filter(r=>(r.case+" "+r.gauge+" "+r.note+" "+r.label).toLowerCase().includes(s)))})}
  if(tab==="assistant")bindAssistant(M);
  if(tab==="orders")ordersBind();
  if(tab==="conformance")loadPm4py();
  if(tab==="qc"&&S.q.length)bindReviews(M);
}
const qRows=q=>q.map(r=>`<tr><td>${esc(r.case)}</td><td>${esc(r.gauge)}</td><td class="num">${r.temp}</td><td class="num">${r.meas.toFixed(4)}</td><td>${pill(r.naive)}</td><td>${pill(r.label)}</td><td>${pill(r.truth)}</td><td style="font-size:12.5px">${esc(r.why)}<br><span style="color:var(--mute)">Note: ${esc(r.note)}</span></td><td>${revCell(r)}</td></tr>`).join("")||'<tr><td colspan="9">No matching readings.</td></tr>';
const REVL={AGREE:"Agreed",OVERRIDE_GOOD:"Overridden: good part",OVERRIDE_DEFECT:"Overridden: defect"};
function revCell(r){const k=r.case+"#"+r.attempt, x=REV[k];
  if(r.label==="PASS"&&r.naive==="PASS")return '<span class="small">—</span>';
  const done=x?`<span class="pill ${x.decision==="AGREE"?"ok":"mid"}">${esc(REVL[x.decision])}</span><br><span class="small">${esc(x.user)}</span>`:'<span class="small">Not reviewed</span>';
  if(!can("review_qc"))return done;
  return done+`<br><select class="revsel" data-rk="${esc(k)}" aria-label="Review ${esc(k)}"><option value="">Review…</option><option value="AGREE">Agree with ApexMill</option><option value="OVERRIDE_GOOD">Override: good part</option><option value="OVERRIDE_DEFECT">Override: defect</option></select>`}
function bindReviews(M){M.addEventListener("change",async e=>{const s=e.target.closest(".revsel");if(!s||!s.value)return;const [c,a]=s.dataset.rk.split("#");
  try{await api("/api/qc/review",{case:c,attempt:+a,decision:s.value});REV[s.dataset.rk]={decision:s.value,user:ME.user};s.parentElement.innerHTML=revCell(S.q.find(r=>r.case===c&&r.attempt===+a))}catch(err){flash(err.message)}})}
function ordersBind(){
  const show=id=>{const c=A.C.find(x=>x.id===id);if(!c)return;const t0=c.events[0].ts, span=Math.max(c.events.at(-1).ts-t0,1), qi=S.q.filter(r=>r.case===id), dd=t=>t?new Date(t).toLocaleDateString(undefined,{day:"numeric",month:"short"}):"—";
    $("ov").innerHTML=`<div class="kpis">${kpi("Stage",esc(c.stage))}${kpi("Lead time",fmt(c.lead)+" d")}${kpi("Promised by",dd(c.promised),"PO + "+ASSUME.promiseDays+" days")}${kpi(c.onTime===false?"Late by":"Delivery",c.onTime===false?fmt(c.late)+" d":c.onTime?"On time":"—","",c.onTime===false?"warn":"hot")}${kpi("Fitness",c.fitness,c.fits?"follows process":"deviates")}${kpi("Est. cost",inr(c.cost),"assumed rates","","cost")}</div>
    <div class="card" style="margin-top:16px"><h3>${esc(c.dev)} <span>${esc(c.sup)} · ${esc(c.lathe)}</span></h3><div class="tl">${c.events.map((e,i)=>{const nx=c.events[i+1]?.ts??e.ts;return `<div class="r${UNPLANNED.has(e.act)?" x":""}"><span>${esc(e.act)}<small> · ${esc(e.res||"")} · ${new Date(e.ts).toLocaleString(undefined,{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"})}</small></span><span class="t"><i style="left:${(100*(e.ts-t0)/span).toFixed(2)}%;width:${(100*(nx-e.ts)/span).toFixed(2)}%"></i></span></div>`}).join("")}</div></div>
    ${qi.length?`<div class="card" style="margin-top:16px"><h3>Inspections</h3><div class="tbl"><table><thead><tr><th>#</th><th>Gauge</th><th>°C</th><th>Measured</th><th>Plain</th><th>ApexMill</th><th>Reason</th></tr></thead><tbody>${qi.map(r=>`<tr><td>${r.attempt}</td><td>${esc(r.gauge)}</td><td class="num">${r.temp}</td><td class="num">${r.meas.toFixed(4)}</td><td>${pill(r.naive)}</td><td>${pill(r.label)}</td><td style="font-size:12.5px">${esc(r.why)}</td></tr>`).join("")}</tbody></table></div></div>`:""}`};
  $("os").addEventListener("change",e=>show(e.target.value));
  $("osq").addEventListener("input",e=>{const s=e.target.value.trim().toUpperCase();const o=[...$("os").options].find(x=>x.value.includes(s));if(s&&o){$("os").value=o.value;show(o.value)}});
  const pick0=pendingOrder&&A.C.some(c=>c.id===pendingOrder)?pendingOrder:$("os").value; pendingOrder=null; $("os").value=pick0; show(pick0);
}
function checkPage(){
  $("main").innerHTML=`<div class="g two"><div class="card"><h3>Inspection reading <span>shaft Ø25.000 ± 0.020 mm</span></h3>
  <form class="form" id="cf"><label>Gauge<select id="cg">${Object.keys(GAUGE).map(g=>`<option>${g}</option>`).join("")}</select></label>
  <label>Part temperature (°C)<input id="ct" type="number" step="0.5" min="-10" max="80" value="33" required></label>
  <label>Measured diameter (mm)<input id="cm" type="number" step="0.0001" min="24" max="26" value="25.0235" required></label>
  <label style="grid-column:1/-1">Inspector's note<textarea id="cn" rows="3">Checked right after grinding, part warm to touch. Small burr on the edge where I measured.</textarea></label>
  <div style="grid-column:1/-1;display:flex;gap:8px;flex-wrap:wrap"><button class="btn" type="submit">Classify</button><button class="btn alt" type="button" id="ex1">Warm + burr</button><button class="btn alt" type="button" id="ex2">Real defect</button><button class="btn alt" type="button" id="ex3">Clean pass</button></div></form><p id="cerr" class="err"></p></div>
  <div class="card" id="cv"></div></div>`;
  const go2=async()=>{const t=+$("ct").value,m=+$("cm").value;$("cerr").textContent="";
    if(!isFinite(t)||!isFinite(m)||$("ct").value===""||$("cm").value===""||m<24||m>26||t<-10||t>80){$("cerr").textContent="Enter a temperature between −10 and 80 °C and a diameter between 24 and 26 mm.";return}
    let r; try{r=await api("/api/qc/check",{gauge:$("cg").value,temp:t,meas:m,note:$("cn").value})}catch(e){$("cerr").textContent=e.message;return}
    const bg=r.label==="PASS"?"var(--mint)":r.label==="REMEASURE_CMM"?"#ffe3a3":"#ffd0cb", head=r.label==="PASS"?"Good part":r.label==="REMEASURE_CMM"?"Re-check on CMM":"Real defect";
    $("cv").innerHTML=`<div class="verdict" style="background:${bg}"><span style="font-size:13px">ApexMill verdict · plain check said ${r.naive}</span><h2>${head}</h2><p style="margin:0">${esc(r.why)}</p></div>
    <div class="steps"><div><span>Measured deviation</span><b>${((m-NOM)>=0?"+":"")+(m-NOM).toFixed(4)} mm</b></div><div><span>Thermal expansion at ${t} °C</span><b>${(r.th>=0?"+":"")+r.th.toFixed(4)} mm</b></div><div><span>Temperature-corrected deviation</span><b>${(r.dev>=0?"+":"")+r.dev.toFixed(4)} mm</b></div><div><span>Measurement uncertainty (k = 2)</span><b>±${r.U.toFixed(4)} mm</b></div><div><span>Guard-band zone</span><b>${esc(r.zone)}</b></div><div><span>Doubt words in note</span><b>${esc(r.fp.join(", ")||"none")}</b></div><div><span>Defect words in note</span><b>${esc(r.de.join(", ")||"none")}</b></div></div>`};
  $("cf").addEventListener("submit",e=>{e.preventDefault();go2()});
  const ex=(g,t,m,n)=>{$("cg").value=g;$("ct").value=t;$("cm").value=m;$("cn").value=n;go2()};
  $("ex1").addEventListener("click",()=>ex("Vernier caliper",33,25.0235,"Checked right after grinding, part warm to touch. Small burr on the edge where I measured."));
  $("ex2").addEventListener("click",()=>ex("Micrometer",25,25.0312,"Same reading at 3 positions, clearly out. Grinding wheel looked worn."));
  $("ex3").addEventListener("click",()=>ex("CMM",20,25.0061,"Nothing unusual."));go2();
}
async function gepaPage(){
  const M=$("main"); M.innerHTML='<div class="empty">Loading GEPA status…</div>';
  let g; try{g=await api("/api/gepa")}catch(e){M.innerHTML=`<div class="empty">${esc(e.message)}</div>`;return}
  const r=g.result, pct=x=>fmt(100*x,0)+"%";
  const status=g.running?`<div class="banner">GEPA is running on the server now. This page refreshes every 10 seconds.</div>`
    :r?`<div class="banner">Last completed run: ${esc(r.completed_at)} · model ${esc(r.model)} · ${r.n_test} held-out test readings (simulated data)</div>`
    :`<div class="banner" style="background:#ffe3a3;color:#4a3200">Not run yet · no accuracy numbers exist until a run completes${g.configured?"":" · the server has no GEMINI_API_KEY, so it cannot run"}</div>`;
  const runBtn=can("gepa")?`<button class="btn mint" id="gRun" ${g.running||!g.configured?"disabled":""}>${g.running?"Running…":"Run GEPA now"}</button><p class="note">Uses about 200–300 Gemini calls and takes roughly 10–30 minutes on the free tier.</p>`:'<p class="note">Only a manager can start a GEPA run.</p>';
  M.innerHTML=status+`<div class="g two"><div class="card"><h3>Results <span>${r?"recorded":"none yet"}</span></h3>${r?`<div class="kpis sm">${kpi("Rule-based guard band",pct(r.rule_based_test_accuracy),"no LLM")}${kpi("LLM before GEPA",pct(r.baseline_test_accuracy),"original prompt")}${kpi("LLM after GEPA",pct(r.gepa_test_accuracy),"optimised prompt","hot")}</div>
    <p class="note">${esc(r.data)} · train ${r.n_train} / val ${r.n_val} / test ${r.n_test} · budget ${r.max_metric_calls} metric calls · ${r.minutes} min. Small test set: treat differences of a few points as noise.</p>
    <h3 style="margin-top:14px">Optimised instructions</h3><pre class="code">${esc(r.optimised_instructions||"(unchanged)")}</pre>`:'<p class="small">No completed run is recorded on this server.</p>'}
    ${runBtn}${g.log?`<h3 style="margin-top:14px">Run log</h3><pre class="code" style="max-height:220px">${esc(g.log)}</pre>`:""}</div>
  <div class="card"><h3>How the layer works</h3><p style="margin-top:0">The guard band handles what numbers can prove. An LLM classifier also <b>reads the inspector's note</b> and labels each failed or borderline reading <b>TRUE_DEFECT</b> or <b>FALSE_POSITIVE</b>. <b>GEPA</b> (DSPy) rewrites that classifier's prompt using <i>written</i> feedback on its mistakes.</p>
  <div class="flow"><div><b>1</b>Run the classifier on a few readings</div><div><b>2</b>Collect mistakes with text feedback</div><div><b>3</b>A reflection LLM rewrites the prompt</div><div><b>4</b>Keep the best prompts (Pareto front)</div><div><b>5</b>Repeat until the budget runs out</div></div>
  <p class="note">Neither the guard band nor the LLM is a validated metrology system; they decide when a part should be re-checked.</p></div></div>`;
  const b=$("gRun"); if(b)b.onclick=async()=>{b.disabled=true;try{await api("/api/gepa/run",{});gepaPage()}catch(e){flash(e.message);b.disabled=false}};
  if(g.running)setTimeout(()=>{if(tab==="gepa")gepaPage()},10000);
}
function drawStrip(){
  const svg=$("strip"); if(!svg)return;
  const paint=()=>{const w=svg.clientWidth||800,h=320,pad=56,gs=Object.keys(GAUGE),lim=0.05;
    const y=v=>h/2-(Math.max(-lim,Math.min(lim,v))/lim)*(h/2-28), cw=(w-pad)/gs.length;
    let o="";for(const v of [TOL,-TOL])o+=`<line x1="${pad}" x2="${w}" y1="${y(v)}" y2="${y(v)}" stroke="currentColor" stroke-dasharray="6 5" opacity=".55"/><text x="6" y="${y(v)+4}" font-size="12" fill="currentColor" opacity=".7">${v>0?"+":"−"}0.020</text>`;
    o+=`<line x1="${pad}" x2="${w}" y1="${y(0)}" y2="${y(0)}" stroke="currentColor" opacity=".12"/>`;
    gs.forEach((g,i)=>{const cx=pad+cw*(i+.5),sw=Math.min(160,cw*.7);o+=`<text x="${cx}" y="${h-6}" text-anchor="middle" font-size="13" font-weight="600" fill="currentColor">${g}</text>`;
      S.q.filter(r=>r.gauge===g).forEach((r,k)=>{const jx=cx-sw/2+((k*53)%100)/100*sw;o+=`<circle cx="${jx.toFixed(1)}" cy="${y(r.dev).toFixed(1)}" r="5" fill="${r.truth==="GOOD_PART"?"#1fae63":"#d6312a"}" fill-opacity=".8" stroke="var(--panel)"><title>${esc(r.case)}: ${r.meas} mm at ${r.temp} °C · ${r.truth}</title></circle>`})});
    svg.setAttribute("viewBox",`0 0 ${w} ${h}`);svg.innerHTML=o};
  new ResizeObserver(paint).observe(svg);paint();
}

// ---------- Apex Intelligence ----------
function msgHTML(m){
  if(m.role==="user")return `<div class="msg u">${esc(m.text)}</div>`;
  const tools=(m.tools||[]).map(t=>`<span title="${esc(JSON.stringify(t.args))}">${t.ok?"✓":"✗"} ${esc(t.name)}</span>`).join("");
  return `<div class="msg m">${esc(m.text)}${tools?`<div class="tools"><span style="border:0;padding-left:0">Tools used:</span>${tools}</div>`:'<div class="tools"><span>No tools used: answer not grounded in data</span></div>'}${m.usage?`<div class="small" style="margin-top:6px">${m.note?esc(m.note)+" · ":""}${esc(m.model)} · ${m.usage.input+m.usage.output} tokens · ${m.usage.seconds}s</div>`:""}</div>`;
}
async function bindAssistant(M){
  const box=$("ansBox"), ai=CFG.ai.configured;
  if(ai){try{const h=await api("/api/copilot/history");box.innerHTML=h.map(msgHTML).join("")}catch{}}
  const ask=async x=>{
    if(!ai){$("askI").value=x;box.innerHTML=`<div class="small">Rule-based answer (no AI)</div>`+await answer(x);return}
    $("askI").value="";box.insertAdjacentHTML("beforeend",`<div class="msg u">${esc(x)}</div><div class="msg m" id="pending">Thinking… the AI is reading the data through tools.</div>`);
    const btns=M.querySelectorAll("#askF button,.chip2");btns.forEach(b=>b.disabled=true);
    try{const out=await api("/api/copilot",{message:x});$("pending").outerHTML=msgHTML({role:"model",...out})}
    catch(e){$("pending").outerHTML=`<div class="msg err">${esc(e.message)}</div>`}
    finally{btns.forEach(b=>b.disabled=false)}
  };
  $("askF").addEventListener("submit",e=>{e.preventDefault();const v=$("askI").value.trim();if(v)ask(v)});
  M.querySelectorAll(".chip2").forEach(b=>b.addEventListener("click",()=>ask(b.textContent)));
  const c=$("clrChat");if(c)c.onclick=async()=>{await api("/api/copilot/history",undefined,"DELETE");box.innerHTML=""};
}
async function loadPm4py(){
  const box=$("pm4");if(!box)return;
  try{const r=await api("/api/pm4py");if(!$("pm4"))return;
    box.innerHTML=r.ok?`<div class="kpis sm">${kpi("Fitness vs designed process",fmt(r.designed.logFitness,3),fmt(r.designed.pctFitTraces,0)+"% of orders fit")}${kpi("Fitness vs discovered model",fmt(r.discovered.logFitness,3),fmt(r.discovered.pctFitTraces,0)+"% fit · "+r.discovered.transitions+" transitions")}</div><p class="note">Computed by PM4Py ${esc(r.pm4pyVersion)} on all ${r.cases} orders of the loaded dataset (filters not applied). Designed process = the 15-step sequence; discovered model = Inductive Miner, noise threshold 0.2.</p>`
      :`<p class="err">PM4Py could not run: ${esc(r.error)}</p>`}
  catch(e){box.innerHTML=`<p class="err">${esc(e.message)}</p>`}
}
async function adminPage(){
  const M=$("main"); if(!can("admin")){M.innerHTML='<div class="empty">Only a manager can see this page.</div>';return}
  let d; try{d=await api("/api/admin")}catch(e){M.innerHTML=`<div class="empty">${esc(e.message)}</div>`;return}
  M.innerHTML=`<div class="g two"><div class="card"><h3>AI model <span>${esc(CFG.ai.provider)}</span></h3><p style="margin-top:0">Status: <b>${CFG.ai.configured?"connected (key stored on the server)":"not connected: set GEMINI_API_KEY on the server"}</b></p>
  <form class="form" id="mf" style="grid-template-columns:1fr auto"><label>Model<select id="msel">${CFG.ai.models.map(m=>`<option${m===CFG.ai.model?" selected":""}>${esc(m)}</option>`).join("")}</select></label><button class="btn" style="align-self:end">Save</button></form>
  <h3 style="margin-top:16px">AI usage</h3>${d.usage.length?`<div class="tbl"><table><thead><tr><th>Model</th><th>Calls</th><th>OK</th><th>Input tokens</th><th>Output tokens</th><th>Avg s</th></tr></thead><tbody>${d.usage.map(u=>`<tr><td>${esc(u.model)}</td><td class="num">${u.calls}</td><td class="num">${u.ok}</td><td class="num">${(u.input||0).toLocaleString()}</td><td class="num">${(u.output||0).toLocaleString()}</td><td class="num">${fmt(u.avg_s||0)}</td></tr>`).join("")}</tbody></table></div>`:'<p class="small">No AI calls yet.</p>'}
  <p class="note">Usage, chats, reviews and saved scenarios live in a SQLite file on the server. On a free host this file is reset when the server restarts.</p></div>
  <div class="card"><h3>Activity log <span>last 100</span></h3><div class="tbl" style="max-height:520px"><table><thead><tr><th>When</th><th>User</th><th>Action</th><th>Detail</th></tr></thead><tbody>${d.audit.map(a=>`<tr><td class="small">${new Date(a.ts*1000).toLocaleString()}</td><td>${esc(a.user)} <span class="small">${esc(a.role)}</span></td><td>${esc(a.action)}</td><td style="font-size:12.5px">${esc(a.detail)}</td></tr>`).join("")}</tbody></table></div></div></div>`;
  $("mf").addEventListener("submit",async e=>{e.preventDefault();try{await api("/api/settings/model",{model:$("msel").value});CFG=await api("/api/config");adminPage()}catch(err){flash(err.message)}});
}

// ---------- login + boot ----------
const DEMO=[["manager","manager123","Plant manager","everything, incl. saving scenarios, GEPA and the activity log"],["quality","quality123","Quality engineer","review QC verdicts, import data, what-if"],["operator","operator123","Operator","view dashboards, check a part, ask the AI"]];
function showLogin(){
  $("login").hidden=false;
  $("demoUsers").innerHTML='<span class="small">Demo accounts (fictional) · click to fill in</span>'+DEMO.map(([u,p,r,d])=>`<button type="button" data-u="${u}" data-p="${p}"><span><b>${r}</b><br><small>${d}</small></span><small>${u} / ${p}</small></button>`).join("");
  $("demoUsers").querySelectorAll("button").forEach(b=>b.onclick=()=>{$("lu").value=b.dataset.u;$("lp").value=b.dataset.p;$("lu").focus()});
}
$("lf").addEventListener("submit",async e=>{e.preventDefault();$("lerr").textContent="";
  try{await api("/api/login",{user:$("lu").value,password:$("lp").value});$("lp").value="";await boot()}catch(err){$("lerr").textContent=err.message}});
$("logout").addEventListener("click",async()=>{await api("/api/logout",{});location.hash="";location.reload()});
async function boot(){
  try{ME=await api("/api/me")}catch{return}
  if(!ME.user){ME=null;showLogin();return}
  $("login").hidden=true;
  CFG=await api("/api/config"); ASSUME=CFG.assume; LEVERS=CFG.levers; GAUGE=CFG.gauges; buildDEF();
  $("who").innerHTML=`${esc(ME.name)} <span class="role">${esc(ME.role)}</span>`;
  drawNav(); for(const b of $("nav").children)b.setAttribute("aria-current",b.dataset.t===tab);
  await applyFilters();
}
boot();
