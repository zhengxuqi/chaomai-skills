// All product links resolve within this file. Never load or send chat data over the network.
function showComparison(data,listen,state){
 const palette=['#078678','#4e73cc','#995ecc','#d68523','#c24c66','#298fad'];
 const n=x=>x==null?'—':fmt(x);
 const cash=x=>x==null?'—':'¥'+(x/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
 const rate=x=>x==null?'—':x.toFixed(2)+'%';
 const percent=(a,b)=>a==null||!b?null:a*100/b;
 const sum=(xs,f)=>xs.some(x=>f(x)==null)?null:xs.reduce((t,x)=>t+f(x),0);
 const rows=data.products.map((d,i)=>{
   const c=d.comparison,apps=d.applications,topics=new Map(d.topics.map(([k,a,b,c])=>[k,a+b+c]).sort((a,b)=>b[1]-a[1]));
   const safety=d.sales.filter(r=>r[8]==='S'),shipped=apps?.filter(a=>['已发货','已签收','已收货','部分发货'].includes(a[5]));
   const first=new Map();
   for(const r of d.issues)if(!first.has(r[1])||r[7]<first.get(r[1]))first.set(r[1],r[7]);
   return {...c,d,apps,shipped,topics,safety,first,name:productName(d),color:palette[i%palette.length],
    rate:percent(c.appOrders,c.paidOrders),shipRate:percent(c.shipOrders,c.paidOrders),issues:first.size};
 });
 const url=(x,tab='overview',filters={})=>'#'+new URLSearchParams({product:x.d.goods,tab,...filters}).toString();
 const label=(x,len=15)=>`<a class="product-name" title="${esc(x.name)}" href="${url(x)}">${dot(x.color)}${esc(short(x.name,len))}</a>`;
 const pillLink=(x,tab,body,filters={},cls='')=>`<a href="${esc(url(x,tab,filters))}" class="${cls}">${body}</a>`;
 const segment=(key,choices)=>`<div class="segment">${Object.entries(choices).map(([v,t])=>`<button data-${key}="${v}" class="${state[key]===v?'on':''}" aria-pressed="${state[key]===v}">${t}</button>`).join('')}</div>`;
 const hasApps=rows.some(x=>x.apps);
 const latestApp=rows.reduce((t,x)=>x.apps?.[0]?.[2]>t?x.apps[0][2]:t,'');
 if(!hasApps){state.trend='issues';if(state.sort==='rate')state.sort='issues'}
 const metric=(title,val,unit,detail,icon,cls='')=>`<div class="card kpi"><div class="klabel">${title}</div><span class="badge ${cls}">${ico(icon)}</span><div class="kval">${val}<small>${val==='—'?'':unit}</small></div><div class="sub">${detail}</div></div>`;
 const total=k=>sum(rows,x=>x[k]);
 const issues=new Set(rows.flatMap(x=>[...x.first.keys()])).size;
 const high=new Set(rows.flatMap(x=>x.safety.map(s=>s[0]))).size;
 const allApps=sum(rows,x=>x.apps?.length),refundCount=sum(rows,x=>x.apps?.filter(a=>a[3].endsWith('退款成功')).length);
 const valid=rows.filter(x=>x.rate!=null).sort((a,b)=>b.rate-a.rate);
 function headline(){
   const [a,b]=valid;
   if(!b)return '按商品查看产品问题、售后诉求和处理进度，点击商品名称查看单品报告。';
   const diff=a.rate-b.rate;
   if(diff<0.005)return '售后申请率最高的两款商品接近，可结合发货后的申请及买家反馈判断差异。';
   const shipDiff=a.shipRate!=null&&b.shipRate!=null?a.shipRate-b.shipRate:null;
   return `<strong>${esc(short(a.name,22))}</strong>的售后申请率比${esc(short(b.name,22))}高 <b>${diff.toFixed(2)}</b> 个百分点${shipDiff==null?'。':`。只看发货后申请，按相同分母计算，${Math.abs(shipDiff)<.005?'两款持平':(shipDiff>0?'高 ':'低 ')+'<b>'+Math.abs(shipDiff).toFixed(2)+'</b> 个百分点'}。`}`;
 }
 const nav=[['comparison','商品对比'],['matrix','产品问题'],['lines','趋势对比'],...(hasApps?[['reasons','申请原因']]:[]),['actions','跟进建议'],['methods','统计口径']];
 $('#nav').innerHTML=nav.map(([id,t],i)=>`<button class="${i?'':'on'}" data-section="${id}">${t}</button>`).join('');
 $('#main').innerHTML=`<div id="comparison">
 <div class="intro"><div><h1>${data.allGoods?'全店':'多商品'}售后对比 <span class="total-tag">${rows.length} 款商品</span></h1><div class="meta"><span class="inline">${ico('store')}${esc(data.shop)}</span><i class="sep"></i>拼多多 · 运营复盘</div></div>
 <div class="date"><div class="inline">${ico('date')}${esc(data.period||'全部已入库记录')}</div><div class="sub">${esc(data.coverage||'按本次采集快照统计')}</div></div></div>
 <div class="kpis">${metric('已支付件数',n(total('sold')),'件','已支付订单 '+n(total('paidOrders'))+' 笔，含后续退款','box')}
 ${hasApps?metric('售后申请率',rate(percent(total('appOrders'),total('paidOrders'))),'',total('appOrders')==null?'部分商品缺少平台或支付数据':n(total('appOrders'))+' 笔期内下单且有申请的订单','file','blue'):metric('关联订单',n(sum(rows,x=>x.d.orders.length)),'笔','未取得平台申请，按聊天分析','file','blue')}
 ${hasApps?metric('已成功退款',cash(total('refundCents')),'',total('refundCents')==null?'部分商品金额不完整':n(refundCount)+' 张退款成功 · 共 '+n(allApps)+' 张申请','hint','gold'):metric('售后跟进',n(new Set(rows.flatMap(x=>x.d.sales.map(s=>s[0]))).size),'段','含待核实会话','chat','gold')}
 ${metric('产品问题反馈',n(issues),'段',`<button data-section="actions" class="attention">${high?'S 级安全线索 '+n(high)+' 段 · 优先复核':'按会话去重 · 查看建议'} ${ico('right')}</button>`,'alert',high?'red':'')}
 </div>
 <section id="compare-list" class="card">
 <div class="rhead"><div><h2>商品表现</h2></div><div class="list-tools">${rows.length>3?`<input type="search" id="cmp-search" placeholder="查商品名或 ID" aria-label="查找商品" value="${esc(state.search)}">`:''}
 <select aria-label="商品排序" id="cmp-sort">${Object.entries({...hasApps?{rate:'按申请率从高到低',refundCents:'按退款金额从高到低'}:{},sold:'按销量从高到低',issues:'按问题会话从高到低'}).map(([k,v])=>`<option value="${k}" ${state.sort===k?'selected':''}>${v}</option>`).join('')}</select></div></div>
 <div class="keynote">${ico('hint')}<span>${headline()}</span></div><div class="scroll" id="ranking"></div>
 <div class="sub footline">${hasApps?'售后申请率按期内下单且已支付的订单计算，每单只计一次。申请张数与退款金额另含期前订单。':'平台申请数据不可用。'}点击商品名查看单品报告。</div>
 ${coverageNotice(data.products[0])}</section>
 <div class="bottom"><section id="matrix" class="card"></section><section id="lines" class="card"></section></div>
 ${hasApps?'<section id="reasons" class="card"></section>':''}
 <section id="actions" class="card"><div class="rhead"><div><h2>运营跟进建议</h2><div class="sub">按商品核实反馈。S 级为买家自述的安全线索，含混聊及未匹配订单。</div></div></div>
 <div class="action-grid">${rows.map(x=>`<article><div class="rhead">${label(x,20)}${x.safety.length?pillLink(x,'sales',`S 级 ${x.safety.length} 段 ${ico('right')}`,{risk:'S'},'dangerlink'):''}</div>
 <p>${esc(x.d.findings?.[0]||'暂无额外建议，可打开单品报告查看明细。')}</p>${x.d.findings?.[1]?`<p>${esc(x.d.findings[1])}</p>`:''}
 <div class="actions">${pillLink(x,'issues','查看 '+fmt(x.issues)+' 段反馈 '+ico('right'),{},'link')}${pillLink(x,'sales','跟进售后 '+ico('right'),{},'link')}</div></article>`).join('')}</div></section>
 <section id="methods" class="card"><h2>统计口径与采集范围</h2>
 <ul><li>${data.allGoods?'全店范围为期内有订单或能匹配平台申请的商品，不含仅有聊天的其他商品。':'范围为本次选择的 '+rows.length+' 款商品。'}北京时间，以采集快照为准。${esc(data.coverage)}。最后一天记录可能不完整，趋势末端请谨慎解读。</li>
 <li>已支付件数按订单商品数量累计，含后续退款，未扣除退货。售后申请率 = 期内下单且期内有申请的已支付订单数 ÷ 期内下单的已支付订单数。发货后申请率的分母相同。均包含已关闭的申请，不能据此认定产品故障率。</li>
 <li>按申请日期统计平台申请，含期前订单，同一订单可有多张申请。退款金额只累计其中状态为退款成功的申请金额，不按到账日统计。数据缺失或分母为零显示“—”。</li>
 <li>问题按买家实际反馈归类，一段可有多个问题。总览按批次会话编号去重。${sum(rows,x=>x.issues)>issues?'已扣除 '+n(sum(rows,x=>x.issues)-issues)+' 次跨商品重复计数。':''}附件未鉴定，待核线索不能确认为质量责任。</li></ul>
 <div class="actions">${rows.map(x=>pillLink(x,'about',esc(short(x.name,18))+' · 数据说明 '+ico('right'),{},'link')).join('')}</div></section>
 </div>`;
 $('#footer').innerHTML=`<span>${esc(data.shop)} · 北京时间</span><span>内部资料，含完整订单号和脱敏聊天，请妥善保管</span>`;
 function ranking(){
  const key=state.search.toLowerCase().trim();
  const list=rows.filter(x=>(x.name+x.d.goods+x.d.title).toLowerCase().includes(key)).sort((a,b)=>(b[state.sort]??-1)-(a[state.sort]??-1));
  const max=valid[0]?.rate||100;
  $('#ranking').innerHTML=list.length?`<table class="compare-table"><thead><tr><th>商品 / ID</th><th>已支付件数</th><th>支付订单</th>${hasApps?'<th>申请订单 / 申请率</th><th>发货后申请率</th><th>申请张数</th><th>已成功退款</th>':''}<th>首要问题 / 会话</th><th>S 级</th><th>详情</th></tr></thead><tbody>
  ${list.map(x=>{
    const top=[...x.topics][0];
    return `<tr><td>${label(x,17)}<div class="sub sku">${esc(x.d.goods)}</div></td><td>${n(x.sold)}</td><td>${n(x.paidOrders)}</td>
    ${hasApps?`<td class="ratecell"><span>${n(x.appOrders)} 笔<strong>${rate(x.rate)}</strong></span><div class="track"><i style="width:${(x.rate||0)/max*100}%;background:${x.color}"></i></div></td>
    <td>${rate(x.shipRate)}<div class="sub">${n(x.shipOrders)} 笔</div></td>
    <td>${x.apps?pillLink(x,'apps',n(x.apps.length)):'—'}</td><td>${x.refundCents==null?'—':pillLink(x,'apps',cash(x.refundCents),{status:'退款成功'})}</td>`:''}
    <td>${top?pillLink(x,'issues',esc(short(top[0],15))+' · '+top[1],{topic:top[0]}):'—'}</td>
    <td>${x.safety.length?pillLink(x,'sales',x.safety.length+' 段',{risk:'S'},'dangerlink'):'0'}</td>
    <td>${pillLink(x,'overview','查看'+ico('right'),{},'link')}</td></tr>`;
   }).join('')}</tbody></table>`:empty('没有匹配的商品');
   const headings=[...document.querySelectorAll('#ranking th')].map(th=>th.textContent);
   document.querySelectorAll('#ranking td').forEach(td=>td.dataset.label=headings[td.cellIndex]);
 }

 function matrix(){
   const topicIndex=new Map(),counts=new Map();
   for(const x of rows){
     const confirmed=new Set(x.d.sales.filter(s=>s[1]==='是').map(s=>s[0]));
     const frequencies=new Map();
     for(const [topic,cid] of x.d.issues){
       if(state.confirmed&&!confirmed.has(cid))continue;
       if(!topicIndex.has(topic))topicIndex.set(topic,new Set());
       topicIndex.get(topic).add(cid);
       frequencies.set(topic,1+(frequencies.get(topic)||0));
     }
     counts.set(x,frequencies);
   }
   const topics=[...topicIndex].sort((a,b)=>b[1].size-a[1].size);
   const shown=state.expanded?topics:topics.slice(0,7);
   const peak=rows.reduce((m,x)=>Math.max(m,...counts.get(x).values()),1);
   $('#matrix').innerHTML=`<div class="rhead"><div><h2>产品问题热力图</h2><div class="sub">按反馈会话数排序 · 点击色块查看买家原话</div></div>
   ${topics.length>7?`<button class="link" data-expand>${state.expanded?'收起':'全部 '+topics.length+' 类'}${ico('down')}</button>`:''}</div>
   ${topics.length?`<div class="scroll"><table class="heat"><thead><tr><th>问题 / 段</th>${rows.map(x=>`<th>${label(x,12)}</th>`).join('')}</tr></thead>
   <tbody>${shown.map(([key])=>`<tr><td title="${esc(key)}">${esc(short(key,17))}</td>${rows.map(x=>{
     const v=counts.get(x).get(key)||0,level=v/peak;
     const filters=state.confirmed?{topic:key,flag:'是'}:{topic:key};
     return `<td>${v?`<a class="tile" href="${esc(url(x,'issues',filters))}" aria-label="${esc(x.name+' '+key+' '+v+'段')}" style="background:rgba(0,124,110,${.12+.88*Math.sqrt(level)});color:${level>.32?'white':'#074c45'}">${n(v)}</a>`:'<span class="tile dim">0</span>'}</td>`;
   }).join('')}</tr>`).join('')}</tbody></table></div>`:empty('暂无买家明确反馈')}
   <div class="sub footline heat-note"><label><input id="clear-only" type="checkbox" ${state.confirmed?'checked':''}>只看有订单且归属明确的反馈</label><span>同段可涉及多类问题</span></div>`;
 }
 function lines(){
   const isApp=state.trend==='apps';
   const all=rows.filter(x=>!isApp||x.apps).sort((a,b)=>(isApp?b.apps.length-a.apps.length:b.issues-a.issues));
   const show=all.slice(0,6);
   const dates=show.map(x=>(isApp?x.apps.map(r=>r[2]):[...x.first.values()]).map(d=>d.slice(0,10)).filter(d=>/^\d{4}-\d\d-\d\d$/.test(d)));
   const range=data.period?data.period.split(' 至 '):dates.flat().sort();
   const start=range[0],end=range.at(-1);
   const monthly=Date.parse(end)-Date.parse(start)>86400000*60;
   const key=s=>s.slice(0,monthly?7:10),keys=[];
   if(start&&end){
     const date=new Date(start+'T00:00:00Z');
     if(monthly)date.setUTCDate(1);
     for(let j=0;j<1500&&key(date.toISOString())<=key(end);j++){
       keys.push(key(date.toISOString()));
       if(monthly)date.setUTCMonth(date.getUTCMonth()+1);else date.setUTCDate(date.getUTCDate()+1);
     }
   }
   const counts=dates.map(ds=>new Map(countBy(ds,key)));
   const lastDay=latestApp.slice(0,10);
   const partial=isApp&&!monthly&&data.period&&keys.length>1&&lastDay<=end&&
      (lastDay<end||latestApp.slice(11,16)<'06:00');
   const cut=partial?keys.findIndex(k=>k>lastDay||(k===lastDay&&latestApp.slice(11,16)<'06:00')):-1;
   const max=counts.reduce((m,c)=>Math.max(m,...c.values()),1);
   const step=Math.max(1,Math.ceil(max/4/(max>=80?10:max>=25?5:1))*(max>=80?10:max>=25?5:1));
   const width=Math.max(310,$('#lines').clientWidth-48),h=221,left=35,right=22;
   const pos=i=>keys.length>1?left+(width-left-right)*i/(keys.length-1):width/2;
   const y=v=>h-25-v/(step*4)*(h-46);
   const tick=Math.max(1,Math.ceil(keys.length/Math.max(3,Math.floor(width/(monthly?80:64)))));
   const svg=`<svg class="compare-plot" viewBox="0 0 ${width} ${h}" aria-label="${isApp?'平台申请张数':'产品问题会话数'}变化">
   ${[0,1,2,3,4].map(v=>`<path d="M${left} ${y(v*step)}H${width-right}" stroke="#e2e9ee" stroke-dasharray="4 3"/><text x="${left-8}" y="${y(v*step)+4}" text-anchor="end">${v*step}</text>`).join('')}
   ${keys.map((k,i)=>i===keys.length-1||(!(i%tick)&&keys.length-1-i>tick*.65)?`<text x="${pos(i)}" y="${h-4}" text-anchor="middle">${monthly?k:k.slice(5).replace('-','/')}</text>`:'').join('')}
   ${cut>0?`<rect x="${pos(cut)-6}" y="16" width="${width-pos(cut)+4}" height="${h-36}" fill="#fff1d8"/><text x="${width-right}" y="12" text-anchor="end" style="fill:#aa6410">采集不全</text>`:''}
   ${show.map((x,j)=>{
     const series=keys.map(k=>counts[j].get(k)||0);
     const points=series.map((v,i)=>pos(i)+','+y(v));
     return `<polyline points="${(cut>0?points.slice(0,cut):points).join(' ')}" fill="none" stroke="${x.color}" stroke-width="2.6" stroke-linejoin="round"/>
     ${cut>0?`<polyline points="${points.slice(cut-1).join(' ')}" fill="none" stroke="${x.color}" stroke-width="1.8" stroke-dasharray="4 4" opacity=".6"/>`:''}
     ${series.map((v,i)=>`<a href="${esc(url(x,state.trend,{time:keys[i]}))}"><title>${esc(x.name)} · ${keys[i]} · ${v} ${isApp?'张':'段'}</title><circle cx="${pos(i)}" cy="${y(v)}" r="3.3" fill="${x.color}" stroke="white" stroke-width="1.25"/><circle cx="${pos(i)}" cy="${y(v)}" r="7" fill="transparent"/></a>`).join('')}`;
   }).join('')}</svg>`;
   $('#lines').innerHTML=`<div class="rhead"><div><h2>${monthly?'月度':'每日'}趋势对比</h2><div class="sub">${isApp?'按申请时间统计，单位为张':'按会话首次反馈时间统计，单位为段'}${all.length>6?' · 显示前 6 款':''}</div></div>
   ${hasApps?segment('trend',{apps:'售后申请',issues:'产品问题'}):''}</div>
   <div class="legend">${show.map(x=>label(x,16)).join('')}</div>
   ${keys.length&&dates.some(ds=>ds.length)?svg:empty('暂无可绘制的时间记录')}
   <div class="sub footline">${partial?`<b class="partial">申请记录截至 ${esc(latestApp.slice(5,16))}，虚线部分不宜与整日比较。</b>`:'无记录按 0 绘制，可能存在漏采。'}点击圆点查看明细。</div>`;
 }
 function reasons(){
   const shipped=state.reason==='shipped',unshipped=state.reason==='unshipped';
   const subset=x=>shipped?x.shipped:unshipped?x.apps?.filter(r=>r[5]==='未发货'):x.apps;
   const pairs=countBy(rows.flatMap(x=>subset(x)||[]),a=>a[4]);
   const keys=pairs.slice(0,5).map(([key])=>key);
   const colors=['#078678','#537cca','#edaa4f','#9d79cf','#5abcc6','#c9d3df'];
   const rest='其余原因';
   if(pairs.length>5)keys.push(rest);
   $('#reasons').innerHTML=`<div class="rhead"><div><h2>平台申请原因</h2><div class="sub">按申请张数计算各原因占比，选择色块查看申请明细</div></div>
   ${segment('reason',{shipped:'发货后',unshipped:'未发货',all:'全部申请'})}</div>
   ${pairs.length?`<div class="legend">${keys.map((k,i)=>`<span>${dot(colors[i])}${esc(k)}</span>`).join('')}</div>
   ${rows.map(x=>{
     const a=subset(x),counts=new Map(countBy(a||[],r=>r[4]));
     const shipFilter=shipped?{ship:'已发货'}:unshipped?{ship:'未发货'}:{};
     return `<div class="distribution">${label(x,16)}<div class="mixbar">${a?.length?keys.map((key,i)=>{
       const v=key===rest?a.length-keys.slice(0,5).reduce((s,k)=>s+(counts.get(k)||0),0):counts.get(key)||0;
       if(!v)return '';
       const info=key+' '+n(v)+' 张 · '+pct(v,a.length);
       const style=`width:${v/a.length*100}%;background:${colors[i]}`;
       return key===rest?`<span title="${esc(info)}" style="${style}"></span>`:`<a title="${esc(info)}" aria-label="${esc(x.name+' '+info)}" style="${style}" href="${esc(url(x,'apps',{...shipFilter,reason:key}))}">${v/a.length>.11?pct(v,a.length):''}</a>`;
     }).join(''):'<span class="sub">暂无匹配申请</span>'}</div>
     ${x.apps?pillLink(x,'apps',n(a.length)+' 张 '+ico('right'),shipFilter,'link'):'—'}</div>`;
   }).join('')}`:empty('暂无相关申请记录')}
   <div class="sub footline">平台原因来自申请单。买家选择“不想要了”或“其他原因”时，也可能在聊天中描述具体问题。</div>`;
 }
 ranking();matrix();lines();if(hasApps)reasons();
 listen($('#matrix'),'change',e=>{
   if(e.target.id==='clear-only'){state.confirmed=e.target.checked;matrix();$('#clear-only').focus({preventScroll:true})}
 });
 listen($('#cmp-sort'),'change',e=>{state.sort=e.target.value;ranking()});
 if($('#cmp-search'))listen($('#cmp-search'),'input',e=>{state.search=e.target.value;ranking()});
 listen(document,'click',e=>{
   const b=e.target.closest('button');if(!b)return;
   const a=b.dataset;
   if(a.section){
     if(a.section==='comparison')window.scrollTo(0,0);else $('#'+a.section).scrollIntoView({block:'start'});
     document.querySelectorAll('#nav button').forEach(v=>v.classList.toggle('on',v.dataset.section===a.section));
   }
   if(a.expand!==undefined){state.expanded=!state.expanded;matrix()}
   if(a.trend){state.trend=a.trend;lines()}
   if(a.reason){state.reason=a.reason;reasons()}
 });
 listen(window,'resize',lines);
 listen(window,'beforeprint',lines);listen(window,'afterprint',lines);
 window.scrollTo(0,state.scroll);
}
