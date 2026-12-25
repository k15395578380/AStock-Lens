export type Phase = 'morning'|'intraday'|'review';
export type Draft = {title:string; view:string; reason:string; watch:string};
export const phases = {morning:'盘前观察',intraday:'盘中观察',review:'收盘复盘'};
export const limits = {morning:220,intraday:180,review:320};
const text = (x:unknown) => typeof x==='string' ? x.trim().replace(/^(?:老虎|@dakang)[：:｜ ]+/,'') : '';
const sentences = (x:string) => text(x).split(/(?<=[。？！])|\n/).map(s=>s.trim()).filter(Boolean);
const unique = (xs:string[]) => [...new Set(xs.filter(Boolean))];
const select = (xs:string[],n:number) => {
  let out='';
  for(const s of xs) if(out.length+s.length<=n) out+=s;
  return out;
};
function fmtTurnover(yi:number):string {
  if(Math.abs(yi)>=10000) return (yi/10000).toFixed(2)+'万亿';
  return Math.round(yi)+'亿';
}
export function compose(phase:Phase, title:string, view:string, reason:string, watch:string[],data:any={}):Draft {
  const b=data.breadth||data.breadth_summary||{};
  const extreme=(data.indices||data.indices_summary||[]).some((x:any)=>Math.abs(x.pct)>=3)
    || (b.limit_down??b.limit_down_count)>=100;
  const cap=extreme?550:limits[phase];
  const red=b.prev_zt_red_rate_pct;
  // Use next-day results to explain a relay headline, without inventing a flow narrative.
  if(phase==='review' && /接力/.test(title) && typeof red==='number' && red<50 && b.prev_zt_count>0
     && !/昨日涨停|昨天涨停/.test(view)){
    reason='昨天涨停的股票里，今天收红的占'+red+'%。看今天有多少只封板，还得看昨天参与的人能不能留住利润。';
  }
  const lines=unique(sentences(view).map(s=>s.replace(/情绪温度(?:只有|为)?\s*\d+(?:℃|度)?[，、]/g,'')));
  const lead=lines.join('').length<=cap*.6 ? lines.join('') : unique([lines[0],lines[lines.length-1]]).join('');
  const duplicate=(part:string)=>{
    const grams=Array.from(part.matchAll(/(?=([一-龥]{2}))/g),m=>m[1]);
    return grams.length>=4&&grams.filter(x=>lead.includes(x)).length/grams.length>.55;
  };
  const evidence=select(sentences(reason).filter(s=>!lead.includes(s))
    .map(s=>s.split(/[；;]/).filter(part=>!duplicate(part)).join('；'))
    .filter(Boolean),Math.max(45,cap-lead.length-32));
  const cues=unique((watch||[]).map(text)).filter(s=>!lead.includes(s)&&!evidence.includes(s))
    .map(s=>sentences(s)[0]).filter(Boolean);
  const chosen:string[]=[];
  for(const cue of cues){
    if(chosen.length===2 || (chosen.length && cue.length>45)) break;
    if((lead+evidence+chosen.join('')+cue).length<=cap || (!chosen.length && !evidence)) chosen.push(cue);
  }
  return {title:text(title),view:lead||evidence,reason:lead?evidence:'',watch:chosen.join('\n')};
}
export function shortCopy(d:Draft){
  const lines=unique(sentences(d.view));
  const proof=sentences(d.reason);
  const choices=unique([...lines,...proof.slice(0,1),...sentences(d.watch),...proof.slice(1)]);
  const body=select(choices,120);
  return lines.every(s=>body.includes(s)) ? body : d.view;
}
export function marketFacts(phase:Phase,data:any){
  const facts:string[]=[];
  const add=(label:string,n:any,unit='')=>{
    if(typeof n==='number'&&Number.isFinite(n)){
      const numStr=unit==='%'&&n>0?`+${n}`:String(n);
      facts.push(`${label} ${numStr}${unit}`);
    }
  };
  if(phase==='morning'){
    for(const it of (data.overseas_intraday||[]).slice(0,2)) add(it.name||'外盘',it.pct,'%');
    const prevYi=data.yesterday_snapshot?.total_turnover_yi;
    if(typeof prevYi==='number'&&Number.isFinite(prevYi)) facts.push('前日成交 '+fmtTurnover(prevYi));
    const yTop=data.yesterday_snapshot?.industry_rank?.top?.[0];
    const yBot=data.yesterday_snapshot?.industry_rank?.bottom?.[0];
    if(yTop?.name&&typeof yTop.pct==='number') add('昨日领涨·'+yTop.name,yTop.pct,'%');
    if(yBot?.name&&typeof yBot.pct==='number') add('昨日领跌·'+yBot.name,yBot.pct,'%');
    return facts;
  }
  const mid=phase==='intraday';
  const b=data.breadth_summary||data.breadth||{};
  const sh=(data.indices_summary||data.indices||[]).find((i:any)=>i.name?.includes('上证'));
  add('沪指',sh?.pct,'%');
  const amount=mid?data.volume_summary?.current_turnover_yi:data.total_turnover_yi;
  if(typeof amount==='number'&&Number.isFinite(amount)) facts.push((mid?'已成交 ':'成交 ')+fmtTurnover(amount));
  if(!mid&&typeof data.turnover_diff_yi==='number'&&Number.isFinite(data.turnover_diff_yi)) add('较昨日',Math.round(data.turnover_diff_yi),'亿');
  add('涨',b.up_count??b.up,'家');add('跌',b.down_count??b.down,'家');
  add('涨停',b.limit_up_count??b.limit_up,'家');add('跌停',b.limit_down_count??b.limit_down,'家');
  const up=(data.leaders?.up_sectors||data.industry_top||[])[0];
  const down=(data.leaders?.down_sectors||data.industry_bottom||[])[0];
  for(const i of [up,down]) if(i?.name) add(i.name,i.pct,'%');
  return facts;
}
export function richFactsContext(phase:Phase,data:any,facts:string[],view:string,reason:string,watch:string[]):string{
  const lines:string[]=[...facts];
  if(phase==='morning'){
    const snap=data?.yesterday_snapshot||{};
    if(typeof snap.total_turnover_yi==='number') lines.push(`前日成交原值:${snap.total_turnover_yi}亿`);
    for(const a of (data?.global_anchors||[]).slice(0,3)){
      if(a?.name&&a?.value!=null) lines.push(`${a.name}:${a.value}`);
    }
    for(const n of (data?.overnight_news||[]).slice(0,5)){
      if(n?.headline) lines.push(`隔夜要闻:${n.headline}`);
    }
  }else if(phase==='review'){
    if(typeof data?.total_turnover_yi==='number') lines.push(`今日成交原值:${data.total_turnover_yi}亿`);
    for(const th of (data?.main_themes||[]).slice(0,3)){
      if(th?.name) lines.push(`当日主线:${th.name}${typeof th.pct==='number'?`(${th.pct}%)`:''}`);
    }
  }else if(phase==='intraday'){
    const est=data?.volume_summary?.est_full_day_yi;
    if(typeof est==='number') lines.push(`预计全天成交:${fmtTurnover(est)}(${Math.round(est)}亿)`);
  }
  if(view) lines.push(view);
  if(reason) lines.push(reason);
  for(const w of (watch||[])) if(w) lines.push(w);
  return lines.join('\n');
}
