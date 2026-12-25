import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Segmented, Space, Spin, Tag, Tooltip } from 'antd';
import {
  BarChartOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  ThunderboltOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { apiFetchSWR, fmtPct } from '../api';
import ReactEChart from './ReactEChart';

interface CurvePoint {
  time: string;
  price: number;
  pct: number;
}

interface CurvePayload {
  ok?: boolean;
  name?: string;
  symbol?: string;
  pre_close?: number | null;
  last_price?: number | null;
  pct?: number | null;
  points?: CurvePoint[];
}

interface KlineBar {
  date: string;
  open: number;
  close: number;
  high: number;
  low: number;
  volume: number;
  pct: number | null;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60?: number;
}

interface KlineSummary {
  period?: string;
  last_close: number;
  last_pct: number | null;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60?: number;
  high_20d: number;
  low_20d: number;
  high_60d?: number;
  low_60d?: number;
  pos_20d_pct: number;
  pos_60d_pct?: number;
  chg_20_pct?: number | null;
  chg_60_pct?: number | null;
  vol_ratio_5d: number | null;
  amp_5d_avg?: number | null;
  support_px?: number | null;
  resistance_px?: number | null;
  trend_tag: string;
  trend_color: string;
  plain_verdict: string;
  long_term?: {
    tag: string;
    color: string;
    verdict: string;
  };
}

interface KlineOverlayPriceLine {
  label: string;
  value: number;
  color: string;
  kind?: string;
}

interface KlineOverlayEvent {
  date: string;
  label: string;
  kind?: string;
  color: string;
}

interface KlinePayload {
  ok?: boolean;
  symbol?: string;
  code?: string;
  period?: string;
  local_hit?: boolean;
  bars?: KlineBar[];
  summary?: KlineSummary | null;
  overlays?: {
    price_lines?: KlineOverlayPriceLine[];
    event_markers?: KlineOverlayEvent[];
  };
}

export interface MainChartQuoteHint {
  price?: number | null;
  pct?: number | null;
  pre_close?: number | null;
  high?: number | null;
  low?: number | null;
  amount_yi?: number | null;
  amplitude_pct?: number | null;
}

export type MainChartMode = 'intraday' | 'day' | 'week' | 'month';

interface Props {
  code: string;
  name: string;
  isIndex?: boolean;
  quoteHint?: MainChartQuoteHint | null;
  inWatchlist?: boolean;
  chartMode?: MainChartMode;
  onChartModeChange?: (mode: MainChartMode) => void;
  onAddWatchlist?: (code: string, name?: string) => void;
  onOpenMasterDrawer?: (code: string, name: string) => void;
  refreshTrigger?: number;
}

const TERM_UP = '#D91E2A';
const TERM_DOWN = '#008A5E';
const TERM_ACCENT = '#1D4ED8';

export const TerminalMainChart: React.FC<Props> = ({
  code,
  name,
  isIndex = false,
  quoteHint,
  inWatchlist = false,
  chartMode,
  onChartModeChange,
  onAddWatchlist,
  onOpenMasterDrawer,
  refreshTrigger = 0,
}) => {
  const navigate = useNavigate();
  const [internalMode, setInternalMode] = useState<MainChartMode>('intraday');
  const activeMode = chartMode ?? internalMode;
  const setMode = (m: MainChartMode) => {
    setInternalMode(m);
    onChartModeChange?.(m);
  };

  const [loadingIntraday, setLoadingIntraday] = useState(false);
  const [curve, setCurve] = useState<CurvePayload | null>(null);

  const [loadingKline, setLoadingKline] = useState(false);
  const [kline, setKline] = useState<KlinePayload | null>(null);

  const loadCurve = useCallback(
    async (force = false) => {
      if (!code) return;
      const url = `/api/intraday/mini-curve?symbol=${encodeURIComponent(code)}&is_index=${isIndex ? 'true' : 'false'}`;
      if (force) setLoadingIntraday(true);
      try {
        const res = await apiFetchSWR<CurvePayload>(url, {
          ttlMs: 12_000,
          staleMs: 120_000,
          force,
          onRevalidate: (fresh) => setCurve(fresh || null),
        });
        setCurve(res || null);
      } catch {
        setCurve(null);
      } finally {
        setLoadingIntraday(false);
      }
    },
    [code, isIndex]
  );

  const loadKline = useCallback(
    async (period: 'day' | 'week' | 'month', force = false) => {
      if (!code) return;
      const days = period === 'day' ? 100 : period === 'week' ? 90 : 72;
      const url = `/api/client/kline?symbol=${encodeURIComponent(code)}&is_index=${isIndex ? 'true' : 'false'}&period=${period}&days=${days}`;
      if (force) setLoadingKline(true);
      try {
        const res = await apiFetchSWR<KlinePayload>(url, {
          ttlMs: period === 'day' ? 60_000 : 300_000,
          staleMs: period === 'day' ? 600_000 : 1_800_000,
          force,
          onRevalidate: (fresh) => setKline(fresh || null),
        });
        setKline(res || null);
      } catch {
        setKline(null);
      } finally {
        setLoadingKline(false);
      }
    },
    [code, isIndex]
  );

  useEffect(() => {
    if (activeMode === 'intraday') {
      loadCurve();
    } else {
      loadKline(activeMode);
    }
  }, [activeMode, loadCurve, loadKline, refreshTrigger]);

  const points = curve?.points || [];
  const kBars = kline?.bars || [];
  const kSummary = kline?.summary || null;

  const lastPrice =
    quoteHint?.price ??
    curve?.last_price ??
    (points.length ? points[points.length - 1].price : kSummary?.last_close ?? null);
  const preClose = quoteHint?.pre_close ?? curve?.pre_close ?? (points.length ? points[0].price : null);
  const pct =
    quoteHint?.pct ??
    curve?.pct ??
    (points.length ? points[points.length - 1].pct : kSummary?.last_pct ?? null);
  const displayName = name || curve?.name || code;

  const isUp = (pct ?? 0) >= 0;
  const mainColor = pct == null ? '#475569' : isUp ? TERM_UP : TERM_DOWN;

  const intradayOption = useMemo(() => {
    if (!points.length) return null;
    const times = points.map((p) => p.time);
    const prices = points.map((p) => p.price);
    const vwap: number[] = [];
    let acc = 0;
    for (let i = 0; i < prices.length; i++) {
      acc += prices[i];
      vwap.push(Number((acc / (i + 1)).toFixed(3)));
    }
    const base = preClose || prices[0];
    const maxDev = Math.max(...prices.map((v) => Math.abs(v - base)), base * 0.008);
    const minY = Number((base - maxDev * 1.12).toFixed(3));
    const maxY = Number((base + maxDev * 1.12).toFixed(3));

    return {
      animation: false,
      backgroundColor: 'transparent',
      grid: { left: 58, right: 56, top: 24, bottom: 26 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#ffffff',
        borderColor: '#94a3b8',
        borderWidth: 1,
        textStyle: { color: '#0f172a', fontSize: 13, fontFamily: 'SF Mono, Menlo, monospace' },
        axisPointer: {
          type: 'cross',
          lineStyle: { color: '#2563eb', width: 1, type: 'dashed' },
          crossStyle: { color: '#64748b' },
          label: { backgroundColor: '#0f172a', color: '#ffffff', fontSize: 12 },
        },
        formatter: (params: any) => {
          const p0 = Array.isArray(params) ? params[0] : params;
          if (!p0) return '';
          const idx = p0.dataIndex ?? 0;
          const pt = points[idx];
          const avgVal = vwap[idx];
          if (!pt) return '';
          const c = pt.pct >= 0 ? TERM_UP : TERM_DOWN;
          return [
            `<div style="font-weight:700;margin-bottom:4px;color:#1D4ED8">${displayName} · ${pt.time}</div>`,
            `<div>现价：<b style="color:${c}">${pt.price.toFixed(2)}</b> (${pt.pct >= 0 ? '+' : ''}${pt.pct.toFixed(2)}%)</div>`,
            `<div>均价：<span style="color:#1D4ED8">${avgVal.toFixed(2)}</span></div>`,
            preClose ? `<div style="color:#475569">昨收：${preClose.toFixed(2)}</div>` : '',
          ].join('');
        },
      },
      xAxis: {
        type: 'category',
        data: times,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#cbd5e1' } },
        axisLabel: {
          color: '#334155',
          fontSize: 12,
          fontFamily: 'SF Mono, Menlo, monospace',
          interval: Math.max(1, Math.floor(times.length / 5)),
        },
        splitLine: { show: true, lineStyle: { color: '#f1f5f9' } },
      },
      yAxis: [
        {
          type: 'value',
          min: minY,
          max: maxY,
          splitNumber: 4,
          axisLine: { show: false },
          axisLabel: {
            color: (val: number) => (val > base ? TERM_UP : val < base ? TERM_DOWN : '#334155'),
            fontSize: 12,
            fontFamily: 'SF Mono, Menlo, monospace',
            formatter: (v: number) => v.toFixed(2),
          },
          splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
        },
        {
          type: 'value',
          min: ((minY - base) / base) * 100,
          max: ((maxY - base) / base) * 100,
          splitNumber: 4,
          axisLine: { show: false },
          axisLabel: {
            color: (val: number) => (val > 0 ? TERM_UP : val < 0 ? TERM_DOWN : '#334155'),
            fontSize: 12,
            fontFamily: 'SF Mono, Menlo, monospace',
            formatter: (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(2)}%`,
          },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '分时',
          type: 'line',
          data: prices,
          showSymbol: false,
          smooth: false,
          lineStyle: { width: 2.5, color: mainColor },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: isUp ? 'rgba(217,30,42,0.16)' : 'rgba(0,138,94,0.16)' },
                { offset: 1, color: 'rgba(255,255,255,0.02)' },
              ],
            },
          },
          markLine: {
            silent: true,
            symbol: 'none',
            label: { show: false },
            lineStyle: { color: '#64748b', type: 'dashed', width: 1.2 },
            data: [{ yAxis: base }],
          },
        },
        {
          name: '均价线',
          type: 'line',
          data: vwap,
          showSymbol: false,
          lineStyle: { width: 1.6, color: TERM_ACCENT, opacity: 0.95 },
        },
      ],
    };
  }, [points, preClose, mainColor, isUp, displayName]);

  const klineOption = useMemo(() => {
    if (!kBars.length) return null;
    const dates = kBars.map((b) => (activeMode === 'month' ? b.date.slice(0, 7) : b.date.slice(5)));
    const ohlc = kBars.map((b) => [b.open, b.close, b.low, b.high]);
    const ma5 = kBars.map((b) => b.ma5);
    const ma10 = kBars.map((b) => b.ma10);
    const ma20 = kBars.map((b) => b.ma20);
    const ma60 = kBars.map((b) => b.ma60 ?? null);
    const vols = kBars.map((b) => ({
      value: b.volume || 0,
      itemStyle: { color: b.close >= b.open ? 'rgba(217,30,42,0.72)' : 'rgba(0,138,94,0.72)' },
    }));

    const overlayLines = (kline?.overlays?.price_lines || []).map((pl) => ({
      yAxis: pl.value,
      name: pl.label,
      lineStyle: {
        color: pl.color,
        type: pl.kind === 'valuation_floor' ? 'solid' : 'dashed',
        width: pl.kind === 'valuation_floor' ? 1.8 : 1.2,
      },
      label: {
        show: true,
        position: 'insideEndTop',
        formatter: pl.label,
        color: pl.color,
        fontSize: 11,
        fontWeight: 700,
      },
    }));

    const dateIdxMap = new Map<string, number>();
    kBars.forEach((b, idx) => dateIdxMap.set(b.date, idx));
    const overlayPoints = (kline?.overlays?.event_markers || [])
      .map((ev) => {
        const idx = dateIdxMap.get(ev.date);
        if (idx == null) return null;
        const bar = kBars[idx];
        return {
          name: ev.label,
          coord: [dates[idx], bar.high],
          value: ev.label,
          symbol: 'pin',
          symbolSize: 28,
          itemStyle: { color: ev.color },
          label: {
            show: true,
            formatter: ev.kind === 'unlock' ? '解禁' : '龙虎',
            fontSize: 10,
            color: '#ffffff',
            fontWeight: 700,
          },
        };
      })
      .filter(Boolean);

    return {
      animation: false,
      backgroundColor: 'transparent',
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#ffffff',
        borderColor: '#94a3b8',
        borderWidth: 1,
        textStyle: { color: '#0f172a', fontSize: 13, fontFamily: 'SF Mono, Menlo, monospace' },
        formatter: (params: any) => {
          const p0 = Array.isArray(params) ? params[0] : params;
          if (!p0) return '';
          const bar = kBars[p0.dataIndex ?? 0];
          if (!bar) return '';
          const c = (bar.pct ?? 0) >= 0 ? TERM_UP : TERM_DOWN;
          return [
            `<div style="font-weight:800;margin-bottom:4px;color:#1D4ED8">${displayName} · ${bar.date}</div>`,
            `<div>开 ${bar.open.toFixed(2)} · 高 ${bar.high.toFixed(2)} · 低 ${bar.low.toFixed(2)}</div>`,
            `<div>收 <b style="color:${c}">${bar.close.toFixed(2)}</b> (${bar.pct != null ? `${bar.pct >= 0 ? '+' : ''}${bar.pct.toFixed(2)}%` : '--'})</div>`,
            `<div style="margin-top:3px;font-size:12px"><span style="color:#1D4ED8">MA5:${bar.ma5.toFixed(2)}</span> · <span style="color:#7C3AED">MA10:${bar.ma10.toFixed(2)}</span> · <span style="color:#0F766E">MA20:${bar.ma20.toFixed(2)}</span>${bar.ma60 != null ? ` · <span style="color:#EA580C">MA60:${bar.ma60.toFixed(2)}</span>` : ''}</div>`,
          ].join('');
        },
      },
      grid: [
        { left: 58, right: 20, top: 24, height: '59%' },
        { left: 58, right: 20, top: '76%', height: '16%' },
      ],
      xAxis: [
        {
          type: 'category',
          data: dates,
          axisLine: { lineStyle: { color: '#cbd5e1' } },
          axisLabel: { show: false },
          splitLine: { show: false },
        },
        {
          type: 'category',
          gridIndex: 1,
          data: dates,
          axisLine: { lineStyle: { color: '#cbd5e1' } },
          axisLabel: {
            color: '#334155',
            fontSize: 11.5,
            fontFamily: 'SF Mono, Menlo, monospace',
            interval: Math.max(1, Math.floor(dates.length / 6)),
          },
        },
      ],
      yAxis: [
        {
          scale: true,
          splitNumber: 4,
          axisLabel: { color: '#334155', fontSize: 12, fontFamily: 'SF Mono, Menlo, monospace' },
          splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
        },
        {
          scale: true,
          gridIndex: 1,
          splitNumber: 2,
          axisLabel: { show: false },
          axisLine: { show: false },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: 'K线',
          type: 'candlestick',
          data: ohlc,
          itemStyle: {
            color: TERM_UP,
            color0: TERM_DOWN,
            borderColor: TERM_UP,
            borderColor0: TERM_DOWN,
          },
          ...(overlayLines.length > 0
            ? {
                markLine: {
                  silent: true,
                  symbol: 'none',
                  data: overlayLines,
                },
              }
            : {}),
          ...(overlayPoints.length > 0
            ? {
                markPoint: {
                  data: overlayPoints,
                },
              }
            : {}),
        },
        {
          name: 'MA5',
          type: 'line',
          data: ma5,
          showSymbol: false,
          lineStyle: { width: 1.5, color: '#1D4ED8' },
        },
        {
          name: 'MA10',
          type: 'line',
          data: ma10,
          showSymbol: false,
          lineStyle: { width: 1.5, color: '#7C3AED' },
        },
        {
          name: 'MA20',
          type: 'line',
          data: ma20,
          showSymbol: false,
          lineStyle: { width: 1.8, color: '#0F766E' },
        },
        {
          name: 'MA60',
          type: 'line',
          data: ma60,
          showSymbol: false,
          lineStyle: { width: 2.0, color: '#EA580C', type: 'dashed' },
        },
        {
          name: '成交量',
          type: 'bar',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: vols,
        },
      ],
    };
  }, [kBars, displayName, activeMode, kline?.overlays]);

  const isLoading = activeMode === 'intraday' ? loadingIntraday : loadingKline;

  return (
    <div className="term-panel" style={{ marginBottom: 10 }}>
      {/* 主图顶部 HUD 报价条 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 10,
          padding: '10px 14px',
          background: '#f8fafc',
          borderBottom: '1px solid #e2e8f0',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
          <div>
            <span style={{ fontSize: 20, fontWeight: 800, color: '#0f172a', letterSpacing: 0.3 }}>
              {displayName}
            </span>
            <span className="term-mono" style={{ fontSize: 14, color: '#475569', marginLeft: 8 }}>
              {code}
            </span>
            {isIndex && (
              <Tag color="blue" style={{ marginLeft: 8, fontSize: 11.5, fontWeight: 700 }}>
                指数主图
              </Tag>
            )}
          </div>

          <div className="term-mono" style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
            <span style={{ fontSize: 30, fontWeight: 800, color: mainColor, lineHeight: 1 }}>
              {lastPrice != null ? lastPrice.toFixed(2) : '--'}
            </span>
            <span
              style={{
                fontSize: 16,
                fontWeight: 800,
                color: mainColor,
                padding: '2px 8px',
                borderRadius: 5,
                background: isUp ? '#fff1f2' : '#ecfdf5',
              }}
            >
              {fmtPct(pct)}
            </span>
          </div>
        </div>

        <Space size={8} wrap>
          <Segmented
            size="small"
            value={activeMode}
            onChange={(v) => setMode(v as MainChartMode)}
            options={[
              { value: 'intraday', label: <span><ThunderboltOutlined /> 分时</span> },
              { value: 'day', label: <span><BarChartOutlined /> 日K短</span> },
              { value: 'week', label: '周K中' },
              { value: 'month', label: '月K长' },
            ]}
          />

          <div className="term-mono" style={{ display: 'flex', gap: 10, fontSize: 13.5, color: '#334155' }}>
            {quoteHint?.high != null && (
              <span>
                高 <b style={{ color: TERM_UP }}>{quoteHint.high.toFixed(2)}</b>
              </span>
            )}
            {quoteHint?.low != null && (
              <span>
                低 <b style={{ color: TERM_DOWN }}>{quoteHint.low.toFixed(2)}</b>
              </span>
            )}
            {quoteHint?.amount_yi != null && (
              <span>
                额 <b style={{ color: '#0f172a' }}>{quoteHint.amount_yi.toFixed(2)}亿</b>
              </span>
            )}
          </div>

          <Space size={6}>
            {!isIndex && onAddWatchlist && (
              <Button
                size="small"
                disabled={inWatchlist}
                icon={<PlusOutlined />}
                onClick={() => onAddWatchlist(code, displayName)}
              >
                {inWatchlist ? '已自选' : '加自选'}
              </Button>
            )}
            {!isIndex && (
              <Tooltip title="不离开看盘页，直接滑出六大研究大师白盒体检矩阵">
                <Button
                  size="small"
                  type="primary"
                  style={{ background: '#1D4ED8', borderColor: '#1D4ED8', color: '#ffffff', fontWeight: 700 }}
                  icon={<TrophyOutlined />}
                  onClick={() => {
                    if (onOpenMasterDrawer) {
                      onOpenMasterDrawer(code, displayName);
                    } else {
                      navigate(`/stock-research?codes=${encodeURIComponent(code)}`);
                    }
                  }}
                >
                  大师体检
                </Button>
              </Tooltip>
            )}
            {!isIndex && (
              <Tooltip title="打开完整估值研报页">
                <Button
                  size="small"
                  icon={<SearchOutlined />}
                  onClick={() => navigate(`/stock-research?codes=${encodeURIComponent(code)}`)}
                />
              </Tooltip>
            )}
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={isLoading}
              onClick={() => (activeMode === 'intraday' ? loadCurve(true) : loadKline(activeMode, true))}
            />
          </Space>
        </Space>
      </div>

      {/* 主图画布 */}
      <div style={{ padding: '6px 8px 6px', position: 'relative', minHeight: 292 }}>
        {activeMode === 'intraday' ? (
          <>
            <div
              style={{
                position: 'absolute',
                top: 8,
                left: 16,
                zIndex: 2,
                fontSize: 12.5,
                color: '#334155',
                display: 'flex',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <span>
                <ThunderboltOutlined style={{ color: mainColor, marginRight: 4 }} />
                实盘分时
              </span>
              <span style={{ color: TERM_ACCENT }}>━ 均价线</span>
              <span>┄ 昨收 {preClose != null ? preClose.toFixed(2) : '--'}</span>
              <span style={{ color: '#64748b' }}>快捷键: ↑↓切股 · K切分时/日/周/月K</span>
            </div>

            <Spin spinning={loadingIntraday && !points.length}>
              {intradayOption ? (
                <ReactEChart option={intradayOption} style={{ height: 282, width: '100%' }} />
              ) : (
                <div
                  style={{
                    height: 282,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: '#475569',
                    fontSize: 14,
                  }}
                >
                  {loadingIntraday
                    ? '正在拉取实时分时走势...'
                    : '非交易时段或暂无该标的分时数据，可点击上方「日K短 / 周K中 / 月K长」查看趋势结构'}
                </div>
              )}
            </Spin>
          </>
        ) : (
          <>
            <div
              style={{
                position: 'absolute',
                top: 8,
                left: 16,
                zIndex: 2,
                fontSize: 12.5,
                color: '#334155',
                display: 'flex',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <span style={{ color: '#1D4ED8', fontWeight: 700 }}>
                ━ MA5 {kSummary ? kSummary.ma5.toFixed(2) : '--'}
              </span>
              <span style={{ color: '#7C3AED', fontWeight: 700 }}>
                ━ MA10 {kSummary ? kSummary.ma10.toFixed(2) : '--'}
              </span>
              <span style={{ color: '#0F766E', fontWeight: 700 }}>
                ━ MA20 {kSummary ? kSummary.ma20.toFixed(2) : '--'}
              </span>
              {kSummary?.ma60 != null && (
                <span style={{ color: '#EA580C', fontWeight: 700 }}>
                  ┄ MA60 {kSummary.ma60.toFixed(2)}
                </span>
              )}
              {kSummary?.support_px != null && kSummary?.resistance_px != null && (
                <span className="term-mono" style={{ color: '#334155' }}>
                  支撑 <b style={{ color: TERM_DOWN }}>{kSummary.support_px.toFixed(2)}</b> / 压力{' '}
                  <b style={{ color: TERM_UP }}>{kSummary.resistance_px.toFixed(2)}</b>
                </span>
              )}
              {kline?.local_hit && (
                <Tag color="cyan" style={{ margin: 0, fontSize: 11, lineHeight: '17px' }}>
                  本地直出
                </Tag>
              )}
              {(kline?.overlays?.event_markers || []).slice(0, 2).map((ev, idx) => (
                <Tag key={idx} color={ev.kind === 'unlock' ? 'orange' : 'red'} style={{ margin: 0, fontSize: 11, lineHeight: '17px' }}>
                  {ev.date.slice(5)} {ev.label}
                </Tag>
              ))}
            </div>

            <Spin spinning={loadingKline && !kBars.length}>
              {klineOption ? (
                <ReactEChart option={klineOption} style={{ height: 282, width: '100%' }} />
              ) : (
                <div
                  style={{
                    height: 282,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: '#475569',
                    fontSize: 14,
                  }}
                >
                  {loadingKline ? '正在加载多周期 K 线与均线结构...' : '暂无该标的 K 线数据'}
                </div>
              )}
            </Spin>

            {/* 短线微观 + 长线大周期双栏白盒诊断卡 */}
            {kSummary && (
              <div
                style={{
                  margin: '6px 8px 4px',
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
                  gap: 8,
                }}
              >
                <div
                  style={{
                    padding: '8px 12px',
                    borderRadius: 6,
                    background: '#f8fafc',
                    border: '1px solid #cbd5e1',
                    borderLeft: `4px solid ${kSummary.trend_color}`,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap' }}>
                    <Tag
                      style={{
                        margin: 0,
                        background: kSummary.trend_color,
                        color: '#ffffff',
                        border: 'none',
                        fontWeight: 800,
                        fontSize: 12.5,
                      }}
                    >
                      短线微观 · {kSummary.trend_tag}
                    </Tag>
                    {kSummary.vol_ratio_5d != null && (
                      <span className="term-mono" style={{ fontSize: 12.5, color: '#334155', fontWeight: 700 }}>
                        5期量比 {kSummary.vol_ratio_5d.toFixed(2)}×
                      </span>
                    )}
                    {kSummary.amp_5d_avg != null && (
                      <span className="term-mono" style={{ fontSize: 12.5, color: '#475569' }}>
                        5期均振 {kSummary.amp_5d_avg.toFixed(1)}%
                      </span>
                    )}
                  </div>
                  <div style={{ fontSize: 13.5, color: '#0f172a', fontWeight: 600, lineHeight: 1.45 }}>
                    {kSummary.plain_verdict}
                  </div>
                </div>

                {kSummary.long_term && (
                  <div
                    style={{
                      padding: '8px 12px',
                      borderRadius: 6,
                      background: '#f8fafc',
                      border: '1px solid #cbd5e1',
                      borderLeft: `4px solid ${kSummary.long_term.color}`,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap' }}>
                      <Tag
                        style={{
                          margin: 0,
                          background: kSummary.long_term.color,
                          color: '#ffffff',
                          border: 'none',
                          fontWeight: 800,
                          fontSize: 12.5,
                        }}
                      >
                        中长周期 · {kSummary.long_term.tag}
                      </Tag>
                      {kSummary.pos_60d_pct != null && (
                        <span className="term-mono" style={{ fontSize: 12.5, color: '#334155', fontWeight: 700 }}>
                          60期分位 {kSummary.pos_60d_pct.toFixed(0)}%
                        </span>
                      )}
                      {kSummary.chg_60_pct != null && (
                        <span
                          className="term-mono"
                          style={{
                            fontSize: 12.5,
                            fontWeight: 700,
                            color: kSummary.chg_60_pct >= 0 ? TERM_UP : TERM_DOWN,
                          }}
                        >
                          60期 {fmtPct(kSummary.chg_60_pct, 1)}
                        </span>
                      )}
                    </div>
                    <div style={{ fontSize: 13.5, color: '#0f172a', fontWeight: 600, lineHeight: 1.45 }}>
                      {kSummary.long_term.verdict}
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};
