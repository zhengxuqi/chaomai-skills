/** node export.mjs report.json report.xlsx   (no database access) */
import fs from 'node:fs/promises';
import {createRequire} from 'node:module';
import {homedir} from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

async function runtime() {
  const modules = [
    ...(process.env.NODE_PATH || '').split(path.delimiter).filter(Boolean),
    path.join(homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules')
  ];
  const require = createRequire(import.meta.url);
  for (const dir of modules) {
    let modulePath;
    try {
      modulePath = require.resolve(path.join(path.resolve(dir), '@oai/artifact-tool/dist/artifact_tool.mjs'));
    } catch {
      try {
        modulePath = require.resolve('@oai/artifact-tool', {paths:[path.resolve(dir,'..')]});
      } catch { continue; }
    }
    return import(pathToFileURL(modulePath).href);
  }
  throw new Error('未找到 @oai/artifact-tool，请将 NODE_PATH 指向 Codex 运行时的 node_modules。');
}

const letters = 'ABCDEFGHIJKL';
const ink = '#243746', blue = '#E0ECF1', amber = '#FFE6A8', pink = '#FFD9D7';
const font = (size=11, color=ink, bold=false) => ({name:'Arial',size,color,bold});
const number = v => v.toLocaleString('en-US');
const lines = (v,width) => String(v??'').split('\n').reduce((n,s) =>
  n+Math.max(1,Math.ceil(s.replace(/[^\x00-\xff]/g,'xx').length/(width*.86))),0);

// A leading equals sign in a buyer, product or agent message is literal text.
function literal(v) {
  if (typeof v !== 'string') return v;
  if (v.length>32767) throw new Error('单个字段超过 Excel 长度限制，请将超长证据分段。');
  return v.startsWith('=') ? "'"+v : v;
}
function write(sh,row,col,rows) {
  for (let i=0;i<rows.length;i+=1000) {
    const batch=rows.slice(i,i+1000).map(r=>r.map(literal));
    sh.getRangeByIndexes(row-1+i,col,batch.length,batch[0].length).values=batch;
  }
}
function header(sh,row,fields,col=0) {
  const r=sh.getRangeByIndexes(row-1,col,1,fields.length);
  r.values=[fields];
  r.format.fill=ink;
  r.format.font=font(11,'#FFFFFF',true);
  r.format.rowHeight=28;
}
function line(sh,row,text,widths,isTitle=false) {
  const r=sh.getRangeByIndexes(row-1,0,1,widths.length);
  r.merge();
  sh.getRange('A'+row).values=[[literal(text)]];
  r.format.wrapText=true;
  if (isTitle) r.format.font=font(16,ink,true);
  const count=lines(text,widths.reduce((a,b)=>a+b,0)*(isTitle?.67:1));
  r.format.rowHeight=Math.min(405,(isTitle?24:17)*count+9);
}
function base(sh,title,desc,widths,n,fields) {
  sh.showGridLines=false;
  const region=sh.getRangeByIndexes(0,0,n,widths.length);
  region.format.font=font();
  region.format.verticalAlignment='center';
  region.format.rowHeight=23;
  widths.forEach((w,j)=>sh.getRange(letters[j]+'1').format.columnWidth=w);
  line(sh,2,title,widths,true);
  line(sh,3,desc,widths);
  header(sh,5,fields);
  sh.freezePanes.freezeRows(5);
}
function highlight(sh,addr,color) {
  const r=sh.getRange(addr);
  r.format.fill=color;
  if (color===pink) r.format.font=font(11,'#9C1D20',true);
}
function validate(data) {
  for (const [name,width] of Object.entries({
    summary:7,info:2,status:2,topics:4,requests:4,events:4,sales:12,orders:12,chat:12,issues:10
  })) {
    const rows=data[name];
    if (!Array.isArray(rows)||rows.some(r=>!Array.isArray(r)||r.length!==width))
      throw new Error(name+' 必须为每行 '+width+' 列的数组。');
    if(rows.length>1048571) throw new Error(name+' 超过单个 Excel 工作表的行数限制。');
  }
  if(data.summary.length!==3||data.info.length!==8) throw new Error('汇总应有 3 行，复核项应有 8 行。');
  if(!Array.isArray(data.notes)||data.notes.some(v=>typeof v!=='string')) throw new Error('notes 必须为字符串数组。');
}

function summaryPage(sh,d) {
  const widths=[34,17,18,20,15,18,20];
  const groups=[['产品问题（会话数）',d.topics],['买家诉求（会话数）',d.requests],['平台节点（会话数）',d.events]];
  const first=Math.max(21,13+d.status.length);
  const size=first+groups.reduce((n,[,rows])=>n+2+Math.max(1,rows.length),0)+d.notes.length+2;
  base(sh,d.goods+'  订单会话分析',
    d.shop+'（'+(d.mall_id && d.mall_id!==d.shop?d.mall_id:'BI MCP')+'）  '+d.title+'  '+d.generated+' 查询',
    widths,size,['范围','订单数','有聊天订单','去重会话','去重消息','售后会话','待核实会话']);
  write(sh,6,0,d.summary);
  sh.getRange('B6:G8').setNumberFormat('#,##0');
  sh.getRange('A8:G8').format.fill=blue;
  sh.getRange('A8:G8').format.font.bold=true;
  header(sh,11,['订单状态','笔数']);
  header(sh,11,['复核项目','数量','范围','单位'],3);
  write(sh,12,0,d.status);
  if (d.status.length) sh.getRange('B12:B'+(11+d.status.length)).setNumberFormat('#,##0');
  else sh.getRange('A12').values=[['无订单记录']];
  write(sh,12,3,d.info);
  sh.getRange('E12:E19').setNumberFormat('#,##0');
  sh.getRange('F12:G19').values=[['有订单','单品会话'],['有订单','多商品会话'],['无匹配订单','会话'],['含待核实','去重会话'],['含仅消息','去重会话'],['含上下文','去重消息'],['有退款通知','会话'],['两处号不同','消息']];
  sh.getRange('F12:G19').format.font.color='#527080';
  sh.getRange('E12:G19').format.horizontalAlignment='center';
  sh.getRange('D12:D19').format.wrapText=true;
  d.info.forEach(([label,count],j)=>{
    if(j>=6 && count>0) highlight(sh,'D'+(12+j)+':G'+(12+j),amber);
    if(lines(label,widths[3])>1) sh.getRange('D'+(12+j)).format.rowHeight=41;
  });
  const risk=['S','A','B','C','待核实','未分级'].map(label=>
    [label,d.sales.filter(row=>(row[8]||'未分级')===label).length]);
  header(sh,first,['会话最高等级','全部复核会话数'],5);
  write(sh,first+1,5,risk);
  if (risk[0][1]) highlight(sh,'F'+(first+1)+':G'+(first+1),pink);
  if (risk[4][1]) highlight(sh,'F'+(first+5)+':G'+(first+5),amber);
  let pos=first;
  for(const [title,rows] of groups){
    header(sh,pos,[title,'有订单单品','有订单混聊','仅消息','合计']);
    if (!rows.length) {
      sh.getRange('A'+(pos+1)).values=[['未识别到相关记录']];
      pos+=3;
      continue;
    }
    const start=pos+1,end=pos+rows.length;
    write(sh,start,0,rows);
    sh.getRange('E'+start+':E'+end).formulas=rows.map((_,i)=>['=SUM(B'+(start+i)+':D'+(start+i)+')']);
    const block=sh.getRange('A'+start+':E'+end);
    block.format.wrapText=true;
    block.format.rowHeight=31;
    rows.forEach(([label],i)=>{
      const h=lines(label,widths[0])*17+6;
      if (h>31) sh.getRange('A'+(start+i)).format.rowHeight=h;
    });
    sh.getRange('B'+start+':B'+end).format.fill='#EBF2F5';
    sh.getRange('B'+start+':E'+end).format.horizontalAlignment='center';
    pos=end+2;
  }
  if (d.notes.length) {
    header(sh,pos,['口径、风险与复核建议']);
    for(const text of d.notes) line(sh,++pos,text,widths);
  }
}

function detail(sh,spec,rows) {
  const {title,desc,widths,fields,textCols,name,height}=spec;
  const n=rows.length+5,last=letters[fields.length-1];
  base(sh,title,desc,widths,Math.max(6,n),fields);
  if(!rows.length) return;
  for(const col of textCols) sh.getRange(col+'6:'+col+n).setNumberFormat('@');
  const body=sh.getRange('A6:'+last+n);
  body.format.wrapText=true;
  body.format.rowHeight=height;
  if (name==='Orders') sh.getRange('F6:F'+n).setNumberFormat('#,##0.00');
  write(sh,6,0,rows);
  const tbl=sh.tables.add('A5:'+last+n,true,name);
  tbl.style='TableStyleLight1';
  tbl.showFilterButton=true;
  header(sh,5,fields);
  // Coalesce adjacent row heights and highlights to limit work on large chat archives.
  const changes=new Map();
  function applySpan(job,start,end) {
    const cell=job.split(':');
    if(cell[0]==='height') sh.getRange('A'+start+':A'+end).format.rowHeight=Number(cell[1]);
    else highlight(sh,cell[0]+start+':'+cell[0]+end,cell[1]);
  }
  function mark(job,r) {
    const span=changes.get(job);
    if(span && span[1]+1===r) span[1]=r;
    else {
      if(span) applySpan(job,...span);
      changes.set(job,[r,r]);
    }
  }
  rows.forEach((row,index)=>{
    const rownum=index+6;
    const h=Math.min(405,Math.max(...row.map((v,j)=>lines(v,widths[j])))*17+6);
    if(h>height) mark('height:'+h,rownum);
    if(name==='Service'){
      if(row[1]==='待核实') mark('B:'+amber,rownum);
      if(row[8]==='S') mark('I:'+pink,rownum);
      if(row[8]==='待核实') mark('I:'+amber,rownum);
    }
    if(name==='Issues'){
      if(row[6]==='S') mark('G:'+pink,rownum);
      if(row[6]==='待核实') mark('G:'+amber,rownum);
      if(/混聊|仅消息|待核实/.test(row[5])) mark('F:'+amber,rownum);
    }
    if(name==='Messages' && /不同|冲突|待核实/.test(row[10])) mark('K:'+amber,rownum);
  });
  for(const [job,span] of changes) applySpan(job,...span);
}

async function main() {
  const [, ,src,dst]=process.argv;
  if(!src||!dst||!dst.toLowerCase().endsWith('.xlsx')) throw new Error('用法：node export.mjs report.json output.xlsx');
  const data=JSON.parse((await fs.readFile(src,'utf8')).replace(/^\uFEFF/,''));
  validate(data);
  try {await fs.access(dst);throw new Error('目标文件已存在，请另选文件名。');}
  catch(err){if(err.code!=='ENOENT')throw err;}
  const {Workbook,SpreadsheetFile}=await runtime();
  const wb=Workbook.create();
  const [s,a,d,c,p]=['统计汇总','售后分析','订单明细','全部聊天记录','问题分类'].map(n=>wb.worksheets.add(n));
  summaryPage(s,data);
  detail(a,{
    title:'售后会话复核',desc:'按会话 ID 回查买家反馈和平台进展。红色 S 级优先处理，黄色标记待核实项。',
    widths:[18,15,32,35,66,65,27,41,15,43,27,46],height:60,name:'Service',textCols:'AD',
    fields:['会话ID','售后会话','分类','关联订单号','买家或平台原文（脱敏节选）','分析','关联范围','平台节点（月日及时间）','风险等级','客服处理方案','处理状态','复核建议']
  },data.sales);
  detail(d,{
    title:'全部已入库订单',desc:'全部 '+number(data.orders.length)+' 笔订单，状态为最近采集快照。聊天消息数按订单统计，同一消息可关联多笔订单。',
    widths:[32,24,56,26,30,19,17,25,28,22,21,37],height:44,name:'Orders',textCols:'AK',
    fields:['订单号','店铺','商品名称','下单时间（北京时间）','订单状态','订单金额（元）','聊天消息数','订单采集时间','订单入库范围标识','聊天关联方式','商品ID','商品规格']
  },data.orders);
  detail(p,{
    title:'问题分类及买家反馈',desc:'一段会话可出现多个分类。关联订单是检索线索，混聊及仅消息关联的反馈请单独复核。',
    widths:[32,21,35,90,60,27,15,26,23,32],height:50,name:'Issues',textCols:'BCJ',
    fields:['类别','会话ID','关联订单号','买家文字','判读','关联范围','风险等级','问题时间','一级分类','消息ID']
  },data.issues);
  detail(c,{
    title:'全部聊天记录',desc:'F 列优先显示平台关联号，平台未关联时取原文或卡片中的本款订单号。K 列标出冲突，L 列保留本款直接证据。',
    widths:[19,26,13,13,82,34,24,15,25,30,22,36],height:47,name:'Messages',textCols:'AFJL',
    fields:['会话ID','消息时间（北京时间）','方向','类型代码','消息原文（脱敏）','关联订单号','店铺','售后会话','采集时间','消息ID','关联范围','原文或卡片中的本款订单号']
  },data.chat);
  const file=await SpreadsheetFile.exportXlsx(wb);
  await fs.mkdir(path.dirname(dst),{recursive:true});
  // Avoid the library's .save() helper, which duplicates customer data in a sidecar.
  await fs.writeFile(dst,file.data,{flag:'wx'});
  console.log('Excel 已保存：'+path.resolve(dst));
}

main().catch(e=>{ console.error(e.message);process.exitCode=1; });
