import React from 'react';
import { Phase } from './dakangDraft';

export interface DakangPalette {
  bg: string;
  text: string;
  titleColor: string;
  muted: string;
  brand: string;
  accent: string;
  gold: string;
  border: string;
  leadBg: string;
  tileBg: string;
  tileBorder: string;
  watchBg: string;
  pillBg: string;
  pillText: string;
  up: string;
  down: string;
  neutral: string;
}

function fmtYi(v: any): string {
  const n = Number(v);
  if (!Number.isFinite(n) || n === 0) return '--';
  if (Math.abs(n) >= 10000) return `${(n / 10000).toFixed(2)}万亿`;
  return `${Math.round(n).toLocaleString()}亿`;
}

function fmtDiffYi(v: any): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return '';
  const sign = n > 0 ? '+' : '';
  return `${sign}${Math.round(n)}亿`;
}

function fmtPct(v: any): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return '--';
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
}

function fmtPx(v: any): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return '';
  return n >= 1000 ? n.toFixed(2) : n.toFixed(2);
}

function pctColor(v: any, pal: DakangPalette): string {
  const n = Number(v);
  if (!Number.isFinite(n) || Math.abs(n) < 0.005) return pal.neutral;
  return n > 0 ? pal.up : pal.down;
}

function SectionLabel({ text, right, pal }: { text: string; right?: string; pal: DakangPalette }) {
  return (
    <div style={{
      display: 'flex',
      justifyContent: 'space-between',
      alignItems: 'baseline',
      gap: 8,
      margin: '14px 0 7px',
    }}>
      <span style={{
        fontSize: 11.5,
        fontWeight: 700,
        color: pal.accent,
        letterSpacing: '0.06em',
      }}>{text}</span>
      {right && (
        <span style={{
          fontSize: 11,
          color: pal.muted,
          fontVariantNumeric: 'tabular-nums',
        }}>{right}</span>
      )}
    </div>
  );
}

function BreadthBar({ up, down, pal }: { up?: number; down?: number; pal: DakangPalette }) {
  const u = Number(up ?? 0);
  const d = Number(down ?? 0);
  const total = u + d;
  if (!total) return null;
  const upPct = Math.max(4, Math.min(96, Math.round((u / total) * 100)));
  return (
    <div style={{ marginTop: 8 }}>
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        fontSize: 11.5,
        marginBottom: 4,
        fontVariantNumeric: 'tabular-nums',
      }}>
        <span style={{ color: pal.up, fontWeight: 700 }}>涨 {u.toLocaleString()} 家（{upPct}%）</span>
        <span style={{ color: pal.down, fontWeight: 700 }}>跌 {d.toLocaleString()} 家</span>
      </div>
      <div style={{
        height: 6,
        borderRadius: 999,
        overflow: 'hidden',
        display: 'flex',
        backgroundColor: pal.border,
      }}>
        <div style={{ width: `${upPct}%`, backgroundColor: pal.up }} />
        <div style={{ flex: 1, backgroundColor: pal.down }} />
      </div>
    </div>
  );
}

function SectorPair({
  upList,
  downList,
  pal,
  upTitle = '领涨方向',
  downTitle = '承压方向',
}: {
  upList: any[];
  downList: any[];
  pal: DakangPalette;
  upTitle?: string;
  downTitle?: string;
}) {
  if (!upList.length && !downList.length) return null;
  return (
    <div style={{
      display: 'grid',
      gridTemplateColumns: upList.length && downList.length ? 'repeat(2, minmax(0, 1fr))' : '1fr',
      gap: 8,
    }}>
      {!!upList.length && (
        <div style={{
          backgroundColor: pal.tileBg,
          border: `1px solid ${pal.tileBorder}`,
          borderRadius: 8,
          padding: '9px 10px',
        }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: pal.up, marginBottom: 6 }}>{upTitle}</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            {upList.slice(0, 4).map((s: any, i: number) => (
              <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 6, fontSize: 12.5 }}>
                <span style={{ color: pal.titleColor, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {s.name}
                </span>
                <span style={{ color: pal.up, fontWeight: 700, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
                  {fmtPct(s.pct)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
      {!!downList.length && (
        <div style={{
          backgroundColor: pal.tileBg,
          border: `1px solid ${pal.tileBorder}`,
          borderRadius: 8,
          padding: '9px 10px',
        }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: pal.down, marginBottom: 6 }}>{downTitle}</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            {downList.slice(0, 4).map((s: any, i: number) => (
              <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 6, fontSize: 12.5 }}>
                <span style={{ color: pal.titleColor, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {s.name}
                </span>
                <span style={{ color: pctColor(s.pct, pal), fontWeight: 700, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
                  {fmtPct(s.pct)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function NewsFactList({
  items,
  pal,
  title,
}: {
  items: Array<{ title: string; meta?: string }>;
  pal: DakangPalette;
  title: string;
}) {
  if (!items.length) return null;
  return (
    <div>
      <SectionLabel text={title} right="客观快讯" pal={pal} />
      <div style={{
        backgroundColor: pal.tileBg,
        border: `1px solid ${pal.tileBorder}`,
        borderRadius: 8,
        padding: '8px 11px',
        display: 'flex',
        flexDirection: 'column',
        gap: 7,
      }}>
        {items.map((item, i) => (
          <div key={i} style={{
            paddingTop: i > 0 ? 7 : 0,
            borderTop: i > 0 ? `1px dashed ${pal.border}` : 'none',
          }}>
            <div style={{ fontSize: 12.5, lineHeight: 1.52, color: pal.titleColor, fontWeight: 500 }}>
              {item.title}
            </div>
            {item.meta && (
              <div style={{ fontSize: 10.5, color: pal.muted, marginTop: 2, fontVariantNumeric: 'tabular-nums' }}>
                {item.meta}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export function PureDataCardBody({
  phase,
  data,
  pal,
}: {
  phase: Phase;
  data: any;
  pal: DakangPalette;
}) {
  if (!data || typeof data !== 'object') return null;

  if (phase === 'morning') {
    const overseas: any[] = data.overseas_intraday || [];
    const anchors: any[] = data.global_anchors || [];
    const fxRates = anchors.filter((a) => a?.category === 'fx' || a?.category === 'rate');
    const ySnap = data.yesterday_snapshot || {};
    const yTop: any[] = ySnap.industry_rank?.top || [];
    const yBot: any[] = ySnap.industry_rank?.bottom || [];
    const yBreadth = ySnap.breadth || {};
    const actions: any[] = data.today_action_strip || [];
    const rawNews: any[] = data.drafts?.card_spec?.news_items || data.overnight_news || [];
    const newsItems = rawNews.slice(0, 3).map((n: any) => ({
      title: String(n.title || n.headline || '').trim(),
      meta: [n.source, n.pub_time].filter(Boolean).join(' · '),
    })).filter((n) => n.title);

    return (
      <div>
        {!!overseas.length && (
          <>
            <SectionLabel text="隔夜外盘与跨市场锚点" pal={pal} />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 7 }}>
              {overseas.slice(0, 6).map((it: any, i: number) => (
                <div key={i} style={{
                  backgroundColor: pal.tileBg,
                  border: `1px solid ${pal.tileBorder}`,
                  borderRadius: 8,
                  padding: '7px 8px',
                  minWidth: 0,
                }}>
                  <div style={{ fontSize: 11, color: pal.muted, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {it.name}
                  </div>
                  <div style={{ fontSize: 13.5, fontWeight: 700, color: pctColor(it.pct, pal), fontVariantNumeric: 'tabular-nums', marginTop: 1 }}>
                    {fmtPct(it.pct)}
                  </div>
                  {it.last != null && (
                    <div style={{ fontSize: 10.5, color: pal.muted, fontVariantNumeric: 'tabular-nums' }}>
                      {fmtPx(it.last)}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </>
        )}

        {!!fxRates.length && (
          <div style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: '4px 12px',
            marginTop: 8,
            padding: '6px 10px',
            backgroundColor: pal.leadBg,
            borderRadius: 7,
            fontSize: 11.5,
            color: pal.text,
            fontVariantNumeric: 'tabular-nums',
          }}>
            {fxRates.slice(0, 3).map((a: any, i: number) => (
              <span key={i}>
                <span style={{ color: pal.muted }}>{a.name} </span>
                <strong style={{ color: pal.titleColor }}>{a.value}</strong>
              </span>
            ))}
          </div>
        )}

        {(ySnap.total_turnover_yi || yTop.length > 0 || yBot.length > 0) && (
          <>
            <SectionLabel
              text="上一交易日 A 股定格"
              right={ySnap.total_turnover_yi ? `成交 ${fmtYi(ySnap.total_turnover_yi)}` : undefined}
              pal={pal}
            />
            <SectorPair upList={yTop} downList={yBot} pal={pal} upTitle="昨日领涨" downTitle="昨日承压" />
            <BreadthBar up={yBreadth.up} down={yBreadth.down} pal={pal} />
          </>
        )}

        {!!actions.length && (
          <>
            <SectionLabel text="今日时间节点" pal={pal} />
            <div style={{
              backgroundColor: pal.watchBg,
              border: `1px solid ${pal.border}`,
              borderLeft: `3px solid ${pal.accent}`,
              borderRadius: 8,
              padding: '8px 11px',
              display: 'flex',
              flexDirection: 'column',
              gap: 5,
            }}>
              {actions.slice(0, 4).map((nd: any, i: number) => (
                <div key={i} style={{ display: 'flex', alignItems: 'baseline', gap: 7, fontSize: 12, lineHeight: 1.5 }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: pal.accent, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
                    {nd.time_window || '今日'}
                  </span>
                  <span style={{ color: pal.titleColor, fontWeight: 500 }}>
                    {nd.tag ? `[${nd.tag}] ` : ''}{nd.title}
                  </span>
                </div>
              ))}
            </div>
          </>
        )}

        <NewsFactList items={newsItems} pal={pal} title="昨夜今晨核心要闻" />
      </div>
    );
  }

  if (phase === 'intraday') {
    const idxs: any[] = data.indices_summary || [];
    const br = data.breadth_summary || {};
    const vol = data.volume_summary || {};
    const upSecs: any[] = data.leaders?.up_sectors || [];
    const dnSecs: any[] = data.leaders?.down_sectors || [];
    const topInflow: any[] = data.capital_summary?.top3_inflow || [];
    const cats = (data.news_catalysts || []).slice(0, 2).map((c: any) => ({
      title: String(c.title || '').trim(),
      meta: [c.source, c.time].filter(Boolean).join(' · '),
    })).filter((c: any) => c.title);

    return (
      <div>
        {!!idxs.length && (
          <>
            <SectionLabel text="核心指数实时快照" pal={pal} />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 7 }}>
              {idxs.slice(0, 4).map((idx: any, i: number) => (
                <div key={i} style={{
                  backgroundColor: pal.tileBg,
                  border: `1px solid ${pal.tileBorder}`,
                  borderRadius: 8,
                  padding: '8px 10px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'baseline',
                  gap: 6,
                }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 11.5, fontWeight: 700, color: pal.titleColor }}>{idx.name}</div>
                    {idx.price != null && (
                      <div style={{ fontSize: 11, color: pal.muted, fontVariantNumeric: 'tabular-nums' }}>{fmtPx(idx.price)}</div>
                    )}
                  </div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: pctColor(idx.pct, pal), fontVariantNumeric: 'tabular-nums' }}>
                    {fmtPct(idx.pct)}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}

        <SectionLabel
          text="量能与盘面广度"
          right={vol.label || undefined}
          pal={pal}
        />
        <div style={{
          backgroundColor: pal.tileBg,
          border: `1px solid ${pal.tileBorder}`,
          borderRadius: 8,
          padding: '9px 11px',
        }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8, fontVariantNumeric: 'tabular-nums' }}>
            <div>
              <div style={{ fontSize: 10.5, color: pal.muted }}>已成交</div>
              <div style={{ fontSize: 13.5, fontWeight: 700, color: pal.titleColor }}>{fmtYi(vol.current_turnover_yi)}</div>
            </div>
            <div>
              <div style={{ fontSize: 10.5, color: pal.muted }}>预计全天</div>
              <div style={{ fontSize: 13.5, fontWeight: 700, color: pal.titleColor }}>
                {fmtYi(vol.est_full_day_yi)}
                {vol.vol_diff_yi != null && (
                  <span style={{ fontSize: 11, marginLeft: 3, color: pctColor(vol.vol_diff_yi, pal) }}>
                    ({fmtDiffYi(vol.vol_diff_yi)})
                  </span>
                )}
              </div>
            </div>
            <div>
              <div style={{ fontSize: 10.5, color: pal.muted }}>涨停 / 跌停</div>
              <div style={{ fontSize: 13.5, fontWeight: 700 }}>
                <span style={{ color: pal.up }}>{br.limit_up_count ?? '--'}</span>
                <span style={{ color: pal.muted }}> / </span>
                <span style={{ color: pal.down }}>{br.limit_down_count ?? '--'}</span>
              </div>
            </div>
          </div>
          <BreadthBar up={br.up_count} down={br.down_count} pal={pal} />
          {br.median_pct != null && (
            <div style={{ marginTop: 6, fontSize: 11.5, color: pal.muted, fontVariantNumeric: 'tabular-nums' }}>
              个股涨跌幅中位数 <strong style={{ color: pctColor(br.median_pct, pal) }}>{fmtPct(br.median_pct)}</strong>
            </div>
          )}
        </div>

        {(upSecs.length > 0 || dnSecs.length > 0) && (
          <>
            <SectionLabel text="行业强弱与主力流向" pal={pal} />
            <SectorPair upList={upSecs} downList={dnSecs} pal={pal} />
          </>
        )}

        {!!topInflow.length && (
          <div style={{
            marginTop: 8,
            padding: '7px 10px',
            backgroundColor: pal.leadBg,
            borderRadius: 7,
            fontSize: 11.5,
            lineHeight: 1.55,
            color: pal.text,
            fontVariantNumeric: 'tabular-nums',
          }}>
            <span style={{ color: pal.muted }}>主力净流入居前：</span>
            {topInflow.slice(0, 3).map((x: any, i: number) => (
              <span key={i} style={{ marginRight: 8 }}>
                <strong style={{ color: pal.titleColor }}>{x.name}</strong>{' '}
                <span style={{ color: pctColor(x.net_inflow_yi, pal), fontWeight: 700 }}>
                  {x.net_inflow_yi > 0 ? '+' : ''}{x.net_inflow_yi}亿
                </span>
              </span>
            ))}
          </div>
        )}

        <NewsFactList items={cats} pal={pal} title="盘中核心催化" />
      </div>
    );
  }

  // phase === 'review'
  const idxs: any[] = data.indices || [];
  const br = data.breadth || {};
  const topInds: any[] = data.industry_top || [];
  const botInds: any[] = data.industry_bottom || [];
  const ladder: any[] = data.client_card?.ladder_summary || [];
  const cats = (data.news_catalysts || []).slice(0, 2).map((c: any) => ({
    title: String(c.title || '').trim(),
    meta: [c.source, c.pub_time].filter(Boolean).join(' · '),
  })).filter((c: any) => c.title);

  return (
    <div>
      {!!idxs.length && (
        <>
          <SectionLabel text="核心宽基收盘定格" pal={pal} />
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 7 }}>
            {idxs.slice(0, 6).map((idx: any, i: number) => (
              <div key={i} style={{
                backgroundColor: pal.tileBg,
                border: `1px solid ${pal.tileBorder}`,
                borderRadius: 8,
                padding: '7px 8px',
                minWidth: 0,
              }}>
                <div style={{ fontSize: 11, color: pal.muted, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {idx.name}
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: pctColor(idx.pct, pal), fontVariantNumeric: 'tabular-nums', marginTop: 1 }}>
                  {fmtPct(idx.pct)}
                </div>
                {idx.price != null && (
                  <div style={{ fontSize: 10.5, color: pal.muted, fontVariantNumeric: 'tabular-nums' }}>
                    {fmtPx(idx.price)}
                  </div>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      <SectionLabel
        text="量能与赚钱效应"
        right={data.turnover_diff_yi != null ? `较昨日 ${fmtDiffYi(data.turnover_diff_yi)}` : undefined}
        pal={pal}
      />
      <div style={{
        backgroundColor: pal.tileBg,
        border: `1px solid ${pal.tileBorder}`,
        borderRadius: 8,
        padding: '9px 11px',
      }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8, fontVariantNumeric: 'tabular-nums' }}>
          <div>
            <div style={{ fontSize: 10.5, color: pal.muted }}>两市成交</div>
            <div style={{ fontSize: 13.5, fontWeight: 700, color: pal.titleColor }}>{fmtYi(data.total_turnover_yi)}</div>
          </div>
          <div>
            <div style={{ fontSize: 10.5, color: pal.muted }}>涨停 / 跌停</div>
            <div style={{ fontSize: 13.5, fontWeight: 700 }}>
              <span style={{ color: pal.up }}>{br.limit_up ?? '--'}</span>
              <span style={{ color: pal.muted }}> / </span>
              <span style={{ color: pal.down }}>{br.limit_down ?? '--'}</span>
            </div>
          </div>
          <div>
            <div style={{ fontSize: 10.5, color: pal.muted }}>封板率 / 连板</div>
            <div style={{ fontSize: 13, fontWeight: 700, color: pal.titleColor }}>
              {br.seal_rate_pct != null ? `${br.seal_rate_pct}%` : '--'}
              {br.max_board != null ? ` · ${br.max_board}板` : ''}
            </div>
          </div>
        </div>
        <BreadthBar up={br.up} down={br.down} pal={pal} />
        {(br.prev_zt_red_rate_pct != null || br.prev_zt_premium_pct != null || br.broken != null) && (
          <div style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: '4px 12px',
            marginTop: 7,
            fontSize: 11.5,
            color: pal.muted,
            fontVariantNumeric: 'tabular-nums',
          }}>
            {br.prev_zt_red_rate_pct != null && (
              <span>昨涨停今收红 <strong style={{ color: pal.up }}>{br.prev_zt_red_rate_pct}%</strong></span>
            )}
            {br.prev_zt_premium_pct != null && (
              <span>昨涨停溢价 <strong style={{ color: pctColor(br.prev_zt_premium_pct, pal) }}>{fmtPct(br.prev_zt_premium_pct)}</strong></span>
            )}
            {br.broken != null && (
              <span>炸板 <strong style={{ color: pal.titleColor }}>{br.broken}家</strong></span>
            )}
          </div>
        )}
      </div>

      {(topInds.length > 0 || botInds.length > 0) && (
        <>
          <SectionLabel text="行业强弱风向标" pal={pal} />
          <SectorPair upList={topInds} downList={botInds} pal={pal} />
        </>
      )}

      {!!ladder.length && (
        <>
          <SectionLabel text="连板梯队" pal={pal} />
          <div style={{
            backgroundColor: pal.leadBg,
            borderRadius: 8,
            padding: '8px 10px',
            display: 'flex',
            flexDirection: 'column',
            gap: 5,
            fontSize: 12,
            lineHeight: 1.5,
          }}>
            {ladder.slice(0, 3).map((tier: any, i: number) => (
              <div key={i} style={{ display: 'flex', gap: 7, alignItems: 'baseline' }}>
                <span style={{
                  fontSize: 11,
                  fontWeight: 700,
                  color: pal.pillText,
                  backgroundColor: pal.pillBg,
                  borderRadius: 4,
                  padding: '0 6px',
                  flexShrink: 0,
                }}>
                  {tier.label}({tier.total_count})
                </span>
                <span style={{ color: pal.titleColor }}>{(tier.stocks || []).slice(0, 5).join('、')}</span>
              </div>
            ))}
          </div>
        </>
      )}

      <NewsFactList items={cats} pal={pal} title="当日核心催化" />
    </div>
  );
}
