import React from 'react';

export function MarketThread({ pal, rows = [], title }: {pal: any; rows?: (string | null | false)[]; title: string}) {
  const lines = rows.filter(Boolean);
  if (!lines.length) return null;
  return <section style={{ background: pal.panelBg, border: pal.panelBorder, padding: '10px 13px',
    borderRadius: 7, fontSize: 12.5, lineHeight: 1.65, color: pal.cardText, overflowWrap: 'anywhere' }}>
    <div style={{ fontSize: 12, color: pal.accentColor, fontWeight: 800, marginBottom: 3 }}>{title}</div>
    {lines.map((line, i) => <div key={i} style={{padding: '3px 0', borderTop: i ? pal.panelBorder : undefined}}>{line}</div>)}
  </section>;
}

export const priorRows = (items: any[] = []) => items.slice(0, 2).map(x => {
  const text = String(x.view || '').split(/[。！？\n]/)[0];
  return text && x.day.slice(5) + ' ' + x.label + ' · ' + (text.length > 66 ? text.slice(0, 66) + '…' : text);
});

export function ResearchRows({pal, info, sectors = false}: {pal: any; info: any; sectors?: boolean}) {
  if (!info) return null;
  const e = info.earning || {};
  const r = e.repair;
  const p = info.position || {};
  const rows = sectors ? [
    ...(info.sectors || []).filter((s:any)=>s['3'] != null || s.share != null).slice(0,3).map((s:any)=>
      [s.name, s['3'] != null && '近3日 ' + s['3'] + '%', s.share != null && '成交占两市 ' + s.share + '%', s.leader && '领涨 ' + s.leader].filter(Boolean).join(' · ')),
    ...(info.last_leaders || []).filter((x:any)=>x.pct != null).map((x:any)=>'上次领涨 · '+x.name+' 今日 '+x.pct+'%'),
    info.etf && info.etf.day+' 宽基ETF份额变化 '+info.etf.change+'亿份',
    ...(info.core || []).slice(0,2).map((x:any)=>x.name+' · 成交'+x.amount_yi+'亿，涨跌'+x.pct+'%'+(x.amount_ratio ? '，成交额为昨日的'+x.amount_ratio+'倍':'')),
  ] : [
    ...Object.keys(e).filter(k=>k!=='repair').map(k=>k+'日 · '+e[k].count+'只连续交易样本，盈利占比 '+e[k].win+'%，收益中位数 '+e[k].median+'%'),
    r && '昨日下跌的'+r.count+'只样本中，今天有'+r.recovered+'只收复跌幅。',
    p.recovery_pct != null && '沪指相对前一日跌幅的修复比例为 '+p.recovery_pct+'%。',
    p.expansion && p.samples && p.expansion.day.slice(5)+' 放量上涨前后，沪指两次收盘点位的中点为 '+p.expansion.close_mid+' 点。',
  ];
  return <MarketThread pal={pal} title={sectors ? '板块持续性与成交' : '修复与持有表现 · 按收盘涨跌幅复算'} rows={rows}/>;
}

export function intradayLines(brief:any) {
  const b = brief.breadth_summary || {}, v = brief.volume_summary || {};
  const up = brief.leaders?.up_sectors?.[0], down = brief.leaders?.down_sectors?.[0];
  return [
    b.up_count != null && b.down_count != null && b.up_count+b.down_count>0 &&
      '涨跌 · '+b.up_count+'家上涨，'+b.down_count+'家下跌'+(b.median_pct!=null?'，个股涨跌幅中位数 '+b.median_pct+'%':''),
    v.sync_diff_yi != null && '交投 · 较昨日同时点'+(v.sync_diff_yi<0?'少':'多')+Math.abs(v.sync_diff_yi)+'亿',
    up?.name && down?.name && '强弱 · '+up.name+'靠前，'+down.name+'靠后。下一步看'+up.name+'能否带动更多个股走强。',
    brief.news_catalysts?.[0]?.title && '消息 · '+brief.news_catalysts[0].title,
  ];
}
