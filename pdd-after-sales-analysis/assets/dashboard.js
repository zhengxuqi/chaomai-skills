'use strict';
const $=s=>document.querySelector(s);
const report=JSON.parse($('#report').textContent);
const fmt=n=>Number(n).toLocaleString('zh-CN'), pct=(x,y)=>y?(100*x/y).toFixed(1).replace(/\.0$/,'')+'%':'—';
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const short=(s,n=60)=>s&&s.length>n?s.slice(0,n)+'…':s||'';
const words=s=>String(s||'').split('\n').filter(Boolean);
const uniq=xs=>[...new Set(xs.filter(Boolean))];
function coverageNotice(product){
 const gaps=(product.notes||[]).filter(s=>/^(同期全店有|订单或售后采集未|\d+ 条消息关联缺少)/.test(s));
 return gaps.length?`<div class="scope-note"><b>统计范围</b> ${gaps.map(esc).join(' ')}</div>`:'';
}
const append=(m,k,x)=>{if(!m.has(k))m.set(k,[]);m.get(k).push(x)};
function countBy(rows,fn){
  const m=new Map();
  rows.forEach(r=>{const k=fn(r)||'未标明';m.set(k,(m.get(k)||0)+1)});
  return [...m].sort((a,b)=>b[1]-a[1]);
}
const paths={
 right:'M9 6l6 6-6 6',left:'M15 6l-6 6 6 6',down:'M6 9l6 6 6-6',close:'M6 6l12 12M18 6L6 18',
 print:'M6 9V3h12v6M6 17H3V9h18v8h-3M6 14h12v7H6zM17 12h1',
 date:'M3 5h18v16H3zM7 3v4m10-4v4M3 10h18M7 14h2m4 0h3m-9 3h2',
 box:'M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10m-4-17l9 5',
 file:'M6 3h12v18H6zM9 7h6m-6 5h6m-6 5h4',
 alert:'M12 3L2 21h20L12 3zm0 6v5m0 3v.1',chat:'M5 4h14a2 2 0 012 2v10a2 2 0 01-2 2h-9l-5 3v-3a2 2 0 01-2-2V6a2 2 0 012-2zM8 9h8m-8 4h5',
 copy:'M8 8h12v13H8zM4 16V3h12',search:'M17 10a7 7 0 11-14 0 7 7 0 1114 0zm-2 5l6 6',
 store:'M3 9l2-5h14l2 5a3 3 0 01-6 0 3 3 0 01-6 0 3 3 0 01-6 0zm2 3v9h14v-9M9 21v-6h6v6',
 hint:'M8 16c0-3-3-3-3-8a7 7 0 0114 0c0 5-3 5-3 8zM9 19h6m-5 3h4'
};
const ico=k=>`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
const dot=c=>`<i class="dot" style="--dot:${c}"></i>`;
const chip=(t,cls='')=>`<span class="pill ${cls}">${esc(t)}</span>`;
const risk=t=>!t?'':chip(t.length===1?t+' 级':t,t==='S'?'high':t==='A'||t==='待核实'?'warn':'');
const empty=t=>`<div class="empty">${esc(t)}</div>`;
const go=(t,page,f='',v='')=>`<button class="link" data-go="${page}" data-filter="${f}" data-v="${esc(v)}">${esc(t)}${ico('right')}</button>`;
const opts=xs=>xs.map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
const productName=d=>d.displayTitle||d.title||d.goods;
const compareState={sort:'rate',trend:'apps',expanded:false,reason:'shipped',search:'',scroll:0};
let controller;
function route(){
 const wasCompare=$('#comparison');
 if(wasCompare)compareState.scroll=window.scrollY;
 controller?.abort();
 controller=new AbortController();
 const signal=controller.signal;
 const listen=(node,type,fn,opts={})=>node.addEventListener(type,fn,{...opts,signal});
 $('#drawer').close();$('#drawer').innerHTML='';$('#tip')?.remove();
 $('#print').innerHTML=ico('print')+'打印报告';
 $('#print').onclick=()=>window.print();
 const params=new URLSearchParams(location.hash.slice(1));
 const product=report.products?.find(d=>d.goods===params.get('product'));
 if(report.products&&!product){showComparison(report,listen,compareState);return}
 mountProduct(product||report,params,listen,signal);
}
if(report.products){
 history.scrollRestoration='manual';
 window.addEventListener('hashchange',route);
}
route();

function mountProduct(D,params,listen,signal){
const apps=D.applications??[],hasApps=Array.isArray(D.applications);
const findSales=new Map(D.sales.map(r=>[r[0],r])),findOrders=new Map(D.orders.map(r=>[r[0],r]));
const issues=new Map(),chats=new Map(),appBySn=new Map(),chatBySn=new Map(),ordersByCid=new Map();
D.issues.forEach(r=>append(issues,r[1],r));
D.chat.forEach(r=>{
  append(chats,r[0],r);
  for(const sn of uniq([...words(r[5]),...words(r[11])])){
    if(!chatBySn.has(sn))chatBySn.set(sn,new Set());
    if(!ordersByCid.has(r[0]))ordersByCid.set(r[0],new Set());
    chatBySn.get(sn).add(r[0]);ordersByCid.get(r[0]).add(sn);
  }
});
apps.forEach(r=>append(appBySn,r[1],r));
const topics=D.topics.map(r=>[...r,r.slice(1).reduce((a,b)=>a+b,0)]).sort((a,b)=>b[4]-a[4]);
const issueDates=[...issues].map(([cid,rows])=>[cid,rows.map(r=>r[7].slice(0,10)).sort()[0]]);
const shownOrder=sn=>sn==='未匹配'?'未匹配订单':sn;
const flag=r=>r[3].endsWith('退款成功')?'退款成功':r[3].endsWith('关闭')?'已关闭':'其他状态';
const kind=r=>r[6]||'未标明',ship=r=>r[5]||'未标明',reason=r=>r[4]||'未标明';
const shippingGroup=r=>['已发货','已签收','已收货','部分发货'].includes(ship(r))?'已发货':ship(r);
const shipped=apps.filter(r=>shippingGroup(r)==='已发货');
let shippedOnly=false;
const high=D.sales.filter(r=>r[8]==='S'),confirmed=D.sales.filter(r=>issues.has(r[0])&&r[1]==='是').length;
const urgent=high.length?high:D.sales.filter(r=>r[8]==='A');
const priority=urgent.length?urgent:D.sales.filter(r=>r[1]==='待核实');
const colors=['#088b79','#5277ce','#e9a343','#9976cb','#54b7c5','#d47964','#73859c'];
const segColors=['#098978','#80cfbd','#f2c16e'];
const dates=(list,index)=>{let a='',b='';for(const r of list){const d=(r[index]||'').slice(0,10);if(d){if(!a||d<a)a=d;if(d>b)b=d}}return [a,b]};
const orderDates=dates(D.orders,3),chatDates=dates(D.chat,1),appDates=dates(apps,2);
const range=D.period||[...new Set([...orderDates,...chatDates,...appDates].filter(Boolean))].sort().filter((_,i,xs)=>!i||i===xs.length-1).join(' 至 ');
const coverage=D.coverage||[appDates[1]?'申请至 '+appDates[1]:'',chatDates[1]?'聊天至 '+chatDates[1]:''].filter(Boolean).join(' · ');
const tabs={overview:'运营概览',issues:'产品问题',...(hasApps?{apps:'售后申请'}:{}),sales:'售后跟进',orders:'订单明细',chat:'聊天记录',about:'统计口径'};
const main=$('#main'),modal=$('#drawer'),perPage=20;
let page='overview',filters={},offset=0,mixMode=hasApps?'types':'review',trendMode=apps.length?'apps':'feedback';
const title=D.displayTitle||D.title||'商品售后分析';
$('#footer').innerHTML=`<span>${esc(D.shop)} · ${esc(D.goods)} · 北京时间</span><span>内部资料，含完整订单号和脱敏聊天，请妥善保管</span>`;
const intro=()=>`<div class="intro"><div><h1 title="${esc(D.title)}">${esc(short(title,40))}</h1><div class="meta"><span class="inline">${ico('store')}${esc(D.shop)}</span><i class="sep"></i><button data-copy="${esc(D.goods)}" title="复制商品 ID">商品 ID ${esc(D.goods)} ${ico('copy')}</button></div></div>
  <div class="date"><div class="inline">${ico('date')} ${esc(range||'已入库记录')}</div><div class="sub">${esc(coverage||'按采集快照统计')}</div></div></div>`;
function kpi(label,val,unit,sub,icon,tint,tab,f='',v=''){
 return `<button class="card kpi ${tint==='red'?'danger':''}" data-go="${tab}" data-filter="${f}" data-v="${esc(v)}"><div class="klabel">${label}</div><span class="badge ${tint}">${ico(icon)}</span><div class="kval">${fmt(val)}<small>${unit}</small></div><div class="sub">${esc(sub)}</div></button>`;
}
function kpis(){
 return `<div class="kpis">${hasApps?
  kpi('售后申请',apps.length,'张','涉及 '+fmt(appBySn.size)+' 笔订单','file','','apps')+
  kpi('发货后申请',shipped.length,'张','占全部申请 '+pct(shipped.length,apps.length),'box','blue','apps','ship','已发货'):
  kpi('关联订单',D.orders.length,'笔',fmt(chatBySn.size)+' 笔有聊天记录','box','','orders')+
  kpi('售后复核',D.sales.length,'段',fmt(D.sales.filter(x=>x[1]==='待核实').length)+' 段需核实归属或进度','file','blue','sales')}
  ${kpi('产品问题反馈',issues.size,'段',fmt(confirmed)+' 段明确 · '+fmt(issues.size-confirmed)+' 段待核实','chat','gold','issues')}
  ${kpi(urgent.length?'优先复核':'待核实会话',priority.length,'段',high.length?'S 级安全线索 · 查看原话':urgent.length?'A 级异常 · 查看原话':'核对商品归属与处理进度','alert',urgent.length?'red':'','sales',urgent.length?'risk':priority.length?'flag':'',urgent.length?urgent[0][8]:'待核实')}</div>`;
}
function rankChart(full=false){
 const top=full?topics:topics.slice(0,6),max=top[0]?.[4]||1;
 return `<section class="card rankcard"><div class="rhead"><div><h2>产品问题排行</h2><div class="sub">按反馈会话数排序 · 同一会话可有多个问题</div></div>${full?go('查看明细','issues'):`<button class="link" data-ranks>全部 ${topics.length} 类 ${ico('right')}</button>`}</div>
 <div class="legend">${['单品有订单','多商品混聊有订单','仅消息'].map((v,i)=>`<span>${dot(segColors[i])}${v}</span>`).join('')}</div>
 <div class="bars">${top.map(([name,a,b,c,n])=>`<button class="rank" data-go="issues" data-filter="topic" data-v="${esc(name)}" title="${esc(name)} · 单品 ${a} · 混聊 ${b} · 仅消息 ${c}"><span class="name">${esc(name)}</span><span class="track">${[a,b,c].map((v,i)=>`<i class="fill" style="--width:${100*v/max}%;--dot:${segColors[i]}"></i>`).join('')}</span><b>${fmt(n)}</b><span class="small">${pct(n,issues.size)}</span></button>`).join('')||empty('未发现有买家文字证据的产品问题')}</div>
 <div class="chartfoot">占比按 ${fmt(issues.size)} 段产品反馈计算。点击条形查看证据和处理进度。</div></section>`;
}
const segments=(modes,active,action)=>`<div class="segment">${Object.entries(modes).map(([k,v])=>`<button class="${k===active?'on':''}" aria-pressed="${k===active}" data-${action}="${k}">${v}</button>`).join('')}</div>`;
function reviewKind(r){return issues.has(r[0])?'有产品反馈':r[1]==='待核实'?'其他待核实':'其他售后'}
function mixChart(){
 const config={
  types:['申请类型','type',kind,'按申请单去重，同一订单可能发起多次申请。'],
  states:['处理进度','status',flag,'按采集快照统计，其他状态不代表当前仍未处理。'],
  reasons:['申请原因','reason',reason,'按平台登记原因统计，申请原因不等同于质量检测结果。'],
  review:['会话构成','group',reviewKind,'尚无平台售后单明细。这里统计售后会话，每段只计一次。'],
  levels:['风险等级','risk',r=>r[8]||'未分级','按每段售后会话的最高风险等级统计。']
 };
 const modes=hasApps?{types:'类型',states:'进度',reasons:'原因'}:{review:'构成',levels:'等级',requests:'诉求'};
 if(mixMode==='requests'){
   const sorted=D.requests.map(r=>[r[0],r[1]+r[2]+r[3]]).sort((a,b)=>b[1]-a[1]);
   return `<div class="rhead"><h2>买家诉求排行</h2>${segments(modes,mixMode,'mix')}</div>
    <div class="bars">${sorted.slice(0,6).map(([k,n])=>`<div class="rank"><span class="name">${esc(k)}</span><div class="track"><i class="fill" style="--width:${100*n/sorted[0][1]}%;--dot:${colors[0]}"></i></div><b>${fmt(n)}</b><span class="small">段</span></div>`).join('')||empty('未发现明确的买家诉求')}</div>
    <div class="chartfoot">按聊天会话计数，一段会话可涉及多项诉求。全部分类见统计口径。</div>`;
 }
 const [label,key,fn,note]=config[mixMode],list=hasApps?(shippedOnly?shipped:apps):D.sales,total=list.length,target=hasApps?'apps':'sales';
 let parts=countBy(list,fn);
 if(parts.length>6)parts=[...parts.slice(0,5),['其余选项',parts.slice(5).reduce((x,y)=>x+y[1],0),true]];
 let start=0;
 const attrs=(k,i,other)=>`data-i="${i}" data-go="${target}" data-filter="${other?'others':key}" data-v="${esc(other?key:k)}"`;
 const circles=parts.map(([k,v,other],i)=>{
   const l=100*v/total,gap=parts.length>1?Math.min(.43,l*.2):0;
   const circle=`<circle ${attrs(k,i,other)} cx="60" cy="60" r="48" pathLength="100" stroke="${colors[i]}" stroke-dasharray="${l-gap} ${100-l+gap}" stroke-dashoffset="${-start}" stroke-width="16" fill="none"><title>${esc(k)} · ${v} · ${pct(v,total)}</title></circle>`;
   start+=l;return circle;
 }).join('');
 return `<div class="rhead"><div><h2>${hasApps?'售后申请分布':'售后会话分布'}</h2><div class="sub">${hasApps?'按售后单统计':'按售后会话统计'} · ${label}</div></div>${segments(modes,mixMode,'mix')}</div>
 <div class="donutbox"><div class="donut"><svg viewBox="0 0 120 120" role="img" aria-label="${label}环形图"><circle cx="60" cy="60" r="48" stroke="#eef2f6" stroke-width="16" fill="none"/>${circles}</svg>
 <div class="donutcenter"><strong>${fmt(total)}</strong><span class="small">${hasApps?'申请总数':'复核会话'}</span></div></div>
 <div>${parts.map(([k,v,other],i)=>`<button class="ringrow" ${attrs(k,i,other)}>${dot(colors[i])}<span>${esc(k)}</span><b>${fmt(v)}</b><span class="small">${pct(v,total)}</span></button>`).join('')||empty('暂无记录')}</div></div>
 <div class="chartfoot flex"><span>${note}</span>${hasApps&&shipped.length&&shipped.length<apps.length?`<label><input id="shipped" type="checkbox" ${shippedOnly?'checked':''}>仅看发货后</label>`:''}</div>`;
}
const topicFor=r=>(issues.get(r[0])||[]).map(i=>i[0]).join('、')||r[2];
const bestQuote=r=>((issues.get(r[0])||[]).find(q=>q[6]==='S')?.[3]||issues.get(r[0])?.[0][3]||r[4]||'').split('\n')[0].replace(/^(买家 |平台 |提醒 )?\d{4}-\d\d-\d\d \d\d:\d\d:\d\d /,'');
const pointDate=new Map(issueDates);
let trendRows=[];
function trend(){
 const isApp=trendMode==='apps',keys=isApp?apps.map(r=>r[2].slice(0,10)):issueDates.map(x=>x[1]);
 const periods=keys.filter(x=>/^\d{4}-\d\d-\d\d$/.test(x)).sort();
 if(!periods.length)return empty('暂无可绘制的日期记录');
 const st=periods[0],en=periods.at(-1),monthly=(Date.parse(en)-Date.parse(st))>86400000*60;
 const group=d=>d.slice(0,monthly?7:10),data=new Map();
 const a=new Date(st+'T00:00:00Z');
 if(monthly)a.setUTCDate(1);
 for(let j=0;j<1500&&group(a.toISOString())<=group(en);j++){
   data.set(group(a.toISOString()),[0,0]);
   if(monthly)a.setUTCMonth(a.getUTCMonth()+1);else a.setUTCDate(a.getUTCDate()+1);
 }
 keys.forEach((d,i)=>{
   const k=group(d);
   if(!data.has(k))data.set(k,[0,0]);
   data.get(k)[isApp?(shippingGroup(apps[i])==='已发货'?0:1):(findSales.get(issueDates[i][0])?.[1]==='是'?0:1)]++;
 });
 trendRows=[...data].sort((a,b)=>a[0].localeCompare(b[0]));
 const w=Math.max(270,Math.round($('#trend').clientWidth)),h=w<550?158:180,l=39,axis=h+12;
 const max=Math.max(...trendRows.map(([,v])=>v[0]+v[1])),step=Math.max(1,Math.ceil(max/4/(max>50?5:1))*(max>50?5:1));
 const dx=(w-l-15)/trendRows.length,bw=Math.min(42,dx*.64),dy=h/(step*4),stride=Math.max(1,Math.ceil(64/dx));
 const labels=isApp?['发货后申请','其他申请']:['单品明确','待核实'];
 const axes=Array.from({length:5},(_,i)=>`<path d="M${l} ${axis-i*h/4}H${w-5}" stroke="#e6ebef" stroke-dasharray="4 4"/><text x="${l-7}" y="${axis-i*h/4+4}" text-anchor="end">${fmt(i*step)}</text>`).join('');
 const bars=trendRows.map(([d,[x,y]],i)=>{
   const mid=l+(i+.5)*dx,top=axis-(x+y)*dy;
   return `<rect x="${mid-bw/2}" y="${axis-x*dy}" width="${bw}" height="${x*dy}" rx="1.8" fill="${colors[0]}"/><rect x="${mid-bw/2}" y="${top}" width="${bw}" height="${y*dy}" rx="1.8" fill="${isApp?'#93afe7':'#edbc64'}"/>
    ${i%stride===0?`<text x="${mid}" y="${axis+21}" text-anchor="middle">${esc(monthly?d:d.slice(5))}</text>`:''}
    <rect class="hovercol" x="${mid-dx/2}" y="8" width="${dx}" height="${h+5}" data-go="${isApp?'apps':'issues'}" data-filter="time" data-v="${esc(d)}" data-tip="${esc(d)}　共 ${x+y}${isApp?' 张':' 段'}&#10;${labels[0]} ${x}　${labels[1]} ${y}"/>`;
 }).join('');
 return `<svg class="plot" viewBox="0 0 ${w} ${h+45}" role="img" aria-label="${monthly?'每月':'每日'}${isApp?'售后申请量':'问题会话量'}">${axes}${bars}</svg>
 <div class="legend"><span>${dot(colors[0])}${labels[0]}</span><span>${dot(isApp?'#93afe7':'#edbc64')}${labels[1]}</span>${isApp?'按申请时间统计':'同一会话按首次产品反馈日期统计'}，无记录日期可能漏采。</div>`;
}
function trendCard(){
 return `<div class="rhead"><div><h2>售后趋势</h2><div class="sub">${trendMode==='apps'?'售后申请量（张）':'产品问题反馈（段）'} · 点击日期对应的柱形筛选明细</div></div>${hasApps?segments({apps:'售后申请',feedback:'问题反馈'},trendMode,'trend'):''}</div><div id="trend"></div>`;
}
function cleanNote(s){
 return String(s).replaceAll('F、L 列','中的两组关联号').replace(/订单明细 M 至 S 列/g,'订单详情').replace(/订单明细的 M 至 S 列/g,'订单详情').replace('上方订单统计','订单关联统计').replace(/上表仅计/g,'订单关联统计仅计').replace('售后分析按等级筛选','售后跟进中按等级筛选');
}
function noteList(rows){
 return rows.map((s,j)=>`<div class="note"><b>${j+1}</b><span>${esc(cleanNote(s))}</span></div>`).join('');
}
function focusPanel(){
 const items=priority;
 const actions=(D.findings||[]).filter(s=>/建议|优先|先看|跟进|核对|排查|改进|注意|复查|回访/.test(s));
 const topActions=actions.length?actions.slice(0,4):uniq(topics.slice(0,3).map(t=>D.issues.find(i=>i[0]===t[0])?.[4]));
 return `<div class="bottom"><section class="card"><div class="rhead"><h2>${urgent.length?'优先复核':'待核实会话'} · ${items.length} 段</h2>${go('全部跟进','sales',urgent.length?'risk':'flag',urgent.length?urgent[0][8]:'待核实')}</div>
 ${items.slice(0,5).map(r=>`<button class="focusrow" data-case="${esc(r[0])}">${risk(r[8]||'待核实')}<div><strong>${esc(short(topicFor(r),22))}</strong><p>${esc(bestQuote(r))}</p></div><div class="right small">${esc(r[0])}　›</div></button>`).join('')||empty('未发现需要优先核查的线索')}
 <div class="sub">风险等级依据聊天内容判读，实际原因需另行核实。</div></section>
 <section class="card"><div class="rhead"><h2>运营跟进建议</h2>${go('全部结论','about')}</div>${noteList(topActions)||empty('暂无可确认的产品建议')}</section></div>`;
}
function overview(){
 const highlights=(D.findings||[]).find(s=>s.length<=125&&/建议|优先改|优先解决/.test(s));
 const summary=highlights?`<div class="summary-line">${ico('hint')}<strong>运营重点</strong><p>${esc(cleanNote(highlights))}</p></div>`:'';
 return kpis()+summary+coverageNotice(D)+`<div class="grid">${rankChart()}<section class="card mixcard" id="mix">${mixChart()}</section></div>
 <section class="card trend" id="trendcard">${trendCard()}</section>${focusPanel()}`;
}
function tableView(title,fields,rows){
 if(!rows?.length)return '';
 return `<section class="card"><div class="rhead"><h2>${esc(title)}</h2></div><div class="metaBox"><table><thead><tr>${fields.map(t=>`<th>${esc(t)}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(v=>`<td>${esc(typeof v==='number'?fmt(v):v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`;
}
function about(){
 const all=D.notes||[],findings=D.findings||[],other=all.filter(n=>!findings.includes(n));
 const seg=['有订单单品','有订单混聊','仅消息','合计'];
 const grouped=(name,rows)=>tableView(name+'（会话数）',['分类',...seg],rows.map(r=>[...r,r[1]+r[2]+r[3]]));
 const afHead=['分组','申请单','订单','退款成功','关闭','其他状态','期前订单'];
 return `<div class="reportlist"><section class="card"><h2>报告结论</h2><div class="sub">${esc(D.title)} · ${esc(range)}</div>
 ${noteList(findings)||noteList(['同一会话可能涉及多个问题或多笔订单，各分类不可相加作为总会话数。'])}</section>
 ${tableView('平台售后申请（张）',afHead,D.platformSummary)}
 ${tableView('已发货申请原因（张）',afHead,D.reasonSummary)}
 ${tableView('订单关联统计',['范围','订单','有聊天订单','会话','直接关联消息','售后会话','待核实会话'],D.summary)}
 <div class="bottom">${tableView('订单状态快照'+(D.platformSummary?' · 期内下单':''),['状态','订单数'],D.status)}${tableView('复核项目',['项目','数量'],D.info)}</div>
 ${grouped('产品反馈',D.topics)}${grouped('买家诉求',D.requests)}${grouped('平台节点',D.events)}
 <section class="card"><h2>口径与数据缺口</h2>${noteList(other)}<p>统计来自本次导出快照，无实时更新。售后单、订单及会话的统计单位不同。反馈待核实项含混聊、无匹配订单或证据不足的情形。</p></section></div>`;
}
const db={apps,issues:D.issues,sales:D.sales,orders:D.orders,chat:D.chat};
const scope=r=>r[2]==='未匹配'?'仅消息':r[5].endsWith('混聊')?'有订单混聊':'有订单单品';
const specs={
 apps:{type:['申请类型',kind],ship:['发货状态',shippingGroup],status:['处理进度',flag],reason:['申请原因',reason]},
 sales:{risk:['风险等级',r=>r[8]||'未分级'],flag:['会话结论',r=>r[1]],group:['会话构成',reviewKind]},
 issues:{topic:['产品问题',r=>r[0]],scope:['订单关联',scope],risk:['风险等级',r=>r[6]],flag:['会话结论',r=>findSales.get(r[1])?.[1]]},
 orders:{state:['订单状态',r=>r[4]],chat:['聊天关联',r=>r[6]?'有聊天':'无聊天'],...(hasApps?{after:['申请记录',r=>appBySn.has(r[0])?'有申请':'无申请']}: {})},
 chat:{role:['消息方向',r=>r[2]],flag:['售后标记',r=>r[7]],link:['关联范围',r=>r[10]]}
};
const queryHints={issues:'搜索问题、买家原话、会话或订单号',sales:'搜索订单号、会话、处理方案',apps:'搜索订单号、售后单号、原因或状态',orders:'搜索完整订单号、规格或状态',chat:'搜索聊天原话、会话或订单号'};
const explanations={issues:'每行对应一段会话的一类问题，点击查看买家原话和聊天上下文。',sales:'含实际反馈、售后诉求、平台节点和待核实线索。点击会话查看处理进度。',apps:'每行一张平台售后申请，同一订单可能有多张。点击查看对应订单与聊天。',orders:'按订单号去重。订单与售后状态来自不同采集时间，点击查看详情。',chat:'按会话保留上下文，已过滤常见个人信息。点击查看完整对话。'};
function filterView(){
 const extra=filters.time?`日期 ${esc(filters.time)}`:filters.others?'其余选项':'';
 return `<section class="card filters"><div class="rhead"><h2>${tabs[page]} <span class="small" id="count"></span></h2>${extra?chip(extra):''}</div><p class="sub">${explanations[page]}</p>
  <div class="filterbar"><label class="search">${ico('search')}<input type="search" autocomplete="off" id="query" placeholder="${queryHints[page]}" aria-label="关键字" value="${esc(filters.query||'')}"></label>
  ${Object.entries(specs[page]).map(([key,[label,fn]])=>{
   const values=page==='issues'&&key==='topic'?topics.map(r=>r[0]):uniq(db[page].map(fn));
   return `<select data-field="${key}" aria-label="${label}"><option value="">全部${label}</option>${values.map(v=>`<option value="${esc(v)}" ${filters[key]===v?'selected':''}>${esc(v.length===1&&key==='risk'?v+' 级':v)}</option>`).join('')}</select>`
  }).join('')}<button class="outline" data-go="${page}">重置</button></div></section><section class="card results" id="results"></section>`;
}
let results=[];
function filterRows(){
 const list=db[page],q=filters.query?.toLowerCase().trim();
 const test=Object.entries(specs[page]).filter(([k])=>filters[k]);
 const special=filters.others,read=special?specs[page][special][1]:null;
 const skip=read?new Set(countBy(page==='apps'&&shippedOnly?shipped:list,read).slice(0,5).map(x=>x[0])):null;
 results=list.filter(row=>{
  if(filters.time&&!(page==='issues'?pointDate.get(row[1]):row[2])?.startsWith(filters.time))return false;
  if(skip&&skip.has(read(row)))return false;
  if(test.some(([key,[,fn]])=>fn(row)!==filters[key]))return false;
  return !q||row.some(v=>String(v??'').toLowerCase().includes(q));
 });
 offset=0;showResults();
}
function resultRow(row,i){
 const r=row,txt=(a,b)=>`<strong>${esc(a)}</strong><span class="small truncate">${esc(b)}</span>`;
 let x,y,z;
 if(page==='issues'){
   x=txt(r[0],r[1]+' · '+r[7].slice(0,16));y=txt(short(r[3].replace(/^\S+ \S+ /,''),95),shownOrder(r[2]));z=risk(r[6])+`<span class="small">${esc(r[5])}</span>`;
 }else if(page==='sales'){
   x=txt(r[0]+' · '+short(topicFor(r),21),shownOrder(r[3]));y=txt(short(bestQuote(r),85),r[5]);z=chip(r[1]==='是'?'已识别':'待核实',r[1]==='是'?'ok':'warn')+' '+risk(r[8])+`<span class="small">${esc(r[10])}</span>`;
 }else if(page==='orders'){
   x=txt(r[0],r[3]);y=txt(r[4],r[11]||r[2]);z=txt(r[5]==null?'金额未知':'¥ '+Number(r[5]).toFixed(2),r[6]+' 条关联消息'+(hasApps?' · '+(appBySn.get(r[0])?.length||0)+' 张申请':''));
 }else if(page==='apps'){
   x=txt(r[1],r[2]);y=txt(r[4]||'原因未注明',r[3]);z=chip(ship(r),r[5]==='已发货'?'ok':'')+`<span class="small">售后单 ${esc(r[0])}</span>`;
 }else{
   x=txt(r[0]+' · '+r[2],r[1]);y=txt(short(r[4],120),r[5]||r[11]);z=txt(r[10],r[7]==='是'?'售后会话':r[7]==='待核实'?'待核实':'');
 }
 return `<button class="trow" data-row="${i}"><div>${x}</div><div>${y}</div><div class="tright">${z}</div>${ico('right')}</button>`;
}
function showResults(){
 const n=results.length;
 const detail=page==='issues'?' · '+fmt(new Set(results.map(x=>x[1])).size)+' 段会话':page==='apps'?' · '+fmt(new Set(results.map(x=>x[1])).size)+' 笔订单':'';
 $('#count').textContent=fmt(n)+' 条'+detail;
 $('#results').innerHTML=n?results.slice(offset,offset+perPage).map((r,i)=>resultRow(r,offset+i)).join('')+
 `<div class="pager"><span class="small">第 ${fmt(offset+1)} – ${fmt(Math.min(offset+perPage,n))} 条，共 ${fmt(n)} 条</span><button class="outline" data-offset="0" ${offset?'':'disabled'}>首页</button><button class="outline" data-offset="${offset-perPage}" ${offset?'':'disabled'}>上一页</button><button class="outline" data-offset="${offset+perPage}" ${offset+perPage<n?'':'disabled'}>下一页</button><button class="outline" data-offset="${Math.floor((n-1)/perPage)*perPage}" ${offset+perPage<n?'':'disabled'}>末页</button></div>`:empty('没有符合条件的记录，请更换筛选条件。');
}
const copyId=id=>`<button class="link code" data-copy="${esc(id)}" title="复制编号">${esc(id)}${ico('copy')}</button>`;
function appList(sn){
 const rows=appBySn.get(sn)||[];
 return rows.map(r=>`<div class="rule"></div><strong>${esc(r[3])}</strong><p>${esc(reason(r))} · ${esc(ship(r))}</p><div class="sub">申请时间　${esc(r[2])}<br>采集时间　${esc(r[7])}<br>售后单号　${esc(r[0])}</div>`).join('');
}
function orderCard(sn,links=false){
 const r=findOrders.get(sn);if(!r)return '';
 const cids=[...(chatBySn.get(sn)||[])];
 return `<section class="card"><div class="rhead">${copyId(sn)}${chip(r[4])}</div><p>${esc(r[3])} 下单　${r[5]==null?'':'¥ '+Number(r[5]).toFixed(2)}</p>
 <div class="sub">${esc(r[11]||r[2])}<br>订单采集时间　${esc(r[7]||'未记录')}</div>${appList(sn)}
 ${links?`<div class="rule"></div><h3>关联会话（${cids.length}）</h3>${cids.map(cid=>`<button class="focusrow" data-case="${esc(cid)}"><b>${esc(cid)}</b><div>${esc(findSales.has(cid)?topicFor(findSales.get(cid)):'聊天记录')}</div>${ico('right')}</button>`).join('')}`:''}</section>`;
}
function chatPanel(id,mid){
 const rows=chats.get(id)||[],marks=new Set((issues.get(id)||[]).flatMap(q=>words(q[9])));
 return `<section class="card"><h2>完整对话 <span class="small">${rows.length} 条${marks.size?' · 橙色为产品问题证据':''}</span></h2>
 ${rows.map(r=>{
   const isMsg=String(r[3])==='0'||['1','14'].includes(String(r[3]));
   return `<div data-message="${esc(r[9])}" class="bubble ${isMsg&&r[2]==='商家侧'?'agent':''} ${marks.has(r[9])?'evidence':''} ${mid&&mid===r[9]?'selected':''}">
    <div class="sub">${isMsg?esc(r[2]):'通知或卡片'}　${esc(r[1])}</div><p>${esc(r[4])}</p>
    <details><summary>${esc(r[10])} · 关联信息</summary><div class="small prose">消息 ID　${esc(r[9])}　类型 ${esc(r[3])}<br>显示关联号　${esc(r[5]||'无')}<br>原文或卡片　${esc(r[11]||'无')}<br>采集时间　${esc(r[8]||'未记录')}</div></details></div>`;
 }).join('')}</section>`;
}
function casePanel(id,mid){
 const r=findSales.get(id),qs=issues.get(id)||[];
 const sns=[...(ordersByCid.get(id)||[])];
 let body='';
 if(r)body=`<section class="card"><div class="tags">${risk(r[8])} ${chip(r[1]==='是'?'售后线索':'待核实',r[1]==='是'?'ok':'warn')} ${chip(r[6])}</div>
  <h2>${esc(topicFor(r))}</h2>
  ${qs.map(q=>`<h3>${esc(q[0])}　${risk(q[6])}</h3><div class="quote prose">${esc(q[3])}</div>
   <button class="link" data-jump="${esc(words(q[9])[0])}">定位买家原话 ${ico('down')}</button>`).join('')||`<div class="quote prose">${esc(r[4])}</div>`}
  <h3>判读与进展</h3><p class="prose">${esc(cleanNote(r[5]))}</p><h3>处理状态</h3><p>${esc(r[10])}</p>
  <h3>客服方案</h3><p class="prose">${esc(r[9])}</p>
  <h3>跟进建议</h3><div class="callout">${ico('hint')}<span>${esc(r[11])}</span></div>
  <details><summary>平台节点与原文节选</summary><div class="prose">${esc(r[7])}<br>${esc(r[4])}</div></details>
 </section>`;
 if(sns.length>1)body+='<div class="note">会话涉及多笔订单，请逐单核实退款和补发的归属。</div>';
 return body+sns.map(sn=>orderCard(sn)).join('')+chatPanel(id,mid);
}
let stack=[];
function jump(mid){
 const item=[...modal.querySelectorAll('[data-message]')].find(b=>b.dataset.message===mid);
 if(item){modal.querySelectorAll('.selected').forEach(b=>b.classList.remove('selected'));item.classList.add('selected');item.scrollIntoView({block:'center'});}
}
function draw(type,id,mid='',back=false){
 if(!back)stack.push([type,id,mid]);
 const isOrder=type==='order';
 modal.innerHTML=`<div class="mhead">${stack.length>1?`<button class="outline" data-back aria-label="返回">${ico('left')}</button>`:''}<h2 id="drawer-title">${isOrder?'订单与平台申请':'会话详情　'+esc(id)}</h2><button class="outline" data-close aria-label="关闭">${ico('close')}</button></div><div class="mbody">${isOrder?orderCard(id,true):casePanel(id,mid)}</div>`;
 if(!modal.open)modal.showModal();
 modal.scrollTop=0;modal.querySelector('[data-close]').focus({preventScroll:true});
 if(mid)jump(mid);
}
listen(modal,'close',()=>{stack=[];modal.innerHTML=''});
listen(modal,'click',e=>{if(e.target===modal&&e.clientX<modal.getBoundingClientRect().left)modal.close()});
let timer;
async function copy(id,btn){
 try{await navigator.clipboard.writeText(id);const old=btn.innerHTML;btn.textContent='已复制';setTimeout(()=>btn.innerHTML=old,1300)}
 catch{const r=document.createRange();r.selectNodeContents(btn);getSelection().removeAllRanges();getSelection().addRange(r)}
}
function plot(){if($('#trend'))$('#trend').innerHTML=trend()}
function view(next,fields={}){
 page=next;filters=fields;
 $('#nav').innerHTML=Object.entries(tabs).map(([k,t])=>`<button data-go="${k}" class="${k===page?'on':''}" ${k===page?'aria-current="page"':''}>${t}</button>`).join('');
 $('#nav .on').scrollIntoView({block:'nearest',inline:'nearest'});
 main.innerHTML=(report.products?`<div class="returnbar"><a class="link" href="#compare">${ico('left')}返回商品对比</a><select id="product-switch" aria-label="切换商品">${report.products.map(p=>`<option value="${esc(p.goods)}" ${p===D?'selected':''}>${esc(short(productName(p),28))} · ${esc(p.goods)}</option>`).join('')}</select></div>`:'')+intro()+(page==='overview'?overview():page==='about'?about():filterView());
 if(db[page])filterRows();
 plot();window.scrollTo(0,0);
}
listen(document,'click',ev=>{
 const el=ev.target.closest('button,[data-go]');
 if(!el||el.disabled)return;
 const d=el.dataset;
 if(d.go){if(modal.open)modal.close();$('#tip')?.remove();const selected=d.filter?{[d.filter]:d.v}:{};if(shippedOnly&&el.closest('#mix'))selected.ship='已发货';view(d.go,selected);}
 else if(d.ranks!==undefined){
  modal.innerHTML=`<div class="mhead"><h2 id="drawer-title">全部问题 · ${topics.length} 类</h2><button class="outline" data-close aria-label="关闭">${ico('close')}</button></div><div class="mbody">${rankChart(true)}</div>`;
  modal.showModal();modal.scrollTop=0;
 }
 else if(d.mix){mixMode=d.mix;$('#mix').innerHTML=mixChart()}
 else if(d.trend){trendMode=d.trend;$('#trendcard').innerHTML=trendCard();plot()}
 else if(d.row!==undefined){
   const r=results[Number(d.row)];
   if(page==='orders'||page==='apps')draw('order',r[page==='apps'?1:0]);
   else draw('case',r[page==='issues'?1:0],page==='chat'?r[9]:'');
 }else if(d.case)draw('case',d.case);
 else if(d.jump)jump(d.jump);
 else if(d.offset!==undefined){offset=Number(d.offset);showResults();window.scrollTo(0,0)}
 else if(d.close!==undefined)modal.close();
 else if(d.back!==undefined){stack.pop();draw(...stack.at(-1),true)}
 else if(d.copy)copy(d.copy,el);
});
listen(document,'input',ev=>{if(ev.target.id==='query'){filters.query=ev.target.value;filterRows()}});
listen(document,'change',ev=>{
 if(ev.target.id==='product-switch'){location.hash='product='+encodeURIComponent(ev.target.value);return}
 if(ev.target.id==='shipped'){shippedOnly=ev.target.checked;$('#mix').innerHTML=mixChart();return}
 const field=ev.target.dataset.field;
 if(field){
  filters[field]=ev.target.value;
  if(filters.others&&(filters.others===field||field==='ship')){delete filters.others;view(page,filters);return}
  filterRows();
 }
});
listen(document,'pointermove',ev=>{
 const target=ev.target.closest('[data-tip]');
 if(!target){$('#tip')?.remove();return}
 let tip=$('#tip');
 if(!tip){tip=document.createElement('div');tip.id='tip';document.body.append(tip)}
 tip.textContent=target.dataset.tip;tip.style.left=Math.max(4,Math.min(innerWidth-tip.offsetWidth-10,ev.clientX+12))+'px';tip.style.top=Math.max(5,ev.clientY-tip.offsetHeight-10)+'px';
});
listen(document,'scroll',()=>$('#tip')?.remove(),{passive:true});
listen(window,'resize',()=>{clearTimeout(timer);timer=setTimeout(()=>{if(!signal.aborted)plot()},80)});
listen(window,'beforeprint',plot);listen(window,'afterprint',plot);
const start=params.get('tab'),initial={};
if(report.products&&Object.hasOwn(tabs,start)){
 page=start;
 for(const key of Object.keys(specs[page]||{}))if(params.has(key))initial[key]=params.get(key);
 if(['apps','issues'].includes(page)&&params.has('time'))initial.time=params.get('time');
}
view(page,initial);
}
