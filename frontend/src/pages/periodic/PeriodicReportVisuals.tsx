import React from 'react';
import { CardPalette } from '../../components/ClientCardTheme';
import { fmtPct } from '../../api';

const SERIES_PALETTE_LIGHT = ['#1D4ED8', '#DC2626', '#D97706', '#059669', '#7C3AED'];
const SERIES_PALETTE_DARK = ['#60A5FA', '#F87171', '#FBBF24', '#34D399', '#C084FC'];

const pctTextColor = (v: number | null | undefined, palette: CardPalette): string => {
  if (v == null || Number.isNaN(Number(v))) return palette.mutedText;
  return Number(v) >= 0 ? palette.upText : palette.downText;
};

/** 1. 封面下方 6 大核心宽基（3×2，含深证综指）+ 量能摘要条 */
export const IndexKpiStrip: React.FC<{
  indices: any[];
  turnover: any;
  palette: CardPalette;
}> = ({ indices, turnover, palette }) => {
  const showIdx = (indices || []).slice(0, 6);
  if (showIdx.length === 0) return null;

  return (
    <div style={{ padding: '12px 18px 0' }}>
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
          gap: 8,
        }}
      >
        {showIdx.map((idx) => {
          const up = Number(idx.period_pct || 0) >= 0;
          return (
            <div
              key={idx.symbol}
              style={{
                background: palette.panelBg,
                border: palette.panelBorder,
                borderTop: `2.5px solid ${up ? palette.upBarFill : palette.downBarFill}`,
                borderRadius: 7,
                padding: '7px 10px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 6,
              }}
            >
              <div>
                <div style={{ fontSize: 11, color: palette.mutedText, fontWeight: 600 }}>
                  {idx.name}
                </div>
                <div style={{ fontSize: 10, color: palette.mutedText, marginTop: 2 }}>
                  回撤 {idx.max_drawdown_pct}%
                </div>
              </div>
              <div
                className="financial-num"
                style={{ fontSize: 15.5, fontWeight: 800, color: pctTextColor(idx.period_pct, palette), lineHeight: 1.2 }}
              >
                {fmtPct(idx.period_pct)}
              </div>
            </div>
          );
        })}
      </div>
      {turnover?.avg_turnover_yi != null && (
        <div
          style={{
            marginTop: 8,
            background: palette.panelBg,
            border: palette.panelBorder,
            borderRadius: 7,
            padding: '6px 12px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            fontSize: 11.5,
          }}
        >
          <span style={{ color: palette.mutedText, fontWeight: 600 }}>
            两市日均成交额：
            <b className="financial-num" style={{ color: palette.cardText, fontSize: 13 }}>
              {Math.round(turnover.avg_turnover_yi)}亿元
            </b>
          </span>
          <span style={{ color: turnover?.diff_pct != null ? pctTextColor(turnover.diff_pct, palette) : palette.mutedText, fontWeight: 700 }}>
            {turnover?.diff_pct != null
              ? `较前期 ${turnover.diff_pct >= 0 ? '+' : ''}${turnover.diff_pct}%`
              : turnover?.avg_sentiment_temp != null
                ? `市场均温 ${Math.round(turnover.avg_sentiment_temp)}°`
                : '全市场量能'}
          </span>
        </div>
      )}
    </div>
  );
};

/** 2. 纯矢量 SVG 归一化多指数走势图（100% 支持 2x Retina PNG 导出） */
export const NormalizedCurveSvg: React.FC<{
  indexChart: any;
  palette: CardPalette;
}> = ({ indexChart, palette }) => {
  const dates: string[] = indexChart?.dates || [];
  const rawSeries: any[] = indexChart?.series || [];
  if (dates.length < 2 || rawSeries.length === 0) return null;

  const pickedNames = ['上证综指', '深证综指', '沪深300', '创业板指', '科创50'];
  const series = rawSeries.filter((s) => pickedNames.includes(s.name)).slice(0, 5);
  const activeSeries = series.length > 0 ? series : rawSeries.slice(0, 5);

  const allVals: number[] = [0];
  for (const s of activeSeries) {
    for (const v of s.data || []) {
      if (typeof v === 'number' && !Number.isNaN(v)) allVals.push(v);
    }
  }
  const minV = Math.min(...allVals);
  const maxV = Math.max(...allVals);
  const pad = Math.max(0.8, (maxV - minV) * 0.14);
  const yMin = minV - pad;
  const yMax = maxV + pad;
  const ySpan = Math.max(0.1, yMax - yMin);

  const W = 678;
  const H = 164;
  const padL = 40;
  const padR = 54;
  const padT = 12;
  const padB = 22;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xOf = (i: number) => padL + (i / Math.max(1, dates.length - 1)) * plotW;
  const yOf = (v: number) => padT + ((yMax - v) / ySpan) * plotH;
  const zeroY = yOf(0);
  const colors = palette.isDark ? SERIES_PALETTE_DARK : SERIES_PALETTE_LIGHT;
  const gridStroke = palette.isDark ? 'rgba(148,163,184,0.16)' : '#E2E8F0';
  const axisText = palette.mutedText;

  const yTicks = [yMax, 0, yMin];
  const xTickIdx = Array.from(new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1]));

  return (
    <div
      style={{
        background: palette.subtleBg,
        border: palette.panelBorder,
        borderRadius: 7,
        padding: '9px 10px 6px',
        marginBottom: 10,
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 6,
          marginBottom: 6,
        }}
      >
        <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>
          核心宽基归一化走势对比（基准=0%）
        </span>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {activeSeries.map((s, idx) => {
            const vals = (s.data || []).filter((x: any) => typeof x === 'number');
            const last = vals.length ? vals[vals.length - 1] : null;
            return (
              <span key={s.name} style={{ fontSize: 10.5, color: palette.subText, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span style={{ width: 8, height: 2.5, borderRadius: 2, background: colors[idx % colors.length], display: 'inline-block' }} />
                {s.name}
                {last != null && (
                  <b style={{ color: pctTextColor(last, palette) }}>
                    {last >= 0 ? '+' : ''}{Number(last).toFixed(1)}%
                  </b>
                )}
              </span>
            );
          })}
        </div>
      </div>

      <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ display: 'block', overflow: 'visible' }}>
        {yTicks.map((tv, idx) => {
          const y = yOf(tv);
          const isZero = Math.abs(tv) < 0.001;
          return (
            <g key={idx}>
              <line
                x1={padL}
                x2={W - padR}
                y1={y}
                y2={y}
                stroke={isZero ? (palette.isDark ? '#64748B' : '#94A3B8') : gridStroke}
                strokeWidth={isZero ? 1 : 0.8}
                strokeDasharray={isZero ? '4 3' : '2 3'}
              />
              <text x={padL - 5} y={y + 3.5} textAnchor="end" fontSize={9.5} fill={axisText}>
                {tv >= 0 ? `+${tv.toFixed(1)}%` : `${tv.toFixed(1)}%`}
              </text>
            </g>
          );
        })}

        {xTickIdx.map((ti) => (
          <text
            key={ti}
            x={xOf(ti)}
            y={H - 5}
            textAnchor={ti === 0 ? 'start' : ti === dates.length - 1 ? 'end' : 'middle'}
            fontSize={9.5}
            fill={axisText}
          >
            {String(dates[ti] || '').slice(5)}
          </text>
        ))}

        {activeSeries.map((s, idx) => {
          const pts: Array<{ x: number; y: number; v: number }> = [];
          (s.data || []).forEach((v: any, i: number) => {
            if (typeof v === 'number' && !Number.isNaN(v)) {
              pts.push({ x: xOf(i), y: yOf(v), v });
            }
          });
          if (pts.length < 2) return null;
          const d = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
          const last = pts[pts.length - 1];
          const c = colors[idx % colors.length];
          return (
            <g key={s.name}>
              <path d={d} fill="none" stroke={c} strokeWidth={idx === 1 ? 2.2 : 1.7} strokeLinecap="round" strokeLinejoin="round" />
              <circle cx={last.x} cy={last.y} r={3} fill={c} />
              <text
                x={W - padR + 5}
                y={Math.max(padT + 8, Math.min(H - padB, last.y + 3))}
                fontSize={9.5}
                fontWeight="700"
                fill={c}
              >
                {last.v >= 0 ? '+' : ''}{last.v.toFixed(1)}%
              </text>
            </g>
          );
        })}
        <circle cx={padL} cy={zeroY} r={1.8} fill={axisText} />
      </svg>
    </div>
  );
};

/** 3. 沪深300 PE估值 vs EPS盈利归因分解条 */
export const AttributionWaterfallBar: React.FC<{
  attribution: any;
  palette: CardPalette;
}> = ({ attribution, palette }) => {
  if (!attribution?.available) return null;
  const pe = Number(attribution.pe_contribution_pct || 0);
  const eps = Number(attribution.eps_contribution_pct || 0);
  const tot = Number(attribution.total_pct || 0);
  const maxAbs = Math.max(Math.abs(pe), Math.abs(eps), Math.abs(tot), 1);

  const items = [
    { label: `估值 PE 贡献（${attribution.start_pe}x→${attribution.end_pe}x）`, val: pe },
    { label: '盈利 EPS 贡献（基本面兑现）', val: eps },
  ];

  return (
    <div
      style={{
        background: palette.verifBg,
        border: palette.verifBorder,
        borderRadius: 7,
        padding: '8px 11px',
        marginBottom: 10,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.verifTitle }}>
          沪深300 收益拆解：{attribution.driver_label}
        </span>
        <span className="financial-num" style={{ fontSize: 11.5, fontWeight: 700, color: pctTextColor(tot, palette) }}>
          总涨跌 {fmtPct(tot)}
        </span>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        {items.map((it) => {
          const w = Math.max(8, Math.min(100, (Math.abs(it.val) / maxAbs) * 100));
          const isUp = it.val >= 0;
          return (
            <div key={it.label}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 3 }}>
                <span style={{ color: palette.subText }}>{it.label}</span>
                <b className="financial-num" style={{ color: isUp ? palette.upText : palette.downText }}>
                  {fmtPct(it.val)}
                </b>
              </div>
              <div style={{ height: 6, borderRadius: 3, background: isUp ? palette.upBarTrack : palette.downBarTrack, overflow: 'hidden' }}>
                <div style={{ width: `${w}%`, height: '100%', background: isUp ? palette.upBarFill : palette.downBarFill, borderRadius: 3 }} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

/** 4. 全球大类资产同期收益双向对比条 */
export const CrossAssetBarChart: React.FC<{
  crossAssets: any[];
  palette: CardPalette;
}> = ({ crossAssets, palette }) => {
  if (!crossAssets || crossAssets.length === 0) return null;
  const maxAbs = Math.max(...crossAssets.map((a) => Math.abs(Number(a.period_pct || 0))), 1);

  return (
    <div
      style={{
        background: palette.subtleBg,
        border: palette.panelBorder,
        borderRadius: 7,
        padding: '8px 11px',
        marginBottom: 10,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>
          全球大类资产同期坐标（CNY 场内 ETF）
        </span>
        <span style={{ fontSize: 10.5, color: palette.mutedText }}>跨资产比价参照</span>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
        {crossAssets.map((a) => {
          const val = Number(a.period_pct || 0);
          const up = val >= 0;
          const pctW = Math.max(4, Math.min(100, (Math.abs(val) / maxAbs) * 100));
          return (
            <div key={a.symbol} style={{ display: 'grid', gridTemplateColumns: '88px 1fr 56px', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 11.5, fontWeight: 600, color: palette.cardText }}>{a.name}</span>
              <div style={{ height: 7, borderRadius: 4, background: palette.isDark ? 'rgba(255,255,255,0.06)' : '#E2E8F0', overflow: 'hidden' }}>
                <div style={{ width: `${pctW}%`, height: '100%', borderRadius: 4, background: up ? palette.upBarFill : palette.downBarFill }} />
              </div>
              <span className="financial-num" style={{ fontSize: 11.5, fontWeight: 700, textAlign: 'right', color: up ? palette.upText : palette.downText }}>
                {fmtPct(val)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
};

/** 5. 行业红黑榜双向条 + 市场风格宽度诊断条 */
export const IndustryDivergingBars: React.FC<{
  industries: any;
  styleDiag: any;
  palette: CardPalette;
}> = ({ industries, styleDiag, palette }) => {
  const top: any[] = (industries?.top || []).slice(0, 5);
  const bottom: any[] = (industries?.bottom || []).slice(0, 5);
  if (top.length === 0 && bottom.length === 0) return null;

  const maxTop = Math.max(...top.map((x) => Math.abs(Number(x.period_pct || 0))), 1);
  const maxBot = Math.max(...bottom.map((x) => Math.abs(Number(x.period_pct || 0))), 1);

  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <div style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '8px 10px' }}>
          <div style={{ fontSize: 11.5, fontWeight: 700, color: palette.upText, marginBottom: 6 }}>
            行业领涨前五（区间复利）
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            {top.map((ind) => {
              const v = Number(ind.period_pct || 0);
              const w = Math.max(8, Math.min(100, (Math.abs(v) / maxTop) * 100));
              return (
                <div key={ind.name}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 2 }}>
                    <span style={{ color: palette.cardText, fontWeight: 600 }}>
                      {ind.name}
                      {ind.avg_crowding_pct != null && (
                        <span style={{ fontSize: 10, color: palette.mutedText, fontWeight: 400, marginLeft: 4 }}>
                          拥挤{ind.avg_crowding_pct}%
                        </span>
                      )}
                    </span>
                    <b className="financial-num" style={{ color: palette.upText }}>{fmtPct(v)}</b>
                  </div>
                  <div style={{ height: 5, borderRadius: 3, background: palette.upBarTrack, overflow: 'hidden' }}>
                    <div style={{ width: `${w}%`, height: '100%', background: palette.upBarFill, borderRadius: 3 }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '8px 10px' }}>
          <div style={{ fontSize: 11.5, fontWeight: 700, color: palette.downText, marginBottom: 6 }}>
            行业回调靠前（风险释放）
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
            {bottom.map((ind) => {
              const v = Number(ind.period_pct || 0);
              const w = Math.max(8, Math.min(100, (Math.abs(v) / maxBot) * 100));
              return (
                <div key={ind.name}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 2 }}>
                    <span style={{ color: palette.cardText, fontWeight: 600 }}>{ind.name}</span>
                    <b className="financial-num" style={{ color: v >= 0 ? palette.upText : palette.downText }}>
                      {fmtPct(v)}
                    </b>
                  </div>
                  <div style={{ height: 5, borderRadius: 3, background: v >= 0 ? palette.upBarTrack : palette.downBarTrack, overflow: 'hidden' }}>
                    <div style={{ width: `${w}%`, height: '100%', background: v >= 0 ? palette.upBarFill : palette.downBarFill, borderRadius: 3 }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {styleDiag && (styleDiag.style_tag || styleDiag.industry_dispersion != null) && (
        <div
          style={{
            marginTop: 7,
            padding: '5px 10px',
            borderRadius: 6,
            background: palette.subtleBg,
            border: palette.panelBorder,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            fontSize: 11,
            color: palette.subText,
          }}
        >
          <span>
            风格诊断：<b style={{ color: palette.cardText }}>{styleDiag.style_tag}</b> · {styleDiag.structure_tag}
          </span>
          <span>
            成长-大盘剪刀差 <b className="financial-num" style={{ color: pctTextColor(styleDiag.growth_vs_value, palette) }}>{fmtPct(styleDiag.growth_vs_value)}</b>
            {styleDiag.industry_dispersion != null && (
              <> · 行业首尾极差 <b className="financial-num" style={{ color: palette.cardText }}>{styleDiag.industry_dispersion}%</b></>
            )}
            {styleDiag.avg_up_ratio_pct != null && (
              <> · 日均红盘率 <b className="financial-num" style={{ color: palette.cardText }}>{styleDiag.avg_up_ratio_pct}%</b></>
            )}
          </span>
        </div>
      )}
    </div>
  );
};

/** 6. 周报专属：上周周一~周五 5 日节奏条 */
export const WeeklyRhythmStrip: React.FC<{
  weeklyRhythm: any[];
  palette: CardPalette;
}> = ({ weeklyRhythm, palette }) => {
  if (!weeklyRhythm || weeklyRhythm.length === 0) return null;
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: `repeat(${Math.min(5, weeklyRhythm.length)}, minmax(0, 1fr))`,
        gap: 6,
        marginBottom: 10,
      }}
    >
      {weeklyRhythm.slice(0, 5).map((d) => (
        <div
          key={d.date}
          style={{
            background: palette.subtleBg,
            border: palette.panelBorder,
            borderRadius: 6,
            padding: '6px 7px',
            textAlign: 'center',
          }}
        >
          <div style={{ fontSize: 11, fontWeight: 700, color: palette.cardText }}>
            {d.weekday} <span style={{ fontSize: 9.5, fontWeight: 400, color: palette.mutedText }}>{String(d.date || '').slice(5)}</span>
          </div>
          <div className="financial-num" style={{ fontSize: 12, fontWeight: 700, color: pctTextColor(d.sh_pct, palette), marginTop: 2 }}>
            沪 {d.sh_pct != null ? fmtPct(d.sh_pct) : '--'}
          </div>
          <div className="financial-num" style={{ fontSize: 10.5, color: pctTextColor(d.cy_pct, palette) }}>
            创 {d.cy_pct != null ? fmtPct(d.cy_pct) : '--'}
          </div>
          {(d.turnover_yi != null || d.sentiment_temp != null) && (
            <div style={{ fontSize: 9.5, color: palette.mutedText, marginTop: 2 }}>
              {d.turnover_yi != null ? `${Math.round(d.turnover_yi)}亿` : ''}{d.sentiment_temp != null ? ` · ${Math.round(d.sentiment_temp)}°` : ''}
            </div>
          )}
        </div>
      ))}
    </div>
  );
};

/** 7. 年报专属：去年 Q1~Q4 季度节奏条 */
export const AnnualQuartersStrip: React.FC<{
  annualQuarters: any[];
  palette: CardPalette;
}> = ({ annualQuarters, palette }) => {
  if (!annualQuarters || annualQuarters.length === 0) return null;
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: `repeat(${Math.min(4, annualQuarters.length)}, minmax(0, 1fr))`,
        gap: 8,
        marginBottom: 10,
      }}
    >
      {annualQuarters.map((q) => (
        <div key={q.quarter} style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '7px 9px' }}>
          <div style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText, marginBottom: 3 }}>{q.quarter}</div>
          <div style={{ fontSize: 11.5 }}>
            沪深300 <b className="financial-num" style={{ color: pctTextColor(q.hs300_pct, palette) }}>{fmtPct(q.hs300_pct)}</b>
          </div>
          <div style={{ fontSize: 11 }}>
            创业板 <b className="financial-num" style={{ color: pctTextColor(q.cy_pct, palette) }}>{fmtPct(q.cy_pct)}</b>
          </div>
          <div style={{ fontSize: 10, color: palette.mutedText, marginTop: 2 }}>
            回撤 {q.hs300_max_dd}% · {q.style_note}
          </div>
        </div>
      ))}
    </div>
  );
};

/** 8. 第二幕核心视觉：ERP 5年历史分位标尺 + 宏观四维罗盘打分 + 6大二阶导胶囊 */
export const MacroCompassVisual: React.FC<{
  macro: any;
  palette: CardPalette;
}> = ({ macro, palette }) => {
  const erp = macro?.erp || {};
  const liq = macro?.liquidity || {};
  const cyc = macro?.cycle || {};
  const compass = macro?.compass || {};
  const pillars: any[] = compass.pillars || [];
  const erpPct = typeof erp.erp_percentile_5y === 'number' ? Math.max(0, Math.min(100, erp.erp_percentile_5y)) : null;

  const scoreColor = (s: number) => (s >= 65 ? palette.upBarFill : s <= 35 ? palette.downBarFill : '#D97706');

  const kpis = [
    { label: '10Y中债', val: erp.cn10y_yield != null ? `${erp.cn10y_yield}%` : '--', sub: `10-2Y ${erp.cn_10y_2y_spread_bp ?? '--'}bp` },
    { label: '10Y美债', val: erp.us10y_yield != null ? `${erp.us10y_yield}%` : '--', sub: `利差 ${erp.cn_us_spread_bp ?? '--'}bp` },
    { label: '制造业PMI', val: cyc.mfg_pmi != null ? `${cyc.mfg_pmi}` : '--', sub: `3月斜率 ${cyc.pmi_3m_slope != null ? `${cyc.pmi_3m_slope >= 0 ? '+' : ''}${cyc.pmi_3m_slope}` : '--'}` },
    { label: 'M1-M2剪刀差', val: liq.m1_m2_scissors != null ? `${liq.m1_m2_scissors}%` : '--', sub: `3月变化 ${liq.m1_m2_3m_slope != null ? `${liq.m1_m2_3m_slope >= 0 ? '+' : ''}${liq.m1_m2_3m_slope}pct` : '--'}` },
    { label: '出口同比', val: cyc.exports_yoy != null ? `${cyc.exports_yoy}%` : '--', sub: cyc.exports_surprise != null ? `预期差 ${cyc.exports_surprise >= 0 ? '+' : ''}${cyc.exports_surprise}` : '外需景气' },
    { label: '两市融资', val: liq.margin_balance_yi != null ? `${Math.round(liq.margin_balance_yi)}亿` : '--', sub: liq.margin_5d_diff_yi != null ? `5日 ${liq.margin_5d_diff_yi >= 0 ? '+' : ''}${liq.margin_5d_diff_yi}` : '杠杆偏好' },
  ];

  return (
    <div style={{ marginBottom: 10 }}>
      {erpPct != null && (
        <div style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '8px 11px', marginBottom: 8 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
            <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>
              沪深300 股权风险溢价（ERP）近5年赔率标尺
            </span>
            <span className="financial-num" style={{ fontSize: 12, fontWeight: 800, color: erpPct >= 65 ? palette.upText : palette.cardText }}>
              ERP {erp.erp_pct}% · {erpPct}%分位（PE {erp.hs300_pe}x）
            </span>
          </div>
          <div style={{ position: 'relative', height: 10, borderRadius: 5, background: 'linear-gradient(90deg, #10B981 0%, #F59E0B 50%, #EF4444 100%)', marginBottom: 4 }}>
            <div
              style={{
                position: 'absolute',
                left: `calc(${erpPct}% - 6px)`,
                top: -2,
                width: 12,
                height: 14,
                borderRadius: 3,
                background: palette.isDark ? '#F8FAFC' : '#0F172A',
                border: `2px solid ${palette.isDark ? '#0F172A' : '#FFFFFF'}`,
              }}
            />
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, color: palette.mutedText }}>
            <span>0% 偏贵拥挤区</span>
            <span>50% 历史中枢</span>
            <span>100% 高赔率击球区</span>
          </div>
        </div>
      )}

      {pillars.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 7, marginBottom: 8 }}>
          {pillars.map((p) => (
            <div key={p.key} style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 6, padding: '7px 8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
                <span style={{ fontSize: 10.5, fontWeight: 600, color: palette.subText }}>{p.label}</span>
                <b className="financial-num" style={{ fontSize: 13, color: scoreColor(p.score) }}>{p.score}</b>
              </div>
              <div style={{ height: 5, borderRadius: 3, background: palette.isDark ? 'rgba(255,255,255,0.08)' : '#E2E8F0', overflow: 'hidden' }}>
                <div style={{ width: `${p.score}%`, height: '100%', background: scoreColor(p.score), borderRadius: 3 }} />
              </div>
              <div style={{ fontSize: 9.5, color: palette.mutedText, marginTop: 3 }}>{p.hint}</div>
            </div>
          ))}
        </div>
      )}

      {compass.core_contradiction && (
        <div
          style={{
            marginBottom: 8,
            padding: '6px 10px',
            borderRadius: 6,
            background: palette.varBg,
            borderLeft: palette.varBorder,
            fontSize: 11.5,
            fontWeight: 600,
            color: palette.cardText,
          }}
        >
          {compass.core_contradiction}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(6, minmax(0, 1fr))', gap: 5 }}>
        {kpis.map((k) => (
          <div key={k.label} style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 6, padding: '5px 6px', textAlign: 'center' }}>
            <div style={{ fontSize: 9.5, color: palette.mutedText }}>{k.label}</div>
            <div className="financial-num" style={{ fontSize: 12, fontWeight: 700, color: palette.cardText, marginTop: 1 }}>{k.val}</div>
            <div style={{ fontSize: 9, color: palette.mutedText, marginTop: 1 }}>{k.sub}</div>
          </div>
        ))}
      </div>
    </div>
  );
};

/** 9. 宏观象限 → 四大风格传导信号灯（2×2 卡片） */
export const TransmissionGrid: React.FC<{
  matrix: any[];
  palette: CardPalette;
}> = ({ matrix, palette }) => {
  if (!matrix || matrix.length === 0) return null;
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 7, marginTop: 8 }}>
      {matrix.slice(0, 4).map((t) => {
        const s = String(t.stance || '');
        const isFav = s.includes('占优') || s.includes('转暖');
        const isWeak = s.includes('承压') || s.includes('偏弱');
        const pillBg = isFav ? palette.tagWarmBg : isWeak ? palette.tagColdBg : palette.pillNeutralBg;
        const pillText = isFav ? palette.tagWarmText : isWeak ? palette.tagColdText : palette.pillNeutralText;
        return (
          <div key={t.bucket} style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 6, padding: '7px 9px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4, marginBottom: 3 }}>
              <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>{t.bucket}</span>
              <span style={{ fontSize: 10, fontWeight: 700, padding: '1px 6px', borderRadius: 999, background: pillBg, color: pillText, whiteSpace: 'nowrap' }}>
                {t.stance}
              </span>
            </div>
            <div style={{ fontSize: 11, lineHeight: 1.5, color: palette.subText }}>{t.macro_driver}</div>
          </div>
        );
      })}
    </div>
  );
};

/** 10. 年报专属：下年沪深300 3×3 赔率热力矩阵 */
export const AnnualMatrixHeatmap: React.FC<{
  annualMatrix: any;
  palette: CardPalette;
}> = ({ annualMatrix, palette }) => {
  if (!annualMatrix?.available || !(annualMatrix.rows || []).length) return null;
  const borderCol = palette.isDark ? 'rgba(212,180,106,0.2)' : '#CBD5E1';

  return (
    <div style={{ marginTop: 8, background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '8px 10px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>
          下年沪深300 白盒赔率矩阵（PE分位 × EPS增速）
        </span>
        <span style={{ fontSize: 10.5, color: palette.mutedText }}>当前基准 PE {annualMatrix.current_pe}x</span>
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
        <thead>
          <tr>
            <th style={{ textAlign: 'left', padding: '5px 7px', border: `1px solid ${borderCol}`, color: palette.mutedText }}>估值假设 \ 盈利增速</th>
            {(annualMatrix.col_headers || []).map((h: string) => (
              <th key={h} style={{ textAlign: 'right', padding: '5px 7px', border: `1px solid ${borderCol}`, color: palette.mutedText }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(annualMatrix.rows || []).map((row: any) => (
            <tr key={row.row_label}>
              <td style={{ padding: '5px 7px', border: `1px solid ${borderCol}`, fontWeight: 600, color: palette.cardText }}>
                {row.row_label}（{row.target_pe}x）
              </td>
              {(row.cells || []).map((cell: any) => {
                const v = Number(cell.return_pct || 0);
                const bg = v >= 12 ? palette.upPillBg : v <= -8 ? palette.downPillBg : 'transparent';
                return (
                  <td
                    key={cell.eps_label}
                    className="financial-num"
                    style={{
                      textAlign: 'right',
                      padding: '5px 7px',
                      border: `1px solid ${borderCol}`,
                      fontWeight: 800,
                      color: v >= 0 ? palette.upText : palette.downText,
                      background: bg,
                    }}
                  >
                    {v >= 0 ? '+' : ''}{v}%
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

/** 11. 展望期关键时间轴（周报含打新雷达 / 月报含催化日历 / 年报含四季路线图） */
export const ForecastTimelineStrip: React.FC<{
  granularity: string;
  upcomingCal: any[];
  ipoDigest: any;
  annualRoadmap: any[];
  palette: CardPalette;
}> = ({ granularity, upcomingCal, ipoDigest, annualRoadmap, palette }) => {
  if (granularity === 'annual' && (annualRoadmap || []).length > 0) {
    return (
      <div style={{ marginTop: 8, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 7 }}>
        {annualRoadmap.map((r: any) => (
          <div key={r.quarter} style={{ background: palette.subtleBg, border: palette.panelBorder, borderRadius: 6, padding: '7px 9px' }}>
            <div style={{ fontSize: 11.5, fontWeight: 700, color: palette.sectionTitle, marginBottom: 2 }}>
              {r.quarter} · {r.theme}
            </div>
            <div style={{ fontSize: 10.5, color: palette.subText, lineHeight: 1.5 }}>
              {Array.isArray(r.milestones) ? r.milestones.join('；') : r.milestones}
            </div>
          </div>
        ))}
      </div>
    );
  }

  const events = (upcomingCal || []).slice(0, 4);
  if (events.length === 0 && !ipoDigest?.available) return null;

  return (
    <div style={{ marginTop: 8, background: palette.subtleBg, border: palette.panelBorder, borderRadius: 7, padding: '8px 10px' }}>
      <div style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText, marginBottom: 5 }}>
        展望期关键催化节点{granularity === 'weekly' && ipoDigest?.available ? ` · 打新：${ipoDigest.summary}` : ''}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
        {events.map((ev: any, i: number) => (
          <div
            key={`${ev.date}-${ev.event}-${i}`}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 6,
              padding: '4px 7px',
              borderRadius: 5,
              background: palette.panelBg,
              border: palette.panelBorder,
              fontSize: 10.5,
            }}
          >
            <span style={{ color: palette.cardText, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              [{ev.region}] {ev.event}
            </span>
            <span className="financial-num" style={{ color: palette.mutedText, whiteSpace: 'nowrap', fontSize: 10 }}>
              {String(ev.date || '').slice(5)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

/** 12. 市场情绪温度半圆仪表盘（纯矢量 SVG，100% 兼容 2x PNG 导出） */
export const SentimentGaugeSvg: React.FC<{
  turnover: any;
  styleDiag: any;
  palette: CardPalette;
}> = ({ turnover, styleDiag, palette }) => {
  const rawTemp = turnover?.avg_sentiment_temp;
  if (rawTemp == null || Number.isNaN(Number(rawTemp))) return null;
  const temp = Math.max(0, Math.min(100, Number(rawTemp)));

  const zone =
    temp < 25
      ? { label: '冰点防守区', color: '#2563EB', hint: '情绪极度低迷，左侧赔率逐步显现' }
      : temp < 50
        ? { label: '偏冷蓄势区', color: '#0EA5E9', hint: '场内分歧收敛，适合围绕主线逢低布局' }
        : temp < 75
          ? { label: '温热轮动区', color: '#D97706', hint: '赚钱效应活跃，注意控制追高节奏' }
          : { label: '过热警惕区', color: '#DC2626', hint: '短线筹码拥挤，警惕情绪退潮波动' };

  const cx = 64;
  const cy = 58;
  const r = 44;
  const angleRad = Math.PI * (1 - temp / 100);
  const nx = cx + (r - 8) * Math.cos(angleRad);
  const ny = cy - (r - 8) * Math.sin(angleRad);

  const arcSeg = (startPct: number, endPct: number, color: string) => {
    const a1 = Math.PI * (1 - startPct / 100);
    const a2 = Math.PI * (1 - endPct / 100);
    const x1 = cx + r * Math.cos(a1);
    const y1 = cy - r * Math.sin(a1);
    const x2 = cx + r * Math.cos(a2);
    const y2 = cy - r * Math.sin(a2);
    return (
      <path
        key={`${startPct}-${endPct}`}
        d={`M ${x1.toFixed(1)} ${y1.toFixed(1)} A ${r} ${r} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`}
        fill="none"
        stroke={color}
        strokeWidth={8}
        strokeLinecap="butt"
      />
    );
  };

  return (
    <div
      style={{
        margin: '10px 18px 0',
        background: palette.panelBg,
        border: palette.panelBorder,
        borderRadius: 8,
        padding: '8px 12px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 12,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <svg width="128" height="68" viewBox="0 0 128 68" style={{ display: 'block', flexShrink: 0 }}>
          {arcSeg(0, 25, '#2563EB')}
          {arcSeg(25, 50, '#0EA5E9')}
          {arcSeg(50, 75, '#F59E0B')}
          {arcSeg(75, 100, '#DC2626')}
          <line
            x1={cx}
            y1={cy}
            x2={nx.toFixed(1)}
            y2={ny.toFixed(1)}
            stroke={palette.isDark ? '#F8FAFC' : '#0F172A'}
            strokeWidth={2.4}
            strokeLinecap="round"
          />
          <circle cx={cx} cy={cy} r={4} fill={zone.color} />
          <text x="14" y="65" fontSize="8.5" fill={palette.mutedText}>0°</text>
          <text x="102" y="65" fontSize="8.5" fill={palette.mutedText}>100°</text>
        </svg>

        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 2 }}>
            <span style={{ fontSize: 11.5, fontWeight: 700, color: palette.cardText }}>市场情绪温度计</span>
            <span className="financial-num" style={{ fontSize: 13.5, fontWeight: 800, color: zone.color }}>
              {Math.round(temp)}°
            </span>
            <span
              style={{
                fontSize: 10,
                fontWeight: 700,
                padding: '1px 6px',
                borderRadius: 999,
                background: palette.subtleBg,
                color: zone.color,
              }}
            >
              {zone.label}
            </span>
          </div>
          <div style={{ fontSize: 11, color: palette.subText }}>{zone.hint}</div>
        </div>
      </div>

      <div style={{ textAlign: 'right', fontSize: 10.5, color: palette.mutedText, lineHeight: 1.6 }}>
        {styleDiag?.style_tag && (
          <div>
            风格：<b style={{ color: palette.cardText }}>{styleDiag.style_tag}</b>
          </div>
        )}
        {styleDiag?.avg_up_ratio_pct != null && (
          <div>
            日均红盘率 <b className="financial-num" style={{ color: palette.cardText }}>{styleDiag.avg_up_ratio_pct}%</b>
          </div>
        )}
      </div>
    </div>
  );
};
