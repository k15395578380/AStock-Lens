import React, { useRef } from 'react';
import { Button, message, Space } from 'antd';
import styles from './jianwei.css?inline';

export type Edition = 'internal' | 'public' | 'brief';
const labels = {internal: '内部研究', public: '对外分享', brief: '精简传播'};
const f = (x: number | null) => x == null ? '缺数据' : x.toLocaleString('zh-CN', {maximumFractionDigits: 4});

function Fact({ item: x }) {
  const content = {
    fcf: <>{x.period} 经营净流入 {f(x.ocf_yi)} 亿，资本开支 {f(x.capex_yi)} 亿，自由现金流 {f(x.fcf_yi)} 亿
      {x.sensitivity && <><br/>敏感性假设 · 资本开支不变，经营净流入变化 −10% / 0 / +10% 时，自由现金流为 {x.sensitivity.map(f).join(' / ')} 亿元</>}</>,
    contract_liab: <>{x.period} 合同负债 {f(x.value_yi)} 亿元，同比 {f(x.yoy_pct)}%</>,
    rd_intensity: <>{x.period} 研发费用 {f(x.rd_yi)} 亿元，占营收 {f(x.rd_ratio_pct)}%</>,
    net_cash: <>{x.period} 货币资金 {f(x.cash_yi)} 亿 − 四项债务 {f(x.interest_debt_yi)} 亿，净现金 {f(x.net_cash_yi)} 亿元</>,
    finance: <>{x.report_period} 营收同比 {f(x.rev_yoy)}%，利润同比 {f(x.profit_yoy)}%，每股经营现金流 {f(x.ocfps)} 元
      {x.cur_eps != null && <> · {x.cur_fy} 一致预期 EPS {f(x.cur_eps)} 元（{f(x.analyst_count)} 家）</>}
      {x.revision != null && <>，较 {x.previous_at} 的 {f(x.previous_eps)} 元变化 {f(x.revision)} 元</>}</>,
    dividend: <>{x.year} 已记录实施派息 {f(x.dps)} 元 / 股</>,
    valuation: <>滚动市盈率 {f(x.cur_pe_ttm)} 倍 · PE 样本分位 {f(x.pe_pct_5y)}% · PB 样本分位 {f(x.pb_pct_5y)}%</>,
  };
  return <p>{content[x.kind]} {x.partial && '（旧版局部记录）'}<small>{x.source} · 观察于 {x.at}</small></p>;
}

function Breadth({ series }: {series: [string, number, number][]}) {
  if (!series.length) return null;
  const step = 600 / series.length;
  const max = Math.max(1, ...series.flatMap(([, up, down]) => [up, down]));
  return <figure>
    <figcaption>每日市场广度　<b>上涨</b>　<span>下跌</span>　/ 家</figcaption>
    <svg viewBox="0 0 620 168" role="img" aria-label="每日上涨与下跌家数对比">
      {series.map(([date, up, down], i) => <g key={date} transform={`translate(${10 + step * (i + .5)},0)`}>
        <title>{[date, "涨", up, "跌", down].join(" ")}</title>
        {[up, down].map((v,j) => <rect key={j} x={(j - 1) * step * .36} y={136 - v / max * 110}
          width={step * .35} height={v / max * 110} fill={j ? '#8aabb9' : '#72e1c7'}/>)}
        {series.length <= 9 && <text y={126 - Math.max(up, down) / max * 110}>{up}</text>}
        {i % Math.ceil(series.length / 8) === 0 && <text y="157">{date.slice(5)}</text>}
      </g>)}
    </svg>
  </figure>;
}

export function JianweiIssue({data, edition}: {data: any, edition: Edition}) {
  const article = useRef<HTMLElement>(null);
  const r = data.research, q = data.quality, activity = r?.participation;
  if (!r || !q) return null;
  const internal = edition === 'internal', short = edition === 'brief';
  const evidence = short ? data.evidence.slice(0,2) : data.evidence;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(article.current.innerText);
      message.success('已复制当前版本');
    } catch {message.error('剪贴板不可用，请手动复制正文');}
  };
  const print = () => {
    const win = window.open('', '_blank');
    if (!win) return message.warning('请允许打开打印窗口');
    win.opener = null;
    win.document.title = '见微 · ' + r.title + ' · ' + labels[edition] + ' ' + data.as_of;
    const css = win.document.createElement('style');
    css.textContent = styles;
    win.document.head.append(css);
    const clone = article.current.cloneNode(true) as HTMLElement;
    clone.querySelectorAll('details').forEach(x => x.open = true);
    win.document.body.append(clone);
    win.print();
  };
  return <>
    <style>{styles}</style>
    <article className="jw" ref={article}>
      <header><strong>见微　/　{r.title}</strong><span>{labels[edition]}　{data.period_start} — {data.as_of}</span></header>
      <section className="jw-lead">
        <div><small>本期问题　/　{r.question}</small><h1>{r.headline}</h1><p>{r.summary}</p></div>
        <Breadth series={r.series}/>
      </section>
      <div className="jw-stats">{evidence.map(x => <details key={x.label}>
        <summary>{x.label}<strong>{f(x.value)} <small>{x.unit}</small></strong></summary>
        <small>{x.source} · {x.start} — {x.end} · {x.count} 日<br/>{x.formula}</small>
      </details>)}</div>
      <aside>市场广度 {q.breadth}/{q.expected} 日　成交 {q.turnover}/{q.expected} 日　行业 {q.industries}/{q.expected} 日
        {q.limits.map(x => <div key={x}>{x}</div>)}</aside>
      {!short && activity && <section>
        <h2>{activity.conclusion}</h2>
        <p>{activity.start} 至 {activity.end} 的可比样本中，上涨家数占优的 {activity.up} 天，成交额中位数相对下跌家数占优的 {activity.down} 天变化 {f(activity.gap)}%。</p>
        <p>{activity.challenge}</p>
      </section>}
      {!short && r.scenarios.length > 0 && <section><h2>怎样检验这份判断</h2>
        {r.scenarios.map(([name, text]) => <p key={name}><b>{name}　</b>{text}</p>)}</section>}
      {internal && r.companies?.length > 0 && <section><h2>关注研究　/　{r.companies.length} 家有可用证据</h2>
        {r.companies.map(c => <details key={c.code}><summary>{c.code}　{c.checks[0]}</summary>
          {c.facts.map(x => <Fact key={x.kind} item={x}/>)}{c.checks.slice(1).map(x => <p key={x}>{x}</p>)}
        </details>)}</section>}
      {internal && data.sim_note && <section><h2>模拟组合</h2>{data.sim_note}</section>}
      {internal && r.announcements?.length > 0 && <section><h2>公告核对</h2>
        {r.announcements.map((x,i) => <p key={i}>{x.code}　{x.title} <small>{x.pub_time} · {x.source}</small></p>)}</section>}
      {internal && data.thesis_updates?.length > 0 && <section><h2>重要观点复核</h2>
        {data.thesis_updates.map(x => <p key={x.report_date}><b>{x.status}　</b>{x.report_date}　{x.stance}<br/>{x.criterion && <span>{x.criterion}　{x.outcome}<br/></span>}
          <small>证伪条件　{x.wrong_if || '原文未设定，不能据指数涨跌验证'}</small></p>)}</section>}
      <footer><b>下一步　</b>{r.verify}<br/><small>来源　市场日频台账 · 研究记录，不构成投资建议</small></footer>
    </article>
    <Space wrap style={{marginTop:12}}>
      {!internal && <Button onClick={copy}>复制{labels[edition]}版</Button>}
      <Button onClick={print}>打印{labels[edition]}版 / 保存 PDF</Button>
      {internal && <span>含个人研究资料，仅供本人使用</span>}
    </Space>
  </>;
}
