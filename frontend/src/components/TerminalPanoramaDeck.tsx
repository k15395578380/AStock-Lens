import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Empty, Input, Progress, Segmented, Space, Spin, Table, Tag, Tooltip, message } from 'antd';
import {
  AimOutlined,
  ApartmentOutlined,
  BarChartOutlined,
  CopyOutlined,
  GlobalOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import { apiFetch, apiFetchSWR, fmtPct } from '../api';
import ReactEChart from './ReactEChart';
import { WatchItem } from './TerminalLeftWatchlist';

const TERM_UP = '#D91E2A';
const TERM_DOWN = '#008A5E';
const TERM_FLAT = '#475569';
const TERM_ACCENT = '#1D4ED8';

function termColor(val: number | null | undefined): string {
  if (val == null || Number.isNaN(val)) return TERM_FLAT;
  if (val > 0) return TERM_UP;
  if (val < 0) return TERM_DOWN;
  return TERM_FLAT;
}

function copyPlainText(text: string, okMsg: string): void {
  if (!text) return;
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).then(
      () => message.success(okMsg),
      () => message.warning('复制失败，请手动选中复制')
    );
  } else {
    message.warning('当前浏览器不支持一键复制');
  }
}

export type DeskViewMode = 'short' | 'macro' | 'industry' | 'long';

interface Props {
  viewMode: Exclude<DeskViewMode, 'short'>;
  panorama: any;
  loadingPanorama: boolean;
  watchlist: WatchItem[];
  watchlistCodeSet: Set<string>;
  initialIndustry?: string;
  onRefreshPanorama: () => void;
  onJumpToChart: (code: string, name: string, mode?: 'intraday' | 'day' | 'week' | 'month') => void;
  onAddWatchlist: (code: string, name?: string) => void;
  onOpenMasterDrawer: (code: string, name: string) => void;
}

export const TerminalPanoramaDeck: React.FC<Props> = ({
  viewMode,
  panorama,
  loadingPanorama,
  watchlist,
  watchlistCodeSet,
  initialIndustry,
  onRefreshPanorama,
  onJumpToChart,
  onAddWatchlist,
  onOpenMasterDrawer,
}) => {
  // 产业钻取状态
  const [selectedIndustry, setSelectedIndustry] = useState<string>(initialIndustry || '');
  const [industryStocks, setIndustryStocks] = useState<any[]>([]);
  const [loadingIndustryStocks, setLoadingIndustryStocks] = useState(false);
  const [industryKeyword, setIndustryKeyword] = useState('');
  const [industryFilter, setIndustryFilter] = useState<'all' | 'up' | 'inflow' | 'down'>('all');
  const [stockSortBy, setStockSortBy] = useState<'pct' | 'amount'>('pct');

  // 长线自选批量大师体检状态
  const [batchLoading, setBatchLoading] = useState(false);
  const [batchItems, setBatchItems] = useState<any[]>([]);
  const [longFilter, setLongFilter] = useState<'all' | 'top' | 'warn' | 'div'>('all');

  const loadIndustryStocks = useCallback(async (indName: string) => {
    if (!indName) return;
    setSelectedIndustry(indName);
    setLoadingIndustryStocks(true);
    try {
      const url = `/api/review/industry-stocks?name=${encodeURIComponent(indName)}&limit=20`;
      const res = await apiFetchSWR<any>(url, {
        ttlMs: 30_000,
        staleMs: 300_000,
        onRevalidate: (fresh) => {
          const list = Array.isArray(fresh?.items) ? fresh.items : Array.isArray(fresh?.stocks) ? fresh.stocks : [];
          if (list.length) setIndustryStocks(list);
        },
      });
      const list = Array.isArray(res?.items) ? res.items : Array.isArray(res?.stocks) ? res.stocks : [];
      setIndustryStocks(list);
    } catch {
      setIndustryStocks([]);
    } finally {
      setLoadingIndustryStocks(false);
    }
  }, []);

  // 从短线视角点行业跳过来时，立即加载指定行业
  useEffect(() => {
    if (viewMode === 'industry' && initialIndustry && initialIndustry !== selectedIndustry) {
      loadIndustryStocks(initialIndustry);
    }
  }, [viewMode, initialIndustry, selectedIndustry, loadIndustryStocks]);

  // 切到产业视角且未选行业时，自动选中领涨第一细分行业
  useEffect(() => {
    if (viewMode === 'industry' && !selectedIndustry && panorama?.industries?.l2_top?.length) {
      loadIndustryStocks(panorama.industries.l2_top[0].name);
    }
  }, [viewMode, selectedIndustry, panorama, loadIndustryStocks]);

  const runBatchWatchlistDiagnosis = useCallback(async () => {
    if (!watchlist.length) return;
    setBatchLoading(true);
    try {
      const codes = watchlist.slice(0, 12).map((w) => w.code).join(' ');
      const res = await apiFetch<any>('/api/stock-research/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_text: codes, force: false }),
      });
      setBatchItems(Array.isArray(res?.items) ? res.items : []);
    } catch (e: any) {
      message.error(e?.message || '自选池长线大师批量体检失败');
    } finally {
      setBatchLoading(false);
    }
  }, [watchlist]);

  useEffect(() => {
    if (viewMode === 'long' && batchItems.length === 0 && watchlist.length > 0 && !batchLoading) {
      runBatchWatchlistDiagnosis();
    }
  }, [viewMode, batchItems.length, watchlist.length, batchLoading, runBatchWatchlistDiagnosis]);

  // ==================== 宏观视角派生数据与图表 ====================
  const macro = panorama?.macro || {};
  const erp = macro.erp || {};
  const liq = macro.liquidity || {};
  const cyc = macro.cycle || {};
  const compass = macro.compass || {};
  const pillars: any[] = compass.pillars || [];
  const matrix: any[] = macro.transmission_matrix || [];
  const globalAnchors: any[] = panorama?.global_anchors || [];
  const etf = panorama?.broad_etf || {};
  const etfSpot: any[] = etf.cross_market_spot || [];

  const macroOddsScore = useMemo(() => {
    const scores = pillars.map((p: any) => Number(p.score)).filter((n: number) => !Number.isNaN(n));
    const erpPct = erp.erp_percentile_5y != null ? Number(erp.erp_percentile_5y) : null;
    if (scores.length > 0) {
      const avg = scores.reduce((a: number, b: number) => a + b, 0) / scores.length;
      return Math.round(erpPct != null ? avg * 0.65 + erpPct * 0.35 : avg);
    }
    return erpPct != null ? Math.round(erpPct) : 55;
  }, [pillars, erp.erp_percentile_5y]);

  const positionBand = useMemo(() => {
    if (macroOddsScore >= 72) {
      return { band: '70% ~ 85%', stance: '高赔率积极配置', color: TERM_UP, bg: '#fff1f2', border: '#fecdd3' };
    }
    if (macroOddsScore >= 52) {
      return { band: '50% ~ 65%', stance: '均衡哑铃持有', color: TERM_ACCENT, bg: '#eff6ff', border: '#bfdbfe' };
    }
    return { band: '30% ~ 45%', stance: '偏防守控制回撤', color: TERM_DOWN, bg: '#ecfdf5', border: '#a7f3d0' };
  }, [macroOddsScore]);

  const macroRadarOption = useMemo(() => {
    if (!pillars.length) return null;
    return {
      animation: false,
      tooltip: { trigger: 'item', backgroundColor: '#ffffff', borderColor: '#cbd5e1', textStyle: { color: '#0f172a' } },
      radar: {
        radius: '66%',
        indicator: pillars.map((p: any) => ({ name: p.label, max: 100 })),
        axisName: { color: '#0f172a', fontWeight: 700, fontSize: 12.5 },
        splitArea: { areaStyle: { color: ['#ffffff', '#f8fafc'] } },
        splitLine: { lineStyle: { color: '#cbd5e1' } },
        axisLine: { lineStyle: { color: '#cbd5e1' } },
      },
      series: [
        {
          type: 'radar',
          data: [
            {
              value: pillars.map((p: any) => Number(p.score || 0)),
              name: '宏观四维得分',
              symbol: 'circle',
              symbolSize: 6,
              lineStyle: { width: 2.2, color: TERM_ACCENT },
              itemStyle: { color: TERM_ACCENT },
              areaStyle: { color: 'rgba(29, 78, 216, 0.16)' },
            },
          ],
        },
      ],
    };
  }, [pillars]);

  const etfBarOption = useMemo(() => {
    const valid = etfSpot.filter((x: any) => x.pct != null).slice(0, 8);
    if (!valid.length) return null;
    return {
      animation: false,
      grid: { left: 95, right: 48, top: 10, bottom: 20 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#ffffff',
        borderColor: '#cbd5e1',
        textStyle: { color: '#0f172a', fontSize: 12.5 },
      },
      xAxis: {
        type: 'value',
        axisLabel: { color: '#475569', fontSize: 11.5, formatter: (v: number) => `${v > 0 ? '+' : ''}${v}%` },
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
      },
      yAxis: {
        type: 'category',
        data: valid.map((x: any) => String(x.name || x.code).replace(/ETF$/i, '')),
        axisLabel: { color: '#0f172a', fontWeight: 700, fontSize: 12 },
        axisLine: { lineStyle: { color: '#cbd5e1' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: 14,
          data: valid.map((x: any) => ({
            value: Number(x.pct),
            itemStyle: {
              color: Number(x.pct) >= 0 ? TERM_UP : TERM_DOWN,
              borderRadius: Number(x.pct) >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
            },
          })),
          label: {
            show: true,
            position: 'right',
            fontSize: 11.5,
            fontWeight: 700,
            color: '#0f172a',
            formatter: (p: any) => `${Number(p.value) >= 0 ? '+' : ''}${Number(p.value).toFixed(2)}%`,
          },
        },
      ],
    };
  }, [etfSpot]);

  // ==================== 产业视角派生数据与图表 ====================
  const l1List: any[] = panorama?.industries?.l1 || [];
  const l2Top: any[] = panorama?.industries?.l2_top || [];
  const l2Inflow: any[] = panorama?.industries?.l2_inflow || [];
  const l2Bottom: any[] = panorama?.industries?.l2_bottom || [];

  const kwLower = industryKeyword.trim().toLowerCase();
  const filteredL1 = useMemo(() => {
    return l1List.filter((it: any) => {
      if (kwLower && !String(it.name || '').toLowerCase().includes(kwLower)) return false;
      if (industryFilter === 'up') return (it.pct ?? 0) > 0;
      if (industryFilter === 'down') return (it.pct ?? 0) < 0;
      return true;
    });
  }, [l1List, kwLower, industryFilter]);

  const industryDivergenceOption = useMemo(() => {
    const top6 = l2Top.slice(0, 6);
    const bot5 = [...l2Bottom.slice(0, 5)].reverse();
    const combined = [...bot5, ...top6];
    if (!combined.length) return null;
    return {
      animation: false,
      grid: { left: 88, right: 54, top: 8, bottom: 20 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#ffffff',
        borderColor: '#cbd5e1',
        textStyle: { color: '#0f172a', fontSize: 12.5 },
      },
      xAxis: {
        type: 'value',
        axisLabel: { color: '#475569', fontSize: 11.5, formatter: (v: number) => `${v > 0 ? '+' : ''}${v}%` },
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
      },
      yAxis: {
        type: 'category',
        data: combined.map((x: any) => x.name),
        axisLabel: { color: '#0f172a', fontWeight: 700, fontSize: 12 },
        axisLine: { lineStyle: { color: '#cbd5e1' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: 13,
          data: combined.map((x: any) => ({
            value: Number(x.pct ?? 0),
            itemStyle: {
              color: Number(x.pct ?? 0) >= 0 ? TERM_UP : TERM_DOWN,
              borderRadius: Number(x.pct ?? 0) >= 0 ? [0, 4, 4, 0] : [4, 0, 0, 4],
            },
          })),
          label: {
            show: true,
            position: 'right',
            fontSize: 11.5,
            fontWeight: 700,
            color: '#0f172a',
            formatter: (p: any) => `${Number(p.value) >= 0 ? '+' : ''}${Number(p.value).toFixed(2)}%`,
          },
        },
      ],
    };
  }, [l2Top, l2Bottom]);

  const sortedIndustryStocks = useMemo(() => {
    const arr = [...industryStocks];
    if (stockSortBy === 'amount') {
      arr.sort((a, b) => Number(b.amount_yi ?? 0) - Number(a.amount_yi ?? 0));
    } else {
      arr.sort((a, b) => Number(b.pct ?? -999) - Number(a.pct ?? -999));
    }
    return arr;
  }, [industryStocks, stockSortBy]);

  const industryStockStats = useMemo(() => {
    if (!industryStocks.length) return null;
    const upCnt = industryStocks.filter((s) => Number(s.pct ?? 0) > 0).length;
    const validPct = industryStocks.map((s) => Number(s.pct)).filter((n) => !Number.isNaN(n));
    const avgPct = validPct.length ? validPct.reduce((a, b) => a + b, 0) / validPct.length : null;
    const sumAmt = industryStocks.reduce((acc, s) => acc + Number(s.amount_yi ?? 0), 0);
    return {
      redRate: Math.round((upCnt / industryStocks.length) * 100),
      avgPct,
      sumAmt,
    };
  }, [industryStocks]);

  // ==================== 长线自选体检派生统计与图表 ====================
  const longStats = useMemo(() => {
    if (!batchItems.length) return null;
    const scores = batchItems.map((x) => Number(x.master_frameworks?.overall_score)).filter((n) => !Number.isNaN(n));
    const avgScore = scores.length ? Math.round(scores.reduce((a, b) => a + b, 0) / scores.length) : 0;
    const topCnt = scores.filter((s) => s >= 75).length;
    const warnCnt = scores.filter((s) => s < 55).length;
    const roes = batchItems.map((x) => Number(x.roe)).filter((n) => !Number.isNaN(n) && n !== 0);
    const divs = batchItems.map((x) => Number(x.div_yield_pct)).filter((n) => !Number.isNaN(n) && n >= 0);
    return {
      avgScore,
      topCnt,
      warnCnt,
      avgRoe: roes.length ? roes.reduce((a, b) => a + b, 0) / roes.length : null,
      avgDiv: divs.length ? divs.reduce((a, b) => a + b, 0) / divs.length : null,
    };
  }, [batchItems]);

  const filteredBatchItems = useMemo(() => {
    return batchItems.filter((r) => {
      const sc = Number(r.master_frameworks?.overall_score ?? 0);
      if (longFilter === 'top') return sc >= 75;
      if (longFilter === 'warn') return sc < 55;
      if (longFilter === 'div') return Number(r.div_yield_pct ?? 0) >= 3.0;
      return true;
    });
  }, [batchItems, longFilter]);

  const longScoreChartOption = useMemo(() => {
    if (!batchItems.length) return null;
    const sorted = [...batchItems]
      .sort((a, b) => Number(b.master_frameworks?.overall_score ?? 0) - Number(a.master_frameworks?.overall_score ?? 0))
      .slice(0, 12);
    return {
      animation: false,
      grid: { left: 86, right: 44, top: 10, bottom: 20 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#ffffff',
        borderColor: '#cbd5e1',
        textStyle: { color: '#0f172a', fontSize: 12.5 },
      },
      xAxis: {
        type: 'value',
        max: 100,
        axisLabel: { color: '#475569', fontSize: 11.5 },
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: sorted.map((x) => x.name || x.code),
        axisLabel: { color: '#0f172a', fontWeight: 700, fontSize: 12.5 },
        axisLine: { lineStyle: { color: '#cbd5e1' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: 14,
          data: sorted.map((x) => {
            const sc = Number(x.master_frameworks?.overall_score ?? 0);
            return {
              value: sc,
              itemStyle: {
                color: sc >= 75 ? TERM_UP : sc >= 58 ? TERM_ACCENT : TERM_DOWN,
                borderRadius: [0, 4, 4, 0],
              },
            };
          }),
          label: {
            show: true,
            position: 'right',
            fontWeight: 800,
            fontSize: 12,
            color: '#0f172a',
            formatter: '{c}分',
          },
        },
      ],
    };
  }, [batchItems]);

  // ==================== 视图 1：🌍 宏观与大盘底仓 ====================
  if (viewMode === 'macro') {
    const macroCopyText = [
      `【宏观与大盘底仓速览】`,
      `总定调：${panorama?.panorama_verdict || '宏观数据同步中'}`,
      `宏观赔率综合分：${macroOddsScore}分（参考仓位中枢 ${positionBand.band} · ${positionBand.stance}）`,
      erp.erp_percentile_5y != null ? `股债性价比：沪深300 ERP 处于近5年 ${erp.erp_percentile_5y}% 分位，10Y中债 ${erp.cn10y_yield ?? '--'}% / 10Y美债 ${erp.us10y_yield ?? '--'}%` : '',
      etf.summary_text ? `机构宽基ETF动向：${etf.summary_text}` : '',
      `（以上为客观宏观数据整理，仅供参考，不构成具体投资建议。）`,
    ]
      .filter(Boolean)
      .join('\n');

    return (
      <Spin spinning={loadingPanorama && !panorama}>
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          {/* 顶部：宏观赔率仪表 + 建议仓位标尺 + 一键复制对客话术 */}
          <div
            className="term-panel"
            style={{
              padding: '14px 16px',
              borderLeft: `5px solid ${positionBand.color}`,
              display: 'grid',
              gridTemplateColumns: 'minmax(0, 1.8fr) minmax(240px, 0.9fr)',
              gap: 14,
              alignItems: 'center',
            }}
          >
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 13.5, fontWeight: 800, color: TERM_ACCENT }}>
                  <GlobalOutlined style={{ marginRight: 6 }} />
                  宏观 × 大盘长线底仓总定调
                </span>
                <Tag color="blue" style={{ margin: 0, fontWeight: 700 }}>{macro.regime_label || '宏观同步中'}</Tag>
                {etf.phase_label && <Tag color="geekblue" style={{ margin: 0, fontWeight: 700 }}>宽基ETF：{etf.phase_label}</Tag>}
              </div>
              <div style={{ fontSize: 16.5, fontWeight: 800, color: '#0f172a', lineHeight: 1.5 }}>
                {panorama?.panorama_verdict || '正在同步宏观利率、股债性价比与宽基ETF底仓数据...'}
              </div>
              {compass.core_contradiction && (
                <div style={{ fontSize: 13.5, color: '#334155', marginTop: 4 }}>{compass.core_contradiction}</div>
              )}
            </div>

            <div
              style={{
                padding: '10px 14px',
                borderRadius: 8,
                background: positionBand.bg,
                border: `1px solid ${positionBand.border}`,
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: '#334155' }}>宏观赔率综合分</span>
                <span className="term-mono" style={{ fontSize: 26, fontWeight: 900, color: positionBand.color }}>
                  {macroOddsScore}
                  <span style={{ fontSize: 13, fontWeight: 700, marginLeft: 2 }}>分</span>
                </span>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 4 }}>
                <span style={{ fontSize: 13, fontWeight: 800, color: '#0f172a' }}>参考仓位 {positionBand.band}</span>
                <span style={{ fontSize: 12.5, fontWeight: 700, color: positionBand.color }}>{positionBand.stance}</span>
              </div>
              <Space size={6} style={{ marginTop: 8 }}>
                <Button size="small" icon={<CopyOutlined />} onClick={() => copyPlainText(macroCopyText, '已复制对客宏观定调话术')}>
                  复制对客话术
                </Button>
                <Button size="small" icon={<ReloadOutlined />} loading={loadingPanorama} onClick={onRefreshPanorama}>
                  刷新
                </Button>
              </Space>
            </div>
          </div>

          {/* 1. 全球外盘与跨资产实时锚点（带红绿微底色） */}
          <div className="term-panel">
            <div className="term-panel-header">
              <span>🌍 隔夜外盘与全球跨资产定价锚</span>
              <span style={{ fontSize: 12.5, color: '#475569' }}>美股 · 港股 · 汇率 · 中美国债</span>
            </div>
            <div
              style={{
                padding: 12,
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
                gap: 10,
              }}
            >
              {globalAnchors.length ? (
                globalAnchors.map((a: any, i: number) => {
                  const hasPct = a.pct != null;
                  const up = Number(a.pct ?? 0) >= 0;
                  return (
                    <div
                      key={i}
                      style={{
                        padding: '10px 12px',
                        borderRadius: 6,
                        background: !hasPct ? '#f8fafc' : up ? '#fff5f5' : '#f0fdf4',
                        border: `1px solid ${!hasPct ? '#cbd5e1' : up ? '#fecdd3' : '#bbf7d0'}`,
                      }}
                    >
                      <div style={{ fontSize: 13, fontWeight: 700, color: '#334155' }}>{a.name}</div>
                      <div className="term-mono" style={{ fontSize: 20, fontWeight: 800, color: '#0f172a', marginTop: 3 }}>
                        {a.value ?? '--'}
                      </div>
                      {hasPct && (
                        <div className="term-mono" style={{ fontSize: 14, fontWeight: 800, color: termColor(a.pct), marginTop: 2 }}>
                          {fmtPct(a.pct)}
                        </div>
                      )}
                    </div>
                  );
                })
              ) : (
                <Empty description="暂无外盘锚点数据" />
              )}
            </div>
          </div>

          {/* 2. 四维宏观罗盘雷达图 + 六大硬指标矩阵 */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 12 }}>
            <div className="term-panel">
              <div className="term-panel-header">
                <span>🧭 四维宏观定价罗盘（雷达全景 + 分项量化）</span>
                <span className="term-mono" style={{ fontSize: 12.5, fontWeight: 700, color: TERM_ACCENT }}>满分 100</span>
              </div>
              <div style={{ padding: 12, display: 'grid', gridTemplateColumns: 'minmax(200px, 0.95fr) minmax(0, 1.05fr)', gap: 10, alignItems: 'center' }}>
                {macroRadarOption ? (
                  <ReactEChart option={macroRadarOption} style={{ height: 215, width: '100%' }} />
                ) : (
                  <Empty description="暂无雷达数据" />
                )}
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  {pillars.map((p: any) => (
                    <div key={p.key}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 3 }}>
                        <span style={{ fontSize: 13.5, fontWeight: 800, color: '#0f172a' }}>{p.label}</span>
                        <span
                          className="term-mono"
                          style={{
                            fontSize: 14.5,
                            fontWeight: 800,
                            color: p.score >= 65 ? TERM_UP : p.score >= 45 ? TERM_ACCENT : TERM_DOWN,
                          }}
                        >
                          {p.score}分
                        </span>
                      </div>
                      <Progress
                        percent={p.score}
                        showInfo={false}
                        strokeColor={p.score >= 65 ? TERM_UP : p.score >= 45 ? TERM_ACCENT : TERM_DOWN}
                        trailColor="#e2e8f0"
                        size="small"
                      />
                      <div style={{ fontSize: 11.5, color: '#475569', marginTop: 2 }}>{p.hint}</div>
                    </div>
                  ))}
                </Space>
              </div>
            </div>

            <div className="term-panel">
              <div className="term-panel-header">
                <span>📐 宏观核心硬指标（ERP · 利率 · 信用 · 景气）</span>
                <span className="term-mono" style={{ fontSize: 12, color: '#475569' }}>{erp.as_of || ''}</span>
              </div>
              <div
                className="term-mono"
                style={{
                  padding: 12,
                  display: 'grid',
                  gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
                  gap: 8,
                }}
              >
                <div style={{ padding: '10px', borderRadius: 6, background: '#eff6ff', border: '1px solid #bfdbfe' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>沪深300 ERP 5Y分位</div>
                  <div style={{ fontSize: 22, fontWeight: 900, color: TERM_ACCENT, marginTop: 2 }}>
                    {erp.erp_percentile_5y != null ? `${erp.erp_percentile_5y}%` : '--'}
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>PE {erp.hs300_pe ?? '--'}</div>
                </div>
                <div style={{ padding: '10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>10Y中债 / 10Y美债</div>
                  <div style={{ fontSize: 19, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
                    {erp.cn10y_yield != null ? `${erp.cn10y_yield}%` : '--'} / {erp.us10y_yield != null ? `${erp.us10y_yield}%` : '--'}
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>利差 {erp.cn_us_spread_bp ?? '--'}bp</div>
                </div>
                <div style={{ padding: '10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>制造业 PMI</div>
                  <div style={{ fontSize: 22, fontWeight: 900, color: (cyc.mfg_pmi ?? 50) >= 50 ? TERM_UP : TERM_DOWN, marginTop: 2 }}>
                    {cyc.mfg_pmi ?? '--'}
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>出口 {cyc.exports_yoy != null ? `${cyc.exports_yoy}%` : '--'}</div>
                </div>
                <div style={{ padding: '10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>M1-M2 剪刀差</div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
                    {liq.m1_m2_scissors != null ? `${liq.m1_m2_scissors}%` : '--'}
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>LPR5Y {liq.lpr_5y ?? '--'}%</div>
                </div>
                <div style={{ padding: '10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>两市融资余额</div>
                  <div style={{ fontSize: 19, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
                    {liq.margin_balance_yi != null ? `${Number(liq.margin_balance_yi).toFixed(0)}亿` : '--'}
                  </div>
                  <div style={{ fontSize: 12, color: termColor(liq.margin_5d_diff_yi) }}>
                    5日 {liq.margin_5d_diff_yi != null ? `${liq.margin_5d_diff_yi > 0 ? '+' : ''}${liq.margin_5d_diff_yi}亿` : '--'}
                  </div>
                </div>
                <div style={{ padding: '10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                  <div style={{ fontSize: 12, color: '#334155', fontWeight: 700 }}>CPI / PPI 同比</div>
                  <div style={{ fontSize: 19, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
                    {cyc.cpi_yoy ?? '--'}% / {cyc.ppi_yoy ?? '--'}%
                  </div>
                  <div style={{ fontSize: 12, color: '#475569' }}>汇率 {erp.usd_cny ?? '--'}</div>
                </div>
              </div>
            </div>
          </div>

          {/* 3. 宏观 → 四大风格资产配置传导矩阵 */}
          {matrix.length > 0 && (
            <div className="term-panel">
              <div className="term-panel-header">
                <span>🎯 宏观二阶导 → 四大核心风格配置映射（白盒确定性传导）</span>
                <span style={{ fontSize: 12.5, color: '#475569' }}>红利 · 出海 · 科技成长 · 顺周期</span>
              </div>
              <div
                style={{
                  padding: 12,
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))',
                  gap: 10,
                }}
              >
                {matrix.map((row: any, idx: number) => {
                  const favored = String(row.stance || '').includes('占优');
                  return (
                    <div
                      key={idx}
                      style={{
                        padding: 12,
                        borderRadius: 6,
                        background: favored ? '#fff5f5' : '#f8fafc',
                        border: `1px solid ${favored ? '#fecdd3' : '#cbd5e1'}`,
                        borderTop: `3px solid ${favored ? TERM_UP : TERM_ACCENT}`,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                        <span style={{ fontSize: 15, fontWeight: 800, color: '#0f172a' }}>{row.bucket || row.style}</span>
                        <Tag color={favored ? 'red' : 'blue'} style={{ margin: 0, fontWeight: 700 }}>
                          {row.stance || row.signal || '中性'}
                        </Tag>
                      </div>
                      <div style={{ fontSize: 13.5, color: '#0f172a', lineHeight: 1.5, marginBottom: 6 }}>
                        {row.macro_driver || row.reason}
                      </div>
                      {row.watch_trigger && (
                        <div style={{ fontSize: 12.5, color: '#475569', borderTop: '1px dashed #cbd5e1', paddingTop: 5 }}>
                          观察拐点：{row.watch_trigger}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* 4. 大盘长线底仓：核心宽基 ETF 强弱柱状图 + 实时量价表 */}
          <div className="term-panel">
            <div className="term-panel-header">
              <span>🏦 大盘机构底仓：核心宽基 ETF 强弱对照与实时量价</span>
              {etf.phase_label && <Tag color="blue" style={{ margin: 0, fontWeight: 700 }}>{etf.phase_label}</Tag>}
            </div>
            <div style={{ padding: 12 }}>
              {etf.summary_text && (
                <div
                  style={{
                    padding: '8px 12px',
                    borderRadius: 6,
                    background: '#eff6ff',
                    borderLeft: `4px solid ${TERM_ACCENT}`,
                    fontSize: 14,
                    fontWeight: 600,
                    color: '#0f172a',
                    marginBottom: 12,
                  }}
                >
                  {etf.summary_text}
                </div>
              )}
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 0.9fr) minmax(0, 1.35fr)', gap: 12, alignItems: 'start' }}>
                <div style={{ background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 6, padding: 8 }}>
                  <div style={{ fontSize: 13, fontWeight: 800, color: '#0f172a', marginBottom: 4, paddingLeft: 4 }}>
                    大小盘宽基强弱柱状图（大盘 vs 中小创）
                  </div>
                  {etfBarOption ? (
                    <ReactEChart option={etfBarOption} style={{ height: 240, width: '100%' }} />
                  ) : (
                    <Empty description="暂无宽基柱图数据" />
                  )}
                </div>

                <Table
                  rowKey="code"
                  size="small"
                  pagination={false}
                  dataSource={etfSpot}
                  locale={{ emptyText: <Empty description="暂无宽基ETF实时矩阵" /> }}
                  columns={[
                    {
                      title: '宽基ETF',
                      key: 'name',
                      render: (_: any, r: any) => (
                        <span
                          style={{ cursor: 'pointer', fontWeight: 800, color: '#0f172a' }}
                          onClick={() => onJumpToChart(r.code, r.name, 'day')}
                        >
                          {r.name} <span className="term-mono" style={{ color: '#475569', fontWeight: 500 }}>{r.code}</span>
                        </span>
                      ),
                    },
                    {
                      title: '现价',
                      dataIndex: 'price',
                      align: 'right' as const,
                      render: (v: number | null) => <span className="term-mono">{v != null ? v.toFixed(3) : '--'}</span>,
                    },
                    {
                      title: '涨跌幅',
                      dataIndex: 'pct',
                      align: 'right' as const,
                      render: (v: number | null) => (
                        <span className="term-mono" style={{ fontWeight: 800, color: termColor(v) }}>{fmtPct(v)}</span>
                      ),
                    },
                    {
                      title: '成交额(亿)',
                      dataIndex: 'amount_yi',
                      align: 'right' as const,
                      render: (v: number | null) => <span className="term-mono">{v != null ? v.toFixed(2) : '--'}</span>,
                    },
                    {
                      title: '量比',
                      dataIndex: 'vol_ratio',
                      align: 'right' as const,
                      render: (v: number | null) => (
                        <span className="term-mono" style={{ fontWeight: 700, color: (v ?? 0) >= 1.5 ? TERM_UP : '#334155' }}>
                          {v != null ? v.toFixed(2) : '--'}
                        </span>
                      ),
                    },
                    {
                      title: '看图',
                      key: 'act',
                      align: 'right' as const,
                      render: (_: any, r: any) => (
                        <Space size={4}>
                          <Button size="small" onClick={() => onJumpToChart(r.code, r.name, 'week')}>周K</Button>
                          <Button
                            size="small"
                            disabled={watchlistCodeSet.has(r.code)}
                            icon={<PlusOutlined />}
                            onClick={() => onAddWatchlist(r.code, r.name)}
                          />
                        </Space>
                      ),
                    },
                  ]}
                />
              </div>
            </div>
          </div>
        </Space>
      </Spin>
    );
  }

  // ==================== 视图 2：🏭 产业与主线钻取 ====================
  if (viewMode === 'industry') {
    const batchAddTop3Leaders = () => {
      const top3 = sortedIndustryStocks.slice(0, 3);
      if (!top3.length) return;
      let added = 0;
      for (const s of top3) {
        if (s.code && !watchlistCodeSet.has(s.code)) {
          onAddWatchlist(s.code, s.name);
          added += 1;
        }
      }
      if (added === 0) message.info('前 3 龙头均已在自选池中');
    };

    return (
      <Spin spinning={loadingPanorama && !panorama}>
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          {/* 顶部产业过滤栏 + 一级大类热力矩阵 */}
          <div className="term-panel">
            <div className="term-panel-header" style={{ flexWrap: 'wrap', gap: 8 }}>
              <Space size={10} wrap>
                <span>
                  <ApartmentOutlined style={{ color: TERM_ACCENT, marginRight: 6 }} />
                  同花顺一级产业大类实时强弱热力（点击任意板块右侧钻取成分龙头）
                </span>
                <Input
                  size="small"
                  allowClear
                  prefix={<SearchOutlined style={{ color: '#64748b' }} />}
                  placeholder="搜行业：半导体/电力/医药..."
                  style={{ width: 200 }}
                  value={industryKeyword}
                  onChange={(e) => setIndustryKeyword(e.target.value)}
                />
                <Segmented
                  size="small"
                  value={industryFilter}
                  onChange={(v) => setIndustryFilter(v as any)}
                  options={[
                    { label: '全部', value: 'all' },
                    { label: '领涨红盘', value: 'up' },
                    { label: '领跌承压', value: 'down' },
                  ]}
                />
              </Space>
              <Button size="small" icon={<ReloadOutlined />} loading={loadingPanorama} onClick={onRefreshPanorama}>
                刷新产业
              </Button>
            </div>
            <div
              style={{
                padding: 12,
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fill, minmax(145px, 1fr))',
                gap: 8,
              }}
            >
              {filteredL1.slice(0, 28).map((it: any) => {
                const up = (it.pct ?? 0) >= 0;
                const isSelected = selectedIndustry === (it.sub_industries?.[0] || it.name) || selectedIndustry === it.name;
                return (
                  <div
                    key={it.name}
                    onClick={() => loadIndustryStocks(it.sub_industries?.[0] || it.name)}
                    style={{
                      padding: '8px 10px',
                      borderRadius: 6,
                      cursor: 'pointer',
                      background: isSelected ? '#1D4ED8' : it.pct == null ? '#f8fafc' : up ? '#fff1f2' : '#ecfdf5',
                      border: `1px solid ${isSelected ? '#1D4ED8' : it.pct == null ? '#cbd5e1' : up ? '#fecdd3' : '#a7f3d0'}`,
                    }}
                  >
                    <div style={{ fontSize: 14, fontWeight: 800, color: isSelected ? '#ffffff' : '#0f172a' }}>{it.name}</div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 3 }}>
                      <span
                        className="term-mono"
                        style={{ fontSize: 15.5, fontWeight: 800, color: isSelected ? '#ffffff' : termColor(it.pct) }}
                      >
                        {fmtPct(it.pct)}
                      </span>
                      <span style={{ fontSize: 12, color: isSelected ? '#dbeafe' : '#475569' }}>{it.stock_count}只</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* 左右双栏：左侧双向强弱柱图 + 细分主线榜 | 右侧成分龙头钻取与批量加自选 */}
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.02fr) minmax(0, 1.18fr)', gap: 12 }}>
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              {/* 双向强弱对照柱图 */}
              <div className="term-panel">
                <div className="term-panel-header">
                  <span>📊 二级细分行业领涨 vs 领跌双向强弱图</span>
                  <span style={{ fontSize: 12, color: '#475569' }}>红攻绿守 · 一眼定主线</span>
                </div>
                <div style={{ padding: '6px 10px 8px' }}>
                  {industryDivergenceOption ? (
                    <ReactEChart option={industryDivergenceOption} style={{ height: 245, width: '100%' }} />
                  ) : (
                    <Empty description="暂无细分强弱数据" />
                  )}
                </div>
              </div>

              <div className="term-panel">
                <div className="term-panel-header">
                  <span>🔥 二级细分领涨 & 主力净流入（点击即钻取右侧成分股）</span>
                </div>
                <div style={{ padding: 10 }}>
                  <div style={{ fontSize: 13.5, fontWeight: 800, color: TERM_UP, marginBottom: 6 }}>领涨主线 Top 12</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 14 }}>
                    {l2Top.map((b: any) => {
                      const isSel = selectedIndustry === b.name;
                      return (
                        <div
                          key={b.name}
                          onClick={() => loadIndustryStocks(b.name)}
                          style={{
                            padding: '5px 10px',
                            borderRadius: 6,
                            cursor: 'pointer',
                            background: isSel ? '#1D4ED8' : '#fff1f2',
                            color: isSel ? '#ffffff' : '#0f172a',
                            border: `1px solid ${isSel ? '#1D4ED8' : '#fecdd3'}`,
                            fontSize: 13.5,
                            fontWeight: 700,
                          }}
                        >
                          {b.name}{' '}
                          <span className="term-mono" style={{ color: isSel ? '#ffffff' : TERM_UP, marginLeft: 4 }}>
                            {fmtPct(b.pct)}
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  <div style={{ fontSize: 13.5, fontWeight: 800, color: TERM_ACCENT, marginBottom: 6 }}>主力净流入 Top 10</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 14 }}>
                    {l2Inflow.map((b: any) => {
                      const isSel = selectedIndustry === b.name;
                      return (
                        <div
                          key={b.name}
                          onClick={() => loadIndustryStocks(b.name)}
                          style={{
                            padding: '5px 10px',
                            borderRadius: 6,
                            cursor: 'pointer',
                            background: isSel ? '#1D4ED8' : '#eff6ff',
                            color: isSel ? '#ffffff' : '#0f172a',
                            border: `1px solid ${isSel ? '#1D4ED8' : '#bfdbfe'}`,
                            fontSize: 13.5,
                            fontWeight: 700,
                          }}
                        >
                          {b.name}{' '}
                          <span className="term-mono" style={{ color: isSel ? '#ffffff' : TERM_ACCENT, marginLeft: 4 }}>
                            {b.net_inflow_yi > 0 ? '+' : ''}{b.net_inflow_yi}亿
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  <div style={{ fontSize: 13.5, fontWeight: 800, color: TERM_DOWN, marginBottom: 6 }}>领跌承压 Top 8</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {l2Bottom.map((b: any) => {
                      const isSel = selectedIndustry === b.name;
                      return (
                        <div
                          key={b.name}
                          onClick={() => loadIndustryStocks(b.name)}
                          style={{
                            padding: '5px 10px',
                            borderRadius: 6,
                            cursor: 'pointer',
                            background: isSel ? '#1D4ED8' : '#ecfdf5',
                            color: isSel ? '#ffffff' : '#0f172a',
                            border: `1px solid ${isSel ? '#1D4ED8' : '#a7f3d0'}`,
                            fontSize: 13.5,
                            fontWeight: 700,
                          }}
                        >
                          {b.name}{' '}
                          <span className="term-mono" style={{ color: isSel ? '#ffffff' : TERM_DOWN, marginLeft: 4 }}>
                            {fmtPct(b.pct)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            </Space>

            <div className="term-panel">
              <div className="term-panel-header" style={{ flexWrap: 'wrap', gap: 8 }}>
                <span>
                  <AimOutlined style={{ color: TERM_UP, marginRight: 6 }} />
                  产业成分龙头钻取：{selectedIndustry || '请点击左侧任意行业'}
                </span>
                <Space size={6}>
                  <Segmented
                    size="small"
                    value={stockSortBy}
                    onChange={(v) => setStockSortBy(v as 'pct' | 'amount')}
                    options={[
                      { label: '按涨幅', value: 'pct' },
                      { label: '按成交额', value: 'amount' },
                    ]}
                  />
                  <Button
                    size="small"
                    type="primary"
                    icon={<PlusOutlined />}
                    disabled={!sortedIndustryStocks.length}
                    onClick={batchAddTop3Leaders}
                  >
                    前3龙头加自选
                  </Button>
                </Space>
              </div>
              <div style={{ padding: 10 }}>
                {industryStockStats && (
                  <div
                    className="term-mono"
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
                      gap: 8,
                      marginBottom: 10,
                    }}
                  >
                    <div style={{ padding: '7px 10px', borderRadius: 6, background: '#fff1f2', border: '1px solid #fecdd3' }}>
                      <div style={{ fontSize: 12, color: '#475569' }}>龙头红盘率</div>
                      <div style={{ fontSize: 18, fontWeight: 800, color: industryStockStats.redRate >= 50 ? TERM_UP : TERM_DOWN }}>
                        {industryStockStats.redRate}%
                      </div>
                    </div>
                    <div style={{ padding: '7px 10px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                      <div style={{ fontSize: 12, color: '#475569' }}>成分平均涨跌</div>
                      <div style={{ fontSize: 18, fontWeight: 800, color: termColor(industryStockStats.avgPct) }}>
                        {fmtPct(industryStockStats.avgPct)}
                      </div>
                    </div>
                    <div style={{ padding: '7px 10px', borderRadius: 6, background: '#eff6ff', border: '1px solid #bfdbfe' }}>
                      <div style={{ fontSize: 12, color: '#475569' }}>前排合计成交</div>
                      <div style={{ fontSize: 18, fontWeight: 800, color: TERM_ACCENT }}>
                        {industryStockStats.sumAmt.toFixed(1)}亿
                      </div>
                    </div>
                  </div>
                )}

                <Spin spinning={loadingIndustryStocks}>
                  <Table
                    rowKey="code"
                    size="small"
                    pagination={false}
                    scroll={{ y: 500 }}
                    dataSource={sortedIndustryStocks}
                    locale={{ emptyText: <Empty description="点击左侧任意细分行业加载成分龙头" /> }}
                    columns={[
                      {
                        title: '个股',
                        key: 'name',
                        render: (_: any, r: any) => (
                          <div
                            style={{ cursor: 'pointer' }}
                            onClick={() => onJumpToChart(r.code, r.name, 'day')}
                          >
                            <span style={{ fontWeight: 800, color: '#0f172a', fontSize: 14 }}>{r.name}</span>
                            <span className="term-mono" style={{ color: '#475569', marginLeft: 5, fontSize: 12.5 }}>{r.code}</span>
                          </div>
                        ),
                      },
                      {
                        title: '现价',
                        dataIndex: 'price',
                        align: 'right' as const,
                        width: 70,
                        render: (v: number | null) => <span className="term-mono">{v != null ? Number(v).toFixed(2) : '--'}</span>,
                      },
                      {
                        title: '涨跌幅',
                        dataIndex: 'pct',
                        align: 'right' as const,
                        width: 80,
                        render: (v: number | null) => (
                          <span className="term-mono" style={{ fontWeight: 800, color: termColor(v) }}>{fmtPct(v)}</span>
                        ),
                      },
                      {
                        title: '成交额',
                        dataIndex: 'amount_yi',
                        align: 'right' as const,
                        width: 78,
                        render: (v: number | null) => <span className="term-mono">{v != null ? `${Number(v).toFixed(1)}亿` : '--'}</span>,
                      },
                      {
                        title: '操作',
                        key: 'ops',
                        align: 'right' as const,
                        width: 132,
                        render: (_: any, r: any) => (
                          <Space size={4}>
                            <Tooltip title="切主图看分时">
                              <Button size="small" onClick={() => onJumpToChart(r.code, r.name, 'intraday')}>分</Button>
                            </Tooltip>
                            <Tooltip title="切主图看日K">
                              <Button size="small" icon={<BarChartOutlined />} onClick={() => onJumpToChart(r.code, r.name, 'day')} />
                            </Tooltip>
                            <Tooltip title="加入自选">
                              <Button
                                size="small"
                                disabled={watchlistCodeSet.has(r.code)}
                                icon={<PlusOutlined />}
                                onClick={() => onAddWatchlist(r.code, r.name)}
                              />
                            </Tooltip>
                            <Tooltip title="六大研究大师体检">
                              <Button size="small" icon={<TrophyOutlined style={{ color: TERM_ACCENT }} />} onClick={() => onOpenMasterDrawer(r.code, r.name)} />
                            </Tooltip>
                          </Space>
                        ),
                      },
                    ]}
                  />
                </Spin>
              </div>
            </div>
          </div>
        </Space>
      </Spin>
    );
  }

  // ==================== 视图 3：🔭 长线与自选池六大研究大师批量体检 ====================
  const longCopyText = [
    `【自选池长线六大研究大师体检摘要】`,
    longStats
      ? `组合总览：共 ${batchItems.length} 只自选，大师平均分 ${longStats.avgScore} 分（高共识优等生 ${longStats.topCnt} 只 / 需防守警惕 ${longStats.warnCnt} 只），平均 ROE ${longStats.avgRoe != null ? `${longStats.avgRoe.toFixed(1)}%` : '--'}，平均股息率 ${longStats.avgDiv != null ? `${longStats.avgDiv.toFixed(1)}%` : '--'}。`
      : '',
    ...batchItems
      .slice()
      .sort((a, b) => Number(b.master_frameworks?.overall_score ?? 0) - Number(a.master_frameworks?.overall_score ?? 0))
      .slice(0, 8)
      .map(
        (r, i) =>
          `${i + 1}. ${r.name}(${r.code})：${r.master_frameworks?.overall_score ?? '--'}分 [${r.master_frameworks?.consensus_label || '--'}] — ${r.master_frameworks?.plain_verdict || ''}`
      ),
    `（以上为巴菲特/彼得·林奇/格雷厄姆/欧奈尔四套白盒规则评分，仅供参考，不构成买卖建议。）`,
  ]
    .filter(Boolean)
    .join('\n');

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      {/* 自选池组合健康度总览 + 横向得分柱图 */}
      {longStats && (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.05fr) minmax(0, 1.15fr)', gap: 12 }}>
          <div className="term-panel">
            <div className="term-panel-header">
              <span>🛡️ 自选池组合长线健康度总览</span>
              <Button size="small" icon={<CopyOutlined />} onClick={() => copyPlainText(longCopyText, '已复制自选池大师体检摘要')}>
                复制对客体检报告
              </Button>
            </div>
            <div
              className="term-mono"
              style={{
                padding: 12,
                display: 'grid',
                gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                gap: 10,
              }}
            >
              <div style={{ padding: '12px', borderRadius: 6, background: '#eff6ff', border: '1px solid #bfdbfe' }}>
                <div style={{ fontSize: 12.5, fontWeight: 700, color: '#334155' }}>自选池大师平均分</div>
                <div style={{ fontSize: 28, fontWeight: 900, color: TERM_ACCENT, marginTop: 2 }}>{longStats.avgScore}分</div>
                <div style={{ fontSize: 12, color: '#475569' }}>已体检 {batchItems.length} / {watchlist.length} 只</div>
              </div>
              <div style={{ padding: '12px', borderRadius: 6, background: '#fff1f2', border: '1px solid #fecdd3' }}>
                <div style={{ fontSize: 12.5, fontWeight: 700, color: '#334155' }}>高共识优等生 (≥75分)</div>
                <div style={{ fontSize: 28, fontWeight: 900, color: TERM_UP, marginTop: 2 }}>{longStats.topCnt}只</div>
                <div style={{ fontSize: 12, color: '#475569' }}>需防守警惕(&lt;55分)：{longStats.warnCnt}只</div>
              </div>
              <div style={{ padding: '12px', borderRadius: 6, background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                <div style={{ fontSize: 12.5, fontWeight: 700, color: '#334155' }}>组合平均 ROE</div>
                <div style={{ fontSize: 24, fontWeight: 800, color: '#0f172a', marginTop: 2 }}>
                  {longStats.avgRoe != null ? `${longStats.avgRoe.toFixed(1)}%` : '--'}
                </div>
                <div style={{ fontSize: 12, color: '#475569' }}>盈利质量底色</div>
              </div>
              <div style={{ padding: '12px', borderRadius: 6, background: '#f0fdf4', border: '1px solid #bbf7d0' }}>
                <div style={{ fontSize: 12.5, fontWeight: 700, color: '#334155' }}>组合平均股息率</div>
                <div style={{ fontSize: 24, fontWeight: 800, color: TERM_DOWN, marginTop: 2 }}>
                  {longStats.avgDiv != null ? `${longStats.avgDiv.toFixed(2)}%` : '--'}
                </div>
                <div style={{ fontSize: 12, color: '#475569' }}>现金分红安全垫</div>
              </div>
            </div>
          </div>

          <div className="term-panel">
            <div className="term-panel-header">
              <span>🏆 自选池大师综合得分排行（一眼辨强弱）</span>
              <span style={{ fontSize: 12, color: '#475569' }}>红≥75优等 · 蓝58-74中性 · 绿&lt;58警惕</span>
            </div>
            <div style={{ padding: '6px 10px 8px' }}>
              {longScoreChartOption ? (
                <ReactEChart option={longScoreChartOption} style={{ height: 220, width: '100%' }} />
              ) : (
                <Empty description="暂无排行数据" />
              )}
            </div>
          </div>
        </div>
      )}

      <div className="term-panel">
        <div className="term-panel-header" style={{ flexWrap: 'wrap', gap: 8 }}>
          <Space size={10} wrap>
            <TrophyOutlined style={{ color: TERM_ACCENT }} />
            <span>🔭 长线基本面与自选池 · 六大投资大师白盒横向体检</span>
            <Segmented
              size="small"
              value={longFilter}
              onChange={(v) => setLongFilter(v as any)}
              options={[
                { label: `全部 (${batchItems.length})`, value: 'all' },
                { label: '🌟 高共识 ≥75', value: 'top' },
                { label: '⚠️ 警惕 <55', value: 'warn' },
                { label: '💰 高股息 ≥3%', value: 'div' },
              ]}
            />
          </Space>
          <Button size="small" type="primary" icon={<ReloadOutlined />} loading={batchLoading} onClick={runBatchWatchlistDiagnosis}>
            重新体检全部自选
          </Button>
        </div>
        <div style={{ padding: 12 }}>
          <Spin spinning={batchLoading} tip="正在用巴菲特 / 彼得·林奇 / 格雷厄姆 / 欧奈尔四套体系批量体检自选池...">
            <Table
              rowKey={(r) => r.canonical || r.code}
              size="small"
              pagination={false}
              scroll={{ x: 1080 }}
              dataSource={filteredBatchItems}
              locale={{ emptyText: <Empty description="暂无符合条件的自选标的，可切换筛选条件或重新体检" /> }}
              columns={[
                {
                  title: '自选标的',
                  key: 'name',
                  width: 135,
                  render: (_: any, r: any) => (
                    <div style={{ cursor: 'pointer' }} onClick={() => onJumpToChart(r.code, r.name, 'week')}>
                      <div style={{ fontWeight: 800, fontSize: 14.5, color: '#0f172a' }}>{r.name}</div>
                      <div className="term-mono" style={{ fontSize: 12.5, color: '#475569' }}>{r.code}</div>
                    </div>
                  ),
                },
                {
                  title: '大师综合分',
                  key: 'score',
                  width: 112,
                  sorter: (a: any, b: any) => (a.master_frameworks?.overall_score ?? 0) - (b.master_frameworks?.overall_score ?? 0),
                  defaultSortOrder: 'descend' as const,
                  render: (_: any, r: any) => {
                    const mf = r.master_frameworks;
                    if (!mf) return '--';
                    return (
                      <Space direction="vertical" size={2}>
                        <span
                          className="term-mono"
                          style={{
                            fontSize: 18,
                            fontWeight: 900,
                            color: mf.overall_score >= 75 ? TERM_UP : mf.overall_score >= 58 ? TERM_ACCENT : TERM_DOWN,
                          }}
                        >
                          {mf.overall_score}分
                        </span>
                        <Tag color={mf.consensus_color || 'blue'} style={{ margin: 0, fontSize: 11 }}>
                          {mf.consensus_label}
                        </Tag>
                      </Space>
                    );
                  },
                },
                {
                  title: '六大研究大师分项（巴/林/格/马/费/段）',
                  key: 'masters_sub',
                  width: 215,
                  render: (_: any, r: any) => {
                    const ms: any[] = r.master_frameworks?.masters || [];
                    if (!ms.length) return '--';
                    return (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                        {ms.map((m: any) => {
                          const shortName = String(m.short || m.name || '').slice(0, 1);
                          const sc = Number(m.score ?? 0);
                          return (
                            <Tag
                              key={m.key || m.name}
                              color={sc >= 75 ? 'red' : sc >= 58 ? 'blue' : 'green'}
                              style={{ margin: 0, fontWeight: 700, fontSize: 12 }}
                            >
                              {shortName} {sc}
                            </Tag>
                          );
                        })}
                      </div>
                    );
                  },
                },
                {
                  title: 'PE / PB',
                  key: 'val',
                  width: 98,
                  align: 'right' as const,
                  render: (_: any, r: any) => (
                    <span className="term-mono">
                      {r.pe != null ? Number(r.pe).toFixed(1) : '--'} / {r.pb != null ? Number(r.pb).toFixed(2) : '--'}
                    </span>
                  ),
                },
                {
                  title: 'ROE / 股息',
                  key: 'roe',
                  width: 110,
                  align: 'right' as const,
                  render: (_: any, r: any) => (
                    <span className="term-mono">
                      <b style={{ color: TERM_ACCENT }}>{r.roe != null ? `${Number(r.roe).toFixed(1)}%` : '--'}</b> /{' '}
                      <b style={{ color: TERM_UP }}>{r.div_yield_pct != null ? `${Number(r.div_yield_pct).toFixed(1)}%` : '--'}</b>
                    </span>
                  ),
                },
                {
                  title: '人话长线结论',
                  key: 'verdict',
                  render: (_: any, r: any) => (
                    <div style={{ fontSize: 13.5, color: '#0f172a', lineHeight: 1.45 }}>
                      {r.master_frameworks?.plain_verdict || '--'}
                    </div>
                  ),
                },
                {
                  title: '操作',
                  key: 'ops',
                  width: 145,
                  align: 'right' as const,
                  render: (_: any, r: any) => (
                    <Space size={4}>
                      <Button size="small" onClick={() => onJumpToChart(r.code, r.name, 'week')}>周K</Button>
                      <Button size="small" onClick={() => onJumpToChart(r.code, r.name, 'month')}>月K</Button>
                      <Button size="small" type="primary" onClick={() => onOpenMasterDrawer(r.code, r.name)}>详情</Button>
                    </Space>
                  ),
                },
              ]}
            />
          </Spin>
        </div>
      </div>
    </Space>
  );
};
